"""Versioned, evidence-linked market sentiment and event timing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

if TYPE_CHECKING:
    from trading_ig_assistant.services.market_news_analysis import MarketNewsAssessment


SENTIMENT_POLICY_VERSION = "sentiment-watch-v8"


class SentimentHorizon(StrEnum):
    INTRADAY = "intraday"
    DAY = "day"
    WEEK = "week"


SENTIMENT_HORIZONS = {
    SentimentHorizon.INTRADAY: timedelta(hours=6),
    SentimentHorizon.DAY: timedelta(hours=24),
    SentimentHorizon.WEEK: timedelta(days=7),
}


@dataclass(frozen=True)
class SentimentEvidence:
    item: WatchItem
    contribution: int | None
    reason_code: str
    valid_until_utc: datetime | None


@dataclass(frozen=True)
class MarketSentiment:
    market: CanonicalUnderlyingId
    as_of_utc: datetime
    horizon: SentimentHorizon
    score: int | None
    bias: DirectionalBias
    confidence: str
    impact: str
    event_risk: EventRisk
    timing: str
    hold_until_utc: datetime | None
    next_event: WatchItem | None
    contradictory: bool
    evidence: tuple[SentimentEvidence, ...]
    policy_version: str = SENTIMENT_POLICY_VERSION
    calendar_covered: bool = False
    background: SentimentEvidence | None = None
    last_hold_end_utc: datetime | None = None


@dataclass(frozen=True)
class MarketNewsAnalysisState:
    market: CanonicalUnderlyingId
    horizon: SentimentHorizon
    status: str
    assessment: MarketNewsAssessment | None = None
