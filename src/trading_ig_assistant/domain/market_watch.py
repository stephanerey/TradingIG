"""Metadata and coverage for observation-only market sources."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

if TYPE_CHECKING:
    from trading_ig_assistant.domain.market_sentiment import MarketSentiment


EIA_CALENDAR_SOURCE = "eia-wpsr-calendar"
EIA_CALENDAR_REFERENCE = "https://www.eia.gov/petroleum/supply/weekly/schedule.php"
EIA_REPORT_TITLE = "Weekly Petroleum Status Report"
EIA_STANDARD_TAG = "eia-wpsr-standard"
EIA_EXCEPTION_TAG = "eia-wpsr-alternate"
EUROSTAT_CALENDAR_REFERENCE = "https://ec.europa.eu/eurostat/web/main/news/release-calendar"
EUROSTAT_STANDARD_TIME_TAG = "eurostat-standard-release-time"
EUROSTAT_STANDARD_RELEASE_TIME = time(11)
# The monthly STS releases, trade bulletin and HICP use 11:00 CET/CEST.
# https://ec.europa.eu/eurostat/cache/metadata/EN/sts_esms.htm#ac_10
# https://ec.europa.eu/eurostat/cache/metadata/en/ext_go_agg_esms.htm
# HICP Methodological Manual, section 11.5.2:
# https://ec.europa.eu/eurostat/documents/3859598/18594110/KS-GQ-24-003-EN-N.pdf#page=344
EUROSTAT_STANDARD_RELEASES = frozenset({
    "industrial production",
    "industrial producer prices, domestic market",
    "production in construction",
    "services production",
    "retail trade",
    "international trade in goods",
    "inflation (hicp)",
    "flash estimate inflation euro area",
})
FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED = "calendar_future_month_unpublished"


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
    year: int | None = None
    quarter: int | None = None
    advance_estimate: bool = False

    def __post_init__(self) -> None:
        if self.metric != "us_real_gdp_annualized_qoq_pct" or (
            not isinstance(self.change_pct, Decimal)
            or not self.change_pct.is_finite()
            or abs(self.change_pct.as_tuple().exponent) > 3
            or self.change_pct.copy_abs() >= 100
        ):
            raise ValueError("watch value requires a known metric and a bounded decimal percentage")
        valid_quarter = (
            self.year is not None and 1900 <= self.year <= 9999 and self.quarter in range(1, 5)
        )
        without_quarter = self.year is None and self.quarter is None and not self.advance_estimate
        if not (valid_quarter or without_quarter):
            raise ValueError("watch value requires an exact quarter for an advance estimate")


@dataclass(frozen=True)
class WatchConsensus:
    value: WatchValue
    source_url: str
    published_date: date
    received_at_utc: datetime

    def __post_init__(self) -> None:
        expected_url = (
            "https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/"
            f"spf-q{self.value.quarter}-{self.value.year}"
        )
        if (
            self.value.year is None or self.value.advance_estimate
            or self.source_url != expected_url
            or self.received_at_utc.utcoffset() != UTC.utcoffset(self.received_at_utc)
            or self.published_date > self.received_at_utc.date()
        ):
            raise ValueError("consensus requires dated, attributed professional survey evidence")

    def matches(self, actual: WatchValue) -> bool:
        return actual.advance_estimate and (
            actual.metric, actual.year, actual.quarter
        ) == (self.value.metric, self.value.year, self.value.quarter)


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
    published_date: date | None = None
    consensus: WatchConsensus | None = None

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
        if self.published_date is not None and (
            self.published_at_utc is not None or self.published_date > self.observed_at_utc.date()
            or self.scheduled_at_utc is not None or self.scheduled_date is not None
        ):
            raise ValueError("a date-only release must be observed and distinct from an exact time")
        if self.consensus is not None and (
            self.verification != "official"
            or (self.published_value is None and self.source_url != self.consensus.source_url)
            or (
                self.published_value is not None
                and (
                    not self.consensus.matches(self.published_value)
                    or not self.consensus.received_at_utc < self.published_at_utc
                )
            )
        ):
            raise ValueError("consensus must precede the matching official advance estimate")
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
    calendar_covered_until_utc: datetime | None = None

    def __post_init__(self) -> None:
        if self.status not in {"available", "partial", "unavailable", "disabled", "quota"}:
            raise ValueError("market watch source status is not recognized")
        if self.credits < 0 or len(self.items) > 200:
            raise ValueError("market watch result exceeds its bounded contract")
        if self.items and self.status not in {"available", "partial"}:
            raise ValueError("unavailable market watch results cannot contain observations")
        covered_until = self.calendar_covered_until_utc
        if covered_until is not None and (
            self.status != "partial" or covered_until.utcoffset() != UTC.utcoffset(covered_until)
        ):
            raise ValueError("partial calendar coverage requires an exclusive UTC bound")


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
    observed_items: int | None = None
    useful_items: int | None = None
    useful_markets: tuple[CanonicalUnderlyingId, ...] = ()
    publication_delay_seconds: int | None = None
    publication_delay_samples: int = 0
    publication_delay_measured_at_utc: datetime | None = None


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
    # Scoring retains recently elapsed events beyond the visible, upcoming-only agenda.
    calendar_evidence: tuple[WatchItem, ...] = ()
