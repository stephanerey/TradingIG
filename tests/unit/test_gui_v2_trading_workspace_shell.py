from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.adapters.credentials import InMemoryApiKeyStore, InMemoryCredentialStore
from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC, VerifiedCfdContract
from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.app import qt_catalogue_controller
from trading_ig_assistant.app.config import (
    ApiProviderConfig,
    AppConfig,
    IGEnvironment,
    ScannerExecutionCostConfig,
    WorkspaceState,
    load_config,
    save_config,
)
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.app.projections.health import HealthServiceVM
from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    DEMO_ASSISTED_NEWS_PROVENANCE,
    qualify_demo_neutral_news,
)
from trading_ig_assistant.app.projections.trading_market_brief import ArchivedTechnicalNote
from trading_ig_assistant.app.qt_market_watch_controller import MarketWatchController
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
from trading_ig_assistant.domain.instruments import Account, MarketDetails
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchSourceState
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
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


@pytest.fixture(scope="module", autouse=True)
def _desktop_app():
    # Keep one Qt application alive through repeated chart and menu creation.
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app
    app.processEvents()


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
        shell.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(shell, QtCore.QEvent.DeferredDelete)


def test_daily_shell_routes_tools_and_keeps_settings_separate(compact_shell):
    shell, _runtime, _trading = compact_shell
    page = shell.stack.currentWidget()
    assert shell.router.current_key == "dashboard"
    assert isinstance(page, TradingWorkspace)
    assert shell.minimumSizeHint().width() <= 1366
    assert shell.minimumSizeHint().height() <= 768
    assert [page.details.tabText(i) for i in range(page.details.count())] == [
        "Analyse TradingIG", "Ticket d’ordre",
    ]
    assert not shell.macro_bar.isVisible()
    assert tuple(shell.sidebar._buttons) == (
        "dashboard", "positions", "orders", "alerts", "macro",
        "history", "simulations", "diagnostics", "settings",
    )
    assert page.submit_button.isHidden() and page.pause_button.isHidden()
    for key in ("positions", "orders", "alerts", "history", "simulations", "macro"):
        shell.sidebar._buttons[key].click()
        assert shell.router.current_key == key
        assert shell.sidebar._buttons[key].isChecked()
        assert not _trading._manual_tool_open
    assert "orders" not in shell.router._pages
    assert "simulations" not in shell.router._pages
    details = shell.stack.currentWidget()
    assert isinstance(details, MacroPage)
    assert details.tabs.count() == 2 and all(details.tabs.isTabVisible(i) for i in (0, 1))
    assert details.market_watch_panel.run_button.isHidden()
    assert details.market_watch_panel.refresh_button.isHidden()
    assert details.market_watch_panel.auto_start_checkbox.isHidden()
    details.show_assessment()
    assert details.sentiment_panel.news_analysis_button.isVisible()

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


def test_new_demo_cfd_gets_four_followed_contracts_and_loads_the_exact_details(
    compact_shell, monkeypatch,
):
    shell, runtime, _trading = compact_shell
    page = shell.stack.currentWidget()
    catalogue = qt_catalogue_controller.CatalogueSearchController(runtime)
    monkeypatch.setattr(shell, "_catalogue_controller", catalogue)
    monkeypatch.setattr(shell, "_workspace_persistence", True)
    monkeypatch.setattr(catalogue, "load_cached_inventory", lambda _environment: None)
    expected = (
        "IX.D.CAC.IMF.IP", "CS.D.CFEGOLD.CEF.IP", "IX.D.NASDAQ.IFD.IP", "CC.D.CL.UEF.IP",
    )

    class FixtureCatalogueAdapter:
        def __init__(self) -> None:
            self.requests = []

        def get_markets_details(self, epics):
            self.requests.append(epics)
            return tuple(MarketDetails(epic, f"Contrat {epic}", {
                "instrument": {"epic": epic},
                "snapshot": {"bid": 100, "offer": 101, "marketStatus": "TRADEABLE"},
            }) for epic in epics)

    def connect(environment, account_id, account_type):
        adapter = FixtureCatalogueAdapter()
        connection = ActiveIGConnection(
            environment, account_id, [Account(account_id, "Fixture", account_type)], adapter,
        )
        runtime.replace_ig_connection_for_legacy_migration(connection)
        runtime.begin_generation()
        shell._on_runtime_connection_changed(connection)
        _wait_for(lambda: catalogue._followed_job is None)
        return adapter.requests

    requests = connect(IGEnvironment.DEMO, "NEW-CFD", "CFD")
    assert requests == [(*expected, "IX.D.DAX.IFMM.IP")]
    assert shell.router._followed_product_epics == expected
    assert {row.epic for row in runtime.read_catalogue().rows}.issuperset(expected)
    _wait_for(lambda: page.followed_table.model().rowCount() == 4)

    for epic in expected:
        shell.router._remove_followed_product(epic)
    connect(IGEnvironment.DEMO, "NEW-CFD", "CFD")
    assert shell.router._followed_product_epics == ()
    loaded = load_config(shell._config_path)
    assert loaded.followed_product_epics["demo:NEW-CFD"] == ()

    shell._config.set_followed_epics(IGEnvironment.DEMO, "EXISTING-CFD", ("CUSTOM.EPIC",))
    connect(IGEnvironment.DEMO, "EXISTING-CFD", "CFD")
    assert shell.router._followed_product_epics == ("CUSTOM.EPIC",)

    other_accounts = (IGEnvironment.DEMO, "PHYSICAL"), (IGEnvironment.LIVE, "CFD")
    for environment, account_type in other_accounts:
        connect(environment, "OTHER-SCOPE", account_type)
        assert shell.router._followed_product_epics == ()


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


@pytest.mark.parametrize(
    ("environment", "quote_age", "override", "followed", "instrument_type", "expected_fee"),
    [
        (IGEnvironment.DEMO, 2, None, True, "INDICES", Decimal(0)),
        (IGEnvironment.DEMO, 60, None, True, "INDICES", None),
        (IGEnvironment.DEMO, 2, Decimal("0.15"), True, "INDICES", Decimal("0.15")),
        (IGEnvironment.LIVE, 2, None, True, "INDICES", None),
        (IGEnvironment.DEMO, 2, None, False, "INDICES", None),
        (IGEnvironment.DEMO, 2, None, True, None, None),
        (IGEnvironment.DEMO, 2, None, True, "SHARES", None),
    ],
)
def test_standard_pilot_fee_requires_a_fresh_demo_price(
    compact_shell, monkeypatch, environment, quote_age, override, followed,
    instrument_type, expected_fee,
):
    _shell, runtime, _trading = compact_shell
    now = datetime(2026, 12, 14, 14, tzinfo=UTC)
    adapter = IGRestAdapter(environment=environment, read_only=True, http_client=_NoTransport())
    runtime.replace_ig_connection_for_legacy_migration(
        ActiveIGConnection(environment, "FIXTURE-ACCOUNT", [], adapter),
    )
    generation = runtime.generation_id
    assert runtime.publish_account_header(replace(
        runtime.read_account_header(),
        account_id="FIXTURE-ACCOUNT", product_account_type="CFD", ig_environment=environment.value,
        ig_rest_status="connected", ig_stream_status="live",
        equity=Amount(Decimal(1000), "EUR", DataProvenance(
            "fixture", now, now, "fake-portfolio", Availability.READY,
        )),
    ))
    config = AppConfig(scanner_execution_costs=ScannerExecutionCostConfig(
        cash_or_dfb_fee_per_unit_per_side=override,
    ))
    if followed:
        config.set_followed_epics(environment, "FIXTURE-ACCOUNT", (PILOT_EPIC,))
    scanner = ScannerSessionController(
        runtime, IGProductMarketBindingRegistry(config.product_market_bindings), config,
        reference_epics=(PILOT_EPIC,), now_provider=lambda: now,
    )
    other_epic = "IX.D.DAX.IMF.IP"
    products = tuple(TradableProduct(
        epic, epic, ProductType.CASH_OR_DFB, currency="EUR", asset_class=AssetClass.INDICES,
        expiry="-", min_size=0.5,
    ) for epic in (PILOT_EPIC, other_epic))
    catalogue = build_catalogue_projection(
        generation_id=generation, query=None, generated_at_utc=now, products=products,
    )
    terms = VerifiedCfdContract(
        PILOT_EPIC, "-", instrument_type, "EUR", Decimal("0.5"), Decimal(1), Decimal(1),
    ) if instrument_type else None
    assert runtime.publish_catalogue(replace(
        catalogue, rows=tuple(replace(
            row, exact_identity=True, point_value=Decimal(1),
            metadata_source="ig-rest-market-details",
            cfd_terms=terms if row.epic == PILOT_EPIC else None,
        ) for row in catalogue.rows),
    ))
    runtime.publish_manual_demo_price(generation, Quote(
        PILOT_EPIC, bid=8300.0, offer=8302.5,
        timestamp_ms=int((now - timedelta(seconds=quote_age)).timestamp() * 1000),
    ), now)
    original_scan = scanner._scanner.scan
    observed = []

    def capture_inputs(**kwargs):
        observed.append(kwargs)
        return original_scan(**kwargs)

    monkeypatch.setattr(scanner._scanner, "scan", capture_inputs)
    scanner._run_analysis()
    (inputs,) = observed
    assert inputs["fee_per_unit_per_side"] == {PILOT_EPIC: expected_fee, other_epic: override}
    source = inputs["fee_source_by_epic"].get(PILOT_EPIC)
    official_rate = expected_fee == Decimal(0) and override is None
    assert (source == "ig_fr_cash_index_cfd_fee_per_unit_per_side") == official_rate
    if override is not None:
        assert source == "manual_fee_per_unit_per_side"
    if environment is IGEnvironment.DEMO and instrument_type != "SHARES":
        assert inputs["product_spreads"][PILOT_EPIC] == (
            Decimal("2.5") if quote_age < 30 else None
        )
    assert config.scanner_execution_costs.cash_or_dfb_fee_per_unit_per_side == override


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


def test_legacy_v1_demo_neutrality_tracks_the_watch_and_account_scope(compact_shell, monkeypatch):
    shell, runtime, trading = compact_shell
    trading._timer.stop()
    binding = shell._trading_binding
    controller = shell._market_watch_controller
    account_id = "FIXTURE-NEUTRAL"
    _publish_account(shell, runtime, IGEnvironment.DEMO, account_id)
    binding.set_followed((PILOT_EPIC,))
    _wait_for(lambda: controller._worker is None)

    now = datetime.now(UTC)
    market = CanonicalUnderlyingId.FRANCE_40
    sources = tuple(WatchSourceState(
        source_id, name, "official", 180, "available", now, now,
        observed_items=1, useful_items=1, useful_markets=(market,),
    ) for source_id, name in (
        ("insee-conjoncture-rss", "Insee"), ("eurostat-euro-indicators-atom", "Eurostat"),
    ))
    sentiment = score_market_sentiment(market, (), as_of_utc=now, calendar_covered=True)
    watch = MarketWatchSnapshot(True, False, False, (), sources, sentiments=(sentiment,))
    proof = qualify_demo_neutral_news(watch, now=now)
    assert proof is not None
    signal = ScannerSignalVM(
        "fr40-demo-signal", PILOT_EPIC, "momentum_breakout", "buy", "ready",
        Decimal(99), Decimal(101), Decimal(96), Decimal(110), None, None,
        (), (), (), now, now + timedelta(minutes=5),
    )
    baseline = runtime.read_scanner()
    france = next(row for row in baseline.rows if row.reference_epic == PILOT_EPIC)
    candidate = replace(
        france, technical_score=Decimal(80), recommendation="candidate", reason_codes=(),
        evaluated_at_utc=now, strategy_signals=(signal,), selected_signal_id=signal.signal_id,
        context_provenance=(f"{DEMO_ASSISTED_NEWS_PROVENANCE}{proof.proof}",),
    )
    monkeypatch.setattr(runtime, "read_scanner", lambda: replace(
        baseline, generation_id=runtime.generation_id, rows=(candidate,),
    ))
    controller.snapshot_changed.emit(watch)

    workspace = shell.stack.currentWidget()
    table = workspace.followed_table.model()
    readiness = workspace.findChild(QtWidgets.QLabel, "workspaceScannerReadiness")
    neutral = shell.language.text("workspace.news.neutral_short")
    neutral_reason = shell.language.text("monitor.scanner.context.reason.news_neutral")
    insufficient = shell.language.text("monitor.scanner.context.reason.news_evidence_unknown")
    _wait_for(lambda: neutral in workspace.scanner_info.toPlainText()
              and neutral_reason in readiness.text())
    # A legacy aggregate row alone can no longer be sent in DÉMO.
    assert trading._ideas(trading._scope, now) == ()
    (idea,) = trading._legacy_ideas(trading._scope, now)
    assert idea.state == "candidate" and idea.news == 0
    assert idea.assisted_news_proof == proof.proof

    valid_candidate = candidate
    candidate = replace(candidate, context_provenance=(f"{DEMO_ASSISTED_NEWS_PROVENANCE}stale",))
    controller.snapshot_changed.emit(watch)
    _wait_for(lambda: insufficient in readiness.text())
    assert neutral in workspace.scanner_info.toPlainText()
    candidate = valid_candidate

    paused = replace(watch, running=False)
    controller.snapshot_changed.emit(paused)
    _wait_for(lambda: neutral not in workspace.scanner_info.toPlainText())
    (idea,) = trading._legacy_ideas(trading._scope, now)
    assert idea.state == "waiting" and idea.news is None

    preferences = shell._config.trading_preferences
    disabled = replace(preferences, public_watch=False)
    shell._save_trading_preferences(disabled)
    shell.router.trading_preferences_changed.emit(disabled)
    controller.snapshot_changed.emit(watch)
    (idea,) = trading._legacy_ideas(trading._scope, now)
    assert idea.state == "waiting" and idea.news is None

    shell._save_trading_preferences(preferences)
    shell.router.trading_preferences_changed.emit(preferences)
    _publish_account(shell, runtime, IGEnvironment.LIVE, "FIXTURE-LIVE")
    binding.set_followed((PILOT_EPIC,))
    controller.snapshot_changed.emit(watch)
    (idea,) = trading._ideas(trading._scope, now)
    assert idea.state == "waiting" and idea.news is None
    _wait_for(lambda: table.rowCount() == 1
              and neutral not in workspace.scanner_info.toPlainText())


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
    assert "75,00/100" in model.index(0, 4).data()
    assert "archive" in model.index(0, 4).data()
    assert "Référence indicative" in workspace.scanner_info.toPlainText()
    assert model.index(1, 4).data() == "72,00/100 · recalcul M1"
    for index, price in ((1, "26327.90"), (2, "7642.10")):
        workspace.followed_table.selectRow(index)
        assert f"Réf. {price}" in workspace.scanner_info.toPlainText()
        assert model.index(index, 1).data() == model.index(index, 2).data() == "—"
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
            assert not window._trading_runtime.manual_live_enabled
            assert window.decisions.mode.currentText() == "Observation"
            assert not window.decisions.apply.isEnabled()
            assert window._trading_controller.session_decisions
            assert window._manual_demo_controller.v2_guard is window.decisions.service.manual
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
