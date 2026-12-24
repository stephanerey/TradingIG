"""Badge visibility follows the IG ledger without opening the Positions page."""

from dataclasses import replace

from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.ui.pages.trading_workspace import LedgerRow
from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2
from trading_ig_assistant.ui.theme import ThemeManager


def test_badge_follows_open_positions_before_navigation_and_across_accounts(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    palette, stylesheet = app.palette(), app.styleSheet()
    ThemeManager().apply(app)
    runtime = TradingRuntime()
    store = SQLiteStore(tmp_path / "workspace.sqlite")
    store.initialize()
    trading = TradingWorkspaceController(runtime, JournalEventRepository(store))
    trading._timer.stop()
    shell = MainWindowV2(
        config_path=tmp_path / "settings.json", facade=RuntimeUIFacade(runtime),
        trading_runtime=runtime, trading_controller=trading,
    )
    shell.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    shell.resize(1280, 1024)
    try:
        shell.show()
        app.processEvents()
        shell._trading_binding._timer.stop()
        desk, sidebar = shell.daily, shell.sidebar
        button = sidebar._buttons["positions"]
        badge = sidebar.positions_badge
        header = replace(
            runtime.read_account_header(), account_id="demo", ig_environment="demo",
            ig_rest_status="connected", open_positions_count=None,
        )
        desk.set_session(header)
        first = LedgerRow("a", "Or", "open", "open")
        others = tuple(LedgerRow(key, "Or", key, key)
                       for key in ("pending", "closed", "reconcile", "missed"))
        desk.set_ledger(others)
        assert not badge.isVisible()
        desk.set_ledger((first, replace(first, id="b"), *others))
        app.processEvents()
        assert shell.router.current_key == "dashboard"
        assert badge.isVisible() and badge.text() == "2"
        assert button.accessibleName() == "Positions ouvertes · 2"
        assert button.text() == "Positions"
        assert button.rect().contains(badge.geometry())
        assert button.childAt(badge.geometry().center()) is None
        desk.set_ledger((first, *others))
        assert badge.text() == "1"
        sidebar.set_collapsed(True)
        shell.set_locale("en_US")
        app.processEvents()
        shell._trading_binding._timer.stop()
        assert button.toolTip() == "Open positions · 1"
        assert button.rect().contains(badge.geometry())
        QtTest.QTest.mouseClick(button, QtCore.Qt.LeftButton, pos=badge.geometry().center())
        assert shell.router.current_key == "positions"
        desk.set_ledger(others)
        assert not badge.isVisible() and not badge.text()
        desk.set_ledger((first,))
        desk.set_session(replace(header, account_id="other"))
        assert not badge.isVisible() and desk.ledger_snapshot()[0] == ()
        desk.set_ledger((first,))
        assert badge.isVisible()
        desk.set_session(replace(header, ig_rest_status="disconnected"))
        assert not badge.isVisible()
        desk.set_ledger((first,))
        assert not badge.isVisible()
    finally:
        shell.close()
        shell.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(shell, QtCore.QEvent.DeferredDelete)
        app.setStyleSheet(stylesheet)
        app.setPalette(palette)
        app.processEvents()
