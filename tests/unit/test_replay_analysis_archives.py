"""Archive scope and actual plan checks on entirely synthetic, timestamped evidence."""
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from scripts.replay_analysis_cases import archive
from scripts.replay_plan_activations import _snapshot, activations, classify
from scripts.replay_timeframes import load
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_plans import ContractTerms, MarketQuote
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.services.market_plan_journal import plan_event
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
)
from trading_ig_assistant.services.market_plan_simulation import simulation_portfolio
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

T = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
M = timedelta(minutes=1)
MARKET = CanonicalUnderlyingId.FRANCE_40
EPIC = "IX.D.CAC.IMF.IP"


def test_repeated_revisions_same_plan_different_accounts_and_overnight():
    def event(t, owner, decision, origin="technical"):
        fields = {"market": MARKET.value, "reference_epic": EPIC, "plan_id": "same",
                  "origin": origin, "decision": decision}
        return t.isoformat(), owner, MARKET.value, json.dumps({"plan": fields, "snapshot": {}})

    records = [
        event(T - timedelta(days=1), "prior", "ACTIVE"),
        event(T, "one", "ACTIVE", "ai"), event(T, "one", "ACTIVE"),
        event(T, "two", "ACTIVE"), event(T, "prior", "ACTIVE"),
        event(T + M, "one", "ACTIVE"), event(T + M, "two", "CONDITIONAL"),
        event(T + M * 2, "two", "ACTIVE"), event(T + timedelta(days=1), "one", "ACTIVE"),
    ]
    assert [row[1] for row in activations(records)] == [
        "first", "first", "continued", "continued", "return",
    ]


def _active():
    candles = tuple(Candle(
        T - i*M, D(100), D(115 if i == 45 else 101), D(95 if i == 45 else 99), D(100),
    ) for i in range(120, 0, -1))

    def observe(when, bars):
        bid = bars[-1].close
        return build_market_snapshot(
            market=MARKET, reference_epic=EPIC, as_of_utc=when, m1_candles=bars,
            quote=MarketQuote(EPIC, bid, bid + D(".1"), when, when, "fixture"),
            market_status="TRADEABLE", news_coverage_current=True,
            sentiment=score_market_sentiment(MARKET, (), as_of_utc=when, calendar_covered=True),
        )

    initial = build_market_plans(observe(T, candles))
    last = Candle(T, D(100), D(101), D(95), D("95.15"))
    at = T + M
    observed = observe(at, (*candles, last))
    plan, = (p for p in build_market_plans(observed, initial) if p.decision == "ACTIVE")
    event = plan_event("synthetic", plan, observed)
    return plan, last, event.payload["snapshot"]


def test_reprice_only_receipts_known_then_no_fabricated_missing_contract():
    plan, last, s = _active()
    at = T + M
    snapshot = _snapshot(plan, at, s, (last,))
    assert classify(plan, snapshot, at)[0] == "insufficient_evidence"
    assert classify(plan, replace(snapshot, event_risk=EventRisk.UNKNOWN), at) == (
        "blocked", "EVENT_RISK",
    )
    assert classify(plan, replace(snapshot, market_status="EDITS_ONLY"), at) == (
        "blocked", "MARKET_NOT_TRADEABLE",
    )
    future = dict(s, quote=dict(s["quote"], received_at_utc=(at + M).isoformat()))
    with pytest.raises(ValueError):
        _snapshot(plan, at, future, (last,))
    with pytest.raises(ValueError):
        _snapshot(plan, at, dict(s, epic="OTHER"), (last,))

    # Positive control from actual structure and retest, never an injected candidate.
    term = ContractTerms(
        EPIC, ProductType.CASH_OR_DFB, quote=snapshot.quote, currency="EUR",
        minimum_size=D(1), point_value=D(1), price_scale_verified=True,
        commission_per_unit_per_side=D(".1"), slippage_points_per_side=D(".1"),
        financing_cost=D(".1"), followed=True, source_market=MARKET,
        conversion_rate=D(1), conversion_currency="EUR", tradeable=True,
        account_accessible=True, verified_cfd=True,
    )
    assert classify(
        plan, snapshot, at, contracts=(term,), portfolio=simulation_portfolio(D(10000), "EUR")
    ) == ("possible", "SIMULATION_READY")


def test_archive_refuses_creation_and_only_opens_read_only(tmp_path):
    import sqlite3

    path = tmp_path / "synthetic.db"
    with pytest.raises(sqlite3.OperationalError), archive(path):
        pytest.fail("A missing archive must never be created")
    assert not path.exists()
    path.touch()
    with archive(path) as db:
        assert db.execute("PRAGMA query_only").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0


def test_exclude_late_crossed_or_duplicated_data_without_repair():
    class Reader:
        def execute(self, query, args):
            assert query.strip().startswith("SELECT")
            assert args[:2] == ("scope", EPIC)
            if "JOIN" not in query:
                return [("bid", 3), ("ask", 3)]
            return self.rows

    source = Reader()

    def row(t, ask, lag):
        receipt = (t + M + timedelta(seconds=lag)).isoformat()
        return (t.isoformat(), "100", "100", "100", "100", *([ask] * 4), receipt, receipt)

    good = row(T, "101", 1)
    source.rows = [good, row(T + M, "101", 60), row(T + M * 2, "99", 1)]
    args = (source, "scope", EPIC, "2026-12-17T00:00:00", "2026-12-17T23:00:00")
    minutes, covered = load(*args)
    assert list(minutes) == [T]
    assert covered["late"] == covered["invalid"] == 1
    source.rows = [good, good]
    with pytest.raises(ValueError):
        load(*args)


def test_published_replay_evidence_reconciles_distinct_populations():
    from collections import Counter
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "docs/codex/tasks/2026-12-18_analyse-simulation"

    def read(name):
        text = (root / f"{name}.json").read_text(encoding="utf-8-sig")
        for field in ("account_ref", "account_id", "snapshot_id", "plan_id", "session_id"):
            assert f'"{field}":' not in text
        return json.loads(text)

    cases = read("cases")
    france = cases["observed"]["france_m1"]
    for row in france:
        assert row["bar_close_utc"] == row["signal_utc"]
        assert row["signal_utc"] <= row["bar_received_utc"] <= row["evaluation_utc"]
        if row["side"] == "sell":
            assert row["score"] == "72.06" and row["recorded"] == "watch"
            assert round(D(row["target_net_before_slippage"]), 6) == D("-2.098370")
    assert Counter(row["side"] for row in france) == {"flat": 4, "sell": 2}
    assert cases["observed"]["ien"]["recorded"] == {"no_trade": 262}
    assert cases["hypothetical_only"]["simulation"] == {"candidate": 102, "watch": 160}

    report = read("activations")
    seen = set()
    first = Counter()
    for row in report["activation_history"]:
        assert row["observed_utc"] <= row["received_utc"] <= row["at_utc"] < row["valid_until_utc"]
        key = row["ordinal"]
        if key not in seen:
            assert row["transition"] == "first" and row["first_in_window"]
            first[row["assessment"]] += 1
        else:
            assert row["transition"] == "return" and not row["first_in_window"]
        seen.add(key)
    assert len(seen) == 56 and len(report["activation_history"]) == 695
    assert first == {"blocked": 39, "insufficient_evidence": 17}

    study = read("timeframes")
    assert set(study["no_paired_m1"]) == {"EN.D.CL.FWE3.IP", "IX.D.NASDAQ.IEN.IP"}
    for series in study["normalized_risk_only"]:
        assert series["epic"] not in study["no_paired_m1"]
        frames = series["resolutions"]
        assert len({frame["matched"]["ready"] for frame in frames.values()}) == 1
        for frame in frames.values():
            for sample in frame.values():
                assert sample["episodes"] == sample["not_entered"] + sample["entered"]
                assert sum(sample["non_entries"].values()) == sample["not_entered"]
                assert sample["entered"] == sample["closed"] + sample["censored"]
                assert sum(sample["exits"].values()) == sample["closed"]
                net = D(sample["realized_net_units"])
                assert net / sample["closed"] == D(sample["mean_per_closed"])
