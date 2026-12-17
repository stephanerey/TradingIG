"""Scope and navigation checks for the passive account views. No real IG access."""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoPosition,
    DemoWorkingOrder,
    IGClosedTrade,
    IGClosedTrades,
)
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoController,
    ManualDemoSubmissionStatus,
)
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.trading_workflow import WorkflowSnapshot, WorkspaceLedger
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.diagnostics_page import DiagnosticsPage
from trading_ig_assistant.ui.pages.history_page import HistoryPage
from trading_ig_assistant.ui.pages.positions_page import PositionsPage
from trading_ig_assistant.ui.pages.trading_workspace import LedgerRow, TradingWorkspace
from trading_ig_assistant.ui.pages.trading_workspace_presenter import render_workflow
from trading_ig_assistant.ui.theme import ThemeManager

NOW = datetime(2026, 12, 17, 7, 42, tzinfo=UTC)
BUY, SELL = OrderDirection.BUY, OrderDirection.SELL


def _snapshot():
    pilot = DemoPosition(
        "position-demo", "ref-demo", PILOT_EPIC, BUY, D("0.5"), "EUR", D("8075.5"),
        D("8015.5"), D("8195.5"), False, False, "INDICES", D(1), "TRADEABLE",
    )
    gold = replace(
        pilot, deal_id="gold", epic="CS.D.CFEGOLD.CEF.IP", direction=SELL, currency="USD",
        size=D("1"), level=D("3685.30"), stop_level=D("3705.30"), limit_level=None,
    )
    order = DemoWorkingOrder(
        "order-demo", PILOT_EPIC, SELL, D("0.5"), "EUR", D("8110.5"), "LIMIT", D(40), D(80),
        "GOOD_TILL_CANCELLED", None, False, False, "INDICES", "-",
    )
    timed = replace(
        order, deal_id="order-later", time_in_force="GOOD_TILL_DATE",
        good_till_date_utc=NOW + timedelta(hours=4), direction=BUY, order_type="STOP",
        level=D("8120.5"), limit_distance=None,
    )
    closed = IGClosedTrades(
        (IGClosedTrade("past", NOW, "France 40", "EUR", D("5.5"), D(8019), D(8030)),), False,
    )
    return WorkflowSnapshot(
        ledger=WorkspaceLedger((pilot, gold), (order, timed), closed), pending=True
    )


def _render(workspace, language, *, mode="manual", current=None):
    workspace.set_status(mode=mode, account="IG DÉMO", scope="demo")
    render_workflow(
        workspace, current or _snapshot(), language=language, now=NOW,
        quote=DemoQuote(D("8095.5"), D("8098.0"), NOW, NOW), can_manage=mode != "read_only",
    )


@pytest.fixture
def views():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    workspace = TradingWorkspace(language)
    calls = []

    class FakeController(ManualDemoController):
        def _start(self, action, operation):
            calls.append(action)

        def set_openings_blocked(self, value):
            calls.append(("openings", value))

    controller = FakeController(
        SimpleNamespace(active_ig_connection=None), SimpleNamespace(),
        workspace_preferences=lambda *_: None,
    )
    positions = PositionsPage(language, controller, workspace=workspace)
    positions.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    positions.resize(990, 510)
    positions.manual_tool_changed.connect(lambda opened: calls.append(("tool", opened)))
    workspace.submit_requested.connect(lambda ids: calls.append(("submit", ids)))
    workspace.stop_requested.connect(lambda key: calls.append(("stop", key)))
    workspace.close_requested.connect(lambda key: calls.append(("close", key)))
    workspace.pause_requested.connect(lambda: calls.append("pause"))
    positions.show()
    try:
        yield app, language, workspace, controller, positions, calls
    finally:
        positions.close()
        workspace.close()
        controller.close()
        language.close()
        app.processEvents()


def _capture(page, name):
    if output := os.getenv("TRADINGIG_REVIEW_PROOF_DIR"):
        app = QtWidgets.QApplication.instance()
        old_palette, old_sheet = app.palette(), app.styleSheet()
        try:
            ThemeManager().apply(app)
            app.processEvents()
            destination = Path(output)
            destination.mkdir(parents=True, exist_ok=True)
            assert page.grab().save(str(destination / name))
        finally:
            app.setStyleSheet(old_sheet)
            app.setPalette(old_palette)


@pytest.mark.parametrize("mode", ["read_only", "manual", "automatic"])
def test_consultation_never_arms_and_only_management_emits_intent(views, mode):
    app, lang, workspace, controller, page, calls = views
    _render(workspace, lang, mode=mode)
    if mode == "manual":
        controller.context_changed.emit("manual-scope")
    page.show_section("positions")
    opened = page.ledger_open
    opened.table.selectRow(0)
    app.processEvents()
    assert opened.model.rowCount() == 2 and opened.model.index(0, 5).data() == "≈ +10,00 EUR"
    assert opened.model.index(1, 0).data() == "Or Spot · USD"
    assert opened.model.index(1, 3).data() == "3685,30"
    assert opened.adjust.isVisible() == (mode != "read_only")
    assert opened.exit_position.isVisible() == (mode != "read_only")
    if mode == "manual":
        _capture(page, "positions.png")
    page.show_section("orders")
    app.processEvents()
    assert page.tabs.currentWidget() is page.ledger_orders
    orders = page.ledger_orders.model
    assert orders.rowCount() == 2 and page.verification.model.rowCount() == 1
    assert orders.index(0, 4).data() == "8150,5 / 8030,5"
    assert orders.index(0, 6).data() == "Jusqu’à annulation"
    assert orders.index(1, 4).data() == "8080,5 / —"
    assert orders.index(1, 6).data().endswith("12:42 CET")
    assert page.manage_orders.isVisible() == (mode == "manual")
    assert not page.working_orders_panel.isVisible()
    if mode == "manual":
        _capture(page, "ordres-differes.png")
    page.tabs.setCurrentWidget(page.verification)
    assert page.reconcile.isVisible() == (mode == "manual")
    assert not calls
    if mode == "manual":
        page.reconcile.click()
        assert calls == ["reconcile"]
        calls.clear()
    page.show_section("positions")
    opened.table.selectRow(0)
    state = _snapshot()
    reversed_ledger = replace(state.ledger, positions=tuple(reversed(state.ledger.positions)))
    _render(workspace, lang, mode=mode, current=replace(state, ledger=reversed_ledger))
    assert opened.table.selectionModel().selectedRows()[0].row() == 1
    opened.adjust.click()
    opened.exit_position.click()
    assert calls == (
        [] if mode == "read_only" else [("stop", "position-demo"), ("close", "position-demo")]
    )
    calls.clear()
    workspace.set_status(mode=mode, account="IG DÉMO", scope="new-generation")
    app.processEvents()
    assert opened.model.rowCount() == 0 and not opened.exit_position.isEnabled()
    opened.exit_position.click()
    assert not calls


def test_order_edits_are_separate_and_return_to_consultation_on_scope_change(views, monkeypatch):
    app, lang, workspace, controller, page, calls = views
    _render(workspace, lang)
    controller.context_changed.emit("manual-scope")
    page.show_section("orders")
    app.processEvents()
    assert not calls
    page.manage_orders.click()
    app.processEvents()
    assert calls == [("tool", True), "working_orders"]
    assert page.working_orders_panel.isVisible()
    assert not page.working_orders_panel.new_order.isVisible()
    assert not page.working_orders_panel.arm_openings.isVisible()
    managed = page.working_orders_panel
    controller.reconciliation_required_changed.emit(False)
    controller.openings_blocked_changed.emit(False)
    controller._set_working_orders((_snapshot().ledger.orders[0],))
    row = controller._working_orders.rows[0]
    managed.orders.selectRow(0)
    assert managed.edit_order.isEnabled() and managed.cancel_order.isEnabled()
    assert not managed.prepare_order.isEnabled()
    intents = []
    monkeypatch.setattr(controller, "prepare_pending_edit",
                        lambda order, *_: intents.append(("edit", order)))
    monkeypatch.setattr(controller, "prepare_pending_cancel",
                        lambda order: intents.append(("cancel", order)))
    QtCore.QTimer.singleShot(0, lambda: QtWidgets.QApplication.activeModalWidget().accept())
    managed.edit_order.click()
    managed.cancel_order.click()
    assert intents == [("edit", row.order_id), ("cancel", row.order_id)]
    managed.prepare_order.click()
    assert calls == [("tool", True), "working_orders"]
    controller.context_changed.emit(None)
    assert calls[-1] == ("tool", False)
    assert not page.working_orders_panel.isVisible()
    assert not page.manage_orders.isVisible()
    assert page.tabs.currentWidget() is page.ledger_orders


def test_local_history_never_masquerades_as_ig_and_simulation_tabs_are_unique(views):
    app, lang, workspace, controller, positions, calls = views
    _render(workspace, lang)
    history = HistoryPage(lang)
    history.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    history.bind_workspace(workspace)
    monitoring = QtWidgets.QLabel("monitoring")
    try:
        for _ in range(2):
            history.install_simulations(positions, monitoring)
        history.resize(980, 600)
        history.show()
        assert history.tabs.currentWidget() is history.ig_closed
        assert history.origin.currentData() == "ig"
        assert not history.journal_table.isVisible()
        assert "5,50 EUR" in history.ig_closed.status.text()
        assert history.ig_closed.model.rowCount() == 1
        history.ig_closed.table.selectRow(0)
        _capture(history, "historique-ig.png")
        rows, summary = workspace.ledger_snapshot()
        workspace.set_ledger((*rows,
            LedgerRow("confirmed", "Or", "reconcile", "Confirmé", source_state="sent"),
            LedgerRow("lost", "France", "missed", "Expirée", source_state="missed"),
        ), summary=summary)
        assert history.sent_orders.model.rowCount() == 1
        assert positions.verification.model.rowCount() == 1
        history.origin.setCurrentIndex(1)
        assert not history.ig_closed.isVisible()
        assert history.journal_table.isVisible()
        history.simulations_requested.connect(history.show_strategy_lab)
        history.test_strategy.click()
        assert history.tabs.currentWidget() is history.strategy_lab_tab
        assert not history.origin.isVisible() and not history.journal_table.isVisible()
        history.tabs.setCurrentWidget(history.missed)
        assert history.missed.model.rowCount() == 1
        assert history.tabs.indexOf(monitoring) >= 0
        assert history.tabs.indexOf(positions.paper_panel) >= 0
        history.show_section("history")
        assert history.origin.currentData() == "local"
        lang.set_locale("en_US")
        history.retranslate_ui()
        assert history.origin.currentText() == "Local simulation"
        app.processEvents()
        assert not calls
    finally:
        history.close()


def test_manual_uncertainty_is_not_an_order(views):
    app, lang, workspace, controller, page, calls = views
    _render(workspace, lang, current=WorkflowSnapshot(ledger=WorkspaceLedger((), (), None)))
    page.show_section("orders")
    controller.context_changed.emit("manual-scope")
    controller.submission_status_changed.emit(ManualDemoSubmissionStatus("manual_demo.error.pending"))
    app.processEvents()
    assert page.ledger_orders.model.rowCount() == 0
    assert page.tabs.isTabVisible(page.tabs.indexOf(page.verification))
    page.tabs.setCurrentWidget(page.verification)
    assert page.reconcile.isEnabled() and page.manual_demo_submission.isVisible()
    controller.submission_status_changed.emit(ManualDemoSubmissionStatus("manual_demo.reconciled"))
    assert not page.tabs.isTabVisible(page.tabs.indexOf(page.verification))
    assert not calls

    # An initial failed account read must still offer recovery without inventing an order.
    controller.reconciliation_required_changed.emit(True)
    controller.status_changed.emit("manual_demo.error.unavailable")
    page.tabs.setCurrentWidget(page.verification)
    assert page.reconcile.isEnabled() and page.verification.model.rowCount() == 0
    assert "échoué" in page.verify_hint.text()
    assert not calls


def test_diagnostics_uses_single_source_panel_and_no_second_strategy_table(views):
    _, lang, *_ = views
    diagnostics = DiagnosticsPage(lang)
    panel = QtWidgets.QLabel("sources")
    diagnostics.install_source_details(panel)
    diagnostics.install_source_details(panel)
    diagnostics.show_source_details()
    assert diagnostics.tabs.currentWidget().isAncestorOf(panel)
    assert sum(
        1 for i in range(diagnostics.tabs.count())
        if diagnostics.tabs.tabText(i) == "Sources de veille"
    ) == 1
    assert not hasattr(diagnostics, "research_table")
    diagnostics.close()



def test_main_window_consultation_and_explicit_order_management(tmp_path, monkeypatch):
    from trading_ig_assistant.adapters.ig_rest import IG_DEMO_BASE_URL
    from trading_ig_assistant.app.config import AppConfig, IGEnvironment
    from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
    from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
    from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
    from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
    from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
    from trading_ig_assistant.domain.instruments import Account
    from trading_ig_assistant.domain.trading_preferences import (
        AccountTradingPreferences,
        TradingMode,
    )
    from trading_ig_assistant.persistence.repositories import JournalEventRepository
    from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
    from trading_ig_assistant.ui.shell import trading_workspace_binding
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    config = AppConfig()
    account_id = "DEMO-SAMPLE-42"
    mode = AccountTradingPreferences(mode=TradingMode.MANUAL)
    config.trading_preferences = config.trading_preferences.with_account("demo", account_id, mode)
    settings = config.trading_preferences
    store = SQLiteStore(tmp_path / "fake-broker.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    runtime = TradingRuntime()
    calls = []

    class Clock:
        @staticmethod
        def now(tz):
            return NOW.astimezone(tz)

    def amount(value):
        return Amount(D(value), "EUR", DataProvenance(
            "fixture", NOW, NOW, "fake-portfolio", Availability.READY,
        ))

    monkeypatch.setattr(trading_workspace_binding, "datetime", Clock)
    monkeypatch.setattr(runtime, "read_manual_demo_quote", lambda generation: DemoQuote(
        D("8095.5"), D("8098.0"), NOW, NOW,
    ))

    class Manual(ManualDemoController):
        def _start(self, action, operation):
            calls.append(action)

    class Trading(TradingWorkspaceController):
        def _start(self, **kwargs):
            calls.append(("request", kwargs))

        def set_manual_tool_open(self, opened):
            calls.append(("manual", opened))
            super().set_manual_tool_open(opened)

    manual = Manual(
        runtime, journal,
        workspace_preferences=lambda env, key: settings.account(env.value, key),
    )
    trading = Trading(runtime, journal)
    trading._timer.stop()
    window = MainWindowV2(
        config=config, config_path=tmp_path / "config.json", facade=RuntimeUIFacade(runtime),
        trading_runtime=runtime, trading_controller=trading, manual_demo_controller=manual,
    )
    window.resize(1280, 1024)
    window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    window.show()
    try:
        # Even context validation sees only a synthetic connected CFD account.
        adapter = SimpleNamespace(
            environment=IGEnvironment.DEMO, base_url=IG_DEMO_BASE_URL,
            session=SimpleNamespace(current_account_id=account_id),
        )
        account = Account(account_id, "Exemple", "CFD", "EUR")
        connection = ActiveIGConnection(IGEnvironment.DEMO, account_id, [account], adapter)
        runtime.replace_ig_connection_for_legacy_migration(connection)
        runtime.begin_generation()
        runtime.publish_account_header(replace(
            runtime.read_account_header(), account_id=account_id, product_account_type="CFD",
            ig_environment="demo", ig_rest_status="connected", ig_stream_status="live",
            equity=amount("10010"), account_balance=amount("10000"),
            available_funds=amount("9200"), account_profit_loss=amount("10"),
            generated_at_utc=NOW, open_positions_count=2,
        ))
        window._on_runtime_connection_changed(connection)
        window.account_header.set_connection_controls_available(True)
        window.account_header.set_accounts((account,), account_id)
        trading.snapshot = _snapshot()
        window._trading_binding._render()
        app.processEvents()
        scope, blocked = manual._scope, manual._are_openings_blocked()
        assert scope is not None
        for key in ("positions", "orders", "history", "simulations", "diagnostics", "orders"):
            window.sidebar._buttons[key].click()
            app.processEvents()
            assert window.router.current_key == key
            assert not trading._manual_tool_open and not trading.paused
            assert config.trading_preferences == settings
            assert manual._scope is scope and manual._are_openings_blocked() is blocked
            assert runtime.active_ig_connection is connection
            assert not calls

        page = window.stack.currentWidget()
        assert page is window.router._pages["positions"]
        assert page.tabs.currentWidget() is page.ledger_orders
        assert page.ledger_orders.model.rowCount() == 2
        page.manage_orders.click()
        app.processEvents()
        assert calls == [("manual", True), "working_orders"]
        assert trading._manual_tool_open
        window.sidebar._buttons["positions"].click()
        app.processEvents()
        assert calls == [("manual", True), "working_orders", ("manual", False)]
        assert not trading._manual_tool_open
        assert page.tabs.currentWidget() is page.ledger_open
        page.ledger_open.table.selectRow(0)
        app.processEvents()
        _capture(window, "positions-fenetre.png")
    finally:
        window.close()
        app.processEvents()
        assert not trading.busy and not manual.busy
