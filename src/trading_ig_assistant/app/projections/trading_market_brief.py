"""A read-only market summary for the daily trading workspace."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerVM
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationRow,
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

_EQUITY_INDICES = {
    CanonicalUnderlyingId.FRANCE_40,
    CanonicalUnderlyingId.GERMANY_40,
    CanonicalUnderlyingId.US_TECH_100,
}
_LABELS = {
    CanonicalUnderlyingId.FRANCE_40: "France 40",
    CanonicalUnderlyingId.GERMANY_40: "Allemagne 40",
    CanonicalUnderlyingId.US_TECH_100: "US Tech 100",
    CanonicalUnderlyingId.SPOT_GOLD: "Or Spot",
    CanonicalUnderlyingId.US_CRUDE: "Pétrole US",
}


@dataclass(frozen=True)
class TradingMarketNote:
    market: CanonicalUnderlyingId
    name: str
    technical_score: Decimal | None
    news_score: int | None
    news_bias: str
    confidence: str
    technical_at_utc: datetime | None
    news_at_utc: datetime | None
    sources: tuple[str, ...]
    next_event: WatchItem | None


@dataclass(frozen=True)
class TradingMarketBrief:
    status: str
    available_sources: int
    total_sources: int
    last_received_at_utc: datetime | None
    global_score: int | None
    global_bias: str
    global_basis: str
    scored_indices: int
    total_indices: int
    next_event: WatchItem | None
    rows: tuple[TradingMarketNote, ...]


def project_trading_market_brief(
    watch: MarketWatchSnapshot | None,
    scanner: ScannerVM | None,
    *,
    now_utc: datetime,
    followed_markets: tuple[CanonicalUnderlyingId, ...] = (),
) -> TradingMarketBrief:
    """Keep the news-based equity summary separate from actionable technical signals."""
    if now_utc.tzinfo is None or now_utc.utcoffset() != UTC.utcoffset(now_utc):
        raise ValueError("the market brief requires UTC")
    assessments = {
        item.market: item
        for item in (watch.sentiments if watch is not None and not watch.error else ())
        if item.horizon is SentimentHorizon.INTRADAY and item.as_of_utc <= now_utc
    }
    news_scores = {
        market: score
        for market, assessment in assessments.items()
        if (score := _current_news_score(assessment, now_utc)) is not None
    }
    live = scanner is not None and scanner.availability is Availability.READY and not scanner.paused
    technical = {
        item.underlying_id: item
        for item in project_scanner_observations(
            scanner, now_utc=now_utc, rest_status="connected", stream_status="live"
        )
    } if live and scanner is not None else {}
    indices = tuple(score for market, score in news_scores.items() if market in _EQUITY_INDICES)
    basis = "news"
    if len(indices) < 2:
        technical_indices = tuple(
            score for market in _EQUITY_INDICES
            if (score := _signed_technical_score(technical.get(market))) is not None
        )
        if len(technical_indices) >= 2:
            indices, basis = technical_indices, "technical"
    global_score, bias = _global_bias(indices)

    next_event = min(
        (event for assessment in assessments.values()
         if (event := _upcoming(assessment, now_utc)) is not None),
        key=lambda event: event.scheduled_at_utc,
        default=None,
    )
    watched = tuple(
        source for source in (watch.sources if watch is not None else ())
        if source.kind in {"official", "calendar"}
    )
    available = tuple(
        source.last_success_at_utc for source in watched
        if source.status in {"available", "partial"}
        and source.last_success_at_utc is not None
        and timedelta(0) <= now_utc - source.last_success_at_utc
        <= timedelta(seconds=source.interval_seconds * 2)
    )
    return TradingMarketBrief(
        status=_watch_status(watch),
        available_sources=len(available),
        total_sources=len(watched),
        last_received_at_utc=max(available, default=None),
        global_score=global_score,
        global_bias=bias,
        global_basis=basis if global_score is not None else "unknown",
        scored_indices=len(indices),
        total_indices=len(_EQUITY_INDICES),
        next_event=next_event,
        rows=tuple(
            _market_note(
                market, technical.get(market), assessments.get(market),
                news_scores.get(market), now_utc,
            )
            for market in dict.fromkeys(followed_markets)
            if market in _LABELS
        ),
    )


def _market_note(
    market: CanonicalUnderlyingId,
    technical: ScannerObservationRow | None,
    assessment: MarketSentiment | None,
    score: int | None,
    now: datetime,
) -> TradingMarketNote:
    return TradingMarketNote(
        market=market,
        name=technical.name if technical else _LABELS[market],
        technical_score=technical.technical_score if technical else None,
        news_score=score,
        news_bias=assessment.bias.value if assessment and score is not None else "unknown",
        confidence=assessment.confidence if assessment and score is not None else "unknown",
        technical_at_utc=technical.evaluated_at_utc if technical else None,
        news_at_utc=assessment.as_of_utc if assessment and score is not None else None,
        sources=tuple(dict.fromkeys(
            evidence.item.source for evidence in assessment.evidence
            if evidence.contribution is not None
        )) if assessment and score is not None else (),
        next_event=_upcoming(assessment, now) if assessment else None,
    )


def _current_news_score(assessment: MarketSentiment, now: datetime) -> int | None:
    if assessment.score is None or assessment.contradictory:
        return None
    contributors = tuple(item for item in assessment.evidence if item.contribution is not None)
    if not contributors or any(
        item.valid_until_utc is None or now >= item.valid_until_utc
        or (item.item.evidence_received_at_utc or item.item.observed_at_utc) > now
        for item in contributors
    ):
        return None
    return assessment.score


def _global_bias(indices: tuple[int, ...]) -> tuple[int | None, str]:
    if len(indices) < 2:
        return None, "unknown"
    score = round(sum(indices) / len(indices))
    if any(value > 0 for value in indices) and any(value < 0 for value in indices):
        return score, "mixed"
    direction = "bullish" if any(value > 0 for value in indices) else "neutral"
    if any(value < 0 for value in indices):
        direction = "bearish"
    return score, direction


def _signed_technical_score(row: ScannerObservationRow | None) -> int | None:
    if (
        row is None or row.signal is None or row.technical_score is None
        or row.state is ScannerObservationState.RESTRICTED
        or not row.technical_score.is_finite()
        or not 0 <= row.technical_score <= 100
    ):
        return None
    if row.signal.side == SignalSide.BUY:
        return round(row.technical_score)
    if row.signal.side == SignalSide.SELL:
        return -round(row.technical_score)
    return 0


def _upcoming(assessment: MarketSentiment, now: datetime) -> WatchItem | None:
    item = assessment.next_event
    if item is None or item.verification != "official" or item.scheduled_at_utc is None:
        return None
    heard = item.evidence_received_at_utc or item.observed_at_utc
    return item if heard <= now <= item.scheduled_at_utc else None


def _watch_status(watch: MarketWatchSnapshot | None) -> str:
    if watch is None or watch.error:
        return "unavailable"
    if watch.busy:
        return "collecting"
    return "active" if watch.running else "paused"
