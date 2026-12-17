from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoActivity,
    DemoOrderHistory,
    DemoPosition,
    DemoWorkingOrder,
)
from trading_ig_assistant.adapters.ig_rest import IG_DEMO_BASE_URL, IG_LIVE_BASE_URL
from trading_ig_assistant.app import qt_manual_demo_controller
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.dashboard import (
    PositionRowVM,
    empty_dashboard_projection,
    unavailable_amount,
)
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoController,
    ManualDemoPositionRow,
)
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.analysis import StrategyId
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.services.manual_demo_execution import (
    DemoAction,
    ManualDemoError,
    ManualDemoNotSentError,
    ManualDemoTicket,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
from trading_ig_assistant.ui.pages.manual_demo_panel import ManualDemoPanel
from trading_ig_assistant.ui.pages.positions_page import PositionsPage
from trading_ig_assistant.ui.shell.page_router import PageRouter

DEMO_SCOPE = "opaque-demo-scope"


class _Runtime:
    generation_id = 1
    manual_live_enabled = False

    def __init__(self) -> None:
        self.active_ig_connection = _active_account(IGEnvironment.DEMO)

    @contextmanager
    def manual_demo_session(self, expected, account_id):
        assert expected is self.active_ig_connection
        assert expected.environment is IGEnvironment.DEMO
        assert account_id == expected.current_account_id
        yield object()

    def read_manual_demo_quote(self, generation_id):
        assert generation_id == self.generation_id
        return None

    @contextmanager
    def manual_live_session(self, expected, account_id):
        assert self.manual_live_enabled
        assert expected is self.active_ig_connection
        assert expected.environment is IGEnvironment.LIVE
        assert account_id == expected.current_account_id
        yield object()

    def read_manual_live_quote(self, generation_id):
        assert generation_id == self.generation_id and self.manual_live_enabled
        return None


def _active_account(
    environment: IGEnvironment, account_id: str = "private-account-id"
) -> ActiveIGConnection:
    account = Account(account_id, "test CFD", "CFD", "EUR")
    adapter = SimpleNamespace(
        environment=environment,
        base_url=IG_LIVE_BASE_URL if environment is IGEnvironment.LIVE else IG_DEMO_BASE_URL,
        session=SimpleNamespace(current_account_id=account.account_id),
    )
    return ActiveIGConnection(environment, account.account_id, [account], adapter)


def _verified_position(stop: str, limit: Decimal | None = None) -> DemoPosition:
    return DemoPosition(
        deal_id="private-broker-deal",
        deal_reference="private-broker-reference",
        epic=PILOT_EPIC,
        direction=OrderDirection.BUY,
        size=Decimal("0.5"),
        currency="EUR",
        level=Decimal("125"),
        stop_level=Decimal(stop),
        limit_level=limit,
        controlled_risk=False,
        trailing=False,
        instrument_type="INDICES",
        contract_size=Decimal("1"),
        market_status="TRADEABLE",
    )


class _Execution:
    def __init__(self):
        self.current = ()
        self.position_reads = 0
        self.positions_error: ManualDemoError | None = None
        self.history_result = DemoOrderHistory((), truncated=False)
        self.history_reads = 0
        self.history_error: ManualDemoError | None = None
        self.pending_orders = ()
        self.working_reads = 0
        self.submissions = []
        self.pending = False
        self.uncertain = False
        self.open_error = None
        self.submit_error: Exception | None = None

    def positions(self):
        self.position_reads += 1
        if self.positions_error is not None:
            raise self.positions_error
        return self.current

    def reconciliation_required(self):
        return self.pending

    def order_history(self):
        self.history_reads += 1
        if self.history_error is not None:
            raise self.history_error
        return self.history_result

    def working_orders(self):
        self.working_reads += 1
        return self.pending_orders

    def reconcile(self):
        self.pending = False
        return True

    def prepare_open(self, epic, side, size, distance, *, limit_distance=""):
        if self.open_error:
            raise ManualDemoError(self.open_error)
        limit = Decimal(limit_distance) if limit_distance else None
        return ManualDemoTicket(
            "opaque-open", DemoAction.OPEN, "demo-ref", epic, OrderDirection(side),
            Decimal(size), datetime.now(UTC), stop_distance=Decimal(distance),
            quote_price=Decimal("125"), estimated_loss=Decimal("7.50"), budget=Decimal("10"),
            limit_distance=limit,
            estimated_target_gain=Decimal(size) * limit if limit is not None else None,
        )

    def prepare_stop(self, position_id, stop_level):
        position = self.current[0]
        assert position.deal_id == position_id
        return ManualDemoTicket(
            "opaque-stop", DemoAction.STOP, "demo-ref", position.epic,
            position.direction, position.size, datetime.now(UTC),
            stop_level=Decimal(stop_level), position=position,
        )

    def prepare_close(self, position_id):
        position = self.current[0]
        assert position.deal_id == position_id
        return ManualDemoTicket(
            "opaque-close", DemoAction.CLOSE, "demo-ref", position.epic,
            OrderDirection.SELL, position.size, datetime.now(UTC), position=position,
        )

    def prepare_pending(
        self, epic, side, size, order_type, level, stop, limit, good_till_date_utc,
    ):
        return ManualDemoTicket(
            "opaque-pending-create", DemoAction.PENDING_CREATE, "demo-ref", epic,
            OrderDirection(side), Decimal(size), datetime.now(UTC),
            stop_distance=Decimal(stop), limit_distance=Decimal(limit) if limit else None,
            order_type=order_type, entry_level=Decimal(level),
            good_till_date_utc=good_till_date_utc,
        )

    def prepare_pending_edit(self, deal_id, level, stop_distance, limit_distance):
        order = self.pending_orders[0]
        assert order.deal_id == deal_id
        return replace(
            self.prepare_pending(
                order.epic, order.direction, str(order.size), order.order_type, level,
                stop_distance, limit_distance, order.good_till_date_utc,
            ),
            ticket_id="opaque-pending-edit", action=DemoAction.PENDING_EDIT,
            working_order=order,
        )

    def prepare_pending_cancel(self, deal_id):
        order = self.pending_orders[0]
        assert order.deal_id == deal_id
        return ManualDemoTicket(
            "opaque-pending-cancel", DemoAction.PENDING_CANCEL, "demo-ref", order.epic,
            order.direction, order.size, datetime.now(UTC), order_type=order.order_type,
            entry_level=order.level, working_order=order, stop_distance=order.stop_distance,
            limit_distance=order.limit_distance,
        )

    def submit(self, ticket, *, openings_blocked):
        self.submissions.append((ticket, openings_blocked))
        if self.submit_error is not None:
            if not isinstance(self.submit_error, ManualDemoError):
                self.pending = True
            raise self.submit_error
        if self.uncertain:
            self.pending = True
            raise ManualDemoError("uncertain")
        if ticket.action == DemoAction.OPEN:
            limit = Decimal("125") + ticket.limit_distance if ticket.limit_distance else None
            self.current = (_verified_position("110", limit),)
        elif ticket.action == DemoAction.STOP:
            limit = self.current[0].limit_level
            self.current = (_verified_position(str(ticket.stop_level), limit),)
        elif ticket.action in {DemoAction.PENDING_CREATE, DemoAction.PENDING_EDIT}:
            assert ticket.entry_level is not None and ticket.order_type is not None
            self.pending_orders = (DemoWorkingOrder(
                "private-broker-working-order", ticket.epic, ticket.direction, ticket.size,
                "EUR", ticket.entry_level, ticket.order_type, ticket.stop_distance,
                ticket.limit_distance,
                "GOOD_TILL_DATE" if ticket.good_till_date_utc else "GOOD_TILL_CANCELLED",
                ticket.good_till_date_utc, False, False, "INDICES", "-",
            ),)
        elif ticket.action == DemoAction.PENDING_CANCEL:
            self.pending_orders = ()
        else:
            self.current = ()
        return self.current


def _wait_until_idle(controller: ManualDemoController) -> None:
    for _ in range(200):
        QtTest.QTest.qWait(5)
        if not controller.busy and QtWidgets.QApplication.activeModalWidget() is None:
            return
    raise AssertionError("IG DEMO worker did not finish")


@pytest.fixture
def integrated_panel(application, monkeypatch):
    runtime = _Runtime()
    execution = _Execution()
    monkeypatch.setattr(
        qt_manual_demo_controller, "ManualDemoExecution", lambda *_, **__: execution
    )
    controller = ManualDemoController(runtime, SimpleNamespace())
    language = LanguageManager("en_US")
    stack = QtWidgets.QStackedWidget()
    router = PageRouter(stack, language, manual_demo_controller=controller)
    controller.sync_context()
    router.open_page("positions")
    page = stack.currentWidget()
    assert isinstance(page, PositionsPage)
    panel = page.manual_demo_panel
    assert panel is not None
    page.tabs.setCurrentWidget(panel)
    stack.resize(850, 620)
    stack.show()
    application.processEvents()
    try:
        yield runtime, execution, controller, panel
    finally:
        _wait_until_idle(controller)
        stack.close()
        language.close()
        application.processEvents()


def _confirm_next(integrated_panel, response):
    seen = []
    _, _, controller, panel = integrated_panel
    original = panel.present_confirmation

    def show(ticket_id, summary):
        seen.append((ticket_id, summary))
        QtCore.QTimer.singleShot(0, lambda: panel._confirmation.button(response).click())
        original(ticket_id, summary)

    panel.present_confirmation = show
    return seen, controller, panel


def test_native_working_order_tab_creates_edits_and_cancels_with_explicit_consent(
    integrated_panel,
):
    _, execution, controller, market_panel = integrated_panel
    page = market_panel.window().findChild(PositionsPage)
    panel = page.working_orders_panel
    assert panel is not None
    page.tabs.setCurrentWidget(panel)
    _wait_until_idle(controller)
    assert execution.working_reads == 1
    assert "No working order" in panel.status.text()

    responses = iter([QtWidgets.QMessageBox.No, *([QtWidgets.QMessageBox.Yes] * 3)])
    confirmations = []
    original = panel.present_confirmation

    def show(ticket_id, summary):
        confirmations.append(summary)
        original(ticket_id, summary)
        response = next(responses)
        dialog = panel._confirmation
        assert dialog.defaultButton() == dialog.button(QtWidgets.QMessageBox.No)
        QtCore.QTimer.singleShot(0, dialog.button(response).click)

    panel.present_confirmation = show
    panel.arm_openings.click()
    panel.direction.setCurrentIndex(0)
    panel.entry_level.setText("120")
    panel.stop_distance.setText("15")
    panel.limit_distance.setText("25")
    panel.expiry_enabled.setChecked(True)
    assert "At stop -7.50 EUR" in panel.estimates.text()
    panel.prepare_order.click()
    _wait_until_idle(controller)
    assert len(confirmations) == 1
    assert "Trigger level 120" in confirmations[0] and "UTC" in confirmations[0]
    assert execution.submissions == []

    panel.prepare_order.click()
    _wait_until_idle(controller)
    assert panel.orders.rowCount() == 1
    assert panel.orders.item(0, 4).text() == "120"
    assert "private-broker" not in repr(panel._snapshot)
    assert "Confirmed by IG DEMO" in page.manual_demo_submission.text()
    panel.orders.selectRow(0)

    def accept_edit():
        dialog = QtWidgets.QApplication.activeModalWidget()
        level, stop, _target = dialog.findChildren(QtWidgets.QLineEdit)
        level.setText("119")
        stop.setText("14")
        dialog.accept()

    QtCore.QTimer.singleShot(0, accept_edit)
    panel.edit_order.click()
    _wait_until_idle(controller)
    assert panel.orders.item(0, 4).text() == "119"
    assert panel.orders.item(0, 5).text() == "14"
    assert "Current trigger level 120" in confirmations[-1]
    create, edit = (ticket for ticket, _blocked in execution.submissions)
    assert create.good_till_date_utc == edit.good_till_date_utc
    assert create.limit_distance == edit.limit_distance

    panel.arm_openings.click()
    assert not panel.edit_order.isEnabled() and panel.cancel_order.isEnabled()
    panel.cancel_order.click()
    _wait_until_idle(controller)
    assert panel.orders.rowCount() == 0
    assert [ticket.action for ticket, _blocked in execution.submissions] == [
        DemoAction.PENDING_CREATE, DemoAction.PENDING_EDIT, DemoAction.PENDING_CANCEL,
    ]


def test_working_order_confirmation_is_invalidated_on_switch_to_live(integrated_panel):
    runtime, execution, controller, market_panel = integrated_panel
    page = market_panel.window().findChild(PositionsPage)
    panel = page.working_orders_panel
    assert panel is not None
    page.tabs.setCurrentWidget(panel)
    _wait_until_idle(controller)
    panel.arm_openings.click()
    panel.direction.setCurrentIndex(0)
    panel.entry_level.setText("120")
    panel.stop_distance.setText("15")
    panel.prepare_order.click()
    for _ in range(100):
        QtTest.QTest.qWait(5)
        if panel._confirmation is not None:
            break
    assert panel._confirmation is not None
    runtime.active_ig_connection = _active_account(IGEnvironment.LIVE)
    runtime.generation_id += 1
    controller.sync_context()
    assert panel._confirmation is None and not panel.prepare_order.isEnabled()
    assert not panel.arm_openings.isEnabled() and not panel.refresh.isEnabled()
    assert panel.orders.rowCount() == 0
    assert execution.submissions == []


def test_live_ticket_is_explicit_scoped_unarmed_and_rejected_after_account_change(
    integrated_panel, monkeypatch,
):
    runtime, execution, controller, panel = integrated_panel
    executions = []

    def execution_factory(*_args, **kwargs):
        executions.append(kwargs)
        return execution

    monkeypatch.setattr(qt_manual_demo_controller, "ManualDemoExecution", execution_factory)
    runtime.active_ig_connection = _active_account(IGEnvironment.LIVE, "fixture-live-A1")
    runtime.generation_id += 1
    controller.sync_context()
    assert not panel.refresh.isEnabled()
    assert not executions

    runtime.manual_live_enabled = True
    controller.sync_context()
    assert panel.refresh.isEnabled()
    panel.refresh.click()
    _wait_until_idle(controller)
    assert executions[-1]["environment"] is IGEnvironment.LIVE
    assert not executions[-1]["live_opening_armed"]()
    assert not panel.arm_openings.isChecked()
    assert not panel.prepare_open.isEnabled()

    def prepare():
        panel.arm_openings.click()
        panel.product.setCurrentIndex(1)
        panel.direction.setCurrentIndex(0)
        panel.quantity.setText("0.5")
        panel.stop_distance.setText("15")
        panel.prepare_open.click()
        for _ in range(100):
            QtTest.QTest.qWait(5)
            if panel._confirmation is not None:
                break
        assert panel._confirmation is not None
        return panel._confirmation

    dialog = prepare()
    assert executions[-1]["live_opening_armed"]()
    assert "IG LIVE" in dialog.windowTitle()
    assert "real IG account" in dialog.text()
    assert "…A1" in dialog.text()
    assert dialog.defaultButton() == dialog.button(QtWidgets.QMessageBox.No)
    assert execution.submissions == []
    runtime.active_ig_connection = _active_account(IGEnvironment.LIVE, "fixture-live-B2")
    runtime.generation_id += 1
    controller.sync_context()
    assert panel._confirmation is None and not panel.arm_openings.isChecked()
    assert not executions[-1]["live_opening_armed"]()
    assert execution.submissions == []

    panel.refresh.click()
    _wait_until_idle(controller)
    dialog = prepare()
    assert "…B2" in dialog.text()
    dialog.button(QtWidgets.QMessageBox.Yes).click()
    _wait_until_idle(controller)
    assert len(execution.submissions) == 1
    assert executions[-1]["environment"] is IGEnvironment.LIVE


@pytest.mark.parametrize("environment", [IGEnvironment.DEMO, IGEnvironment.LIVE])
def test_standalone_ticket_uses_account_settings_and_revokes_armed_callback(
    application, monkeypatch, environment,
):
    runtime = _Runtime()
    runtime.active_ig_connection = _active_account(environment, "fixture-settings")
    runtime.manual_live_enabled = True
    execution = _Execution()
    policy = AccountTradingPreferences(mode=TradingMode.MANUAL, max_positions=2)
    modes = {(environment, "fixture-settings"): policy}
    executions = []

    def execution_factory(*_args, **kwargs):
        executions.append(kwargs)
        return execution

    monkeypatch.setattr(qt_manual_demo_controller, "ManualDemoExecution", execution_factory)
    controller = ManualDemoController(
        runtime, SimpleNamespace(),
        workspace_preferences=lambda env, account: modes.get(
            (env, account), AccountTradingPreferences()
        ),
    )
    ready = []
    blocked = []
    controller.confirmation_ready.connect(ready.append)
    controller.openings_blocked_changed.connect(blocked.append)
    try:
        controller.sync_context()
        controller.refresh()
        _wait_until_idle(controller)
        assert blocked[-1] is False
        assert executions[-1]["portfolio_preferences"] == policy
        assert executions[-1]["opening_authorized"]()
        assert executions[-1]["mutation_authorized"]()
        if environment is IGEnvironment.LIVE:
            assert executions[-1]["live_opening_armed"]()

        controller.prepare_open(PILOT_EPIC, "BUY", "0.5", "15")
        _wait_until_idle(controller)
        assert len(ready) == 1
        controller.confirm(ready[-1].ticket_id)
        _wait_until_idle(controller)
        assert len(execution.submissions) == 1
        assert execution.submissions[-1][1] is False

        controller.prepare_open(PILOT_EPIC, "BUY", "0.5", "15")
        _wait_until_idle(controller)
        assert len(ready) == 2
        previous_authorization = executions[-1]["mutation_authorized"]
        modes[(environment, "fixture-settings")] = replace(policy, max_positions=1)
        assert not previous_authorization()
        controller.confirm(ready[-1].ticket_id)
        _wait_until_idle(controller)
        assert len(execution.submissions) == 1
    finally:
        _wait_until_idle(controller)
        controller.close()
        application.processEvents()


def test_workspace_manual_tools_follow_account_permission_in_both_trading_modes(application):
    runtime = _Runtime()
    selected = [AccountTradingPreferences()]
    controller = ManualDemoController(
        runtime, SimpleNamespace(), workspace_preferences=lambda _env, _account: selected[0],
    )
    language = LanguageManager("en_US")
    page = PositionsPage(language, controller)
    market, pending = page.manual_demo_panel, page.working_orders_panel
    assert market is not None and pending is not None
    market_index, pending_index = page.tabs.indexOf(market), page.tabs.indexOf(pending)
    try:
        assert market.arm_openings.isHidden() and pending.arm_openings.isHidden()
        assert not page.tabs.isTabVisible(market_index)
        assert not page.tabs.isTabVisible(pending_index)

        selected[0] = AccountTradingPreferences(mode=TradingMode.MANUAL)
        controller.sync_context()
        assert page.tabs.isTabVisible(market_index)
        assert page.tabs.isTabVisible(pending_index)

        selected[0] = AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC, approved_strategies=(StrategyId.BREAKOUT.value,),
        )
        controller.sync_context()
        assert page.tabs.isTabVisible(market_index)
        assert page.tabs.isTabVisible(pending_index)

        selected[0] = AccountTradingPreferences()
        controller.sync_context()
        assert not page.tabs.isTabVisible(market_index)
        assert not page.tabs.isTabVisible(pending_index)
    finally:
        page.close()
        controller.close()
        language.close()
        application.processEvents()


def test_positions_tab_uses_confirmed_broker_readback(integrated_panel):
    _, execution, _, _ = integrated_panel
    seen, controller, panel = _confirm_next(integrated_panel, QtWidgets.QMessageBox.Yes)
    assert panel.refresh.isEnabled()
    assert not panel.arm_openings.isEnabled()
    panel.refresh.click()
    _wait_until_idle(controller)
    panel.arm_openings.click()
    panel.product.setCurrentIndex(1)
    panel.direction.setCurrentIndex(0)
    panel.quantity.setText("0.5")
    panel.stop_distance.setText("15")
    panel.limit_distance.setText("25")
    panel.prepare_open.click()
    _wait_until_idle(controller)

    page = panel.window().findChild(PositionsPage)
    assert panel.positions.rowCount() == 1
    assert page.open_table.rowCount() == 1
    assert page.open_table.item(0, 0).text() == PILOT_EPIC
    assert page.open_table.item(0, 5).text() == "150"
    assert page.paper_model.rowCount() == 0
    result = panel.window().findChild(QtWidgets.QLabel, "manualDemoSubmission")
    assert result.text() == "IG DEMO confirmed the operation. Positions updated."
    assert execution.submissions[0][0].action == DemoAction.OPEN
    assert execution.submissions[0][0].limit_distance == Decimal("25")
    account_binding_note = "Orders will use this DEMO account."
    assert account_binding_note in seen[0][1]
    assert "Take-profit limit distance 25 points" in seen[0][1]
    assert "Indicative gross gain at the limit 12.50 EUR" in seen[0][1]
    assert panel.positions.horizontalHeaderItem(5).text() == "Limit"
    assert panel.positions.item(0, 5).text() == "150"
    assert "Estimated loss including spread and slippage 7.50 EUR" in seen[0][1]
    assert "Available risk limit 10.00 EUR" in seen[0][1]
    assert "private-account-id" not in seen[0][1]
    assert panel.positions.rows[0].position_id != "private-broker-deal"

    stack = panel.window()
    router = stack.findChild(PageRouter)
    read_count = execution.position_reads
    router.open_page("dashboard")
    dashboard = stack.currentWidget()
    assert isinstance(dashboard, DashboardPage)
    demo = dashboard.manual_demo_dashboard
    dashboard.tabs.setCurrentWidget(demo)
    _wait_until_idle(controller)
    assert execution.position_reads == read_count
    assert demo.table.rowCount() == 1
    assert demo.table.item(0, 0).text() == PILOT_EPIC
    assert demo.table.item(0, 5).text() == "150"
    assert dashboard.position_model.rowCount() == 0
    assert dashboard.simulation_monitoring.position_table.model().rowCount() == 0
    router.open_page("positions")

    panel.arm_openings.click()
    panel.positions.selectRow(0)
    panel.stop_level.setText("115")
    panel.prepare_stop.click()
    _wait_until_idle(controller)
    assert panel.positions.item(0, 4).text() == "115"
    assert panel.positions.item(0, 5).text() == "150"
    assert page.open_table.item(0, 4).text() == "115"
    assert demo.table.item(0, 4).text() == "115"
    assert demo.table.item(0, 5).text() == "150"
    assert "Current stop 110" in seen[1][1]
    assert "New stop 115" in seen[1][1]
    assert account_binding_note not in seen[1][1]
    assert "private-broker-deal" not in seen[1][1]

    panel.prepare_close.click()
    _wait_until_idle(controller)
    assert panel.positions.rowCount() == 0
    assert page.open_table.rowCount() == 0
    assert demo.table.rowCount() == 0
    assert page.open_panel.status.text().startswith("No open positions")
    assert account_binding_note not in seen[2][1]
    assert [ticket.action for ticket, _ in execution.submissions] == [
        DemoAction.OPEN, DemoAction.STOP, DemoAction.CLOSE
    ]
    assert [blocked for _, blocked in execution.submissions] == [False, True, True]


@pytest.mark.parametrize("first_read_fails", [False, True])
def test_dashboard_reads_existing_demo_positions_and_clears_the_previous_account(
    integrated_panel, first_read_fails,
):
    runtime, execution, controller, panel = integrated_panel
    execution.current = (_verified_position("110", Decimal("150")),)
    if first_read_fails:
        execution.positions_error = ManualDemoError("exposure_unavailable")
    stack = panel.window()
    router = stack.findChild(PageRouter)
    router.open_page("dashboard")
    dashboard = stack.currentWidget()
    assert isinstance(dashboard, DashboardPage)
    demo = dashboard.manual_demo_dashboard
    assert execution.position_reads == 0
    assert demo.table.rowCount() == 0
    assert not demo.findChildren(QtWidgets.QPushButton)

    dashboard.tabs.setCurrentWidget(demo)
    _wait_until_idle(controller)
    assert execution.position_reads == 1
    if first_read_fails:
        assert demo.table.rowCount() == 0
        assert demo.status.text() == panel._language.text("dashboard.ig_demo.positions_unavailable")
    else:
        assert demo.table.rowCount() == 1
        assert demo.table.item(0, 0).text() == PILOT_EPIC
        assert demo.table.item(0, 5).text() == "150"

    dashboard.tabs.setCurrentWidget(dashboard.simulation_monitoring)
    dashboard.tabs.setCurrentWidget(demo)
    _wait_until_idle(controller)
    assert execution.position_reads == 1

    execution.current = ()
    execution.positions_error = None
    runtime.active_ig_connection = _active_account(IGEnvironment.DEMO, "other-demo-account")
    runtime.generation_id += 1
    controller.sync_context()
    assert demo.table.rowCount() == 0
    _wait_until_idle(controller)
    assert execution.position_reads == 2
    assert demo.table.rowCount() == 0

    runtime.active_ig_connection = _active_account(IGEnvironment.LIVE)
    runtime.generation_id += 1
    controller.sync_context()
    _wait_until_idle(controller)
    assert demo.table.rowCount() == 0
    assert execution.position_reads == 2
    assert execution.history_reads == 0
    assert execution.submissions == []


def test_open_positions_reads_the_account_once_on_first_show_and_keeps_simulation_separate(
    integrated_panel,
):
    runtime, execution, controller, panel = integrated_panel
    page = panel.window().findChild(PositionsPage)
    execution.current = (_verified_position("110", Decimal("150")),)
    assert execution.position_reads == 0
    assert page.open_table.rowCount() == 0
    assert "Refresh" in page.open_panel.status.text()

    page.tabs.setCurrentWidget(page.open_panel)
    _wait_until_idle(controller)
    assert execution.position_reads == 1
    assert page.open_panel.status.text().startswith("Last checked with IG")
    assert page.open_table.item(0, 0).text() == PILOT_EPIC
    assert page.open_table.item(0, 5).text() == "150"
    assert panel.positions.item(0, 5).text() == "150"

    now = datetime.now(UTC)
    amount = unavailable_amount(
        currency="EUR", source="paper", scope="test", received_at_utc=now, reason_code="fixture"
    )
    simulated = PositionRowVM(
        generation_id=1,
        environment="DEMO",
        account_id="local-paper-fixture",
        execution_mode="PAPER",
        position_id="paper-fixture",
        product_id="SIMULATED.IP",
        underlying_id="SIMULATED",
        direction="BUY",
        quantity=Decimal("0.5"),
        entry_price=amount,
        mark_price=amount,
        net_pnl=amount,
        current_stop=None,
        target=None,
        knockout=None,
        status="OPEN",
        opened_at_utc=now,
    )
    page.set_snapshot(replace(empty_dashboard_projection(1, now), open_positions=(simulated,)))
    assert page.paper_model.rows == (simulated,)
    assert page.open_table.rowCount() == 1
    assert page.open_table.item(0, 0).text() == PILOT_EPIC

    page.tabs.setCurrentWidget(page.paper_panel)
    page.tabs.setCurrentWidget(page.open_panel)
    _wait_until_idle(controller)
    assert execution.position_reads == 1

    execution.current = ()
    page.open_panel.refresh.click()
    _wait_until_idle(controller)
    assert execution.position_reads == 2
    assert page.open_table.rowCount() == 0
    assert panel.positions.rowCount() == 0
    assert page.open_panel.status.text().startswith("No open positions")

    execution.positions_error = ManualDemoError("exposure_unavailable")
    page.open_panel.refresh.click()
    _wait_until_idle(controller)
    assert execution.position_reads == 3
    assert "No open positions" not in page.open_panel.status.text()

    runtime.active_ig_connection = _active_account(IGEnvironment.LIVE)
    controller.sync_context()
    _wait_until_idle(controller)
    assert execution.position_reads == 3
    assert not page.open_panel.refresh.isEnabled()
    assert page.open_table.rowCount() == 0
    assert page.paper_model.rows == (simulated,)


def _activity(action: str, *, occurred_at: datetime, direction: OrderDirection, level: str):
    return DemoActivity(
        deal_reference="private-broker-reference",
        epic=PILOT_EPIC,
        currency="EUR",
        activity_type="POSITION",
        status="ACCEPTED",
        channel="PUBLIC_WEB_API",
        direction=direction,
        size=Decimal("0.5"),
        stop_level=None,
        affected_deals=(("private-broker-deal", action),),
        occurred_at_utc=occurred_at,
        level=Decimal(level),
        market_name="France 40 Cash",
    )


def test_closed_position_stays_in_broker_history(integrated_panel):
    runtime, execution, _, _ = integrated_panel
    _, controller, panel = _confirm_next(integrated_panel, QtWidgets.QMessageBox.Yes)
    page = panel.window().findChild(PositionsPage)
    history = page.order_history_panel
    assert history is not None and history.table.rowCount() == 0
    assert execution.history_reads == 0

    execution.current = (_verified_position("110"),)
    panel.refresh.click()
    _wait_until_idle(controller)
    panel.positions.selectRow(0)
    panel.prepare_close.click()
    _wait_until_idle(controller)
    assert execution.submissions[-1][0].action == DemoAction.CLOSE
    assert page.open_table.rowCount() == 0

    opened_at = datetime(2026, 12, 8, 15, 15, tzinfo=UTC)
    execution.history_result = DemoOrderHistory((
        _activity("POSITION_OPENED", occurred_at=opened_at,
                  direction=OrderDirection.BUY, level="125.2"),
        _activity("POSITION_CLOSED", occurred_at=opened_at.replace(minute=35),
                  direction=OrderDirection.SELL, level="126.9"),
    ), truncated=True)
    page.tabs.setCurrentWidget(history)
    _wait_until_idle(controller)

    assert execution.history_reads == 1
    assert history.table.rowCount() == 2
    assert history.table.item(0, 1).text() == "Closure"
    assert history.table.item(0, 2).text() == "France 40 Cash"
    assert history.table.item(0, 3).text() == "Sell (SELL)"
    assert history.table.item(0, 5).text() == "126.9"
    assert history.table.item(0, 7).text() == "Accepted"
    assert history.table.item(1, 1).text() == "Opening"
    assert "most recent activity only" in history.status.text()
    assert page.paper_model.rowCount() == 0

    page.tabs.setCurrentWidget(panel)
    page.tabs.setCurrentWidget(history)
    _wait_until_idle(controller)
    assert execution.history_reads == 1
    panel._language.set_locale("fr_FR")
    page.retranslate_ui()
    assert history.table.item(0, 1).text() == "Clôture"
    assert history.table.item(0, 5).text() == "126,9"

    runtime.active_ig_connection = _active_account(IGEnvironment.LIVE)
    controller.sync_context()
    _wait_until_idle(controller)
    assert not history.refresh.isEnabled()
    assert history.table.rowCount() == 0
    assert execution.history_reads == 1


def test_history_read_failure_preserves_positions_and_reconciliation_gate(integrated_panel):
    _, execution, controller, panel = integrated_panel
    page = panel.window().findChild(PositionsPage)
    history = page.order_history_panel
    assert history is not None
    execution.current = (_verified_position("110"),)
    execution.pending = True
    execution.history_error = ManualDemoError("unavailable")
    panel.refresh.click()
    _wait_until_idle(controller)
    assert panel.reconcile.isEnabled()

    page.tabs.setCurrentWidget(history)
    _wait_until_idle(controller)
    assert history.table.rowCount() == 0
    assert history.status.text() == "Could not load the IG DEMO order history."
    assert panel.positions.rowCount() == 1
    assert panel.reconcile.isEnabled()
    assert not panel.arm_openings.isEnabled()

    execution.history_error = None
    history.refresh.click()
    _wait_until_idle(controller)
    assert execution.history_reads == 2
    assert "No position activity in the last 30 days" in history.status.text()
    assert panel.positions.rowCount() == 1
    assert panel.reconcile.isEnabled()


@pytest.mark.parametrize("unexpected_error", (False, True))
def test_uncertain_operation_locks_mutations_and_switch_to_live_disables_panel(
    integrated_panel, unexpected_error,
):
    runtime, execution, _, _ = integrated_panel
    _, controller, panel = _confirm_next(integrated_panel, QtWidgets.QMessageBox.Yes)
    panel.refresh.click()
    _wait_until_idle(controller)
    result = panel.window().findChild(QtWidgets.QLabel, "manualDemoSubmission")
    panel.arm_openings.click()
    panel.product.setCurrentIndex(1)
    panel.direction.setCurrentIndex(1)
    panel.quantity.setText("0.5")
    panel.stop_distance.setText("15")
    if unexpected_error:
        execution.submit_error = RuntimeError("Private connector details")
    else:
        execution.uncertain = True
    panel.prepare_open.click()
    _wait_until_idle(controller)
    assert "The IG result is uncertain." in result.text()
    assert "Private connector details" not in result.text()
    assert execution.submissions[0][0].direction == OrderDirection.SELL
    assert execution.submissions[0][0].limit_distance is None
    assert panel.reconcile.isEnabled()
    assert not panel.arm_openings.isEnabled()
    assert not panel.limit_distance.isEnabled()
    assert not panel.arm_openings.isChecked()
    panel.refresh.click()
    _wait_until_idle(controller)
    assert not panel.arm_openings.isEnabled()
    assert "The IG result is uncertain." in result.text()
    panel.reconcile.click()
    _wait_until_idle(controller)
    assert panel.arm_openings.isEnabled()
    assert "Verification complete." in result.text()

    runtime.active_ig_connection = _active_account(IGEnvironment.LIVE)
    controller.sync_context()
    assert not result.isVisible()
    assert not panel.refresh.isEnabled()
    assert not panel.reconcile.isEnabled()
    assert not panel.arm_openings.isEnabled()
    assert panel.positions.rowCount() == 0
    controller.refresh()
    controller.prepare_open(PILOT_EPIC, "BUY", "0.5", "15")
    assert not controller.busy
    assert len(execution.submissions) == 1


@pytest.mark.parametrize(("error", "english", "french"), (
    (
        ManualDemoNotSentError("spread_changed"),
        "Order not sent. The spread widened",
        "Ordre non envoyé. Le spread a augmenté",
    ),
    (
        ManualDemoNotSentError("session_attestation"),
        "Order not sent. IG did not confirm the active account",
        "Ordre non envoyé. IG n’a pas confirmé le compte actif",
    ),
    (
        ManualDemoError("rejected"),
        "Order rejected by IG DEMO.",
        "Ordre refusé par IG DEMO.",
    ),
))
def test_submission_result_remains_visible_after_refresh_and_tab_change(
    integrated_panel, error, english, french,
):
    _, execution, _, _ = integrated_panel
    _, controller, panel = _confirm_next(integrated_panel, QtWidgets.QMessageBox.Yes)
    page = panel.window().findChild(PositionsPage)
    result = page.manual_demo_submission
    assert not result.isVisible()
    execution.submit_error = error
    panel.refresh.click()
    _wait_until_idle(controller)
    panel.arm_openings.click()
    controller.prepare_open(PILOT_EPIC, "BUY", "0.5", "15")
    _wait_until_idle(controller)

    assert result.isVisible()
    assert result.text().startswith(english)
    assert not panel.status.isVisible()
    panel.refresh.click()
    _wait_until_idle(controller)
    assert panel.status.text() == "IG DEMO account positions refreshed."
    assert result.text().startswith(english)
    page.tabs.setCurrentIndex(0)
    assert result.isVisible()
    panel._language.set_locale("fr_FR")
    page.retranslate_ui()
    assert result.text().startswith(french)
    assert len(execution.submissions) == 1


@pytest.mark.parametrize(("code", "english", "french"), (
    ("open_position", "IG reports an open position", "IG signale une position ouverte"),
    ("working_order", "IG reports a working order", "IG signale un ordre en attente"),
    ("account_scope", "The selected account is outside the scope", "Le compte sélectionné"),
    ("exposure_unavailable", "Could not verify the positions", "Impossible de vérifier"),
))
def test_opening_reports_the_specific_blocking_check(integrated_panel, code, english, french):
    _, execution, controller, panel = integrated_panel
    execution.open_error = code
    panel.refresh.click()
    _wait_until_idle(controller)
    panel.arm_openings.click()
    controller.prepare_open(PILOT_EPIC, "BUY", "0.5", "15")
    _wait_until_idle(controller)

    assert panel.status.text().startswith(english)
    panel._language.set_locale("fr_FR")
    controller.prepare_open(PILOT_EPIC, "BUY", "0.5", "15")
    _wait_until_idle(controller)
    assert panel.status.text().startswith(french)
    assert not panel.reconcile.isEnabled()
    assert execution.submissions == []


def test_refresh_shows_non_pilot_positions_in_read_only(integrated_panel):
    _, execution, controller, panel = integrated_panel
    execution.current = (replace(_verified_position("110"), epic="OTHER.DEMO.MARKET.IP"),)
    panel.refresh.click()
    _wait_until_idle(controller)

    assert panel.status.text() == "IG DEMO account positions refreshed."
    assert panel.positions.rowCount() == 1
    epic = panel.positions.item(0, 0)
    assert epic.text() == "OTHER.DEMO.MARKET.IP"
    assert "read-only" in epic.toolTip()
    panel.positions.selectRow(0)
    assert not panel.prepare_stop.isEnabled()
    assert not panel.prepare_close.isEnabled()


@pytest.fixture(scope="module")
def application():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def panel(application):
    language = LanguageManager("fr_FR")
    widget = ManualDemoPanel(language)
    widget.resize(820, 520)
    widget.show()
    application.processEvents()
    try:
        yield widget
    finally:
        widget.close()
        language.close()
        application.processEvents()


def _position(manageable: bool = True) -> ManualDemoPositionRow:
    return ManualDemoPositionRow(
        position_id="opaque-position-ref",
        epic="FIXTURE.DEMO.EXACT.IP",
        direction="BUY",
        size=Decimal("0.5"),
        entry_level=Decimal("125"),
        stop_level=Decimal("110.5"),
        currency="EUR",
        manageable=manageable,
    )


def test_openings_require_context_explicit_arming_and_valid_inputs(panel):
    opens = []
    blocks = []
    panel.open_prepare_requested.connect(lambda *values: opens.append(values))
    panel.openings_blocked_changed.connect(blocks.append)

    assert not panel.arm_openings.isEnabled()
    assert not panel.refresh.isEnabled()
    assert not panel.prepare_open.isEnabled()
    panel.set_context(DEMO_SCOPE)
    assert panel.refresh.isEnabled()
    assert not panel.arm_openings.isChecked()
    assert not panel.quantity.isEnabled()
    panel.set_candidates((
        ("FIXTURE.FIRST.IP", "Même libellé"),
        ("FIXTURE.SECOND.IP", "Même libellé"),
    ))
    panel.arm_openings.click()
    assert blocks == [False]
    assert panel.product.currentData() is None
    assert panel.direction.currentData() is None
    assert not panel.prepare_open.isEnabled()
    panel.product.setCurrentIndex(2)
    panel.direction.setCurrentIndex(panel.direction.findData("SELL"))
    panel.quantity.setText("0,5")
    panel.stop_distance.setText("NaN")
    assert not panel.prepare_open.isEnabled()
    panel.stop_distance.setText("4.25")
    panel.prepare_open.click()
    assert opens == [("FIXTURE.SECOND.IP", "SELL", "0.5", "4.25", "")]
    for invalid in ("0", "NaN", "-12"):
        panel.limit_distance.setText(invalid)
        assert not panel.prepare_open.isEnabled()
    panel.limit_distance.setText("12,5")
    panel.prepare_open.click()
    assert opens[-1] == ("FIXTURE.SECOND.IP", "SELL", "0.5", "4.25", "12.5")

    panel.set_openings_blocked(True)
    assert not panel.arm_openings.isChecked()
    assert not panel.prepare_open.isEnabled()
    panel.set_context("different-generation")
    assert panel.product.count() == 1
    assert panel.direction.currentIndex() == -1
    assert panel.stop_distance.text() == ""
    assert panel.limit_distance.text() == ""


def test_positions_only_submit_preparation_and_preserve_protection(panel):
    stops = []
    closes = []
    refreshes = []
    checks = []
    panel.stop_prepare_requested.connect(lambda *value: stops.append(value))
    panel.close_prepare_requested.connect(closes.append)
    panel.refresh_requested.connect(lambda: refreshes.append(True))
    panel.reconcile_requested.connect(lambda: checks.append(True))
    panel.set_context(DEMO_SCOPE)
    panel.set_positions((_position(manageable=False),))
    panel.positions.selectRow(0)
    assert not panel.prepare_stop.isEnabled()
    assert not panel.prepare_close.isEnabled()
    panel.set_positions((_position(),))
    panel.positions.selectRow(0)
    panel.stop_level.setText("111,25")
    panel.prepare_stop.click()
    panel.prepare_close.click()
    assert stops == [("opaque-position-ref", "111.25")]
    assert closes == ["opaque-position-ref"]
    assert all(
        panel.positions.item(0, column).text() != "opaque-position-ref"
        for column in range(panel.positions.columnCount())
    )

    panel.set_reconciliation_required(True)
    assert panel.refresh.isEnabled()
    assert panel.reconcile.isEnabled()
    assert not panel.prepare_stop.isEnabled()
    assert not panel.prepare_close.isEnabled()
    assert not panel.arm_openings.isEnabled()
    panel.refresh.click()
    panel.reconcile.click()
    assert refreshes == [True]
    assert checks == [True]

    panel.set_busy(True)
    assert not panel.refresh.isEnabled()
    assert not panel.reconcile.isEnabled()
    panel.set_context(None)
    assert panel.positions.rowCount() == 0


def test_indicative_estimates_recalculate_and_require_pilot_instrument(panel):
    panel.set_context(DEMO_SCOPE)
    panel.set_candidates(((PILOT_EPIC, "France 40"), ("FIXTURE.OTHER.IP", "Autre")))
    panel.arm_openings.click()
    panel.product.setCurrentIndex(1)
    panel.quantity.setText("0,5")
    panel.stop_distance.setText("15")
    assert panel.stop_estimate.text() == "Perte indicative au stop -7,50 EUR"
    assert panel.limit_estimate.text() == "Gain brut indicatif —"

    panel.limit_distance.setText("25")
    panel.stop_distance.setText("20,5")
    assert panel.stop_estimate.text() == "Perte indicative au stop -10,25 EUR"
    assert panel.limit_estimate.text() == "Gain brut indicatif +12,50 EUR"

    panel.quantity.setText("1")
    assert panel.stop_estimate.text().endswith("—")
    assert panel.limit_estimate.text().endswith("—")
    panel.quantity.setText("0,50")
    panel.stop_distance.clear()
    assert panel.stop_estimate.text().endswith("—")
    assert panel.limit_estimate.text().endswith("+12,50 EUR")
    panel.limit_distance.setText("NaN")
    assert panel.limit_estimate.text().endswith("—")

    panel.limit_distance.setText("25")
    panel.product.setCurrentIndex(2)
    assert panel.limit_estimate.text().endswith("—")
    panel.product.setCurrentIndex(1)
    assert panel.limit_estimate.text().endswith("+12,50 EUR")
    panel.set_context(None)
    assert panel.limit_estimate.text().endswith("—")


@pytest.mark.parametrize("answer", [QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.Yes])
def test_confirmation_is_plain_default_no_and_only_yes_emits(panel, application, answer):
    accepted = []
    observed = []
    panel.set_context(DEMO_SCOPE)
    panel.confirmation_requested.connect(accepted.append)

    def answer_dialog():
        dialog = application.activeModalWidget()
        assert isinstance(dialog, QtWidgets.QMessageBox)
        observed.append(
            (
                dialog.defaultButton() == dialog.button(QtWidgets.QMessageBox.No),
                dialog.textFormat(),
                dialog.text(),
            )
        )
        dialog.button(answer).click()

    QtCore.QTimer.singleShot(0, answer_dialog)
    panel.present_confirmation("opaque-ticket", "CFD fixture <b>safe text</b>")
    application.processEvents()
    assert observed and observed[0][:2] == (True, QtCore.Qt.PlainText)
    assert "<b>safe text</b>" in observed[0][2]
    assert accepted == (["opaque-ticket"] if answer == QtWidgets.QMessageBox.Yes else [])


@pytest.mark.parametrize("invalidate", ["switch", "hide", "reconcile"])
def test_visible_confirmation_is_cancelled_when_scope_changes(panel, application, invalidate):
    accepted = []
    panel.set_context(DEMO_SCOPE)
    panel.confirmation_requested.connect(accepted.append)
    invalidate_scope = {
        "switch": lambda: panel.set_context("other-demo-account"),
        "hide": panel.hide,
        "reconcile": lambda: panel.set_reconciliation_required(True),
    }
    QtCore.QTimer.singleShot(0, invalidate_scope[invalidate])
    panel.present_confirmation("opaque-ticket", "CFD fixture")
    application.processEvents()
    assert accepted == []
    assert panel._confirmation is None
