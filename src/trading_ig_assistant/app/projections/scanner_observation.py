"""Passive Dashboard observations derived from already published Scanner evidence."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import (
    ScannerMarketRowVM,
    ScannerSignalVM,
    ScannerVM,
)
from trading_ig_assistant.app.projections.scanner_context import (
    ScannerContextDecision,
    project_scanner_context,
)
from trading_ig_assistant.domain.analysis import DataState, ScannerRecommendation, SignalSide
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon


class ScannerObservationState(StrEnum):
    DISCONNECTED = "disconnected"
    FEED_UNAVAILABLE = "feed_unavailable"
    PAUSED = "paused"
    WARMING_UP = "warming_up"
    EVALUATING = "evaluating"
    UNAVAILABLE = "unavailable"
    EXPIRED = "expired"
    CONFLICT = "conflict"
    RESTRICTED = "restricted"
    WAIT = "wait"
    WATCH = "watch"
    CANDIDATE = "candidate"


@dataclass(frozen=True)
class ScannerObservationRow:
    underlying_id: str
    name: str
    reference_epic: str
    state: ScannerObservationState
    technical_score: Decimal | None
    evaluated_at_utc: datetime | None
    observed_candles: int
    required_candles: int
    reason_codes: tuple[str, ...]
    signal: ScannerSignalVM | None = None
    next_change_at_utc: datetime | None = None
    context: ScannerContextDecision | None = None


def project_scanner_observations(
    snapshot: ScannerVM,
    *,
    now_utc: datetime,
    rest_status: str,
    stream_status: str,
    sentiments: tuple[MarketSentiment, ...] = (),
    retain_current_during_evaluation: bool = False,
    exact_contracts: bool = False,
) -> tuple[ScannerObservationRow, ...]:
    if not _is_utc(now_utc):
        raise ValueError("scanner observation timestamps must use UTC")
    state = None
    if rest_status != "connected":
        state = ScannerObservationState.DISCONNECTED
    elif snapshot.paused:
        state = ScannerObservationState.PAUSED
    elif stream_status != "live":
        state = ScannerObservationState.FEED_UNAVAILABLE
    assessments = {
        assessment.market: assessment
        for assessment in sentiments
        if assessment.horizon is SentimentHorizon.INTRADAY
    }
    rows = snapshot.execution_rows if exact_contracts else snapshot.rows
    return tuple(
        _with_context(
            _observation(row, now_utc, state, retain_current_during_evaluation),
            assessments.get(row.underlying_id), now_utc,
        )
        for row in rows
    )


def _with_context(
    row: ScannerObservationRow, assessment: MarketSentiment | None, now: datetime
) -> ScannerObservationRow:
    context = project_scanner_context(row, assessment, now_utc=now)
    if context is None:
        return row
    next_change = min(
        (time for time in (row.next_change_at_utc, context.reevaluate_at_utc) if time is not None),
        default=None,
    )
    return replace(row, context=context, next_change_at_utc=next_change)


def _observation(
    row: ScannerMarketRowVM,
    now_utc: datetime,
    inactive_state: ScannerObservationState | None,
    retain_current_during_evaluation: bool,
) -> ScannerObservationRow:
    evaluated_at = row.evaluated_at_utc
    if evaluated_at is not None and (not _is_utc(evaluated_at) or evaluated_at > now_utc):
        evaluated_at = None
    result = ScannerObservationRow(
        underlying_id=row.underlying_id,
        name=row.name,
        reference_epic=row.reference_epic,
        state=ScannerObservationState.UNAVAILABLE,
        technical_score=None,
        evaluated_at_utc=evaluated_at,
        observed_candles=row.observed_candles,
        required_candles=row.required_candles,
        reason_codes=row.reason_codes,
    )
    if inactive_state is not None:
        return replace(result, state=inactive_state, reason_codes=())
    if "ANALYSIS_PENDING" in row.reason_codes and (
        not retain_current_during_evaluation or evaluated_at is None
    ):
        return replace(result, state=ScannerObservationState.EVALUATING)
    if row.quote_provenance.availability in (Availability.STALE, Availability.DATA_GAP):
        return replace(result, reason_codes=row.quote_provenance.reason_codes or row.reason_codes)

    received = tuple(
        signal
        for signal in row.strategy_signals
        if evaluated_at is not None
        and signal.data_state == DataState.READY
        and signal.side in (SignalSide.BUY, SignalSide.SELL, SignalSide.FLAT)
        and _is_utc(signal.generated_at_utc)
        and _is_utc(signal.valid_until_utc)
        and signal.generated_at_utc <= evaluated_at
        and signal.generated_at_utc < signal.valid_until_utc
    )
    if not received:
        if row.observed_candles < row.required_candles and (
            not row.strategy_signals
            or any(signal.data_state == DataState.WARMING_UP for signal in row.strategy_signals)
        ):
            return replace(result, state=ScannerObservationState.WARMING_UP)
        return result

    current = tuple(signal for signal in received if now_utc < signal.valid_until_utc)
    if not current:
        return replace(result, state=ScannerObservationState.EXPIRED, reason_codes=())

    next_change = min(signal.valid_until_utc for signal in current)
    directional = {signal.side for signal in current if signal.side != SignalSide.FLAT}
    if directional == {SignalSide.BUY, SignalSide.SELL}:
        return replace(
            result, state=ScannerObservationState.CONFLICT, next_change_at_utc=next_change
        )

    selected = tuple(signal for signal in current if signal.signal_id == row.selected_signal_id)
    if len(selected) != 1:
        if any(signal.signal_id == row.selected_signal_id for signal in received):
            return replace(result, state=ScannerObservationState.EXPIRED, reason_codes=())
        return result

    signal = selected[0]
    reasons = tuple(dict.fromkeys((*row.reason_codes, *row.context_reason_codes)))
    return replace(
        result,
        state=_selected_state(row, signal),
        technical_score=row.technical_score,
        reason_codes=reasons,
        signal=signal,
        next_change_at_utc=next_change,
    )


def _selected_state(row: ScannerMarketRowVM, signal: ScannerSignalVM) -> ScannerObservationState:
    if row.context_safety_veto or "COMPONENT_VETO" in row.reason_codes:
        return ScannerObservationState.RESTRICTED
    if signal.side != SignalSide.FLAT:
        if row.recommendation == ScannerRecommendation.CANDIDATE:
            return ScannerObservationState.CANDIDATE
        if row.recommendation == ScannerRecommendation.WATCH:
            return ScannerObservationState.WATCH
    return ScannerObservationState.WAIT


def _is_utc(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() == UTC.utcoffset(value)
