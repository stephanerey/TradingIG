"""Qt boundary for explicitly confirmed operations on the current IG account."""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import uuid4

from PyQt5 import QtCore

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_CURRENCY,
    PILOT_EPIC,
    DemoActivity,
    DemoPosition,
    DemoScopeError,
    DemoWorkingOrder,
    VerifiedCfdContract,
    matches_cfd_working_order,
)
from trading_ig_assistant.adapters.ig_rest import IG_DEMO_BASE_URL, IG_LIVE_BASE_URL
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.order_ticket import verified_terms
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.services.cfd_fx import CfdFxRate
from trading_ig_assistant.services.manual_demo_execution import (
    DemoAction,
    DemoQuote,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoNotSentError,
    ManualDemoTicket,
    is_pilot_position,
    is_pilot_working_order,
    matches_cfd_position,
)

if TYPE_CHECKING:
    from trading_ig_assistant.v2.risk import Ticket


@dataclass(frozen=True)
class ManualDemoPositionRow:
    """Redacted, scope-bound position row."""

    position_id: str
    epic: str
    direction: str
    size: Decimal | str
    entry_level: Decimal | str
    stop_level: Decimal | str | None
    currency: str
    manageable: bool = True
    stop_editable: bool = True
    limit_level: Decimal | str | None = None


@dataclass(frozen=True)
class ManualDemoConfirmation:
    ticket_id: str
    action: str
    account_ref: str
    epic: str
    direction: str
    size: Decimal | None
    quote_price: Decimal | None
    stop_distance: Decimal | None
    previous_stop_level: Decimal | None
    stop_level: Decimal | None
    estimated_loss: Decimal | None
    budget: Decimal | None
    limit_distance: Decimal | None = None
    estimated_target_gain: Decimal | None = None
    order_type: str | None = None
    entry_level: Decimal | None = None
    good_till_date_utc: datetime | None = None
    previous_entry_level: Decimal | None = None
    environment: IGEnvironment = IGEnvironment.DEMO
    account_label: str | None = None
    currency: str = PILOT_CURRENCY
    contract: VerifiedCfdContract | None = None
    fx_rate: CfdFxRate | None = None
    estimated_loss_at_stop: Decimal | None = None
    estimated_net_target_gain: Decimal | None = None
    economics: Ticket | None = None


@dataclass(frozen=True)
class ManualDemoWorkingOrderRow:
    order_id: str
    epic: str
    direction: str
    size: Decimal
    currency: str
    order_type: str
    entry_level: Decimal
    stop_distance: Decimal | None
    limit_distance: Decimal | None
    time_in_force: str
    good_till_date_utc: datetime | None
    manageable: bool


@dataclass(frozen=True)
class ManualDemoWorkingOrdersSnapshot:
    rows: tuple[ManualDemoWorkingOrderRow, ...]
    checked_at_utc: datetime | None
    unavailable: bool = False


@dataclass(frozen=True)
class ManualDemoSubmissionStatus:
    status_key: str
    reason_key: str | None = None


@dataclass(frozen=True)
class ManualDemoHistoryRow:
    timestamp_utc: datetime
    kind: str
    market: str
    direction: str | None
    size: Decimal | None
    level: Decimal | None
    currency: str | None
    status: str


@dataclass(frozen=True)
class ManualDemoHistorySnapshot:
    rows: tuple[ManualDemoHistoryRow, ...]
    checked_at_utc: datetime | None
    truncated: bool = False
    unavailable: bool = False


@dataclass(frozen=True)
class _Scope:
    token: str
    generation_id: int
    connection: ActiveIGConnection = field(repr=False)
    account_id: str = field(repr=False)
    workspace_preferences: AccountTradingPreferences | None = None
    currency: str = PILOT_CURRENCY


@dataclass(frozen=True)
class _Outcome:
    status_key: str
    reconciliation_required: bool = True
    positions: tuple[DemoPosition, ...] | None = None
    ticket: ManualDemoTicket | None = None
    submission_status: ManualDemoSubmissionStatus | None = None
    history: ManualDemoHistorySnapshot | None = None
    working_orders: tuple[DemoWorkingOrder, ...] | None = None
    working_orders_unavailable: bool = False
    economics: Ticket | None = None


_ERROR_CODES = frozenset({
    "context_changed", "busy", "pending", "uncertain", "rejected", "invalid_input",
    "account", "market", "quote", "open_position", "working_order", "account_scope",
    "exposure_unavailable", "ledger", "risk", "changed",
    "spread_changed", "dealing_rules_changed", "session_attestation",
    "blocked", "expired", "position", "unavailable",
    "working_orders_unavailable", "working_order_changed", "trigger_level",
    "working_order_expiry", "working_order_risk",
    "live_disabled", "live_openings_disarmed",
    "position_cap", "amount_cap", "exposure_unresolved",
    "product_unsupported", "cfd_currency", "cfd_price_unit", "costs_unavailable",
    "fx_unavailable", "fx_changed",
})
_SUBMISSION_ACTIONS = frozenset({"submit", "submit_pending"})
_WorkspacePreferencesReader = Callable[[IGEnvironment, str], AccountTradingPreferences]
_ExecutionOperation = Callable[
    [ManualDemoExecution],
    ManualDemoTicket | tuple[DemoPosition, ...] | tuple[DemoWorkingOrder, ...]
    | ManualDemoHistorySnapshot | None,
]


class _DemoWorker(QtCore.QThread):
    def __init__(
        self, scope: _Scope, perform: Callable[[], _Outcome], parent: QtCore.QObject,
        *, action: str,
    ) -> None:
        super().__init__(parent)
        self.scope = scope
        self.action = action
        self.perform = perform
        self.outcome = _Outcome("manual_demo.error.unavailable")
        if action in _SUBMISSION_ACTIONS:
            self.outcome = _Outcome(
                "", submission_status=ManualDemoSubmissionStatus("manual_demo.error.uncertain"),
                working_orders_unavailable=action == "submit_pending",
            )
        elif action == "working_orders":
            self.outcome = _Outcome(
                "manual_demo.error.working_orders_unavailable", working_orders_unavailable=True,
            )

    def run(self) -> None:
        try:
            self.outcome = self.perform()
        except Exception:
            # Keep raw connector and persistence errors out of UI feedback and logs.
            return


class ManualDemoController(QtCore.QObject):
    context_changed = QtCore.pyqtSignal(object)
    environment_changed = QtCore.pyqtSignal(object)
    candidates_changed = QtCore.pyqtSignal(object)
    positions_changed = QtCore.pyqtSignal(object)
    positions_checked_at_changed = QtCore.pyqtSignal(object)
    history_changed = QtCore.pyqtSignal(object)
    working_orders_changed = QtCore.pyqtSignal(object)
    busy_changed = QtCore.pyqtSignal(bool)
    openings_blocked_changed = QtCore.pyqtSignal(bool)
    reconciliation_required_changed = QtCore.pyqtSignal(bool)
    status_changed = QtCore.pyqtSignal(str)
    submission_status_changed = QtCore.pyqtSignal(object)
    confirmation_ready = QtCore.pyqtSignal(object)
    ready_to_close = QtCore.pyqtSignal()

    def __init__(
        self,
        runtime: TradingRuntime,
        journal: JournalEventRepository,
        *,
        workspace_preferences: _WorkspacePreferencesReader | None = None,
        cfd_fee_reader: Callable[[], Decimal | None] | None = None,
        workspace_paused: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._journal = journal
        self._workspace_preferences = workspace_preferences
        self._cfd_fee_reader = cfd_fee_reader or (lambda: None)
        self._workspace_paused = workspace_paused or (lambda: False)
        self._worker: _DemoWorker | None = None
        self._scope: _Scope | None = None
        self._connection_busy = False
        self._closing = False
        self._catalogue: CatalogueVM | None = None
        self._positions: dict[str, DemoPosition] = {}
        self._positions_checked_at: datetime | None = None
        self._history: ManualDemoHistorySnapshot | None = None
        self._orders: dict[str, DemoWorkingOrder] = {}
        self._working_orders: ManualDemoWorkingOrdersSnapshot | None = None
        self._pending: ManualDemoTicket | None = None
        self._references: dict[str, str] = {}
        self._openings_blocked = True
        self._reconciliation_required = True
        self._status_key = "manual_demo.unavailable"
        self._submission_status: ManualDemoSubmissionStatus | None = None

    @property
    def busy(self) -> bool:
        return self._worker is not None

    @property
    def workspace_managed(self) -> bool:
        return self._workspace_preferences is not None

    @property
    def environment(self) -> IGEnvironment:
        return self._scope.connection.environment if self._scope else IGEnvironment.DEMO

    def publish_current(self) -> None:
        self.context_changed.emit(self._scope.token if self._scope else None)
        self.environment_changed.emit(self.environment)
        self.candidates_changed.emit(self._candidates())
        self.positions_changed.emit(self._rows())
        self.positions_checked_at_changed.emit(self._positions_checked_at)
        self.history_changed.emit(self._history)
        self.working_orders_changed.emit(self._working_orders)
        self.busy_changed.emit(self.busy)
        self.openings_blocked_changed.emit(self._are_openings_blocked())
        self.reconciliation_required_changed.emit(self._reconciliation_required)
        self.status_changed.emit(self._status_key)
        self.submission_status_changed.emit(self._submission_status)

    def set_catalogue(self, snapshot: CatalogueVM) -> None:
        self._catalogue = snapshot
        self.candidates_changed.emit(self._candidates())

    @QtCore.pyqtSlot(bool)
    def set_connection_busy(self, busy: bool) -> None:
        self._connection_busy = busy
        self.sync_context()

    def sync_context(self) -> None:
        connection = self._runtime.active_ig_connection
        generation_id = self._runtime.generation_id
        account_id = (
            _eligible_account(
                connection,
                manual_live_enabled=getattr(self._runtime, "manual_live_enabled", False),
                workspace=self.workspace_managed,
            )
            if not self._connection_busy and connection is not None
            else None
        )
        preferences = None
        if self.workspace_managed and connection is not None and account_id is not None:
            preferences = self._manual_preferences(connection.environment, account_id)
            if preferences is None:
                account_id = None
        currency = next((
            item.currency for item in connection.accounts if item.account_id == account_id
        ), None) if connection is not None and account_id else None
        current = self._scope
        if account_id is None or not currency:
            if current is None:
                return
            self._scope = None
        elif (
            current is not None
            and current.connection is connection
            and current.account_id == account_id and current.currency == currency
            and current.generation_id == generation_id
            and current.workspace_preferences == preferences
        ):
            return
        else:
            assert connection is not None
            self._scope = _Scope(
                uuid4().hex, generation_id, connection, account_id, preferences, currency,
            )
        self._positions.clear()
        self._positions_checked_at = None
        self._history = None
        self._orders.clear()
        self._working_orders = None
        self._pending = None
        self._openings_blocked = True
        self._reconciliation_required = True
        self._status_key = "manual_demo.ready" if self._scope else "manual_demo.unavailable"
        self._submission_status = None
        self.publish_current()

    @QtCore.pyqtSlot(bool)
    def set_openings_blocked(self, blocked: bool) -> None:
        self.sync_context()
        if self.workspace_managed:
            return
        self._openings_blocked = (
            blocked or self._scope is None or self.busy or self._reconciliation_required
        )
        if self._openings_blocked and self._pending and self._pending.action in {
            DemoAction.OPEN, DemoAction.PENDING_CREATE, DemoAction.PENDING_EDIT,
        }:
            self._pending = None
        self.openings_blocked_changed.emit(self._openings_blocked)

    def _are_openings_blocked(self) -> bool:
        if self.workspace_managed:
            return self._scope is None or self._reconciliation_required
        return self._openings_blocked

    def _manual_preferences(
        self, environment: IGEnvironment, account_id: str
    ) -> AccountTradingPreferences | None:
        if self._workspace_preferences is None:
            return None
        preferences = self._workspace_preferences(environment, account_id)
        return (
            preferences if isinstance(preferences, AccountTradingPreferences)
            and preferences.mode in (TradingMode.MANUAL, TradingMode.AUTOMATIC)
            and not self._workspace_paused() else None
        )

    @QtCore.pyqtSlot()
    def refresh(self) -> None:
        self._start("refresh", lambda execution: execution.positions())

    @QtCore.pyqtSlot()
    def refresh_if_unchecked(self) -> None:
        if self._positions_checked_at is None and self._pending is None:
            self.refresh()

    @QtCore.pyqtSlot()
    def refresh_history(self) -> None:
        if self._pending is None:
            self._start("history", _read_history)

    @QtCore.pyqtSlot()
    def refresh_history_if_unchecked(self) -> None:
        if self._history is None:
            self.refresh_history()

    @QtCore.pyqtSlot()
    def refresh_working_orders(self) -> None:
        if self._pending is None:
            self._start("working_orders", lambda execution: execution.working_orders())

    def refresh_working_orders_if_unchecked(self) -> None:
        if self._working_orders is None:
            self.refresh_working_orders()

    @QtCore.pyqtSlot()
    def reconcile(self) -> None:
        def verify(execution: ManualDemoExecution) -> tuple[DemoPosition, ...]:
            execution.reconcile()
            return execution.positions()

        self._start("reconcile", verify)

    @property
    def account_currency(self) -> str | None:
        scope = getattr(self, "_scope", None)
        return scope.currency if scope is not None else None

    def contract_quote(self, terms: VerifiedCfdContract, generation: int) -> DemoQuote | None:
        scope = self._scope
        if not scope or scope.generation_id != generation:
            return None
        return self._runtime.read_manual_cfd_quote(
            generation, scope.connection, terms.epic, terms.currency,
        )

    def conversion_quote(self, terms: VerifiedCfdContract, generation: int) -> DemoQuote | None:
        scope = self._scope
        if not scope or scope.generation_id != generation or scope.currency == terms.currency:
            return None
        return self._runtime.read_cfd_fx_quote(
            generation, scope.connection, scope.currency, terms.currency,
        )

    def _catalogue_terms(self, epic: str) -> VerifiedCfdContract | None:
        scope, snapshot = self._scope, self._catalogue
        if not scope or not snapshot or snapshot.generation_id != scope.generation_id:
            return None
        rows = [row for row in snapshot.rows if row.epic == epic]
        return verified_terms(rows[0]) if len(rows) == 1 else None

    def _prepare_entry(self, epic: str, operation: _ExecutionOperation) -> None:
        self.sync_context()
        if self._are_openings_blocked():
            self._set_status("manual_demo.error.blocked")
            return
        terms = self._catalogue_terms(epic) if self.workspace_managed else None
        if terms is None:
            # The original fixed-size contract is independently checked by its adapter.
            if epic != PILOT_EPIC or self.account_currency != PILOT_CURRENCY:
                self._set_status("manual_demo.error.product_unsupported")
                return
            self._start("prepare", operation)
            return
        self._start("prepare", operation, epic=epic, expected=terms)

    @QtCore.pyqtSlot(str, str, str, str, str)
    def prepare_open(
        self, epic: str, direction: str, size: str, stop_distance: str, limit_distance: str = ""
    ) -> None:
        self._prepare_entry(epic, lambda execution: execution.prepare_open(
            epic, direction, size, stop_distance, limit_distance=limit_distance
        ))

    def _manageable(self, item: DemoPosition | DemoWorkingOrder) -> bool:
        if isinstance(item, DemoPosition):
            if is_pilot_position(item):
                return True
        elif is_pilot_working_order(item):
            return True
        if not self.workspace_managed:
            return False
        # The service qualifies the EPIC again even for positions outside the current list.
        terms = self._catalogue_terms(item.epic)
        if isinstance(item, DemoWorkingOrder):
            if terms is not None:
                return matches_cfd_working_order(item, terms)
            return (
                not item.guaranteed_stop and not item.dma and item.order_type in {"LIMIT", "STOP"}
            )
        return terms is None or matches_cfd_position(item, terms)

    def _prepare_management(
        self, item: DemoPosition | DemoWorkingOrder, operation: _ExecutionOperation,
    ) -> None:
        legacy = (
            is_pilot_position(item) if isinstance(item, DemoPosition)
            else is_pilot_working_order(item)
        )
        legacy = legacy and self.account_currency == PILOT_CURRENCY
        self._start(
            "prepare", operation, epic=None if legacy else item.epic, currency=item.currency,
        )

    @QtCore.pyqtSlot(str, str)
    def prepare_stop(self, position_id: str, stop_level: str) -> None:
        position = self._positions.get(position_id)
        if position is None or not self._manageable(position) or not _stop_editable(position):
            self._set_status("manual_demo.error.position")
            return
        self._prepare_management(position, lambda execution: execution.prepare_stop(
            position.deal_id, stop_level
        ))

    @QtCore.pyqtSlot(str)
    def prepare_close(self, position_id: str) -> None:
        position = self._positions.get(position_id)
        if position is None or not self._manageable(position):
            self._set_status("manual_demo.error.position")
            return
        self._prepare_management(
            position, lambda execution: execution.prepare_close(position.deal_id),
        )

    def prepare_pending(
        self, direction: str, size: str, order_type: str, level: str, stop_distance: str,
        limit_distance: str, good_till_date_utc: datetime | None, epic: str = PILOT_EPIC,
    ) -> None:
        self._prepare_entry(epic, lambda execution: execution.prepare_pending(
            epic, direction, size, order_type, level, stop_distance,
            limit_distance, good_till_date_utc,
        ))

    def prepare_pending_edit(
        self, order_id: str, level: str, stop_distance: str, limit_distance: str
    ) -> None:
        if self._are_openings_blocked():
            self._set_status("manual_demo.error.blocked")
            return
        order = self._orders.get(order_id)
        if order is None or order.stop_distance is None or not self._manageable(order):
            self._set_status("manual_demo.error.working_order_changed")
            return
        self._prepare_management(order, lambda execution: execution.prepare_pending_edit(
            order.deal_id, level, stop_distance, limit_distance,
        ))

    def prepare_pending_cancel(self, order_id: str) -> None:
        order = self._orders.get(order_id)
        if order is None or not self._manageable(order):
            self._set_status("manual_demo.error.working_order_changed")
            return
        self._prepare_management(
            order, lambda execution: execution.prepare_pending_cancel(order.deal_id),
        )

    @QtCore.pyqtSlot(str)
    def confirm(self, ticket_id: str) -> None:
        self.sync_context()
        pending = self._pending
        if pending is None or pending.ticket_id != ticket_id:
            self._set_status("manual_demo.error.changed")
            return
        self._pending = None
        openings_blocked = self._are_openings_blocked()

        def submit(execution: ManualDemoExecution) -> tuple[DemoPosition, ...]:
            guard = getattr(self, "v2_guard", None)
            if guard and pending.environment is IGEnvironment.DEMO:
                return guard.submit(execution, pending, openings_blocked=openings_blocked)
            return execution.submit(pending, openings_blocked=openings_blocked)

        action = "submit_pending" if pending.action.startswith("pending_") else "submit"
        terms = pending.cfd_contract
        if terms is not None and pending.action in (DemoAction.OPEN, DemoAction.PENDING_CREATE):
            if self._catalogue_terms(pending.epic) != terms:
                self._set_status("manual_demo.error.changed")
                return
        self._start(action, submit, epic=pending.epic if terms else None, expected=terms)

    @QtCore.pyqtSlot(str)
    def cancel_confirmation(self, ticket_id: str) -> None:
        if self._pending is not None and self._pending.ticket_id == ticket_id:
            self._pending = None
            self._set_status("manual_demo.cancelled")

    def close(self) -> bool:
        if self.busy:
            self._closing = True
            return False
        self._pending = None
        return True

    def _start(
        self,
        action: str,
        operation: _ExecutionOperation,
        *, epic: str | None = None, expected: VerifiedCfdContract | None = None,
        currency: str | None = None,
    ) -> None:
        self.sync_context()
        scope = self._scope
        if self.busy or self._closing or scope is None:
            return
        if self._reconciliation_required and action not in (
            "refresh", "reconcile", "history", "working_orders"
        ):
            self._set_status("manual_demo.error.pending")
            return
        self._pending = None
        if action in _SUBMISSION_ACTIONS:
            self._set_submission_status(None)
        worker = _DemoWorker(
            scope,
            lambda: self._execute(
                scope, action, operation, epic=epic, expected=expected, currency=currency,
            ),
            self,
            action=action,
        )
        self._worker = worker
        worker.finished.connect(self._finish)
        self.busy_changed.emit(True)
        if action != "history":
            self._set_status("manual_demo.working")
        worker.start()

    def _execute(
        self,
        scope: _Scope,
        action: str,
        operation: _ExecutionOperation,
        *, epic: str | None = None, expected: VerifiedCfdContract | None = None,
        currency: str | None = None,
    ) -> _Outcome:
        try:
            def authorize_workspace_mutation() -> bool:
                return self._workspace_authorized(scope)

            workspace_authorized = (
                authorize_workspace_mutation if scope.workspace_preferences is not None else None
            )
            if workspace_authorized is not None and not workspace_authorized():
                return self._context_changed(action)
            live = scope.connection.environment is IGEnvironment.LIVE
            session = (
                self._runtime.manual_live_session if live else self._runtime.manual_demo_session
            )
            with ExitStack() as stack:
                # An automatic cycle can briefly own the session. Only wait for
                # acquisition in this worker. Never retry a broker operation.
                for attempt in range(21):
                    if workspace_authorized is not None and not workspace_authorized():
                        return self._context_changed(action)
                    try:
                        broker = stack.enter_context(session(scope.connection, scope.account_id))
                        break
                    except RuntimeError as exc:
                        reason = str(exc)
                        if reason == "manual_demo.error.context_changed":
                            return self._context_changed(action)
                        if reason != "manual_demo.error.busy":
                            raise
                        if attempt == 20 or self._closing:
                            if action in _SUBMISSION_ACTIONS:
                                return _Outcome(
                                    "", self._reconciliation_required,
                                    submission_status=ManualDemoSubmissionStatus(
                                        "manual_demo.submission.not_sent", reason
                                    ),
                                )
                            return _Outcome(reason, self._reconciliation_required)
                        time.sleep(0.05)
                if self._runtime.generation_id != scope.generation_id or (
                    workspace_authorized is not None and not workspace_authorized()
                ):
                    return self._context_changed(action)
                read_quote = (
                    self._runtime.read_manual_live_quote if live
                    else self._runtime.read_manual_demo_quote
                )

                native = expected.currency if expected else currency or scope.currency

                def read_contract(target: str) -> DemoQuote | None:
                    other = self._catalogue_terms(target) if target != epic else None
                    denomination = native if target == epic else (
                        other.currency if other else scope.currency
                    )
                    return self._runtime.read_manual_cfd_quote(
                        scope.generation_id, scope.connection, target, denomination,
                    )

                def read_fx(denomination: str) -> DemoQuote | None:
                    return self._runtime.read_cfd_fx_quote(
                        scope.generation_id, scope.connection, scope.currency, denomination,
                    )

                execution = ManualDemoExecution(
                    broker, scope.account_id, self._journal,
                    lambda: read_quote(scope.generation_id),
                    references=self._references,
                    environment=scope.connection.environment,
                    portfolio_preferences=scope.workspace_preferences,
                    account_currency=scope.currency,
                    fx_quote=read_fx if self.workspace_managed else None,
                    portfolio_quote=read_contract if self.workspace_managed else None,
                    opening_authorized=workspace_authorized,
                    mutation_authorized=workspace_authorized,
                    live_opening_armed=(
                        workspace_authorized if workspace_authorized is not None
                        else (lambda: self._live_opening_armed(scope))
                    ) if live else None,
                )
                if action == "history":
                    result = operation(execution)
                    assert isinstance(result, ManualDemoHistorySnapshot)
                    return _Outcome("", history=result)
                try:
                    if epic is not None:
                        execution = execution.for_manual_cfd(
                            epic, currency=native, quote=lambda: read_contract(epic),
                            portfolio_quote=read_contract, fee_per_side=self._cfd_fee_reader(),
                            allow_published_fee=not live,
                        )
                        if expected is not None and execution.verified_contract != expected:
                            raise ManualDemoError("dealing_rules_changed")
                    result = operation(execution)
                    preview = None
                    guard = getattr(self, "v2_guard", None)
                    if (guard and isinstance(result, ManualDemoTicket)
                            and result.environment is IGEnvironment.DEMO
                            and result.action in (DemoAction.OPEN, DemoAction.PENDING_CREATE,
                                                  DemoAction.PENDING_EDIT)):
                        preview = guard.preview(result)
                        if not preview.ok:
                            raise ManualDemoNotSentError("blocked")
                except ManualDemoError as exc:
                    code = exc.code if exc.code in _ERROR_CODES else "unavailable"
                    required = (
                        action in ("refresh", "reconcile")
                        or code in ("pending", "uncertain")
                        or execution.reconciliation_required()
                    )
                    status_key = f"manual_demo.error.{code}"
                    if action in _SUBMISSION_ACTIONS:
                        submission = ManualDemoSubmissionStatus(status_key)
                        if isinstance(exc, ManualDemoNotSentError):
                            submission = ManualDemoSubmissionStatus(
                                "manual_demo.submission.not_sent", status_key
                            )
                        return _Outcome(
                            "", required, submission_status=submission,
                            working_orders_unavailable=(
                                action == "submit_pending" and code in {
                                    "uncertain", "rejected", "working_order_changed",
                                }
                            ),
                        )
                    return _Outcome(
                        status_key, required, working_orders_unavailable=action == "working_orders",
                    )
                required = execution.reconciliation_required()
                if action == "prepare":
                    if not isinstance(result, ManualDemoTicket):
                        return _Outcome("manual_demo.error.unavailable")
                    return _Outcome(
                        "manual_demo.prepared", required, ticket=result, economics=preview,
                    )
                if not isinstance(result, tuple):
                    return _Outcome("manual_demo.error.unavailable")
                if action == "working_orders":
                    return _Outcome("", required, working_orders=result)
                if action == "submit_pending":
                    try:
                        orders = execution.working_orders()
                    except ManualDemoError:
                        orders = None
                    suffix = "confirmed" if orders is not None else "confirmed_list_unavailable"
                    return _Outcome(
                        "", required, positions=result, working_orders=orders,
                        working_orders_unavailable=orders is None,
                        submission_status=ManualDemoSubmissionStatus(
                            f"manual_demo.pending.{suffix}"
                        ),
                    )
                status = "manual_demo.error.pending" if required else {
                    "refresh": "manual_demo.refreshed",
                    "reconcile": "manual_demo.reconciled",
                    "submit": "manual_demo.submitted",
                }[action]
                if action == "submit":
                    return _Outcome(
                        "", required, positions=result,
                        submission_status=ManualDemoSubmissionStatus(status),
                    )
                return _Outcome(status, required, positions=result)
        except DemoScopeError:
            return self._context_changed(action)

    def _live_opening_armed(self, scope: _Scope) -> bool:
        return (
            self._scope is scope and not self._openings_blocked and not self._closing
            and self._runtime.active_ig_connection is scope.connection
            and self._runtime.generation_id == scope.generation_id
        )

    def _workspace_authorized(self, scope: _Scope) -> bool:
        return (
            scope.workspace_preferences is not None and self._scope is scope
            and not self._closing and not self._connection_busy
            and self._runtime.active_ig_connection is scope.connection
            and self._runtime.generation_id == scope.generation_id
            and self._manual_preferences(scope.connection.environment, scope.account_id)
            == scope.workspace_preferences
        )

    @staticmethod
    def _context_changed(action: str) -> _Outcome:
        status = "manual_demo.error.context_changed"
        if action in _SUBMISSION_ACTIONS:
            return _Outcome(
                "", submission_status=ManualDemoSubmissionStatus(
                    "manual_demo.submission.not_sent", status
                )
            )
        return _Outcome(status)

    @QtCore.pyqtSlot()
    def _finish(self) -> None:
        worker = self._worker
        assert worker is not None
        scope = worker.scope
        outcome = worker.outcome
        self._worker = None
        worker.deleteLater()
        self.sync_context()
        if self._closing:
            self.ready_to_close.emit()
            return
        if self._scope is not scope:
            self.busy_changed.emit(False)
            return
        if worker.action == "history":
            self._set_history(
                outcome.history or ManualDemoHistorySnapshot((), None, unavailable=True)
            )
            self.busy_changed.emit(False)
            return
        if worker.action in (*_SUBMISSION_ACTIONS, "reconcile") and self._history is not None:
            self._set_history(None)
        self._reconciliation_required = outcome.reconciliation_required
        if self.workspace_managed:
            self.openings_blocked_changed.emit(self._are_openings_blocked())
        elif self._reconciliation_required:
            self.set_openings_blocked(True)
        self.reconciliation_required_changed.emit(outcome.reconciliation_required)
        if outcome.positions is not None:
            self._set_positions(outcome.positions, checked_at=datetime.now(UTC))
        elif self._reconciliation_required and worker.action != "working_orders":
            self._set_positions((), checked_at=None)
        if outcome.working_orders is not None or outcome.working_orders_unavailable:
            self._set_working_orders(
                outcome.working_orders, unavailable=outcome.working_orders_unavailable,
            )
        elif worker.action == "reconcile":
            self._set_working_orders(None)
        status_key = outcome.status_key
        if outcome.submission_status is not None:
            self._set_submission_status(outcome.submission_status)
        elif self._submission_status is not None and self._submission_status.status_key in (
            "manual_demo.error.pending", "manual_demo.error.uncertain"
        ):
            if status_key == "manual_demo.reconciled":
                self._set_submission_status(ManualDemoSubmissionStatus(status_key))
                status_key = ""
            elif status_key == "manual_demo.error.pending":
                status_key = ""
        self._set_status(status_key)
        self.busy_changed.emit(False)
        if outcome.ticket is not None and not outcome.reconciliation_required:
            self._pending = outcome.ticket
            self.confirmation_ready.emit(_confirmation(outcome.ticket, scope, outcome.economics))

    def _set_status(self, key: str) -> None:
        self._status_key = key
        self.status_changed.emit(key)

    def _set_history(self, history: ManualDemoHistorySnapshot | None) -> None:
        self._history = history
        self.history_changed.emit(history)

    def _set_submission_status(self, status: ManualDemoSubmissionStatus | None) -> None:
        self._submission_status = status
        self.submission_status_changed.emit(status)

    def _set_working_orders(
        self, orders: tuple[DemoWorkingOrder, ...] | None, *, unavailable: bool = False,
    ) -> None:
        known = {order.deal_id: token for token, order in self._orders.items()}
        self._orders = {
            known.get(order.deal_id) or uuid4().hex: order for order in orders or ()
        }
        snapshot = None
        if orders is not None or unavailable:
            rows = tuple(
                ManualDemoWorkingOrderRow(
                    token, order.epic, order.direction.value, order.size, order.currency,
                    order.order_type, order.level, order.stop_distance, order.limit_distance,
                    order.time_in_force, order.good_till_date_utc, self._manageable(order),
                )
                for token, order in self._orders.items()
            )
            snapshot = ManualDemoWorkingOrdersSnapshot(
                rows, datetime.now(UTC) if orders is not None else None, unavailable,
            )
        self._working_orders = snapshot
        self.working_orders_changed.emit(snapshot)

    def _set_positions(
        self, positions: tuple[DemoPosition, ...], *, checked_at: datetime | None
    ) -> None:
        known = {position.deal_id: token for token, position in self._positions.items()}
        self._positions = {
            known.get(position.deal_id) or uuid4().hex: position for position in positions
        }
        self._positions_checked_at = checked_at
        self.positions_changed.emit(self._rows())
        self.positions_checked_at_changed.emit(checked_at)

    def _rows(self) -> tuple[ManualDemoPositionRow, ...]:
        return tuple(
            ManualDemoPositionRow(
                position_id=token,
                epic=position.epic,
                direction=position.direction.value,
                size=position.size,
                entry_level=position.level,
                stop_level=position.stop_level,
                currency=position.currency,
                manageable=self._manageable(position),
                stop_editable=self._manageable(position) and _stop_editable(position),
                limit_level=position.limit_level,
            )
            for token, position in self._positions.items()
        )

    def _candidates(self) -> tuple[tuple[str, str], ...]:
        if self._scope is None:
            return ()
        snapshot = self._catalogue
        if snapshot is not None and snapshot.generation_id == self._scope.generation_id:
            for row in snapshot.rows:
                if row.epic == PILOT_EPIC:
                    return ((row.epic, row.name),)
        return ((PILOT_EPIC, "France 40"),)


def _read_history(execution: ManualDemoExecution) -> ManualDemoHistorySnapshot:
    result = execution.order_history()
    rows = (row for activity in result.activities if (row := _history_row(activity)) is not None)
    ordered = tuple(sorted(rows, key=lambda row: row.timestamp_utc, reverse=True))
    return ManualDemoHistorySnapshot(ordered, datetime.now(UTC), truncated=result.truncated)


def _history_row(activity: DemoActivity) -> ManualDemoHistoryRow | None:
    if (
        activity.occurred_at_utc is None
        or activity.status not in {"ACCEPTED", "REJECTED", "UNKNOWN"}
    ):
        return None
    actions = {action for _, action in activity.affected_deals}
    if "POSITION_CLOSED" in actions:
        kind = "close"
    elif "POSITION_PARTIALLY_CLOSED" in actions:
        kind = "partial_close"
    elif actions & {"LIMIT_ORDER_FILLED", "STOP_ORDER_FILLED"}:
        kind = "pending_filled"
    elif "POSITION_OPENED" in actions:
        kind = "open"
    elif actions & {"LIMIT_ORDER_OPENED", "STOP_ORDER_OPENED"}:
        kind = "pending_created"
    elif actions & {"LIMIT_ORDER_AMENDED", "STOP_ORDER_AMENDED"}:
        kind = "pending_edited"
    elif actions & {"LIMIT_ORDER_DELETED", "STOP_ORDER_DELETED", "WORKING_ORDER_DELETED"}:
        kind = "pending_removed"
    elif activity.activity_type == "WORKING_ORDER":
        kind = "pending_order"
    elif activity.activity_type == "EDIT_STOP_AND_LIMIT":
        kind = "amend"
    elif activity.activity_type == "POSITION":
        kind = "position"
    else:
        return None
    level = activity.level if kind in {
        "open", "close", "partial_close", "pending_created", "pending_edited", "pending_filled",
    } else None
    return ManualDemoHistoryRow(
        timestamp_utc=activity.occurred_at_utc,
        kind=kind,
        market=activity.market_name or activity.epic or "",
        direction=activity.direction.value if activity.direction is not None else None,
        size=activity.size,
        level=level if activity.status == "ACCEPTED" else None,
        currency=activity.currency,
        status=activity.status.lower(),
    )


def _eligible_account(
    connection: ActiveIGConnection, *, manual_live_enabled: bool = False, workspace: bool = False,
) -> str | None:
    adapter = connection.adapter
    environment = connection.environment
    base_url = IG_DEMO_BASE_URL
    if environment is IGEnvironment.LIVE and manual_live_enabled:
        base_url = IG_LIVE_BASE_URL
    elif environment is not IGEnvironment.DEMO:
        return None
    if (
        adapter.environment is not environment or adapter.base_url != base_url
    ):
        return None
    account_id = connection.current_account_id
    session = adapter.session
    if not account_id or session is None or session.current_account_id != account_id:
        return None
    matches = tuple(account for account in connection.accounts if account.account_id == account_id)
    if len(matches) != 1:
        return None
    account = matches[0]
    currency = account.currency
    if account.account_type == "CFD" and (
        currency == PILOT_CURRENCY or workspace and isinstance(currency, str)
        and len(currency) == 3 and currency.isascii() and currency.isalpha() and currency.isupper()
    ):
        return account_id
    return None


def _stop_editable(position: DemoPosition) -> bool:
    return (
        position.stop_level is not None
        and not position.controlled_risk
        and not position.trailing
    )


def _confirmation(
    ticket: ManualDemoTicket, scope: _Scope, economics: Ticket | None = None,
) -> ManualDemoConfirmation:
    # Keep the original broker ticket for revalidation. Only project the accepted
    # economics of the independent check into the user's confirmation.
    return ManualDemoConfirmation(
        ticket_id=ticket.ticket_id,
        action=ticket.action,
        account_ref=ticket.account_ref,
        epic=ticket.epic,
        direction=ticket.direction.value,
        size=ticket.size,
        quote_price=ticket.quote_price,
        stop_distance=ticket.stop_distance,
        previous_stop_level=ticket.position.stop_level if ticket.position is not None else None,
        stop_level=ticket.stop_level,
        estimated_loss=economics.risk if economics else ticket.estimated_loss,
        budget=economics.budget if economics else ticket.budget,
        limit_distance=ticket.limit_distance,
        estimated_target_gain=economics.gross if economics else ticket.estimated_target_gain,
        order_type=ticket.order_type,
        entry_level=ticket.entry_level,
        good_till_date_utc=ticket.good_till_date_utc,
        previous_entry_level=(
            ticket.working_order.level if ticket.working_order is not None else None
        ),
        environment=scope.connection.environment,
        currency=ticket.cfd_contract.currency if ticket.cfd_contract else PILOT_CURRENCY,
        contract=ticket.cfd_contract, fx_rate=ticket.fx_rate,
        estimated_loss_at_stop=economics.risk if economics else ticket.estimated_loss_at_stop,
        estimated_net_target_gain=economics.net if economics else ticket.estimated_net_target_gain,
        economics=economics,
        account_label=(
            f"…{scope.account_id[-2:]}"
            if scope.connection.environment is IGEnvironment.LIVE and len(scope.account_id) >= 4
            else None
        ),
    )
