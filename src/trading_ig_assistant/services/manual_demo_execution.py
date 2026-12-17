"""Prepare and reconcile human-confirmed, single-product IG mutations."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, time, timedelta
from decimal import ROUND_DOWN, Decimal, InvalidOperation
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
    CfdQualificationError,
    DemoConfirmation,
    DemoMarket,
    DemoOrderHistory,
    DemoPosition,
    DemoPreflightError,
    DemoScopeError,
    DemoWorkingOrder,
    IGManualDemoAdapter,
    VerifiedCfdContract,
)
from trading_ig_assistant.adapters.ig_rest import IGAPIError
from trading_ig_assistant.app.config import IGEnvironment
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
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    ExposureLimitKind,
)
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
)
from trading_ig_assistant.services.portfolio_exposure import (
    ExposureValuation,
    check_opening_exposure,
)
from trading_ig_assistant.services.risk_engine import RiskEngine

PILOT_INSTRUMENT_TYPE = "INDICES"
PILOT_EUROS_PER_POINT = Decimal("1")
SLIPPAGE_POINTS = Decimal("1")
CONFIRMATION_LIFETIME = timedelta(seconds=60)
QUOTE_LIFETIME = timedelta(seconds=QUOTE_FRESHNESS_SECONDS)
SCANNER_WORKSPACE_ORIGIN = "scanner_workspace"
DEMO_ASSISTED_SCANNER_ORIGIN = "scanner_workspace_demo_assisted_news"
_NUMBER = re.compile(r"[0-9]{1,9}(?:[.,][0-9]{1,6})?")
_NEWS_PROOF = re.compile(r"[0-9a-f]{64}")
_READ_ERRORS = (IGAPIError, DemoScopeError, OSError)
_PILOT_CONTRACT = VerifiedCfdContract(
    epic=PILOT_EPIC, expiry=PILOT_EXPIRY, instrument_type=PILOT_INSTRUMENT_TYPE,
    currency=PILOT_CURRENCY, minimum_size=PILOT_SIZE, lot_size=Decimal(1),
    point_value=PILOT_EUROS_PER_POINT, contract_size=Decimal(1), decimal_places=2,
)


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
    PENDING_CREATE = "pending_create"
    PENDING_EDIT = "pending_edit"
    PENDING_CANCEL = "pending_cancel"


_EXPOSURE_ACTIONS = (DemoAction.OPEN, DemoAction.PENDING_CREATE, DemoAction.PENDING_EDIT)
_PENDING_ACTIONS = (DemoAction.PENDING_CREATE, DemoAction.PENDING_EDIT, DemoAction.PENDING_CANCEL)
_WORKING_TYPES = frozenset({"LIMIT", "STOP"})


@dataclass(frozen=True)
class DemoQuote:
    bid: Decimal
    offer: Decimal
    observed_at_utc: datetime
    received_at_utc: datetime

    def spread_at(self, now: datetime) -> Decimal | None:
        if (
            not _positive(self.bid) or not _positive(self.offer) or self.offer < self.bid
            or not _fresh(self.observed_at_utc, now) or not _fresh(self.received_at_utc, now)
            or self.observed_at_utc > self.received_at_utc
        ):
            return None
        return self.offer - self.bid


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
    order_type: str | None = None
    entry_level: Decimal | None = None
    good_till_date_utc: datetime | None = None
    working_order: DemoWorkingOrder | None = field(default=None, repr=False)
    environment: IGEnvironment = IGEnvironment.DEMO
    risk_percent: Decimal | None = None
    entry_band: tuple[Decimal, Decimal] | None = None
    scanner_signal_id: str | None = None
    scanner_levels: tuple[Decimal, Decimal] | None = None
    assisted_news_proof: str | None = None
    cfd_contract: VerifiedCfdContract | None = field(default=None, repr=False)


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
        environment: IGEnvironment = IGEnvironment.DEMO,
        live_opening_armed: Callable[[], bool] | None = None,
        portfolio_preferences: AccountTradingPreferences | None = None,
        opening_authorized: Callable[[], bool] | None = None,
        scanner_authorized: Callable[[ManualDemoTicket], bool] | None = None,
        mutation_authorized: Callable[[], bool] | None = None,
        account_currency: str = PILOT_CURRENCY,
        portfolio_quote: Callable[[str], DemoQuote | None] | None = None,
        fee_per_side: Decimal | None = None,
        _portfolio_broker: IGManualDemoAdapter | None = None,
    ) -> None:
        if (
            not isinstance(environment, IGEnvironment)
            or getattr(broker, "environment", IGEnvironment.DEMO) is not environment
        ):
            raise ManualDemoError("context_changed")
        self._broker = broker
        self._scanner_contract = getattr(broker, "cfd_contract", None)
        self._contract = self._scanner_contract or _PILOT_CONTRACT
        self._account_currency = account_currency
        self._portfolio_quote = portfolio_quote
        self._portfolio_broker = _portfolio_broker or broker
        if fee_per_side is not None and (
            not isinstance(fee_per_side, Decimal)
            or not fee_per_side.is_finite() or fee_per_side < 0
        ):
            raise ManualDemoError("invalid_input")
        self._fee_per_side = fee_per_side
        self._account_id = account_id
        self._environment = environment
        self._live_opening_armed = live_opening_armed
        self._portfolio_preferences = portfolio_preferences
        self._opening_authorized = opening_authorized
        self._scanner_authorized = scanner_authorized
        self._mutation_authorized = mutation_authorized
        self._live = environment is IGEnvironment.LIVE
        scoped_account = f"live:{account_id}" if self._live else account_id
        self._account_ref = opaque_ig_account_ref(scoped_account)
        self._journal = journal
        self._quote = quote
        self._now = now
        self._sleep = sleep
        self._references = references if references is not None else {}
        self._risk_timezone = risk_timezone
        self._risk = RiskEngine()

    def for_scanner_cfd(
        self, epic: str, *, currency: str, quote: Callable[[], DemoQuote | None],
        portfolio_quote: Callable[[str], DemoQuote | None] | None = None,
        fee_per_side: Decimal | None = None,
    ) -> ManualDemoExecution:
        if currency != self._account_currency:
            raise ManualDemoError("account")
        try:
            broker = self._portfolio_broker.for_scanner_cfd(epic, currency=currency)
        except CfdQualificationError as exc:
            raise ManualDemoError(exc.reason) from exc
        except _READ_ERRORS as exc:
            raise ManualDemoError("market") from exc
        if broker.cfd_contract is None or broker.cfd_contract.epic != epic:
            raise ManualDemoError("market")
        return ManualDemoExecution(
            broker, self._account_id, self._journal, quote, now=self._now, sleep=self._sleep,
            references=self._references, risk_timezone=self._risk_timezone,
            environment=self._environment, live_opening_armed=self._live_opening_armed,
            portfolio_preferences=self._portfolio_preferences,
            opening_authorized=self._opening_authorized,
            scanner_authorized=self._scanner_authorized,
            mutation_authorized=self._mutation_authorized, account_currency=currency,
            portfolio_quote=portfolio_quote or self._portfolio_quote, fee_per_side=fee_per_side,
            _portfolio_broker=self._portfolio_broker,
        )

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

    def working_orders(self) -> tuple[DemoWorkingOrder, ...]:
        self._account()
        return self._working_orders()

    def _working_orders(self) -> tuple[DemoWorkingOrder, ...]:
        try:
            return self._broker.working_orders()
        except _READ_ERRORS as exc:
            raise ManualDemoError("working_orders_unavailable") from exc

    def prepare_open(
        self, epic: str, direction: str, size: str, stop_distance: str, limit_distance: str = ""
    ) -> ManualDemoTicket:
        if (
            self._scanner_contract is not None or epic != PILOT_EPIC
            or direction not in (OrderDirection.BUY, OrderDirection.SELL)
        ):
            raise ManualDemoError("invalid_input")
        self._require_clear()
        self._require_opening_account()
        return self._opening_ticket(
            self._new_ticket_id(),
            OrderDirection(direction),
            _parse_input(size),
            _parse_input(stop_distance),
            limit_distance=_parse_input(limit_distance) if limit_distance.strip() else None,
        )

    def prepare_scanner_open(
        self, reference: str, direction: str, *, signal_id: str,
        entry_band: tuple[Decimal, Decimal], stop_level: Decimal, target_level: Decimal,
        assisted_news_proof: str | None = None,
    ) -> ManualDemoTicket:
        if (
            self._portfolio_preferences is None
            or not isinstance(reference, str)
            or not re.fullmatch(r"TIG[DL][0-9a-f]{24}", reference)
            or not reference.startswith("TIGL" if self._live else "TIGD")
            or direction not in (OrderDirection.BUY, OrderDirection.SELL)
            or not isinstance(signal_id, str)
            or not signal_id.strip()
            or not isinstance(entry_band, tuple)
            or len(entry_band) != 2
            or not all(
                isinstance(value, Decimal) and _positive(value)
                for value in (*entry_band, stop_level, target_level)
            )
            or entry_band[0] > entry_band[1]
            or assisted_news_proof is not None and (
                self._live or not isinstance(assisted_news_proof, str)
                or not _NEWS_PROOF.fullmatch(assisted_news_proof)
            )
        ):
            raise ManualDemoError("invalid_input")
        self._require_clear()
        self._require_opening_account()
        ticket = self._opening_ticket(
            reference, OrderDirection(direction), self._contract.minimum_size, None,
            entry_band=entry_band,
            scanner_signal_id=signal_id, scanner_levels=(stop_level, target_level),
        )
        return replace(
            ticket, assisted_news_proof=assisted_news_proof,
            scanner_levels=(stop_level, target_level),
        )

    def prepare_stop(self, position_id: str, stop_level: str) -> ManualDemoTicket:
        self._require_clear()
        return self._position_ticket(DemoAction.STOP, position_id, _parse_input(stop_level))

    def prepare_close(self, position_id: str) -> ManualDemoTicket:
        self._require_clear()
        return self._position_ticket(DemoAction.CLOSE, position_id)

    def prepare_pending(
        self, epic: str, direction: str, size: str, order_type: str, level: str,
        stop_distance: str, limit_distance: str = "", good_till_date_utc: datetime | None = None,
    ) -> ManualDemoTicket:
        if (
            self._scanner_contract is not None or epic != PILOT_EPIC
            or direction not in (OrderDirection.BUY, OrderDirection.SELL)
            or order_type not in _WORKING_TYPES
        ):
            raise ManualDemoError("invalid_input")
        self._require_clear()
        self._require_opening_account()
        return self._opening_ticket(
            self._new_ticket_id(),
            OrderDirection(direction),
            _parse_input(size),
            _parse_input(stop_distance),
            limit_distance=_parse_input(limit_distance) if limit_distance.strip() else None,
            order_type=order_type,
            entry_level=_parse_input(level),
            good_till_date_utc=good_till_date_utc,
        )

    def prepare_pending_edit(
        self, deal_id: str, level: str, stop_distance: str, limit_distance: str = "",
    ) -> ManualDemoTicket:
        if self._scanner_contract is not None:
            raise ManualDemoError("invalid_input")
        self._require_clear()
        self._require_opening_account()
        order = self._find_working_order(self.working_orders(), deal_id)
        return self._opening_ticket(
            self._new_ticket_id(),
            order.direction,
            order.size,
            _parse_input(stop_distance),
            limit_distance=(
                _parse_input(limit_distance) if limit_distance.strip() else order.limit_distance
            ),
            order_type=order.order_type,
            entry_level=_parse_input(level),
            good_till_date_utc=order.good_till_date_utc,
            working_order=order,
        )

    def prepare_pending_cancel(self, deal_id: str) -> ManualDemoTicket:
        if self._scanner_contract is not None:
            raise ManualDemoError("invalid_input")
        self._require_clear()
        order = self._find_working_order(self.working_orders(), deal_id)
        return ManualDemoTicket(
            self._new_ticket_id(),
            DemoAction.PENDING_CANCEL,
            self._account_ref,
            PILOT_EPIC,
            order.direction,
            order.size,
            self._now(),
            stop_distance=order.stop_distance,
            limit_distance=order.limit_distance,
            order_type=order.order_type,
            entry_level=order.level,
            good_till_date_utc=order.good_till_date_utc,
            working_order=order,
            environment=self._environment,
        )

    def submit(
        self, ticket: ManualDemoTicket, *, openings_blocked: bool
    ) -> tuple[DemoPosition, ...]:
        if not isinstance(ticket.action, DemoAction):
            raise ManualDemoNotSentError("invalid_input")
        if (
            ticket.environment is not self._environment
            or ticket.account_ref != self._account_ref
            or ticket.epic != self._contract.epic
            or ticket.cfd_contract != self._scanner_contract
        ):
            raise ManualDemoNotSentError("context_changed")
        if self._scanner_contract is not None and (
            ticket.action in _PENDING_ACTIONS
            or ticket.action is DemoAction.OPEN and ticket.scanner_signal_id is None
        ):
            raise ManualDemoNotSentError("invalid_input")
        if ticket.assisted_news_proof is not None and (
            self._live or ticket.action is not DemoAction.OPEN
            or not ticket.scanner_signal_id or ticket.entry_band is None
            or not isinstance(ticket.assisted_news_proof, str)
            or not _NEWS_PROOF.fullmatch(ticket.assisted_news_proof)
        ):
            raise ManualDemoNotSentError("invalid_input")
        if ticket.action in _EXPOSURE_ACTIONS and openings_blocked:
            raise ManualDemoNotSentError("blocked")
        try:
            self._require_mutation_authorized()
            if ticket.action in _EXPOSURE_ACTIONS:
                self._require_live_opening_arm()
            self._require_valid_age(ticket)
            self._require_clear()
        except ManualDemoError as exc:
            raise ManualDemoNotSentError(exc.code) from exc
        started = self._start_event(ticket)
        reserved = (
            self._journal.reserve_manual_ig_event(started, environment="live") if self._live
            else self._journal.reserve_manual_demo_event(started)
        )
        if not reserved:
            if ticket.action in _EXPOSURE_ACTIONS and not self._opening_account_allowed():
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
        if ticket.action in (DemoAction.OPEN, DemoAction.PENDING_CREATE) and (
            acknowledged != ticket.ticket_id
        ):
            raise ManualDemoError("uncertain")
        self._references[self._scoped_id(ticket.ticket_id)] = acknowledged
        outcome, positions = self._resolve(started, acknowledged)
        if outcome != "confirmed":
            raise ManualDemoError(outcome)
        return positions

    def reconcile(self) -> bool:
        event = self._pending_event()
        if event is None:
            self._account()
            return True
        contract = _event_contract(event)
        if contract is None:
            return False
        self._account(currency=contract.currency)
        reference = self._references.get(self._scoped_id(event.correlation_id))
        if event.payload.get("action") in (DemoAction.OPEN, DemoAction.PENDING_CREATE):
            reference = event.correlation_id
        elif reference is None:
            reference = self._reference_from_activity(event, contract)
        if reference is None:
            return False
        outcome, _positions = self._resolve(event, reference)
        return outcome != "uncertain"

    def reconciliation_required(self) -> bool:
        return self._pending_event() is not None

    def _pending_event(self) -> JournalEvent | None:
        return self._journal.pending_manual_ig_event(
            self._account_ref, environment=self._environment.value
        )

    def _new_ticket_id(self) -> str:
        prefix = "TIGL" if self._live else "TIGD"
        return f"{prefix}{uuid4().hex[:24]}"

    def _scoped_id(self, ticket_id: str) -> str:
        return f"live:{ticket_id}" if self._live else ticket_id

    def _require_clear(self) -> None:
        if self.reconciliation_required():
            raise ManualDemoError("pending")

    def _require_opening_account(self) -> None:
        self._require_live_opening_arm()
        if not self._opening_account_allowed():
            raise ManualDemoError("account_scope")

    def _opening_account_allowed(self) -> bool:
        return self._journal.manual_ig_opening_account_allowed(
            self._account_ref, environment=self._environment.value
        )

    def _require_live_opening_arm(self) -> None:
        if self._opening_authorized is not None and self._opening_authorized() is not True:
            raise ManualDemoError("blocked")
        if self._live and (
            self._live_opening_armed is None or self._live_opening_armed() is not True
        ):
            raise ManualDemoError("live_openings_disarmed")

    def _require_valid_age(self, ticket: ManualDemoTicket) -> None:
        if not timedelta() <= self._now() - ticket.created_at_utc <= CONFIRMATION_LIFETIME:
            raise ManualDemoError("expired")

    def _require_mutation_authorized(self) -> None:
        if self._mutation_authorized is not None and self._mutation_authorized() is not True:
            raise ManualDemoError("blocked")

    def _account(self, *, currency: str | None = None) -> Account:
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
            or account.currency != (currency or self._account_currency)
            or account.raw.get("status") != "ENABLED"
        ):
            raise ManualDemoError("account")
        return account

    def _market(self, action: DemoAction) -> DemoMarket:
        if self._scanner_contract is not None and action in _PENDING_ACTIONS:
            raise ManualDemoError("market")
        try:
            market = self._broker.market(self._contract.epic)
        except _READ_ERRORS as exc:
            raise ManualDemoError("market") from exc
        statuses = {
            DemoAction.OPEN: ("TRADEABLE",),
            DemoAction.PENDING_CREATE: ("TRADEABLE",),
            DemoAction.PENDING_EDIT: ("TRADEABLE", "EDITS_ONLY"),
            DemoAction.STOP: ("TRADEABLE", "EDITS_ONLY"),
            DemoAction.CLOSE: ("TRADEABLE", "CLOSINGS_ONLY", "DEAL_NO_EDIT"),
        }
        legacy = self._scanner_contract is None
        if (
            market.epic != self._contract.epic
            or market.expiry != self._contract.expiry
            or market.instrument_type != self._contract.instrument_type
            or self._contract.currency not in market.currencies
            or market.status not in statuses[action]
            or legacy and market.scaling_factor != Decimal(1)
            or not 0 <= market.decimal_places <= (6 if legacy else 12)
        ):
            raise ManualDemoError("market")
        if action != DemoAction.CLOSE and (
            market.delay_minutes != 0 or not market.stops_limits_allowed
        ):
            raise ManualDemoError("market")
        return market

    def _live_quote(self) -> DemoQuote:
        quote = self._quote()
        if quote is None or quote.spread_at(self._now()) is None:
            raise ManualDemoError("quote")
        return quote

    def _opening_ticket(
        self,
        ticket_id: str,
        direction: OrderDirection,
        size: Decimal,
        stop_distance: Decimal | None,
        *,
        limit_distance: Decimal | None = None,
        market: DemoMarket | None = None,
        order_type: str | None = None,
        entry_level: Decimal | None = None,
        good_till_date_utc: datetime | None = None,
        working_order: DemoWorkingOrder | None = None,
        entry_band: tuple[Decimal, Decimal] | None = None,
        scanner_signal_id: str | None = None,
        scanner_levels: tuple[Decimal, Decimal] | None = None,
    ) -> ManualDemoTicket:
        action = DemoAction.OPEN
        if order_type is not None:
            action = DemoAction.PENDING_EDIT if working_order else DemoAction.PENDING_CREATE
        contract = self._contract
        if contract.epic != PILOT_EPIC and self._fee_per_side is None:
            raise ManualDemoError("costs_unavailable")
        account = self._account(currency=contract.currency)
        if self._portfolio_preferences is None:
            self._require_single_exposure(working_order)
        day_start = self._day_start(self._now())
        try:
            ledger = self._broker.daily_ledger(
                starts_at_utc=day_start, ends_at_utc=self._now(), currency=contract.currency,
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
        if (
            not _positive(balance) or not _positive(available) or not deposit.is_finite()
            or not latent.is_finite() or deposit < 0
            or (self._portfolio_preferences is None and (deposit != 0 or latent != 0))
        ):
            raise ManualDemoError("ledger")

        if market is None:
            market = self._market(action)
        if (
            size != contract.minimum_size
            or size != market.min_size
            or not market.force_open_allowed
            or (action == DemoAction.OPEN and not market.market_order_allowed)
            or market.lot_size != contract.lot_size
            or market.contract_size != contract.contract_size
            or self._scanner_contract is None and (
                not _is_one(market.value_of_one_pip) or not _point_is_one(market.one_pip_means)
            )
        ):
            raise ManualDemoError("market")
        quote = self._live_quote()
        entry = quote.offer if direction == OrderDirection.BUY else quote.bid
        if entry_band is not None and not entry_band[0] <= entry <= entry_band[1]:
            raise ManualDemoError("outside_entry")
        if scanner_levels is not None:
            stop_level, target_level = scanner_levels
            sign = 1 if direction is OrderDirection.BUY else -1
            step = Decimal(1).scaleb(-market.decimal_places)
            stop_distance = ((entry - stop_level) * sign).quantize(step, rounding=ROUND_DOWN)
            limit_distance = ((target_level - entry) * sign).quantize(step, rounding=ROUND_DOWN)
        if stop_distance is None:
            raise ManualDemoError("invalid_input")
        if self._portfolio_preferences is not None:
            exposure_price = max(quote.offer, entry_level or Decimal(0))
            self._check_portfolio(working_order, size, exposure_price, mark=quote.offer)
        if action in _PENDING_ACTIONS:
            _validate_pending_geometry(
                order_type, direction, entry_level, stop_distance, limit_distance, market, quote,
            )
            self._require_working_order_expiry(good_till_date_utc)
            if working_order is not None and (
                working_order.stop_distance is None or stop_distance > working_order.stop_distance
            ):
                raise ManualDemoError("working_order_risk")
        elif (
            not _within_distance_rules(stop_distance, market, quote)
            or not _on_scale(stop_distance, market.decimal_places)
            or not _valid_limit_distance(limit_distance, direction, market, quote)
        ):
            raise ManualDemoError("invalid_input")
        reference = AccountRef("ig", self._environment.value, self._account_ref)
        current_equity = min(balance + latent, available)
        snapshot = PortfolioRiskSnapshot(
            contract.currency,
            (
                AccountRiskState(
                    reference,
                    contract.currency,
                    balance - ledger.net_pnl,
                    current_equity,
                    ledger.net_pnl,
                    confirmed=True,
                ),
            ),
        )
        decision = self._risk.evaluate(
            RiskRequest(
                ticket_id,
                reference,
                contract.epic,
                RiskAction.OPEN,
                estimated_stop_loss=self._amount(size, stop_distance),
                anticipated_costs=self._amount(size, quote.offer - quote.bid) + self._fees(size),
                scenario_slippage=self._amount(size, SLIPPAGE_POINTS),
            ),
            snapshot,
        )
        if not decision.approved:
            raise ManualDemoError("risk")
        return ManualDemoTicket(
            ticket_id,
            action,
            self._account_ref,
            contract.epic,
            direction,
            size,
            self._now(),
            stop_distance=stop_distance,
            estimated_loss=decision.estimated_loss_reference,
            budget=decision.budget_reference,
            quote_price=entry,
            limit_distance=limit_distance,
            estimated_target_gain=self._amount(size, limit_distance)
            if limit_distance is not None
            else None,
            order_type=order_type,
            entry_level=entry_level,
            good_till_date_utc=good_till_date_utc,
            working_order=working_order,
            environment=self._environment,
            risk_percent=(
                decision.estimated_loss_reference / (balance + latent) * 100
                if decision.estimated_loss_reference is not None and balance + latent > 0 else None
            ),
            entry_band=entry_band,
            scanner_signal_id=scanner_signal_id,
            cfd_contract=self._scanner_contract,
        )

    def _amount(self, size: Decimal, points: Decimal) -> Decimal:
        return size * points * self._contract.point_value

    def _fees(self, size: Decimal) -> Decimal:
        return size * (self._fee_per_side or Decimal(0)) * 2

    def _check_portfolio(
        self, working_order: DemoWorkingOrder | None, size: Decimal, new_price: Decimal,
        *, mark: Decimal,
    ) -> None:
        assert self._portfolio_preferences is not None
        try:
            positions = self._broker.positions()
            orders = self._broker.working_orders()
        except _READ_ERRORS as exc:
            raise ManualDemoError("exposure_unavailable") from exc
        if working_order is not None:
            if self._find_working_order(orders, working_order.deal_id) != working_order:
                raise ManualDemoError("working_order_changed")
            orders = tuple(order for order in orders if order.deal_id != working_order.deal_id)
        valuations = None
        if (
            self._portfolio_preferences.limit_kind is ExposureLimitKind.AMOUNT
            and (self._scanner_contract is not None or self._portfolio_quote is not None)
        ):
            valuations = self._portfolio_valuations((*positions, *orders), mark)
        decision = check_opening_exposure(
            self._portfolio_preferences, currency=self._contract.currency,
            positions=positions, working_orders=orders, unresolved_count=0,
            new_exposure=self._amount(size, new_price), mark=mark, valuations=valuations,
        )
        if not decision.allowed:
            raise ManualDemoError(decision.reason or "exposure_unavailable")

    def _portfolio_valuations(
        self, exposures: tuple[DemoPosition | DemoWorkingOrder, ...], mark: Decimal,
    ) -> dict[str, ExposureValuation]:
        current = self._contract
        values = {current.epic: ExposureValuation(current, mark)}
        if self._portfolio_quote is None:
            return values
        for epic in {item.epic for item in exposures} - {current.epic}:
            quote = self._portfolio_quote(epic)
            if quote is None or quote.spread_at(self._now()) is None:
                continue
            try:
                scoped = self._portfolio_broker.for_scanner_cfd(epic, currency=current.currency)
            except _READ_ERRORS:
                continue
            if scoped.cfd_contract is not None:
                values[epic] = ExposureValuation(scoped.cfd_contract, quote.offer)
        return values

    def _require_single_exposure(self, working_order: DemoWorkingOrder | None) -> None:
        try:
            if self._broker.positions():
                raise ManualDemoError("open_position")
            if working_order is None:
                if self._broker.has_working_orders():
                    raise ManualDemoError("working_order")
            else:
                orders = self._broker.working_orders()
                if self._find_working_order(orders, working_order.deal_id) != working_order:
                    raise ManualDemoError("working_order_changed")
                if len(orders) != 1:
                    raise ManualDemoError("working_order")
        except _READ_ERRORS as exc:
            raise ManualDemoError("exposure_unavailable") from exc

    @staticmethod
    def _find_working_order(
        orders: tuple[DemoWorkingOrder, ...], deal_id: str,
    ) -> DemoWorkingOrder:
        order = next((order for order in orders if order.deal_id == deal_id), None)
        if order is None or not is_pilot_working_order(order):
            raise ManualDemoError("working_order_changed")
        return order

    def _require_working_order_expiry(self, value: datetime | None) -> None:
        if value is not None and (
            not isinstance(value, datetime) or value.utcoffset() != timedelta()
            or value.microsecond != 0 or value <= self._now()
        ):
            raise ManualDemoError("working_order_expiry")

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
        if position is None or not _position_matches(position, self._contract) or (
            self._scanner_contract is None and position.size != PILOT_SIZE
        ):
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
            self._new_ticket_id(),
            action,
            self._account_ref,
            self._contract.epic,
            direction,
            position.size,
            self._now(),
            stop_level=stop_level,
            quote_price=quote_price,
            position=position,
            environment=self._environment,
            cfd_contract=self._scanner_contract,
        )

    def _revalidate(self, ticket: ManualDemoTicket) -> DemoMarket | None:
        if ticket.action == DemoAction.PENDING_CANCEL:
            self._require_same_working_order(ticket, self.working_orders())
            return None
        market = self._market(ticket.action)
        if ticket.action in _EXPOSURE_ACTIONS:
            assert ticket.stop_distance is not None
            latest = self._opening_ticket(
                ticket.ticket_id,
                ticket.direction,
                ticket.size,
                ticket.stop_distance,
                limit_distance=ticket.limit_distance,
                market=market,
                order_type=ticket.order_type,
                entry_level=ticket.entry_level,
                good_till_date_utc=ticket.good_till_date_utc,
                working_order=ticket.working_order,
                entry_band=ticket.entry_band,
                scanner_signal_id=ticket.scanner_signal_id,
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

    def _check_before_send(self, ticket: ManualDemoTicket, market: DemoMarket | None) -> None:
        self._require_valid_age(ticket)
        self._require_mutation_authorized()
        if ticket.action == DemoAction.PENDING_CANCEL:
            self._require_same_working_order(ticket, self._working_orders())
            self._require_valid_age(ticket)
            self._require_mutation_authorized()
            return
        assert market is not None
        if ticket.action in _EXPOSURE_ACTIONS:
            assert ticket.stop_distance is not None
            assert ticket.estimated_loss is not None
            if self._portfolio_preferences is None and (
                self._live or ticket.action in _PENDING_ACTIONS
            ):
                self._require_single_exposure(ticket.working_order)
                self._require_valid_age(ticket)
            if ticket.action in _PENDING_ACTIONS:
                self._require_working_order_expiry(ticket.good_till_date_utc)
            if self._day_start(ticket.created_at_utc) != self._day_start(self._now()):
                raise ManualDemoError("ledger")
            quote = self._live_quote()
            if self._portfolio_preferences is not None:
                checked_offer = quote.offer
                self._check_portfolio(
                    ticket.working_order, ticket.size,
                    max(quote.offer, ticket.entry_level or Decimal(0)),
                    mark=quote.offer,
                )
                self._require_valid_age(ticket)
                quote = self._live_quote()
                if (
                    quote.offer > checked_offer
                    and self._portfolio_preferences.limit_kind is ExposureLimitKind.AMOUNT
                ):
                    raise ManualDemoError("quote_changed")
            entry = quote.offer if ticket.direction == OrderDirection.BUY else quote.bid
            band = ticket.entry_band
            if band is not None and not band[0] <= entry <= band[1]:
                raise ManualDemoError("outside_entry")
            # A market order has relative protections. A move in both sides of the
            # quote changes the indicative entry, while the spread affects risk.
            loss = self._amount(
                ticket.size, ticket.stop_distance + quote.offer - quote.bid + SLIPPAGE_POINTS
            ) + self._fees(ticket.size)
            if loss > ticket.estimated_loss:
                raise ManualDemoError("spread_changed")
            if ticket.action in _PENDING_ACTIONS:
                _validate_pending_geometry(
                    ticket.order_type, ticket.direction, ticket.entry_level,
                    ticket.stop_distance, ticket.limit_distance, market, quote,
                )
            elif not _within_distance_rules(
                ticket.stop_distance, market, quote
            ) or not _valid_limit_distance(ticket.limit_distance, ticket.direction, market, quote):
                raise ManualDemoError("dealing_rules_changed")
            self._require_live_opening_arm()
            if ticket.scanner_signal_id is not None and (
                self._scanner_authorized is None or self._scanner_authorized(ticket) is not True
            ):
                raise ManualDemoError("proposal_changed")
            self._require_mutation_authorized()
            return

        position = ticket.position
        if self._live or self._scanner_contract is not None:
            assert ticket.position is not None
            try:
                matches = tuple(
                    current for current in self._broker.positions()
                    if current.deal_id == ticket.position.deal_id
                )
            except _READ_ERRORS as exc:
                raise ManualDemoError("exposure_unavailable") from exc
            if matches != (ticket.position,):
                raise ManualDemoError("changed")
            (position,) = matches
            self._require_valid_age(ticket)
        if ticket.action == DemoAction.STOP:
            assert position is not None
            _validate_stop_geometry(position, ticket.stop_level, market, self._live_quote())
        self._require_mutation_authorized()

    def _require_same_working_order(
        self, ticket: ManualDemoTicket, orders: tuple[DemoWorkingOrder, ...],
    ) -> None:
        order = ticket.working_order
        if order is None or self._find_working_order(orders, order.deal_id) != order:
            raise ManualDemoError("working_order_changed")

    def _start_event(self, ticket: ManualDemoTicket) -> JournalEvent:
        position = ticket.position
        pending = ticket.working_order
        payload = {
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
        }
        if ticket.action in _PENDING_ACTIONS:
            payload.update({
                "order_type": ticket.order_type,
                "entry_level": str(ticket.entry_level) if ticket.entry_level is not None else None,
                "good_till_date_utc": (
                    ticket.good_till_date_utc.isoformat() if ticket.good_till_date_utc else None
                ),
                "working_order_fingerprint": _fingerprint(pending.deal_id) if pending else None,
            })
        if ticket.entry_band is not None:
            payload["origin"] = SCANNER_WORKSPACE_ORIGIN
            if ticket.assisted_news_proof is not None:
                payload["origin"] = DEMO_ASSISTED_SCANNER_ORIGIN
                payload["assisted_news_proof"] = ticket.assisted_news_proof
            payload["signal"] = ticket.scanner_signal_id
            payload["loss_estimate"] = (
                str(ticket.estimated_loss) if ticket.estimated_loss is not None else None
            )
            payload["risk_percent"] = (
                str(ticket.risk_percent) if ticket.risk_percent is not None else None
            )
        if self._scanner_contract is not None:
            contract = self._scanner_contract
            payload["cfd_contract"] = {
                "expiry": contract.expiry, "instrument_type": contract.instrument_type,
                "currency": contract.currency, "minimum_size": str(contract.minimum_size),
                "lot_size": str(contract.lot_size), "point_value": str(contract.point_value),
                "contract_size": str(contract.contract_size),
                "decimal_places": contract.decimal_places,
                "scaling_factor": str(contract.scaling_factor),
            }
        return JournalEvent(
            f"{self._scoped_id(ticket.ticket_id)}:started",
            self._now(),
            f"ig_{self._environment.value}_started",
            ticket.ticket_id,
            self._account_ref,
            ticket.epic,
            payload=payload,
        )

    def _send(self, ticket: ManualDemoTicket, before_send: Callable[[], None]) -> str:
        if ticket.action == DemoAction.PENDING_CREATE:
            assert ticket.order_type is not None and ticket.entry_level is not None
            assert ticket.stop_distance is not None
            return self._broker.create_working_order(
                epic=PILOT_EPIC,
                direction=ticket.direction,
                size=ticket.size,
                order_type=ticket.order_type,
                level=ticket.entry_level,
                stop_distance=ticket.stop_distance,
                limit_distance=ticket.limit_distance,
                good_till_date_utc=ticket.good_till_date_utc,
                deal_reference=ticket.ticket_id,
                before_send=before_send,
            )
        if ticket.action == DemoAction.PENDING_EDIT:
            assert ticket.working_order is not None and ticket.entry_level is not None
            assert ticket.stop_distance is not None
            return self._broker.update_working_order(
                ticket.working_order,
                level=ticket.entry_level,
                stop_distance=ticket.stop_distance,
                limit_distance=ticket.limit_distance,
                before_send=before_send,
            )
        if ticket.action == DemoAction.PENDING_CANCEL:
            assert ticket.working_order is not None
            return self._broker.cancel_working_order(ticket.working_order, before_send=before_send)
        if ticket.action == DemoAction.OPEN:
            assert ticket.stop_distance is not None
            return self._broker.open_position(
                epic=self._contract.epic,
                expiry=self._contract.expiry,
                currency=self._contract.currency,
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

    def _reference_from_activity(
        self, event: JournalEvent, contract: VerifiedCfdContract,
    ) -> str | None:
        action = event.payload["action"]
        if action in (DemoAction.PENDING_EDIT, DemoAction.PENDING_CANCEL):
            return self._pending_reference_from_activity(event)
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
            and item.epic == contract.epic
            and item.currency == contract.currency
            and item.direction == expected["direction"]
            and item.size == Decimal(expected["size"])
            and (stop is None or item.stop_level == stop)
            and any(
                status == effect and _fingerprint(deal_id) == expected["position_fingerprint"]
                for deal_id, status in item.affected_deals
            )
        }
        return next(iter(references)) if len(references) == 1 else None

    def _pending_reference_from_activity(self, event: JournalEvent) -> str | None:
        expected = event.payload
        editing = expected["action"] == DemoAction.PENDING_EDIT
        prefix = expected["order_type"]
        effects = {f"{prefix}_ORDER_AMENDED"} if editing else {
            f"{prefix}_ORDER_DELETED", "WORKING_ORDER_DELETED",
        }
        expected_level = Decimal(expected["entry_level"]) if editing else None
        starts_at = event.timestamp_utc.replace(microsecond=0)
        ends_at = min(self._now(), starts_at + timedelta(minutes=5))
        if ends_at <= starts_at:
            return None
        try:
            activities = self._broker.recent_activity(starts_at_utc=starts_at, ends_at_utc=ends_at)
        except _READ_ERRORS:
            return None
        references = {
            item.deal_reference
            for item in activities
            if item.channel == "PUBLIC_WEB_API"
            and item.status == "ACCEPTED"
            and item.activity_type == "WORKING_ORDER"
            and item.deal_reference is not None
            and item.epic == PILOT_EPIC
            and item.currency in (None, PILOT_CURRENCY)
            and item.direction in (None, expected["direction"])
            and item.size in (None, Decimal(expected["size"]))
            and (expected_level is None or item.level == expected_level)
            and any(
                effect in effects and _fingerprint(deal_id) == expected["working_order_fingerprint"]
                for deal_id, effect in item.affected_deals
            )
        }
        return next(iter(references)) if len(references) == 1 else None

    def _resolve(self, event: JournalEvent, reference: str) -> tuple[str, tuple[DemoPosition, ...]]:
        action = event.payload["action"]
        pending = action in _PENDING_ACTIONS
        contract = _event_contract(event)
        if contract is None or (pending and event.payload.get("cfd_contract") is not None):
            return "uncertain", ()
        inconclusive_reasons = {"UNKNOWN"}
        if pending or (
            (self._live or self._portfolio_preferences is not None) and action == DemoAction.OPEN
        ):
            inconclusive_reasons.update(("DUPLICATE_ORDER_ERROR", "CONFLICTING_ORDER"))
        for delay in (0, 0.25, 0.75):
            if delay:
                self._sleep(delay)
            try:
                confirmation = self._broker.confirmation(reference)
                if (
                    confirmation.deal_reference != reference
                    or confirmation.epic not in (None, contract.epic)
                ):
                    continue
                if (
                    confirmation.deal_status == "REJECTED"
                    and confirmation.reason not in inconclusive_reasons
                ):
                    self._finish(event, "rejected")
                    return "rejected", ()
                if confirmation.deal_status == "ACCEPTED":
                    positions = self._broker.positions()
                    if pending:
                        effect = _confirmed_pending_effect(
                            event, confirmation, self._broker.working_orders(), positions,
                        )
                    else:
                        effect = "position" if _confirmed_effect(
                            event, confirmation, positions, contract,
                        ) else None
                    if effect is not None:
                        self._finish(
                            event, "confirmed", effect=effect if pending else None,
                            deal_id=confirmation.deal_id, reference=reference,
                        )
                        return "confirmed", positions
            except (*_READ_ERRORS, sqlite3.Error):
                continue
        return "uncertain", ()

    def _finish(
        self, event: JournalEvent, outcome: str, *,
        reason: str | None = None, effect: str | None = None,
        deal_id: str | None = None, reference: str | None = None,
    ) -> None:
        payload = {"action": event.payload["action"], "result": outcome}
        if reason is not None:
            payload["reason"] = reason
        if effect is not None:
            payload["effect"] = effect
        if deal_id:
            payload["position_fingerprint"] = _fingerprint(deal_id)
        if event.payload["action"] == DemoAction.CLOSE:
            payload["position_fingerprint"] = event.payload["position_fingerprint"]
        if reference:
            payload["confirmation_fingerprint"] = _fingerprint(reference)
        try:
            self._journal.append(
                JournalEvent(
                    f"{self._scoped_id(event.correlation_id)}:terminal",
                    self._now(),
                    f"ig_{self._environment.value}_{outcome}",
                    event.correlation_id,
                    self._account_ref,
                    event.instrument_id,
                    payload=payload,
                )
            )
        except DuplicateJournalEventError:
            pass
        self._references.pop(self._scoped_id(event.correlation_id), None)


def is_pilot_position(position: DemoPosition) -> bool:
    return _position_matches(position, _PILOT_CONTRACT) and position.size == PILOT_SIZE


def _position_matches(position: DemoPosition, contract: VerifiedCfdContract) -> bool:
    return (
        position.epic == contract.epic and position.expiry == contract.expiry
        and position.instrument_type == contract.instrument_type
        and position.currency == contract.currency
        and position.contract_size == contract.contract_size
        and _positive(position.size)
    )


def _event_contract(event: JournalEvent) -> VerifiedCfdContract | None:
    raw = event.payload.get("cfd_contract")
    if raw is None:
        return _PILOT_CONTRACT if event.instrument_id == PILOT_EPIC else None
    if not isinstance(raw, dict) or not event.instrument_id:
        return None
    try:
        return VerifiedCfdContract(
            epic=event.instrument_id, expiry=raw["expiry"], instrument_type=raw["instrument_type"],
            currency=raw["currency"], minimum_size=Decimal(raw["minimum_size"]),
            lot_size=Decimal(raw["lot_size"]), point_value=Decimal(raw["point_value"]),
            contract_size=Decimal(raw["contract_size"]), decimal_places=raw["decimal_places"],
            scaling_factor=Decimal(raw.get("scaling_factor", "1")),
        )
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def is_pilot_working_order(order: DemoWorkingOrder) -> bool:
    return (
        order.epic == PILOT_EPIC
        and order.expiry == PILOT_EXPIRY
        and order.instrument_type == PILOT_INSTRUMENT_TYPE
        and order.currency == PILOT_CURRENCY
        and order.size == PILOT_SIZE
        and order.order_type in _WORKING_TYPES
        and order.dma is False
        and order.guaranteed_stop is False
        and (
            (order.time_in_force == "GOOD_TILL_CANCELLED" and order.good_till_date_utc is None)
            or (order.time_in_force == "GOOD_TILL_DATE" and order.good_till_date_utc is not None)
        )
    )


def _confirmed_pending_effect(
    event: JournalEvent, confirmation: DemoConfirmation, orders: tuple[DemoWorkingOrder, ...],
    positions: tuple[DemoPosition, ...],
) -> str | None:
    expected = event.payload
    action = expected["action"]
    status, affected_status = {
        DemoAction.PENDING_CREATE: ("OPEN", "OPENED"),
        DemoAction.PENDING_EDIT: ("AMENDED", "AMENDED"),
        DemoAction.PENDING_CANCEL: ("DELETED", "DELETED"),
    }[action]
    if (
        confirmation.status != status
        or confirmation.epic not in (None, PILOT_EPIC)
        or confirmation.direction not in (None, expected["direction"])
        or confirmation.size not in (None, Decimal(expected["size"]))
    ):
        return None
    identified = {
        deal_id for deal_id, effect in confirmation.affected_deals if effect == affected_status
    }
    if confirmation.deal_id is not None:
        identified.add(confirmation.deal_id)
    target = expected["working_order_fingerprint"]
    if action == DemoAction.PENDING_CANCEL:
        if (
            any(_fingerprint(deal_id) == target for deal_id in identified)
            and all(_fingerprint(order.deal_id) != target for order in orders)
        ):
            return "working_order_deleted"
        return None

    level = Decimal(expected["entry_level"])
    stop_distance = Decimal(expected["stop_distance"])
    limit_text = expected["limit_distance"]
    limit_distance = Decimal(limit_text) if limit_text is not None else None
    good_till_text = expected["good_till_date_utc"]
    good_till = datetime.fromisoformat(good_till_text) if good_till_text is not None else None
    for order in orders:
        if (
            order.deal_id in identified
            and is_pilot_working_order(order)
            and (target is None or _fingerprint(order.deal_id) == target)
            and order.direction == expected["direction"]
            and order.level == level
            and order.stop_distance == stop_distance
            and order.limit_distance == limit_distance
            and order.order_type == expected["order_type"]
            and order.good_till_date_utc == good_till
            and confirmation.level in (None, level)
        ):
            return "working_order"
    if (
        action == DemoAction.PENDING_CREATE
        and not any(order.deal_id in identified for order in orders)
        and _confirmed_pending_fill(
            event.correlation_id, expected["direction"], identified, positions,
            stop_distance, limit_distance,
        )
    ):
        return "position_opened"
    return None


def _confirmed_pending_fill(
    reference: str, direction: str, identified: set[str], positions: tuple[DemoPosition, ...],
    stop_distance: Decimal, limit_distance: Decimal | None,
) -> bool:
    matches = tuple(
        position for position in positions
        if position.deal_id in identified and position.deal_reference == reference
    )
    if len(matches) != 1:
        return False
    position = matches[0]
    if (
        not is_pilot_position(position) or position.direction != direction
        or position.controlled_risk or position.trailing
    ):
        return False
    sign = 1 if position.direction == OrderDirection.BUY else -1
    limit = position.level + sign * limit_distance if limit_distance is not None else None
    return (
        position.stop_level == position.level - sign * stop_distance
        and position.limit_level == limit
    )


def _confirmed_effect(
    event: JournalEvent, confirmation: DemoConfirmation, positions: tuple[DemoPosition, ...],
    contract: VerifiedCfdContract,
) -> bool:
    expected = event.payload
    action = expected["action"]
    if confirmation.epic != contract.epic:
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
                and _position_matches(position, contract)
                and position.size == size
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
            and _position_matches(position, contract)
            and position.size == size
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


def _validate_pending_geometry(
    order_type: str | None, direction: OrderDirection, level: Decimal | None,
    stop_distance: Decimal, limit_distance: Decimal | None, market: DemoMarket, quote: DemoQuote,
) -> None:
    if (
        order_type not in _WORKING_TYPES or level is None or not _positive(level)
        or not _on_scale(level, market.decimal_places)
    ):
        raise ManualDemoError("invalid_input")
    if direction == OrderDirection.BUY:
        quotes = (quote.offer, market.offer or quote.offer)
    else:
        quotes = (quote.bid, market.bid or quote.bid)
    above = (direction == OrderDirection.BUY) == (order_type == "STOP")
    if (above and level <= max(quotes)) or (not above and level >= min(quotes)):
        raise ManualDemoError("trigger_level")

    distances = (stop_distance,) if limit_distance is None else (stop_distance, limit_distance)
    if (
        not all(
            _within_distance_rules(distance, market, quote, reference_level=level)
            and _on_scale(distance, market.decimal_places)
            for distance in distances
        )
        or (direction == OrderDirection.BUY and stop_distance >= level)
        or (
            direction == OrderDirection.SELL and limit_distance is not None
            and limit_distance >= level
        )
    ):
        raise ManualDemoError("invalid_input")


def _within_distance_rules(
    value: Decimal, market: DemoMarket, quote: DemoQuote, *, reference_level: Decimal | None = None,
) -> bool:
    minimum = market.min_stop.value
    maximum = market.max_stop.value
    if market.min_stop.unit == "PERCENTAGE":
        minimum *= (reference_level or max(quote.offer, market.offer or quote.offer)) / 100
    elif market.min_stop.unit != "POINTS":
        return False
    if market.max_stop.unit == "PERCENTAGE":
        maximum *= (reference_level or min(quote.bid, market.bid or quote.bid)) / 100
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
