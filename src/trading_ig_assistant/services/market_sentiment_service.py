"""Explainable research hypotheses from attributable watch metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from urllib.parse import SplitResult, urlsplit
from zoneinfo import ZoneInfo

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import (
    SENTIMENT_HORIZONS,
    SENTIMENT_POLICY_VERSION,
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import (
    EIA_CALENDAR_REFERENCE,
    EIA_EXCEPTION_TAG,
    EIA_REPORT_TITLE,
    EIA_STANDARD_TAG,
    EUROSTAT_CALENDAR_REFERENCE,
    EUROSTAT_STANDARD_RELEASE_TIME,
    EUROSTAT_STANDARD_RELEASES,
    EUROSTAT_STANDARD_TIME_TAG,
    WatchItem,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_intelligence_service import (
    canonicalize_source_url,
    normalize_headline,
)
from trading_ig_assistant.services.market_news_relevance import market_news_relevance_rank

__all__ = ["GDP_BACKGROUND_LIFETIME", "SENTIMENT_POLICY_VERSION", "score_market_sentiment"]

FED_HOLD_BEFORE = timedelta(minutes=30)
FED_HOLD_AFTER = timedelta(minutes=15)
GDP_BACKGROUND_LIFETIME = timedelta(days=120)
_FED_HOST = "www.federalreserve.gov"
_EIA_HOST = "www.eia.gov"
_FOMC_STATEMENT_PATH = re.compile(r"/newsevents/pressreleases/monetary\d{8}a\.htm")
_FED_ACTION_REASONS = {"lower": "fed_rate_cut", "raise": "fed_rate_hike"}
_EUROSTAT_GDP_PATH = "/eurostat/databrowser/view/namq_10_gdp/default/table"
_FRANCE_ZONE = ZoneInfo("Europe/Paris")
_CALENDAR_ZONE = ZoneInfo("Europe/Luxembourg")
_HEDGED_CLAIM = re.compile(
    r"\b(?:if|may|might|could|would|can|will|expected|expects|forecasts?|plans?|seeks?|"
    r"likely|reportedly|no|not|never|denies|denied|allegedly)\b"
)


@dataclass(frozen=True)
class _HeadlineRule:
    market: CanonicalUnderlyingId
    category: ContextCategory
    host: str
    path_prefix: str
    pattern: re.Pattern[str]
    reason: str
    family: str
    points: int


_RULES = (
    _HeadlineRule(
        CanonicalUnderlyingId.US_CRUDE,
        ContextCategory.ENERGY,
        _EIA_HOST,
        "/todayinenergy/",
        re.compile(
            r"^(?:u s )?(?:crude oil|oil) (?:production|supply) "
            r"(?:(?:has been|was|is|has) )?"
            r"(?:halted|shut down|fell|declined|cut|fallen|decreased)\b"
        ),
        "oil_supply_drop",
        "crude_supply",
        50,
    ),
    _HeadlineRule(
        CanonicalUnderlyingId.US_CRUDE,
        ContextCategory.ENERGY,
        _EIA_HOST,
        "/todayinenergy/",
        re.compile(
            r"^(?:u s )?(?:crude oil|oil) (?:production|supply) "
            r"(?:(?:has been|was|is|has) )?(?:resumed|rose|risen|increased|rebounded)\b"
        ),
        "oil_supply_rise",
        "crude_supply",
        -50,
    ),
    _HeadlineRule(
        CanonicalUnderlyingId.SPOT_GOLD,
        ContextCategory.CENTRAL_BANK,
        _FED_HOST,
        "/newsevents/pressreleases/monetary",
        re.compile(
            r"^(?:the )?federal reserve (?:lowers|lowered|cuts|cut|reduces|reduced) "
            r"(?:the )?target range for (?:the )?federal funds rate\b"
        ),
        "fed_rate_cut",
        "fed_rates",
        35,
    ),
    _HeadlineRule(
        CanonicalUnderlyingId.SPOT_GOLD,
        ContextCategory.CENTRAL_BANK,
        _FED_HOST,
        "/newsevents/pressreleases/monetary",
        re.compile(
            r"^(?:the )?federal reserve (?:raises|raised|hikes|hiked|increases|increased) "
            r"(?:the )?target range for (?:the )?federal funds rate\b"
        ),
        "fed_rate_hike",
        "fed_rates",
        -35,
    ),
)
_FED_DECISIONS = {"fomc meeting", "fomc press conference", "fomc rate decision"}
_OTHER_CALENDARS = {"www.bea.gov", "www.bls.gov", "ec.europa.eu"}
_EUROSTAT_INFORMATIONAL_RELEASES = {"job vacancy", "labour cost index"}


@dataclass(frozen=True)
class _CalendarTiming:
    risk: EventRisk
    timing: str
    until_utc: datetime | None = None
    item: WatchItem | None = None
    last_hold_end_utc: datetime | None = None


def score_market_sentiment(
    market: CanonicalUnderlyingId,
    items: tuple[WatchItem, ...],
    *,
    as_of_utc: datetime,
    horizon: SentimentHorizon = SentimentHorizon.INTRADAY,
    calendar_covered: bool = False,
) -> MarketSentiment:
    """Return the versioned methodology, eligible evidence and known timing at a clock instant."""

    if as_of_utc.tzinfo is None or as_of_utc.utcoffset() != UTC.utcoffset(as_of_utc):
        raise ValueError("market sentiment evaluation must use UTC")
    duration = SENTIMENT_HORIZONS[horizon]
    relevant = tuple(
        item for item in items if market in item.markets and _evidence_receipt(item) <= as_of_utc
    )
    timing = _calendar_timing(relevant, as_of_utc, duration, calendar_covered=calendar_covered)
    evidence = _directional_evidence(market, relevant, as_of_utc, duration)
    points = tuple(row.contribution for row in evidence if row.contribution is not None)
    contradictory = any(point < 0 for point in points) and any(point > 0 for point in points)
    score = max(-100, min(100, sum(points))) if points else None
    bias = DirectionalBias.UNKNOWN
    if score is not None:
        bias = (
            DirectionalBias.BULLISH
            if score > 0
            else DirectionalBias.BEARISH
            if score < 0
            else DirectionalBias.NEUTRAL
        )
    confidence = "unknown"
    impact = "unknown"
    if points:
        largest = max(map(abs, points))
        confidence = "low" if contradictory or largest < 10 else "medium"
        impact = "high" if largest >= 40 else "medium" if largest >= 10 else "low"
    return MarketSentiment(
        market=market,
        as_of_utc=as_of_utc,
        horizon=horizon,
        score=score,
        bias=bias,
        confidence=confidence,
        impact=impact,
        event_risk=timing.risk,
        timing=timing.timing,
        hold_until_utc=timing.until_utc,
        next_event=timing.item,
        contradictory=contradictory,
        evidence=evidence,
        calendar_covered=calendar_covered,
        background=_quarterly_gdp_background(market, relevant, as_of_utc),
        last_hold_end_utc=timing.last_hold_end_utc,
    )


def qualified_news_score(assessment: MarketSentiment, now: datetime) -> int | None:
    if (
        assessment.score is None or assessment.contradictory
        or assessment.as_of_utc.tzinfo is None or assessment.as_of_utc.utcoffset() != timedelta(0)
        or assessment.as_of_utc > now
    ):
        return None
    contributors = tuple(item for item in assessment.evidence if item.contribution is not None)
    if not contributors or any(
        item.valid_until_utc is None or now >= item.valid_until_utc
        or (item.item.evidence_received_at_utc or item.item.observed_at_utc) > now
        for item in contributors
    ):
        return None
    return assessment.score


def _quarterly_gdp_background(
    market: CanonicalUnderlyingId, items: tuple[WatchItem, ...], now: datetime
) -> SentimentEvidence | None:
    if market is not CanonicalUnderlyingId.FRANCE_40:
        return None

    today = now.astimezone(_FRANCE_ZONE).date()
    latest = max(
        (
            (release, item)
            for item in items
            if (release := item.gdp_release) is not None
            and release.period_end < today
            and item.category is ContextCategory.GROWTH
            and item.updated_at_utc is not None
            and (source := _official_reference(item)) is not None
            and source.hostname == "ec.europa.eu"
            and source.path == _EUROSTAT_GDP_PATH
        ),
        key=lambda pair: (
            pair[0].period_end,
            pair[1].observed_at_utc,
            pair[1].updated_at_utc,
            pair[1].item_id,
        ),
        default=None,
    )
    if latest is None:
        return None

    release, item = latest
    expiry_date = release.period_end + GDP_BACKGROUND_LIFETIME
    expires = datetime.combine(expiry_date, time.min, tzinfo=_FRANCE_ZONE).astimezone(UTC)
    if now >= expires:
        return None

    points = max(-20, min(20, round(release.change_pct * 50)))
    return SentimentEvidence(item, points, "fr_gdp_background", expires)


def _directional_evidence(
    market: CanonicalUnderlyingId,
    relevant: tuple[WatchItem, ...],
    now: datetime,
    duration: timedelta,
) -> tuple[SentimentEvidence, ...]:
    evidence: list[SentimentEvidence] = []
    accepted: set[tuple[str, bool]] = set()
    seen_links: set[str] = set()
    seen_titles: set[str] = set()
    candidates = sorted(
        (
            item
            for item in relevant
            if item.gdp_release is None
            and item.scheduled_at_utc is None
            and item.scheduled_date is None
            and (
                market not in (CanonicalUnderlyingId.FRANCE_40, CanonicalUnderlyingId.GERMANY_40)
                or market_news_relevance_rank(market, item) > 0
            )
        ),
        key=lambda item: (
            _evidence_receipt(item),
            item.published_at_utc or item.observed_at_utc,
            item.item_id,
        ),
        reverse=True,
    )
    for item in candidates:
        expires = (item.published_at_utc or _evidence_receipt(item)) + duration
        if expires <= now:
            continue
        if item.verification != "official" or item.source_url is None:
            evidence.append(SentimentEvidence(item, None, "unverified_source", expires))
            continue
        if item.published_at_utc is None:
            evidence.append(SentimentEvidence(item, None, "unknown_publication_time", expires))
            continue

        headline = normalize_headline(item.title)
        link = canonicalize_source_url(item.source_url)
        if "census-economic-indicators-rss" in item.tags:
            # The Census Bureau links different releases to the same rolling landing page.
            link = item.item_id
        if link in seen_links:
            evidence.append(SentimentEvidence(item, None, "duplicate_evidence", expires))
            continue
        seen_links.add(link)
        fed_action = _attested_fed_action(market, item, headline)
        rule = _headline_rule(market, item, headline, fed_action)
        if rule is None:
            if "national-macro-release" in item.tags:
                reason = (
                    "national_release_with_survey" if item.consensus is not None
                    else "national_release_without_consensus"
                )
            else:
                reason = "fed_rate_hold" if fed_action == "maintain" else "unsupported_claim"
            evidence.append(SentimentEvidence(item, None, reason, expires))
            continue
        if headline in seen_titles:
            evidence.append(SentimentEvidence(item, None, "duplicate_evidence", expires))
            continue
        seen_titles.add(headline)
        group = (rule.family, rule.points > 0)
        if group in accepted:
            evidence.append(SentimentEvidence(item, None, "duplicate_evidence", expires))
            continue
        accepted.add(group)
        weight = (expires - now) / duration
        magnitude = max(1, round(abs(rule.points) * weight))
        points = magnitude if rule.points > 0 else -magnitude
        evidence.append(SentimentEvidence(item, points, rule.reason, expires))
    return tuple(sorted(evidence, key=lambda row: row.contribution is None))


def _evidence_receipt(item: WatchItem) -> datetime:
    return item.evidence_received_at_utc or item.observed_at_utc


def _headline_rule(
    market: CanonicalUnderlyingId, item: WatchItem, headline: str, fed_action: str | None
) -> _HeadlineRule | None:
    if "?" in item.title or "？" in item.title or _HEDGED_CLAIM.search(headline):
        return None
    source = _official_reference(item)
    if source is None:
        return None
    fed_reason = _FED_ACTION_REASONS.get(fed_action or "")
    return next(
        (
            rule
            for rule in _RULES
            if rule.market is market
            and rule.category is item.category
            and rule.host == source.hostname
            and source.path.startswith(rule.path_prefix)
            and (rule.pattern.search(headline) or rule.reason == fed_reason)
        ),
        None,
    )


def _attested_fed_action(
    market: CanonicalUnderlyingId, item: WatchItem, headline: str
) -> str | None:
    if (
        market is not CanonicalUnderlyingId.SPOT_GOLD
        or item.category is not ContextCategory.CENTRAL_BANK
        or headline != "federal reserve issues fomc statement"
    ):
        return None
    source = _official_reference(item)
    if (
        source is None or source.hostname != _FED_HOST
        or _FOMC_STATEMENT_PATH.fullmatch(source.path) is None
    ):
        return None
    actions = {
        tag.removeprefix("fed-rate-action:") for tag in item.tags
        if tag.startswith("fed-rate-action:")
    }
    return next(iter(actions)) if len(actions) == 1 else None


def _official_reference(item: WatchItem) -> SplitResult | None:
    if item.verification != "official" or item.source_url is None:
        return None
    source = urlsplit(item.source_url)
    try:
        return source if source.port in (None, 443) else None
    except ValueError:
        return None


def _calendar_timing(
    items: tuple[WatchItem, ...], now: datetime, duration: timedelta, *, calendar_covered: bool
) -> _CalendarTiming:
    today = now.astimezone(_CALENDAR_ZONE).date()
    exact: list[tuple[datetime, bool, WatchItem]] = []
    dates: list[WatchItem] = []
    for item in items:
        source = _official_reference(item)
        if source is None:
            continue
        eia_release = (
            item.source_url == EIA_CALENDAR_REFERENCE and item.title == EIA_REPORT_TITLE
            and item.category is ContextCategory.ENERGY and item.scheduled_at_utc is not None
            and item.markets == (CanonicalUnderlyingId.US_CRUDE,)
            and item.tags in ((EIA_STANDARD_TAG,), (EIA_EXCEPTION_TAG,))
        )
        major = eia_release or _has_documented_eurostat_time(item) or (
            source.hostname == _FED_HOST
            and source.path.startswith("/newsevents/")
            and "fomc" in item.tags
            and item.category is ContextCategory.CENTRAL_BANK
            and normalize_headline(item.title) in _FED_DECISIONS
        )
        if not major and source.hostname not in _OTHER_CALENDARS:
            continue
        if (
            item.source_url == EUROSTAT_CALENDAR_REFERENCE
            and normalize_headline(item.title) in _EUROSTAT_INFORMATIONAL_RELEASES
        ):
            continue
        if item.scheduled_at_utc is not None:
            exact.append((item.scheduled_at_utc, major, item))
        elif item.scheduled_date is not None and item.scheduled_date >= today:
            dates.append(item)

    holds = [
        (scheduled, item)
        for scheduled, major, item in exact
        if major and scheduled - FED_HOLD_BEFORE <= now < scheduled + FED_HOLD_AFTER
    ]
    if holds:
        latest, _ = max(holds, key=lambda pair: pair[0])
        _, selected = min(holds, key=lambda pair: (abs(pair[0] - now), pair[0], pair[1].item_id))
        return _CalendarTiming(EventRisk.HIGH, "hold", latest + FED_HOLD_AFTER, selected)

    last_hold_end = max((
        scheduled + FED_HOLD_AFTER for scheduled, major, _item in exact
        if major and scheduled + FED_HOLD_AFTER <= now
    ), default=None)
    upcoming = [row for row in exact if row[0] >= now]
    nearest = min(upcoming, key=lambda row: (row[0], row[2].item_id), default=None)
    next_day = min(dates, key=lambda item: (item.scheduled_date, item.item_id), default=None)
    if next_day is not None and (
        nearest is None or earliest_calendar_event_utc(next_day) <= nearest[0]
    ):
        if calendar_covered and earliest_calendar_event_utc(next_day) > now + duration:
            return _CalendarTiming(
                EventRisk.LOW, "distant", item=next_day, last_hold_end_utc=last_hold_end,
            )
        return _CalendarTiming(
            EventRisk.UNKNOWN, "date_only", item=next_day, last_hold_end_utc=last_hold_end,
        )
    if nearest is not None:
        if calendar_covered and nearest[0] - FED_HOLD_BEFORE > now + duration:
            return _CalendarTiming(
                EventRisk.LOW, "distant", item=nearest[2], last_hold_end_utc=last_hold_end,
            )
        return _CalendarTiming(
            EventRisk.MEDIUM if nearest[1] else EventRisk.UNKNOWN, "upcoming", item=nearest[2],
            last_hold_end_utc=last_hold_end,
        )
    return (
        _CalendarTiming(EventRisk.LOW, "clear", last_hold_end_utc=last_hold_end)
        if calendar_covered
        else _CalendarTiming(EventRisk.UNKNOWN, "unknown")
    )


def _has_documented_eurostat_time(item: WatchItem) -> bool:
    return (
        item.source_url == EUROSTAT_CALENDAR_REFERENCE
        and EUROSTAT_STANDARD_TIME_TAG in item.tags
        and item.title.casefold() in EUROSTAT_STANDARD_RELEASES
        and item.scheduled_at_utc is not None
        and item.scheduled_at_utc.astimezone(_CALENDAR_ZONE).time()
        == EUROSTAT_STANDARD_RELEASE_TIME
    )


def earliest_calendar_event_utc(event: WatchItem) -> datetime:
    """Use the start of a date-only event's local day as its earliest possible time."""
    if event.scheduled_at_utc is not None:
        return event.scheduled_at_utc
    if event.scheduled_date is None:
        raise ValueError("a calendar entry requires a date")
    return datetime.combine(event.scheduled_date, time.min, tzinfo=_CALENDAR_ZONE).astimezone(UTC)
