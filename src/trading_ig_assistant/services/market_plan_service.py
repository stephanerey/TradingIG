"""Local structure, plan transitions and exact-contract comparisons in observation mode."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from trading_ig_assistant.domain.analysis import AnalysisCandle, IndicatorInput, SignalSide
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_plans import (
    ContractAssessment,
    ContractAssessmentStatus,
    ContractTerms,
    MarketEconomics,
    MarketHorizon,
    MarketLevel,
    MarketPlan,
    MarketPlanDecision,
    MarketPlanScenario,
    MarketQuote,
    MarketSnapshot,
    MarketTriggerOperator,
    require_plan_utc,
)
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType
from trading_ig_assistant.services.cfd_fx import IG_FR_STANDARD_CONVERSION_RATE, CfdFxRate
from trading_ig_assistant.services.indicator_service import atr
from trading_ig_assistant.services.scanner_preview_service import default_scanner_strategy_profile

_PROFILE = default_scanner_strategy_profile()
_LOOKBACK = _PROFILE.breakout.level_lookback
_ATR_PERIOD = _PROFILE.breakout.atr_period
_HORIZONS = (("M1", 60), ("M5", 300), ("M15", 900), ("H1", 3_600))
_MINUTE = timedelta(minutes=1)
_PLAN_LIFETIME = timedelta(minutes=15)
_WATCH_MAX_AGE = timedelta(seconds=30)
_FRESH_M1 = timedelta(minutes=2)
_MINIMUM_RATIO = Decimal(1)
_ZERO = Decimal(0)
_BARRIER_QUOTE_MAX_SKEW = timedelta(seconds=2)
_CANCELLED = MarketPlanDecision.DISCARDED
_PRICE_OPERATORS = frozenset((
    MarketTriggerOperator.AT_OR_ABOVE,
    MarketTriggerOperator.AT_OR_BELOW,
    MarketTriggerOperator.ENTER_ZONE,
))


def build_market_snapshot(
    *, market: CanonicalUnderlyingId, reference_epic: str, as_of_utc: datetime,
    m1_candles: tuple[Candle, ...], quote: MarketQuote | None = None,
    price_basis: ChartPriceBasis = ChartPriceBasis.BID, sources: tuple[str, ...] = (),
    sentiment: MarketSentiment | None = None, news_coverage_current: bool = False,
    market_status: str | None = None,
) -> MarketSnapshot:
    """Use closed, complete buckets of this reference without joining across gaps."""
    require_plan_utc(as_of_utc)
    if not reference_epic.strip():
        raise ValueError("a market snapshot requires an exact reference instrument")
    if quote is not None and (quote.epic != reference_epic or quote.received_at_utc > as_of_utc):
        quote = None
    minutes = _closed_minutes(m1_candles, as_of_utc)
    horizons = tuple(
        _horizon(reference_epic, price_basis, minutes, frame, interval, as_of_utc)
        for frame, interval in _HORIZONS
    )
    missing = tuple(
        f"HISTORY_{item.timeframe}_INSUFFICIENT" for item in horizons if item.atr is None
    )
    if quote is None or not quote.is_fresh_at(as_of_utc):
        missing += ("REFERENCE_QUOTE_UNAVAILABLE",)
    if not minutes or as_of_utc - (minutes[max(minutes)].timestamp + _MINUTE) > _FRESH_M1:
        missing += ("REFERENCE_HISTORY_STALE",)
    if sentiment is None or not (
        sentiment.market is market and sentiment.horizon is SentimentHorizon.INTRADAY
        and sentiment.as_of_utc <= as_of_utc < sentiment.as_of_utc + _WATCH_MAX_AGE
    ):
        sentiment = None
    context_reason = _watch_reason(sentiment, news_coverage_current)
    identity = _fingerprint(
        market, reference_epic, price_basis, as_of_utc, horizons, quote,
        sentiment, sources, news_coverage_current, market_status,
    )
    return MarketSnapshot(
        identity, market, reference_epic, as_of_utc, price_basis, quote, horizons, sources, missing,
        event_risk=sentiment.event_risk if sentiment else EventRisk.UNKNOWN,
        next_event=sentiment.next_event if sentiment else None,
        hold_until_utc=sentiment.hold_until_utc if sentiment else None,
        context_reason=context_reason,
        last_hold_end_utc=sentiment.last_hold_end_utc if sentiment else None,
        market_status=market_status,
    )


def _watch_reason(sentiment: MarketSentiment | None, news_coverage_current: bool) -> str:
    if sentiment is None:
        return "WATCH_UNAVAILABLE"
    if sentiment.contradictory:
        return "WATCH_CONTRADICTORY"
    if sentiment.score not in (0, None):
        return "WATCH_DIRECTIONAL"
    if sentiment.score == 0 or (news_coverage_current and not sentiment.evidence):
        return "WATCH_CALM"
    return "WATCH_DIRECTION_UNKNOWN"


def build_level_plan(
    snapshot: MarketSnapshot, *, side: SignalSide, scenario: MarketPlanScenario,
    zone_low: Decimal, zone_high: Decimal, invalidation: Decimal, target: Decimal,
    trigger: Decimal, source_ids: tuple[str, ...] = (), counter_case: str = "",
    expires_at_utc: datetime | None = None,
    trigger_operator: MarketTriggerOperator | str = MarketTriggerOperator.RETEST_M1,
) -> MarketPlan:
    """Materialize already-resolved price levels as a local conditional hypothesis."""
    if side is SignalSide.FLAT or scenario is MarketPlanScenario.OBSERVATION:
        raise ValueError("a level-based hypothesis needs a direction and a known scenario")
    if set(source_ids).difference(level.level_id for level in snapshot.levels):
        raise ValueError("market plan references a level outside this snapshot")
    operator = MarketTriggerOperator(trigger_operator)
    expiry = expires_at_utc or snapshot.as_of_utc + _PLAN_LIFETIME
    return MarketPlan(
        _fingerprint(snapshot.market, snapshot.reference_epic, snapshot.price_basis, scenario,
                     side, zone_low, zone_high, invalidation, target, trigger, source_ids,
                     operator),
        snapshot.market, snapshot.reference_epic, side, scenario, snapshot.price_basis,
        snapshot.as_of_utc, expiry, zone_low=zone_low, zone_high=zone_high,
        invalidation=invalidation, target=target, trigger=trigger, source_ids=source_ids,
        counter_case=counter_case, snapshot_id=snapshot.snapshot_id, trigger_operator=operator,
    )


def _closed_minutes(candles: tuple[Candle, ...], now: datetime) -> dict[int, Candle]:
    # Keep one full H1 structure window plus the partial hour at each end.
    cutoff = now - timedelta(hours=_LOOKBACK + 2)
    return {
        int(candle.timestamp.timestamp()): candle for candle in candles
        if candle.timestamp.tzinfo is not None and candle.timestamp.utcoffset() == timedelta(0)
        and cutoff <= candle.timestamp <= now - _MINUTE
        and candle.timestamp.second == candle.timestamp.microsecond == 0
        and all(value.is_finite() for value in (candle.open, candle.high, candle.low, candle.close))
        and candle.low <= min(candle.open, candle.close) <= max(candle.open, candle.close)
        <= candle.high
    }


def _horizon(
    epic: str, basis: ChartPriceBasis, minutes: dict[int, Candle], frame: str, interval: int,
    as_of_utc: datetime,
) -> MarketHorizon:
    grouped: dict[int, list[Candle]] = {}
    for timestamp in sorted(minutes):
        grouped.setdefault(timestamp // interval * interval, []).append(minutes[timestamp])
    complete = {timestamp: _aggregate_candles(parts) for timestamp, parts in grouped.items()
                if len(parts) == interval // 60}
    # A missing minute in a closed bucket breaks continuity. A partial current bucket does not.
    close_boundary = int(as_of_utc.timestamp()) // interval * interval
    excluded_incomplete = sum(
        timestamp < close_boundary and timestamp not in complete for timestamp in grouped
    )
    latest = close_boundary - interval
    suffix = []
    while latest in complete:
        suffix.append(complete[latest])
        latest -= interval
    candles = tuple(reversed(suffix))
    # The latest closed bar is compared with earlier structure, not its own extrema.
    structure = candles[-_LOOKBACK - 1:-1]
    support = _level(epic, basis, frame, structure, "support")
    resistance = _level(epic, basis, frame, structure, "resistance")
    atr_result = atr(IndicatorInput(
        epic, frame, "reference:complete-closed-m1", basis.value,
        tuple(AnalysisCandle(c.timestamp, c.open, c.high, c.low, c.close, c.volume)
              for c in candles[-_LOOKBACK - 1:]),
    ), _ATR_PERIOD)
    bias = DirectionalBias.UNKNOWN
    if len(candles) >= 2:
        change = candles[-1].close - candles[0].open
        bias = (DirectionalBias.BULLISH if change > 0 else
                DirectionalBias.BEARISH if change < 0 else DirectionalBias.NEUTRAL)
    required = max(2, atr_result.required_points)
    first_missing = recovery = None
    if len(candles) < required:
        # 'latest' is the bucket that stopped the backwards continuity scan. Do not
        # report a gap before the series began or an older, already recovered break.
        if minutes and min(minutes) < latest + interval:
            missing = next(stamp for stamp in range(latest, latest + interval, 60)
                           if stamp not in minutes)
            first_missing = datetime.fromtimestamp(missing, tz=as_of_utc.tzinfo)
        # Earliest close assuming subsequent M1 arrive, without assuming any backfill.
        # A current bucket can contribute if all already-closed M1 are present.
        current_minute = int(as_of_utc.timestamp()) // 60 * 60
        partial_gap = next((stamp for stamp in range(close_boundary, current_minute, 60)
                            if stamp not in minutes), None)
        if partial_gap is None:
            due = close_boundary + (required - len(candles)) * interval
        else:
            due = close_boundary + (required + 1) * interval
            if minutes:
                first_missing = datetime.fromtimestamp(partial_gap, tz=as_of_utc.tzinfo)
        recovery = datetime.fromtimestamp(due, tz=as_of_utc.tzinfo)
    return MarketHorizon(
        frame, interval, candles, support, resistance, atr_result.value,
        excluded_incomplete, len(complete) - len(candles),
        required, bias, first_missing, recovery,
    )


def _aggregate_candles(parts: list[Candle]) -> Candle:
    volumes = tuple(c.volume for c in parts)
    return Candle(
        parts[0].timestamp, parts[0].open, max(c.high for c in parts),
        min(c.low for c in parts), parts[-1].close,
        sum(volumes, _ZERO) if all(value is not None for value in volumes) else None,
    )


def _level(
    epic: str, basis: ChartPriceBasis, frame: str, candles: tuple[Candle, ...], role: str,
) -> MarketLevel | None:
    if not candles:
        return None
    candle = (min(candles, key=lambda candle: candle.low) if role == "support"
              else max(candles, key=lambda candle: candle.high))
    price = candle.low if role == "support" else candle.high
    return MarketLevel(
        _fingerprint(epic, basis, frame, role, candle.timestamp, price),
        role, frame, price, candle.timestamp, epic, basis,
    )


def build_market_plans(
    snapshot: MarketSnapshot, previous: tuple[MarketPlan, ...] = (),
) -> tuple[MarketPlan, ...]:
    """Build at most one hypothesis per direction from chart structure, independently of scoring."""
    current = tuple(
        update_market_plan(plan, snapshot) for plan in previous
        if plan.market is snapshot.market and plan.reference_epic == snapshot.reference_epic
        and plan.price_basis is snapshot.price_basis and plan.side is not SignalSide.FLAT
    )
    m5 = snapshot.horizon("M5")
    if (
        m5.atr is None or m5.support is None or m5.resistance is None
        or m5.atr <= 0 or m5.support.price >= m5.resistance.price
        or "REFERENCE_HISTORY_STALE" in snapshot.missing
    ):
        carry = tuple(plan for plan in current if plan.decision is not _CANCELLED)
        return carry or (_observation_plan(snapshot),)
    plans = []
    for side in (SignalSide.BUY, SignalSide.SELL):
        fresh = _structure_plan(snapshot, m5, side)
        same = next((plan for plan in current if plan.plan_id == fresh.plan_id), None)
        # A terminated hypothesis stays terminated for that structure. A later
        # structure has its own anchor id and therefore a distinct lifecycle.
        in_progress = next((plan for plan in current if plan.side is side and plan.decision in {
            MarketPlanDecision.ACTIVE, MarketPlanDecision.REJECT_AT_PRICE,
        }), None)
        plans.append(same or in_progress or update_market_plan(fresh, snapshot))
    return discard_opposed_plans(tuple(plans), snapshot)


def discard_opposed_plans(
    plans: tuple[MarketPlan, ...], snapshot: MarketSnapshot,
) -> tuple[MarketPlan, ...]:
    active = tuple(plan for plan in plans if plan.decision is MarketPlanDecision.ACTIVE)
    if len(active) == 1:
        winner = active[0]
        return tuple(plan if (plan is winner or plan.side is winner.side
                              or plan.decision is _CANCELLED) else _revise(
            plan, snapshot, decision=_CANCELLED, reason="OPPOSING_HYPOTHESIS_CONFIRMED",
            review_when=("NEW_STRUCTURE",), economics=None,
        ) for plan in plans)
    return plans


def _observation_plan(snapshot: MarketSnapshot) -> MarketPlan:
    if snapshot.event_risk is EventRisk.HIGH and snapshot.hold_until_utc is not None:
        decision, reason = MarketPlanDecision.WAIT, "SCHEDULED_EVENT_WAIT"
        review_when, review_at = ("EVENT_REASSESSMENT",), snapshot.hold_until_utc
    else:
        decision, reason = MarketPlanDecision.UNAVAILABLE, "CLOSED_STRUCTURE_UNAVAILABLE"
        review_when, review_at = ("FRESH_CONTINUOUS_M5",), None
    return MarketPlan(
        _fingerprint(snapshot.market, snapshot.reference_epic, snapshot.price_basis, "observation"),
        snapshot.market, snapshot.reference_epic, SignalSide.FLAT, MarketPlanScenario.OBSERVATION,
        snapshot.price_basis, snapshot.as_of_utc, snapshot.as_of_utc + _PLAN_LIFETIME,
        decision=decision, reason=reason, review_when=review_when, next_review_at_utc=review_at,
        snapshot_id=snapshot.snapshot_id, evaluated_at_utc=snapshot.as_of_utc,
    )


def _structure_plan(snapshot: MarketSnapshot, m5: MarketHorizon, side: SignalSide) -> MarketPlan:
    assert m5.atr is not None and m5.support is not None and m5.resistance is not None
    buy = side is SignalSide.BUY
    sign = Decimal(1 if buy else -1)
    support, resistance = m5.support.price, m5.resistance.price
    close = m5.candles[-1].close
    breakout = close > resistance if buy else close < support
    if breakout:
        scenario = MarketPlanScenario.BREAKOUT_RETEST
        anchor = m5.resistance if buy else m5.support
        target = _next_target(snapshot, side, anchor.price, resistance - support, m5.atr)
    else:
        scenario = MarketPlanScenario.STRUCTURE_REBOUND
        anchor = m5.support if buy else m5.resistance
        target = resistance if buy else support
    buffer = min(m5.atr / Decimal(4), (resistance - support) / Decimal(4))
    zone_edge = anchor.price + sign * buffer
    zone_low, zone_high = sorted((anchor.price, zone_edge))
    stop = anchor.price - sign * m5.atr
    source_ids = (anchor.level_id, m5.support.level_id, m5.resistance.level_id)
    return MarketPlan(
        _fingerprint(snapshot.market, snapshot.reference_epic, snapshot.price_basis, scenario,
                     side, anchor.level_id, snapshot.last_hold_end_utc),
        snapshot.market, snapshot.reference_epic, side, scenario, snapshot.price_basis,
        snapshot.as_of_utc, snapshot.as_of_utc + _PLAN_LIFETIME,
        zone_low=zone_low, zone_high=zone_high, invalidation=stop, target=target,
        trigger=anchor.price, source_ids=tuple(dict.fromkeys(source_ids)),
        counter_case="BREAK_BELOW_SUPPORT" if buy else "BREAK_ABOVE_RESISTANCE",
    )


def _next_target(
    snapshot: MarketSnapshot, side: SignalSide, anchor: Decimal, width: Decimal, atr_value: Decimal,
) -> Decimal:
    buy = side is SignalSide.BUY
    levels = (item.resistance if buy else item.support for item in snapshot.horizons[2:])
    if buy:
        return min((level.price for level in levels if level and level.price > anchor + atr_value),
                   default=anchor + max(width, atr_value))
    return max((level.price for level in levels if level and level.price < anchor - atr_value),
               default=anchor - max(width, atr_value))


def update_market_plan(plan: MarketPlan, snapshot: MarketSnapshot) -> MarketPlan:
    """Apply one point-in-time price observation; no order, broker or score dependency."""
    now = snapshot.as_of_utc
    if (
        plan.decision is _CANCELLED or plan.side is SignalSide.FLAT
        or plan.market is not snapshot.market or plan.reference_epic != snapshot.reference_epic
        or plan.price_basis is not snapshot.price_basis
        or now < (plan.evaluated_at_utc or plan.created_at_utc)
    ):
        return plan
    if now >= plan.entry_until_utc:
        return _revise(plan, snapshot, decision=_CANCELLED, reason="PLAN_EXPIRED",
                       review_when=("NEW_STRUCTURE",), economics=None)
    if snapshot.last_hold_end_utc is not None and plan.created_at_utc < snapshot.last_hold_end_utc:
        return _revise(plan, snapshot, decision=_CANCELLED, reason="EVENT_REASSESSMENT_REQUIRED",
                       review_when=("FRESH_POST_EVENT_STRUCTURE",), economics=None)
    quote = snapshot.quote
    if (
        quote is None or not quote.is_fresh_at(now) or quote.epic != plan.reference_epic
        or snapshot.market_status == "CLOSED" or "REFERENCE_HISTORY_STALE" in snapshot.missing
        or not snapshot.horizon("M1").candles
    ):
        return _revise(plan, snapshot, decision=MarketPlanDecision.WAIT,
                       reason="FRESH_REFERENCE_UNAVAILABLE", review_when=("FRESH_REFERENCE",),
                       economics=None)
    if quote.observed_at_utc < plan.created_at_utc or (
        plan.origin == "ai" and quote.received_at_utc <= plan.created_at_utc
    ):
        return _revise(plan, snapshot, decision=MarketPlanDecision.CONDITIONAL,
                       reason="AWAIT_NEW_QUOTE", review_when=("FRESH_REFERENCE",), economics=None)
    assert plan.zone_low is not None and plan.zone_high is not None
    assert plan.invalidation is not None and plan.target is not None
    price = quote.price(plan.price_basis)
    buy = plan.side is SignalSide.BUY
    if (price <= plan.invalidation if buy else price >= plan.invalidation):
        return _revise(plan, snapshot, decision=_CANCELLED, reason="STRUCTURE_INVALIDATED",
                       review_when=("NEW_STRUCTURE",), economics=None)
    if (price >= plan.target if buy else price <= plan.target):
        return _revise(plan, snapshot, decision=_CANCELLED, reason="MOVE_CONSUMED",
                       review_when=("NEW_STRUCTURE",), economics=None)
    if snapshot.event_risk is EventRisk.HIGH and snapshot.hold_until_utc is not None:
        return _revise(plan, snapshot, decision=MarketPlanDecision.WAIT,
                       reason="SCHEDULED_EVENT_WAIT", review_when=("EVENT_REASSESSMENT",),
                       next_review_at_utc=snapshot.hold_until_utc, economics=None)
    confirmed = plan.trigger_confirmed or _trigger_matches(plan, snapshot, price)
    if not confirmed or not plan.zone_low <= price <= plan.zone_high:
        waiting_reason, review_condition = (
            ("AWAIT_PRICE_TRIGGER", "PRICE_TRIGGER") if plan.trigger_operator in _PRICE_OPERATORS
            else ("AWAIT_M1_CONFIRMATION", "M1_CONFIRMS")
        )
        return _revise(plan, snapshot, decision=MarketPlanDecision.CONDITIONAL,
                       reason="AWAIT_RETEST" if confirmed else waiting_reason,
                       review_when=("REFERENCE_PRICE_IN_ZONE",) if confirmed else (
                           "REFERENCE_PRICE_IN_ZONE", review_condition,
                       ),
                       trigger_confirmed=confirmed, economics=None)
    economics = _cfd_geometry(plan, quote, minimum_ratio=_MINIMUM_RATIO, additional_cost=_ZERO)
    economics = replace(economics, assumptions=(
        *economics.assumptions, "FEES_AND_SLIPPAGE_EXCLUDED",
    ))
    worthwhile = economics.reward_risk is not None and economics.reward_risk >= _MINIMUM_RATIO
    return _revise(
        plan, snapshot,
        decision=MarketPlanDecision.ACTIVE if worthwhile else MarketPlanDecision.REJECT_AT_PRICE,
        reason="CONFIRMED_IN_ZONE" if worthwhile else "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE",
        review_when=("INVALIDATION_OR_TARGET",) if worthwhile else (
            "SPREAD_NARROWS_IN_ZONE", "NEW_CONFIRMED_PULLBACK",
        ),
        trigger_confirmed=True, economics=economics,
    )


def _trigger_matches(plan: MarketPlan, snapshot: MarketSnapshot, price: Decimal) -> bool:
    level = plan.trigger
    if level is None:
        return False
    operator = plan.trigger_operator
    if operator is MarketTriggerOperator.AT_OR_ABOVE:
        return price >= level
    if operator is MarketTriggerOperator.AT_OR_BELOW:
        return price <= level
    if operator is MarketTriggerOperator.ENTER_ZONE:
        return plan.zone_low <= price <= plan.zone_high
    candles = snapshot.horizon("M1").candles
    if not candles:
        return False
    recent = candles[-1]
    if recent.timestamp + _MINUTE <= plan.created_at_utc:
        return False
    if operator is MarketTriggerOperator.CLOSE_AT_OR_ABOVE:
        return recent.close >= level
    if operator is MarketTriggerOperator.CLOSE_AT_OR_BELOW:
        return recent.close <= level
    return (recent.low <= level < recent.close if plan.side is SignalSide.BUY
            else recent.high >= level > recent.close)


def _revise(plan: MarketPlan, snapshot: MarketSnapshot, **changes: object) -> MarketPlan:
    changes.setdefault("next_review_at_utc", None)
    # A missing feed (including at restart) is not evidence that price left the zone.
    # Stay in WAIT without a ticket. Only an observed exit can start a new episode.
    was_active = plan.decision is MarketPlanDecision.ACTIVE or plan.activation_suspended
    changes["activation_suspended"] = (
        was_active and changes.get("reason") == "FRESH_REFERENCE_UNAVAILABLE"
    )
    if changes.get("decision") is MarketPlanDecision.ACTIVE and not was_active:
        changes["activation_count"] = plan.activation_count + 1
    updated = replace(plan, **changes)
    revision = plan.revision + (replace(updated, economics=plan.economics) != plan)
    return replace(updated, revision=revision, snapshot_id=snapshot.snapshot_id,
                   evaluated_at_utc=snapshot.as_of_utc)


def cfd_entry_and_exits(
    *, buy: bool, bid: Decimal, ask: Decimal, signal_price: Decimal,
    invalidation: Decimal, target: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """Translate technical levels to the quoted liquidation side, once, at current spread."""
    adjustment = (bid if buy else ask) - signal_price
    return (ask if buy else bid), invalidation + adjustment, target + adjustment


def _cfd_geometry(
    plan: MarketPlan, quote: MarketQuote, *, minimum_ratio: Decimal, additional_cost: Decimal,
) -> MarketEconomics:
    assert plan.invalidation is not None and plan.target is not None
    buy = plan.side is SignalSide.BUY
    sign = Decimal(1 if buy else -1)
    exit_basis = ChartPriceBasis.BID if buy else ChartPriceBasis.ASK
    entry, stop_exit, target_exit = cfd_entry_and_exits(
        buy=buy, bid=quote.bid, ask=quote.ask, signal_price=quote.price(plan.price_basis),
        invalidation=plan.invalidation, target=plan.target,
    )
    risk = sign * (entry - stop_exit) + additional_cost
    reward = sign * (target_exit - entry) - additional_cost
    threshold = (target_exit + minimum_ratio * stop_exit) / (Decimal(1) + minimum_ratio)
    assumptions = ["STOP_AND_TARGET_FILL_ASSUMED", "STOP_GAP_NOT_IN_ESTIMATE"]
    if exit_basis is not plan.price_basis:
        assumptions.append("CURRENT_SPREAD_ASSUMED_AT_EXIT")
    if additional_cost:
        assumptions.append("KNOWN_ADDITIONAL_COSTS_INCLUDED")
    return MarketEconomics(
        entry, stop_exit, target_exit, risk, reward, reward / risk if risk > 0 else None,
        threshold - sign * additional_cost, quote.spread, additional_cost, tuple(assumptions),
    )


def assess_contract(
    plan: MarketPlan, terms: ContractTerms, *, as_of_utc: datetime,
    minimum_ratio: Decimal = _MINIMUM_RATIO,
    reference_quote: MarketQuote | None = None,
) -> ContractAssessment:
    """Compare a contract at its minimum size; all execution decisions stay outside."""
    require_plan_utc(as_of_utc)
    if not minimum_ratio.is_finite() or minimum_ratio < 0:
        raise ValueError("comparison ratio must be finite and nonnegative")
    unavailable = ContractAssessmentStatus.UNAVAILABLE
    incompatible = ContractAssessmentStatus.INCOMPATIBLE
    if (
        plan.side is SignalSide.FLAT or plan.decision is _CANCELLED
        or not plan.created_at_utc <= as_of_utc < plan.entry_until_utc
    ):
        return ContractAssessment(plan.plan_id, terms, unavailable, None, ("PLAN_NOT_CURRENT",))
    if terms.source_market is not None and terms.source_market is not plan.market:
        return ContractAssessment(plan.plan_id, terms, incompatible, None, ("MARKET_MISMATCH",))
    if terms.epic != plan.reference_epic and terms.source_market is None:
        return ContractAssessment(
            plan.plan_id, terms, unavailable, None, ("MARKET_LINK_UNVERIFIED",),
        )
    if terms.account_accessible is False or terms.tradeable is False:
        return ContractAssessment(plan.plan_id, terms, incompatible, None, ("PRODUCT_UNAVAILABLE",))
    if terms.product_type is ProductType.CASH_OR_DFB:
        if terms.epic != plan.reference_epic:
            return ContractAssessment(
                plan.plan_id, terms, incompatible, None, ("EXACT_STRUCTURE_REQUIRED",),
            )
        return _assess_cfd(plan, terms, as_of_utc, minimum_ratio)
    if terms.product_type in (ProductType.BARRIER, ProductType.OPTION):
        return _assess_derivative(plan, terms, as_of_utc, reference_quote)
    return ContractAssessment(plan.plan_id, terms, unavailable, None, ("PRODUCT_TYPE_UNKNOWN",))


def compare_contracts(
    plan: MarketPlan, contracts: tuple[ContractTerms, ...], *, as_of_utc: datetime,
    minimum_ratio: Decimal = _MINIMUM_RATIO,
    reference_quote: MarketQuote | None = None,
) -> tuple[ContractAssessment, ...]:
    """Rank comparable ratios first and retain rejected or unqualified alternatives."""
    assessments = tuple(assess_contract(
        plan, item, as_of_utc=as_of_utc, minimum_ratio=minimum_ratio,
        reference_quote=reference_quote,
    ) for item in contracts)
    return tuple(sorted(assessments, key=_contract_rank))


def _contract_rank(assessment: ContractAssessment) -> tuple[bool, Decimal, str]:
    ratio = assessment.economics.reward_risk if assessment.economics else None
    rejected = assessment.status is not ContractAssessmentStatus.COMPARABLE
    return rejected, -(ratio or _ZERO), assessment.epic


def plan_conversion(terms: ContractTerms, at: datetime) -> CfdFxRate | None:
    """Only a live, normalized two-way DEMO quote can price these USD favourites."""
    quote = terms.eur_usd
    if (
        quote is None or quote.epic != "CS.D.EURUSD.CEF.IP"
        or quote.source != "DEMO_PRICE_EUR_USD" or not quote.is_fresh_at(at)
        or terms.conversion_currency != "EUR" or terms.currency != "USD"
        or terms.epic not in ("CS.D.CFEGOLD.CEF.IP", "IX.D.NASDAQ.IEN.IP")
        or not terms.verified_cfd or not terms.followed
    ):
        return None
    return CfdFxRate("EUR", "USD", quote.bid, quote.ask, IG_FR_STANDARD_CONVERSION_RATE)


def _assess_cfd(
    plan: MarketPlan, terms: ContractTerms, at: datetime, minimum_ratio: Decimal,
) -> ContractAssessment:
    reasons = _contract_price_reasons(terms, at)
    if not terms.price_scale_verified:
        reasons += ("PRICE_SCALE_UNVERIFIED",)
    size, multiplier = terms.minimum_size, terms.point_value
    commission, slippage, financing = (
        terms.commission_per_unit_per_side, terms.slippage_points_per_side, terms.financing_cost,
    )
    if any(value is None or not value.is_finite() or value < 0
           for value in (commission, slippage, financing)):
        reasons += ("TRADING_COSTS_UNKNOWN",)
    if reasons:
        return ContractAssessment(plan.plan_id, terms, ContractAssessmentStatus.UNAVAILABLE,
                                  plan.side, reasons)
    quote = terms.quote
    assert quote is not None and size is not None and multiplier is not None
    assert commission is not None and slippage is not None and financing is not None
    units = size * multiplier
    additional_cost = commission * Decimal(2) * size + financing + slippage * Decimal(2) * units
    economy = _cfd_geometry(plan, quote, minimum_ratio=minimum_ratio,
                            additional_cost=additional_cost / units)
    fx = plan_conversion(terms, at)
    if terms.fee_minimum_notional is not None:
        # A published commission also has to cover the projected closing transaction.
        adverse = slippage if plan.side is SignalSide.BUY else -slippage
        minimum_fill = min(
            quote.bid, economy.entry + adverse, economy.stop_exit - adverse,
            economy.target_exit - adverse,
        )
        notional = minimum_fill * units
        if fx:
            notional = fx.minimum_notional(notional)
        if notional < terms.fee_minimum_notional:
            return ContractAssessment(
                plan.plan_id, terms, ContractAssessmentStatus.UNAVAILABLE,
                plan.side, ("TRADING_COSTS_UNKNOWN",),
            )
    economy = replace(economy, assumptions=(*economy.assumptions, "MINIMUM_CONTRACT_SIZE_ESTIMATE"))
    rate = terms.conversion_rate if terms.conversion_currency is not None else Decimal(1)
    if fx:
        rate = fx.loss(Decimal(1))
        # Keep levels and point geometry native. Apply the respective sides once
        # to the final PnL and test the unchanged reward/risk floor after FX.
        if economy.reward_risk is not None and economy.reward_points > 0:
            economy = replace(
                economy, reward_risk=fx.gain(economy.reward_points) / fx.loss(economy.risk_points),
                assumptions=(*economy.assumptions, "EUR_USD_CONVERSION_INCLUDED"),
            )
    assert rate is not None
    target = economy.reward_points * units
    target_gain = fx.gain(target) if fx and target > 0 else target * rate
    worthwhile = (
        economy.reward_points > 0 and economy.reward_risk is not None
        and economy.reward_risk >= minimum_ratio
    )
    status = ContractAssessmentStatus.COMPARABLE if worthwhile else (
        ContractAssessmentStatus.REJECT_AT_PRICE
    )
    reason = "COMPARABLE_AT_MINIMUM_SIZE" if worthwhile else (
        "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE"
    )
    return ContractAssessment(
        plan.plan_id, terms, status, plan.side, (reason,),
        economy, economy.risk_points * units * rate if economy.risk_points > 0 else None,
        target_gain, currency=terms.conversion_currency or terms.currency,
        risk_gap=True, quoted_spread_amount=quote.spread * units * rate,
        additional_cost_amount=additional_cost * rate,
    )


def _assess_derivative(
    plan: MarketPlan, terms: ContractTerms, at: datetime, reference_quote: MarketQuote | None,
) -> ContractAssessment:
    direction = ProductDirection.CALL if plan.side is SignalSide.BUY else ProductDirection.PUT
    if terms.product_type is ProductType.BARRIER:
        allowed = {direction, ProductDirection.BUY if plan.side is SignalSide.BUY
                   else ProductDirection.SELL}
    else:
        allowed = {direction}
    if terms.direction not in allowed:
        status = (
            ContractAssessmentStatus.UNAVAILABLE if terms.direction is ProductDirection.UNKNOWN
            else ContractAssessmentStatus.INCOMPATIBLE
        )
        return ContractAssessment(plan.plan_id, terms, status, None, ("DERIVATIVE_DIRECTION",))
    reasons = _contract_price_reasons(terms, at)
    quote, size, multiplier = terms.quote, terms.minimum_size, terms.point_value
    currency = terms.conversion_currency or terms.currency
    premium = stop_risk = spread = None
    value_per_point = None
    if not reasons and quote is not None and size is not None and multiplier is not None:
        rate = terms.conversion_rate if terms.conversion_currency is not None else Decimal(1)
        assert rate is not None
        value_per_point = size * multiplier * rate
        premium = quote.ask * value_per_point
        spread = quote.spread * value_per_point
    if terms.product_type is ProductType.BARRIER:
        if not _positive(terms.knock_out):
            reasons += ("KNOCK_OUT_UNKNOWN",)
        else:
            reasons += ("KO_PREMIUM_BEFORE_FEES",)
            if value_per_point is not None:
                loss_points, reason = _barrier_stop_points(plan, terms, at, reference_quote)
                reasons += (reason,)
                if loss_points is not None:
                    stop_risk = loss_points * value_per_point
        reasons += ("BARRIER_TARGET_PRICE_UNAVAILABLE",)
    else:
        if not terms.expiry or not _positive(terms.strike):
            reasons += ("OPTION_TERMS_UNKNOWN",)
        reasons += ("STOP_AND_TARGET_PREMIUM_MODEL_UNAVAILABLE",)
    return ContractAssessment(
        plan.plan_id, terms, ContractAssessmentStatus.UNAVAILABLE, SignalSide.BUY,
        reasons, stop_risk=stop_risk, premium_at_risk=premium, currency=currency,
        risk_gap=stop_risk is not None, quoted_spread_amount=spread,
    )


def _barrier_stop_points(
    plan: MarketPlan, terms: ContractTerms, at: datetime, reference: MarketQuote | None,
) -> tuple[Decimal | None, str]:
    if terms.source_market is not plan.market:
        return None, "MARKET_LINK_UNVERIFIED"
    if not terms.price_scale_verified:
        return None, "PRICE_SCALE_UNVERIFIED"
    quote, stop, knock_out = terms.quote, plan.invalidation, terms.knock_out
    assert quote is not None and stop is not None and knock_out is not None
    if (
        reference is None or reference.epic != plan.reference_epic or not reference.is_fresh_at(at)
        or abs(quote.observed_at_utc - reference.observed_at_utc) > _BARRIER_QUOTE_MAX_SKEW
    ):
        return None, "BARRIER_QUOTES_NOT_SYNCHRONIZED"
    call = plan.side is SignalSide.BUY
    sign = Decimal(1 if call else -1)
    current = reference.price(plan.price_basis)
    # Check the less favorable side at the stop in case the barrier uses that side for KO.
    stop_on_ko_side = stop + (reference.bid if call else reference.ask) - current
    if sign * (stop_on_ko_side - knock_out) <= 0:
        return None, "BARRIER_STOP_AT_OR_BEYOND_KO"
    underlying_move = sign * (stop - current)
    projected_bid = quote.bid + underlying_move
    if underlying_move >= 0 or projected_bid <= 0:
        return None, "BARRIER_STOP_PREMIUM_OUTSIDE_QUOTE_MODEL"
    # The observed entry Ask and projected exit Bid account for the barrier spread once.
    # The fixed-spread, fixed-KO-premium scenario excludes fees, slippage and gaps.
    return quote.ask - projected_bid, "BARRIER_STOP_ESTIMATE_FIXED_KO_SPREAD_BEFORE_FEES"


def _contract_price_reasons(terms: ContractTerms, at: datetime) -> tuple[str, ...]:
    reasons = ()
    if terms.account_accessible is not True or terms.tradeable is not True:
        reasons += ("PRODUCT_ACCESS_UNVERIFIED",)
    if terms.quote is None or terms.quote.epic != terms.epic or not terms.quote.is_fresh_at(at):
        reasons += ("EXACT_QUOTE_UNAVAILABLE",)
    if not _positive(terms.minimum_size) or not _positive(terms.point_value) or not terms.currency:
        reasons += ("CONTRACT_VALUES_UNKNOWN",)
    if terms.conversion_currency is not None and (
        (terms.eur_usd is not None and plan_conversion(terms, at) is None)
        or (terms.eur_usd is None and not _positive(terms.conversion_rate))
    ):
        reasons += ("CURRENCY_CONVERSION_UNKNOWN",)
    return reasons


def _positive(value: Decimal | None) -> bool:
    return value is not None and value.is_finite() and value > 0


def _fingerprint(*facts: object) -> str:
    return sha256(repr(facts).encode("utf-8")).hexdigest()[:24]
