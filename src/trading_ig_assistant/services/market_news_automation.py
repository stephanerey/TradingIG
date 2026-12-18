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
from trading_ig_assistant.domain.trading_preferences import (
    MARKET_PLANS_WEB_REQUEST_COST,
    valid_plan_hours,
)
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
    def __init__(
        self, journal: JournalEventRepository, *, priority_hours_utc: tuple[int, ...] | None = None,
    ) -> None:
        if priority_hours_utc is not None and not valid_plan_hours(priority_hours_utc):
            raise ValueError("Invalid plan cycle hours")
        self._journal = journal
        self._priority_hours = priority_hours_utc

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
            now_utc=now_utc, headline=True,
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
        return _status(active, max_requests_per_day, now_utc, request_count,
                       priority_hours=self._priority_hours)

    def claim_analysis(
        self, fingerprint: str, *, max_requests_per_day: int, now_utc: datetime,
        request_count: int = 1, headline: bool = False,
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
            instrument_id=_INSTRUMENT_ID, payload={
                "origin": AnalysisOrigin.AUTOMATIC.value,
                "purpose": "headline" if headline else "plans",
            },
        ) for index in range(request_count))

        def decision(active: tuple[JournalEvent, ...]) -> AutomaticBudgetStatus:
            return _status(active, max_requests_per_day, now_utc, request_count, fingerprint,
                           priority_hours=self._priority_hours, headline=headline)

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
    *, priority_hours: tuple[int, ...] | None = None, headline: bool = False,
) -> AutomaticBudgetStatus:
    today = tuple(event for event in active if event.timestamp_utc.date() == now.date())
    remaining = max(limit - len(today), 0)
    if count > limit:
        return AutomaticBudgetStatus(remaining, "insufficient_limit")
    latest = max((event.timestamp_utc for event in active), default=now - _MIN_INTERVAL)
    next_allowed = latest + _MIN_INTERVAL
    if remaining < count:
        first_hour = priority_hours[0] if priority_hours and not headline else 0
        reset = max(_start(now) + timedelta(days=1, hours=first_hour), next_allowed)
        return AutomaticBudgetStatus(remaining, "daily_limit", reset)
    if any(event.correlation_id == fingerprint for event in today):
        return AutomaticBudgetStatus(remaining, "duplicate")
    # The same SQLite writer transaction checks both purposes. A full reversal removes
    # a cancelled cycle, whereas even one potentially sent phase occupies its slot.
    if priority_hours is not None:
        plans = tuple(event for event in today if event.payload.get("purpose") == "plans")
        midnight = _start(now)
        tomorrow = midnight + timedelta(days=1)
        slots = [midnight + timedelta(hours=hour) for hour in priority_hours]
        if headline:
            # Legacy, unlabelled reservations still count against the common ceiling.
            reserved = MARKET_PLANS_WEB_REQUEST_COST * (len(slots) or 1)
            if len(today) - len(plans) + count > limit - reserved:
                return AutomaticBudgetStatus(remaining, "reserved_for_plans", tomorrow)
            # Do not place a five-minute cooldown across a priority window's start.
            if 0 in priority_hours:
                slots.append(tomorrow)
            for slot in slots:
                if slot - _MIN_INTERVAL < now < slot + _MIN_INTERVAL and not any(
                    e.timestamp_utc >= slot for e in plans
                ):
                    return AutomaticBudgetStatus(remaining, "priority_slot", slot + _MIN_INTERVAL)
        elif slots:
            current = max((slot for slot in slots if slot <= now), default=None)
            if current is None or any(e.timestamp_utc >= current for e in plans):
                due = next((slot for slot in slots if slot > now),
                           tomorrow + timedelta(hours=priority_hours[0]))
                return AutomaticBudgetStatus(remaining, "scheduled", max(due, next_allowed))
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
