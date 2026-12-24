from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier, Event
from typing import cast

import pytest

from trading_ig_assistant.adapters.ig_manual_demo import (
    DemoActivity,
    DemoConfirmation,
    DemoDayLedger,
    DemoDistance,
    DemoMarket,
    DemoPosition,
    DemoPreflightError,
    DemoProtocolError,
    DemoWorkingOrder,
    IGManualDemoAdapter,
    VerifiedCfdContract,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    ExposureLimitKind,
    TradingMode,
)
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import (
    DemoAction,
    DemoQuote,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoNotSentError,
    ManualDemoTicket,
    preview_pilot_cfd_amount,
)
from trading_ig_assistant.services.portfolio_exposure import (
    ExposureValuation,
    check_opening_exposure,
)

EPIC = "IX.D.CAC.IMF.IP"
ACCOUNT = "TEST-DEMO"
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
BID = Decimal("8000")
OFFER = Decimal("8001")
SIZE = Decimal("0.5")


@dataclass
class Clock:
    now: datetime = NOW
    observed_at: datetime = NOW
    received_at: datetime = NOW
    bid: Decimal = BID
    offer: Decimal = OFFER

    def quote(self) -> DemoQuote:
        return DemoQuote(self.bid, self.offer, self.observed_at, self.received_at)


class FakeDemoBroker:
    environment = IGEnvironment.DEMO

    def __init__(self, journal_entries: Callable[[], tuple[JournalEvent, ...]]) -> None:
        self.journal_entries = journal_entries
        self.writes: list[tuple[object, ...]] = []
        self.open_positions: dict[str, DemoPosition] = {}
        self.confirmations: dict[str, DemoConfirmation] = {}
        self.activities: tuple[DemoActivity, ...] = ()
        self.timeout_after_write = False
        self.reject_open = False
        self.confirmation_available = True
        self.open_stop_override: Decimal | None = None
        self.open_fill_level: Decimal | None = None
        self.leave_position_on_close = False
        self.external_working_order = False
        self.pending_orders: dict[str, DemoWorkingOrder] = {}
        self.fill_pending_immediately = False
        self.other_accounts: tuple[Account, ...] = ()
        self.after_session_attestation: Callable[[], None] | None = None
        self.ledger = DemoDayLedger(Decimal(0), False, False, 0)
        self.account = Account(
            account_id=ACCOUNT,
            account_name="Test DEMO",
            account_type="CFD",
            currency="EUR",
            balance=1000.0,
            available=1000.0,
            deposit=0.0,
            profit_loss=0.0,
            raw={"status": "ENABLED"},
        )
        self.instrument = DemoMarket(
            epic=EPIC,
            expiry="-",
            instrument_type="INDICES",
            currencies=("EUR",),
            bid=BID,
            offer=OFFER,
            status="TRADEABLE",
            delay_minutes=0,
            update_time="10:00:00",
            min_size=SIZE,
            min_stop=DemoDistance(Decimal("4"), "POINTS"),
            max_stop=DemoDistance(Decimal("75"), "POINTS"),
            lot_size=Decimal(1),
            contract_size=Decimal(1),
            value_of_one_pip="1",
            one_pip_means="1",
            force_open_allowed=True,
            stops_limits_allowed=True,
            market_order_allowed=True,
        )

    def accounts(self) -> tuple[Account, ...]:
        return (self.account, *self.other_accounts)

    def market(self, epic: str) -> DemoMarket:
        assert epic == EPIC
        return self.instrument

    def positions(self) -> tuple[DemoPosition, ...]:
        return tuple(self.open_positions.values())

    def has_working_orders(self) -> bool:
        return self.external_working_order or bool(self.pending_orders)

    def working_orders(self) -> tuple[DemoWorkingOrder, ...]:
        return tuple(self.pending_orders.values())

    def create_working_order(
        self, *, epic: str, direction: OrderDirection, size: Decimal, order_type: str,
        level: Decimal, stop_distance: Decimal, limit_distance: Decimal | None,
        good_till_date_utc: datetime | None, deal_reference: str,
        before_send: Callable[[], None] | None = None,
    ) -> str:
        self._run_before_send(before_send)
        self._record_write("pending_create", epic, direction, order_type, level)
        order = DemoWorkingOrder(
            deal_id="PENDING-1", epic=epic, direction=direction, size=size, currency="EUR",
            level=level, order_type=order_type, stop_distance=stop_distance,
            limit_distance=limit_distance,
            time_in_force="GOOD_TILL_DATE" if good_till_date_utc else "GOOD_TILL_CANCELLED",
            good_till_date_utc=good_till_date_utc, guaranteed_stop=False, dma=False,
            instrument_type="INDICES", expiry="-",
        )
        if self.reject_open:
            self.confirmations[deal_reference] = DemoConfirmation(
                deal_reference, None, "REJECTED", None, None, None, None, None, None, (),
                reason="WRONG_SIDE_OF_MARKET",
            )
        elif self.fill_pending_immediately:
            sign = 1 if direction == OrderDirection.BUY else -1
            position = DemoPosition(
                deal_id="FILLED-1", deal_reference=deal_reference,
                epic=epic, direction=direction, size=size, currency="EUR", level=level,
                stop_level=level - sign * stop_distance,
                limit_level=level + sign * limit_distance if limit_distance else None,
                controlled_risk=False, trailing=False, instrument_type="INDICES",
                contract_size=Decimal(1), market_status="TRADEABLE",
            )
            self.open_positions[position.deal_id] = position
            self._accept(deal_reference, position, "OPEN", "OPENED", direction)
        else:
            self.pending_orders[order.deal_id] = order
            self._accept_order(deal_reference, order, "OPEN", "OPENED")
        return self._acknowledge(deal_reference)

    def update_working_order(
        self, order: DemoWorkingOrder, *, level: Decimal, stop_distance: Decimal,
        limit_distance: Decimal | None, before_send: Callable[[], None] | None = None,
    ) -> str:
        self._run_before_send(before_send)
        self._record_write("pending_edit", order.deal_id, level, stop_distance, limit_distance)
        assert self.pending_orders[order.deal_id] == order
        changed = replace(
            order, level=level, stop_distance=stop_distance, limit_distance=limit_distance,
        )
        self.pending_orders[order.deal_id] = changed
        self._accept_order("ORDER-EDIT", changed, "AMENDED", "AMENDED")
        return self._acknowledge("ORDER-EDIT")

    def cancel_working_order(
        self, order: DemoWorkingOrder, *, before_send: Callable[[], None] | None = None,
    ) -> str:
        self._run_before_send(before_send)
        self._record_write("pending_cancel", order.deal_id)
        assert self.pending_orders.pop(order.deal_id) == order
        self._accept_order("ORDER-DELETE", order, "DELETED", "DELETED")
        return self._acknowledge("ORDER-DELETE")

    def _accept_order(
        self, reference: str, order: DemoWorkingOrder, status: str, affected_status: str,
    ) -> None:
        self.confirmations[reference] = DemoConfirmation(
            deal_reference=reference, deal_id=order.deal_id, deal_status="ACCEPTED", status=status,
            direction=order.direction, epic=order.epic, size=order.size, level=order.level,
            stop_level=None, affected_deals=((order.deal_id, affected_status),),
        )
        self.activities = (*self.activities, DemoActivity(
            deal_reference=reference, epic=order.epic, currency=order.currency,
            activity_type="WORKING_ORDER", status="ACCEPTED", channel="PUBLIC_WEB_API",
            direction=order.direction, size=order.size, stop_level=None,
            affected_deals=((order.deal_id, f"{order.order_type}_ORDER_{affected_status}"),),
            occurred_at_utc=NOW + timedelta(seconds=1), level=order.level,
        ))

    def daily_ledger(
        self, *, starts_at_utc: datetime, ends_at_utc: datetime, currency: str
    ) -> DemoDayLedger:
        assert currency == "EUR"
        assert starts_at_utc == datetime(2026, 12, 7, 23, tzinfo=UTC)
        assert ends_at_utc >= NOW
        return self.ledger

    def recent_activity(
        self, *, starts_at_utc: datetime, ends_at_utc: datetime
    ) -> tuple[DemoActivity, ...]:
        assert starts_at_utc == NOW
        return tuple(
            item for item in self.activities
            if item.occurred_at_utc is not None
            and starts_at_utc <= item.occurred_at_utc <= ends_at_utc
        )

    def open_position(
        self,
        *,
        epic: str,
        expiry: str,
        currency: str,
        direction: OrderDirection,
        size: Decimal,
        stop_distance: Decimal,
        deal_reference: str,
        before_send: Callable[[], None] | None = None,
        limit_distance: Decimal | None = None,
    ) -> str:
        assert (epic, expiry, currency) == (EPIC, "-", "EUR")
        self._run_before_send(before_send)
        self._record_write("open", direction.value, size, stop_distance, limit_distance)
        if self.reject_open:
            self.confirmations[deal_reference] = DemoConfirmation(
                deal_reference=deal_reference,
                deal_id=None,
                deal_status="REJECTED",
                status=None,
                direction=None,
                epic=None,
                size=None,
                level=None,
                stop_level=None,
                affected_deals=(),
            )
            return deal_reference
        buy = direction is OrderDirection.BUY
        entry = self.open_fill_level or (OFFER if buy else BID)
        stop = entry - stop_distance if buy else entry + stop_distance
        limit = None
        if limit_distance is not None:
            limit = entry + limit_distance if buy else entry - limit_distance
        position = DemoPosition(
            deal_id="POSITION-1",
            deal_reference=deal_reference,
            epic=epic,
            direction=direction,
            size=size,
            currency=currency,
            level=entry,
            stop_level=self.open_stop_override or stop,
            limit_level=limit,
            controlled_risk=False,
            trailing=False,
            instrument_type="INDICES",
            contract_size=Decimal(1),
            market_status="TRADEABLE",
        )
        self.open_positions[position.deal_id] = position
        self._accept(deal_reference, position, "OPEN", "OPENED", direction)
        return self._acknowledge(deal_reference)

    def tighten_stop(
        self, position: DemoPosition, stop_level: Decimal,
        *, before_send: Callable[[], None] | None = None,
    ) -> str:
        self._run_before_send(before_send)
        self._record_write("stop", position.deal_id, stop_level)
        assert self.open_positions[position.deal_id] == position
        tightened = replace(position, stop_level=stop_level)
        self.open_positions[position.deal_id] = tightened
        self._accept("STOP-REF", tightened, "AMENDED", "AMENDED", position.direction)
        return self._acknowledge("STOP-REF")

    def close_position(
        self, position: DemoPosition, *, before_send: Callable[[], None] | None = None
    ) -> str:
        direction = (
            OrderDirection.SELL if position.direction is OrderDirection.BUY else OrderDirection.BUY
        )
        self._run_before_send(before_send)
        self._record_write("close", position.deal_id, direction.value, position.size)
        assert self.open_positions[position.deal_id] == position
        if not self.leave_position_on_close:
            del self.open_positions[position.deal_id]
        self._accept("CLOSE-REF", position, "CLOSED", "FULLY_CLOSED", direction)
        return self._acknowledge("CLOSE-REF")

    def confirmation(self, deal_reference: str) -> DemoConfirmation:
        if not self.confirmation_available or deal_reference not in self.confirmations:
            raise DemoProtocolError("simulated delayed confirmation")
        return self.confirmations[deal_reference]

    def _run_before_send(self, before_send: Callable[[], None] | None) -> None:
        if self.after_session_attestation is not None:
            self.after_session_attestation()
        if before_send is not None:
            before_send()

    def _record_write(self, *write: object) -> None:
        entries = self.journal_entries()
        assert entries, "mutation attempted before its journal entry"
        assert entries[-1].event_type == f"ig_{self.environment.value}_started"
        assert entries[-1].payload["action"] == write[0]
        self.writes.append(write)

    def _acknowledge(self, reference: str) -> str:
        if self.timeout_after_write:
            raise DemoProtocolError("simulated acknowledgement timeout")
        return reference

    def _accept(
        self,
        reference: str,
        position: DemoPosition,
        status: str,
        affected_status: str,
        direction: OrderDirection,
    ) -> None:
        self.confirmations[reference] = DemoConfirmation(
            deal_reference=reference,
            deal_id=position.deal_id,
            deal_status="ACCEPTED",
            status=status,
            direction=direction,
            epic=position.epic,
            size=position.size,
            level=position.level,
            stop_level=position.stop_level,
            affected_deals=((position.deal_id, affected_status),),
            limit_level=position.limit_level,
        )


@dataclass
class ExecutionHarness:
    broker: FakeDemoBroker
    journal: JournalEventRepository
    clock: Clock
    database: Path
    execution: ManualDemoExecution

    def reopen(self) -> ManualDemoExecution:
        return bind_execution(
            self.broker, JournalEventRepository(SQLiteStore(self.database)), self.clock
        )

    def second_account(self) -> tuple[FakeDemoBroker, ManualDemoExecution]:
        journal = JournalEventRepository(SQLiteStore(self.database))
        broker = FakeDemoBroker(journal.list_events)
        broker.account = replace(broker.account, account_id="CFD-SECOND")
        broker.other_accounts = (self.broker.account,)
        self.broker.other_accounts = (broker.account,)
        return broker, bind_execution(broker, journal, self.clock)


def bind_execution(
    broker: FakeDemoBroker, journal: JournalEventRepository, clock: Clock, *,
    references: dict[str, str] | None = None,
) -> ManualDemoExecution:
    return ManualDemoExecution(
        cast(IGManualDemoAdapter, broker),
        broker.account.account_id,
        journal,
        clock.quote,
        now=lambda: clock.now,
        sleep=lambda _delay: None,
        references=references,
    )


def bind_live_execution(
    state: ExecutionHarness, armed: Callable[[], bool], *,
    broker: FakeDemoBroker | None = None, references: dict[str, str] | None = None,
) -> tuple[FakeDemoBroker, ManualDemoExecution]:
    if broker is None:
        broker = FakeDemoBroker(state.journal.list_events)
        broker.environment = IGEnvironment.LIVE
    execution = ManualDemoExecution(
        cast(IGManualDemoAdapter, broker), broker.account.account_id, state.journal,
        state.clock.quote, now=lambda: state.clock.now, sleep=lambda _delay: None,
        environment=IGEnvironment.LIVE, live_opening_armed=armed, references=references,
    )
    return broker, execution


@pytest.fixture
def setup_execution(tmp_path: Path) -> ExecutionHarness:
    database = tmp_path / "manual-demo.sqlite3"
    store = SQLiteStore(database)
    store.initialize()
    journal = JournalEventRepository(store)
    broker = FakeDemoBroker(journal.list_events)
    clock = Clock()
    execution = bind_execution(broker, journal, clock)
    return ExecutionHarness(broker, journal, clock, database, execution)


def _managed_execution(
    state: ExecutionHarness,
    policy: AccountTradingPreferences,
    *,
    authorize: Callable[[ManualDemoTicket], bool] = lambda _ticket: True,
) -> ManualDemoExecution:
    return ManualDemoExecution(
        cast(IGManualDemoAdapter, state.broker),
        state.broker.account.account_id,
        JournalEventRepository(SQLiteStore(state.database)),
        state.clock.quote,
        now=lambda: state.clock.now,
        sleep=lambda _delay: None,
        portfolio_preferences=policy,
        opening_authorized=lambda: True,
        scanner_authorized=authorize,
    )


def _scanner_ticket(
    execution: ManualDemoExecution, reference: str = "TIGD" + "0" * 24,
) -> ManualDemoTicket:
    return execution.prepare_scanner_open(
        reference, "BUY", signal_id="scanner:breakout:1",
        entry_band=(Decimal("7998"), Decimal("8005")),
        stop_level=Decimal("7995"), target_level=Decimal("8011"),
    )


_GENERIC_CONTRACT = VerifiedCfdContract(
    "IX.D.TEST.CFD.IP", "-", "INDICES", "EUR", Decimal("0.25"), Decimal(2), Decimal(2),
)


class ScopedFakeBroker(FakeDemoBroker):
    cfd_contract: VerifiedCfdContract | None = None

    def for_scanner_cfd(self, epic: str, *, currency: str) -> ScopedFakeBroker:
        assert (epic, currency) == (_GENERIC_CONTRACT.epic, _GENERIC_CONTRACT.currency)
        scoped = copy(self)
        scoped.cfd_contract = _GENERIC_CONTRACT
        scoped.instrument = replace(
            self.instrument, epic=epic, min_size=_GENERIC_CONTRACT.minimum_size,
            contract_size=_GENERIC_CONTRACT.contract_size, value_of_one_pip="2",
        )
        return scoped

    def market(self, epic: str) -> DemoMarket:
        assert self.cfd_contract is not None and epic == self.cfd_contract.epic
        return self.instrument

    def open_position(
        self, *, epic: str, expiry: str, currency: str, direction: OrderDirection,
        size: Decimal, stop_distance: Decimal, deal_reference: str,
        before_send: Callable[[], None] | None = None, limit_distance: Decimal | None = None,
    ) -> str:
        contract = self.cfd_contract
        assert contract is not None and (epic, expiry, currency, size) == (
            contract.epic, contract.expiry, contract.currency, contract.minimum_size,
        )
        self._run_before_send(before_send)
        self._record_write("open", epic, size)
        assert direction is OrderDirection.BUY and limit_distance is not None
        position = DemoPosition(
            "GENERIC-POSITION", deal_reference, epic, direction, size, currency, OFFER,
            OFFER - stop_distance, OFFER + limit_distance, False, False,
            self.instrument.instrument_type, contract.contract_size, "TRADEABLE", expiry,
        )
        self.open_positions[position.deal_id] = position
        self._accept(deal_reference, position, "OPEN", "OPENED", direction)
        return deal_reference


@pytest.mark.parametrize("environment", (IGEnvironment.DEMO, IGEnvironment.LIVE))
def test_scanner_cfd_attestation_survives_restart_and_stop_close(
    setup_execution: ExecutionHarness, environment: IGEnvironment,
) -> None:
    state = setup_execution
    broker = ScopedFakeBroker(state.journal.list_events)
    broker.environment = environment
    broker.confirmation_available = False

    def execution() -> ManualDemoExecution:
        return ManualDemoExecution(
            cast(IGManualDemoAdapter, broker), ACCOUNT,
            JournalEventRepository(SQLiteStore(state.database)), state.clock.quote,
            now=lambda: state.clock.now, sleep=lambda _delay: None, environment=environment,
            live_opening_armed=lambda: True, scanner_authorized=lambda _ticket: True,
            portfolio_preferences=AccountTradingPreferences(
                mode=TradingMode.MANUAL, max_positions=3,
            ),
        )

    base = execution()
    child = base.for_scanner_cfd(
        _GENERIC_CONTRACT.epic, currency="EUR", quote=state.clock.quote,
        fee_per_side=Decimal("0.1"),
    )
    reference = ("TIGD" if environment is IGEnvironment.DEMO else "TIGL") + "a" * 24
    ticket = _scanner_ticket(child, reference)
    assert ticket.cfd_contract == _GENERIC_CONTRACT
    assert ticket.size == Decimal("0.25") and ticket.estimated_loss == Decimal("4.05")
    assert ticket.estimated_target_gain == Decimal("5")
    assert ticket.estimated_loss_at_stop == Decimal("3.05")
    assert ticket.estimated_net_target_gain == Decimal("4.95")
    assert ticket.commission.source == "manual_fee_per_unit_per_side"
    with pytest.raises(ManualDemoNotSentError, match="context_changed"):
        base.submit(ticket, openings_blocked=False)
    with pytest.raises(ManualDemoError, match="invalid_input"):
        child.prepare_open(_GENERIC_CONTRACT.epic, "BUY", "0.25", "6")
    with pytest.raises(ManualDemoError, match="account"):
        base.for_scanner_cfd(_GENERIC_CONTRACT.epic, currency="USD", quote=state.clock.quote)
    with pytest.raises(ManualDemoError, match="uncertain"):
        child.submit(ticket, openings_blocked=False)
    broker.confirmation_available = True
    confirmation = broker.confirmations[reference]
    broker.confirmations[reference] = replace(confirmation, epic=EPIC)
    assert not execution().reconcile()
    broker.confirmations[reference] = confirmation
    restarted = execution()
    assert restarted.reconcile()
    (position,) = restarted.positions()
    child = restarted.for_scanner_cfd(
        _GENERIC_CONTRACT.epic, currency="EUR", quote=state.clock.quote,
    )
    with pytest.raises(ManualDemoError, match="costs_unavailable"):
        _scanner_ticket(child, reference)
    published_fee = restarted.for_scanner_cfd(
        _GENERIC_CONTRACT.epic, currency="EUR", quote=state.clock.quote, allow_published_fee=True,
    )
    if environment is IGEnvironment.DEMO:
        automatic = _scanner_ticket(published_fee, reference)
        assert automatic.estimated_loss == Decimal(4) and automatic.estimated_loss_at_stop == 3
        assert automatic.estimated_net_target_gain == Decimal(5)
        assert automatic.commission.source == "ig_fr_cash_index_cfd_fee_per_unit_per_side"
        state.clock.bid, state.clock.offer = Decimal(603), Decimal(604)
        with pytest.raises(ManualDemoError, match="costs_unavailable"):
            published_fee.prepare_scanner_open(
                reference, "BUY", signal_id="scanner:breakout:small-notional",
                entry_band=(Decimal(600), Decimal(606)), stop_level=Decimal(599),
                target_level=Decimal(615),
            )
        state.clock.bid, state.clock.offer = BID, OFFER
    else:
        with pytest.raises(ManualDemoError, match="costs_unavailable"):
            _scanner_ticket(published_fee, reference)
    zero_fee = restarted.for_scanner_cfd(
        _GENERIC_CONTRACT.epic, currency="EUR", quote=state.clock.quote, fee_per_side=Decimal(0),
    )
    assert _scanner_ticket(zero_fee, reference).estimated_loss == Decimal(4)
    with pytest.raises(ManualDemoNotSentError, match="pending"):
        child.submit(ticket, openings_blocked=False)
    updated = child.submit(child.prepare_stop(position.deal_id, "7996"), openings_blocked=False)
    assert updated[0].stop_level == Decimal("7996")
    assert child.submit(child.prepare_close(position.deal_id), openings_blocked=False) == ()
    assert [item[0] for item in broker.writes] == ["open", "stop", "close"]
    assert {event.instrument_id for event in state.journal.list_events()} == {
        _GENERIC_CONTRACT.epic,
    }


def test_portfolio_amount_values_mixed_epics_in_their_exact_scope() -> None:
    first = DemoPosition(
        "FIRST", "FIRST-REF", EPIC, OrderDirection.BUY, SIZE, "EUR", OFFER,
        None, None, False, False, "INDICES", Decimal(1), "TRADEABLE",
    )
    second = replace(
        first, deal_id="SECOND", epic=_GENERIC_CONTRACT.epic, size=_GENERIC_CONTRACT.minimum_size,
        contract_size=_GENERIC_CONTRACT.contract_size, level=Decimal("7900"),
    )
    pilot = VerifiedCfdContract(EPIC, "-", "INDICES", "EUR", SIZE, Decimal(1), Decimal(1))
    generic_valuation = ExposureValuation(_GENERIC_CONTRACT, Decimal("8002"))
    settings = AccountTradingPreferences(
        mode=TradingMode.MANUAL, limit_kind=ExposureLimitKind.AMOUNT, max_amount=Decimal("9000"),
    )
    quotes = {EPIC: ExposureValuation(pilot, OFFER), _GENERIC_CONTRACT.epic: generic_valuation}
    outside = check_opening_exposure(
        settings, currency="EUR", positions=(first, second), working_orders=(),
        unresolved_count=0, new_exposure=Decimal("1000"), valuations=quotes,
    )
    assert outside.reason == "amount_cap" and outside.current_amount == Decimal("8001.50")
    quotes.pop(EPIC)
    unavailable = check_opening_exposure(
        settings, currency="EUR", positions=(first, second), working_orders=(),
        unresolved_count=0, new_exposure=Decimal("1000"), valuations=quotes,
    )
    assert unavailable.reason == "exposure_unavailable" and unavailable.current_amount is None


def _seed_managed_position(state: ExecutionHarness) -> None:
    position = DemoPosition(
        "EXISTING", "EXISTING-REF", EPIC, OrderDirection.BUY,
        SIZE, "EUR", OFFER, Decimal("7995"), Decimal("8011"),
        False, False, "INDICES", Decimal(1), "TRADEABLE",
    )
    state.broker.open_positions[position.deal_id] = position
    state.broker.account = replace(
        state.broker.account, available=980.0, deposit=20.0, profit_loss=-4.0
    )


def _seed_managed_order(state: ExecutionHarness) -> None:
    order = DemoWorkingOrder(
        "EXISTING-ORDER", EPIC, OrderDirection.BUY, SIZE, "EUR", Decimal("7900"),
        "LIMIT", Decimal("6"), Decimal("10"), "GOOD_TILL_CANCELLED", None,
        False, False, "INDICES", "-",
    )
    state.broker.pending_orders[order.deal_id] = order


def test_managed_position_limit_allows_second_opening_with_broker_equity(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    _seed_managed_position(state)
    policy = AccountTradingPreferences(mode=TradingMode.MANUAL, max_positions=2)
    execution = _managed_execution(state, policy)
    ticket = _scanner_ticket(execution)

    positions = execution.submit(ticket, openings_blocked=False)

    assert len(positions) == 2
    assert ticket.estimated_loss == Decimal("4")
    assert ticket.risk_percent == Decimal("4") / Decimal("996") * 100
    assert ticket.estimated_target_gain == Decimal("5")
    assert state.broker.writes == [("open", "BUY", SIZE, Decimal("6"), Decimal("10"))]
    with pytest.raises(ManualDemoError) as exceeded:
        _scanner_ticket(execution, "TIGD" + "1" * 24)
    assert exceeded.value.code == "position_cap"


def test_managed_position_limit_rechecks_new_working_order_at_send(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    _seed_managed_position(state)
    execution = _managed_execution(
        state, AccountTradingPreferences(mode=TradingMode.MANUAL, max_positions=2)
    )
    ticket = _scanner_ticket(execution)
    state.broker.after_session_attestation = lambda: _seed_managed_order(state)

    with pytest.raises(ManualDemoNotSentError) as exceeded:
        execution.submit(ticket, openings_blocked=False)

    assert exceeded.value.code == "position_cap"
    assert state.broker.writes == []
    assert not execution.reconciliation_required()
    assert state.journal.list_events()[-1].payload["reason"] == "position_cap"


def test_managed_eur_amount_limit_rechecks_higher_nominal_before_send(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    policy = AccountTradingPreferences(
        mode=TradingMode.MANUAL, limit_kind=ExposureLimitKind.AMOUNT,
        max_amount=Decimal("4000.50"),
    )
    execution = _managed_execution(state, policy)
    ticket = _scanner_ticket(execution)

    def raise_quote() -> None:
        state.clock.bid = BID + 1
        state.clock.offer = OFFER + 1

    state.broker.after_session_attestation = raise_quote
    with pytest.raises(ManualDemoNotSentError) as exceeded:
        execution.submit(ticket, openings_blocked=False)

    assert exceeded.value.code == "amount_cap"
    assert state.broker.writes == []


def test_managed_pending_entry_price_does_not_revalue_existing_exposure(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    _seed_managed_position(state)
    execution = _managed_execution(
        state, AccountTradingPreferences(
            mode=TradingMode.MANUAL, limit_kind=ExposureLimitKind.AMOUNT,
            max_amount=Decimal("8100.50"),
        ),
    )
    ticket = execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8200", "6", "12")

    execution.submit(ticket, openings_blocked=False)

    assert len(execution.working_orders()) == 1
    assert state.journal.list_events()[-1].payload["effect"] == "working_order"


def test_managed_exposure_read_crossing_quote_cancels_stale_notional(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = setup_execution
    execution = _managed_execution(
        state, AccountTradingPreferences(
            mode=TradingMode.MANUAL, limit_kind=ExposureLimitKind.AMOUNT,
            max_amount=Decimal("4000.50"),
        ),
    )
    ticket = _scanner_ticket(execution)
    positions = state.broker.positions

    def move_during_positions_read() -> tuple[DemoPosition, ...]:
        state.clock.bid = BID + 1
        state.clock.offer = OFFER + 1
        return positions()

    state.broker.after_session_attestation = lambda: monkeypatch.setattr(
        state.broker, "positions", move_during_positions_read
    )
    with pytest.raises(ManualDemoNotSentError) as refused:
        execution.submit(ticket, openings_blocked=False)

    assert refused.value.code == "quote_changed"
    assert state.broker.writes == []


@pytest.mark.parametrize(
    ("late_bid", "late_offer", "reason"),
    [
        (Decimal("8000"), Decimal("8003"), "spread_changed"),
        (Decimal("8005"), Decimal("8006"), "outside_entry"),
    ],
)
def test_managed_scanner_proposal_rechecks_entry_band_and_loss_at_send(
    setup_execution: ExecutionHarness, late_bid: Decimal, late_offer: Decimal, reason: str,
) -> None:
    state = setup_execution
    execution = _managed_execution(state, AccountTradingPreferences(mode=TradingMode.MANUAL))
    ticket = _scanner_ticket(execution)

    def change_prices() -> None:
        state.clock.bid = late_bid
        state.clock.offer = late_offer

    state.broker.after_session_attestation = change_prices
    with pytest.raises(ManualDemoNotSentError) as refused:
        execution.submit(ticket, openings_blocked=False)

    assert refused.value.code == reason
    assert state.broker.writes == []


def test_managed_scanner_same_reference_cannot_send_twice_across_service_instances(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    policy = AccountTradingPreferences(mode=TradingMode.MANUAL, max_positions=2)
    first = _managed_execution(state, policy)
    ticket = _scanner_ticket(first)
    first.submit(ticket, openings_blocked=False)

    second = _managed_execution(state, policy)
    same = _scanner_ticket(second)
    assert same.ticket_id == ticket.ticket_id
    with pytest.raises(ManualDemoNotSentError) as duplicate:
        second.submit(same, openings_blocked=False)

    assert duplicate.value.code == "pending"
    assert len(state.broker.writes) == 1
    assert [event.event_type for event in state.journal.list_events()] == [
        "ig_demo_started", "ig_demo_confirmed",
    ]


def test_managed_scanner_authorization_revoked_during_broker_attestation(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    authorized = True
    execution = _managed_execution(
        state, AccountTradingPreferences(mode=TradingMode.MANUAL),
        authorize=lambda _ticket: authorized,
    )
    ticket = _scanner_ticket(execution)

    def revoke_scanner_proposal() -> None:
        nonlocal authorized
        authorized = False

    state.broker.after_session_attestation = revoke_scanner_proposal
    with pytest.raises(ManualDemoNotSentError) as no_longer_authorized:
        execution.submit(ticket, openings_blocked=False)

    assert no_longer_authorized.value.code == "proposal_changed"
    assert state.broker.writes == []
    assert not execution.reconciliation_required()


def _decision_execution(
    state: ExecutionHarness, *, authorize=lambda _ticket: True, fee=Decimal(0),
) -> ManualDemoExecution:
    return ManualDemoExecution(
        cast(IGManualDemoAdapter, state.broker), ACCOUNT, state.journal, state.clock.quote,
        now=lambda: state.clock.now, sleep=lambda _delay: None,
        portfolio_preferences=AccountTradingPreferences(mode=TradingMode.MANUAL),
        scanner_authorized=authorize, opening_authorized=lambda: True, fee_per_side=fee,
    )


def _decision_ticket(
    execution: ManualDemoExecution, side: str = "BUY", *, minimum=Decimal(1),
    band=(BID, BID), revision="v2:1",
) -> ManualDemoTicket:
    sign = 1 if side == "BUY" else -1
    return execution.prepare_scanner_open(
        "TIGD" + "c" * 24, side, signal_id="scanner:trend:1",
        entry_band=band, stop_level=BID - sign * 5, target_level=BID + sign * 10,
        demo_revision=revision, minimum_net_ratio=minimum,
    )


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_decision_demo_bid_zone_and_correct_exit_side(
    setup_execution: ExecutionHarness, side: str,
) -> None:
    state = setup_execution
    execution = _decision_execution(state)
    ticket = _decision_ticket(execution, side)
    assert ticket.entry_band == (BID, BID)
    assert (ticket.entry_bid, ticket.entry_ask) == (BID, OFFER)
    assert ticket.quote_price == (OFFER if side == "BUY" else BID)
    assert ticket.stop_distance == 6 and ticket.limit_distance == 9
    assert ticket.estimated_loss_at_stop == Decimal("3")
    assert ticket.estimated_net_target_gain == Decimal("4.5")
    assert ticket.estimated_net_ratio == Decimal("1.5")
    assert ticket.estimated_loss == 4  # independent risk reserves, not deducted twice in P&L
    assert ticket.spread_reserve == ticket.slippage_reserve == Decimal("0.5")
    (position,) = execution.submit(ticket, openings_blocked=False)
    assert (position.stop_level, position.limit_level) == (
        (7995, 8010) if side == "BUY" else (8006, 7991)
    )
    assert len(state.broker.writes) == 1
    started = next(e for e in state.journal.list_events() if e.event_type == "ig_demo_started")
    assert started.payload["origin"] == "scanner_workspace_demo_v2"
    assert started.payload["demo_revision"] == "v2:1"
    assert Decimal(started.payload["net_ratio"]) == Decimal("1.5")
    assert not state.journal.has_confirmed_demo_scanner_open()


@pytest.mark.parametrize(
    ("minimum", "fee", "reason"),
    [(Decimal("1.51"), Decimal(0), "net_ratio"),
     (Decimal(1), Decimal("0.8"), "net_ratio"),
     (Decimal("0.9"), Decimal(0), "invalid_input")],
)
def test_decision_demo_only_net_gain_can_confirm(
    setup_execution: ExecutionHarness, minimum: Decimal, fee: Decimal, reason: str,
) -> None:
    state = setup_execution
    with pytest.raises(ManualDemoError) as err:
        _decision_ticket(_decision_execution(state, fee=fee), minimum=minimum)
    assert err.value.code == reason
    assert not state.broker.writes and not state.journal.list_events()


@pytest.mark.parametrize("stage", ["prepare", "prepared", "attestation"])
def test_decision_demo_alert_revokes_before_write(
    setup_execution: ExecutionHarness, stage: str,
) -> None:
    state = setup_execution
    revision = "v2:1"

    def revoke() -> None:
        nonlocal revision
        revision = "v2:2"

    execution = _decision_execution(state, authorize=lambda t: t.demo_revision == revision)
    if stage == "prepare":
        revoke()
        with pytest.raises(ManualDemoError) as err:
            _decision_ticket(execution)
        assert err.value.code == "proposal_changed"
        assert not state.journal.list_events() and not state.broker.writes
        return
    ticket = _decision_ticket(execution)
    if stage == "prepared":
        revoke()
    else:
        state.broker.after_session_attestation = revoke
    with pytest.raises(ManualDemoNotSentError) as err:
        execution.submit(ticket, openings_blocked=False)
    assert err.value.code == "proposal_changed"
    assert [row.event_type for row in state.journal.list_events()] == [
        "ig_demo_started", "ig_demo_cancelled",
    ]
    assert state.journal.list_events()[-1].payload["reason"] == "proposal_changed"
    assert not execution.reconciliation_required()
    with pytest.raises(ManualDemoNotSentError):
        _decision_execution(state).submit(ticket, openings_blocked=False)
    assert not state.broker.writes


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_decision_demo_last_economic_bound_can_revoke_despite_bid_in_zone(
    setup_execution: ExecutionHarness, side: str,
) -> None:
    state = setup_execution
    execution = _decision_execution(state)
    ticket = _decision_ticket(execution, side, band=(BID - 3, BID + 3))

    def move_inside_zone() -> None:
        delta = 2 if side == "BUY" else -2
        state.clock.bid += delta
        state.clock.offer += delta

    state.broker.after_session_attestation = move_inside_zone
    with pytest.raises(ManualDemoNotSentError) as err:
        execution.submit(ticket, openings_blocked=False)
    assert err.value.code == "net_ratio"
    assert not state.broker.writes and not execution.reconciliation_required()


def test_decision_demo_lost_confirmation_recovers_without_resubmitting(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    execution = _decision_execution(state)
    ticket = _decision_ticket(execution)
    state.broker.timeout_after_write = True
    with pytest.raises(ManualDemoError) as err:
        execution.submit(ticket, openings_blocked=False)
    assert err.value.code == "uncertain" and len(state.broker.writes) == 1
    recovered = state.reopen()
    assert recovered.reconciliation_required()
    assert recovered.reconcile()
    assert not recovered.reconciliation_required()
    assert not state.journal.has_confirmed_demo_scanner_open()
    assert len(state.broker.writes) == 1


def test_managed_scanner_preparation_uses_one_quote_for_entry_and_protections(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = setup_execution
    before = state.clock.quote()
    after = replace(before, bid=BID + 1, offer=OFFER + 1)
    quotes = iter((before, after))
    monkeypatch.setattr(state.clock, "quote", lambda: next(quotes))
    execution = _managed_execution(state, AccountTradingPreferences(mode=TradingMode.MANUAL))

    ticket = _scanner_ticket(execution)

    assert ticket.stop_distance is not None and ticket.limit_distance is not None
    assert ticket.quote_price is not None
    assert ticket.quote_price - ticket.stop_distance == Decimal("7995")
    assert ticket.quote_price + ticket.limit_distance == Decimal("8011")
    assert next(quotes) is after


@pytest.mark.parametrize(
    ("reference", "signal_id"), [("TIGL" + "0" * 24, "valid"), ("TIGD" + "0" * 24, " ")]
)
def test_managed_scanner_rejects_mismatched_environment_or_empty_signal(
    setup_execution: ExecutionHarness, reference: str, signal_id: str,
) -> None:
    state = setup_execution
    execution = _managed_execution(state, AccountTradingPreferences(mode=TradingMode.MANUAL))

    with pytest.raises(ManualDemoError) as refused:
        execution.prepare_scanner_open(
            reference, "BUY", signal_id=signal_id,
            entry_band=(Decimal("7998"), Decimal("8005")),
            stop_level=Decimal("7995"), target_level=Decimal("8011"),
        )

    assert refused.value.code == "invalid_input"
    assert not state.journal.list_events()


@pytest.mark.parametrize("with_other_order", [False, True])
def test_managed_pending_fast_fill_matches_broker_identity_among_existing_exposure(
    setup_execution: ExecutionHarness, with_other_order: bool,
) -> None:
    state = setup_execution
    _seed_managed_position(state)
    if with_other_order:
        _seed_managed_order(state)
    state.broker.fill_pending_immediately = True
    execution = _managed_execution(
        state, AccountTradingPreferences(mode=TradingMode.MANUAL, max_positions=3)
    )
    ticket = execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6", "12")

    positions = execution.submit(ticket, openings_blocked=False)

    assert len(positions) == 2
    opened = next(position for position in positions if position.deal_reference == ticket.ticket_id)
    assert opened.deal_id == "FILLED-1"
    assert state.journal.list_events()[-1].payload["effect"] == "position_opened"
    assert not execution.reconciliation_required()
    assert len(execution.working_orders()) == int(with_other_order)


@pytest.mark.parametrize(
    ("side", "entry_level", "existing_stop", "tightened_stop", "closing_side"),
    [
        ("BUY", OFFER, "7995", "7995.5", "SELL"),
        ("SELL", BID, "8006", "8005.5", "BUY"),
    ],
)
def test_demo_open_stop_and_close_lifecycle(
    setup_execution: ExecutionHarness,
    side: str,
    entry_level: Decimal,
    existing_stop: str,
    tightened_stop: str,
    closing_side: str,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    opened = execution.prepare_open(EPIC, side, str(SIZE), "6")

    assert broker.writes == []
    assert opened.direction == side
    assert opened.size == SIZE
    assert opened.quote_price == entry_level
    assert opened.estimated_loss == Decimal("4")
    assert opened.budget == Decimal("10")
    assert opened.limit_distance is None
    assert opened.estimated_target_gain is None

    execution.submit(opened, openings_blocked=False)
    (position,) = execution.positions()
    assert position.stop_level == Decimal(existing_stop)
    assert position.limit_level is None
    assert position.direction == side
    assert position.size == SIZE

    edited = execution.prepare_stop(position.deal_id, tightened_stop)
    execution.submit(edited, openings_blocked=True)
    assert execution.positions()[0].stop_level == Decimal(tightened_stop)

    closed = execution.prepare_close(position.deal_id)
    execution.submit(closed, openings_blocked=True)
    assert execution.positions() == ()
    assert not execution.reconciliation_required()
    assert broker.writes == [
        ("open", side, SIZE, Decimal("6"), None),
        ("stop", position.deal_id, Decimal(tightened_stop)),
        ("close", position.deal_id, closing_side, SIZE),
    ]
    assert len(state.journal.list_events()) >= 6


def test_live_requires_arming_at_preparation_and_immediately_before_write(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    armed = False
    broker, live = bind_live_execution(state, lambda: armed)
    with pytest.raises(ManualDemoError, match="live_openings_disarmed"):
        live.prepare_open(EPIC, "BUY", str(SIZE), "6")
    with pytest.raises(ManualDemoError, match="live_openings_disarmed"):
        live.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6")

    armed = True
    ticket = live.prepare_open(EPIC, "BUY", str(SIZE), "6")

    def disarm():
        nonlocal armed
        armed = False

    broker.after_session_attestation = disarm
    with pytest.raises(ManualDemoNotSentError, match="live_openings_disarmed"):
        live.submit(ticket, openings_blocked=False)
    assert broker.writes == []
    assert not live.reconciliation_required()
    assert [entry.event_type for entry in state.journal.list_events()] == [
        "ig_live_started", "ig_live_cancelled",
    ]

    armed = True
    broker.after_session_attestation = None
    ticket = live.prepare_open(EPIC, "BUY", str(SIZE), "6")
    (position,) = live.submit(ticket, openings_blocked=False)
    armed = False
    amendment = live.prepare_stop(position.deal_id, "7995.5")
    assert live.submit(amendment, openings_blocked=True)[0].stop_level == Decimal("7995.5")
    close = live.prepare_close(position.deal_id)
    assert live.submit(close, openings_blocked=True) == ()
    assert [write[0] for write in broker.writes] == ["open", "stop", "close"]


@pytest.mark.parametrize("change", ("stop_tightened", "limit_changed", "quantity", "position_gone"))
def test_live_late_position_change_cancels_the_confirmed_mutation_without_a_write(
    setup_execution: ExecutionHarness, change: str,
) -> None:
    state = setup_execution
    broker, live = bind_live_execution(state, lambda: True)
    ticket = live.prepare_open(EPIC, "BUY", str(SIZE), "12", "20")
    (position,) = live.submit(ticket, openings_blocked=False)
    closing = change in {"quantity", "position_gone"}
    if closing:
        confirmed = live.prepare_close(position.deal_id)
    else:
        confirmed = live.prepare_stop(position.deal_id, "7994")

    def update_after_attestation():
        if change == "position_gone":
            del broker.open_positions[position.deal_id]
        elif change == "quantity":
            broker.open_positions[position.deal_id] = replace(position, size=Decimal("0.25"))
        elif change == "limit_changed":
            broker.open_positions[position.deal_id] = replace(position, limit_level=Decimal("8030"))
        else:
            broker.open_positions[position.deal_id] = replace(position, stop_level=Decimal("7996"))

    broker.after_session_attestation = update_after_attestation
    with pytest.raises(ManualDemoNotSentError, match="changed"):
        live.submit(confirmed, openings_blocked=True)
    assert [write[0] for write in broker.writes] == ["open"]
    assert not live.reconciliation_required()
    terminal = state.journal.list_events()[-1]
    assert terminal.event_type == "ig_live_cancelled"
    assert terminal.payload["reason"] == "changed"


def test_live_close_position_read_error_during_final_attestation_is_not_sent(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = setup_execution
    broker, live = bind_live_execution(state, lambda: True)
    ticket = live.prepare_open(EPIC, "BUY", str(SIZE), "6")
    (position,) = live.submit(ticket, openings_blocked=False)
    close = live.prepare_close(position.deal_id)

    def unavailable():
        raise DemoProtocolError("simulated positions read failure before submission")

    broker.after_session_attestation = lambda: monkeypatch.setattr(broker, "positions", unavailable)
    with pytest.raises(ManualDemoNotSentError, match="exposure_unavailable"):
        live.submit(close, openings_blocked=True)
    assert [write[0] for write in broker.writes] == ["open"]
    assert not live.reconciliation_required()


@pytest.mark.parametrize("reason", ("DUPLICATE_ORDER_ERROR", "CONFLICTING_ORDER"))
def test_live_open_retains_reservation_until_the_original_reference_can_be_attested(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch, reason: str,
) -> None:
    state = setup_execution
    broker, live = bind_live_execution(state, lambda: True)
    ticket = live.prepare_open(EPIC, "BUY", str(SIZE), "6")
    confirmation = broker.confirmation

    def ambiguous(reference):
        return replace(confirmation(reference), deal_status="REJECTED", reason=reason)

    monkeypatch.setattr(broker, "confirmation", ambiguous)
    with pytest.raises(ManualDemoError, match="uncertain"):
        live.submit(ticket, openings_blocked=False)
    assert [entry.event_type for entry in state.journal.list_events()] == ["ig_live_started"]
    assert live.reconciliation_required()
    assert not live.reconcile()
    with pytest.raises(ManualDemoNotSentError, match="pending"):
        live.submit(ticket, openings_blocked=False)
    assert [write[0] for write in broker.writes] == ["open"]

    monkeypatch.setattr(broker, "confirmation", confirmation)
    assert live.reconcile()
    assert not live.reconciliation_required()
    assert [write[0] for write in broker.writes] == ["open"]
    assert state.journal.list_events()[-1].event_type == "ig_live_confirmed"


def test_live_and_legacy_demo_reservations_reconcile_independently_for_same_account_and_reference(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    references: dict[str, str] = {}
    demo = bind_execution(state.broker, state.journal, state.clock, references=references)
    live_broker, live = bind_live_execution(state, lambda: True, references=references)
    assert live_broker.account.account_id == state.broker.account.account_id
    demo_ticket = demo.prepare_open(EPIC, "BUY", str(SIZE), "6")
    live_ticket = live.prepare_open(EPIC, "SELL", str(SIZE), "6")
    assert demo_ticket.environment is IGEnvironment.DEMO
    assert live_ticket.environment is IGEnvironment.LIVE
    assert demo_ticket.ticket_id.startswith("TIGD") and live_ticket.ticket_id.startswith("TIGL")
    live_ticket = replace(live_ticket, ticket_id=demo_ticket.ticket_id)

    with pytest.raises(ManualDemoNotSentError, match="context_changed"):
        live.submit(demo_ticket, openings_blocked=False)
    with pytest.raises(ManualDemoNotSentError, match="context_changed"):
        demo.submit(live_ticket, openings_blocked=False)
    assert not state.journal.list_events()

    state.broker.confirmation_available = live_broker.confirmation_available = False
    with pytest.raises(ManualDemoError, match="uncertain"):
        demo.submit(demo_ticket, openings_blocked=False)
    assert not live.reconciliation_required()
    with pytest.raises(ManualDemoError, match="uncertain"):
        live.submit(live_ticket, openings_blocked=False)
    assert state.reopen().reconciliation_required()
    assert live.reconciliation_required()
    assert set(references) == {demo_ticket.ticket_id, f"live:{demo_ticket.ticket_id}"}

    live_broker.confirmation_available = True
    assert live.reconcile()
    assert state.reopen().reconciliation_required()
    assert set(references) == {demo_ticket.ticket_id}
    state.broker.confirmation_available = True
    assert state.reopen().reconcile()
    entries = state.journal.list_events()
    assert [entry.event_type for entry in entries] == [
        "ig_demo_started", "ig_live_started", "ig_live_confirmed", "ig_demo_confirmed",
    ]
    assert len({entry.event_id for entry in entries}) == 4
    assert {entry.correlation_id for entry in entries} == {demo_ticket.ticket_id}
    assert entries[0].account_ref != entries[1].account_ref
    assert [write[0] for write in live_broker.writes] == ["open"]
    assert [write[0] for write in state.broker.writes] == ["open"]


@pytest.mark.parametrize(
    ("side", "fill", "expected_limit", "tightened_stop"),
    [("BUY", "8000.75", "8010.85", "7995.5"), ("SELL", "8000.25", "7990.15", "8005.5")],
)
def test_limit_is_relative_to_actual_fill_and_preserved_on_stop_update(
    setup_execution: ExecutionHarness,
    side: str,
    fill: str,
    expected_limit: str,
    tightened_stop: str,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    broker.open_fill_level = Decimal(fill)
    ticket = execution.prepare_open(EPIC, side, str(SIZE), "6", "10,1")

    assert ticket.limit_distance == Decimal("10.1")
    assert ticket.estimated_loss == Decimal("4")
    assert ticket.estimated_target_gain == Decimal("5.05")
    assert broker.writes == []

    (position,) = execution.submit(ticket, openings_blocked=False)
    assert position.level == Decimal(fill)
    assert position.level != ticket.quote_price
    assert position.limit_level == Decimal(expected_limit)
    assert broker.writes == [("open", side, SIZE, Decimal("6"), Decimal("10.1"))]

    edit = execution.prepare_stop(position.deal_id, tightened_stop)
    (modified,) = execution.submit(edit, openings_blocked=True)
    assert modified.stop_level == Decimal(tightened_stop)
    assert modified.limit_level == Decimal(expected_limit)


@pytest.mark.parametrize(
    ("side", "shift", "filled", "stop", "limit"),
    [("BUY", 5, "8011", "8005", "8021"), ("SELL", -5, "7990", "7996", "7980")],
)
def test_market_opening_honors_confirmed_distances_as_quote_moves_with_same_spread(
    setup_execution: ExecutionHarness, side: str, shift: int, filled: str, stop: str, limit: str
) -> None:
    state = setup_execution
    execution, broker, clock = state.execution, state.broker, state.clock
    ticket = execution.prepare_open(EPIC, side, str(SIZE), "6", "10")
    clock.bid += shift
    clock.offer += shift

    def move_fresh_quote_after_attestation() -> None:
        clock.bid += shift
        clock.offer += shift
        broker.open_fill_level = clock.offer if side == "BUY" else clock.bid

    broker.after_session_attestation = move_fresh_quote_after_attestation
    (position,) = execution.submit(ticket, openings_blocked=False)

    assert broker.writes == [("open", side, SIZE, Decimal("6"), Decimal("10"))]
    assert position.level == Decimal(filled)
    assert position.stop_level == Decimal(stop)
    assert position.limit_level == Decimal(limit)
    assert state.journal.list_events()[-1].event_type == "ig_demo_confirmed"


def test_spread_widening_at_final_attestation_requires_new_confirmation(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    ticket = execution.prepare_open(EPIC, "BUY", str(SIZE), "6", "10")

    def widen_spread() -> None:
        state.clock.offer = OFFER + Decimal("2")

    broker.after_session_attestation = widen_spread
    with pytest.raises(ManualDemoNotSentError) as refused:
        execution.submit(ticket, openings_blocked=False)

    assert refused.value.code == "spread_changed"
    assert broker.writes == []
    assert not state.reopen().reconciliation_required()
    terminal = state.journal.list_events()[-1]
    assert terminal.event_type == "ig_demo_cancelled"
    assert terminal.payload["reason"] == "spread_changed"

    broker.after_session_attestation = None
    renewed = execution.prepare_open(EPIC, "BUY", str(SIZE), "6", "10")
    assert renewed.ticket_id != ticket.ticket_id
    assert renewed.estimated_loss == Decimal("5")
    assert ticket.estimated_loss == Decimal("4")
    (position,) = execution.submit(renewed, openings_blocked=False)
    assert position.direction is OrderDirection.BUY
    assert broker.writes == [("open", "BUY", SIZE, Decimal("6"), Decimal("10"))]


@pytest.mark.parametrize(
    ("size", "distance", "expected"),
    [
        ("0.5", "6", Decimal(3)),
        ("0,5", "10,1", Decimal("5.05")),
        ("0.5", "", None),
        ("0.5", "NaN", None),
        ("0.5", "0", None),
        ("0.1", "10", None),
        ("", "10", None),
    ],
)
def test_pilot_cfd_nominal_amount_uses_size_and_point_value(
    size: str, distance: str, expected: Decimal | None
) -> None:
    assert preview_pilot_cfd_amount(size, distance) == expected


@pytest.mark.parametrize("limit", ["NaN", "0", "-10", "3.99", "75.01", "6.001"])
def test_invalid_limit_distance_never_reaches_broker(
    setup_execution: ExecutionHarness, limit: str
) -> None:
    state = setup_execution

    with pytest.raises(ManualDemoError) as invalid:
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6", limit)

    assert invalid.value.code == "invalid_input"
    assert state.broker.writes == []
    assert state.journal.list_events() == ()


def test_limit_distance_is_checked_with_quote_after_final_account_attestation(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    broker.instrument = replace(
        broker.instrument, max_stop=DemoDistance(Decimal("0.1"), "PERCENTAGE")
    )
    ticket = execution.prepare_open(EPIC, "BUY", str(SIZE), "6", "8")

    def move_fresh_quote_after_attestation() -> None:
        state.clock.bid = BID - Decimal("0.5")
        state.clock.offer = OFFER - Decimal("0.5")

    broker.after_session_attestation = move_fresh_quote_after_attestation
    with pytest.raises(ManualDemoNotSentError) as invalid:
        execution.submit(ticket, openings_blocked=False)

    assert invalid.value.code == "dealing_rules_changed"
    assert broker.writes == []
    assert not state.reopen().reconciliation_required()
    terminal = state.journal.list_events()[-1]
    assert terminal.event_type == "ig_demo_cancelled"
    assert terminal.payload["reason"] == "dealing_rules_changed"


def test_short_limit_distance_cannot_imply_a_nonpositive_price(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    state.broker.instrument = replace(
        state.broker.instrument, max_stop=DemoDistance(Decimal("10000"), "POINTS")
    )

    with pytest.raises(ManualDemoError) as invalid:
        state.execution.prepare_open(EPIC, "SELL", str(SIZE), "6", str(BID))

    assert invalid.value.code == "invalid_input"
    assert state.broker.writes == []


@pytest.mark.parametrize(
    ("epic", "side", "size", "stop"),
    [
        ("DIFFERENT.EPIC", "BUY", "0.5", "6"),
        (EPIC, "BUY", "NaN", "6"),
        (EPIC, "BUY", "0.1", "6"),
        (EPIC, "BUY", "0.5", "Infinity"),
        (EPIC, "BUY", "0.5", "3"),
    ],
)
def test_open_rejects_ineligible_tickets_before_writing(
    setup_execution: ExecutionHarness, epic: str, side: str, size: str, stop: str
) -> None:
    state = setup_execution
    with pytest.raises(ManualDemoError):
        state.execution.prepare_open(epic, side, size, stop)

    assert state.broker.writes == []
    assert state.journal.list_events() == ()


def test_stale_market_observation_cannot_be_made_fresh_by_receipt_time(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    state.clock.observed_at = NOW - timedelta(minutes=5)

    with pytest.raises(ManualDemoError):
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert state.broker.writes == []


def test_fresh_stream_quote_cannot_override_reported_market_delay(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    state.broker.instrument = replace(state.broker.instrument, delay_minutes=15)

    with pytest.raises(ManualDemoError, match=r"manual_demo.error.market"):
        state.execution.prepare_open(EPIC, "BUY", "0.5", "6")


def test_submission_rechecks_stale_quote_and_cannot_reuse_old_preparation(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    state.clock.now = NOW + timedelta(minutes=5)

    with pytest.raises(ManualDemoError):
        state.execution.submit(ticket, openings_blocked=False)

    assert state.broker.writes == []


def test_quote_expiring_at_final_session_attestation_cancels_without_writing(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    ticket = execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    def expire_quote_after_attestation() -> None:
        state.clock.now = NOW + timedelta(seconds=31)

    broker.after_session_attestation = expire_quote_after_attestation
    with pytest.raises(ManualDemoError) as invalid:
        execution.submit(ticket, openings_blocked=False)

    assert invalid.value.code == "quote"
    assert broker.writes == []
    assert not state.reopen().reconciliation_required()
    assert [event.event_type for event in state.journal.list_events()] == [
        "ig_demo_started", "ig_demo_cancelled"
    ]

    broker.after_session_attestation = None
    state.clock.observed_at = state.clock.received_at = state.clock.now
    fresh_ticket = execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    assert fresh_ticket.ticket_id != ticket.ticket_id


def test_manual_opening_block_applies_at_submission(setup_execution: ExecutionHarness) -> None:
    state = setup_execution
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    with pytest.raises(ManualDemoError):
        state.execution.submit(ticket, openings_blocked=True)

    assert state.broker.writes == []


def test_account_changed_after_preparation_blocks_submission(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    state.broker.account = replace(state.broker.account, account_id="DIFFERENT-ACCOUNT")

    with pytest.raises(ManualDemoError):
        state.execution.submit(ticket, openings_blocked=False)

    assert state.broker.writes == []


def test_final_session_attestation_failure_is_journaled_without_broker_write(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    def fail_session_attestation() -> None:
        raise DemoPreflightError("synthetic attestation failure")

    state.broker.after_session_attestation = fail_session_attestation
    with pytest.raises(ManualDemoNotSentError) as refused:
        state.execution.submit(ticket, openings_blocked=False)

    assert refused.value.code == "session_attestation"
    assert state.broker.writes == []
    assert not state.reopen().reconciliation_required()
    terminal = state.journal.list_events()[-1]
    assert terminal.event_type == "ig_demo_cancelled"
    assert terminal.payload["reason"] == "session_attestation"


def test_working_order_blocks_opening_with_specific_reason(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    state.broker.external_working_order = True

    with pytest.raises(ManualDemoError) as blocked:
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert blocked.value.code == "working_order"
    assert state.broker.writes == []


@pytest.mark.parametrize("read", ["positions", "has_working_orders"])
def test_unreadable_exposure_has_distinct_reason(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    state = setup_execution

    def unreadable() -> None:
        raise DemoProtocolError("simulated exposure read failure")

    monkeypatch.setattr(state.broker, read, unreadable)
    with pytest.raises(ManualDemoError) as unable:
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert unable.value.code == "exposure_unavailable"
    assert state.broker.writes == []


def test_nonpilot_position_visible_but_blocks_opening_and_cannot_be_managed(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    position = DemoPosition(
        deal_id="OUTSIDE-PILOT",
        deal_reference="OUTSIDE-REF",
        epic="IX.D.DAX.IMF.IP",
        direction=OrderDirection.BUY,
        size=SIZE,
        currency="EUR",
        level=OFFER,
        stop_level=BID - Decimal(6),
        limit_level=None,
        controlled_risk=False,
        trailing=False,
        instrument_type="INDICES",
        contract_size=Decimal(1),
        market_status="TRADEABLE",
    )
    state.broker.open_positions[position.deal_id] = position

    assert state.execution.positions() == (position,)
    with pytest.raises(ManualDemoError) as opening:
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    with pytest.raises(ManualDemoError) as stop:
        state.execution.prepare_stop(position.deal_id, "7995")
    with pytest.raises(ManualDemoError) as close:
        state.execution.prepare_close(position.deal_id)

    assert opening.value.code == "open_position"
    assert stop.value.code == close.value.code == "position"
    assert state.broker.writes == []


def test_stockbroking_account_cannot_open_pilot_cfd(setup_execution: ExecutionHarness) -> None:
    state = setup_execution
    state.broker.account = replace(state.broker.account, account_type="PHYSICAL")

    with pytest.raises(ManualDemoError):
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert state.broker.writes == []


def test_eligible_sibling_does_not_block_selected_flat_account(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    other_broker, _ = state.second_account()

    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    (position,) = state.execution.submit(ticket, openings_blocked=False)

    assert position.deal_reference == ticket.ticket_id
    assert state.broker.writes == [("open", "BUY", SIZE, Decimal(6), None)]
    assert other_broker.writes == []


@pytest.mark.parametrize("acknowledged", [True, False], ids=["closed", "unresolved"])
def test_pilot_opening_keeps_other_account_blocked_after_restart(
    setup_execution: ExecutionHarness, acknowledged: bool
) -> None:
    state = setup_execution
    state.broker.timeout_after_write = not acknowledged
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    if acknowledged:
        (position,) = state.execution.submit(ticket, openings_blocked=False)
        close = state.execution.prepare_close(position.deal_id)
        assert state.execution.submit(close, openings_blocked=False) == ()
        next_ticket = state.reopen().prepare_open(EPIC, "BUY", str(SIZE), "6")
        assert next_ticket.account_ref == ticket.account_ref
    else:
        with pytest.raises(ManualDemoError) as unresolved:
            state.execution.submit(ticket, openings_blocked=False)
        assert unresolved.value.code == "uncertain"

    other_broker, other_execution = state.second_account()
    assert other_execution.positions() == ()
    with pytest.raises(ManualDemoError) as blocked:
        other_execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert blocked.value.code == "account_scope"
    assert other_broker.writes == []


@pytest.mark.parametrize("failure", ["working_order", "rejected"])
def test_unexecuted_first_opening_leaves_other_account_eligible(
    setup_execution: ExecutionHarness, failure: str
) -> None:
    state = setup_execution
    other_broker, other_execution = state.second_account()
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    state.broker.external_working_order = failure == "working_order"
    state.broker.reject_open = failure == "rejected"

    with pytest.raises(ManualDemoError) as initial_failure:
        state.execution.submit(ticket, openings_blocked=False)

    assert initial_failure.value.code == failure
    before_open = other_execution.prepare_open(EPIC, "SELL", str(SIZE), "6")
    (position,) = other_execution.submit(before_open, openings_blocked=False)
    assert position.direction is OrderDirection.SELL
    assert other_broker.writes == [("open", "SELL", SIZE, Decimal(6), None)]


@pytest.mark.parametrize(
    ("minimum", "maximum", "allowed", "rejected"),
    [
        (DemoDistance(Decimal("0.1"), "PERCENTAGE"), DemoDistance(Decimal(75), "POINTS"),
         "8.02", "8.01"),
        (DemoDistance(Decimal(4), "POINTS"), DemoDistance(Decimal("0.1"), "PERCENTAGE"),
         "8", "8.01"),
    ],
)
def test_percentage_stop_rules_use_offer_for_minimum_and_bid_for_maximum(
    setup_execution: ExecutionHarness,
    minimum: DemoDistance,
    maximum: DemoDistance,
    allowed: str,
    rejected: str,
) -> None:
    state = setup_execution
    state.clock.offer = Decimal("8011")
    state.broker.account = replace(state.broker.account, balance=1100.0, available=1100.0)
    state.broker.instrument = replace(
        state.broker.instrument, offer=state.clock.offer, min_stop=minimum, max_stop=maximum
    )

    assert state.execution.prepare_open(EPIC, "BUY", str(SIZE), allowed).stop_distance == Decimal(
        allowed
    )
    with pytest.raises(ManualDemoError) as invalid:
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), rejected)

    assert invalid.value.code == "invalid_input"
    assert state.broker.writes == []


@pytest.mark.parametrize(
    "ledger",
    [
        DemoDayLedger(Decimal("0"), True, False, 1),
        DemoDayLedger(Decimal("0"), False, True, 1),
    ],
)
def test_open_rejects_incomplete_daily_pnl_basis(
    setup_execution: ExecutionHarness, ledger: DemoDayLedger
) -> None:
    state = setup_execution
    state.broker.ledger = ledger

    with pytest.raises(ManualDemoError):
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert state.broker.writes == []


def test_daily_loss_limit_uses_start_of_day_equity(setup_execution: ExecutionHarness) -> None:
    state = setup_execution
    state.broker.account = replace(state.broker.account, balance=970.0)
    state.broker.ledger = DemoDayLedger(Decimal("-30"), False, False, 1)

    with pytest.raises(ManualDemoError):
        state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert state.broker.writes == []


def test_buying_power_when_account_gains_does_not_increase_risk_budget(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    state.broker.account = replace(state.broker.account, balance=1040.0)
    state.broker.ledger = DemoDayLedger(Decimal("40"), False, False, 1)

    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    assert ticket.budget == Decimal("10")


def test_stop_cannot_be_widened(setup_execution: ExecutionHarness) -> None:
    state = setup_execution
    opened = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    state.execution.submit(opened, openings_blocked=False)
    (position,) = state.execution.positions()

    with pytest.raises(ManualDemoError):
        state.execution.prepare_stop(position.deal_id, "7994")

    assert [write[0] for write in state.broker.writes] == ["open"]


def test_concurrent_prepared_openings_cannot_create_two_positions(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = setup_execution
    other_execution = state.reopen()
    first = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    rival = other_execution.prepare_open(EPIC, "SELL", str(SIZE), "6")
    ready_to_reserve = Barrier(2)
    first_confirmed = Event()
    reserve = JournalEventRepository.reserve_manual_demo_event
    append = JournalEventRepository.append

    def reserve_in_order(repository: JournalEventRepository, event: JournalEvent) -> bool:
        ready_to_reserve.wait(timeout=5)
        if event.correlation_id == rival.ticket_id:
            assert first_confirmed.wait(timeout=5)
        return reserve(repository, event)

    def notify_when_first_confirmed(
        repository: JournalEventRepository, event: JournalEvent
    ) -> None:
        append(repository, event)
        if event.correlation_id == first.ticket_id and event.event_type == "ig_demo_confirmed":
            first_confirmed.set()

    monkeypatch.setattr(JournalEventRepository, "reserve_manual_demo_event", reserve_in_order)
    monkeypatch.setattr(JournalEventRepository, "append", notify_when_first_confirmed)

    outcomes = []
    with ThreadPoolExecutor(max_workers=2) as workers:
        attempts = (
            workers.submit(state.execution.submit, first, openings_blocked=False),
            workers.submit(other_execution.submit, rival, openings_blocked=False),
        )
        for attempt in attempts:
            try:
                attempt.result(timeout=10)
            except ManualDemoError as exc:
                outcomes.append(exc.code)

    assert len(outcomes) == 1
    assert outcomes[0] in {"open_position", "pending"}
    assert [write[0] for write in state.broker.writes] == ["open"]
    assert len(state.execution.positions()) == 1


def test_concurrent_openings_on_two_accounts_reserve_one_pilot_account(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = setup_execution
    other_broker, other_execution = state.second_account()
    first = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    rival = other_execution.prepare_open(EPIC, "SELL", str(SIZE), "6")
    ready_to_reserve = Barrier(2)
    reserve = JournalEventRepository.reserve_manual_demo_event

    def reserve_concurrently(repository: JournalEventRepository, event: JournalEvent) -> bool:
        ready_to_reserve.wait(timeout=5)
        return reserve(repository, event)

    monkeypatch.setattr(JournalEventRepository, "reserve_manual_demo_event", reserve_concurrently)

    outcomes = []
    with ThreadPoolExecutor(max_workers=2) as workers:
        attempts = (
            workers.submit(state.execution.submit, first, openings_blocked=False),
            workers.submit(other_execution.submit, rival, openings_blocked=False),
        )
        for attempt in attempts:
            try:
                attempt.result(timeout=10)
            except ManualDemoError as exc:
                outcomes.append(exc.code)

    assert outcomes == ["account_scope"]
    assert len(state.broker.writes) + len(other_broker.writes) == 1
    assert len(state.execution.positions()) + len(other_execution.positions()) == 1


def test_explicit_rejection_releases_reservation_and_does_not_retry(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    state.broker.reject_open = True
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    with pytest.raises(ManualDemoError) as rejection:
        state.execution.submit(ticket, openings_blocked=False)

    assert rejection.value.code == "rejected"
    assert not state.reopen().reconciliation_required()
    assert state.execution.positions() == ()
    assert [write[0] for write in state.broker.writes] == ["open"]


@pytest.mark.parametrize("limit", ["", "10.5"], ids=["legacy-without-limit-key", "with-limit"])
def test_timed_out_open_is_durable_and_later_reconciles_without_resending(
    setup_execution: ExecutionHarness,
    monkeypatch: pytest.MonkeyPatch,
    limit: str,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    if limit == "":
        reserve = state.journal.reserve_manual_demo_event

        def reserve_legacy(event: JournalEvent) -> bool:
            payload = event.payload.copy()
            payload.pop("limit_distance", None)
            return reserve(replace(event, payload=payload))

        monkeypatch.setattr(state.journal, "reserve_manual_demo_event", reserve_legacy)

    ticket = execution.prepare_open(EPIC, "BUY", str(SIZE), "6", limit)
    broker.timeout_after_write = True
    broker.confirmation_available = False

    with pytest.raises(ManualDemoError) as timeout:
        execution.submit(ticket, openings_blocked=False)
    assert timeout.value.code == "uncertain"
    assert execution.reconciliation_required()
    (start_event,) = state.journal.list_events()
    if limit:
        assert start_event.payload["limit_distance"] == limit
    else:
        assert "limit_distance" not in start_event.payload

    restarted = state.reopen()
    assert restarted.reconciliation_required()
    assert not restarted.reconcile()
    with pytest.raises(ManualDemoError):
        restarted.prepare_open(EPIC, "BUY", str(SIZE), "6")
    assert [write[0] for write in broker.writes] == ["open"]

    broker.confirmation_available = True
    assert restarted.reconcile()
    assert not state.reopen().reconciliation_required()
    assert [write[0] for write in broker.writes] == ["open"]
    (position,) = restarted.positions()
    assert position.limit_level == (OFFER + Decimal(limit) if limit else None)


@pytest.mark.parametrize("source", ["confirmation", "position", "missing_position_limit"])
def test_open_with_conflicting_limit_stays_unresolved_until_both_views_match(
    setup_execution: ExecutionHarness,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    ticket = execution.prepare_open(EPIC, "BUY", str(SIZE), "6", "10.5")
    acknowledge = broker._acknowledge
    expected_limit = OFFER + Decimal("10.5")

    def conflicting_after_write(reference: str) -> str:
        confirmation = broker.confirmations[reference]
        assert confirmation.deal_id is not None
        if source == "confirmation":
            broker.confirmations[reference] = replace(
                confirmation, limit_level=expected_limit + Decimal(1)
            )
        else:
            position = broker.open_positions[confirmation.deal_id]
            wrong_limit = (
                None if source == "missing_position_limit" else expected_limit - Decimal(1)
            )
            broker.open_positions[confirmation.deal_id] = replace(position, limit_level=wrong_limit)
        return acknowledge(reference)

    monkeypatch.setattr(broker, "_acknowledge", conflicting_after_write)
    with pytest.raises(ManualDemoError) as uncertain:
        execution.submit(ticket, openings_blocked=False)

    assert uncertain.value.code == "uncertain"
    restarted = state.reopen()
    assert restarted.reconciliation_required()
    assert not restarted.reconcile()

    confirmation = broker.confirmations[ticket.ticket_id]
    broker.confirmations[ticket.ticket_id] = replace(confirmation, limit_level=expected_limit)
    (position,) = broker.positions()
    broker.open_positions[position.deal_id] = replace(position, limit_level=expected_limit)
    assert restarted.reconcile()
    assert not restarted.reconciliation_required()
    assert broker.writes == [("open", "BUY", SIZE, Decimal("6"), Decimal("10.5"))]


def test_omitted_confirmation_limit_is_proven_by_readback(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    confirmation = broker.confirmation
    monkeypatch.setattr(
        broker, "confirmation", lambda reference: replace(confirmation(reference), limit_level=None)
    )
    ticket = execution.prepare_open(EPIC, "BUY", str(SIZE), "6", "10.5")

    (position,) = execution.submit(ticket, openings_blocked=False)

    assert position.limit_level == OFFER + Decimal("10.5")
    assert not state.reopen().reconciliation_required()


def test_accepted_open_with_wrong_stop_is_not_marked_resolved(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    state.broker.open_stop_override = Decimal("7990")
    ticket = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")

    with pytest.raises(ManualDemoError) as uncertainty:
        state.execution.submit(ticket, openings_blocked=False)

    assert uncertainty.value.code == "uncertain"
    assert state.reopen().reconciliation_required()
    assert [write[0] for write in state.broker.writes] == ["open"]


def test_accepted_close_does_not_resolve_while_position_remains(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    opened = state.execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    state.execution.submit(opened, openings_blocked=False)
    (position,) = state.execution.positions()
    closing = state.execution.prepare_close(position.deal_id)
    state.broker.leave_position_on_close = True

    with pytest.raises(ManualDemoError) as uncertainty:
        state.execution.submit(closing, openings_blocked=True)

    assert uncertainty.value.code == "uncertain"
    assert state.reopen().reconciliation_required()
    assert [write[0] for write in state.broker.writes] == ["open", "close"]


@pytest.mark.parametrize(
    ("action", "reference", "activity_type", "activity_effect", "direction"),
    [
        ("stop", "STOP-REF", "EDIT_STOP_AND_LIMIT", "STOP_LIMIT_AMENDED", OrderDirection.BUY),
        ("close", "CLOSE-REF", "POSITION", "POSITION_CLOSED", OrderDirection.SELL),
    ],
)
def test_restart_recovers_ambiguous_mutation_from_exact_activity_and_position_state(
    setup_execution: ExecutionHarness,
    action: str,
    reference: str,
    activity_type: str,
    activity_effect: str,
    direction: OrderDirection,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    opened = execution.prepare_open(EPIC, "BUY", str(SIZE), "6")
    (position,) = execution.submit(opened, openings_blocked=False)
    ticket = (
        execution.prepare_stop(position.deal_id, "7995.5")
        if action == "stop" else execution.prepare_close(position.deal_id)
    )
    broker.timeout_after_write = True

    with pytest.raises(ManualDemoError) as timeout:
        execution.submit(ticket, openings_blocked=True)
    assert timeout.value.code == "uncertain"

    restarted = state.reopen()
    assert restarted.reconciliation_required()
    state.clock.now = NOW + timedelta(seconds=2)
    exact = DemoActivity(
        deal_reference=reference,
        epic=EPIC,
        currency="EUR",
        activity_type=activity_type,
        status="ACCEPTED",
        channel="PUBLIC_WEB_API",
        direction=direction,
        size=SIZE,
        stop_level=ticket.stop_level,
        affected_deals=((position.deal_id, activity_effect),),
        occurred_at_utc=NOW + timedelta(seconds=1),
    )
    broker.activities = (replace(exact, channel="WEB"),)
    assert not restarted.reconcile()
    assert restarted.reconciliation_required()
    broker.activities = (exact, replace(exact, deal_reference="ANOTHER-REF"))
    assert not restarted.reconcile()

    broker.activities = (exact,)
    assert restarted.reconcile()
    assert not state.reopen().reconciliation_required()
    assert [write[0] for write in broker.writes] == ["open", action]


@pytest.mark.parametrize(
    ("side", "order_type", "level"),
    [
        ("BUY", "LIMIT", "7980"),
        ("BUY", "STOP", "8010"),
        ("SELL", "LIMIT", "8010"),
        ("SELL", "STOP", "7980"),
    ],
)
@pytest.mark.parametrize("environment", list(IGEnvironment))
def test_native_working_order_lifecycle_uses_protection_and_broker_state(
    setup_execution: ExecutionHarness, side: str, order_type: str, level: str,
    environment: IGEnvironment,
) -> None:
    state = setup_execution
    armed = True
    execution, broker = state.execution, state.broker
    if environment is IGEnvironment.LIVE:
        broker, execution = bind_live_execution(state, lambda: armed)
    expiry = NOW + timedelta(hours=5)
    ticket = execution.prepare_pending(EPIC, side, str(SIZE), order_type, level, "8", "16", expiry)
    assert ticket.action == DemoAction.PENDING_CREATE
    assert ticket.estimated_loss == Decimal("5")
    assert ticket.estimated_target_gain == Decimal("8")
    assert not broker.writes
    assert execution.submit(ticket, openings_blocked=False) == ()
    (order,) = execution.working_orders()
    assert order.good_till_date_utc == expiry
    assert order.stop_distance == 8 and order.limit_distance == 16
    assert state.journal.list_events()[-1].payload["effect"] == "working_order"
    with pytest.raises(ManualDemoError, match="working_order"):
        execution.prepare_open(EPIC, side, str(SIZE), "8")

    next_level = str(Decimal(level) + 1)
    edit = execution.prepare_pending_edit(order.deal_id, next_level, "7")
    assert edit.working_order == order and edit.limit_distance == 16
    with pytest.raises(ManualDemoNotSentError, match="blocked"):
        execution.submit(edit, openings_blocked=True)
    assert execution.submit(edit, openings_blocked=False) == ()
    (changed,) = execution.working_orders()
    assert changed.level == Decimal(next_level) and changed.stop_distance == 7
    assert changed.good_till_date_utc == expiry
    assert changed.order_type == order_type and changed.limit_distance == 16

    armed = False
    broker.instrument = replace(broker.instrument, status="CLOSED")
    delete = execution.prepare_pending_cancel(changed.deal_id)
    assert execution.submit(delete, openings_blocked=True) == ()
    assert execution.working_orders() == ()
    assert state.journal.list_events()[-1].payload["effect"] == "working_order_deleted"
    assert [write[0] for write in broker.writes] == [
        "pending_create", "pending_edit", "pending_cancel",
    ]
    assert order.deal_id not in str([row.payload for row in state.journal.list_events()])


@pytest.mark.parametrize(
    ("side", "order_type", "level"),
    [
        ("BUY", "LIMIT", "8001"),
        ("BUY", "STOP", "8000"),
        ("SELL", "LIMIT", "8000"),
        ("SELL", "STOP", "8001"),
    ],
)
def test_working_trigger_requires_the_correct_bid_ask_side(
    setup_execution: ExecutionHarness, side: str, order_type: str, level: str,
) -> None:
    with pytest.raises(ManualDemoError, match="trigger_level"):
        setup_execution.execution.prepare_pending(EPIC, side, str(SIZE), order_type, level, "6")
    assert not setup_execution.broker.writes


def test_pending_trigger_crossed_after_session_attestation_is_not_submitted(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    ticket = state.execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6")

    def cross_trigger() -> None:
        state.clock.bid = Decimal("8010")
        state.clock.offer = Decimal("8011")

    state.broker.after_session_attestation = cross_trigger
    with pytest.raises(ManualDemoNotSentError, match="trigger_level"):
        state.execution.submit(ticket, openings_blocked=False)
    assert not state.broker.writes
    assert not state.reopen().reconciliation_required()
    assert state.journal.list_events()[-1].event_type == "ig_demo_cancelled"


def test_pending_edit_never_expands_a_stop_and_cancel_checks_same_remote_order(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    ticket = state.execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6")
    state.execution.submit(ticket, openings_blocked=False)
    (order,) = state.execution.working_orders()
    with pytest.raises(ManualDemoError, match="working_order_risk"):
        state.execution.prepare_pending_edit(order.deal_id, "8015", "7")

    deletion = state.execution.prepare_pending_cancel(order.deal_id)

    def order_changed_remotely() -> None:
        state.broker.pending_orders[order.deal_id] = replace(order, level=Decimal("8011"))

    state.broker.after_session_attestation = order_changed_remotely
    with pytest.raises(ManualDemoNotSentError, match="working_order_changed"):
        state.execution.submit(deletion, openings_blocked=True)
    assert [write[0] for write in state.broker.writes] == ["pending_create"]
    assert not state.reopen().reconciliation_required()


def test_pending_expiration_and_protections_are_validated_at_exact_entry(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    with pytest.raises(ManualDemoError, match="working_order_expiry"):
        state.execution.prepare_pending(
            EPIC, "BUY", str(SIZE), "STOP", "8010", "6", good_till_date_utc=NOW,
        )
    with pytest.raises(ManualDemoError, match="invalid_input"):
        state.execution.prepare_pending(EPIC, "BUY", str(SIZE), "LIMIT", "6", "6")
    state.broker.instrument = replace(
        state.broker.instrument, min_stop=DemoDistance(Decimal("0.1"), "PERCENTAGE"),
    )
    with pytest.raises(ManualDemoError, match="invalid_input"):
        state.execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8100", "8")
    assert not state.broker.writes


def test_lost_pending_create_ack_binds_scope_but_reconciles_without_resending(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    broker = state.broker
    ticket = state.execution.prepare_pending(EPIC, "SELL", str(SIZE), "STOP", "7980", "6")
    broker.timeout_after_write = True
    with pytest.raises(ManualDemoError, match="uncertain"):
        state.execution.submit(ticket, openings_blocked=False)
    _, other_account = state.second_account()
    with pytest.raises(ManualDemoError, match="account_scope"):
        other_account.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6")
    restarted = state.reopen()
    assert restarted.reconciliation_required()
    assert restarted.reconcile()
    assert not restarted.reconciliation_required()
    assert [write[0] for write in broker.writes] == ["pending_create"]


def test_pending_create_requires_exact_listed_protection_to_reconcile(
    setup_execution: ExecutionHarness,
) -> None:
    state = setup_execution
    broker = state.broker
    ticket = state.execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6", "12")
    broker.timeout_after_write = True
    with pytest.raises(ManualDemoError, match="uncertain"):
        state.execution.submit(ticket, openings_blocked=False)
    (order,) = broker.working_orders()
    broker.pending_orders[order.deal_id] = replace(order, stop_distance=Decimal("7"))
    assert not state.reopen().reconcile()
    assert state.reopen().reconciliation_required()
    broker.pending_orders[order.deal_id] = order
    assert state.reopen().reconcile()
    assert [write[0] for write in broker.writes] == ["pending_create"]


@pytest.mark.parametrize("operation", ["edit", "cancel"])
def test_pending_edit_or_cancel_recovers_only_unique_exact_activity_after_restart(
    setup_execution: ExecutionHarness, operation: str,
) -> None:
    state = setup_execution
    broker = state.broker
    ticket = state.execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6", "12")
    state.execution.submit(ticket, openings_blocked=False)
    (order,) = state.execution.working_orders()
    pending = (
        state.execution.prepare_pending_edit(order.deal_id, "8015", "6")
        if operation == "edit" else state.execution.prepare_pending_cancel(order.deal_id)
    )
    broker.timeout_after_write = True
    with pytest.raises(ManualDemoError, match="uncertain"):
        state.execution.submit(pending, openings_blocked=False)
    exact = broker.activities[-1]
    state.clock.now = NOW + timedelta(seconds=2)
    broker.activities = (replace(exact, affected_deals=(("OTHER-ID", "STOP_ORDER_DELETED"),)),)
    assert not state.reopen().reconcile()
    broker.activities = (exact, replace(exact, deal_reference="ANOTHER-REF"))
    assert not state.reopen().reconcile()
    broker.activities = (exact,)
    assert state.reopen().reconcile()
    assert not state.reopen().reconciliation_required()
    assert [write[0] for write in broker.writes] == ["pending_create", f"pending_{operation}"]


@pytest.mark.parametrize("effect", ["rejection", "immediate_fill"])
def test_pending_acceptance_can_distinguish_rejection_and_attested_fast_fill(
    setup_execution: ExecutionHarness, effect: str,
) -> None:
    state = setup_execution
    broker = state.broker
    broker.reject_open = effect == "rejection"
    broker.fill_pending_immediately = effect == "immediate_fill"
    ticket = state.execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6", "12")
    if broker.reject_open:
        with pytest.raises(ManualDemoError, match="rejected"):
            state.execution.submit(ticket, openings_blocked=False)
        assert state.journal.list_events()[-1].event_type == "ig_demo_rejected"
        assert not broker.positions()
    else:
        (position,) = state.execution.submit(ticket, openings_blocked=False)
        assert position.deal_reference == ticket.ticket_id
        assert state.journal.list_events()[-1].payload["effect"] == "position_opened"
    assert not state.reopen().reconciliation_required()
    assert not state.execution.working_orders()
    assert [write[0] for write in broker.writes] == ["pending_create"]


def test_filled_order_after_amendment_stays_uncertain_without_attested_identity(
    setup_execution: ExecutionHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = setup_execution
    execution, broker = state.execution, state.broker
    ticket = execution.prepare_pending(EPIC, "BUY", str(SIZE), "STOP", "8010", "6", "12")
    execution.submit(ticket, openings_blocked=False)
    (order,) = execution.working_orders()
    edit = execution.prepare_pending_edit(order.deal_id, "8012", "6")
    update = broker.update_working_order

    def update_and_trigger(*args, **kwargs) -> str:
        reference = update(*args, **kwargs)
        changed = broker.pending_orders.pop(order.deal_id)
        broker.open_positions["FILLEDAFTEREDIT"] = DemoPosition(
            deal_id="FILLEDAFTEREDIT", deal_reference="FILL-REFERENCE", epic=EPIC,
            direction=changed.direction, size=changed.size, currency="EUR",
            level=changed.level, stop_level=Decimal("8006"), limit_level=Decimal("8024"),
            controlled_risk=False, trailing=False, instrument_type="INDICES",
            contract_size=Decimal(1), market_status="TRADEABLE",
        )
        return reference

    monkeypatch.setattr(broker, "update_working_order", update_and_trigger)
    with pytest.raises(ManualDemoError, match="uncertain"):
        execution.submit(edit, openings_blocked=False)
    assert not broker.working_orders() and broker.positions()
    assert state.journal.list_events()[-1].event_type == "ig_demo_started"
    assert state.reopen().reconciliation_required()
    assert [write[0] for write in broker.writes] == ["pending_create", "pending_edit"]
