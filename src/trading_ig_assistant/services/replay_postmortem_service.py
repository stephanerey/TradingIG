"""Trace modelled replay decisions to their actual simulated outcomes."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from trading_ig_assistant.domain.adapter_contracts import AccountRef
from trading_ig_assistant.domain.analysis import DataState, SignalSide
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.positions import PaperExitReason
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayMetrics,
    ReplayMode,
    ReplayPricePrecision,
    ReplayTradeEvidence,
)
from trading_ig_assistant.domain.replay_validation import ReplayPartition, ReplayPartitionKind
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.market_sentiment_economics_service import (
    REPLAY_OHLC_FILL_MODEL_VERSION,
    MarketSentimentEconomicsComparison,
    ReplayEconomicsAssumptions,
    ReplayEconomicsDecision,
    ReplayEconomicsResult,
    ReplayEconomicsStatus,
    ReplayEconomicsVariant,
)
from trading_ig_assistant.services.market_sentiment_replay_service import (
    MarketSentimentReplayComparison,
    MarketSentimentReplayDecision,
    validate_replay_context,
)
from trading_ig_assistant.services.replay_metrics_service import summarize_replay
from trading_ig_assistant.services.replay_validation_service import fingerprint_replay_dataset


@dataclass(frozen=True)
class ReplayPostmortemTrade:
    position_id: str
    opened_at_utc: datetime
    closed_at_utc: datetime
    entry_price: Decimal
    exit_price: Decimal
    opening_fee: Decimal
    closing_fee: Decimal
    net_pnl: Decimal
    exit_reason: PaperExitReason
    uncertainty_codes: tuple[str, ...]
    entry_delay: timedelta


@dataclass(frozen=True)
class ReplayPostmortemOutcome:
    variant: ReplayEconomicsVariant
    direction: ConsultativeDirection
    status: ReplayEconomicsStatus
    reason_codes: tuple[str, ...]
    attempted_open_at_utc: datetime | None
    opening_context: MarketSentiment | None
    trade: ReplayPostmortemTrade | None
    open_exposure_count: int | None = None
    open_risk_amount: Decimal | None = None
    opening_cap: int | None = None


@dataclass(frozen=True)
class ReplayPostmortemRow:
    signal_id: str
    candle_closed_at_utc: datetime
    decision_at_utc: datetime
    signal_side: SignalSide
    data_state: DataState
    signal_reason_codes: tuple[str, ...]
    features: tuple[tuple[str, Decimal | str], ...]
    context: MarketSentiment
    outcomes: tuple[ReplayPostmortemOutcome, ...]

    @property
    def changed(self) -> bool:
        return len({_outcome_key(outcome) for outcome in self.outcomes}) > 1


@dataclass(frozen=True)
class ReplayPostmortemVariant:
    variant: ReplayEconomicsVariant
    metrics: ReplayMetrics
    status_counts: tuple[tuple[ReplayEconomicsStatus, int], ...]
    reason_counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class ReplayPostmortemCoverage:
    price_gap_count: int
    missing_price_intervals: int
    calendar_covered_decisions: int
    calendar_hold_decisions: int
    news_directional_decisions: int
    contradictory_news_decisions: int
    timed_publications: int
    maximum_publication_delay: timedelta | None


@dataclass(frozen=True)
class ReplayPostmortem:
    dataset_sha256: str
    market: CanonicalUnderlyingId
    strategy_id: str
    rules_version: str
    timeframe: str
    price_basis: str
    data_source: str
    starts_at_utc: datetime
    ends_at_utc: datetime
    currency: str
    assumptions: ReplayEconomicsAssumptions
    test_partition: ReplayPartition | None
    coverage: ReplayPostmortemCoverage
    variants: tuple[ReplayPostmortemVariant, ...]
    rows: tuple[ReplayPostmortemRow, ...]


@dataclass(frozen=True)
class ReplayContextSummary:
    context: str
    decisions: int
    closed: int
    net_pnl: Decimal | None
    forced_closes: int


def replay_context_kind(context: MarketSentiment) -> str:
    """Describe the received news context, with event holds taking precedence."""
    if context.timing == "hold":
        return "event_hold"
    if context.contradictory:
        return "contradictory"
    return context.bias.value if context.score is not None else "unknown"


def summarize_replay_context(
    report: ReplayPostmortem, variant: ReplayEconomicsVariant,
) -> tuple[ReplayContextSummary, ...]:
    groups: dict[str, list[ReplayPostmortemOutcome]] = {}
    for row in report.rows:
        outcome = next(item for item in row.outcomes if item.variant is variant)
        groups.setdefault(replay_context_kind(row.context), []).append(outcome)
    summaries = []
    for context, outcomes in sorted(groups.items()):
        trades = tuple(outcome.trade for outcome in outcomes if outcome.trade is not None)
        summaries.append(ReplayContextSummary(
            context, len(outcomes), len(trades),
            sum((trade.net_pnl for trade in trades), Decimal(0)) if trades else None,
            sum("FORCED_CLOSE_AT_SAMPLE_END" in trade.uncertainty_codes for trade in trades),
        ))
    return tuple(summaries)


def technical_reference_for_filtered_signal(
    row: ReplayPostmortemRow, outcome: ReplayPostmortemOutcome,
) -> tuple[str | None, ReplayPostmortemTrade | None]:
    """Link an event or news veto to the technical run of that same replay signal."""
    opening_veto = outcome.status is ReplayEconomicsStatus.NOT_FILLED and any(
        reason.startswith(("OPEN_CALENDAR_", "OPEN_NEWS_")) for reason in outcome.reason_codes
    )
    if outcome.variant is ReplayEconomicsVariant.TECHNICAL_ONLY or (
        not opening_veto and outcome.status is not ReplayEconomicsStatus.WAIT
    ):
        return None, None
    baseline = next(
        item for item in row.outcomes if item.variant is ReplayEconomicsVariant.TECHNICAL_ONLY
    )
    if baseline.direction is ConsultativeDirection.WAIT:
        return None, None
    trade = baseline.trade
    if trade is None or trade.uncertainty_codes:
        return "not_measurable", None
    return "technical_comparison", trade


def build_replay_postmortem(
    comparison: MarketSentimentReplayComparison,
    economics: MarketSentimentEconomicsComparison,
    dataset: ReplayDataset,
) -> ReplayPostmortem:
    """Correlate the existing simulation without repricing a rejected signal."""

    start, stop = _sample_indices(comparison, economics, dataset)
    candles = dataset.candles[start:stop]
    duration = timedelta(seconds=dataset.resolution_seconds)
    nominal_opens = frozenset(candle.timestamp_utc for candle in candles)
    sample_end = candles[-1].timestamp_utc + duration
    variants = _validated_variants(comparison, economics)
    outcome_columns = tuple(
        _link_variant(comparison, result, nominal_opens, sample_end) for result in variants
    )
    rows = []
    seen_signal_ids: set[str] = set()
    for index, (decision, candle, outcomes) in enumerate(
        zip(comparison.decisions, candles, zip(*outcome_columns, strict=True), strict=True),
        start=start,
    ):
        signal = decision.signal
        if (
            signal.signal_id in seen_signal_ids
            or signal.instrument_id != dataset.instrument_id
            or signal.strategy_id != comparison.config.strategy_id
            or signal.strategy_version != comparison.config.rules_version
            or signal.generated_at_utc != candle.timestamp_utc + duration
            or decision.decision_at_utc != dataset.candle_available_at(index)
        ):
            raise ValueError("post-mortem signal does not match the sample")
        seen_signal_ids.add(signal.signal_id)
        validate_replay_context(decision.context, comparison.market, decision.decision_at_utc)
        rows.append(
            ReplayPostmortemRow(
                signal.signal_id,
                signal.generated_at_utc,
                decision.decision_at_utc,
                signal.side,
                signal.data_state,
                signal.reason_codes,
                signal.features,
                decision.context,
                outcomes,
            )
        )
    return ReplayPostmortem(
        dataset_sha256=economics.dataset_sha256,
        market=comparison.market,
        strategy_id=comparison.config.strategy_id,
        rules_version=comparison.config.rules_version,
        timeframe=dataset.timeframe,
        price_basis=dataset.price_basis,
        data_source=dataset.source,
        starts_at_utc=economics.starts_at_utc,
        ends_at_utc=economics.ends_at_utc,
        currency=comparison.config.currency,
        assumptions=economics.assumptions,
        test_partition=economics.test_partition,
        coverage=_coverage(tuple(row.context for row in rows), sorted(nominal_opens), duration),
        variants=tuple(_summary(result) for result in variants),
        rows=tuple(rows),
    )


def _sample_indices(
    comparison: MarketSentimentReplayComparison,
    economics: MarketSentimentEconomicsComparison,
    dataset: ReplayDataset,
) -> tuple[int, int]:
    digest = fingerprint_replay_dataset(dataset).sha256
    if (
        digest != comparison.dataset_sha256
        or digest != economics.dataset_sha256
        or comparison.config.dataset_id != dataset.dataset_id
        or comparison.config.dataset_version != dataset.dataset_version
        or comparison.config.replay_mode is not ReplayMode.POINT_IN_TIME_REPLAY
        or comparison.test_partition != economics.test_partition
    ):
        raise ValueError("post-mortem requires matching price and replay provenance")

    partition = economics.test_partition
    start, stop = 0, len(dataset.candles)
    if partition is not None:
        start, stop = partition.start_index, partition.end_index_exclusive
        if (
            partition.kind is not ReplayPartitionKind.TEST
            or not 0 <= start < stop <= len(dataset.candles)
            or partition.first_available_at_utc != dataset.candle_available_at(start)
            or partition.last_available_at_utc != dataset.candle_available_at(stop - 1)
        ):
            raise ValueError("post-mortem partition is incompatible with the dataset")
    last_close = dataset.candles[stop - 1].timestamp_utc + timedelta(
        seconds=dataset.resolution_seconds
    )
    if (
        economics.starts_at_utc != dataset.candles[start].timestamp_utc
        or economics.ends_at_utc != last_close
        or len(comparison.decisions) != stop - start
    ):
        raise ValueError("post-mortem decisions do not cover the sample")
    return start, stop


def _validated_variants(
    comparison: MarketSentimentReplayComparison, economics: MarketSentimentEconomicsComparison
) -> tuple[ReplayEconomicsResult, ...]:
    results = {result.variant: result for result in economics.variants}
    if set(results) != set(ReplayEconomicsVariant) or len(results) != len(economics.variants):
        raise ValueError("post-mortem requires exactly one result per variant")

    ordered = tuple(results[variant] for variant in ReplayEconomicsVariant)
    for result in ordered:
        expected_config = replace(
            comparison.config,
            management_mode=result.variant.value,
            fill_model_version=REPLAY_OHLC_FILL_MODEL_VERSION,
            price_precision=ReplayPricePrecision.OHLC_APPROXIMATION,
        )
        if result.metrics != summarize_replay(expected_config, result.trades):
            raise ValueError("post-mortem metrics do not match simulation evidence")
        if len(result.decisions) != len(comparison.decisions):
            raise ValueError("post-mortem requires one outcome per signal per variant")
    return ordered


def _link_variant(
    comparison: MarketSentimentReplayComparison,
    result: ReplayEconomicsResult,
    nominal_opens: frozenset[datetime],
    sample_end: datetime,
) -> tuple[ReplayPostmortemOutcome, ...]:
    unlinked = {trade.position.position_id: trade for trade in result.trades}
    account = AccountRef("paper", "paper", f"replay:{result.variant.value}")
    outcomes = []
    for decision, outcome in zip(comparison.decisions, result.decisions, strict=True):
        if (
            outcome.signal_id != decision.signal.signal_id
            or outcome.decision_at_utc != decision.decision_at_utc
            or outcome.direction is not getattr(decision, result.variant.value)
            or (outcome.status is ReplayEconomicsStatus.WAIT)
            != (outcome.direction is ConsultativeDirection.WAIT)
        ):
            raise ValueError("post-mortem outcome does not match its signal")
        attempted_open = outcome.attempted_open_at_utc
        opening_context = outcome.opening_context
        if attempted_open is not None and (
            attempted_open not in nominal_opens
            or not outcome.decision_at_utc < attempted_open < decision.signal.valid_until_utc
        ):
            raise ValueError("post-mortem opening attempt is outside the signal timeline")
        if opening_context is not None:
            if attempted_open is None:
                raise ValueError("post-mortem opening context must link to its attempt")
            validate_replay_context(opening_context, comparison.market, attempted_open)

        trade = None
        if outcome.status is ReplayEconomicsStatus.EXECUTED:
            evidence = unlinked.pop(outcome.position_id, None)
            trade = _linked_trade(decision, outcome, evidence, account, nominal_opens, sample_end)
            if attempted_open is not None and attempted_open != trade.opened_at_utc:
                raise ValueError("post-mortem fill does not match its opening attempt")
        elif outcome.position_id is not None or outcome.entry_at_utc is not None:
            raise ValueError("an unfilled post-mortem outcome cannot refer to a trade")
        outcomes.append(
            ReplayPostmortemOutcome(
                result.variant,
                outcome.direction,
                outcome.status,
                outcome.reason_codes,
                attempted_open,
                opening_context,
                trade,
                open_exposure_count=outcome.open_exposure_count,
                open_risk_amount=outcome.open_risk_amount,
                opening_cap=outcome.opening_cap,
            )
        )
    if unlinked:
        raise ValueError("post-mortem has a trade without a linked outcome")
    return tuple(outcomes)


def _linked_trade(
    decision: MarketSentimentReplayDecision,
    outcome: ReplayEconomicsDecision,
    evidence: ReplayTradeEvidence | None,
    account: AccountRef,
    nominal_opens: frozenset[datetime],
    sample_end: datetime,
) -> ReplayPostmortemTrade:
    if evidence is None:
        raise ValueError("post-mortem fill has no unique closed trade")
    position = evidence.position
    if (
        position.account != account
        or position.underlying_id != decision.context.market.value
        or position.product_id != decision.signal.instrument_id
        or position.intent_id != f"replay:{outcome.signal_id}"
        or position.direction.value.lower() != outcome.direction.value
        or evidence.decision_at_utc != outcome.decision_at_utc
        or position.opened_at_utc != outcome.entry_at_utc
        or position.opened_at_utc not in nominal_opens
        or not outcome.decision_at_utc < position.opened_at_utc < decision.signal.valid_until_utc
        or position.closed_at_utc is None
        or position.closed_at_utc > sample_end
        or position.close_price is None
        or position.closing_fee is None
        or position.realized_pnl is None
        or position.exit_reason is None
    ):
        raise ValueError("post-mortem trade does not match its modelled fill")
    return ReplayPostmortemTrade(
        position.position_id,
        position.opened_at_utc,
        position.closed_at_utc,
        position.entry_price,
        position.close_price,
        position.opening_fee,
        position.closing_fee + position.partial_closing_fee,
        position.realized_pnl,
        position.exit_reason,
        evidence.execution_uncertainty_codes,
        position.opened_at_utc - outcome.decision_at_utc,
    )


def _outcome_key(outcome: ReplayPostmortemOutcome) -> tuple[object, ...]:
    trade = outcome.trade
    return (
        outcome.direction,
        outcome.status,
        outcome.reason_codes,
        outcome.attempted_open_at_utc,
        None if trade is None else replace(trade, position_id=""),
    )


def _summary(result: ReplayEconomicsResult) -> ReplayPostmortemVariant:
    statuses = Counter(outcome.status for outcome in result.decisions)
    reasons = Counter(reason for outcome in result.decisions for reason in outcome.reason_codes)
    return ReplayPostmortemVariant(
        result.variant,
        result.metrics,
        tuple((status, statuses[status]) for status in ReplayEconomicsStatus),
        tuple(sorted(reasons.items())),
    )


def _coverage(
    contexts: tuple[MarketSentiment, ...], nominal_opens: list[datetime], duration: timedelta
) -> ReplayPostmortemCoverage:
    missing = tuple(
        (following - previous) // duration - 1
        for previous, following in pairwise(nominal_opens)
        if following - previous > duration
    )
    publications = {
        (item.item_id, item.published_at_utc, item.observed_at_utc)
        for context in contexts
        for proof in context.evidence
        if (item := proof.item).published_at_utc is not None
    }
    delays = tuple(received - published for _item_id, published, received in publications)
    return ReplayPostmortemCoverage(
        price_gap_count=len(missing),
        missing_price_intervals=sum(missing),
        calendar_covered_decisions=sum(context.calendar_covered for context in contexts),
        calendar_hold_decisions=sum(context.timing == "hold" for context in contexts),
        news_directional_decisions=sum(
            context.bias in {DirectionalBias.BULLISH, DirectionalBias.BEARISH}
            and context.score is not None
            and not context.contradictory
            for context in contexts
        ),
        contradictory_news_decisions=sum(context.contradictory for context in contexts),
        timed_publications=len(publications),
        maximum_publication_delay=max(delays, default=None),
    )
