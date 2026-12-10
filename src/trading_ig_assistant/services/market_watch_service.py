"""Bounded observations and durable coverage using the existing append-only journal."""

from __future__ import annotations

import json
from bisect import bisect_right
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from threading import RLock
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_sentiment import (
    SENTIMENT_HORIZONS,
    MarketSentiment,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    QuarterlyGdpRelease,
    WatchItem,
    WatchResult,
    WatchSource,
    WatchSourceState,
    WatchValue,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
)
from trading_ig_assistant.services.market_news_relevance import official_policy_markets
from trading_ig_assistant.services.market_sentiment_service import (
    GDP_BACKGROUND_LIFETIME,
    score_market_sentiment,
)

_SCOPE = "market-watch:public"
_NEWS_RECEIPTS = "market-watch:metadata"
_CALENDAR_RECEIPTS = "market-watch:calendar"
_GDP_RECEIPTS = "market-watch:gdp"
_RECEIPTS = (_NEWS_RECEIPTS, _CALENDAR_RECEIPTS, _GDP_RECEIPTS)
_CALENDAR_ZONE = ZoneInfo("Europe/Luxembourg")
_FED_CALENDAR_ZONE = ZoneInfo("America/New_York")
_RECORD = "market_watch_metadata"
_POLL = "market_watch_poll"
_MEMORY_LIMIT = 600
_VIEW_LIMIT = 140
_COVERAGE_GAP = "coverage_gap_seconds"
_REPLAY_LIMIT = 20_000
_CALENDAR_LOOKBACK = timedelta(days=32)
_CALENDAR_SOURCE = {
    CanonicalUnderlyingId.US_TECH_100: "fed-fomc-calendar",
    CanonicalUnderlyingId.SPOT_GOLD: "fed-fomc-calendar",
    CanonicalUnderlyingId.FRANCE_40: "eurostat-release-calendar",
    CanonicalUnderlyingId.GERMANY_40: "eurostat-release-calendar",
}


@dataclass(frozen=True)
class MarketWatchReplayHistory:
    """Receipt-bounded context prepared once for an offline comparison."""

    starts_at_utc: datetime
    ends_at_utc: datetime
    _calendar: tuple[JournalEvent, ...]
    _news: tuple[JournalEvent, ...]
    _macro: tuple[JournalEvent, ...]
    _polls: tuple[JournalEvent, ...]
    _calendar_sources: tuple[WatchSource, ...]

    def fingerprint(self) -> str:
        """Identify the frozen receipts and coverage settings without exposing their contents."""
        digest = sha256(b"market-watch-replay:v1\n")
        for source in sorted(self._calendar_sources, key=lambda source: source.source_id):
            digest.update(f"{source.source_id}:{source.interval_seconds}\n".encode())
        for stream in (self._calendar, self._news, self._macro, self._polls):
            for event in stream:
                row = [event.event_id, event.timestamp_text(), event.payload]
                digest.update(json.dumps(row, sort_keys=True, separators=(",", ":")).encode())
                digest.update(b"\n")
        return digest.hexdigest()

    def score(self, market: CanonicalUnderlyingId, as_of_utc: datetime) -> MarketSentiment:
        if not self.starts_at_utc <= as_of_utc <= self.ends_at_utc:
            raise ValueError("Decision is outside the prepared watch history.")
        calendar_end = bisect_right(self._calendar, as_of_utc, key=_received_at)
        news_start = bisect_right(self._news, as_of_utc - timedelta(hours=24), key=_received_at)
        news_end = bisect_right(self._news, as_of_utc, key=_received_at)
        polls = self._polls[: bisect_right(self._polls, as_of_utc, key=_received_at)]
        coverage = {poll.instrument_id: poll for poll in polls}
        macro_end = bisect_right(self._macro, as_of_utc, key=_received_at)
        receipts = (
            *self._calendar[:calendar_end],
            *self._news[news_start:news_end],
            *self._macro[:macro_end],
        )
        calendar, news = _recent_items(receipts, as_of_utc, for_scoring=True)
        return score_market_sentiment(
            market,
            (*calendar, *news),
            as_of_utc=as_of_utc,
            calendar_covered=_calendar_covered(
                market,
                coverage,
                self._calendar_sources,
                as_of_utc,
            ),
        )


class MarketWatchService:
    def __init__(
        self,
        sources: tuple[WatchSource, ...],
        journal: JournalEventRepository,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if len({source.source_id for source in sources}) != len(sources):
            raise ValueError("watch source identities must be unique")
        self._sources = sources
        self._journal = journal
        self._now = now
        self._lock = RLock()
        self._history: dict[str, deque[JournalEvent]] = {
            instrument: deque(maxlen=_MEMORY_LIMIT) for instrument in _RECEIPTS
        }
        self._last_attempts: dict[str, JournalEvent] = {}
        self._loaded = False

    def load(self) -> None:
        """Restore only bounded metadata, independently of the trading account."""

        with self._lock:
            if self._loaded:
                return
        history = {
            instrument: deque(
                reversed(
                    self._journal.recent_events_for_instrument(
                        account_ref=_SCOPE,
                        instrument_id=instrument,
                        event_types=(_RECORD,),
                        limit=_MEMORY_LIMIT,
                    )
                ),
                maxlen=_MEMORY_LIMIT,
            )
            for instrument in _RECEIPTS
        }
        last_attempts: dict[str, JournalEvent] = {}
        for source in self._sources:
            latest = self._journal.recent_events_for_instrument(
                account_ref=_SCOPE, instrument_id=source.source_id, event_types=(_POLL,), limit=1
            )
            if latest:
                last_attempts[source.source_id] = latest[0]
        with self._lock:
            self._history = history
            self._last_attempts = last_attempts
            self._loaded = True

    def due(self, *, discovery_enabled: bool) -> bool:
        with self._lock:
            if not self._loaded:
                return True
            return bool(self._due_sources(self._now(), discovery_enabled))

    def collect(self, *, discovery_enabled: bool, cancelled: Callable[[], bool]) -> None:
        self.load()
        with self._lock:
            sources = self._due_sources(self._now(), discovery_enabled)
        for source in sources:
            if cancelled():
                break
            try:
                result = source.poll(self._now())
            except Exception:
                result = WatchResult((), status="unavailable", detail="source_error")
            self._record(source, result, self._now())

    def snapshot(
        self, *, running: bool, busy: bool, discovery_enabled: bool, error: str | None = None
    ) -> MarketWatchSnapshot:
        now = self._now()
        with self._lock:
            history = tuple(event for stream in self._history.values() for event in stream)
            sources = tuple(
                self._source_state(source, now, discovery_enabled) for source in self._sources
            )
            coverage = dict(self._last_attempts)
        calendar, news = _recent_items(history, now)
        active_calendar, scoring_news = _recent_items(history, now, for_scoring=True)
        scoring_items = (*active_calendar, *scoring_news)
        sentiments = tuple(
            score_market_sentiment(
                market,
                scoring_items,
                as_of_utc=now,
                horizon=horizon,
                calendar_covered=_calendar_covered(market, coverage, self._sources, now),
            )
            for market in CanonicalUnderlyingId
            for horizon in SentimentHorizon
        )
        events = tuple((*calendar[: _VIEW_LIMIT // 2], *news[: _VIEW_LIMIT // 2]))
        return MarketWatchSnapshot(
            running, busy, discovery_enabled, events, sources, error, sentiments
        )

    def news_analysis_items(self, *, as_of_utc: datetime) -> tuple[WatchItem, ...]:
        with self._lock:
            history = tuple(event for stream in self._history.values() for event in stream)
        _, items = _recent_items(history, as_of_utc, for_scoring=True)
        return tuple(items)

    def prepare_replay_history(
        self, *, starts_at_utc: datetime, ends_at_utc: datetime
    ) -> MarketWatchReplayHistory:
        """Freeze only the journal evidence from the replay's UTC window."""

        if ends_at_utc - starts_at_utc > timedelta(days=31):
            raise ValueError("Market watch replay history spans at most 31 days.")
        calendar_sources = tuple(
            source for source in self._sources if source.source_id in _CALENDAR_SOURCE.values()
        )
        calendar = self._journal.events_for_instruments_between(
            account_ref=_SCOPE,
            instrument_ids=(_CALENDAR_RECEIPTS,),
            event_type=_RECORD,
            starts_at_utc=starts_at_utc - _CALENDAR_LOOKBACK,
            ends_at_utc=ends_at_utc,
            limit=_REPLAY_LIMIT + 1,
        )
        news = self._journal.events_for_instruments_between(
            account_ref=_SCOPE,
            instrument_ids=(_NEWS_RECEIPTS,),
            event_type=_RECORD,
            starts_at_utc=starts_at_utc - timedelta(days=1),
            ends_at_utc=ends_at_utc,
            limit=_REPLAY_LIMIT + 1,
        )
        macro = self._journal.events_for_instruments_between(
            account_ref=_SCOPE,
            instrument_ids=(_GDP_RECEIPTS,),
            event_type=_RECORD,
            starts_at_utc=starts_at_utc - GDP_BACKGROUND_LIFETIME,
            ends_at_utc=ends_at_utc,
            limit=_REPLAY_LIMIT + 1,
        )
        polls = self._journal.events_for_instruments_between(
            account_ref=_SCOPE,
            instrument_ids=tuple(source.source_id for source in calendar_sources),
            event_type=_POLL,
            starts_at_utc=starts_at_utc - timedelta(days=1),
            ends_at_utc=ends_at_utc,
            limit=_REPLAY_LIMIT + 1,
        )
        if len(calendar) + len(news) + len(macro) + len(polls) > _REPLAY_LIMIT:
            raise ValueError("Market watch replay history exceeds its receipt budget.")
        return MarketWatchReplayHistory(
            starts_at_utc,
            ends_at_utc,
            tuple(sorted(calendar, key=_received_at)),
            tuple(sorted(news, key=_received_at)),
            tuple(sorted(macro, key=_received_at)),
            tuple(sorted(polls, key=_received_at)),
            calendar_sources,
        )

    def _due_sources(self, now: datetime, discovery_enabled: bool) -> tuple[WatchSource, ...]:
        return tuple(
            source
            for source in self._sources
            if (not source.uses_credits or discovery_enabled)
            and (
                (last := self._last_attempts.get(source.source_id)) is None
                or last.timestamp_utc + timedelta(seconds=source.interval_seconds) <= now
            )
        )

    def _record(self, source: WatchSource, result: WatchResult, received_at: datetime) -> None:
        with self._lock:
            previous = self._last_attempts.get(source.source_id)
            revisions: dict[str, JournalEvent] = {}
            if source.kind in {"calendar", "official"}:
                streams = (
                    (_CALENDAR_RECEIPTS,)
                    if source.kind == "calendar"
                    else (_NEWS_RECEIPTS, _GDP_RECEIPTS)
                )
                revisions = {
                    _watch_group(event): event
                    for stream in streams
                    for event in self._history[stream]
                    if event.payload["verification"] == "official"
                }
        last_success = _read_datetime(previous.payload.get("last_success")) if previous else None
        gap = _gap(received_at, last_success, source.interval_seconds)
        if result.status == "available":
            last_success = received_at

        rows = {
            event.event_id: event
            for item in result.items
            if (event := _metadata_event(item, source.source_id, received_at)) is not None
        }
        for identity, event in tuple(rows.items()):
            previous_version = revisions.get(_watch_group(event))
            if previous_version is None:
                continue
            if previous_version.payload != event.payload and not _keep_verified_release(
                result, previous_version, event
            ):
                revision = replace(event, event_id=f"{identity}:{received_at.isoformat()}")
                rows[revision.event_id] = revision
            del rows[identity]
        poll = JournalEvent(
            event_id=f"market-watch:poll:{uuid4().hex}",
            timestamp_utc=received_at,
            event_type=_POLL,
            correlation_id=source.source_id,
            account_ref=_SCOPE,
            instrument_id=source.source_id,
            payload={
                "status": result.status,
                "credits": result.credits,
                "detail": _detail_code(result.detail),
                "last_success": _date_text(last_success),
                _COVERAGE_GAP: gap,
            },
        )
        try:
            retained = self._append_observations(rows, poll)
        except DuplicateJournalEventError:
            retained = self._append_observations(rows, poll)
        with self._lock:
            for event in retained:
                self._history[event.instrument_id].append(event)
            self._last_attempts[source.source_id] = poll

    def _append_observations(
        self, rows: dict[str, JournalEvent], poll: JournalEvent
    ) -> tuple[JournalEvent, ...]:
        existing = self._journal.existing_event_ids(tuple(rows))
        fresh = tuple(event for identity, event in rows.items() if identity not in existing)
        self._journal.append_many((*fresh, poll))
        return fresh

    def _source_state(self, source: WatchSource, now: datetime, enabled: bool) -> WatchSourceState:
        last = self._last_attempts.get(source.source_id)
        if last is None:
            return WatchSourceState(
                source.source_id,
                source.name,
                source.kind,
                source.interval_seconds,
                status="disabled" if source.uses_credits and not enabled else "idle",
            )
        last_success = _read_datetime(last.payload.get("last_success"))
        status = "disabled" if source.uses_credits and not enabled else last.payload["status"]
        if (
            status == "available"
            and last_success is not None
            and (now - last_success > timedelta(seconds=2 * source.interval_seconds))
        ):
            status = "stale"
        return WatchSourceState(
            source.source_id,
            source.name,
            source.kind,
            source.interval_seconds,
            status=status,
            last_attempt_at_utc=last.timestamp_utc,
            last_success_at_utc=last_success,
            next_due_at_utc=last.timestamp_utc + timedelta(seconds=source.interval_seconds),
            credits=last.payload["credits"],
            gap_seconds=max(
                last.payload[_COVERAGE_GAP], _gap(now, last_success, source.interval_seconds)
            ),
            detail=last.payload.get("detail"),
        )


def _received_at(event: JournalEvent) -> datetime:
    return event.timestamp_utc


def _keep_verified_release(
    result: WatchResult, previous: JournalEvent, current: JournalEvent
) -> bool:
    return (
        result.detail == "fed_statement_unreachable"
        and previous.payload["published_at"] == current.payload["published_at"]
        and previous.payload["title"] == current.payload["title"]
        and any(tag.startswith("fed-rate-action:") for tag in previous.payload["tags"])
    )


def _calendar_covered(
    market: CanonicalUnderlyingId,
    coverage: dict[str | None, JournalEvent],
    sources: tuple[WatchSource, ...],
    now: datetime,
) -> bool:
    source_id = _CALENDAR_SOURCE.get(market)
    last = coverage.get(source_id)
    if last is None or last.payload["status"] != "available":
        return False
    source = next(source for source in sources if source.source_id == source_id)
    return 0 <= (now - last.timestamp_utc).total_seconds() <= 2 * source.interval_seconds


def _metadata_event(item: WatchItem, source_id: str, received_at: datetime) -> JournalEvent | None:
    if item.observed_at_utc > received_at:
        return None
    url = _public_article_url(item.source_url)
    is_calendar = item.scheduled_at_utc is not None or item.scheduled_date is not None
    if item.gdp_release is not None:
        release = item.gdp_release
        group = f"gdp:{source_id}:{release.year}:Q{release.quarter}"
        instrument = _GDP_RECEIPTS
    elif is_calendar:
        group = f"calendar:{source_id}:{item.item_id}"
        instrument = _CALENDAR_RECEIPTS
    elif source_id == "census-economic-indicators-rss":
        # Release pages can share a rolling overview URL. The feed identity includes the date.
        group = f"census-release:{item.item_id}"
        instrument = _NEWS_RECEIPTS
    else:
        group = f"article:{url or f'{source_id}:{item.item_id}'}"
        instrument = _NEWS_RECEIPTS
    payload = {
        "title": " ".join(item.title.split())[:300],
        "source": " ".join(item.source.split())[:90],
        "url": url,
        "category": item.category.value,
        "verification": item.verification,
        "published_at": _date_text(item.published_at_utc),
        "scheduled_at": _date_text(item.scheduled_at_utc),
        "scheduled_date": item.scheduled_date.isoformat() if item.scheduled_date else None,
        "updated_at": _date_text(item.updated_at_utc),
        "tags": [tag[:50] for tag in item.tags[:12]],
        "author": " ".join(item.author.split())[:90] if item.author else None,
        "markets": [market.value for market in item.markets or _related_markets(item, source_id)],
    }
    if item.gdp_release is not None:
        payload["gdp_release"] = {
            "year": item.gdp_release.year,
            "quarter": item.gdp_release.quarter,
            "change_pct": str(item.gdp_release.change_pct),
        }
    if item.published_value is not None:
        payload["published_value"] = {
            "metric": item.published_value.metric,
            "change_pct": str(item.published_value.change_pct),
        }
    correlation_id = sha256(group.encode()).hexdigest()
    version = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return JournalEvent(
        event_id=f"market-watch:{correlation_id}:{version}",
        timestamp_utc=received_at,
        event_type=_RECORD,
        correlation_id=correlation_id,
        account_ref=_SCOPE,
        instrument_id=instrument,
        payload=payload,
    )


def _watch_group(event: JournalEvent) -> str:
    fields = event.payload
    if "fomc" not in fields["tags"] or not (scheduled := _read_datetime(fields["scheduled_at"])):
        return event.correlation_id
    local_date = scheduled.astimezone(_FED_CALENDAR_ZONE).date()
    # The Fed publishes repeated event titles rather than a unique occurrence ID.
    group = f"fomc:{local_date}:{fields['title'].casefold()}"
    return sha256(group.encode()).hexdigest()


def _recent_items(
    history: tuple[JournalEvent, ...], now: datetime, *, for_scoring: bool = False
) -> tuple[list[WatchItem], list[WatchItem]]:
    selected: dict[str, JournalEvent] = {}
    first_receipts: dict[str, datetime] = {}
    authority = {"unconfirmed": 0, "original_link": 1, "official": 2}
    for event in history:
        if event.timestamp_utc > now:
            continue
        key = _watch_group(event)
        previous = selected.get(key)
        first_receipts[key] = min(first_receipts.get(key, event.timestamp_utc), event.timestamp_utc)
        if previous is None or (
            authority[event.payload["verification"]],
            event.timestamp_utc,
        ) >= (
            authority[previous.payload["verification"]],
            previous.timestamp_utc,
        ):
            selected[key] = event

    calendar, news = [], []
    today = now.astimezone(_CALENDAR_ZONE).date()
    min_scheduled = now - timedelta(hours=1) if for_scoring else now
    max_news_age = SENTIMENT_HORIZONS[SentimentHorizon.WEEK]
    for key, event in selected.items():
        fields = event.payload
        scheduled = _read_datetime(fields["scheduled_at"])
        day = date.fromisoformat(value) if (value := fields.get("scheduled_date")) else None
        is_calendar = scheduled is not None or day is not None
        published = _read_datetime(fields["published_at"])
        updated = _read_datetime(fields["updated_at"])
        if (scheduled is not None and scheduled < min_scheduled) or (
            day is not None and day < today
        ):
            continue
        gdp = fields.get("gdp_release")
        if gdp is not None:
            if not for_scoring:
                continue
            gdp_release = QuarterlyGdpRelease(
                gdp["year"], gdp["quarter"], Decimal(gdp["change_pct"])
            )
        else:
            gdp_release = None
            if (
                not is_calendar
                and (published or updated or event.timestamp_utc) < now - max_news_age
            ):
                continue
        observed = event.timestamp_utc if is_calendar or for_scoring else first_receipts[key]
        if (published is not None and published > observed) or (
            updated is not None and updated > observed
        ):
            observed = event.timestamp_utc
        figure = fields.get("published_value")
        item = WatchItem(
            key,
            fields["title"],
            fields["source"],
            fields["url"],
            ContextCategory(fields["category"]),
            observed,
            published_at_utc=published,
            scheduled_at_utc=scheduled,
            updated_at_utc=updated,
            verification=fields["verification"],
            tags=tuple(fields["tags"]),
            author=fields["author"],
            markets=tuple(CanonicalUnderlyingId(market) for market in fields.get("markets", ())),
            scheduled_date=day,
            gdp_release=gdp_release,
            evidence_received_at_utc=event.timestamp_utc
            if observed != event.timestamp_utc
            else None,
            published_value=(
                WatchValue(figure["metric"], Decimal(figure["change_pct"])) if figure else None
            ),
        )
        (calendar if is_calendar else news).append(item)
    calendar.sort(key=_calendar_order)
    news.sort(
        key=lambda item: item.published_at_utc or item.updated_at_utc or item.observed_at_utc,
        reverse=True,
    )
    return calendar, news


def _calendar_order(item: WatchItem) -> tuple[date, bool, datetime | None]:
    if item.scheduled_at_utc is not None:
        return item.scheduled_at_utc.astimezone(_CALENDAR_ZONE).date(), False, item.scheduled_at_utc
    assert item.scheduled_date is not None
    return item.scheduled_date, True, None


def _related_markets(item: WatchItem, source_id: str) -> tuple[CanonicalUnderlyingId, ...]:
    """Thematic watch associations, independent of direction or magnitude."""

    if source_id in {"council-eu-press-rss", "white-house-presidential-actions"}:
        return official_policy_markets(source_id, item.title)
    tags = set(item.tags)
    related: set[CanonicalUnderlyingId] = set()
    if "us" in tags or source_id.startswith(("fed", "bls", "bea", "tavily-")):
        related.add(CanonicalUnderlyingId.US_TECH_100)
    if "europe" in tags or source_id.startswith(("ecb", "eurostat")):
        related.update((CanonicalUnderlyingId.FRANCE_40, CanonicalUnderlyingId.GERMANY_40))
    if item.category in (
        ContextCategory.INFLATION,
        ContextCategory.RATES,
        ContextCategory.CENTRAL_BANK,
        ContextCategory.GEOPOLITICAL,
    ):
        related.add(CanonicalUnderlyingId.SPOT_GOLD)
    if item.category in (ContextCategory.ENERGY, ContextCategory.GEOPOLITICAL):
        related.add(CanonicalUnderlyingId.US_CRUDE)
    return tuple(market for market in CanonicalUnderlyingId if market in related)


def _public_article_url(value: str | None) -> str | None:
    if value is None:
        return None
    url = urlsplit(value)
    query = [
        (key, item)
        for key, item in parse_qsl(url.query)
        if not (
            key.lower().startswith("utm_")
            or key.lower() in {"fbclid", "gclid", "token", "api_key", "key"}
        )
    ]
    return urlunsplit(("https", url.netloc.lower(), url.path, urlencode(query), ""))


def _gap(now: datetime, last_success: datetime | None, interval_seconds: int) -> int:
    return (
        max(0, int((now - last_success).total_seconds()) - interval_seconds) if last_success else 0
    )


def _date_text(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _read_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


def _detail_code(detail: str | None) -> str | None:
    if detail and len(detail) <= 64 and detail.replace("_", "").isalnum():
        return detail.lower()
    return None
