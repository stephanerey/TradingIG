"""Metadata and coverage for observation-only market sources."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

if TYPE_CHECKING:
    from trading_ig_assistant.domain.market_sentiment import MarketSentiment


@dataclass(frozen=True)
class QuarterlyGdpRelease:
    """Actual quarter-on-quarter growth in real GDP, in percent."""

    year: int
    quarter: int
    change_pct: Decimal

    def __post_init__(self) -> None:
        if type(self.year) is not int or not 1 <= self.year < 9999:
            raise ValueError("quarterly GDP requires a valid reference year")
        if type(self.quarter) is not int or not 1 <= self.quarter <= 4:
            raise ValueError("quarterly GDP requires a reference quarter from 1 to 4")
        if (
            not isinstance(self.change_pct, Decimal)
            or not self.change_pct.is_finite()
            or abs(self.change_pct.as_tuple().exponent) > 6
            or self.change_pct.copy_abs() > Decimal("100")
        ):
            raise ValueError("quarterly GDP variation must be a finite decimal percentage")

    @property
    def period_end(self) -> date:
        month = self.quarter * 3
        return date(self.year, month, monthrange(self.year, month)[1])


@dataclass(frozen=True)
class WatchValue:
    """Factual figure in a public release, independent of a directional judgment."""

    metric: str
    change_pct: Decimal

    def __post_init__(self) -> None:
        if self.metric != "us_real_gdp_annualized_qoq_pct" or (
            not isinstance(self.change_pct, Decimal)
            or not self.change_pct.is_finite()
            or abs(self.change_pct.as_tuple().exponent) > 3
            or self.change_pct.copy_abs() >= 100
        ):
            raise ValueError("watch value requires a known metric and a bounded decimal percentage")


@dataclass(frozen=True)
class WatchItem:
    item_id: str
    title: str
    source: str
    source_url: str | None
    category: ContextCategory
    observed_at_utc: datetime
    published_at_utc: datetime | None = None
    scheduled_at_utc: datetime | None = None
    updated_at_utc: datetime | None = None
    verification: str = "official"
    tags: tuple[str, ...] = ()
    author: str | None = None
    markets: tuple[CanonicalUnderlyingId, ...] = ()
    scheduled_date: date | None = None
    gdp_release: QuarterlyGdpRelease | None = None
    evidence_received_at_utc: datetime | None = None
    published_value: WatchValue | None = None

    def __post_init__(self) -> None:
        if not self.item_id.strip() or not self.title.strip() or not self.source.strip():
            raise ValueError("market watch identity, title and source are required")
        if self.gdp_release is not None and (
            not isinstance(self.gdp_release, QuarterlyGdpRelease)
            or self.scheduled_at_utc is not None
            or self.scheduled_date is not None
        ):
            raise ValueError("an actual quarterly GDP release cannot be scheduled")
        if self.published_value is not None and (
            not isinstance(self.published_value, WatchValue)
            or self.published_at_utc is None
            or self.verification != "official"
            or self.gdp_release is not None
        ):
            raise ValueError("a public figure requires an official, dated release")
        if self.scheduled_at_utc is not None and self.scheduled_date is not None:
            raise ValueError("a watch item has one schedule precision")
        if (self.scheduled_at_utc is not None or self.scheduled_date is not None) and (
            self.published_at_utc is not None
        ):
            raise ValueError("a watch item cannot be both an announcement and a scheduled release")
        if self.verification not in {"official", "original_link", "unconfirmed"}:
            raise ValueError("market watch attribution is not recognized")
        for value in (
            self.observed_at_utc,
            self.published_at_utc,
            self.scheduled_at_utc,
            self.updated_at_utc,
            self.evidence_received_at_utc,
        ):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value)
            ):
                raise ValueError("market watch timestamps must use UTC")
        if (
            self.evidence_received_at_utc is not None
            and self.evidence_received_at_utc < self.observed_at_utc
        ):
            raise ValueError("watch evidence cannot precede its first receipt")
        for value in (self.published_at_utc, self.updated_at_utc):
            if value is not None and value > self.observed_at_utc:
                raise ValueError("observed source metadata cannot be future-dated")
        if self.source_url is not None:
            url = urlsplit(self.source_url)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username
                or url.password
                or any(character.isspace() for character in self.source_url)
            ):
                raise ValueError("market watch links must be public HTTPS URLs")


@dataclass(frozen=True)
class WatchResult:
    items: tuple[WatchItem, ...]
    credits: int = 0
    status: str = "available"
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.status not in {"available", "partial", "unavailable", "disabled", "quota"}:
            raise ValueError("market watch source status is not recognized")
        if self.credits < 0 or len(self.items) > 200:
            raise ValueError("market watch result exceeds its bounded contract")
        if self.items and self.status not in {"available", "partial"}:
            raise ValueError("unavailable market watch results cannot contain observations")


@dataclass(frozen=True)
class WatchSource:
    source_id: str
    name: str
    kind: str
    interval_seconds: int
    poll: Callable[[datetime], WatchResult]
    uses_credits: bool = False

    def __post_init__(self) -> None:
        if not self.source_id.strip() or not self.name.strip():
            raise ValueError("market watch source requires an identity and label")
        if self.kind not in {"official", "calendar", "discovery", "tavily"}:
            raise ValueError("market watch source family is not recognized")
        if self.interval_seconds <= 0:
            raise ValueError("market watch polling interval must be positive")


@dataclass(frozen=True)
class WatchSourceState:
    source_id: str
    name: str
    kind: str
    interval_seconds: int
    status: str = "idle"
    last_attempt_at_utc: datetime | None = None
    last_success_at_utc: datetime | None = None
    next_due_at_utc: datetime | None = None
    credits: int = 0
    gap_seconds: int = 0
    detail: str | None = None


@dataclass(frozen=True)
class MarketWatchSnapshot:
    running: bool
    busy: bool
    discovery_enabled: bool
    events: tuple[WatchItem, ...]
    sources: tuple[WatchSourceState, ...]
    error: str | None = None
    sentiments: tuple[MarketSentiment, ...] = ()
    auto_start_public: bool = False
    auto_start_save_failed: bool = False
