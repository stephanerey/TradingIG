"""Paired, time-causal trajectories. Pure synthetic candles only, no order adapter."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.domain.analysis import AnalysisCandle, SignalSide
from trading_ig_assistant.services.historical_timeframe_comparison import (
    MINUTE,
    Minute,
    exit_trade,
    observations,
    outcome,
    stats,
)

T = datetime(2026, 12, 17, 7, 0, tzinfo=UTC)
EPIC = "TEST.SERIES"


def minute(i, price, high=None, low=None, *, spread="0.2", epic=EPIC):
    t = T + i * MINUTE
    p, w = D(price), D(spread)
    h = p + 2 if high is None else D(high)
    floor = p - 2 if low is None else D(low)
    return Minute(
        epic, AnalysisCandle(t, p, h, floor, p), AnalysisCandle(t, p+w, h+w, floor+w, p+w),
        t + MINUTE + timedelta(milliseconds=60),
    )


def history(n=24, sign=1):
    return {T + i * MINUTE: minute(i, 100 + sign * D("0.2") * i) for i in range(n)}


def sample(sign=1):
    # The actual Scanner computes direction and levels, including expiry.
    data = history(sign=sign)
    obs, = observations(data, 1).values()
    assert obs.signals and obs.signals[0].side == (
        SignalSide.BUY if sign > 0 else SignalSide.SELL
    )
    for i in range(24, 27):
        data[T + i * MINUTE] = minute(i, obs.bid_close + sign * D(".1"))
    return data, obs


def test_three_resolutions_aggregate_ohlc_and_recalculate_real_indicators():
    bars = history(360)
    end = T + 360 * MINUTE
    m1, m5, m15 = (observations(bars, step) for step in (1, 5, 15))
    assert [len(r) for r in (m1, m5, m15)] == [337, 49, 1]
    assert [r[end].atr14 for r in (m1, m5, m15)] == [4, D("4.8"), D("6.8")]
    assert len({r[end].bid_close for r in (m1, m5, m15)}) == 1
    assert all(r[end].available > end for r in (m1, m5, m15))
    changed = dict(bars)
    changed[T + 359 * MINUTE] = minute(359, "500")
    assert observations(changed, 5)[end - 5 * MINUTE] == m5[end - 5 * MINUTE]
    del changed[T + 10 * MINUTE]
    assert observations(changed, 15) == {}


def test_series_never_accepts_another_epic_late_or_crossed_price():
    good = history()
    row = good[T]
    with pytest.raises(ValueError):
        replace(row, available=T + MINUTE * 2)
    with pytest.raises(ValueError):
        replace(row, ask=replace(row.ask, close=D("99")))
    with pytest.raises(ValueError):
        replace(row, ask=replace(row.ask, timestamp_utc=T + MINUTE))
    with pytest.raises(ValueError):
        observations({**good, T: replace(row, epic="OTHER")}, 1)


@pytest.mark.parametrize("sign", [1, -1])
def test_confirmation_waits_for_receipt_before_filling_and_never_charges_spread_twice(sign):
    data, obs = sample(sign)
    entry = obs.end + 2 * MINUTE
    opening = data[entry].bid.open
    signal = obs.signals[0]
    target = signal.target
    data[entry] = (minute(26, opening, high=target) if sign > 0
                   else minute(26, opening, low=target))
    trade = outcome(data, obs)
    assert trade.entry_at == entry and trade.reason == "limit"
    # Both sides have an executable distance of 7.9 - .2 and .06 extra costs.
    assert trade.size == D(1) / D("4.36")
    assert trade.net == D("7.64") * trade.size
    assert trade.end == data[entry].available


def test_short_uses_observed_ask_to_close_instead_of_bid():
    data, obs = sample(-1)
    entry = obs.end + MINUTE * 2
    signal = obs.signals[0]
    # The BID on the following bar touches the graphical target but the ASK
    # never reaches the translated target because the spread widened.
    at = entry + MINUTE
    data[at] = minute(27, data[entry].bid.open, low=signal.target, spread="1")
    assert outcome(data, obs).reason == "censored"
    data[at] = minute(27, data[entry].bid.open, low=signal.target)
    assert outcome(data, obs).reason == "limit"


def test_rejects_non_positive_economics_missing_and_out_of_zone_entries():
    data, obs = sample()
    t = obs.end + MINUTE * 2
    assert outcome(data, obs).reason == "censored"
    data[t] = minute(26, obs.bid_close, spread="8")
    assert outcome(data, obs).reason == "non_positive_net_or_risk"
    data[t] = minute(26, obs.bid_close, spread="0")
    assert outcome(data, obs).reason == "no_positive_spread"
    data[t] = minute(26, obs.bid_close + 5)
    assert outcome(data, obs).reason == "outside_at_open"
    del data[t]
    assert outcome(data, obs).reason == "missing_before_entry"


def test_confirmation_expiry_foreign_epic_and_invalidation_before_entry():
    data, obs = sample()
    data[obs.end] = minute(24, obs.bid_close, low=obs.signals[0].invalidation)
    assert outcome(data, obs).reason == "level_touched_before_entry"
    for i in range(24, 29):
        data[T + i * MINUTE] = minute(i, obs.bid_close)
    assert outcome(data, obs).reason == "no_confirmation"
    data[T + 27 * MINUTE] = minute(27, obs.bid_close + D(".1"))
    assert outcome(data, obs).reason == "late_confirmation"
    data[T + 27 * MINUTE] = minute(27, obs.bid_close, epic="OTHER")
    with pytest.raises(ValueError):
        outcome(data, obs)


@pytest.mark.parametrize("sign", [1, -1])
def test_both_touched_report_ambiguity_stop_drawdown_and_censored_day(sign):
    data, obs = sample(sign)
    t = obs.end + MINUTE * 2
    assert stats(data, [obs])["days_with_censoring"] == 1
    data[t] = minute(26, data[t].bid.open, high=130, low=70)
    report = stats(data, [obs, obs])
    assert report["episodes"] == 1 and report["overlapping_closes"] == 1
    assert report["closed"] == report["ambiguous"] == 1
    assert report["mean_per_closed"] == report["mean_per_complete_day"] == -1
    assert report["max_drawdown_units"] == 1


def test_gap_beyond_stop_can_exceed_fixed_risk_and_duration_is_fifteen_minutes():
    data, obs = sample()
    signal = obs.signals[0]
    t = obs.end + 2 * MINUTE
    for i in range(27, 41):
        data[T + i * MINUTE] = minute(i, obs.bid_close)
    result = exit_trade(data, signal, t)
    assert result.reason == "duration" and result.end == data[t + 14 * MINUTE].available
    data[t + MINUTE] = minute(27, signal.invalidation - 1)
    result = exit_trade(data, signal, t)
    assert result.reason == "stop_open" and result.net < -1
