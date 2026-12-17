"""Persist a quota reservation before an automatic market news request."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from uuid import uuid4

from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.persistence.repositories import JournalEventRepository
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


@dataclass(frozen=True)
class AutomaticBudgetStatus:
    remaining: int
    reason: str
    next_utc: datetime | None = None


@dataclass
class AutomaticNewsLease:
    """Hold all phases up front. Ambiguous dispatches count, proven non-sends do not."""

    status: AutoNewsReservation
    reason: str
    _journal: JournalEventRepository
    _slots: tuple[JournalEvent, ...] = ()
    _sent: int = 0
    _closed: bool = False

    def mark_sent(self, count: int = 1) -> None:
        remaining = len(self._slots) - self._sent
        if self._closed or type(count) is not int or not 1 <= count <= remaining:
            raise ValueError("Dispatch outside automatic reservation")
        self._sent += count

    def release(self) -> None:
        """Append all reversals atomically. Preserve the original UTC budget day."""
        if self._closed:
            return
        unused = self._slots[self._sent:]
        if unused:
            self._journal.append_many(tuple(
                replace(slot, event_id=f"{slot.event_id}:released",
                        event_type=f"{_EVENT_TYPE}_released")
                for slot in unused
            ))
        self._closed = True


class AutomaticMarketNewsBudget:
    def __init__(self, journal: JournalEventRepository) -> None:
        self._journal = journal

    def reserve(
        self, request: MarketNewsAnalysisRequest, *, max_requests_per_day: int, now_utc: datetime,
    ) -> AutoNewsReservation:
        """Reserve an immediately dispatched single request."""
        return self.claim_news(
            request, max_requests_per_day=max_requests_per_day, now_utc=now_utc,
        ).status

    def claim_news(
        self, request: MarketNewsAnalysisRequest, *, max_requests_per_day: int, now_utc: datetime,
    ) -> AutomaticNewsLease:
        if (
            now_utc.utcoffset() != timedelta(0)
            or not request.as_of_utc <= now_utc < request.expires_at_utc
        ):
            return AutomaticNewsLease(AutoNewsReservation.DEFERRED, "expired", self._journal)
        return self.claim_analysis(
            _evidence_fingerprint(request), max_requests_per_day=max_requests_per_day,
            now_utc=now_utc,
        )

    def reserve_analysis(
        self, fingerprint: str, *, max_requests_per_day: int, now_utc: datetime,
        request_count: int = 1,
    ) -> AutoNewsReservation:
        """Reserve an immediately dispatched group. Use claim_analysis for phased calls."""
        return self.claim_analysis(
            fingerprint, max_requests_per_day=max_requests_per_day,
            now_utc=now_utc, request_count=request_count,
        ).status

    def status(
        self, *, max_requests_per_day: int, now_utc: datetime, request_count: int = 1,
    ) -> AutomaticBudgetStatus:
        if not _valid(max_requests_per_day, now_utc, request_count):
            return AutomaticBudgetStatus(0, "disabled")
        active = self._journal.unreleased_reservations(
            account_ref=_SCOPE, instrument_id=_INSTRUMENT_ID, event_type=_EVENT_TYPE,
            starts_at_utc=_start(now_utc) - _MIN_INTERVAL,
        )
        return _status(active, max_requests_per_day, now_utc, request_count)

    def claim_analysis(
        self, fingerprint: str, *, max_requests_per_day: int, now_utc: datetime,
        request_count: int = 1,
    ) -> AutomaticNewsLease:
        if not fingerprint or not _valid(max_requests_per_day, now_utc, request_count):
            return AutomaticNewsLease(AutoNewsReservation.DEFERRED, "disabled", self._journal)
        if max_requests_per_day < request_count:
            return AutomaticNewsLease(
                AutoNewsReservation.DEFERRED, "insufficient_limit", self._journal,
            )
        group_id = uuid4().hex
        proposals = tuple(JournalEvent(
            event_id=f"{_SCOPE}:{group_id}:{index}", timestamp_utc=now_utc,
            event_type=_EVENT_TYPE, correlation_id=fingerprint, account_ref=_SCOPE,
            instrument_id=_INSTRUMENT_ID, payload={"origin": AnalysisOrigin.AUTOMATIC.value},
        ) for index in range(request_count))

        def decision(active: tuple[JournalEvent, ...]) -> AutomaticBudgetStatus:
            return _status(active, max_requests_per_day, now_utc, request_count, fingerprint)

        active = self._journal.unreleased_reservations(
            account_ref=_SCOPE, instrument_id=_INSTRUMENT_ID, event_type=_EVENT_TYPE,
            starts_at_utc=_start(now_utc) - _MIN_INTERVAL,
            proposals=proposals, approve=lambda events: decision(events).reason == "ready",
        )
        reason = decision(active).reason
        if reason == "ready":
            return AutomaticNewsLease(
                AutoNewsReservation.RESERVED, "reserved", self._journal, proposals,
            )
        status = (AutoNewsReservation.ALREADY_REVIEWED if reason == "duplicate"
                  else AutoNewsReservation.DEFERRED)
        return AutomaticNewsLease(status, reason, self._journal)


def _valid(limit: int, now: datetime, count: int) -> bool:
    return (
        type(limit) is int and 1 <= limit <= AUTO_MARKET_NEWS_MAX_DAILY_REQUESTS
        and type(count) is int and count > 0 and now.utcoffset() == UTC.utcoffset(now)
    )


def _start(now: datetime) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _status(
    active: tuple[JournalEvent, ...], limit: int, now: datetime,
    count: int, fingerprint: str | None = None,
) -> AutomaticBudgetStatus:
    today = tuple(event for event in active if event.timestamp_utc.date() == now.date())
    remaining = max(limit - len(today), 0)
    if count > limit:
        return AutomaticBudgetStatus(remaining, "insufficient_limit")
    latest = max((event.timestamp_utc for event in active), default=now - _MIN_INTERVAL)
    next_allowed = latest + _MIN_INTERVAL
    if remaining < count:
        reset = max(_start(now) + timedelta(days=1), next_allowed)
        return AutomaticBudgetStatus(remaining, "daily_limit", reset)
    if any(event.correlation_id == fingerprint for event in today):
        return AutomaticBudgetStatus(remaining, "duplicate")
    if now < next_allowed:
        return AutomaticBudgetStatus(remaining, "cooldown", next_allowed)
    return AutomaticBudgetStatus(remaining, "ready", now)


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
