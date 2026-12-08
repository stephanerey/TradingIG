"""Bounded observations and durable coverage using the existing append-only journal."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from threading import RLock
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchResult,
    WatchSource,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
)

_SCOPE = "market-watch:public"
_NEWS_RECEIPTS = "market-watch:metadata"
_CALENDAR_RECEIPTS = "market-watch:calendar"
_RECEIPTS = (_NEWS_RECEIPTS, _CALENDAR_RECEIPTS)
_CALENDAR_ZONE = ZoneInfo("Europe/Luxembourg")
_RECORD = "market_watch_metadata"
_POLL = "market_watch_poll"
_MEMORY_LIMIT = 600
_VIEW_LIMIT = 140
_COVERAGE_GAP = "coverage_gap_seconds"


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
        return MarketWatchSnapshot(
            running, busy, discovery_enabled, _recent_items(history, now), sources, error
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
        last_success = _read_datetime(previous.payload.get("last_success")) if previous else None
        gap = _gap(received_at, last_success, source.interval_seconds)
        if result.status == "available":
            last_success = received_at

        rows = {
            event.event_id: event
            for item in result.items
            if (event := _metadata_event(item, source.source_id, received_at)) is not None
        }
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
        return WatchSourceState(
            source.source_id,
            source.name,
            source.kind,
            source.interval_seconds,
            status="disabled" if source.uses_credits and not enabled else last.payload["status"],
            last_attempt_at_utc=last.timestamp_utc,
            last_success_at_utc=last_success,
            next_due_at_utc=last.timestamp_utc + timedelta(seconds=source.interval_seconds),
            credits=last.payload["credits"],
            gap_seconds=max(
                last.payload[_COVERAGE_GAP], _gap(now, last_success, source.interval_seconds)
            ),
            detail=last.payload.get("detail"),
        )


def _metadata_event(item: WatchItem, source_id: str, received_at: datetime) -> JournalEvent | None:
    if item.observed_at_utc > received_at:
        return None
    url = _public_article_url(item.source_url)
    is_calendar = item.scheduled_at_utc is not None or item.scheduled_date is not None
    group = (
        f"calendar:{source_id}:{item.item_id}"
        if is_calendar
        else f"article:{url or f'{source_id}:{item.item_id}'}"
    )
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
    correlation_id = sha256(group.encode()).hexdigest()
    version = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return JournalEvent(
        event_id=f"market-watch:{correlation_id}:{version}",
        timestamp_utc=received_at,
        event_type=_RECORD,
        correlation_id=correlation_id,
        account_ref=_SCOPE,
        instrument_id=_CALENDAR_RECEIPTS if is_calendar else _NEWS_RECEIPTS,
        payload=payload,
    )


def _recent_items(history: tuple[JournalEvent, ...], now: datetime) -> tuple[WatchItem, ...]:
    selected: dict[str, JournalEvent] = {}
    first_receipts: dict[str, datetime] = {}
    authority = {"unconfirmed": 0, "original_link": 1, "official": 2}
    for event in history:
        key = event.correlation_id
        previous = selected.get(key)
        first_receipts[key] = min(first_receipts.get(key, event.timestamp_utc), event.timestamp_utc)
        if previous is None or (
            authority[event.payload["verification"]],
            event.timestamp_utc,
            event.event_id,
        ) > (
            authority[previous.payload["verification"]],
            previous.timestamp_utc,
            previous.event_id,
        ):
            selected[key] = event

    calendar, news = [], []
    today = now.astimezone(_CALENDAR_ZONE).date()
    for key, event in selected.items():
        fields = event.payload
        scheduled = _read_datetime(fields["scheduled_at"])
        day = date.fromisoformat(value) if (value := fields.get("scheduled_date")) else None
        is_calendar = scheduled is not None or day is not None
        published = _read_datetime(fields["published_at"])
        updated = _read_datetime(fields["updated_at"])
        if (scheduled is not None and scheduled < now) or (day is not None and day < today):
            continue
        if not is_calendar and (published or updated or event.timestamp_utc) < now - timedelta(
            days=7
        ):
            continue
        observed = event.timestamp_utc if is_calendar else first_receipts[key]
        if (published is not None and published > observed) or (
            updated is not None and updated > observed
        ):
            observed = event.timestamp_utc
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
        )
        (calendar if is_calendar else news).append(item)
    calendar.sort(key=_calendar_order)
    news.sort(
        key=lambda item: item.published_at_utc or item.updated_at_utc or item.observed_at_utc,
        reverse=True,
    )
    return tuple((*calendar[: _VIEW_LIMIT // 2], *news[: _VIEW_LIMIT // 2]))


def _calendar_order(item: WatchItem) -> tuple[date, bool, datetime | None]:
    if item.scheduled_at_utc is not None:
        return item.scheduled_at_utc.astimezone(_CALENDAR_ZONE).date(), False, item.scheduled_at_utc
    assert item.scheduled_date is not None
    return item.scheduled_date, True, None


def _related_markets(item: WatchItem, source_id: str) -> tuple[CanonicalUnderlyingId, ...]:
    """Thematic watch associations, independent of direction or magnitude."""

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
