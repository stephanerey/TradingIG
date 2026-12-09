"""Compare the economics of advisory policies using isolated Paper accounts."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from trading_ig_assistant.domain.adapter_contracts import (
    AccountRef,
    ExecutionStatus,
    OrderDirection,
)
from trading_ig_assistant.domain.analysis import AnalysisCandle, DataState, SignalSide
from trading_ig_assistant.domain.market_data import ChartPriceBasis
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.positions import PaperFillAssumptions, PaperPosition, PaperQuote
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayMetrics,
    ReplayMode,
    ReplayPricePrecision,
    ReplayTradeEvidence,
)
from trading_ig_assistant.domain.replay_validation import ReplayPartition, ReplayPartitionKind
from trading_ig_assistant.domain.risk import (
    AccountRiskState,
    PortfolioRiskSnapshot,
    ResolvedRiskSettings,
    RiskLimits,
)
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.market_sentiment_replay_service import (
    MAX_SENTIMENT_REPLAY_CANDLES,
    MarketSentimentReplayComparison,
    MarketSentimentReplayDecision,
    evaluate_market_sentiment_guards,
    validate_replay_context,
)
from trading_ig_assistant.services.paper_broker import PaperBroker
from trading_ig_assistant.services.replay_metrics_service import summarize_replay
from trading_ig_assistant.services.replay_validation_service import fingerprint_replay_dataset
from trading_ig_assistant.services.risk_engine import RiskEngine
from trading_ig_assistant.services.ticket_builder import TicketBuilder, TicketValidationError

REPLAY_OHLC_FILL_MODEL_VERSION = "replay-ohlc-paper-v1"


class ReplayEconomicsVariant(StrEnum):
    TECHNICAL_ONLY = "technical_only"
    CALENDAR_GUARDED = "calendar_guarded"
    CALENDAR_AND_NEWS = "calendar_and_news"


class ReplayEconomicsStatus(StrEnum):
    WAIT = "wait"
    NOT_FILLED = "not_filled"
    RISK_REFUSED = "risk_refused"
    EXECUTED = "executed"


@dataclass(frozen=True)
class ReplayEconomicsAssumptions:
    initial_equity: Decimal
    cash_per_point: Decimal
    spread_points: Decimal
    fee_per_unit_per_side: Decimal
    slippage_points_per_side: Decimal
    risk_limits: RiskLimits = field(default_factory=RiskLimits)

    def __post_init__(self) -> None:
        amounts = (
            self.initial_equity,
            self.cash_per_point,
            self.spread_points,
            self.fee_per_unit_per_side,
            self.slippage_points_per_side,
        )
        if any(not isinstance(value, Decimal) or not value.is_finite() for value in amounts):
            raise ValueError("simulation equity, exposure and costs require finite decimals")
        if self.initial_equity <= 0 or self.cash_per_point <= 0:
            raise ValueError("simulation requires positive initial equity and exposure per point")
        if any(value < 0 for value in amounts[2:]):
            raise ValueError("simulation costs cannot be negative")


@dataclass(frozen=True)
class ReplayEconomicsDecision:
    signal_id: str
    decision_at_utc: datetime
    direction: ConsultativeDirection
    status: ReplayEconomicsStatus
    reason_codes: tuple[str, ...]
    entry_at_utc: datetime | None = None
    position_id: str | None = None


@dataclass(frozen=True)
class ReplayEconomicsResult:
    variant: ReplayEconomicsVariant
    metrics: ReplayMetrics
    decisions: tuple[ReplayEconomicsDecision, ...]
    trades: tuple[ReplayTradeEvidence, ...]


@dataclass(frozen=True)
class MarketSentimentEconomicsComparison:
    assumptions: ReplayEconomicsAssumptions
    dataset_sha256: str
    starts_at_utc: datetime
    ends_at_utc: datetime
    test_partition: ReplayPartition | None
    variants: tuple[ReplayEconomicsResult, ...]


@dataclass(frozen=True)
class _Bar:
    candle: AnalysisCandle
    ends_at_utc: datetime
    available_at_utc: datetime
    gaps_so_far: int


@dataclass(frozen=True)
class _Prices:
    product_id: str
    currency: str
    below_reference: Decimal
    above_reference: Decimal

    def quote(self, reference: Decimal, at_utc: datetime) -> PaperQuote:
        return PaperQuote(
            product_id=self.product_id,
            observed_at_utc=at_utc,
            bid=reference - self.below_reference,
            ask=reference + self.above_reference,
            currency=self.currency,
            provenance=REPLAY_OHLC_FILL_MODEL_VERSION,
        )

    def exit_side(self, reference: Decimal, direction: OrderDirection) -> Decimal:
        if direction is OrderDirection.BUY:
            return reference - self.below_reference
        return reference + self.above_reference

    def exit_at(self, level: Decimal, direction: OrderDirection, at_utc: datetime) -> PaperQuote:
        reference = (
            level + self.below_reference
            if direction is OrderDirection.BUY
            else level - self.above_reference
        )
        return self.quote(reference, at_utc)


@dataclass
class _HeldTrade:
    position: PaperPosition
    decision_at_utc: datetime
    initial_risk_amount: Decimal
    flags: set[str] = field(default_factory=set)


def simulate_market_sentiment_economics(
    comparison: MarketSentimentReplayComparison,
    dataset: ReplayDataset,
    assumptions: ReplayEconomicsAssumptions,
    *,
    sentiment_at: Callable[[CanonicalUnderlyingId, datetime], MarketSentiment],
) -> MarketSentimentEconomicsComparison:
    """Apply identical prices, costs and limits for each consultative policy."""

    if comparison.config.replay_mode is not ReplayMode.POINT_IN_TIME_REPLAY:
        raise ValueError("economic simulation requires point-in-time decisions")
    if len(dataset.candles) > MAX_SENTIMENT_REPLAY_CANDLES:
        raise ValueError("economic simulation exceeds the candle budget")
    fingerprint = fingerprint_replay_dataset(dataset)
    if (
        comparison.config.dataset_id != dataset.dataset_id
        or comparison.config.dataset_version != dataset.dataset_version
        or comparison.dataset_sha256 != fingerprint.sha256
    ):
        raise ValueError("economic simulation requires the exact source candles and availability")

    bars = _scope_bars(comparison, dataset)
    prices = _price_model(dataset, comparison.config.currency, assumptions)
    if any(
        not low.is_finite() or low <= prices.below_reference + assumptions.slippage_points_per_side
        for low in (bar.candle.low for bar in bars)
    ):
        raise ValueError("economic assumptions must leave strictly positive executable prices")

    results = tuple(
        _run_variant(comparison, bars, prices, assumptions, variant, sentiment_at)
        for variant in ReplayEconomicsVariant
    )
    return MarketSentimentEconomicsComparison(
        assumptions=assumptions,
        dataset_sha256=fingerprint.sha256,
        starts_at_utc=bars[0].candle.timestamp_utc,
        ends_at_utc=bars[-1].ends_at_utc,
        test_partition=comparison.test_partition,
        variants=results,
    )


def _scope_bars(
    comparison: MarketSentimentReplayComparison, dataset: ReplayDataset
) -> tuple[_Bar, ...]:
    partition = comparison.test_partition
    start, stop = 0, len(dataset.candles)
    if partition is not None:
        start, stop = partition.start_index, partition.end_index_exclusive
        if (
            partition.kind is not ReplayPartitionKind.TEST
            or not 0 <= start < stop <= len(dataset.candles)
            or partition.first_available_at_utc != dataset.candle_available_at(start)
            or partition.last_available_at_utc != dataset.candle_available_at(stop - 1)
        ):
            raise ValueError("economic simulation requires a compatible test partition")

    candles = dataset.candles[start:stop]
    if len(comparison.decisions) != len(candles):
        raise ValueError("economic simulation requires the decision for each selected candle")
    duration = timedelta(seconds=dataset.resolution_seconds)
    gaps_so_far = 0
    bars: list[_Bar] = []
    seen_signal_ids: set[str] = set()
    for index, (candle, decision) in enumerate(zip(candles, comparison.decisions, strict=True)):
        if bars:
            previous_end = bars[-1].ends_at_utc
            if candle.timestamp_utc < previous_end:
                raise ValueError("economic simulation candles cannot overlap")
            gaps_so_far += candle.timestamp_utc > previous_end
        ends_at = candle.timestamp_utc + duration
        available_at = dataset.candle_available_at(start + index)
        _validate_decision(comparison, dataset, decision, ends_at, available_at)
        if decision.signal.signal_id in seen_signal_ids:
            raise ValueError("economic simulation requires unique decision signals")
        seen_signal_ids.add(decision.signal.signal_id)
        bars.append(_Bar(candle, ends_at, available_at, gaps_so_far))
    return tuple(bars)


def _validate_decision(
    comparison: MarketSentimentReplayComparison,
    dataset: ReplayDataset,
    decision: MarketSentimentReplayDecision,
    ends_at_utc: datetime,
    available_at_utc: datetime,
) -> None:
    signal = decision.signal
    config = comparison.config
    if (
        signal.instrument_id != dataset.instrument_id
        or signal.strategy_id != config.strategy_id
        or signal.strategy_version != config.rules_version
        or signal.generated_at_utc != ends_at_utc
        or decision.decision_at_utc != available_at_utc
    ):
        raise ValueError("economic simulation decision does not match the confirmed candle")
    validate_replay_context(decision.context, comparison.market, available_at_utc)

    expected = ConsultativeDirection.WAIT
    if (
        signal.data_state is DataState.READY
        and signal.side is not SignalSide.FLAT
        and available_at_utc < signal.valid_until_utc
    ):
        expected = ConsultativeDirection(signal.side.value)
    if (
        decision.technical_only is not expected
        or decision.calendar_guarded not in {expected, ConsultativeDirection.WAIT}
        or decision.calendar_and_news not in {decision.calendar_guarded, ConsultativeDirection.WAIT}
    ):
        raise ValueError("economic simulation filters may only retain or veto technical direction")


def _price_model(
    dataset: ReplayDataset, currency: str, assumptions: ReplayEconomicsAssumptions
) -> _Prices:
    try:
        basis = ChartPriceBasis(dataset.price_basis.lower())
    except ValueError as exc:
        raise ValueError("economic simulation requires an explicit Bid, Mid or Ask basis") from exc
    spread = assumptions.spread_points
    below = {
        ChartPriceBasis.BID: Decimal("0"),
        ChartPriceBasis.MID: spread / 2,
        ChartPriceBasis.ASK: spread,
    }[basis]
    return _Prices(dataset.instrument_id, currency, below, spread - below)


def _run_variant(
    comparison: MarketSentimentReplayComparison,
    bars: tuple[_Bar, ...],
    prices: _Prices,
    assumptions: ReplayEconomicsAssumptions,
    variant: ReplayEconomicsVariant,
    sentiment_at: Callable[[CanonicalUnderlyingId, datetime], MarketSentiment],
) -> ReplayEconomicsResult:
    schedule, audit = _plan_entries(comparison, bars, variant)
    portfolio = _VariantPortfolio(prices, assumptions, variant, comparison.market.value)
    for index, bar in enumerate(bars):
        if index:
            portfolio.at_open(bar, has_gap=bar.gaps_so_far != bars[index - 1].gaps_so_far)
        if (candidate := schedule.get(index)) is not None:
            decision = comparison.decisions[candidate]
            direction = getattr(decision, variant.value)
            veto = _opening_context_veto(
                comparison.market, variant, direction, sentiment_at, bar.candle.timestamp_utc
            )
            if veto:
                audit[candidate] = _audit(
                    decision, direction, ReplayEconomicsStatus.NOT_FILLED, veto
                )
            else:
                audit[candidate] = portfolio.enter(decision, direction, bar)
        portfolio.at_close(bar, is_last=index == len(bars) - 1)

    config = replace(
        comparison.config,
        management_mode=variant.value,
        fill_model_version=REPLAY_OHLC_FILL_MODEL_VERSION,
        price_precision=ReplayPricePrecision.OHLC_APPROXIMATION,
    )
    trades = tuple(portfolio.trades)
    return ReplayEconomicsResult(
        variant=variant,
        metrics=summarize_replay(config, trades),
        decisions=tuple(audit[index] for index in range(len(bars))),
        trades=trades,
    )


def _opening_context_veto(
    market: CanonicalUnderlyingId,
    variant: ReplayEconomicsVariant,
    direction: ConsultativeDirection,
    sentiment_at: Callable[[CanonicalUnderlyingId, datetime], MarketSentiment],
    at_utc: datetime,
) -> str | None:
    if variant is ReplayEconomicsVariant.TECHNICAL_ONLY:
        return None
    context = sentiment_at(market, at_utc)
    validate_replay_context(context, market, at_utc)
    calendar, calendar_reason, news, news_reason = evaluate_market_sentiment_guards(
        direction, context
    )
    if calendar is ConsultativeDirection.WAIT:
        return f"OPEN_{calendar_reason}"
    if variant is ReplayEconomicsVariant.CALENDAR_AND_NEWS and news is ConsultativeDirection.WAIT:
        return f"OPEN_{news_reason}"
    return None


def _plan_entries(
    comparison: MarketSentimentReplayComparison,
    bars: tuple[_Bar, ...],
    variant: ReplayEconomicsVariant,
) -> tuple[dict[int, int], dict[int, ReplayEconomicsDecision]]:
    opens = tuple(bar.candle.timestamp_utc for bar in bars)
    schedule: dict[int, int] = {}
    audit: dict[int, ReplayEconomicsDecision] = {}
    for index, decision in enumerate(comparison.decisions):
        direction = getattr(decision, variant.value)
        if direction is ConsultativeDirection.WAIT:
            reason = {
                ReplayEconomicsVariant.TECHNICAL_ONLY: decision.calendar_reason,
                ReplayEconomicsVariant.CALENDAR_GUARDED: decision.calendar_reason,
                ReplayEconomicsVariant.CALENDAR_AND_NEWS: decision.news_reason,
            }[variant]
            audit[index] = _audit(decision, direction, ReplayEconomicsStatus.WAIT, reason)
            continue
        entry = bisect_right(opens, decision.decision_at_utc, lo=index + 1)
        if entry == len(bars):
            reason = "NO_LATER_OPEN_IN_SAMPLE"
        elif bars[entry].gaps_so_far != bars[index].gaps_so_far:
            reason = "UNOBSERVED_ENTRY_GAP"
        elif opens[entry] >= decision.signal.valid_until_utc:
            reason = "SIGNAL_EXPIRED_BEFORE_OPEN"
        else:
            if (previous := schedule.get(entry)) is not None:
                skipped = comparison.decisions[previous]
                audit[previous] = _audit(
                    skipped,
                    getattr(skipped, variant.value),
                    ReplayEconomicsStatus.NOT_FILLED,
                    "SUPERSEDED_AT_OPEN",
                )
            schedule[entry] = index
            continue
        audit[index] = _audit(decision, direction, ReplayEconomicsStatus.NOT_FILLED, reason)
    return schedule, audit


def _audit(
    decision: MarketSentimentReplayDecision,
    direction: ConsultativeDirection,
    status: ReplayEconomicsStatus,
    *reason_codes: str,
    position: PaperPosition | None = None,
) -> ReplayEconomicsDecision:
    return ReplayEconomicsDecision(
        signal_id=decision.signal.signal_id,
        decision_at_utc=decision.decision_at_utc,
        direction=direction,
        status=status,
        reason_codes=reason_codes,
        entry_at_utc=position.opened_at_utc if position is not None else None,
        position_id=position.position_id if position is not None else None,
    )


class _VariantPortfolio:
    def __init__(
        self,
        prices: _Prices,
        assumptions: ReplayEconomicsAssumptions,
        variant: ReplayEconomicsVariant,
        underlying_id: str,
    ) -> None:
        self.prices = prices
        self.assumptions = assumptions
        self.underlying_id = underlying_id
        self.account = AccountRef("paper", "paper", f"replay:{variant.value}")
        self.fills = PaperFillAssumptions(
            fee_per_unit_per_side=assumptions.fee_per_unit_per_side,
            slippage_points_per_side=assumptions.slippage_points_per_side,
            model_version=REPLAY_OHLC_FILL_MODEL_VERSION,
        )
        self.broker = PaperBroker((self.account,), self.fills)
        self.risk_engine = RiskEngine()
        self.risk_settings = ResolvedRiskSettings(assumptions.risk_limits, ())
        self.tickets = TicketBuilder()
        self.trades: list[ReplayTradeEvidence] = []
        self.held: _HeldTrade | None = None
        self.exit_known_at: datetime | None = None
        self.realized = Decimal("0")
        self.daily_realized: dict[date, Decimal] = {}

    def enter(
        self,
        decision: MarketSentimentReplayDecision,
        advisory_side: ConsultativeDirection,
        bar: _Bar,
    ) -> ReplayEconomicsDecision:
        not_filled = ReplayEconomicsStatus.NOT_FILLED
        if self.held is not None:
            return _audit(decision, advisory_side, not_filled, "POSITION_ALREADY_OPEN")
        at = bar.candle.timestamp_utc
        if self.exit_known_at is not None and at < self.exit_known_at:
            return _audit(decision, advisory_side, not_filled, "PRIOR_EXIT_NOT_YET_OBSERVED")

        signal = decision.signal
        if signal.entry_zone is None or signal.invalidation is None or signal.target is None:
            return _audit(decision, advisory_side, not_filled, "TECHNICAL_LEVELS_UNAVAILABLE")
        levels = (*signal.entry_zone, signal.invalidation, signal.target)
        if any(not price.is_finite() or price <= 0 for price in levels):
            return _audit(decision, advisory_side, not_filled, "TECHNICAL_LEVELS_INVALID")
        side = OrderDirection(advisory_side.value.upper())
        quote = self.prices.quote(bar.candle.open, at)
        try:
            draft = self.tickets.build(
                intent_id=f"replay:{signal.signal_id}",
                account=self.account,
                quote=quote,
                underlying_id=self.underlying_id,
                direction=side,
                quantity=self.assumptions.cash_per_point,
                stop=signal.invalidation,
                target=signal.target,
                knockout=None,
                expires_at_utc=signal.valid_until_utc,
                assumptions=self.fills,
                signal_id=signal.signal_id,
            )
        except TicketValidationError:
            return _audit(decision, advisory_side, not_filled, "TECHNICAL_LEVELS_INVALID")
        lower, upper = signal.entry_zone
        if not lower <= draft.entry_price <= upper:
            return _audit(decision, advisory_side, not_filled, "OPEN_OUTSIDE_ENTRY_ZONE")
        executable_exit = quote.bid if side is OrderDirection.BUY else quote.ask
        floor, ceiling = sorted((signal.invalidation, signal.target))
        if not floor < executable_exit < ceiling:
            return _audit(decision, advisory_side, not_filled, "BRACKET_BREACHED_AT_OPEN")

        risk = self.risk_engine.evaluate(
            self.tickets.risk_request(draft, maximum_ko_loss=None),
            self._risk_snapshot(at),
            self.risk_settings,
        )
        if not risk.approved:
            return _audit(
                decision,
                advisory_side,
                ReplayEconomicsStatus.RISK_REFUSED,
                *(reason.value for reason in risk.reasons),
            )
        if risk.estimated_loss_reference is None or risk.estimated_loss_reference <= 0:
            raise RuntimeError("approved replay entry lacks a positive risk basis")
        self.broker.publish_quote(quote)
        self.broker.authorize(draft.intent, risk)
        result = self.broker.submit(draft.intent)
        if result.status is not ExecutionStatus.CONFIRMED or result.broker_reference is None:
            return _audit(
                decision, advisory_side, not_filled, result.message or "SIMULATION_ENTRY_REFUSED"
            )
        position = self._position(result.broker_reference)
        self.held = _HeldTrade(position, decision.decision_at_utc, risk.estimated_loss_reference)
        return _audit(
            decision,
            advisory_side,
            ReplayEconomicsStatus.EXECUTED,
            "SIMULATED_ENTRY",
            position=position,
        )

    def at_open(self, bar: _Bar, *, has_gap: bool) -> None:
        held = self.held
        if held is None:
            return
        if has_gap:
            held.flags.add("UNOBSERVED_GAP")
        position = held.position
        at = bar.candle.timestamp_utc
        opening_side = self.prices.exit_side(bar.candle.open, position.direction)
        stop, target = _touches(position, opening_side, opening_side)
        if stop:
            if has_gap or opening_side != position.current_stop:
                held.flags.add("STOP_GAP_AT_OPEN")
            self._close(self.prices.quote(bar.candle.open, at), known_at=at)
        elif target:
            assert position.target is not None
            self._close(self.prices.exit_at(position.target, position.direction, at), known_at=at)

    def at_close(self, bar: _Bar, *, is_last: bool) -> None:
        held = self.held
        if held is None:
            return
        position = held.position
        side = position.direction
        low = self.prices.exit_side(bar.candle.low, side)
        high = self.prices.exit_side(bar.candle.high, side)
        stop, target = _touches(position, low, high)
        known_at = max(bar.available_at_utc, bar.ends_at_utc)
        if stop or target:
            if stop and target:
                held.flags.add("INTRABAR_STOP_FIRST")
            level = position.current_stop if stop else position.target
            assert level is not None
            self._close(self.prices.exit_at(level, side, bar.ends_at_utc), known_at=known_at)
        elif is_last:
            held.flags.add("FORCED_CLOSE_AT_SAMPLE_END")
            self._close(
                self.prices.quote(bar.candle.close, bar.ends_at_utc),
                known_at=known_at,
                forced=True,
            )

    def _close(self, quote: PaperQuote, *, known_at: datetime, forced: bool = False) -> None:
        held = self.held
        assert held is not None
        position_id = held.position.position_id
        if forced:
            self.broker.publish_quote(quote)
            result = self.broker.close(self.account, position_id)
        else:
            results = self.broker.process_quote(quote)
            if len(results) != 1:
                raise RuntimeError("simulated bracket execution did not close precisely one trade")
            result = results[0]
        if result.status is not ExecutionStatus.CONFIRMED:
            raise RuntimeError("simulated bracket execution is incomplete")
        closed = self._position(position_id)
        assert closed.realized_pnl is not None and closed.closed_at_utc is not None
        self.trades.append(
            ReplayTradeEvidence(
                position=closed,
                latest_source_at_utc=held.decision_at_utc,
                decision_at_utc=held.decision_at_utc,
                initial_risk_amount=held.initial_risk_amount,
                execution_uncertainty_codes=tuple(sorted(held.flags)),
            )
        )
        self.realized += closed.realized_pnl
        day = closed.closed_at_utc.date()
        self.daily_realized[day] = self.daily_realized.get(day, Decimal("0")) + closed.realized_pnl
        self.exit_known_at = known_at
        self.held = None

    def _position(self, position_id: str) -> PaperPosition:
        return next(
            position
            for position in self.broker.positions(self.account)
            if position.position_id == position_id
        )

    def _risk_snapshot(self, at: datetime) -> PortfolioRiskSnapshot:
        equity = self.assumptions.initial_equity + self.realized
        daily_pnl = self.daily_realized.get(at.date(), Decimal("0"))
        state = AccountRiskState(
            account=self.account,
            currency=self.prices.currency,
            equity_reference_day=equity - daily_pnl,
            equity_current=equity,
            daily_net_pnl=daily_pnl,
            confirmed=True,
        )
        return PortfolioRiskSnapshot(self.prices.currency, (state,))


def _touches(position: PaperPosition, low: Decimal, high: Decimal) -> tuple[bool, bool]:
    stop, target = position.current_stop, position.target
    assert stop is not None and target is not None
    if position.direction is OrderDirection.BUY:
        return low <= stop, high >= target
    return high >= stop, low <= target
