from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_plans import (
    ContractAssessmentStatus,
    ContractTerms,
    MarketPlan,
    MarketPlanDecision,
    MarketPlanScenario,
    MarketQuote,
    MarketTriggerOperator,
)
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType
from trading_ig_assistant.services.market_plan_service import (
    assess_contract,
    build_level_plan,
    build_market_plans,
    build_market_snapshot,
    compare_contracts,
    update_market_plan,
)

_MARKET = CanonicalUnderlyingId.FRANCE_40
_EPIC = "IX.D.CAC.IMF.IP"
_NOW = datetime(2026, 12, 15, 7, 27, tzinfo=UTC)
_D = Decimal
_BASE_PRICE = _D(100)


def _quote(bid: str, ask: str, at: datetime = _NOW, epic: str = _EPIC) -> MarketQuote:
    return MarketQuote(epic, _D(bid), _D(ask), at, at, "fixture:exact-quote")


def _candles(now: datetime, count: int, *, base: Decimal = _BASE_PRICE) -> tuple[Candle, ...]:
    # Known price motion without any technical scanner result.
    start = now.replace(second=0, microsecond=0) - timedelta(minutes=count)
    candles = []
    for index in range(count):
        price = base + _D(index % 40) / _D(10)
        candles.append(Candle(
            start + timedelta(minutes=index),
            price, price + _D("0.15"), price - _D("0.15"), price + _D("0.05"),
        ))
    return tuple(candles)


def _snapshot(quote, *, candles=None, sentiment=None, news_coverage_current=False):
    return build_market_snapshot(
        market=_MARKET, reference_epic=_EPIC, as_of_utc=quote.received_at_utc,
        m1_candles=candles if candles is not None else _candles(quote.received_at_utc, 1),
        quote=quote, sentiment=sentiment, news_coverage_current=news_coverage_current,
    )


def _plan(*, side=SignalSide.BUY, zone=("8229.61", "8230.19"), stop="8227.04", target="8235.62"):
    return MarketPlan(
        "france-0827", _MARKET, _EPIC, side, MarketPlanScenario.BREAKOUT_RETEST,
        ChartPriceBasis.BID, _NOW, _NOW + timedelta(minutes=5),
        _D(zone[0]), _D(zone[1]), _D(stop), _D(target), _D(zone[0]),
        trigger_confirmed=True,
    )


def _terms(quote):
    return ContractTerms(
        quote.epic, ProductType.CASH_OR_DFB, quote, currency="EUR", minimum_size=_D(1),
        point_value=_D(1), commission_per_unit_per_side=_D(0), slippage_points_per_side=_D(0),
        financing_cost=_D(0), account_accessible=True, tradeable=True, price_scale_verified=True,
        source_market=_MARKET,
    )


def _sentiment(at, *, risk, hold=None, last_hold_end=None):
    return MarketSentiment(
        _MARKET, at, SentimentHorizon.INTRADAY, None, DirectionalBias.UNKNOWN,
        "unknown", "unknown", risk, "hold" if hold else "clear", hold, None, False, (),
        calendar_covered=True, last_hold_end_utc=last_hold_end,
    )


def test_0827_rejects_the_price_even_with_bid_in_zone_and_reuses_the_revision():
    plan = _plan()
    quote = _quote("8230.10", "8232.60")
    rejected = update_market_plan(plan, _snapshot(quote))
    assert rejected.decision is MarketPlanDecision.REJECT_AT_PRICE
    assert rejected.reason == "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE"
    assert rejected.zone_low <= quote.bid <= rejected.zone_high
    assert rejected.economics.entry == _D("8232.60")
    assert rejected.economics.risk_points == _D("5.56")
    assert rejected.economics.reward_points == _D("3.02")
    assert rejected.economics.reward_risk.quantize(_D("0.01")) == _D("0.54")
    assert rejected.economics.economic_limit == _D("8231.33")
    assert "SPREAD_NARROWS_IN_ZONE" in rejected.review_when

    later = _NOW + timedelta(seconds=1)
    still_rejected = update_market_plan(rejected, _snapshot(_quote("8230.11", "8232.61", later)))
    assert still_rejected.revision == rejected.revision
    assert still_rejected.economics.entry == _D("8232.61")
    active = update_market_plan(rejected, _snapshot(_quote("8230.10", "8231.00", later)))
    assert active.decision is MarketPlanDecision.ACTIVE and active.plan_id == rejected.plan_id
    assert active.revision == rejected.revision + 1
    assessment = assess_contract(plan, _terms(quote), as_of_utc=_NOW)
    assert assessment.status is ContractAssessmentStatus.REJECT_AT_PRICE
    assert assessment.stop_risk == _D("5.56") and assessment.target_gain == _D("3.02")


@pytest.mark.parametrize(("side", "zone", "stop", "target", "bid", "ask", "entry"), [
    (SignalSide.BUY, ("99", "101"), "98", "106", "100", "101", "101"),
    (SignalSide.SELL, ("98", "100"), "101", "93", "99", "100", "99"),
])
def test_symmetric_cfd_loss_counts_spread_once_and_slippage_two_sides(
    side, zone, stop, target, bid, ask, entry,
):
    plan = _plan(side=side, zone=zone, stop=stop, target=target)
    quote = _quote(bid, ask)
    assessed = assess_contract(
        plan, replace(_terms(quote), slippage_points_per_side=_D("0.10")), as_of_utc=_NOW,
    )
    assert assessed.status is ContractAssessmentStatus.COMPARABLE
    assert assessed.economics.entry == _D(entry)
    assert assessed.stop_risk == _D("3.20") and assessed.target_gain == _D("4.80")
    assert assessed.economics.reward_risk == _D("1.5")
    assert assessed.additional_cost_amount == _D("0.20")
    assert assessed.quoted_spread_amount == _D(1)
    assert assessed.risk_gap


def test_snapshot_builds_four_closed_horizons_and_keeps_a_gap_explicit():
    now = _NOW.replace(minute=0)
    candles = _candles(now, 240)
    snapshot = _snapshot(_quote("100", "100.10", now), candles=(
        *candles, replace(candles[-1], timestamp=now, high=_D(10000)),
    ))
    assert [len(item.candles) for item in snapshot.horizons] == [240, 48, 16, 4]
    assert [item.remaining_candles for item in snapshot.horizons] == [0, 0, 0, 10]
    for horizon in snapshot.horizons:
        assert horizon.candles[-1].timestamp + timedelta(seconds=horizon.interval_seconds) == now
        assert horizon.resistance.price < _D(105)
    assert snapshot.horizon("M5").atr is not None
    broken = _snapshot(_quote("100", "100.10", now), candles=(*candles[:-3], *candles[-2:]))
    assert len(broken.horizon("M1").candles) == 2
    assert broken.horizon("M5").candles == ()
    assert broken.horizon("M5").remaining_candles == 14
    assert broken.horizon("M5").excluded_incomplete == 1
    assert broken.horizon("M5").excluded_pre_gap == 47
    partial_current = now + timedelta(minutes=3)
    partial = _snapshot(_quote("100", "100.10", partial_current), candles=(
        *candles, *_candles(partial_current, 3),
    ))
    assert partial.horizon("M5").excluded_incomplete == 0


def test_calm_and_missing_watch_both_keep_independent_conditional_plans():
    quote = _quote("102", "102.10")
    candles = _candles(_NOW, 240)
    calm = _snapshot(quote, candles=candles, sentiment=_sentiment(_NOW, risk=EventRisk.LOW),
                     news_coverage_current=True)
    unavailable = _snapshot(quote, candles=candles)
    assert calm.context_reason == "WATCH_CALM"
    assert unavailable.context_reason == "WATCH_UNAVAILABLE"
    for snapshot in (calm, unavailable):
        plans = build_market_plans(snapshot)
        assert tuple(plan.side for plan in plans) == (SignalSide.BUY, SignalSide.SELL)
        assert all(plan.decision is MarketPlanDecision.CONDITIONAL for plan in plans)
        assert all(plan.alert_armed and plan.counter_case for plan in plans)
        assert plans == build_market_plans(snapshot, plans)


def test_breakout_retest_is_armed_locally_after_impulse_and_expires_with_invalidation():
    now = _NOW.replace(minute=30)
    candles = (*_candles(now - timedelta(minutes=5), 240), *_candles(now, 5, base=_D(104)))
    breakout = _snapshot(_quote("104.45", "104.55", now), candles=candles)
    buy = build_market_plans(breakout)[0]
    assert buy.scenario is MarketPlanScenario.BREAKOUT_RETEST
    assert buy.decision is MarketPlanDecision.CONDITIONAL and buy.alert_armed
    anchor = buy.trigger
    at = now + timedelta(minutes=1)
    pullback = Candle(now, anchor, anchor + _D("0.10"), anchor - _D("0.10"), anchor + _D("0.01"))
    retest = _snapshot(_quote(str(anchor), str(anchor + _D("0.01")), at),
                       candles=(*candles, pullback))
    active = update_market_plan(buy, retest)
    assert active.decision is MarketPlanDecision.ACTIVE and active.plan_id == buy.plan_id
    assert update_market_plan(active, retest).revision == active.revision
    invalidation = active.invalidation
    later = at + timedelta(seconds=1)
    invalid = _snapshot(_quote(str(invalidation), str(invalidation + _D("0.01")), later),
                        candles=(*candles, pullback))
    discarded = update_market_plan(active, invalid)
    assert discarded.decision is MarketPlanDecision.DISCARDED
    assert discarded.reason == "STRUCTURE_INVALIDATED" and discarded.plan_id == buy.plan_id
    assert update_market_plan(discarded, retest) == discarded


def test_major_event_waits_without_signal_and_old_plan_requires_reassessment():
    quote = _quote("8230.10", "8230.50")
    end = _NOW + timedelta(minutes=1)
    hold = _sentiment(_NOW, risk=EventRisk.HIGH, hold=end)
    snapshot = _snapshot(quote, sentiment=hold)
    (observation,) = build_market_plans(snapshot)
    assert observation.reason == "SCHEDULED_EVENT_WAIT" and observation.next_review_at_utc == end
    held = update_market_plan(_plan(), snapshot)
    assert held.decision is MarketPlanDecision.WAIT
    post_event = _snapshot(_quote("8230.10", "8230.50", end), sentiment=_sentiment(
        end, risk=EventRisk.LOW, last_hold_end=end,
    ))
    expired = update_market_plan(held, post_event)
    assert expired.decision is MarketPlanDecision.DISCARDED
    assert expired.reason == "EVENT_REASSESSMENT_REQUIRED"


def test_received_model_levels_remain_conditional_and_foreign_level_ids_are_refused():
    quote = _quote("100", "100.10")
    snapshot = _snapshot(quote, candles=_candles(_NOW, 240))
    inputs = dict(
        side=SignalSide.BUY, scenario=MarketPlanScenario.BREAKOUT_RETEST,
        zone_low=_D(99), zone_high=_D(101), invalidation=_D(98), target=_D(105), trigger=_D(99),
    )
    plan = build_level_plan(snapshot, **inputs, source_ids=(snapshot.levels[0].level_id,))
    assert plan.decision is MarketPlanDecision.CONDITIONAL and not plan.trigger_confirmed
    with pytest.raises(ValueError, match="outside this snapshot"):
        build_level_plan(snapshot, **inputs, source_ids=("foreign",))
    older_quote = _quote("100", "100.10", _NOW - timedelta(seconds=1))
    updated = update_market_plan(plan, replace(snapshot, quote=older_quote))
    assert updated.reason == "AWAIT_NEW_QUOTE"


@pytest.mark.parametrize(("operator", "trigger", "first_bid", "later_bid"), [
    (MarketTriggerOperator.AT_OR_ABOVE, "100", "99.9", "100"),
    (MarketTriggerOperator.AT_OR_BELOW, "100", "100.1", "100"),
    (MarketTriggerOperator.ENTER_ZONE, "100", "101.1", "100.5"),
    (MarketTriggerOperator.CLOSE_AT_OR_ABOVE, "100.05", "100", "100"),
    (MarketTriggerOperator.CLOSE_AT_OR_BELOW, "100.10", "100", "100"),
    (MarketTriggerOperator.RETEST_M1, "100", "100", "100"),
])
def test_trigger_rules_require_the_specified_side_or_new_closed_minute(
    operator, trigger, first_bid, later_bid,
):
    snapshot = _snapshot(_quote(first_bid, "101.20"))
    plan = build_level_plan(
        snapshot, side=SignalSide.BUY, scenario=MarketPlanScenario.BREAKOUT_RETEST,
        zone_low=_D(99), zone_high=_D(101), invalidation=_D(98), target=_D(106),
        trigger=_D(trigger), trigger_operator=operator.value,
    )
    first = update_market_plan(plan, snapshot)
    assert first.decision is MarketPlanDecision.CONDITIONAL and not first.trigger_confirmed
    at = _NOW + timedelta(minutes=1)
    later = update_market_plan(first, _snapshot(_quote(later_bid, "101.20", at)))
    assert later.trigger_confirmed and later.decision is MarketPlanDecision.ACTIVE
    assert later.trigger_operator is operator


def test_compare_preserves_two_prices_rejections_and_unknown_derivative_gains():
    plan = _plan()
    narrow = _terms(_quote("8230.10", "8230.50"))
    wide = _terms(_quote("8230.10", "8232.60"))
    other = _terms(_quote("8230.10", "8232.60", epic="FIXTURE.OTHER"))
    mismatch = assess_contract(plan, other, as_of_utc=_NOW)
    assert mismatch.status is ContractAssessmentStatus.INCOMPATIBLE
    assert mismatch.reasons == ("EXACT_STRUCTURE_REQUIRED",) and mismatch.economics is None
    barrier = replace(
        _terms(_quote("10", "11", epic="FIXTURE.BARRIER")), product_type=ProductType.BARRIER,
        direction=ProductDirection.CALL, knock_out=_D(8220),
    )
    option = replace(barrier, product_type=ProductType.OPTION, strike=_D(8230), expiry="2027-01")
    first, second, derivative, optional = compare_contracts(
        plan, (wide, narrow, barrier, option), as_of_utc=_NOW,
    )
    assert first.epic == _EPIC and first.status is ContractAssessmentStatus.COMPARABLE
    assert second.epic == wide.epic and second.status is ContractAssessmentStatus.REJECT_AT_PRICE
    assert sum(a.target_gain is None for a in (derivative, optional)) == 2
    assert derivative.operation is SignalSide.BUY and derivative.premium_at_risk == _D(11)
    assert compare_contracts(plan, (), as_of_utc=_NOW) == ()
    assert assess_contract(plan, replace(barrier, direction=ProductDirection.PUT), as_of_utc=_NOW
                           ).status is ContractAssessmentStatus.INCOMPATIBLE


@pytest.mark.parametrize(("side", "direction", "expected_loss"), [
    (SignalSide.BUY, ProductDirection.CALL, "4.06"),
    (SignalSide.SELL, ProductDirection.PUT, "4.90"),
])
def test_synchronized_barrier_stop_uses_one_spread_and_keeps_ko_risk_separate(
    side, direction, expected_loss,
):
    plan = _plan() if side is SignalSide.BUY else _plan(
        side=side, zone=("8229.90", "8231.00"), stop="8234.00", target="8220.10",
    )
    reference = _quote("8230.10", "8232.60")
    barrier = replace(
        _terms(_quote("10", "11", epic="FIXTURE.BARRIER")), product_type=ProductType.BARRIER,
        direction=direction, knock_out=_D(8220 if side is SignalSide.BUY else 8240),
    )
    option = replace(barrier, product_type=ProductType.OPTION, strike=_D(8230), expiry="2027-01")
    projected, vanilla = compare_contracts(
        plan, (barrier, option), as_of_utc=_NOW, reference_quote=reference,
    )
    assert projected.status is ContractAssessmentStatus.UNAVAILABLE
    assert projected.operation is SignalSide.BUY and projected.risk_gap
    assert projected.stop_risk == _D(expected_loss)
    assert projected.premium_at_risk == _D(11) and projected.quoted_spread_amount == _D(1)
    assert projected.target_gain is None
    assert "BARRIER_STOP_ESTIMATE_FIXED_KO_SPREAD_BEFORE_FEES" in projected.reasons
    assert vanilla.stop_risk is None and vanilla.target_gain is None


@pytest.mark.parametrize(("cause", "reason"), [
    ("ko", "BARRIER_STOP_AT_OR_BEYOND_KO"),
    ("different_scale", "PRICE_SCALE_UNVERIFIED"),
    ("skew", "BARRIER_QUOTES_NOT_SYNCHRONIZED"),
])
def test_barrier_stop_is_unavailable_without_attested_scale_synchronous_quotes_and_pre_ko_stop(
    cause, reason,
):
    plan = _plan()
    reference = _quote("8230.10", "8232.60")
    barrier = replace(
        _terms(_quote("10", "11", epic="FIXTURE.BARRIER")), product_type=ProductType.BARRIER,
        direction=ProductDirection.CALL, knock_out=_D(8220),
    )
    if cause == "ko":
        barrier = replace(barrier, knock_out=plan.invalidation)
    elif cause == "different_scale":
        barrier = replace(barrier, price_scale_verified=False)
    else:
        reference = _quote("8230.10", "8232.60", _NOW - timedelta(seconds=3))
    result = assess_contract(plan, barrier, as_of_utc=_NOW, reference_quote=reference)
    assert result.stop_risk is None and result.premium_at_risk == _D(11)
    assert reason in result.reasons
