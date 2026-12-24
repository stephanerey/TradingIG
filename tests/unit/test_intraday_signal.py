"""Checks for the pure 1.1 signals, without account access or external requests."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.domain.analysis import AnalysisCandle, SignalSide
from trading_ig_assistant.services import intraday_signal as engine
from trading_ig_assistant.services.demo_decision import Candidate, Evidence, Frame, evaluate
from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, Minute
from trading_ig_assistant.services.intraday_signal import (
    build_m1_control,
    build_setup,
    depth,
    qualify,
)

CLOSE = datetime(2026, 12, 18, 14, 15, tzinfo=UTC)
EPIC = "CS.D.CFEGOLD.CEF.IP"
MS = timedelta(milliseconds=1)


def minute(t, price):
    bid = AnalysisCandle(t, price, price + D("0.50"), price - D("0.50"), price)
    ask = AnalysisCandle(
        t, price + D("0.1"), price + D("0.60"), price - D("0.40"), price + D("0.1")
    )
    return Minute(EPIC, bid, ask, t + MINUTE + 145 * MS)


def prices(sign=1, closed=CLOSE, history=360):
    return {
        closed + i * MINUTE: minute(closed + i * MINUTE, D(100) + (i + 1) * sign * D("0.005"))
        for i in range(-history, 1)
    }


@pytest.mark.parametrize("sign", [1, -1])
def test_closed_bid_trend_and_executable_levels(sign):
    bars = prices(sign)
    setup, reason = build_setup(bars, CLOSE)
    assert not reason and setup is not None
    assert setup.sign == sign and setup.strategy == "trend_follow" and setup.signal_minutes == 5
    assert setup.low == D("99.898") and setup.high == D("100.102")
    assert setup.atr5 == D("1.020") and setup.atr15 == D("1.070")
    assert setup.m15_ready == setup.signal_ready == CLOSE + 145 * MS
    assert setup.ready == setup.wait_ready == CLOSE + MINUTE + 145 * MS
    assert setup.expires == CLOSE + 5 * MINUTE
    assert setup.invalidation == 100 - sign * setup.atr5
    assert setup.target == 100 + sign * 2 * setup.atr5
    bid, ask = D("100"), D("100.1")
    levels, reason = qualify(setup, bid, ask, setup.ready + MS)
    center = bid if sign == 1 else ask
    assert not reason and levels == {
        "B": (center - sign * D("1.53"), center + sign * D("3.06")),
        "D": (center - sign * D("1.605"), center + sign * D("3.21")),
    }
    assert not qualify(setup, bid, ask, setup.ready)[0]
    assert not qualify(setup, bid, ask, setup.expires)[0]
    assert qualify(setup, bid, ask, setup.expires - MS)[0]
    control, reason = build_m1_control(bars, CLOSE)
    assert control and not reason and control.signal_minutes == 1 and control.sign == sign


def test_revalidate_both_geometries_zone_spread_and_session():
    setup, _ = build_setup(prices(), CLOSE)
    assert setup
    at = setup.ready + MS
    for bid, ask in (
        (D("100.11"), D("100.12")),
        (D(100), D("100.511")),
        (D(100), D(100)),
        (D("99.99"), D("NaN")),
        (D(100), D(99)),
    ):
        assert not qualify(setup, bid, ask, at)[0]
    assert qualify(setup, D(100), D("100.51"), at)[0]
    # B is admissible, but weak reward after spread in D invalidates both.
    assert not qualify(replace(setup, atr15=D("0.1")), D(100), D("100.25"), at)[0]
    night = CLOSE.replace(hour=19, minute=0)
    near_cut = replace(setup, ready=night - MINUTE, expires=night + MINUTE)
    assert qualify(near_cut, D(100), D("100.1"), night - MS)[0]
    assert not qualify(near_cut, D(100), D("100.1"), night)[0]


def test_wait_uses_the_initial_signal_levels_and_timestamp():
    bars = prices()
    assert not build_setup({t: b for t, b in bars.items() if t < CLOSE}, CLOSE)[0]
    wait = bars[CLOSE]
    late = replace(wait, available=CLOSE + 2 * MINUTE - MS)
    setup, _ = build_setup({**bars, CLOSE: late}, CLOSE)
    assert setup and setup.ready == late.available
    assert not qualify(setup, D(100), D("100.1"), late.available - MS)[0]
    assert qualify(setup, D(100), D("100.1"), CLOSE + 2 * MINUTE)[0]
    with pytest.raises(ValueError, match="late"):
        replace(wait, available=CLOSE + 2 * MINUTE)
    for field, level in (("low", setup.invalidation), ("high", setup.target)):
        bid = replace(wait.bid, **{field: level})
        ask = replace(wait.ask, **{field: level + D("0.1")})
        blocked = replace(wait, bid=bid, ask=ask)
        assert not build_setup({**bars, CLOSE: blocked}, CLOSE)[0]


def test_continuous_suffix_and_m15_alignment():
    bars = prices()
    assert depth(bars, CLOSE) == 24
    one_short = prices(history=359)
    assert depth(one_short, CLOSE) == 23
    assert "23/24" in build_setup(one_short, CLOSE)[1]
    t = CLOSE - 60 * MINUTE
    for other in (None, replace(bars[t], epic="X")):
        gap = bars.copy()
        del gap[t]
        if other:
            gap[t] = other
        assert depth(gap, CLOSE) == 3
        assert not build_setup(gap, CLOSE)[0]
        more = prices(closed=CLOSE + 330 * MINUTE, history=390)
        gap.update({k: v for k, v in more.items() if k > CLOSE})
        assert depth(gap, CLOSE + 330 * MINUTE) == 25
    now = CLOSE + 10 * MINUTE
    suffix = prices(closed=now, history=370)
    setup, _ = build_setup(suffix, now)
    assert setup and setup.m15_closed == CLOSE and depth(suffix, now) == 24
    assert setup.m15_ready < setup.signal_ready
    assert build_setup({**suffix, now + MINUTE: minute(now + MINUTE, D(999))}, now)[0] == setup
    assert not build_setup(prices(0), CLOSE)[0]


def test_opposite_m5_signals_are_never_ranked_through_conflict(monkeypatch):
    original = engine.evaluate_technical_strategies

    def both(data, profile):
        trend = next(s for s in original(data, profile) if s.side is SignalSide.BUY)
        return trend, replace(trend, strategy_id="breakout", side=SignalSide.SELL)

    monkeypatch.setattr(engine, "evaluate_technical_strategies", both)
    setup, reason = build_setup(prices(), CLOSE)
    assert setup is None and "contradictoires" in reason


def test_o3_two_m1_cannot_create_a_new_m5_signal():
    # Frozen values from 2026-12-18_duree/operations/operations.csv and
    # the last two M1 BID bars. No local user archive required to run the test.
    t = datetime(2026, 12, 18, 14, 19, tzinfo=UTC)
    prior_bid, bid = D("3641.71"), D("3641.22")
    assert bid < prior_bid
    frame = Frame(
        EPIC,
        t,
        (("trend_follow", "buy"),),
        ((5, "sell"), (15, "sell")),
        (9, 21, 3),
        True,
        D("3642.44") - D("3640.01"),
        D("2.383727"),
    )
    signal = Candidate(
        "O3",
        "trend_follow",
        "buy",
        t,
        t + 5 * MINUTE,
        (D("3640.981627"), D("3641.458373"), D("3638.836273"), D("3645.987455")),
        True,
    )
    assert sum(signal.geometry[:2]) / 2 == bid
    prior = evaluate(
        Evidence("test", 1, "Or", EPIC, "AUTO_DEMO", ("trend_follow",), frame),
        (signal,),
        now=datetime.fromisoformat("2026-12-18T14:19:01.086394+00:00"),
    )
    assert prior.technical == "SELF_CONFIRMED"
    setup, reason = build_setup(
        {t - 2 * MINUTE: minute(t - 2 * MINUTE, prior_bid), t - MINUTE: minute(t - MINUTE, bid)}, t
    )
    assert setup is None and "M5" in reason


def test_buying_a_short_rebound_against_m15_is_blocked():
    # Fictional minute bars. A rebound in the last few M1s leaves the M15 slope negative.
    bars = prices(sign=-1)
    for i in range(13):
        t = CLOSE - (12 - i) * MINUTE
        bars[t] = minute(t, D("100.02") + i * D("0.03"))
    setup, reason = build_m1_control(bars, CLOSE)
    assert setup is None and "contraire" in reason
