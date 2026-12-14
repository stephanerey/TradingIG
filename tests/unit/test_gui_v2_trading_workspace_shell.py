from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from PyQt5 import QtTest, QtWidgets

from trading_ig_assistant.adapters.credentials import InMemoryApiKeyStore, InMemoryCredentialStore
from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC
from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.app import qt_catalogue_controller
from trading_ig_assistant.app.config import (
    ApiProviderConfig,
    AppConfig,
    IGEnvironment,
    WorkspaceState,
    load_config,
    save_config,
)
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.app.projections.health import HealthServiceVM
from trading_ig_assistant.app.projections.trading_market_brief import ArchivedTechnicalNote
from trading_ig_assistant.app.qt_market_watch_controller import MarketWatchController
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchSourceState
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductType, TradableProduct
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.trading_workflow import (
    TradingIdea,
    WorkflowSnapshot,
    WorkspaceProposal,
)
from trading_ig_assistant.ui.pages.macro_page import MacroPage
from trading_ig_assistant.ui.pages.scanner_page import ScannerPage
from trading_ig_assistant.ui.pages.settings_page import SettingsPage
from trading_ig_assistant.ui.pages.trading_workspace import TradingWorkspace
from trading_ig_assistant.ui.shell import main_window_v2
from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2


class _NoTransport:
    def request(self, *_args, **_kwargs):
        raise AssertionError("This native shell test must not use a broker transport")


class _EmptyIGProfiles(InMemoryCredentialStore):
    def load_profile(self, _environment: str, _username: str) -> None:
        return None


def _wait_for(predicate) -> None:
    for _ in range(120):
        if predicate():
            return
        QtTest.QTest.qWait(20)
    assert predicate()


@pytest.fixture
def compact_shell(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    runtime = TradingRuntime()
    config = AppConfig(workspace=WorkspaceState(active_page="macro"))
    store = SQLiteStore(tmp_path / "workspace.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    trading = TradingWorkspaceController(runtime, journal)
    watch = MarketWatchController(MarketWatchService((), journal))
    shell = MainWindowV2(
        config=config, config_path=tmp_path / "settings.json", facade=RuntimeUIFacade(runtime),
        market_watch_controller=watch, trading_runtime=runtime, trading_controller=trading,
    )
    shell.resize(1366, 768)
    shell.show()
    app.processEvents()
    try:
        yield shell, runtime, trading
    finally:
        shell.close()
        _wait_for(lambda: not shell.isVisible())
        assert trading._closing
        assert not trading.busy


def test_daily_shell_routes_tools_and_keeps_settings_separate(compact_shell):
    shell, _runtime, _trading = compact_shell
    page = shell.stack.currentWidget()
    assert shell.router.current_key == "dashboard"
    assert isinstance(page, TradingWorkspace)
    assert shell.minimumSizeHint().width() <= 1366
    assert shell.minimumSizeHint().height() <= 768
    assert [page.tabs.tabText(i) for i in range(page.tabs.count())] == ["Opportunités", "Carnet"]
    assert not shell.macro_bar.isVisible()
    assert set(shell.sidebar._buttons) == {"dashboard", "settings"}
    assert page.submit_button.isHidden() and page.pause_button.isHidden()

    menu = shell.sidebar._tools.menu()
    macro = next(action for action in menu.actions() if action.text() == "Macro / IA")
    macro.trigger()
    details = shell.stack.currentWidget()
    assert isinstance(details, MacroPage)
    assert details.tabs.isTabVisible(4) and not details.tabs.isTabVisible(0)
    assert details.market_watch_panel.run_button.isHidden()
    assert details.market_watch_panel.refresh_button.isHidden()
    assert details.market_watch_panel.auto_start_checkbox.isHidden()
    assert details.sentiment_panel.news_analysis_button.isHidden()

    shell.sidebar._buttons["dashboard"].click()
    page.add_market_button.click()
    scanner = shell.stack.currentWidget()
    assert isinstance(scanner, ScannerPage)
    assert scanner.tabs.tabText(scanner.tabs.currentIndex()) == "Catalogue IG"
    shell.sidebar._buttons["settings"].click()
    settings = shell.stack.currentWidget()
    assert isinstance(settings, SettingsPage)
    assert settings.tabs.tabText(0) == "Automatisation"
    assert settings.automation is not None
    shell.sidebar._buttons["dashboard"].click()
    assert shell.stack.currentWidget() is page


def test_scanner_fee_settings_persist_and_reach_the_next_scan(compact_shell, tmp_path, monkeypatch):
    shell, runtime, _trading = compact_shell
    config = shell._config
    config.api_providers["openai"] = ApiProviderConfig(enabled=True)
    config.trading_preferences = config.trading_preferences.with_account(
        "demo", "FIXTURE-DEMO-1", AccountTradingPreferences(mode=TradingMode.MANUAL),
    )
    expected_unchanged = config.to_file_dict()
    expected_unchanged.pop("scanner_execution_costs")

    shell.router.open_page("settings")
    settings = shell.stack.currentWidget()
    assert isinstance(settings, SettingsPage)
    panel = settings.scanner_costs
    assert panel is not None
    settings.tabs.setCurrentWidget(panel)
    assert settings.tabs.tabText(settings.tabs.currentIndex()) == "Frais du Scanner"
    assert all(not field.text() for field in panel.fields.values())
    panel.fields["cash_or_dfb"].setText("0")
    panel.fields["barrier"].setText("0,125")
    panel.save.click()
    assert panel.status.text() == shell.language.text("settings.scanner_costs.saved")
    assert panel.fields["cash_or_dfb"].text() == "0,00"
    assert panel.fields["barrier"].text() == "0,125"
    assert panel.fields["option"].text() == ""

    loaded = load_config(tmp_path / "settings.json")
    saved = loaded.to_file_dict()
    saved.pop("scanner_execution_costs")
    assert saved == expected_unchanged
    costs = loaded.scanner_execution_costs
    assert config.scanner_execution_costs == costs
    assert costs.cash_or_dfb_fee_per_unit_per_side == Decimal(0)
    assert costs.barrier_fee_per_unit_per_side == Decimal("0.125")
    assert costs.option_fee_per_unit_per_side is None

    adapter = IGRestAdapter(
        environment=IGEnvironment.DEMO, read_only=True, http_client=_NoTransport(),
    )
    connection = ActiveIGConnection(IGEnvironment.DEMO, "FIXTURE-DEMO-1", [], adapter)
    runtime.replace_ig_connection_for_legacy_migration(connection)
    scanner = ScannerSessionController(
        runtime, IGProductMarketBindingRegistry(config.product_market_bindings), config,
        reference_epics=(PILOT_EPIC,),
    )
    assert runtime.publish_catalogue(build_catalogue_projection(
        generation_id=runtime.generation_id, query=None, generated_at_utc=datetime.now(UTC),
        products=(TradableProduct(PILOT_EPIC, "France 40", ProductType.CASH_OR_DFB),),
    ))
    scanner_fees = []
    original_scan = scanner._scanner.scan

    def capture_fees(**kwargs):
        scanner_fees.append(kwargs["fee_per_unit_per_side"][PILOT_EPIC])
        return original_scan(**kwargs)

    monkeypatch.setattr(scanner._scanner, "scan", capture_fees)
    scanner._run_analysis()
    assert scanner_fees == [Decimal(0)]
    assert runtime.active_ig_connection is connection

    panel.fields["cash_or_dfb"].setText("-1")
    panel.save.click()
    assert panel.status.text() == shell.language.text("settings.scanner_costs.invalid")
    assert config.scanner_execution_costs == costs
    assert load_config(tmp_path / "settings.json").scanner_execution_costs == costs

    def failed_save(*_args):
        raise OSError("fixture disk write failed")

    with monkeypatch.context() as patch:
        patch.setattr(main_window_v2, "save_config", failed_save)
        panel.fields["cash_or_dfb"].setText("1,20")
        panel.save.click()
    assert panel.status.text() == shell.language.text("settings.scanner_costs.save_failed")
    assert config.scanner_execution_costs == costs
    assert load_config(tmp_path / "settings.json").scanner_execution_costs == costs


def _publish_account(shell, runtime, environment: IGEnvironment, account_id: str) -> None:
    adapter = IGRestAdapter(environment=environment, read_only=True, http_client=_NoTransport())
    connection = ActiveIGConnection(environment, account_id, [], adapter)
    runtime.replace_ig_connection_for_legacy_migration(connection)
    runtime.begin_generation()
    now = datetime.now(UTC)
    equity = Amount(Decimal("1000"), "EUR", DataProvenance(
        "fixture", now, now, "fake-portfolio", Availability.READY,
    ))
    runtime.publish_account_header(replace(
        runtime.read_account_header(), account_id=account_id, product_account_type="CFD",
        ig_environment=environment.value, ig_rest_status="connected", ig_stream_status="live",
        equity=equity,
    ))
    shell._on_runtime_connection_changed(connection)


def test_background_refresh_keeps_the_connected_header_visible(compact_shell, monkeypatch):
    shell, runtime, _trading = compact_shell
    header = shell.account_header
    header.set_connection_controls_available(True)
    _publish_account(shell, runtime, IGEnvironment.DEMO, "FIXTURE-DEMO-1")
    header.set_accounts(
        (Account("FIXTURE-DEMO-1", "Principal"), Account("FIXTURE-DEMO-2", "Secondaire")),
        "FIXTURE-DEMO-1",
    )
    _wait_for(lambda: header.connect_button.property("connectionState") == "connected")
    connected_button = header.connect_button
    account_label = header.account_combo.currentText()
    assert connected_button.isEnabled() and header.account_combo.isEnabled()

    refreshing = True
    monkeypatch.setattr(TradingWorkspaceController, "busy", property(lambda _self: refreshing))
    try:
        shell._sync_connection_control_busy(True)
        assert header.connect_button is connected_button
        assert not connected_button.isEnabled() and not header.account_combo.isEnabled()
        assert header.account_combo.currentText() == account_label
        assert "opération est en cours" in connected_button.toolTip()
    finally:
        refreshing = False
        shell._sync_connection_control_busy(False)
    assert connected_button.isEnabled()

    header.set_busy(changing_connection=True, broker_operation=False)
    assert header.connect_button.property("connectionState") == "busy"
    header.set_busy(changing_connection=False, broker_operation=False)


def test_switching_accounts_replaces_opportunities_and_session_mode(compact_shell):
    shell, runtime, trading = compact_shell
    page = shell.stack.currentWidget()
    assert isinstance(page, TradingWorkspace)
    preferences = shell._config.trading_preferences.with_account(
        "demo", "FIXTURE-DEMO-1", AccountTradingPreferences(mode=TradingMode.MANUAL)
    )
    shell._save_trading_preferences(preferences)
    _publish_account(shell, runtime, IGEnvironment.DEMO, "FIXTURE-DEMO-1")

    now = datetime.now(UTC)
    idea = TradingIdea(
        "fixture-signal", PILOT_EPIC, "Proposition du compte DEMO", "momentum_breakout",
        "buy", now, now + timedelta(minutes=5), Decimal(99), Decimal(101),
        Decimal(94), Decimal(122), Decimal(75), None, "", "waiting", "NEWS_EVIDENCE_UNKNOWN",
    )
    trading.snapshot = WorkflowSnapshot((WorkspaceProposal("DEMO-reference", idea),))
    trading.changed.emit(trading.snapshot)
    model = page.opportunities_table.model()
    _wait_for(lambda: model.rowCount() == 1)
    assert model.index(0, 1).data() == "Proposition du compte DEMO"
    assert not page.submit_button.isHidden()
    _publish_account(shell, runtime, IGEnvironment.LIVE, "FIXTURE-LIVE-2")
    _wait_for(lambda: page.submit_button.isHidden() and model.rowCount() == 0)
    assert trading._scope.preferences.mode is TradingMode.READ_ONLY
    assert not page.followed_table.model().rowCount()
    assert "FIXTURE-LIVE-2" not in page._account_label.text()


def test_off_session_followed_contract_displays_dated_reference_analysis(compact_shell):
    shell, _runtime, trading = compact_shell
    workspace = shell.stack.currentWidget()
    assert isinstance(workspace, TradingWorkspace)
    closed_at = datetime.now(UTC) - timedelta(days=1)
    trading.archived_technical = (
        ArchivedTechnicalNote(
            CanonicalUnderlyingId.FRANCE_40, PILOT_EPIC, Decimal(75), closed_at, 75,
        ),
        ArchivedTechnicalNote(
            CanonicalUnderlyingId.US_TECH_100, "IX.D.NASDAQ.IFD.IP", Decimal(72), closed_at, 72,
            origin="reconstructed", closing_price=Decimal("26327.9"),
        ),
        ArchivedTechnicalNote(
            CanonicalUnderlyingId.US_CRUDE, "CC.D.CL.UEF.IP", Decimal(61), closed_at, -61,
            origin="reconstructed", closing_price=Decimal("7642.1"),
        ),
    )
    shell._trading_binding.set_followed((
        "IX.D.CAC.OPTCALL.IP", "IX.D.NASDAQ.IEN.IP", "CC.D.CL.UME.IP",
    ))
    model = workspace.followed_table.model()
    _wait_for(lambda: model.rowCount() == 3)
    assert [model.index(index, 0).data().split(" · ")[0] for index in range(3)] == [
        "France 40", "US Tech 100", "Pétrole US",
    ]
    assert model.index(0, 1).data() == "—"
    assert "75.00/100" in model.index(0, 2).data()
    assert "archive" in model.index(0, 2).data()
    assert "Référence indicative" in model.index(0, 4).data()
    assert model.index(1, 1).data() == "Réf. 26327.90"
    assert model.index(1, 2).data() == "72.00/100 · recalcul M1"
    assert model.index(2, 1).data() == "Réf. 7642.10"
    assert workspace.opportunities_table.model().rowCount() == 0


def test_diagnostics_uses_the_same_public_watch_as_the_dashboard(compact_shell):
    shell, _runtime, _trading = compact_shell
    now = datetime.now(UTC)
    shell.router.set_health_snapshot((HealthServiceVM(
        0, "official-news", Availability.UNAVAILABLE, "not collected",
    ),))
    shell.router.set_market_watch_snapshot(MarketWatchSnapshot(
        True, False, False, (),
        (
            WatchSourceState("public", "Official", "official", 180, "available",
                             last_success_at_utc=now),
            WatchSourceState("calendar", "Calendar", "calendar", 180, "unavailable"),
            WatchSourceState("paid", "Paid", "tavily", 180, "disabled"),
        ),
    ))
    shell.router.open_page("diagnostics")
    table = shell.stack.currentWidget().health_table
    assert table.rowCount() == 1
    assert table.item(0, 0).text() == "Veille mondiale"
    assert table.item(0, 2).text() == "Collecte publique active"
    assert table.item(0, 4).text() == "1/2 sources publiques à jour"


def test_real_v2_bootstrap_constructs_compact_workspace_offline(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    baseline = set(app.topLevelWidgets())
    settings_path = tmp_path / "settings.json"
    database_path = tmp_path / "trade.db"
    cache_path = tmp_path / "cache.json"
    save_config(AppConfig(api_providers={"gdelt": ApiProviderConfig(enabled=False)}), settings_path)
    monkeypatch.delenv("TRADINGIG_X_BEARER_TOKEN", raising=False)
    monkeypatch.setattr(main_window_v2, "configure_logging", lambda: None)
    monkeypatch.setattr(main_window_v2, "emit_session_banner", lambda: None)
    monkeypatch.setattr(main_window_v2, "default_config_path", lambda: settings_path)
    monkeypatch.setattr(main_window_v2, "default_paper_database_path", lambda: database_path)
    monkeypatch.setattr(
        qt_catalogue_controller, "default_discovery_cache_path", lambda _env: cache_path
    )
    monkeypatch.setattr(main_window_v2, "KeyringApiKeyStore", InMemoryApiKeyStore)
    monkeypatch.setattr(main_window_v2, "KeyringCredentialStore", _EmptyIGProfiles)
    monkeypatch.setattr(main_window_v2, "official_market_watch_sources", tuple)
    monkeypatch.setattr(main_window_v2, "market_watch_discovery_sources", lambda **_options: ())

    def reject_network(*_args, **_kwargs):
        raise AssertionError("Startup must not call a live provider during this smoke test")

    monkeypatch.setattr(main_window_v2, "GdeltNewsProvider", reject_network)
    monkeypatch.setattr(main_window_v2, "TavilyNewsProvider", reject_network)
    for name in ("federal_reserve_monetary_news_provider", "ecb_press_news_provider"):
        factory = getattr(main_window_v2, name)
        monkeypatch.setattr(
            main_window_v2, name, lambda factory=factory: factory(fetcher=reject_network)
        )

    def smoke_main_event_loop() -> int:
        window, = [
            widget for widget in app.topLevelWidgets()
            if isinstance(widget, MainWindowV2) and widget not in baseline
        ]
        try:
            assert window.isVisible()
            assert window.router.current_key == "dashboard"
            assert isinstance(window.stack.currentWidget(), TradingWorkspace)
            assert window._trading_runtime.active_ig_connection is None
            assert window._manual_demo_controller is not None
            window.sidebar._buttons["settings"].click()
            assert isinstance(window.stack.currentWidget(), SettingsPage)
        finally:
            window.close()
            _wait_for(lambda: not window.isVisible())
        return 0

    original_palette, original_style = app.palette(), app.styleSheet()
    monkeypatch.setattr(app, "exec", smoke_main_event_loop)
    try:
        assert main_window_v2.run_gui_v2() == 0
    finally:
        app.setStyleSheet(original_style)
        app.setPalette(original_palette)
