"""Prepare and reconcile human-confirmed, single-product IG DEMO mutations."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from hashlib import sha256
from time import sleep as default_sleep
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_CURRENCY,
    PILOT_EPIC,
    PILOT_EXPIRY,
    PILOT_SIZE,
    DemoConfirmation,
    DemoMarket,
    DemoOrderHistory,
    DemoPosition,
    DemoPreflightError,
    DemoScopeError,
    IGManualDemoAdapter,
)
from trading_ig_assistant.adapters.ig_rest import IGAPIError
from trading_ig_assistant.domain.adapter_contracts import AccountRef, OrderDirection
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, opaque_ig_account_ref
from trading_ig_assistant.domain.risk import (
    AccountRiskState,
    PortfolioRiskSnapshot,
    RiskAction,
    RiskRequest,
)
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
)
from trading_ig_assistant.services.risk_engine import RiskEngine

PILOT_INSTRUMENT_TYPE = "INDICES"
PILOT_EUROS_PER_POINT = Decimal("1")
SLIPPAGE_POINTS = Decimal("1")
CONFIRMATION_LIFETIME = timedelta(seconds=60)
QUOTE_LIFETIME = timedelta(seconds=QUOTE_FRESHNESS_SECONDS)
_NUMBER = re.compile(r"[0-9]{1,9}(?:[.,][0-9]{1,6})?")
_READ_ERRORS = (IGAPIError, DemoScopeError, OSError)


class ManualDemoError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(f"manual_demo.error.{code}")
        self.code = code


class ManualDemoNotSentError(ManualDemoError):
    """The current submission was stopped before the broker write."""


class DemoAction(StrEnum):
    OPEN = "open"
    STOP = "stop"
    CLOSE = "close"


@dataclass(frozen=True)
class DemoQuote:
    bid: Decimal
    offer: Decimal
    observed_at_utc: datetime
    received_at_utc: datetime


@dataclass(frozen=True)
class ManualDemoTicket:
    ticket_id: str
    action: DemoAction
    account_ref: str
    epic: str
    direction: OrderDirection
    size: Decimal
    created_at_utc: datetime
    stop_distance: Decimal | None = None
    stop_level: Decimal | None = None
    estimated_loss: Decimal | None = None
    budget: Decimal | None = None
    quote_price: Decimal | None = None
    position: DemoPosition | None = field(default=None, repr=False)
    limit_distance: Decimal | None = None
    estimated_target_gain: Decimal | None = None


class ManualDemoExecution:
    def __init__(
        self,
        broker: IGManualDemoAdapter,
        account_id: str,
        journal: JournalEventRepository,
        quote: Callable[[], DemoQuote | None],
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = default_sleep,
        references: dict[str, str] | None = None,
        risk_timezone: str = "Europe/Paris",
    ) -> None:
        self._broker = broker
        self._account_id = account_id
        self._account_ref = opaque_ig_account_ref(account_id)
        self._journal = journal
        self._quote = quote
        self._now = now
        self._sleep = sleep
        self._references = references if references is not None else {}
        self._risk_timezone = risk_timezone
        self._risk = RiskEngine()

    def positions(self) -> tuple[DemoPosition, ...]:
        self._account()
        try:
            return self._broker.positions()
        except _READ_ERRORS as exc:
            raise ManualDemoError("exposure_unavailable") from exc

    def order_history(self) -> DemoOrderHistory:
        self._account()
        ends_at = self._now().replace(microsecond=0)
        return self._broker.order_history(
            starts_at_utc=ends_at - timedelta(days=30), ends_at_utc=ends_at
        )

    def prepare_open(
        self, epic: str, direction: str, size: str, stop_distance: str, limit_distance: str = ""
    ) -> ManualDemoTicket:
        if epic != PILOT_EPIC or direction not in (OrderDirection.BUY, OrderDirection.SELL):
            raise ManualDemoError("invalid_input")
        self._require_clear()
        self._require_opening_account()
        return self._opening_ticket(
            f"TIGD{uuid4().hex[:24]}",
            OrderDirection(direction),
            _parse_input(size),
            _parse_input(stop_distance),
            limit_distance=_parse_input(limit_distance) if limit_distance.strip() else None,
        )

    def prepare_stop(self, position_id: str, stop_level: str) -> ManualDemoTicket:
        self._require_clear()
        return self._position_ticket(DemoAction.STOP, position_id, _parse_input(stop_level))

    def prepare_close(self, position_id: str) -> ManualDemoTicket:
        self._require_clear()
        return self._position_ticket(DemoAction.CLOSE, position_id)

    def submit(
        self, ticket: ManualDemoTicket, *, openings_blocked: bool
    ) -> tuple[DemoPosition, ...]:
        if not isinstance(ticket.action, DemoAction):
            raise ManualDemoNotSentError("invalid_input")
        if ticket.account_ref != self._account_ref or ticket.epic != PILOT_EPIC:
            raise ManualDemoNotSentError("context_changed")
        if ticket.action == DemoAction.OPEN and openings_blocked:
            raise ManualDemoNotSentError("blocked")
        try:
            self._require_valid_age(ticket)
            self._require_clear()
        except ManualDemoError as exc:
            raise ManualDemoNotSentError(exc.code) from exc
        started = self._start_event(ticket)
        if not self._journal.reserve_manual_demo_event(started):
            if (
                ticket.action == DemoAction.OPEN
                and not self._journal.manual_demo_opening_account_allowed(self._account_ref)
            ):
                raise ManualDemoNotSentError("account_scope")
            raise ManualDemoNotSentError("pending")
        try:
            market = self._revalidate(ticket)
            acknowledged = self._send(ticket, lambda: self._check_before_send(ticket, market))
        except DemoPreflightError as exc:
            self._finish(started, "cancelled", reason="session_attestation")
            raise ManualDemoNotSentError("session_attestation") from exc
        except ManualDemoError as exc:
            self._finish(started, "cancelled", reason=exc.code)
            raise ManualDemoNotSentError(exc.code) from exc
        except _READ_ERRORS as exc:
            raise ManualDemoError("uncertain") from exc
        if ticket.action == DemoAction.OPEN and acknowledged != ticket.ticket_id:
            raise ManualDemoError("uncertain")
        self._references[ticket.ticket_id] = acknowledged
        outcome, positions = self._resolve(started, acknowledged)
        if outcome != "confirmed":
            raise ManualDemoError(outcome)
        return positions

    def reconcile(self) -> bool:
        self._account()
        event = self._journal.pending_manual_demo_event(self._account_ref)
        if event is None:
            return True
        reference = self._references.get(event.correlation_id)
        if event.payload.get("action") == DemoAction.OPEN:
            reference = event.correlation_id
        elif reference is None:
            reference = self._reference_from_activity(event)
        if reference is None:
            return False
        outcome, _positions = self._resolve(event, reference)
        return outcome != "uncertain"

    def reconciliation_required(self) -> bool:
        return self._journal.pending_manual_demo_event(self._account_ref) is not None

    def _require_clear(self) -> None:
        if self.reconciliation_required():
            raise ManualDemoError("pending")

    def _require_opening_account(self) -> None:
        if not self._journal.manual_demo_opening_account_allowed(self._account_ref):
            raise ManualDemoError("account_scope")

    def _require_valid_age(self, ticket: ManualDemoTicket) -> None:
        if not timedelta() <= self._now() - ticket.created_at_utc <= CONFIRMATION_LIFETIME:
            raise ManualDemoError("expired")

    def _account(self) -> Account:
        try:
            accounts = self._broker.accounts()
            matches = tuple(
                account for account in accounts if account.account_id == self._account_id
            )
        except _READ_ERRORS as exc:
            raise ManualDemoError("account") from exc
        if len(matches) != 1:
            raise ManualDemoError("account")
        account = matches[0]
        if (
            account.account_type != "CFD"
            or account.currency != PILOT_CURRENCY
            or account.raw.get("status") != "ENABLED"
        ):
            raise ManualDemoError("account")
        return account

    def _market(self, action: DemoAction) -> DemoMarket:
        try:
            market = self._broker.market(PILOT_EPIC)
        except _READ_ERRORS as exc:
            raise ManualDemoError("market") from exc
        statuses = {
            DemoAction.OPEN: ("TRADEABLE",),
            DemoAction.STOP: ("TRADEABLE", "EDITS_ONLY"),
            DemoAction.CLOSE: ("TRADEABLE", "CLOSINGS_ONLY", "DEAL_NO_EDIT"),
        }
        if (
            market.epic != PILOT_EPIC
            or market.expiry != PILOT_EXPIRY
            or market.instrument_type != PILOT_INSTRUMENT_TYPE
            or PILOT_CURRENCY not in market.currencies
            or market.status not in statuses[action]
            or market.scaling_factor != Decimal(1)
            or not 0 <= market.decimal_places <= 6
        ):
            raise ManualDemoError("market")
        if action != DemoAction.CLOSE and (
            market.delay_minutes != 0 or not market.stops_limits_allowed
        ):
            raise ManualDemoError("market")
        return market

    def _live_quote(self) -> DemoQuote:
        quote = self._quote()
        now = self._now()
        if (
            quote is None
            or not _positive(quote.bid)
            or not _positive(quote.offer)
            or quote.offer < quote.bid
            or not _fresh(quote.observed_at_utc, now)
            or not _fresh(quote.received_at_utc, now)
            or quote.observed_at_utc > quote.received_at_utc
        ):
            raise ManualDemoError("quote")
        return quote

    def _opening_ticket(
        self,
        ticket_id: str,
        direction: OrderDirection,
        size: Decimal,
        stop_distance: Decimal,
        *,
        limit_distance: Decimal | None = None,
        market: DemoMarket | None = None,
    ) -> ManualDemoTicket:
        account = self._account()
        try:
            positions = self._broker.positions()
            if positions:
                raise ManualDemoError("open_position")
            if self._broker.has_working_orders():
                raise ManualDemoError("working_order")
        except _READ_ERRORS as exc:
            raise ManualDemoError("exposure_unavailable") from exc
        day_start = self._day_start(self._now())
        try:
            ledger = self._broker.daily_ledger(
                starts_at_utc=day_start, ends_at_utc=self._now(), currency=PILOT_CURRENCY
            )
        except _READ_ERRORS as exc:
            raise ManualDemoError("ledger") from exc
        if (
            ledger.has_overnight_trade
            or ledger.has_non_trade_transactions
            or not ledger.net_pnl.is_finite()
            or self._day_start(self._now()) != day_start
        ):
            raise ManualDemoError("ledger")
        try:
            balance = Decimal(str(account.balance))
            available = Decimal(str(account.available))
            deposit = Decimal(str(account.deposit))
            latent = Decimal(str(account.profit_loss))
        except InvalidOperation as exc:
            raise ManualDemoError("ledger") from exc
        if not _positive(balance) or not _positive(available) or deposit != 0 or latent != 0:
            raise ManualDemoError("ledger")

        if market is None:
            market = self._market(DemoAction.OPEN)
        if (
            size != PILOT_SIZE
            or size != market.min_size
            or not market.force_open_allowed
            or not market.market_order_allowed
            or market.lot_size != Decimal(1)
            or market.contract_size != Decimal(1)
            or not _is_one(market.value_of_one_pip)
            or not _point_is_one(market.one_pip_means)
        ):
            raise ManualDemoError("market")
        quote = self._live_quote()
        if (
            not _within_distance_rules(stop_distance, market, quote)
            or not _on_scale(stop_distance, market.decimal_places)
            or not _valid_limit_distance(limit_distance, direction, market, quote)
        ):
            raise ManualDemoError("invalid_input")
        reference = AccountRef("ig", "demo", self._account_ref)
        snapshot = PortfolioRiskSnapshot(
            PILOT_CURRENCY,
            (
                AccountRiskState(
                    reference,
                    PILOT_CURRENCY,
                    balance - ledger.net_pnl,
                    min(balance, available),
                    ledger.net_pnl,
                    confirmed=True,
                ),
            ),
        )
        decision = self._risk.evaluate(
            RiskRequest(
                ticket_id,
                reference,
                PILOT_EPIC,
                RiskAction.OPEN,
                estimated_stop_loss=_cfd_amount(size, stop_distance),
                anticipated_costs=_cfd_amount(size, quote.offer - quote.bid),
                scenario_slippage=_cfd_amount(size, SLIPPAGE_POINTS),
            ),
            snapshot,
        )
        if not decision.approved:
            raise ManualDemoError("risk")
        return ManualDemoTicket(
            ticket_id,
            DemoAction.OPEN,
            self._account_ref,
            PILOT_EPIC,
            direction,
            size,
            self._now(),
            stop_distance=stop_distance,
            estimated_loss=decision.estimated_loss_reference,
            budget=decision.budget_reference,
            quote_price=quote.offer if direction == OrderDirection.BUY else quote.bid,
            limit_distance=limit_distance,
            estimated_target_gain=_cfd_amount(size, limit_distance)
            if limit_distance is not None
            else None,
        )

    def _day_start(self, now: datetime) -> datetime:
        try:
            zone = ZoneInfo(self._risk_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ManualDemoError("ledger") from exc
        return datetime.combine(now.astimezone(zone).date(), time.min, tzinfo=zone).astimezone(UTC)

    def _position_ticket(
        self,
        action: DemoAction,
        deal_id: str,
        stop_level: Decimal | None = None,
        *,
        market: DemoMarket | None = None,
    ) -> ManualDemoTicket:
        position = next((p for p in self.positions() if p.deal_id == deal_id), None)
        if position is None or not is_pilot_position(position):
            raise ManualDemoError("position")
        if market is None:
            market = self._market(action)
        quote_price = None
        if action == DemoAction.STOP:
            quote = self._live_quote()
            _validate_stop_geometry(position, stop_level, market, quote)
            quote_price = quote.bid if position.direction == OrderDirection.BUY else quote.offer
        direction = position.direction
        if action == DemoAction.CLOSE:
            direction = (
                OrderDirection.SELL if direction == OrderDirection.BUY else OrderDirection.BUY
            )
        return ManualDemoTicket(
            f"TIGD{uuid4().hex[:24]}",
            action,
            self._account_ref,
            PILOT_EPIC,
            direction,
            position.size,
            self._now(),
            stop_level=stop_level,
            quote_price=quote_price,
            position=position,
        )

    def _revalidate(self, ticket: ManualDemoTicket) -> DemoMarket:
        market = self._market(ticket.action)
        if ticket.action == DemoAction.OPEN:
            assert ticket.stop_distance is not None
            latest = self._opening_ticket(
                ticket.ticket_id,
                ticket.direction,
                ticket.size,
                ticket.stop_distance,
                limit_distance=ticket.limit_distance,
                market=market,
            )
            assert latest.budget is not None and ticket.estimated_loss is not None
            if latest.budget < ticket.estimated_loss:
                raise ManualDemoError("risk")
            return market
        assert ticket.position is not None
        latest = self._position_ticket(
            ticket.action, ticket.position.deal_id, ticket.stop_level, market=market
        )
        if latest.position != ticket.position:
            raise ManualDemoError("changed")
        return market

    def _check_before_send(self, ticket: ManualDemoTicket, market: DemoMarket) -> None:
        self._require_valid_age(ticket)
        if ticket.action == DemoAction.OPEN:
            assert ticket.stop_distance is not None
            assert ticket.estimated_loss is not None
            if self._day_start(ticket.created_at_utc) != self._day_start(self._now()):
                raise ManualDemoError("ledger")
            quote = self._live_quote()
            # A market order has relative protections. A move in both sides of the
            # quote changes the indicative entry, while the spread affects risk.
            loss = _cfd_amount(
                ticket.size, ticket.stop_distance + quote.offer - quote.bid + SLIPPAGE_POINTS
            )
            if loss > ticket.estimated_loss:
                raise ManualDemoError("spread_changed")
            if not _within_distance_rules(
                ticket.stop_distance, market, quote
            ) or not _valid_limit_distance(ticket.limit_distance, ticket.direction, market, quote):
                raise ManualDemoError("dealing_rules_changed")
        elif ticket.action == DemoAction.STOP:
            assert ticket.position is not None
            _validate_stop_geometry(ticket.position, ticket.stop_level, market, self._live_quote())

    def _start_event(self, ticket: ManualDemoTicket) -> JournalEvent:
        position = ticket.position
        return JournalEvent(
            f"{ticket.ticket_id}:started",
            self._now(),
            "ig_demo_started",
            ticket.ticket_id,
            self._account_ref,
            PILOT_EPIC,
            payload={
                "action": ticket.action.value,
                "direction": ticket.direction.value,
                "size": str(ticket.size),
                "stop_distance": str(ticket.stop_distance)
                if ticket.stop_distance is not None
                else None,
                "limit_distance": str(ticket.limit_distance)
                if ticket.limit_distance is not None
                else None,
                "stop_level": str(ticket.stop_level) if ticket.stop_level is not None else None,
                "position_fingerprint": _fingerprint(position.deal_id) if position else None,
                "limit_level": str(position.limit_level)
                if position and position.limit_level is not None
                else None,
            },
        )

    def _send(self, ticket: ManualDemoTicket, before_send: Callable[[], None]) -> str:
        if ticket.action == DemoAction.OPEN:
            assert ticket.stop_distance is not None
            return self._broker.open_position(
                epic=PILOT_EPIC,
                expiry=PILOT_EXPIRY,
                currency=PILOT_CURRENCY,
                direction=ticket.direction,
                size=ticket.size,
                stop_distance=ticket.stop_distance,
                limit_distance=ticket.limit_distance,
                deal_reference=ticket.ticket_id,
                before_send=before_send,
            )
        assert ticket.position is not None
        if ticket.action == DemoAction.STOP:
            assert ticket.stop_level is not None
            return self._broker.tighten_stop(
                ticket.position, ticket.stop_level, before_send=before_send
            )
        return self._broker.close_position(ticket.position, before_send=before_send)

    def _reference_from_activity(self, event: JournalEvent) -> str | None:
        action = event.payload["action"]
        if action == DemoAction.STOP:
            activity_type, effect = "EDIT_STOP_AND_LIMIT", "STOP_LIMIT_AMENDED"
            stop = Decimal(event.payload["stop_level"])
        elif action == DemoAction.CLOSE:
            activity_type, effect = "POSITION", "POSITION_CLOSED"
            stop = None
        else:
            return None
        starts_at = event.timestamp_utc.replace(microsecond=0)
        ends_at = min(self._now(), starts_at + timedelta(minutes=5))
        if ends_at <= starts_at:
            return None
        try:
            activities = self._broker.recent_activity(starts_at_utc=starts_at, ends_at_utc=ends_at)
        except _READ_ERRORS:
            return None
        expected = event.payload
        references = {
            item.deal_reference
            for item in activities
            if item.channel == "PUBLIC_WEB_API"
            and item.status == "ACCEPTED"
            and item.activity_type == activity_type
            and item.epic == PILOT_EPIC
            and item.currency == PILOT_CURRENCY
            and item.direction == expected["direction"]
            and item.size == Decimal(expected["size"])
            and (stop is None or item.stop_level == stop)
            and any(
                status == effect and _fingerprint(deal_id) == expected["position_fingerprint"]
                for deal_id, status in item.affected_deals
            )
        }
        return next(iter(references)) if len(references) == 1 else None

    def _resolve(self, event: JournalEvent, reference: str) -> tuple[str, tuple[DemoPosition, ...]]:
        for delay in (0, 0.25, 0.75):
            if delay:
                self._sleep(delay)
            try:
                confirmation = self._broker.confirmation(reference)
                if confirmation.deal_reference != reference:
                    continue
                if confirmation.deal_status == "REJECTED" and confirmation.reason != "UNKNOWN":
                    self._finish(event, "rejected")
                    return "rejected", ()
                if confirmation.deal_status == "ACCEPTED":
                    positions = self._broker.positions()
                    if _confirmed_effect(event, confirmation, positions):
                        self._finish(event, "confirmed")
                        return "confirmed", positions
            except (*_READ_ERRORS, sqlite3.Error):
                continue
        return "uncertain", ()

    def _finish(self, event: JournalEvent, outcome: str, *, reason: str | None = None) -> None:
        payload = {"action": event.payload["action"], "result": outcome}
        if reason is not None:
            payload["reason"] = reason
        try:
            self._journal.append(
                JournalEvent(
                    f"{event.correlation_id}:terminal",
                    self._now(),
                    f"ig_demo_{outcome}",
                    event.correlation_id,
                    self._account_ref,
                    PILOT_EPIC,
                    payload=payload,
                )
            )
        except DuplicateJournalEventError:
            pass
        self._references.pop(event.correlation_id, None)


def is_pilot_position(position: DemoPosition) -> bool:
    return (
        position.epic == PILOT_EPIC
        and position.expiry == PILOT_EXPIRY
        and position.instrument_type == PILOT_INSTRUMENT_TYPE
        and position.currency == PILOT_CURRENCY
        and position.contract_size == 1
        and position.size == PILOT_SIZE
    )


def _confirmed_effect(
    event: JournalEvent, confirmation: DemoConfirmation, positions: tuple[DemoPosition, ...]
) -> bool:
    expected = event.payload
    action = expected["action"]
    if confirmation.epic != PILOT_EPIC:
        return False
    size = Decimal(expected["size"])
    if action == DemoAction.OPEN:
        if (
            confirmation.direction != expected["direction"]
            or confirmation.size != size
            or confirmation.status != "OPEN"
            or confirmation.deal_id is None
        ):
            return False
        for position in positions:
            if (
                position.deal_id == confirmation.deal_id
                and position.deal_reference == event.correlation_id
                and is_pilot_position(position)
                and position.direction == confirmation.direction
                and not position.controlled_risk
                and not position.trailing
                and position.level == confirmation.level
            ):
                sign = 1 if position.direction == OrderDirection.BUY else -1
                stop = position.level - sign * Decimal(expected["stop_distance"])
                limit_distance = expected.get("limit_distance")
                limit = (
                    position.level + sign * Decimal(limit_distance)
                    if limit_distance is not None
                    else None
                )
                return (
                    position.stop_level == stop
                    and confirmation.stop_level in (None, stop)
                    and position.limit_level == limit
                    and confirmation.limit_level in (None, limit)
                )
        return False
    target = expected["position_fingerprint"]
    if action == DemoAction.STOP:
        stop = Decimal(expected["stop_level"])
        limit_text = expected["limit_level"]
        limit = Decimal(limit_text) if limit_text is not None else None
        if (
            confirmation.status != "AMENDED"
            or confirmation.stop_level not in (None, stop)
            or confirmation.limit_level not in (None, limit)
        ):
            return False
        return any(
            _fingerprint(position.deal_id) == target
            and is_pilot_position(position)
            and position.stop_level == stop
            and not position.trailing
            and not position.controlled_risk
            and position.limit_level == limit
            and position.direction == expected["direction"]
            and (
                (position.deal_id, "AMENDED") in confirmation.affected_deals
                or position.deal_id == confirmation.deal_id
            )
            for position in positions
        )
    return (
        action == DemoAction.CLOSE
        and confirmation.status == "CLOSED"
        and confirmation.direction == expected["direction"]
        and confirmation.size == size
        and any(
            _fingerprint(deal_id) == target and status == "FULLY_CLOSED"
            for deal_id, status in confirmation.affected_deals
        )
        and not any(_fingerprint(position.deal_id) == target for position in positions)
    )


def _parse_input(value: str) -> Decimal:
    text = value.strip()
    if not _NUMBER.fullmatch(text):
        raise ManualDemoError("invalid_input")
    parsed = Decimal(text.replace(",", "."))
    if parsed <= 0:
        raise ManualDemoError("invalid_input")
    return parsed


def preview_pilot_cfd_amount(size: str, distance: str) -> Decimal | None:
    """Estimate one stop or target outcome at the entered distance, before costs."""

    try:
        quantity = _parse_input(size)
        points = _parse_input(distance)
    except ManualDemoError:
        return None
    return _cfd_amount(quantity, points) if quantity == PILOT_SIZE else None


def _cfd_amount(size: Decimal, points: Decimal) -> Decimal:
    return size * points * PILOT_EUROS_PER_POINT


def _valid_limit_distance(
    distance: Decimal | None, direction: OrderDirection, market: DemoMarket, quote: DemoQuote
) -> bool:
    return distance is None or (
        _within_distance_rules(distance, market, quote)
        and _on_scale(distance, market.decimal_places)
        and (direction == OrderDirection.BUY or distance < min(quote.bid, market.bid or quote.bid))
    )


def _within_distance_rules(value: Decimal, market: DemoMarket, quote: DemoQuote) -> bool:
    minimum = market.min_stop.value
    maximum = market.max_stop.value
    if market.min_stop.unit == "PERCENTAGE":
        minimum *= max(quote.offer, market.offer or quote.offer) / 100
    elif market.min_stop.unit != "POINTS":
        return False
    if market.max_stop.unit == "PERCENTAGE":
        maximum *= min(quote.bid, market.bid or quote.bid) / 100
    elif market.max_stop.unit != "POINTS":
        return False
    return _positive(value) and minimum <= value <= maximum


def _validate_stop_geometry(
    position: DemoPosition, stop_level: Decimal | None, market: DemoMarket, quote: DemoQuote
) -> None:
    if (
        stop_level is None
        or position.stop_level is None
        or position.trailing
        or position.controlled_risk
    ):
        raise ManualDemoError("position")
    if position.direction == OrderDirection.BUY:
        tightens = stop_level > position.stop_level
        distance = min(quote.bid, market.bid or quote.bid) - stop_level
    else:
        tightens = stop_level < position.stop_level
        distance = stop_level - max(quote.offer, market.offer or quote.offer)
    if (
        not tightens
        or not _within_distance_rules(distance, market, quote)
        or not _on_scale(stop_level, market.decimal_places)
    ):
        raise ManualDemoError("invalid_input")


def _is_one(text: str) -> bool:
    normalized = text.strip().replace("€", "").replace("EUR", "").strip()
    return bool(_NUMBER.fullmatch(normalized)) and Decimal(normalized.replace(",", ".")) == 1


def _point_is_one(text: str) -> bool:
    normalized = " ".join(text.lower().split())
    for suffix in (" index point", " point"):
        if normalized.endswith(suffix):
            normalized = normalized.removesuffix(suffix)
            break
    return bool(_NUMBER.fullmatch(normalized)) and Decimal(normalized.replace(",", ".")) == 1


def _on_scale(value: Decimal, scale: int) -> bool:
    scaled = value.scaleb(scale)
    return scaled == scaled.to_integral_value()


def _positive(value: Decimal) -> bool:
    return value.is_finite() and value > 0


def _fresh(timestamp: datetime, now: datetime) -> bool:
    return timestamp.tzinfo is not None and timedelta() <= now - timestamp <= QUOTE_LIFETIME


def _fingerprint(deal_id: str) -> str:
    return sha256(deal_id.encode()).hexdigest()
