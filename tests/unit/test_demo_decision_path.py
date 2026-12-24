"""End-to-end offline acceptance, independent of the legacy ranking."""
from __future__ import annotations

import json
import os
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_scanner_exact_cfd import ACCOUNT, NOW, setup_contract_replay

from trading_ig_assistant.app import qt_trading_workspace_controller as workspace
from trading_ig_assistant.app.projections.market_plan_inputs import source_entry
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_advice import MarketAdvice
from trading_ig_assistant.domain.market_data import ChartCandleUpdate, opaque_ig_account_ref
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.domain.products import AssetClass
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.services.demo_decision import PROFILE, STRATEGIES, DecisionInput, decide
from trading_ig_assistant.services.demo_guard import DemoGuard
from trading_ig_assistant.services.market_plan_advice import qualify_advice

IEN = "IX.D.NASDAQ.IEN.IP"
GOLD = "CS.D.CFEGOLD.CEF.IP"
FRANCE = "IX.D.CAC.IMF.IP"
OIL = "EN.D.CL.FWE3.IP"


def export(name, data):
    if target := os.getenv("TRADINGIG_DEMO_PROOF"):
        folder = Path(target)
        folder.mkdir(exist_ok=True, parents=True)
        (folder / name).write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8", newline="\n",
        )


def test_41_decisions():
    path = Path(__file__).parents[1] / "fixtures" / "demo_reprise" / "cas_decision.json"
    cases = json.loads(path.read_text(encoding="utf-8-sig"))
    actual = {c["id"]: decide(DecisionInput(**c["input"]), now=NOW).state for c in cases}
    export("observations.json", actual)
    assert len(actual) == 41
    assert actual == {c["id"]: c["expected"] for c in cases}


def replay(tmp_path, monkeypatch, *, epic=IEN, sign=1, pattern="trend", mode=TradingMode.AUTOMATIC,
           approved=STRATEGIES, spread=D("0.9")):
    asset = AssetClass.INDICES if epic in (IEN, FRANCE) else AssetClass.COMMODITIES
    (app, runtime, scanner, broker, journal, header, quote, reference, _, _, errors,
     _, config) = setup_contract_replay(
        tmp_path, monkeypatch, epic, asset, None, "", with_watch=False,
    )
    ingest = scanner.ingest_chart_update if reference else scanner.ingest_product_chart_update
    # The market prices are fixed before any calculation. The last minute is forming.
    def close(i):
        base = D(8000)
        if pattern == "flat":
            return base
        if pattern == "first":
            return base + (sign if i >= 29 else 0)
        return base + sign * (D("0.5") * i + (7 if pattern == "double" and i >= 29 else 0))
    bid = close(29)
    quote(bid, bid + spread)
    for i in range(31):
        price = close(i)
        at = NOW - timedelta(minutes=30 - i)
        ingest(ChartCandleUpdate(
            epic, "1MINUTE", int(at.timestamp() * 1000), end_of_candle=i < 30,
            raw={"BID_OPEN": str(price), "BID_HIGH": str(price + 4),
                 "BID_LOW": str(price - 4), "BID_CLOSE": str(price)},
        ))
    assert not errors
    snapshot = runtime.read_scanner()
    (row,) = snapshot.execution_rows
    assert row.reference_epic == epic and row.observed_candles == 30
    c = workspace.TradingWorkspaceController(runtime, journal)
    c._timer.stop()
    c.set_scope(AccountTradingPreferences(mode=mode, approved_strategies=approved))
    c.set_followed_epics((epic,))
    c.set_evidence(header, snapshot, ())

    captured = []
    submit = workspace.ManualDemoExecution.submit

    def trace_submit(execution, ticket, *, openings_blocked):
        captured.append(ticket)
        return submit(execution, ticket, openings_blocked=openings_blocked)

    monkeypatch.setattr(workspace.ManualDemoExecution, "submit", trace_submit)

    def run(submissions=()):
        return c.run_operation(workspace._WorkspaceWorker(c, c._scope, submissions=submissions))

    return SimpleNamespace(
        app=app, runtime=runtime, controller=c, journal=journal, broker=broker, row=row,
        run=run, review=lambda: c.demo_reviews(NOW)[epic], quote=quote,
        config=config, scanner=scanner, captured=captured,
    )


def opinion(r, sign):
    fact = "FOMC cuts federal funds rate" if sign == 1 else "FOMC raises federal funds rate"
    release = source_entry(WatchItem(
        "fed", fact, "Fixture", "https://www.federalreserve.gov/releases/",
        ContextCategory.CENTRAL_BANK, NOW - timedelta(seconds=15),
        published_at_utc=NOW - timedelta(seconds=30), markets=(Market.US_TECH_100,),
    ))
    key = release["source_id"]
    direction = "LONG" if sign == 1 else "SHORT"
    raw = MarketAdvice(
        direction, "FAVOR_" + direction, "MEDIUM", 15, "CONFIRMED", "MATERIAL", fact,
        (key,), release["published_at_utc"], release["first_received_at_utc"], key,
        "Taux modifiés", "Effet déjà intégré",
        "Prochaine clôture M1",
    )
    dossier = {
        "as_of_utc": (NOW - timedelta(seconds=5)).isoformat(),
        "markets": [{"market": "US_TECH_100", "reference_epic": "IX.D.NASDAQ.IFD.IP",
                     "exact_history": [{"epic": IEN}], "events": [{"source_id": key}]}],
        "sources": [release],
    }
    note = qualify_advice(
        advice=raw, market="US_TECH_100", epic=IEN, model="simulated", prompt_version="test",
        session=(r.runtime.generation_id, "demo", opaque_ig_account_ref(ACCOUNT)), revision=1,
        dossier=dossier, received_at_utc=NOW,
    )
    assert note.status == "QUALIFIED"
    return note


def shock(at=NOW):
    return WatchItem(
        "synthetic-halt", "Trading halted on Nasdaq", "Fixture",
        "https://www.federalreserve.gov/releases/", ContextCategory.VOLATILITY, at,
        published_at_utc=at - timedelta(seconds=2), markets=(Market.US_TECH_100,),
    )


@pytest.mark.parametrize("epic", (IEN, GOLD, FRANCE, OIL))
@pytest.mark.parametrize("sign", (1, -1))
def test_autonomous_from_prices(tmp_path, monkeypatch, epic, sign):
    r = replay(tmp_path, monkeypatch, epic=epic, sign=sign)
    a = r.review().assessment
    assert r.row.ranking_score is None or r.row.ranking_score < 75
    assert a.technical == "SELF_CONFIRMED" and a.advice == "ABSENT"
    assert a.decision.state == "DEMO_ELIGIBLE", a
    assert a.confirmations == ("Deux clôtures M1",)
    result = r.run()
    assert result.status == "confirmed", result
    assert r.broker.writes == [("open", epic, D("0.5"), "BUY" if sign > 0 else "SELL")]
    assert not r.journal.has_confirmed_demo_scanner_open()
    r.run()
    assert len(r.broker.writes) == 1
    assert len(result.ledger.positions) == 1
    if epic == IEN:
        trace(r, result, "autonome")


def trace(r, result, scenario):
    pos = result.ledger.positions[0]
    review = r.review()
    (t,) = r.captured
    d = review.assessment.decision
    data = {
        "scenario": scenario, "version": PROFILE.version, "utc": NOW.isoformat(), "epic": IEN,
        "closed": r.row.observed_candles, "side": pos.direction.value,
        "legacy": r.row.recommendation, "legacy_score": r.row.ranking_score,
        "decision_without_advice": review.without_advice, "decision": d.state,
        "reason": d.reason, "revision": d.revision,
        "fact_received": (review.evidence.advice.available_at_utc
                          if review.evidence.advice else None),
        "advice_received": (review.evidence.advice.received_at_utc
                            if review.evidence.advice else None),
        "bid": t.entry_bid, "ask": t.entry_ask, "zone_bid": t.entry_band,
        "quote": t.quote_price, "size": t.size, "stop": pos.stop_level,
        "target": pos.limit_level, "risk_currency": t.account_currency,
        "stop_loss": t.estimated_loss_at_stop, "reserved_loss": t.estimated_loss,
        "net_target": t.estimated_net_target_gain, "ratio": t.estimated_net_ratio,
        "fees": t.commission_cost, "spread_reserve": t.spread_reserve,
        "slippage": t.slippage_reserve, "fake_transport_calls": len(r.broker.writes),
        "outcome": result.status,
    }
    export(scenario + "-" + pos.direction.value + ".json", data)


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("effect, expected", [
    (0, "WAIT_CONFIRMATION"), (1, "DEMO_ELIGIBLE"), (-1, "WAIT_CONTEXT"),
])
def test_same_candles_advice(tmp_path, monkeypatch, sign, effect, expected):
    r = replay(tmp_path, monkeypatch, pattern="first", sign=sign)
    assert r.review().assessment.technical == "TRIGGERED"
    if effect:
        r.controller.set_decision_advice((opinion(r, sign * effect),))
    assert not r.broker.writes
    assert r.review().assessment.decision.state == expected
    result = r.run()
    if effect == 1:
        assert result.status == "confirmed", result
        assert len(r.broker.writes) == 1
        trace(r, result, "avis")
    else:
        assert r.broker.writes == []


@pytest.mark.parametrize("phase", ["before", "preview", "attestation"])
def test_interrupt_before_transport(tmp_path, monkeypatch, phase):
    manual = phase == "preview"
    r = replay(tmp_path, monkeypatch, pattern="double",
               mode=TradingMode.MANUAL if manual else TradingMode.AUTOMATIC)
    assert r.row.technical_score == 100
    c = r.controller

    def suspend():
        c.demo_guard.receive((shock(),), NOW)

    submissions = ()
    if manual:
        submissions = r.run().opportunities
        assert len(submissions) == 1 and submissions[0].ticket and not r.broker.writes
    if phase == "attestation":
        r.broker.after_session_attestation = suspend
    else:
        suspend()
    r.run(submissions)
    assert r.review().assessment.decision.state == "SUSPENDED"
    events = [e.event_type for e in r.journal.list_events()]
    assert ("ig_demo_started" in events) == (phase == "attestation")
    if phase == "attestation":
        assert "ig_demo_cancelled" in events
    c.set_decision_advice((opinion(r, 1),))
    r.run()
    assert r.review().assessment.decision.state == "SUSPENDED"
    assert not r.broker.writes
    restored = DemoGuard(r.journal)
    restored.load(NOW)
    assert restored.context("US_TECH_100", NOW)[0]
    assert not restored.context("FRANCE_40", NOW)[0]


def test_flat_read_only_and_strategy_filter(tmp_path, monkeypatch):
    flat = replay(tmp_path / "flat", monkeypatch, pattern="flat")
    flat.controller.set_decision_advice((opinion(flat, 1),))
    assert flat.review().assessment.decision.state == "NO_SIGNAL"
    flat.run()
    assert not flat.broker.writes
    r = replay(tmp_path / "read", monkeypatch, mode=TradingMode.READ_ONLY)
    assert r.review().assessment.decision.state == "DISPLAY_ONLY"
    r.run()
    assert not r.broker.writes
    only = replay(tmp_path / "one", monkeypatch, pattern="double", approved=("trend_follow",))
    assert only.review().idea.strategy == "trend_follow"
    assert only.run().status == "confirmed"
