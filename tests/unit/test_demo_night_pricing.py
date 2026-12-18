"""Actual instrument metadata with synthetic PRICE, closed bars and isolated portfolios."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D

import pytest
from test_cfd_fx_quote import _night_eur_usd
from test_demo_night_cfd_details import DEMO, GOLD, IEN, OIL, night_cfd_details
from test_market_plan_simulation import ESTIMATE, PORTFOLIO, _scenario
from test_scanner_exact_cfd import _watch
from test_workspace_cfd_price_scope import ACCOUNT, _conversion_tick, _restore, _tick
from test_workspace_cfd_price_scope import feed as feed

from trading_ig_assistant.adapters.ig_manual_demo import IGManualDemoAdapter
from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.cfd_fx_quote import EUR_USD_EPIC
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.app.projections.market_plan_inputs import terms_by_market
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, ChartCandleUpdate
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import (
    DemoQuote,
    ManualDemoError,
    ManualDemoExecution,
)
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_plan_simulation import simulate_plan
from trading_ig_assistant.services.technical_research_journal import TechnicalResearchRecorder
from trading_ig_assistant.ui.pages.plan_evidence import qualification_text

_EXPECTED = {
    GOLD: "ig_fr_spot_gold_cfd_fee_per_unit_per_side",
    IEN: "ig_fr_cash_index_cfd_fee_per_unit_per_side",
    OIL: "ig_fr_light_crude_future_cfd_fee_per_unit_per_side",
}


def _night(feed, monkeypatch, epic):
    runtime, owner, _, _, _, clock = feed
    gateway = owner.adapter._http_client
    original = gateway._details

    def details(code, *, full=True):
        if code == EUR_USD_EPIC:
            return _night_eur_usd().raw
        if code == epic:
            return night_cfd_details(code)
        return original(code, full=full)

    monkeypatch.setattr(gateway, "_details", details)
    sink, rows = _restore(feed, (epic,))
    now = clock[0]
    amount = Amount(D("1000"), "EUR", DataProvenance("test", now, now, "demo", Availability.READY))
    header = AccountHeaderVM(
        runtime.generation_id, owner.current_account_id, "demo", "CFD", "AUTO",
        amount, None, None, None, None, 0, "connected", "live", "ready", now,
    )
    assert runtime.publish_account_header(header)
    return sink, rows[epic], gateway


def _preflight(feed, journal, epic, row, strategies):
    runtime, owner, _, _, _, clock = feed
    # No submission method is invoked. The transport rejects anything other than GET.
    base = ManualDemoExecution(
        IGManualDemoAdapter(owner.adapter, ACCOUNT), ACCOUNT, journal, lambda: None,
        now=lambda: clock[0], opening_authorized=lambda: True, mutation_authorized=lambda: True,
        fx_quote=lambda code: runtime.read_cfd_fx_quote(runtime.generation_id, owner, "EUR", code),
        portfolio_preferences=AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC, approved_strategies=strategies,
        ),
    )
    def price():
        return runtime.read_scanner_cfd_quote(runtime.generation_id, owner, epic, row.currency)

    preflight = base.for_scanner_cfd(
        epic, currency=row.currency, quote=price, allow_published_fee=True,
    )
    return preflight


@pytest.mark.parametrize("epic", (GOLD, IEN, OIL))
def test_demo_full_scanner_and_read_only_preflight(feed, monkeypatch, tmp_path, epic):
    runtime, owner, _, _, _, clock = feed
    sink, row, gateway = _night(feed, monkeypatch, epic)
    config = AppConfig()
    now = clock[0]
    config.trading_preferences = replace(config.trading_preferences, public_watch=True)
    config.set_followed_epics(DEMO, owner.current_account_id, (epic,))
    store = SQLiteStore(tmp_path / "night.sqlite")
    scanner = ScannerSessionController(
        runtime, IGProductMarketBindingRegistry(()), config,
        reference_epics=(GOLD,) if epic == GOLD else (), now_provider=lambda: now,
        research_recorder=TechnicalResearchRecorder(store),
    )
    scanner.set_market_watch_snapshot(_watch())
    market = night_cfd_details(epic)["snapshot"]
    bid, ask = market["bid"], market["offer"]
    sink.on_quote(replace(
        _tick(epic, bid), offer=ask, raw={"DELAY": "0", "CURRENCY0": row.currency},
    ))
    if row.currency == "USD":
        sink.on_quote(_conversion_tick(factor=1))

    ingest = scanner.ingest_chart_update if epic == GOLD else scanner.ingest_product_chart_update
    for i in range(31):
        at = now - timedelta(minutes=30 - i)
        price = D(str(bid)) - 30 + i
        ingest(ChartCandleUpdate(
            epic, "1MINUTE", int(at.timestamp() * 1000), end_of_candle=i < 30,
            raw={"BID_OPEN": str(price), "BID_LOW": str(price - 1),
                 "BID_HIGH": str(price + 1), "BID_CLOSE": str(price + D("0.5"))},
        ))
    journal = JournalEventRepository(store)
    results = [event.payload for event in journal.list_events()
               if event.payload.get("signal", {}).get("side") == "buy"]
    assert results
    audit = results[-1]["input_audit"]
    assert audit["series_epic"] == epic and not audit["cost_issues"]
    assert audit["fee_source"] == _EXPECTED[epic]
    assert D(audit["fee_per_unit_per_side"]) == 0
    assert (audit["fx_rate"] is not None) == (row.currency == "USD")
    assert "MISSING_EXECUTION_COST" not in results[-1]["scanner"]["reason_codes"]
    assert runtime.read_scanner().execution_rows[0].ranking_score is not None

    preflight = _preflight(feed, journal, epic, row, ("breakout",))

    def prepare():
        return preflight.prepare_scanner_open(
            "TIGD" + "0" * 24, "BUY", signal_id="scanner:breakout:1",
            entry_band=(D(str(bid)), D(str(ask))), stop_level=D(str(ask)) - 8,
            target_level=D(str(ask)) + 18,
        )

    if epic == OIL:
        # EUR 8 stop + 6 spread reserve + 1 slippage exceeds the EUR 10
        # test-account budget. The fee has been resolved before this check.
        with pytest.raises(ManualDemoError, match="error.risk"):
            prepare()
        assert set(gateway.methods) == {"GET"}
        return
    ticket = prepare()
    assert ticket.commission.source == _EXPECTED[epic]
    assert ticket.estimated_net_target_gain > ticket.estimated_loss_at_stop > 0
    assert set(gateway.methods) == {"GET"}


@pytest.mark.parametrize("sign", (1, -1))
@pytest.mark.parametrize("epic,market", (
    (GOLD, CanonicalUnderlyingId.SPOT_GOLD), (IEN, CanonicalUnderlyingId.US_TECH_100),
    (OIL, CanonicalUnderlyingId.US_CRUDE),
))
def test_simulation_currency_and_risk(feed, monkeypatch, epic, market, sign):
    _, row, _ = _night(feed, monkeypatch, epic)
    plan, snapshot = _scenario(market, sign)
    quote = replace(snapshot.quote, epic=epic)
    snapshot = replace(snapshot, reference_epic=epic, quote=quote)
    plan = replace(plan, reference_epic=epic)
    now = snapshot.as_of_utc
    config = AppConfig()
    fx = DemoQuote(D("1.034"), D("1.035"), now, now)

    def simulate(rate=fx):
        contracts = terms_by_market(
            config, (row,), {epic: quote}, "EUR", environment=DEMO, followed=(epic,),
            account_type="CFD", eur_usd=rate, as_of_utc=now,
        )[market]
        return simulate_plan(plan, snapshot, contracts, portfolio=PORTFOLIO, as_of_utc=now)

    assert simulate().reason == "TRADING_COSTS_UNKNOWN"
    config.trading_preferences = replace(
        config.trading_preferences, plan_estimates=((market, ESTIMATE),),
    )
    result = simulate()
    assert result.reason == "SIMULATION_READY", result
    assert result.ticket.intent.product_id == epic
    assert result.assessment.terms.commission_source == _EXPECTED[epic]
    assert result.assessment.currency == "EUR"
    assert abs(result.ticket.estimated_loss - result.risk.estimated_loss_reference) < D("1e-22")
    assert "Manquant" not in qualification_text(result.assessment.terms, False)
    if row.currency == "USD":
        assert "EUR/USD" in result.detail
        assert result.ticket.point_value == (D(1) / fx.bid) * D("1.008")
        assert simulate(None).reason == "CURRENCY_MISMATCH"
        stale = now - timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
        assert simulate(replace(fx, observed_at_utc=stale)).reason == "CURRENCY_MISMATCH"
        assert simulate(replace(fx, received_at_utc=now + timedelta(seconds=1))).ticket is None
        assert result.ticket.reward_risk_ratio >= 1
        assert result.ticket.estimated_gain < (
            result.assessment.economics.reward_points * row.min_size / fx.offer
        )
    else:
        assert result.ticket.point_value == 1 and simulate(None).ticket


# 18 Dec 2026 00:15–00:39 UTC, IEN PRICE only. Each row has BID OHLC, ASK close.
# No initial partial minute, no substitution from the IFD reference chart.
_IEN_PRICE = (
    (27175.2, 27182.4, 27163.2, 27168.8, 27171.3),
    (27168.7, 27186.2, 27167.5, 27184.7, 27187.2),
    (27184.8, 27187.5, 27181.0, 27183.7, 27186.2),
    (27181.8, 27186.9, 27176.2, 27186.0, 27188.5),
    (27186.2, 27194.9, 27180.7, 27187.3, 27189.8),
    (27187.5, 27197.2, 27184.2, 27186.4, 27188.9),
    (27185.2, 27190.2, 27176.0, 27177.9, 27180.4),
    (27178.2, 27178.2, 27156.0, 27161.5, 27164.0),
    (27161.4, 27162.5, 27146.8, 27154.8, 27157.3),
    (27154.7, 27163.2, 27151.3, 27161.5, 27164.0),
    (27161.4, 27167.3, 27156.5, 27166.2, 27168.7),
    (27166.2, 27166.2, 27154.7, 27159.3, 27161.8),
    (27159.4, 27167.9, 27158.5, 27164.7, 27167.2),
    (27164.8, 27176.5, 27163.5, 27176.5, 27179.0),
    (27176.7, 27184.8, 27173.7, 27180.4, 27182.9),
    (27180.5, 27182.3, 27169.8, 27181.9, 27184.4),
    (27181.8, 27181.8, 27168.7, 27169.7, 27172.2),
    (27169.5, 27180.3, 27168.2, 27177.9, 27180.4),
    (27178.0, 27184.8, 27174.5, 27183.8, 27186.3),
    (27183.2, 27185.7, 27176.5, 27178.5, 27181.0),
    (27178.4, 27183.7, 27164.2, 27164.5, 27167.0),
    (27164.7, 27167.3, 27159.5, 27163.8, 27166.3),
    (27163.7, 27179.4, 27161.9, 27179.4, 27181.9),
    (27178.3, 27189.3, 27175.0, 27189.2, 27191.7),
    (27189.0, 27194.4, 27184.5, 27191.5, 27194.0),
)


@pytest.mark.parametrize("count", (24, 25))
def test_ien_replay_closed_price_to_read_only_preflight(feed, monkeypatch, tmp_path, count):
    # Anchor at the fixture clock, preserve cadence, use the neutral watch fixture
    # and controlled FX. Never include the following minute in the input.
    runtime, owner, _, _, _, clock = feed
    sink, row, gateway = _night(feed, monkeypatch, IEN)
    now = clock[0]
    config = AppConfig()
    config.trading_preferences = replace(config.trading_preferences, public_watch=True)
    config.set_followed_epics(DEMO, owner.current_account_id, (IEN,))
    store = SQLiteStore(tmp_path / "ien.sqlite")
    scanner = ScannerSessionController(
        runtime, IGProductMarketBindingRegistry(()), config,
        reference_epics=(), now_provider=lambda: now,
        research_recorder=TechnicalResearchRecorder(store),
    )
    scanner.set_market_watch_snapshot(_watch())
    closed = _IEN_PRICE[:count]
    bid, ask = closed[-1][-2:]
    sink.on_quote(replace(
        _tick(IEN, bid), offer=ask, raw={"DELAY": "0", "CURRENCY0": "USD"},
    ))
    sink.on_quote(replace(
        _conversion_tick(factor=1),
        raw={"DELAY": None, "CURRENCY0": "USD", "DLG_FLAG": "DEAL         "},
    ))
    # Append only a placeholder close to drive the trailing-candle exclusion.
    for i, (op, high, low, close, _) in enumerate((*closed, (bid,) * 5)):
        at = now - timedelta(minutes=count - i)
        scanner.ingest_product_chart_update(ChartCandleUpdate(
            IEN, "1MINUTE", int(at.timestamp() * 1000), end_of_candle=i < count,
            raw={"BID_OPEN": str(op), "BID_LOW": str(low),
                 "BID_HIGH": str(high), "BID_CLOSE": str(close)},
        ))
    journal = JournalEventRepository(store)
    results = [e.payload for e in journal.list_events()
               if e.payload.get("closed_candle_window", {}).get("used_closed_candles") == count
               and e.payload.get("signal", {}).get("side") == "buy"]
    strategies = ("pullback", "trend_follow")
    assert len(results) == 2
    assert {p["signal"]["strategy_id"] for p in results} == set(strategies)
    preflight = _preflight(feed, journal, IEN, row, strategies)
    def prepare(signal):
        return preflight.prepare_scanner_open(
            "TIGD" + "0" * 24, "BUY", signal_id=signal["signal_id"],
            entry_band=tuple(map(D, signal["entry_zone"])),
            stop_level=D(signal["invalidation"]), target_level=D(signal["target"]),
        )

    for result in results:
        signal = result["signal"]
        assert result["scanner"]["recommendation"] == "candidate"
        assert D(result["scanner"]["ranking_score"]) == D("77.94")
        assert not result["input_audit"]["cost_issues"]
        assert D(str(ask)) > D(signal["entry_zone"][1])
        with pytest.raises(ManualDemoError, match="error.outside_entry"):
            prepare(signal)

    # Separate positive control. A fictitious retracement puts the ASK at the
    # centre of the original band without altering spread, signal or thresholds.
    sink.on_quote(replace(
        _tick(IEN, bid - 2.5), offer=bid, raw={"DELAY": "0", "CURRENCY0": "USD"},
    ))
    ticket = prepare(results[0]["signal"])
    assert ticket.size == D("0.2")
    assert ticket.estimated_net_target_gain > ticket.estimated_loss_at_stop > 0
    assert set(gateway.methods) == {"GET"}
