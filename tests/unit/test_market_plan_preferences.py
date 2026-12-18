"""Exercise the real settings path with a temporary config and no network capability."""
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.app.config import AppConfig, IGEnvironment, load_config, save_config
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    PlanCostEstimate,
    TradingMode,
    TradingPreferences,
)
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.ui.pages.settings_page import SettingsPage
from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

NOW = datetime(2026, 12, 17, 7, 42, tzinfo=UTC)
ACCOUNT = "SYNTHETIC-DEMO"


def _forbidden(*args, **kwargs):
    raise AssertionError("This settings replay must not contact a provider")


class _NoTransport:
    request = staticmethod(_forbidden)


def _open_shell(path: Path):
    store = SQLiteStore(path.with_suffix(".sqlite"))
    store.initialize()
    journal = JournalEventRepository(store)
    runtime = TradingRuntime()
    adapter = IGRestAdapter(
        environment=IGEnvironment.DEMO, read_only=True, http_client=_NoTransport(),
    )
    runtime.replace_ig_connection_for_legacy_migration(
        ActiveIGConnection(IGEnvironment.DEMO, ACCOUNT, [], adapter)
    )
    runtime.publish_account_header(replace(
        runtime.read_account_header(), ig_environment="demo", ig_rest_status="connected",
        account_id=ACCOUNT,
    ))
    config = load_config(path)
    trading = TradingWorkspaceController(runtime, journal)
    plans = MarketPlansController(
        config, MarketCandleRepository(store), journal, key_reader=_forbidden, analyzer=_forbidden,
        now=lambda: NOW,
    )
    trading._timer.stop()
    plans._timer.stop()
    shell = MainWindowV2(
        config=config, config_path=path, facade=RuntimeUIFacade(runtime),
        trading_runtime=runtime, trading_controller=trading, market_plans_controller=plans,
        workspace_persistence=True,
    )
    shell.resize(1280, 768)
    shell.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    shell.show()
    shell.router.open_page("settings")
    page = shell.stack.currentWidget()
    assert isinstance(page, SettingsPage)
    assert page.automation is not None
    return shell, page.automation, plans, trading


def test_ai_draft_survives_reconnection_and_save_survives_shell_restart(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path = tmp_path / "settings.json"
    initial = TradingPreferences().with_account(
        "demo", ACCOUNT, AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",),
        ),
    ).with_account("live", ACCOUNT, AccountTradingPreferences(mode=TradingMode.MANUAL))
    save_config(AppConfig(trading_preferences=initial), path)
    shell, panel, plans, trading = _open_shell(path)
    try:
        app.processEvents()
        assert panel.mode.currentData() == "automatic" and "sur demande" in panel._active.text()
        assert (panel.web_timeout.value(), panel.synthesis_timeout.value()) == (110, 60)
        trading.suspend()
        panel.market_plans_automatic.click()
        panel.ai_daily_limit.setValue(6)
        panel.web_timeout.setValue(100)
        panel.synthesis_timeout.setValue(55)
        assert "non enregistrées" in panel._notice.text()
        assert plans._preferences == initial
        shell.router.set_trading_account("demo", None, None)
        assert not panel.mode.isEnabled() and panel.market_plans_automatic.isChecked()
        shell.router.set_trading_account("demo", ACCOUNT, "EUR")
        shell.router.open_page("dashboard")
        shell.router.open_page("settings")
        assert panel.market_plans_automatic.isChecked() and "sur demande" in panel._active.text()
        assert panel._notice.isVisible() and panel.save.isVisible()
        panel.save.click()
        expected = replace(
            initial, market_plans_automatic=True, ai_daily_limit=6,
            market_plans_web_timeout_seconds=100, market_plans_synthesis_timeout_seconds=55,
        )
        assert load_config(path).trading_preferences == plans._preferences == expected
        assert trading.paused
        assert "enregistrées sur ce PC" in panel._notice.text()
        assert "Actualisation automatique" in panel._active.text()
        assert plans.next_automatic == NOW
    finally:
        shell.close()
    shell, panel, plans, _ = _open_shell(path)
    try:
        app.processEvents()
        assert (panel.web_timeout.value(), panel.synthesis_timeout.value()) == (100, 55)
        assert panel.market_plans_automatic.isChecked()
        assert not panel._notice.text()
        assert plans._preferences == expected
        assert plans.next_automatic == NOW
        assert "automatique" in plans.analysis_status
    finally:
        shell.close()


def test_invalid_draft_and_disk_failure_keep_effective_settings_and_explain_error(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path = tmp_path / "settings.json"
    shell, panel, plans, _ = _open_shell(path)
    try:
        app.processEvents()
        initial = plans._preferences
        panel.market_plans_automatic.click()
        panel.market_plans_model.clear()
        panel.save.click()
        assert "modèle" in panel._notice.text() and "non enregistrées" in panel._notice.text()
        panel.market_plans_model.setText(initial.market_plans_model)
        panel.web_timeout.setValue(125)
        panel.save.click()
        assert "180 s" in panel._notice.text()
        panel.web_timeout.setValue(110)
        panel.mode.setCurrentIndex(panel.mode.findData("automatic"))
        panel.save.click()
        assert "stratégie" in panel._notice.text()
        panel.mode.setCurrentIndex(panel.mode.findData("read_only"))
        assert plans._preferences == initial and not path.exists()
        with pytest.MonkeyPatch.context() as patch:
            def unavailable(*_args):
                raise OSError("test")

            patch.setattr("trading_ig_assistant.ui.shell.main_window_v2.save_config", unavailable)
            panel.save.click()
        assert "échoué" in panel._notice.text() and "non enregistrées" in panel._notice.text()
        assert "sur demande" in panel._active.text() and panel.market_plans_automatic.isChecked()
        assert plans._preferences == initial and not path.exists()
        panel.save.click()
        assert plans._preferences == replace(initial, market_plans_automatic=True)
        assert "en pause" in panel._active.text()
        assert plans.next_automatic is None and plans.can_analyze
        panel.ai_daily_limit.setValue(1)
        panel.save.click()
        assert plans.next_automatic is None and plans.can_analyze
        assert panel.market_plans_automatic.isChecked()
    finally:
        shell.close()


@pytest.mark.parametrize("web,synthesis", [(0, 60), (True, 60), (110, 71), (110, "60")])
def test_invalid_disk_timeouts_restore_only_deadlines(web, synthesis, caplog):
    preferences = TradingPreferences(market_plans_automatic=True, ai_daily_limit=7)
    updates = dict(
        market_plans_web_timeout_seconds=web, market_plans_synthesis_timeout_seconds=synthesis,
    )
    with pytest.raises(ValueError):
        replace(preferences, **updates)
    assert TradingPreferences.from_mapping(preferences.to_file_dict() | updates) == preferences
    assert "Invalid market plan timeouts" in caplog.text


def test_plan_costs_are_opt_in_and_round_trip_independently_of_order_mode(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path = tmp_path / "settings.json"
    market = CanonicalUnderlyingId.SPOT_GOLD
    expected = ((market, PlanCostEstimate.parse("0,15", "0.025")),)
    shell, panel, plans, _ = _open_shell(path)
    try:
        app.processEvents()
        slippage, financing = panel.estimates[market]
        assert slippage.text() == financing.text() == ""
        slippage.setText("0,15")
        panel.save.click()
        assert "deux coûts" in panel._notice.text()
        assert not plans._preferences.plan_estimates and not path.exists()
        financing.setText("0.025")
        shell.router.set_trading_account("demo", None, None)
        assert "non enregistrées" in panel._notice.text()
        panel.save.click()
        assert load_config(path).trading_preferences.plan_estimates == expected
        assert plans._preferences.plan_estimates == expected
        assert not plans._preferences.accounts
    finally:
        shell.close()
    shell, panel, plans, _ = _open_shell(path)
    try:
        app.processEvents()
        slippage, financing = panel.estimates[market]
        assert (slippage.text(), financing.text()) == ("0,15", "0,025")
        assert plans._preferences.plan_estimates == expected
        slippage.clear()
        financing.clear()
        panel.save.click()
        assert not load_config(path).trading_preferences.plan_estimates
    finally:
        shell.close()


def test_priority_hours_are_explicit_and_survive_restart_with_existing_settings(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path = tmp_path / "settings.json"
    initial = TradingPreferences(market_plans_automatic=True, ai_daily_limit=10)
    legacy = initial.to_file_dict()
    del legacy["market_plans_priority_hours_utc"]
    assert TradingPreferences.from_mapping(legacy) == initial
    save_config(AppConfig(trading_preferences=initial), path)
    shell, panel, plans, _ = _open_shell(path)
    try:
        app.processEvents()
        assert panel.priority_hours.text() == "" and plans._preferences.plan_priority == ()
        for invalid in ("25", "7,7", "12,10", "0,4,8,12,16,20", "9:45"):
            panel.priority_hours.setText(invalid)
            panel.save.click()
            assert "heures" in panel._notice.text()
            assert load_config(path).trading_preferences == initial
        panel.priority_hours.setText("06, 10, 14, 18")
        panel.save.click()
        expected = replace(initial, market_plans_priority_hours_utc=(6, 10, 14, 18))
        assert plans._preferences == load_config(path).trading_preferences == expected
    finally:
        shell.close()
    shell, panel, plans, _ = _open_shell(path)
    try:
        app.processEvents()
        assert panel.priority_hours.text() == "06, 10, 14, 18"
        assert not panel._notice.text()
        assert plans._preferences.plan_priority == (6, 10, 14, 18)
        panel.market_plans_automatic.click()
        panel.save.click()
        assert plans._preferences.plan_priority is None
        assert plans._preferences.market_plans_priority_hours_utc == (6, 10, 14, 18)
    finally:
        shell.close()
