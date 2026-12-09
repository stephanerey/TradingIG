"""Read-only comparison of current Scanner candidates with the intraday watch."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from trading_ig_assistant.domain.analysis import ScannerRecommendation, SignalSide
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.market_sentiment_replay_service import (
    evaluate_market_sentiment_guards,
    validate_replay_context,
)
from trading_ig_assistant.services.market_sentiment_service import (
    FED_HOLD_BEFORE,
    score_market_sentiment,
)

if TYPE_CHECKING:
    from trading_ig_assistant.app.projections.scanner_observation import ScannerObservationRow


# The watch republishes locally every 10 seconds, without polling sources at that cadence.
SCANNER_CONTEXT_MAX_AGE = timedelta(seconds=30)


@dataclass(frozen=True)
class ScannerContextDecision:
    technical_direction: ConsultativeDirection
    calendar_direction: ConsultativeDirection
    combined_direction: ConsultativeDirection
    calendar_reason: str
    news_reason: str
    assessment: MarketSentiment | None
    reevaluate_at_utc: datetime | None


def project_scanner_context(
    row: ScannerObservationRow, assessment: MarketSentiment | None, *, now_utc: datetime
) -> ScannerContextDecision | None:
    if now_utc.tzinfo is None or now_utc.utcoffset() != UTC.utcoffset(now_utc):
        raise ValueError("scanner context timestamps must use UTC")
    signal = row.signal
    if (
        row.state not in (ScannerRecommendation.WATCH, ScannerRecommendation.CANDIDATE)
        or signal is None
        or signal.side not in (SignalSide.BUY, SignalSide.SELL)
        or not signal.generated_at_utc <= now_utc < signal.valid_until_utc
    ):
        return None
    try:
        market = CanonicalUnderlyingId(row.underlying_id)
    except ValueError:
        return None

    current, next_review = current_scanner_assessment(assessment, market, now_utc)
    technical = ConsultativeDirection(signal.side)
    context = (
        current if current is not None else score_market_sentiment(market, (), as_of_utc=now_utc)
    )
    calendar, calendar_reason, combined, news_reason = evaluate_market_sentiment_guards(
        technical, context
    )
    return ScannerContextDecision(
        technical, calendar, combined, calendar_reason, news_reason, current, next_review
    )


def current_scanner_assessment(
    assessment: MarketSentiment | None, market: CanonicalUnderlyingId, now: datetime
) -> tuple[MarketSentiment | None, datetime | None]:
    """Use published evidence only until it or its earliest decision boundary expires."""
    if (
        assessment is None
        or assessment.horizon is not SentimentHorizon.INTRADAY
        or assessment.as_of_utc.tzinfo is None
        or assessment.as_of_utc.utcoffset() != UTC.utcoffset(assessment.as_of_utc)
        or not assessment.as_of_utc <= now < assessment.as_of_utc + SCANNER_CONTEXT_MAX_AGE
    ):
        return None, None
    try:
        validate_replay_context(assessment, market, assessment.as_of_utc)
    except ValueError:
        return None, None

    deadlines = [assessment.as_of_utc + SCANNER_CONTEXT_MAX_AGE]
    current = assessment
    calendar_change = _calendar_change(assessment)
    if calendar_change is not None:
        if now < calendar_change:
            deadlines.append(calendar_change)
        else:
            current = replace(
                current,
                event_risk=EventRisk.UNKNOWN,
                timing="unknown",
                hold_until_utc=None,
                next_event=None,
                calendar_covered=False,
            )

    evidence_deadline = min(
        (
            proof.valid_until_utc
            for proof in assessment.evidence
            if proof.contribution is not None and proof.valid_until_utc is not None
        ),
        default=None,
    )
    if evidence_deadline is not None:
        if now < evidence_deadline:
            deadlines.append(evidence_deadline)
        else:
            current = replace(
                current,
                score=None,
                bias=DirectionalBias.UNKNOWN,
                confidence="unknown",
                impact="unknown",
                contradictory=False,
                evidence=(),
            )
    return current, min(deadlines)


def _calendar_change(assessment: MarketSentiment) -> datetime | None:
    if assessment.timing == "hold":
        return assessment.hold_until_utc
    if assessment.timing == "upcoming" and assessment.next_event is not None:
        scheduled = assessment.next_event.scheduled_at_utc
        if scheduled is not None and assessment.event_risk is EventRisk.MEDIUM:
            return scheduled - FED_HOLD_BEFORE
        return scheduled
    return None
