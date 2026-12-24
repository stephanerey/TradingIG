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
from statistics import median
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
    EIA_CALENDAR_SOURCE,
    FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED,
    MarketWatchSnapshot,
    QuarterlyGdpRelease,
    WatchConsensus,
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
from trading_ig_assistant.services.market_news_analysis import MarketNewsAnalysisRequest
from trading_ig_assistant.services.market_news_automation import (
    AutomaticMarketNewsBudget,
    AutomaticNewsLease,
)
from trading_ig_assistant.services.market_news_relevance import (
    market_news_relevance_rank,
    official_policy_markets,
)
from trading_ig_assistant.services.market_sentiment_service import (
    FED_HOLD_BEFORE,
    GDP_BACKGROUND_LIFETIME,
    score_market_sentiment,
)

_SCOPE = "market-watch:public"
_NEWS_RECEIPTS = "market-watch:metadata"
_CALENDAR_RECEIPTS = "market-watch:calendar"
_GDP_RECEIPTS = "market-watch:gdp"
_CONSENSUS_RECEIPTS = "market-watch:consensus"
_RECEIPTS = (_NEWS_RECEIPTS, _CALENDAR_RECEIPTS, _GDP_RECEIPTS, _CONSENSUS_RECEIPTS)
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
    CanonicalUnderlyingId.US_CRUDE: EIA_CALENDAR_SOURCE,
    CanonicalUnderlyingId.US_TECH_100: "fed-fomc-calendar",
    CanonicalUnderlyingId.SPOT_GOLD: "fed-fomc-calendar",
    CanonicalUnderlyingId.FRANCE_40: "eurostat-release-calendar",
    CanonicalUnderlyingId.GERMANY_40: "eurostat-release-calendar",
}


def covered_calendar_markets() -> tuple[CanonicalUnderlyingId, ...]:
    """The markets with an explicit calendar source, independent of poll success."""
    return tuple(_CALENDAR_SOURCE)


def _paid_source_enabled(
    source: WatchSource, enabled: bool, allowed: frozenset[str] | None
) -> bool:
    return not source.uses_credits or (
        enabled and (allowed is None or source.source_id in allowed)
    )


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
                horizon=SentimentHorizon.INTRADAY,
            ),
        )


class MarketWatchService:
    def __init__(
        self,
        sources: tuple[WatchSource, ...],
        journal: JournalEventRepository,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        on_facts: Callable[[tuple[WatchItem, ...], datetime], None] | None = None,
    ) -> None:
        if len({source.source_id for source in sources}) != len(sources):
            raise ValueError("watch source identities must be unique")
        self._on_facts = on_facts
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
        if self._on_facts:
            # Bootstrap existing calendars even when no poll is due after an upgrade.
            now = self._now()
            calendar, news = _recent_items(
                tuple(event for stream in history.values() for event in stream),
                now, for_scoring=True,
            )
            if calendar or news:
                self._on_facts(tuple((*calendar, *reversed(news))), now)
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

    def due(
        self, *, discovery_enabled: bool, allowed_paid_sources: frozenset[str] | None = None
    ) -> bool:
        with self._lock:
            if not self._loaded:
                return True
            return bool(self._due_sources(self._now(), discovery_enabled, allowed_paid_sources))

    def collect(
        self,
        *,
        discovery_enabled: bool,
        cancelled: Callable[[], bool],
        allowed_paid_sources: frozenset[str] | None = None,
    ) -> None:
        self.load()
        with self._lock:
            sources = self._due_sources(self._now(), discovery_enabled, allowed_paid_sources)
        for source in sources:
            if cancelled():
                break
            try:
                result = source.poll(self._now())
            except Exception:
                result = WatchResult((), status="unavailable", detail="source_error")
            self._record(source, result, self._now())

    def snapshot(
        self,
        *,
        running: bool,
        busy: bool,
        discovery_enabled: bool,
        allowed_paid_sources: frozenset[str] | None = None,
        error: str | None = None,
    ) -> MarketWatchSnapshot:
        now = self._now()
        with self._lock:
            history = tuple(event for stream in self._history.values() for event in stream)
            sources = tuple(
                self._source_state(
                    source,
                    now,
                    _paid_source_enabled(source, discovery_enabled, allowed_paid_sources),
                )
                for source in self._sources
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
                calendar_covered=_calendar_covered(
                    market, coverage, self._sources, now, horizon=horizon,
                ),
            )
            for market in CanonicalUnderlyingId
            for horizon in SentimentHorizon
        )
        events = tuple((*calendar[: _VIEW_LIMIT // 2], *news[: _VIEW_LIMIT // 2]))
        return MarketWatchSnapshot(
            running, busy, discovery_enabled, events, sources, error, sentiments,
            calendar_evidence=tuple(active_calendar),
        )

    def news_analysis_items(self, *, as_of_utc: datetime) -> tuple[WatchItem, ...]:
        with self._lock:
            history = tuple(event for stream in self._history.values() for event in stream)
        _, items = _recent_items(history, as_of_utc, for_scoring=True)
        return tuple(items)

    def claim_automatic_news(
        self,
        request: MarketNewsAnalysisRequest,
        *,
        max_requests_per_day: int,
        now_utc: datetime,
        priority_hours_utc: tuple[int, ...] | None = None,
    ) -> AutomaticNewsLease:
        return AutomaticMarketNewsBudget(
            self._journal, priority_hours_utc=priority_hours_utc,
        ).claim_news(
            request,
            max_requests_per_day=max_requests_per_day,
            now_utc=now_utc,
        )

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

    def _due_sources(
        self,
        now: datetime,
        discovery_enabled: bool,
        allowed_paid_sources: frozenset[str] | None,
    ) -> tuple[WatchSource, ...]:
        return tuple(
            source
            for source in self._sources
            if _paid_source_enabled(source, discovery_enabled, allowed_paid_sources)
            and (
                (last := self._last_attempts.get(source.source_id)) is None
                or last.timestamp_utc + timedelta(seconds=source.interval_seconds) <= now
            )
        )

    def _record(self, source: WatchSource, result: WatchResult, received_at: datetime) -> None:
        with self._lock:
            previous = self._last_attempts.get(source.source_id)
            forecasts = (
                tuple(self._history[_CONSENSUS_RECEIPTS])
                if source.source_id == "bea-national-releases-rss" else ()
            )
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

        items = (_with_prepublication_consensus(item, forecasts) for item in result.items)
        observations = tuple(
            (item, event)
            for item in items
            if (event := _metadata_event(item, source.source_id, received_at)) is not None
        )
        if self._on_facts and observations:
            self._on_facts(tuple(
                replace(item, item_id=_watch_group(event),
                        markets=item.markets or _related_markets(item, source.source_id),
                        evidence_received_at_utc=received_at)
                for item, event in observations
            ), max(received_at, self._now()))
        rows = {event.event_id: event for _, event in observations}
        useful: dict[str, set[CanonicalUnderlyingId]] = {}
        for item, event in observations:
            if markets := _useful_markets(item, source.source_id, received_at):
                useful.setdefault(event.correlation_id, set()).update(markets)
        read_feed = result.status in {"available", "partial"}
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
                "calendar_covered_until": _date_text(result.calendar_covered_until_utc),
                "last_success": _date_text(last_success),
                _COVERAGE_GAP: gap,
                "observed_items": len({event.correlation_id for _, event in observations})
                if read_feed else None,
                "useful_items": len(useful) if read_feed else None,
                "useful_markets": sorted({
                    market.value for markets in useful.values() for market in markets
                }),
                "publication_delay": previous.payload.get("publication_delay")
                if previous else None,
            },
        )
        try:
            retained, poll = self._append_observations(rows, poll)
        except DuplicateJournalEventError:
            retained, poll = self._append_observations(rows, poll)
        with self._lock:
            for event in retained:
                self._history[event.instrument_id].append(event)
            self._last_attempts[source.source_id] = poll

    def _append_observations(
        self, rows: dict[str, JournalEvent], poll: JournalEvent
    ) -> tuple[tuple[JournalEvent, ...], JournalEvent]:
        existing = self._journal.existing_event_ids(tuple(rows))
        fresh = tuple(event for identity, event in rows.items() if identity not in existing)
        delays: dict[str, int] = {}
        for event in fresh:
            if (delay := _publication_delay(event)) is not None:
                group = event.correlation_id
                delays[group] = max(delays.get(group, delay), delay)
        if delays:
            poll = replace(poll, payload={
                **poll.payload,
                "publication_delay": {
                    "median_seconds": round(median(delays.values())),
                    "sample_count": len(delays),
                    "measured_at": _date_text(poll.timestamp_utc),
                },
            })
        self._journal.append_many((*fresh, poll))
        return fresh, poll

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
        delay = last.payload.get("publication_delay") or {}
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
            observed_items=last.payload.get("observed_items"),
            useful_items=last.payload.get("useful_items"),
            useful_markets=tuple(
                CanonicalUnderlyingId(value) for value in last.payload.get("useful_markets", ())
            ),
            publication_delay_seconds=delay.get("median_seconds"),
            publication_delay_samples=delay.get("sample_count", 0),
            publication_delay_measured_at_utc=_read_datetime(delay.get("measured_at")),
        )


def _received_at(event: JournalEvent) -> datetime:
    return event.timestamp_utc


def _publication_delay(event: JournalEvent) -> int | None:
    if event.event_id.count(":") != 2 or event.payload["verification"] != "official":
        return None
    published = _read_datetime(event.payload["published_at"])
    if published is None:
        return None
    return int((event.timestamp_utc - published).total_seconds())


def _useful_markets(
    item: WatchItem, source_id: str, now: datetime
) -> tuple[CanonicalUnderlyingId, ...]:
    if item.source_url is None or item.verification != "official":
        return ()
    markets = item.markets or _related_markets(item, source_id)
    if item.consensus is not None and item.published_value is None:
        return markets if now.date() - item.consensus.published_date <= timedelta(days=120) else ()
    if item.scheduled_at_utc is not None:
        return markets if now <= item.scheduled_at_utc <= now + timedelta(days=30) else ()
    if item.scheduled_date is not None:
        today = now.astimezone(_CALENDAR_ZONE).date()
        return markets if today <= item.scheduled_date <= today + timedelta(days=30) else ()
    source_time = item.published_at_utc or item.updated_at_utc
    source_day = source_time.date() if source_time is not None else item.published_date
    if source_day is None or now.date() - source_day > timedelta(days=7):
        return ()
    if item.gdp_release is not None:
        return markets
    linked_item = item if item.markets else replace(item, markets=markets)
    return tuple(market for market in markets if market_news_relevance_rank(market, linked_item))


def _with_prepublication_consensus(
    item: WatchItem, forecasts: tuple[JournalEvent, ...]
) -> WatchItem:
    actual, published = item.published_value, item.published_at_utc
    if actual is None or not actual.advance_estimate or published is None:
        return item
    for event in reversed(forecasts):
        if event.timestamp_utc < published:
            forecast = _decode_consensus(
                event.payload["consensus"], received_at=event.timestamp_utc
            )
            if forecast.matches(actual):
                return replace(item, consensus=forecast)
    return item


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
    *,
    horizon: SentimentHorizon,
) -> bool:
    source_id = _CALENDAR_SOURCE.get(market)
    last = coverage.get(source_id)
    if last is None:
        return False
    source = next(source for source in sources if source.source_id == source_id)
    if not 0 <= (now - last.timestamp_utc).total_seconds() <= 2 * source.interval_seconds:
        return False
    status = last.payload["status"]
    if status == "available":
        return True
    if (
        status == "partial" and source_id == "fed-fomc-calendar"
        and last.payload.get("detail") == FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED
    ):
        covered_until = _read_datetime(last.payload.get("calendar_covered_until"))
        # A meeting in the unpublished month can affect decisions before it starts.
        return (
            covered_until is not None
            and now + SENTIMENT_HORIZONS[horizon] + FED_HOLD_BEFORE < covered_until
        )
    return False


def _metadata_event(item: WatchItem, source_id: str, received_at: datetime) -> JournalEvent | None:
    if item.observed_at_utc > received_at:
        return None
    url = _public_article_url(item.source_url)
    is_calendar = item.scheduled_at_utc is not None or item.scheduled_date is not None
    if item.consensus is not None and item.published_value is None:
        group = f"consensus:{source_id}:{item.item_id}"
        instrument = _CONSENSUS_RECEIPTS
    elif item.gdp_release is not None:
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
        payload["published_value"] = _encode_value(item.published_value)
    if item.published_date is not None:
        payload["published_date"] = item.published_date.isoformat()
    if item.consensus is not None:
        consensus = item.consensus
        payload["consensus"] = {
            "value": _encode_value(consensus.value),
            "source_url": consensus.source_url,
            "published_date": consensus.published_date.isoformat(),
        }
        if item.published_value is not None:
            payload["consensus"]["received_at"] = _date_text(consensus.received_at_utc)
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


def _encode_value(value: WatchValue) -> dict:
    fields = {"metric": value.metric, "change_pct": str(value.change_pct)}
    if value.year is not None:
        fields.update(
            year=value.year, quarter=value.quarter, advance_estimate=value.advance_estimate
        )
    return fields


def _decode_value(fields: dict) -> WatchValue:
    return WatchValue(
        fields["metric"], Decimal(fields["change_pct"]), fields.get("year"), fields.get("quarter"),
        fields.get("advance_estimate", False),
    )


def _decode_consensus(fields: dict, *, received_at: datetime) -> WatchConsensus:
    return WatchConsensus(
        _decode_value(fields["value"]), fields["source_url"],
        date.fromisoformat(fields["published_date"]), received_at,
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
        if event.timestamp_utc > now or event.instrument_id == _CONSENSUS_RECEIPTS:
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
        published_day = (
            date.fromisoformat(value) if (value := fields.get("published_date")) else None
        )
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
            cutoff = now - max_news_age
            if (
                not is_calendar
                and (
                    published_day < cutoff.date() if published_day is not None
                    else (published or updated or event.timestamp_utc) < cutoff
                )
            ):
                continue
        observed = event.timestamp_utc if is_calendar or for_scoring else first_receipts[key]
        if (published is not None and published > observed) or (
            updated is not None and updated > observed
        ):
            observed = event.timestamp_utc
        figure = fields.get("published_value")
        forecast = fields.get("consensus")
        consensus_received = _read_datetime(forecast.get("received_at")) if forecast else None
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
            published_value=_decode_value(figure) if figure else None,
            published_date=published_day,
            consensus=_decode_consensus(forecast, received_at=consensus_received)
            if forecast and consensus_received else None,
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
