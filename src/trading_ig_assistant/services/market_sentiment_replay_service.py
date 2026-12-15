"""Compare three consultative filters over one strict technical replay."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from trading_ig_assistant.domain.analysis import DataState, SignalSide, Strategy, StrategySignal
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.replay import ReplayDataset, ReplayExperimentConfig, ReplayMode
from trading_ig_assistant.domain.replay_validation import ReplayPartition, ReplayValidationPlan
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.replay_strategy_service import iter_strategy_replay
from trading_ig_assistant.services.replay_validation_service import (
    assert_plan_matches_dataset,
    fingerprint_replay_dataset,
)

MAX_SENTIMENT_REPLAY_CANDLES = 8_000


@dataclass(frozen=True)
class MarketSentimentReplayDecision:
    signal: StrategySignal
    technical_only: ConsultativeDirection
    calendar_guarded: ConsultativeDirection
    calendar_and_news: ConsultativeDirection
    calendar_reason: str
    news_reason: str
    context: MarketSentiment

    @property
    def decision_at_utc(self) -> datetime:
        return self.context.as_of_utc


@dataclass(frozen=True)
class ReplayDirectionCounts:
    buy: int
    sell: int
    wait: int


@dataclass(frozen=True)
class MarketSentimentReplayComparison:
    config: ReplayExperimentConfig
    market: CanonicalUnderlyingId
    decisions: tuple[MarketSentimentReplayDecision, ...]
    technical_only: ReplayDirectionCounts
    calendar_guarded: ReplayDirectionCounts
    calendar_and_news: ReplayDirectionCounts
    test_partition: ReplayPartition | None
    dataset_sha256: str | None = None


def run_market_sentiment_replay(
    config: ReplayExperimentConfig,
    dataset: ReplayDataset,
    strategy: Strategy,
    *,
    market: CanonicalUnderlyingId,
    sentiment_at: Callable[[CanonicalUnderlyingId, datetime], MarketSentiment],
    required_warmup_points: int = 0,
    validation_plan: ReplayValidationPlan | None = None,
    test_fold_number: int = 1,
    checkpoint: Callable[[], None] | None = None,
) -> MarketSentimentReplayComparison:
    """Compare consultative decisions on identical frames before any fill simulation."""

    if config.replay_mode is not ReplayMode.POINT_IN_TIME_REPLAY:
        raise ValueError("market sentiment comparison requires point-in-time replay")
    if len(dataset.candles) > MAX_SENTIMENT_REPLAY_CANDLES:
        raise ValueError("market sentiment comparison exceeds the candle budget")

    partition = None
    if validation_plan is not None:
        assert_plan_matches_dataset(validation_plan, dataset)
        if not 1 <= test_fold_number <= len(validation_plan.folds):
            raise ValueError("market sentiment replay requires an existing test fold")
        partition = validation_plan.folds[test_fold_number - 1].test
    elif test_fold_number != 1:
        raise ValueError("market sentiment replay requires a validation plan to select a fold")

    signals = iter_strategy_replay(
        config,
        dataset,
        strategy,
        required_warmup_points=required_warmup_points,
        checkpoint=checkpoint,
    )
    decisions = []
    for evidence in signals:
        index = evidence.frame.sequence_number - 1
        if partition is not None and not (
            partition.start_index <= index < partition.end_index_exclusive
        ):
            continue
        signal = evidence.signal
        candle_close = evidence.frame.latest_source_at_utc
        if signal.generated_at_utc != candle_close:
            raise ValueError("market sentiment comparison requires a signal at candle close")
        decision_at = dataset.candle_available_at(index)
        context = sentiment_at(market, decision_at)
        validate_replay_context(context, market, decision_at)

        candidate = signal.data_state is DataState.READY and signal.side is not SignalSide.FLAT
        expired = candidate and signal.valid_until_utc <= decision_at
        technical = (
            ConsultativeDirection(signal.side.value)
            if candidate and not expired
            else ConsultativeDirection.WAIT
        )
        calendar, calendar_reason, news, news_reason = evaluate_market_sentiment_guards(
            technical, context, signal_at_utc=signal.generated_at_utc,
        )
        if expired:
            calendar_reason = news_reason = "TECHNICAL_SIGNAL_EXPIRED"
        decisions.append(
            MarketSentimentReplayDecision(
                signal, technical, calendar, news, calendar_reason, news_reason, context
            )
        )

    return MarketSentimentReplayComparison(
        config=config,
        market=market,
        decisions=tuple(decisions),
        technical_only=_counts(row.technical_only for row in decisions),
        calendar_guarded=_counts(row.calendar_guarded for row in decisions),
        calendar_and_news=_counts(row.calendar_and_news for row in decisions),
        test_partition=partition,
        dataset_sha256=fingerprint_replay_dataset(dataset).sha256,
    )


def partition_market_sentiment_replay(
    comparison: MarketSentimentReplayComparison,
    dataset: ReplayDataset,
    validation_plan: ReplayValidationPlan,
    *,
    test_fold_number: int,
) -> MarketSentimentReplayComparison:
    """Reuse a complete future-blind replay for a locked test fold."""
    assert_plan_matches_dataset(validation_plan, dataset)
    if (
        comparison.test_partition is not None
        or comparison.dataset_sha256 != validation_plan.dataset.sha256
        or len(comparison.decisions) != len(dataset.candles)
        or not 1 <= test_fold_number <= len(validation_plan.folds)
    ):
        raise ValueError("a locked fold requires the complete comparison for the same dataset")
    partition = validation_plan.folds[test_fold_number - 1].test
    decisions = comparison.decisions[partition.start_index : partition.end_index_exclusive]
    return replace(
        comparison,
        decisions=decisions,
        technical_only=_counts(row.technical_only for row in decisions),
        calendar_guarded=_counts(row.calendar_guarded for row in decisions),
        calendar_and_news=_counts(row.calendar_and_news for row in decisions),
        test_partition=partition,
    )


def validate_replay_context(
    context: MarketSentiment, market: CanonicalUnderlyingId, as_of_utc: datetime
) -> None:
    if context.market != market or context.as_of_utc != as_of_utc:
        raise ValueError("market sentiment comparison requires context at the decision boundary")
    proofs = context.evidence + ((context.background,) if context.background is not None else ())
    if any(proof.item.observed_at_utc > as_of_utc for proof in proofs):
        raise ValueError("market sentiment comparison received future evidence")
    if context.next_event is not None and context.next_event.observed_at_utc > as_of_utc:
        raise ValueError("market sentiment comparison received a future calendar receipt")
    last_hold_end = context.last_hold_end_utc
    if last_hold_end is not None and (last_hold_end.tzinfo is None or last_hold_end > as_of_utc):
        raise ValueError("market sentiment comparison received an incomplete calendar hold")


def evaluate_market_sentiment_guards(
    technical: ConsultativeDirection, context: MarketSentiment, *,
    signal_at_utc: datetime | None = None,
) -> tuple[ConsultativeDirection, str, ConsultativeDirection, str]:
    calendar, calendar_reason = _apply_calendar_guard(technical, context)
    if (
        calendar is not ConsultativeDirection.WAIT and context.last_hold_end_utc is not None
        and signal_at_utc is not None and signal_at_utc < context.last_hold_end_utc
    ):
        calendar, calendar_reason = ConsultativeDirection.WAIT, "AWAIT_FRESH_SIGNAL"
    news, news_reason = _apply_news_guard(calendar, context, calendar_reason)
    return calendar, calendar_reason, news, news_reason


def _apply_calendar_guard(
    technical: ConsultativeDirection, context: MarketSentiment
) -> tuple[ConsultativeDirection, str]:
    if technical is ConsultativeDirection.WAIT:
        return technical, "TECHNICAL_WAIT"
    if context.timing == "hold":
        return ConsultativeDirection.WAIT, "CALENDAR_HOLD"
    if not context.calendar_covered or context.timing == "unknown":
        return ConsultativeDirection.WAIT, "CALENDAR_COVERAGE_UNKNOWN"
    return technical, "CALENDAR_DATE_ONLY" if context.timing == "date_only" else "CALENDAR_PASSED"


def _apply_news_guard(
    calendar: ConsultativeDirection, context: MarketSentiment, calendar_reason: str
) -> tuple[ConsultativeDirection, str]:
    if calendar is ConsultativeDirection.WAIT:
        return calendar, calendar_reason
    if context.contradictory:
        return ConsultativeDirection.WAIT, "NEWS_CONTRADICTORY"
    if context.score is None or context.bias is DirectionalBias.UNKNOWN:
        return ConsultativeDirection.WAIT, "NEWS_EVIDENCE_UNKNOWN"
    if context.bias is DirectionalBias.NEUTRAL:
        return calendar, "NEWS_NEUTRAL"
    favorable = (
        calendar is ConsultativeDirection.BUY and context.bias is DirectionalBias.BULLISH
    ) or (calendar is ConsultativeDirection.SELL and context.bias is DirectionalBias.BEARISH)
    if favorable:
        return calendar, "NEWS_CONFIRMS_TECHNICAL"
    return ConsultativeDirection.WAIT, "NEWS_OPPOSES_TECHNICAL"


def _counts(directions: Iterable[ConsultativeDirection]) -> ReplayDirectionCounts:
    buy = sell = wait = 0
    for direction in directions:
        buy += direction is ConsultativeDirection.BUY
        sell += direction is ConsultativeDirection.SELL
        wait += direction is ConsultativeDirection.WAIT
    return ReplayDirectionCounts(buy, sell, wait)
