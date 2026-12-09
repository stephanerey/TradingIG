"""Review a local Scanner draft without authorizing or submitting an order."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
from trading_ig_assistant.app.projections.scanner_context import current_scanner_assessment
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationRow,
    ScannerObservationState,
)
from trading_ig_assistant.domain.analysis import DataState, SignalSide
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.market_sentiment_replay_service import (
    evaluate_market_sentiment_guards,
)


@dataclass(frozen=True)
class ScannerTicketReview:
    signal: ScannerSignalVM | None
    reason_code: str
    hold_until_utc: datetime | None
    reevaluate_at_utc: datetime | None
    calendar_event: WatchItem | None = None


def review_scanner_ticket(
    origin: ScannerSignalVM,
    observation: ScannerObservationRow | None,
    *,
    market: CanonicalUnderlyingId,
    assessment: MarketSentiment | None,
    hold_until_utc: datetime | None,
    now_utc: datetime,
) -> ScannerTicketReview:
    """Keep the known hold and allow only an exact, current candidate after it."""
    if not _is_utc(now_utc) or (hold_until_utc is not None and not _is_utc(hold_until_utc)):
        raise ValueError("scanner ticket review timestamps must use UTC")

    current, context_deadline = current_scanner_assessment(assessment, market, now_utc)
    observed_hold = (
        current.hold_until_utc if current is not None and current.timing == "hold" else None
    )
    hold = max((time for time in (hold_until_utc, observed_hold) if time is not None), default=None)
    next_review = min(
        (
            time
            for time in (
                context_deadline,
                observation.next_change_at_utc if observation is not None else None,
                hold,
            )
            if time is not None and time > now_utc
        ),
        default=None,
    )
    if hold is not None and now_utc < hold:
        event = current.next_event if current is not None and observed_hold == hold else None
        return ScannerTicketReview(None, "CALENDAR_HOLD", hold, next_review, event)

    candidate, reason = _candidate(origin, observation, market, hold, now_utc)
    if candidate is None:
        return ScannerTicketReview(None, reason, hold, next_review)
    if not scanner_ticket_has_valid_levels(candidate):
        return ScannerTicketReview(None, "SCANNER_LEVELS_UNAVAILABLE", hold, next_review)
    if current is None or (hold is not None and current.as_of_utc < hold):
        return ScannerTicketReview(None, "CALENDAR_COVERAGE_UNKNOWN", hold, next_review)

    technical = ConsultativeDirection(candidate.side)
    _calendar, _calendar_reason, combined, news_reason = evaluate_market_sentiment_guards(
        technical, current
    )
    if combined is not technical:
        return ScannerTicketReview(None, news_reason, hold, next_review)
    return ScannerTicketReview(candidate, "SCANNER_READY", hold, next_review)


def scanner_ticket_has_valid_levels(signal: ScannerSignalVM) -> bool:
    """Check that a signal carries the full set of usable draft levels."""
    entry_low, entry_high = signal.entry_low, signal.entry_high
    if any(
        level is None or not level.is_finite() or level <= 0
        for level in (entry_low, entry_high, signal.invalidation, signal.target)
    ):
        return False
    return entry_low is not None and entry_high is not None and entry_low <= entry_high


def _candidate(
    origin: ScannerSignalVM,
    observation: ScannerObservationRow | None,
    market: CanonicalUnderlyingId,
    hold: datetime | None,
    now: datetime,
) -> tuple[ScannerSignalVM | None, str]:
    unavailable = "SCANNER_FRESH_SIGNAL_REQUIRED" if hold is not None else "SCANNER_SIGNAL_CHANGED"
    if (
        observation is None
        or observation.underlying_id != market
        or observation.state is not ScannerObservationState.CANDIDATE
        or observation.signal is None
    ):
        return None, unavailable
    signal = observation.signal
    if (
        signal.product_epic != origin.product_epic
        or signal.strategy_id != origin.strategy_id
        or signal.side != origin.side
        or signal.side not in (SignalSide.BUY, SignalSide.SELL)
    ):
        return None, "SCANNER_SIGNAL_CHANGED"
    if (
        signal.data_state != DataState.READY
        or not _is_utc(signal.generated_at_utc)
        or not _is_utc(signal.valid_until_utc)
        or not signal.generated_at_utc <= now < signal.valid_until_utc
    ):
        return None, unavailable
    if hold is None:
        return (signal, "SCANNER_READY") if signal == origin else (None, "SCANNER_SIGNAL_CHANGED")
    if signal.signal_id == origin.signal_id or signal.generated_at_utc < hold:
        return None, "SCANNER_FRESH_SIGNAL_REQUIRED"
    return signal, "SCANNER_READY"


def _is_utc(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() == UTC.utcoffset(value)
