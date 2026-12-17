"""Persist a quota reservation before an automatic market news request."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256

from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
)
from trading_ig_assistant.services.market_news_analysis import (
    MARKET_NEWS_POLICY_VERSION,
    MarketNewsAnalysisRequest,
)

AUTO_MARKET_NEWS_MAX_DAILY_REQUESTS = 2_147_483_647
_MIN_INTERVAL = timedelta(minutes=5)
_SCOPE = "market-watch:openai"
_INSTRUMENT_ID = "market-watch:automatic-openai"
_EVENT_TYPE = "market_watch_openai_reservation"


class AutoNewsReservation(StrEnum):
    RESERVED = "reserved"
    ALREADY_REVIEWED = "already_reviewed"
    DEFERRED = "deferred"


class AutomaticMarketNewsBudget:
    def __init__(self, journal: JournalEventRepository) -> None:
        self._journal = journal

    def reserve(
        self,
        request: MarketNewsAnalysisRequest,
        *,
        max_requests_per_day: int,
        now_utc: datetime,
    ) -> AutoNewsReservation:
        if (
            now_utc.utcoffset() != timedelta(0)
            or not request.as_of_utc <= now_utc < request.expires_at_utc
        ):
            return AutoNewsReservation.DEFERRED
        return self.reserve_analysis(
            _evidence_fingerprint(request), max_requests_per_day=max_requests_per_day,
            now_utc=now_utc,
        )

    def reserve_analysis(
        self, fingerprint: str, *, max_requests_per_day: int, now_utc: datetime,
        request_count: int = 1,
    ) -> AutoNewsReservation:
        """Share the daily allowance with grouped analysis calls."""
        if (
            not fingerprint or type(max_requests_per_day) is not int
            or type(request_count) is not int
            or not 1 <= request_count <= max_requests_per_day
            or max_requests_per_day > AUTO_MARKET_NEWS_MAX_DAILY_REQUESTS
            or now_utc.tzinfo is None or now_utc.utcoffset() != UTC.utcoffset(now_utc)
        ):
            return AutoNewsReservation.DEFERRED
        day_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        used = self._journal.events_for_instruments_between(
            account_ref=_SCOPE,
            instrument_ids=(_INSTRUMENT_ID,),
            event_type=_EVENT_TYPE,
            starts_at_utc=day_start,
            ends_at_utc=day_start + timedelta(days=1, microseconds=-1),
            limit=max_requests_per_day,
        )
        if len(used) + request_count > max_requests_per_day:
            return AutoNewsReservation.DEFERRED
        if any(event.correlation_id == fingerprint for event in used):
            return AutoNewsReservation.ALREADY_REVIEWED
        latest = self._journal.recent_events_for_instrument(
            account_ref=_SCOPE, instrument_id=_INSTRUMENT_ID, event_types=(_EVENT_TYPE,), limit=1
        )
        if latest and now_utc < latest[0].timestamp_utc + _MIN_INTERVAL:
            return AutoNewsReservation.DEFERRED

        # A concurrent process counting the same reservations contends for the same immutable
        # slot. Only the process that appended it may issue the request.
        events = tuple(JournalEvent(
            event_id=f"{_SCOPE}:{day_start.date()}:{len(used) + offset}",
            timestamp_utc=now_utc,
            event_type=_EVENT_TYPE,
            correlation_id=fingerprint,
            account_ref=_SCOPE,
            instrument_id=_INSTRUMENT_ID,
        ) for offset in range(1, request_count + 1))
        try:
            self._journal.append_many(events)
        except DuplicateJournalEventError:
            return AutoNewsReservation.DEFERRED
        return AutoNewsReservation.RESERVED


def _evidence_fingerprint(request: MarketNewsAnalysisRequest) -> str:
    items = sorted((item.item_id, item.title) for item in request.items)
    evidence = (
        MARKET_NEWS_POLICY_VERSION,
        request.market.value,
        request.horizon.value,
        request.model,
        items,
    )
    serialized = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
    return sha256(serialized.encode()).hexdigest()
