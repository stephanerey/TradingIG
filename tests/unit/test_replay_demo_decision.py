"""Chronology and arithmetic controls for the 18 December replay (no user database)."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from scripts.replay_demo_decision import IEN, Pair, _exit, _m5, _realize, _reference, _structure
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, Minute

NOW = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)


def test_reference_csv_counters_and_independent_legacy_hypothesis():
    reference, neutral = _reference()
    assert reference.total() == 200
    assert len({(epic, at) for _, at, epic, *_ in reference}) == 168
    assert Counter((decision, rank is None) for *_, rank, decision in reference.elements()) == {
        ("no_trade", True): 90,
        ("watch", False): 101,
        ("no_trade", False): 9,
    }
    assert neutral == {"buy": 9, "sell": 2}


def _pair(t, price=100, low=100, high=100, *, late=False, run="a"):
    bid = AnalysisCandle(t, D(price), D(high), D(low), D(price))
    ask = AnalysisCandle(t, D(price + 1), D(high + 1), D(low + 1), D(price + 1))
    seen = t + MINUTE
    return Pair(Minute(IEN, bid, ask, seen + timedelta(seconds=int(late))), seen, run)


def test_m5_never_fills_a_hole_or_crosses_a_session_or_reads_a_future_observation():
    bars = {
        NOW - MINUTE * i: _pair(NOW - MINUTE * i, 200 - i, 200 - i, 200 - i)
        for i in range(120, 0, -1)
    }

    def trend():
        return _m5(bars, NOW, NOW, 120, (9, 21, 3))

    assert trend() == "buy"
    bars[NOW] = _pair(NOW)
    assert trend() == "buy"
    prior = NOW - MINUTE
    bars[prior] = _pair(prior, 199, 199, 199, late=True)
    assert trend() == "unknown"
    assert bars[prior].quote(NOW) is None
    bars[prior] = _pair(prior, 199, 199, 199, run="b")
    assert trend() == "unknown"
    bars[prior] = replace(bars[prior], run="a")
    del bars[NOW - 12 * MINUTE]
    assert trend() == "unknown"


@pytest.mark.parametrize(
    ("direction", "lo", "hi", "expected", "net"),
    (
        ("BUY", 99, 102, "LIMIT", D("0.90")),
        ("BUY", 98, 102, "AMBIGUOUS", None),
        ("SELL", 98, 101, "STOP", D("-2.10")),
        ("SELL", 97, 101, "AMBIGUOUS", None),
    ),
)
def test_exit_uses_bid_for_long_ask_for_short_and_never_chooses_between_two_touches(
    direction, lo, hi, expected, net
):
    bars = {
        NOW - MINUTE: _pair(NOW - MINUTE),
        NOW: _pair(NOW),
        NOW + MINUTE: _pair(NOW + MINUTE, 100, lo, hi),
    }
    buy = direction == "BUY"
    position = SimpleNamespace(
        direction=OrderDirection(direction),
        level=D(101 if buy else 100),
        size=D("1"),
        stop_level=D(98 if buy else 102),
        limit_level=D(102 if buy else 98),
    )
    ticket = SimpleNamespace(fx_rate=None, commission_cost=D("0.10"))
    state, available, pnl = _exit(bars, NOW, NOW + MINUTE * 3, position, ticket, D(1))
    assert (state, available, pnl) == (expected, NOW + MINUTE * 2, net)
    assert _exit(bars, NOW, NOW + MINUTE * 2, position, ticket, D(1))[0] == "CENSORED"
    bars[NOW] = _pair(NOW, 100, 97, 102)
    assert _exit(bars, NOW, NOW + MINUTE * 3, position, ticket, D(1))[0] == "PARTIAL_BOTH"


def test_realized_drawdown_excludes_unverifiable_outcomes():
    ledger = [D(100), D(100), D(0)]
    for pnl in (D(2), None, D(-5), D(-2), D(10), D(-4)):
        _realize(ledger, pnl)
    assert ledger == [D(101), D(105), D(7)]


@pytest.mark.parametrize("side", ["buy", "sell"])
def test_structural_comparison_precedes_signal_and_charges_spread_once(side):
    row = {
        "at": NOW.isoformat(),
        "epic": IEN,
        "side": side,
        "recorded_spread": "1",
        "invalidation": D(94 if side == "buy" else 106),
        "target": D(108 if side == "buy" else 92),
    }
    bars = {NOW - MINUTE * i: _pair(NOW - MINUTE * i, 100, 97, 104) for i in range(2, 22)}
    bars[NOW - 21 * MINUTE] = _pair(NOW - 21 * MINUTE, 100, 95, 106)
    # Neither the signal candle nor the previous bar outside the window nor the future
    # can supply any structural extreme.
    for i in (0, 1, 22):
        bars[NOW - i * MINUTE] = _pair(NOW - i * MINUTE, 100, 85, 115)
    observed = _structure(bars, NOW, row)
    assert observed["status"] == "COMPARABLE"
    assert (observed["support"], observed["resistance"]) == (95, 106)
    assert observed["structural"]["gross_ratio"] == (D(5) / 6 if side == "buy" else D(4) / 7)
    assert _structure(bars, NOW, dict(row, recorded_spread="2"))["status"] == "SPREAD_MISMATCH"
    t = NOW - 4 * MINUTE
    bars[t] = _pair(t, run="other")
    assert _structure(bars, NOW, row)["status"] == "INCOMPLETE_SERIES"
    del bars[t]
    assert _structure(bars, NOW, row)["status"] == "INCOMPLETE_SERIES"
