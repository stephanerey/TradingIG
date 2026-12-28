"""Opt-in GUI V2 shell; it owns no IG/OpenAI/SQLite connector."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant import __version__
from trading_ig_assistant.adapters.api_connection_testers import (
    BoundedJsonConnectionTester,
    GdeltConnectionTester,
    TavilyConnectionTester,
)
from trading_ig_assistant.adapters.credentials import (
    KeyringApiKeyStore,
    KeyringCredentialStore,
    SecretValue,
)
from trading_ig_assistant.adapters.gdelt_news import GdeltNewsProvider
from trading_ig_assistant.adapters.market_watch_discovery import market_watch_discovery_sources
from trading_ig_assistant.adapters.official_market_watch import official_market_watch_sources
from trading_ig_assistant.adapters.official_rss_news import (
    ecb_press_news_provider,
    federal_reserve_monetary_news_provider,
)
from trading_ig_assistant.adapters.openai_market_plans import analyze_market_plans
from trading_ig_assistant.adapters.tavily_extract import (
    TavilyExtractConfig,
    TavilyExtractProvider,
)
from trading_ig_assistant.adapters.tavily_news import TavilyNewsConfig, TavilyNewsProvider
from trading_ig_assistant.app.config import (
    ApiProviderConfig,
    AppConfig,
    IGEnvironment,
    ScannerExecutionCostConfig,
    WorkspaceState,
    default_config_path,
    default_paper_database_path,
    load_config,
    save_config,
)
from trading_ig_assistant.app.qt_api_credentials_controller import ApiCredentialsController
from trading_ig_assistant.app.qt_catalogue_controller import CatalogueSearchController
from trading_ig_assistant.app.qt_connection_controller import ReadOnlyConnectionController
from trading_ig_assistant.app.qt_ig_profiles_controller import IGProfilesController
from trading_ig_assistant.app.qt_macro_context_controller import MacroContextController
from trading_ig_assistant.app.qt_manual_demo_controller import ManualDemoController
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.app.qt_market_stream_controller import (
    DEFAULT_PRIORITY_REFERENCE_EPICS,
    CatalogueMarketStreamController,
)
from trading_ig_assistant.app.qt_market_watch_controller import MarketWatchController
from trading_ig_assistant.app.qt_paper_session_controller import PaperSessionController
from trading_ig_assistant.app.qt_research_read_model_controller import ResearchReadModelController
from trading_ig_assistant.app.qt_runtime_bridge import RuntimeQtBridge
from trading_ig_assistant.app.qt_scan_queue import ScanQueue
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.app.qt_session_archive import SessionArchive
from trading_ig_assistant.app.qt_strategy_lab_controller import StrategyLabController
from trading_ig_assistant.app.qt_technical_journal import TechnicalJournalWriter
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import (
    RuntimeUIFacade,
    TradingUIFacade,
    build_empty_ui_facade,
)
from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.domain.market_navigation import (
    initial_demo_watchlist_epics,
    initial_ig_reference_epics,
)
from trading_ig_assistant.domain.trading_preferences import TradingPreferences
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketAIAnalysisRepository,
    MarketCandleRepository,
    MarketDataEventRepository,
    ResearchExperimentRepository,
    TradeProposalRepository,
)
from trading_ig_assistant.persistence.research_quota_store import (
    JsonResearchQuotaStore,
    default_research_quota_path,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.api_credential_manager import ApiCredentialManager
from trading_ig_assistant.services.market_intelligence_runtime import (
    MarketIntelligenceRuntime,
)
from trading_ig_assistant.services.market_intelligence_scheduler import (
    IntelligenceFreshnessPolicy,
)
from trading_ig_assistant.services.market_news_analysis import MarketNewsAnalysisRequest
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.openai_activity import OpenAIActivityJournal
from trading_ig_assistant.services.quote_candle_fallback_service import (
    QuoteCandleFallbackService,
)
from trading_ig_assistant.services.research_experiment_service import ResearchExperimentService
from trading_ig_assistant.services.research_quota_service import ResearchQuotaManager
from trading_ig_assistant.services.research_read_model_service import (
    ResearchReadModelService,
)
from trading_ig_assistant.services.strategy_lab_dataset_service import StrategyLabDatasetService
from trading_ig_assistant.services.strategy_lab_runner import StrategyLabRunner
from trading_ig_assistant.services.technical_research_journal import (
    TechnicalResearchRecorder,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
from trading_ig_assistant.ui.pages.market_plans_panel import MarketPlansPanel
from trading_ig_assistant.ui.pages.market_plans_presenter import render_market_plans
from trading_ig_assistant.ui.pages.order_ticket import OrderTicket
from trading_ig_assistant.ui.pages.trading_workspace import TradingWorkspace
from trading_ig_assistant.ui.shell.account_header import AccountHeader
from trading_ig_assistant.ui.shell.gui_responsiveness_monitor import GuiResponsivenessMonitor
from trading_ig_assistant.ui.shell.intraday_binding import IntradayBinding
from trading_ig_assistant.ui.shell.macro_compact_bar import MacroCompactBar
from trading_ig_assistant.ui.shell.nav_sidebar import NavSidebar
from trading_ig_assistant.ui.shell.page_router import PageRouter
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY
from trading_ig_assistant.ui.shell.trading_workspace_binding import TradingWorkspaceBinding
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager
from trading_ig_assistant.utils.logging_config import configure_logging, emit_session_banner
from trading_ig_assistant.utils.money import format_money

if TYPE_CHECKING:
    from trading_ig_assistant.app.intraday_monitor import IntradayMonitor

LOGGER = logging.getLogger(__name__)


class MainWindowV2(QtWidgets.QMainWindow):
    def __init__(
        self,
        *,
        config: AppConfig | None = None,
        config_path: Path | None = None,
        facade: TradingUIFacade | None = None,
        connection_controller: ReadOnlyConnectionController | None = None,
        catalogue_controller: CatalogueSearchController | None = None,
        market_stream_controller: CatalogueMarketStreamController | None = None,
        scanner_session_controller: ScannerSessionController | None = None,
        session_archive: SessionArchive | None = None,
        technical_writer: TechnicalJournalWriter | None = None,
        scan_queue: ScanQueue | None = None,
        paper_session_controller: PaperSessionController | None = None,
        macro_context_controller: MacroContextController | None = None,
        market_watch_controller: MarketWatchController | None = None,
        manual_demo_controller: ManualDemoController | None = None,
        api_credentials_controller: ApiCredentialsController | None = None,
        ig_profiles_controller: IGProfilesController | None = None,
        research_read_model_service: ResearchReadModelService | None = None,
        strategy_lab_runner: StrategyLabRunner | None = None,
        strategy_lab_ai_key_reader: Callable[[], str | None] | None = None,
        workspace_persistence: bool = False,
        trading_runtime: TradingRuntime | None = None,
        trading_controller: TradingWorkspaceController | None = None,
        market_plans_controller: MarketPlansController | None = None,
        intraday_monitor: IntradayMonitor | None = None,
    ) -> None:
        super().__init__()
        self._config = config or AppConfig()
        self._config_path = config_path or default_config_path()
        self._workspace_persistence = workspace_persistence
        self._trading_runtime = trading_runtime
        self._trading_controller = trading_controller
        self._market_plans = market_plans_controller
        self._intraday: IntradayBinding | None = None
        self._market_plans_tray: QtWidgets.QSystemTrayIcon | None = None
        self._trading_binding: TradingWorkspaceBinding | None = None
        self._facade = facade or build_empty_ui_facade()
        self._connection_controller = connection_controller
        self._catalogue_controller = catalogue_controller
        self._market_stream_controller = market_stream_controller
        self._scanner_session_controller = scanner_session_controller
        self._scan_queue = scan_queue
        self._session_archive = session_archive
        self._scanner_history = getattr(
            session_archive or scanner_session_controller, "history_queue", None
        )
        if self._scanner_history is not None:
            self._scanner_history.ready_to_close.connect(
                self.close, type=QtCore.Qt.QueuedConnection,
            )
            self._scanner_history.failed.connect(self._report_scan_failure)
        if scan_queue is not None:
            scan_queue.ready_to_close.connect(self.close)
            scan_queue.failed.connect(self._report_scan_failure)
        self._technical_writer = technical_writer
        if technical_writer is not None:
            technical_writer.ready_to_close.connect(self.close)
            technical_writer.failed.connect(self._report_journal_failure)
        self._paper_session_controller = paper_session_controller
        self._macro_context_controller = macro_context_controller
        self._market_watch_controller = market_watch_controller
        if market_watch_controller is not None:
            market_watch_controller.ready_to_close.connect(self.close)
        self._manual_demo_controller = manual_demo_controller
        self._api_credentials_controller = api_credentials_controller
        self._ig_profiles_controller = ig_profiles_controller
        self._research_reads = (
            ResearchReadModelController(research_read_model_service, self)
            if research_read_model_service is not None
            else None
        )
        self._strategy_lab = (
            StrategyLabController(
                strategy_lab_runner, self, openai_key_reader=strategy_lab_ai_key_reader,
            )
            if strategy_lab_runner is not None else None
        )
        if self._strategy_lab is not None:
            self._strategy_lab.ready_to_close.connect(self.close)
        self._quote_candle_fallback_service = QuoteCandleFallbackService()
        self._watchlist_environment = self._config.environment
        self._watchlist_account_id = self._initial_watchlist_account_id()
        self.language = LanguageManager(self._config.workspace.locale)
        self.language.language_changed.connect(self.retranslate_ui)
        self._bridge = RuntimeQtBridge(self._facade)
        self._bridge.account_header_changed.connect(self._on_account_header)
        self._bridge.catalogue_changed.connect(self._on_catalogue)
        self._bridge.dashboard_changed.connect(self._on_dashboard)
        self._bridge.scanner_changed.connect(self._on_scanner)
        self._bridge.health_changed.connect(self._on_health)
        self._bridge.paper_history_changed.connect(self._on_paper_history)
        self._bridge.macro_changed.connect(self._on_macro)
        self._bridge.optimization_changed.connect(self._on_optimization)

        self.resize(1280, 820)
        self._build_layout()
        if (intraday_monitor is not None and self.daily is not None
                and trading_controller is not None and trading_runtime is not None):
            self._intraday = IntradayBinding(
                self.daily, intraday_monitor, trading_runtime, self._config,
                trading_controller.demo_guard, self._market_plans,
            )
        if self._trading_binding is not None and trading_controller is not None:
            trading_controller.busy_changed.connect(self._sync_connection_control_busy)
            trading_controller.ready_to_close.connect(self.close)
            trading_controller.changed.connect(self._show_archived_technical)
        if self._research_reads is not None:
            self._research_reads.dashboard_changed.connect(
                self.router.set_research_dashboard_snapshot
            )
            self.router.scanner_draft_observed.connect(self._observe_scanner_draft)
            self._research_reads.draft_write_failed.connect(
                lambda: self._on_paper_message("paper.ticket.observation_failed")
            )
            self._research_reads.data_quality_changed.connect(self.router.set_data_quality_snapshot)
            self._research_reads.strategy_lab_changed.connect(self.router.set_research_snapshot)
            self._research_reads.ready_to_close.connect(self.close)
            if self._strategy_lab is not None:
                self._strategy_lab.completed.connect(self._research_reads.refresh_research)
        self.router.followed_product_epics_changed.connect(
            self._on_followed_product_epics_changed
        )
        self._activate_watchlist_context(
            self._watchlist_environment,
            self._watchlist_account_id,
        )
        self._bind_connection_controller()
        self._bind_manual_demo_controller()
        self._bind_catalogue_controller()
        self._bind_market_stream_controller()
        self._bind_paper_session_controller()
        self._bind_macro_context_controller()
        if self._market_watch_controller is not None:
            self._market_watch_controller.snapshot_changed.connect(
                self.router.set_market_watch_snapshot
            )
            if self._scanner_session_controller is not None:
                self._market_watch_controller.snapshot_changed.connect(
                    self._scanner_session_controller.set_market_watch_snapshot
                )
            if self._market_plans is not None:
                self._market_watch_controller.snapshot_changed.connect(self._market_plans.set_watch)
            self._market_watch_controller.publish_current()
        self._bind_api_credentials_controller()
        self._restore_workspace_state()
        self._on_account_header(self._facade.read_account_header())
        self.router.set_dashboard_snapshot(self._facade.read_dashboard())
        catalogue_snapshot = self._facade.read_catalogue()
        self.router.set_catalogue_snapshot(catalogue_snapshot)
        if self._manual_demo_controller is not None:
            self._manual_demo_controller.set_catalogue(catalogue_snapshot)
        self.router.set_scanner_snapshot(self._facade.read_scanner())
        self.router.set_health_snapshot(self._facade.read_health())
        self.router.set_paper_history_snapshot(self._facade.read_paper_history())
        macro_snapshot = self._facade.read_macro()
        self.router.set_macro_snapshot(macro_snapshot)
        self.macro_bar.set_snapshot(macro_snapshot)
        self.router.set_optimization_snapshot(self._facade.read_optimization())
        self.retranslate_ui()

    def _bind_connection_controller(self) -> None:
        controller = self._connection_controller
        self.account_header.set_connection_controls_available(controller is not None)
        if controller is None:
            return
        self.account_header.connect_demo_requested.connect(controller.connect_demo)
        self.account_header.connect_live_requested.connect(controller.connect_live)
        self.account_header.disconnect_requested.connect(self._disconnect_read_only)
        self.account_header.account_selected.connect(self._switch_read_only_account)
        controller.busy_changed.connect(self._sync_connection_control_busy)
        controller.accounts_changed.connect(self.account_header.set_accounts)
        controller.error.connect(self._on_connection_error)
        controller.connection_changed.connect(self._on_runtime_connection_changed)
        controller.ready_to_close.connect(self.close)
        active = controller.active_connection
        if active is not None:
            self.account_header.set_accounts(
                tuple(active.accounts),
                active.current_account_id,
            )

    def _bind_manual_demo_controller(self) -> None:
        manual = self._manual_demo_controller
        if manual is None:
            return
        connection = self._connection_controller
        if connection is not None:
            manual.set_connection_busy(connection.busy)
            connection.busy_changed.connect(manual.set_connection_busy)
        manual.context_changed.connect(self.account_header.set_manual_demo_context)
        manual.busy_changed.connect(self._sync_connection_control_busy)
        manual.ready_to_close.connect(self.close)
        manual.sync_context()
        manual.publish_current()

    @QtCore.pyqtSlot(bool)
    def _sync_connection_control_busy(self, _busy: bool) -> None:
        connection = self._connection_controller
        manual = self._manual_demo_controller
        self.account_header.set_busy(
            changing_connection=connection is not None and connection.busy,
            broker_operation=(
                (manual is not None and manual.busy)
                or (self._trading_controller is not None and self._trading_controller.busy)
            ),
        )

    def _bind_catalogue_controller(self) -> None:
        controller = self._catalogue_controller
        if controller is None:
            return
        self.router.catalogue_search_requested.connect(self._search_catalogue)
        if self.daily is not None and hasattr(controller, "focus_contract"):
            self.daily.contract_focused.connect(controller.focus_contract)
        self.router.catalogue_product_details_requested.connect(
            controller.resolve_product_details
        )
        controller.busy_changed.connect(self.router.set_catalogue_busy)
        controller.error.connect(self._on_connection_error)
        if self._trading_binding is not None:
            controller.followed_details_idle.connect(self.close)

    def _show_archived_technical(self, _snapshot: object) -> None:
        if self._trading_controller is not None:
            self.router.set_archived_technical(self._trading_controller.archived_technical)

    def _sync_position_prices(self, *_: object) -> None:
        if self._trading_controller is None or self._market_stream_controller is None:
            return
        ledger = self._trading_controller.snapshot.ledger
        self._market_stream_controller.set_position_epics(
            tuple(p.epic for p in ledger.positions) if ledger else (),
        )

    def _bind_market_stream_controller(self) -> None:
        controller = self._market_stream_controller
        if controller is None:
            return
        self.router.catalogue_stream_scope_changed.connect(controller.sync_scope)
        if self._trading_controller is not None:
            if hasattr(controller, "positions_changed"):
                controller.positions_changed.connect(self._trading_controller.positions_changed)
            if hasattr(controller, "set_position_epics"):
                self._trading_controller.changed.connect(self._sync_position_prices)
                self._sync_position_prices()
        if self.daily is not None and hasattr(controller, "focus_contract"):
            self.daily.contract_focused.connect(controller.focus_contract)
        controller.coverage_changed.connect(self.router.set_catalogue_stream_coverage)
        controller.error.connect(self._on_connection_error)
        if self._scanner_session_controller is not None:
            controller.chart_update_received.connect(
                self._scanner_session_controller.ingest_chart_update
            )
            controller.chart_market_unavailable.connect(
                self._scanner_session_controller.enable_product_quote_fallback
            )
            self._scanner_session_controller.error.connect(self._on_connection_error)
        if self._session_archive is not None:
            controller.chart_update_received.connect(self._session_archive.ingest_chart_update)
            controller.chart_market_unavailable.connect(self._session_archive.enable_product_fallback)
        controller.chart_update_received.connect(self.router.apply_chart_update)
        controller.quote_received.connect(self._on_market_quote)
        if self._intraday is not None:
            controller.intraday_observation.connect(self._intraday.observe)
        if self._market_plans is not None:
            minutes = getattr(
                self._session_archive or self._scanner_session_controller, "contract_minutes", None
            )
            if minutes is not None:
                minutes.connect(self._market_plans.ingest_contract_minutes)
            controller.quote_received.connect(self._market_plans.ingest_quote)
            controller.reference_price.connect(self._market_plans.ingest_quote)
            controller.reference_coverage.connect(self._market_plans.set_reference_coverage)
        if self._paper_session_controller is not None:
            controller.quote_received.connect(
                self._paper_session_controller.process_market_quote
            )

    def _bind_paper_session_controller(self) -> None:
        controller = self._paper_session_controller
        if controller is None:
            return
        self.router.paper_save_requested.connect(controller.save)
        self.router.paper_restore_requested.connect(controller.request_restore)
        self.router.paper_stop_requested.connect(controller.move_stop)
        self.router.paper_close_requested.connect(controller.request_close)
        self.router.paper_submission_requested.connect(self._confirm_paper_submission)
        self.router.scanner_draft_archival_requested.connect(controller.archive_scanner_draft)
        controller.message.connect(self._on_paper_message)
        controller.error.connect(self._on_paper_message)
        controller.submission_completed.connect(self.router.show_paper_submission_result)
        controller.scanner_draft_archived.connect(self.router.show_scanner_draft_archived)
        controller.state_changed.connect(lambda _has_state: self._sync_paper_stream_scope())
        if self._research_reads is not None:
            controller.lifecycle_changed.connect(self._research_reads.refresh_dashboard)
        controller.restore_confirmation_required.connect(self._confirm_paper_restore)
        controller.close_confirmation_required.connect(self._confirm_paper_close)
        self._sync_paper_stream_scope()

    @QtCore.pyqtSlot(object)
    def _observe_scanner_draft(self, value: object) -> None:
        from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
        from trading_ig_assistant.domain.proposal_scanner_audit import ObservedScannerDraft

        if self._research_reads is None or not isinstance(value, ObservedScannerDraft):
            return
        header = self._facade.read_account_header()
        if (
            header.account_id
            and header.generation_id == value.generation_id
            and (header.ig_environment or "").lower() == value.environment.lower()
            and opaque_ig_account_ref(header.account_id) == value.account_ref
        ):
            self._research_reads.observe_scanner_draft(value)

    def _bind_macro_context_controller(self) -> None:
        controller = self._macro_context_controller
        if controller is None:
            return
        self.router.macro_news_refresh_requested.connect(controller.refresh_news)
        self.router.macro_ai_analysis_requested.connect(controller.run_ai_analysis)
        controller.busy_changed.connect(self.router.set_macro_busy)
        controller.ai_busy_changed.connect(self.router.set_macro_ai_busy)
        controller.ai_failed.connect(self.router.set_macro_ai_error)
        controller.error.connect(self._on_connection_error)
        controller.ready_to_close.connect(self.close)
        controller.publish_current()
        self.router.set_macro_ai_key_present(controller.openai_key_present)

    def _bind_api_credentials_controller(self) -> None:
        controller = self._api_credentials_controller
        if controller is None:
            return
        controller.provider_configuration_changed.connect(
            self._on_api_provider_configuration_changed
        )
        controller.error.connect(
            lambda provider_id, reason: self._on_connection_error(
                f"{provider_id}: {reason}"
            )
        )

    @QtCore.pyqtSlot(str)
    def _on_api_provider_configuration_changed(self, provider_id: str) -> None:
        controller = self._api_credentials_controller
        macro = self._macro_context_controller
        if controller is None or macro is None:
            return
        settings = self._config.api_providers.get(provider_id)
        enabled = settings is not None and settings.enabled
        if provider_id == "tavily":
            key = controller.manager.get_api_key("tavily") if enabled else None
            macro.set_tavily_provider(
                TavilyNewsProvider(TavilyNewsConfig(api_key=key))
                if key is not None
                else None
            )
            macro.set_tavily_extractor(
                TavilyExtractProvider(TavilyExtractConfig(api_key=key))
                if key is not None
                else None
            )
        if provider_id == "gdelt":
            macro.set_gdelt_provider(GdeltNewsProvider() if enabled else None)
        if provider_id == "openai":
            self.router.set_macro_ai_key_present(macro.openai_key_present)

    @QtCore.pyqtSlot(str)
    def _search_catalogue(self, query: str) -> None:
        if self._catalogue_controller is not None:
            self._catalogue_controller.search(query)

    @QtCore.pyqtSlot(object)
    def _on_runtime_connection_changed(self, connection: object) -> None:
        from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection

        active = connection if isinstance(connection, ActiveIGConnection) else None
        if active is None:
            environment = self._config.environment
            account_id = self._config.connection_profiles[environment].selected_account_id
        else:
            environment = active.environment
            account_id = active.current_account_id
            if environment is IGEnvironment.DEMO and any(
                account.account_id == account_id and account.account_type == "CFD"
                for account in active.accounts
            ):
                if self._config.initialize_followed_epics(
                    environment, account_id, initial_demo_watchlist_epics(),
                ):
                    self._save_followed_products()
        if self._manual_demo_controller is not None:
            self._manual_demo_controller.sync_context()
        if self._trading_binding is not None:
            self._trading_binding.account_changed()
            self._sync_manual_workspace_tools()
        self._activate_watchlist_context(environment, account_id)
        if self._scanner_session_controller is not None:
            self._scanner_session_controller.reset_context()
        if self._session_archive is not None:
            self._session_archive.reset_context()
        self.router.set_chart_environment(environment.value.upper())
        if self._catalogue_controller is not None:
            self._catalogue_controller.load_cached_inventory(environment)
            if active is not None and self._trading_binding is not None:
                self._catalogue_controller.load_followed_details(
                    self._config.followed_epics_for(environment, account_id),
                )
        if self._paper_session_controller is not None:
            self._paper_session_controller.publish_projection()
        if self._macro_context_controller is not None:
            self._macro_context_controller.publish_current()
        if self._market_stream_controller is not None:
            self._market_stream_controller.set_connection_ready(active is not None)

    @QtCore.pyqtSlot()
    def _disconnect_read_only(self) -> None:
        if self._trading_controller is not None and self._trading_controller.busy:
            return
        if self._manual_demo_controller is not None and self._manual_demo_controller.busy:
            return
        if self.daily is not None and not self.daily.can_leave():
            self.account_header.restore_selection()
            return
        if self._market_stream_controller is not None:
            self._market_stream_controller.set_connection_ready(False)
        if self._paper_session_controller is not None:
            self._paper_session_controller.invalidate_market_quotes()
        if self._connection_controller is not None:
            self._connection_controller.disconnect()

    @QtCore.pyqtSlot(str)
    def _switch_read_only_account(self, account_id: str) -> None:
        if self._trading_controller is not None and self._trading_controller.busy:
            return
        if self._manual_demo_controller is not None and self._manual_demo_controller.busy:
            return
        if self.daily is not None and not self.daily.can_leave():
            self.account_header.restore_selection()
            return
        if self._market_stream_controller is not None:
            self._market_stream_controller.set_connection_ready(False)
        if self._paper_session_controller is not None:
            self._paper_session_controller.invalidate_market_quotes()
        if self._connection_controller is not None:
            self._connection_controller.switch_account(account_id)

    def _build_layout(self) -> None:
        root = QtWidgets.QWidget()
        root.setObjectName("AppShell")
        root_layout = QtWidgets.QVBoxLayout(root)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        self.account_header = AccountHeader(self.language)
        root_layout.addWidget(self.account_header)
        self.macro_bar = MacroCompactBar(self.language)
        root_layout.addWidget(self.macro_bar)
        compact = self._trading_controller is not None and self._trading_runtime is not None
        self.macro_bar.setVisible(not compact)
        self.account_header.set_workspace_mode(compact)

        body = QtWidgets.QWidget()
        body_layout = QtWidgets.QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(6)
        self.sidebar = NavSidebar(
            self.language,
            collapsed=self._config.workspace.sidebar_collapsed,
            compact=compact,
        )
        self.stack = QtWidgets.QStackedWidget()
        workspace = DailyWorkspace(
            self.language, self._config, self._manual_demo_controller,
        ) if compact else None
        self.daily = workspace
        if workspace is not None:
            workspace.ledger_changed.connect(self._sync_positions_badge)
        self.router = PageRouter(
            self.stack,
            self.language,
            self._config,
            self._api_credentials_controller,
            self._ig_profiles_controller,
            self._manual_demo_controller,
            self._market_watch_controller,
            strategy_lab_controller=self._strategy_lab,
            trading_workspace=workspace,
            save_trading_preferences=self._save_trading_preferences if compact else None,
            save_scanner_execution_costs=self._save_scanner_execution_costs if compact else None,
        )
        if (
            workspace is not None and self._trading_controller is not None
            and self._trading_runtime is not None
        ):
            self.router.integrate_workspace()
            workspace.chart_page.studies.restore(self._config.workspace.chart_studies)
            workspace.install_ticket(OrderTicket(self.language, self._manual_demo_controller))
            workspace.mode_changed.connect(self.account_header.set_trading_mode)
            self._trading_binding = TradingWorkspaceBinding(
                workspace, self._trading_controller, self._trading_runtime,
                self._config, self.language, watch=self._market_watch_controller,
                save=self._save_trading_preferences,
                set_scanner_news=self._scanner_session_controller.set_automatic_news
                if self._scanner_session_controller is not None else None,
            )
            workspace.add_market_requested.connect(self.router.open_product_catalogue)
            workspace.market_details_requested.connect(self.router.open_followed_market)
            self.router.trading_preferences_changed.connect(self._trading_binding.saved)
            self.router.manual_tool_changed.connect(self._trading_controller.set_manual_tool_open)
            self._trading_controller.busy_changed.connect(workspace.set_submission_busy)
            self._sync_manual_workspace_tools()
            if self._market_plans is not None:
                self._install_market_plans(workspace, self._market_plans)
        self.router.locale_requested.connect(self.set_locale)
        self.sidebar.page_selected.connect(self.router.open_page)
        self.router.page_changed.connect(self.sidebar.select_page)
        if self._session_archive is not None and self._research_reads:
            self._research_reads.set_visible(False)
            self.router.page_changed.connect(
                lambda page: self._research_reads.set_visible(page in ("history", "diagnostics"))
            )
        body_layout.addWidget(self.sidebar)
        body_layout.addWidget(self.stack, stretch=1)
        root_layout.addWidget(body, stretch=1)
        self.setCentralWidget(root)

    def _sync_positions_badge(self) -> None:
        workspace = self.daily
        if workspace is None or not workspace.session.connected:
            self.sidebar.set_open_positions_count(0)
            return
        rows, _ = workspace.ledger_snapshot()
        self.sidebar.set_open_positions_count(sum(row.group == "open" for row in rows))

    def _install_market_plans(
        self, workspace: TradingWorkspace, controller: MarketPlansController,
    ) -> None:
        controller.setParent(self)
        if self._trading_controller is not None:
            controller.advice_changed.connect(self._trading_controller.set_decision_advice)
            controller.changed.connect(lambda: setattr(
                self._trading_controller, "advice_issue", controller.advice_issue,
            ))
        panel = MarketPlansPanel()
        def quote_for_session(session, epic):
            if (controller._stream_live and controller._session == (
                session.generation, session.environment.lower(), session.account_ref,
            )):
                return controller.quotes.get(epic)
            return None

        workspace.install_market_plans(panel, quote_for_session)
        panel.analysis_requested.connect(controller.analyze_now)
        controller.changed.connect(lambda: render_market_plans(panel, controller))
        self.language.language_changed.connect(lambda: render_market_plans(panel, controller))
        controller.openai_activity_changed.connect(self.router.set_openai_activity)
        self.router.set_openai_activity(controller.openai_activity)
        controller.active_alerts.connect(panel.set_alert)
        controller.alert.connect(self._show_market_plan_alert)
        controller.ready_to_close.connect(self.close)
        render_market_plans(panel, controller)

    def _show_market_plan_alert(self, message: str) -> None:
        self.statusBar().showMessage(self.language.text("daily.alerts"), 5000)
        if self.isActiveWindow() or not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            return
        if self._market_plans_tray is None:
            icon = self.style().standardIcon(QtWidgets.QStyle.SP_MessageBoxInformation)
            self._market_plans_tray = QtWidgets.QSystemTrayIcon(icon, self)
            self._market_plans_tray.setToolTip("TradingIG · Plans de marché")
            self._market_plans_tray.show()
        self._market_plans_tray.showMessage("TradingIG · Plans de marché", message)

    def _save_trading_preferences(self, value: TradingPreferences) -> None:
        updated = replace(self._config, trading_preferences=value)
        save_config(updated, self._config_path)
        self._config.trading_preferences = value
        if self._market_plans is not None:
            self._market_plans.set_preferences()
        self._sync_manual_workspace_tools()

    def _save_scanner_execution_costs(self, value: ScannerExecutionCostConfig) -> None:
        updated = replace(self._config, scanner_execution_costs=value)
        save_config(updated, self._config_path)
        self._config.scanner_execution_costs = value

    def _sync_manual_workspace_tools(self) -> None:
        if self._trading_binding is None or self._trading_runtime is None:
            return
        if self._manual_demo_controller is not None:
            self._manual_demo_controller.sync_context()
        self.account_header.set_analysis_mode(self._config.trading_preferences)

    def set_locale(self, locale: str) -> None:
        self.language.set_locale(locale)

    def retranslate_ui(self) -> None:
        title = self.language.text("app.title").format(version=__version__)
        if self._session_archive is not None:
            title += " · Bureau V2 · profil " + self._watchlist_environment.value.upper()
        self.setWindowTitle(title)
        self.sidebar.retranslate_ui()
        self.account_header.retranslate_ui()
        self.macro_bar.retranslate_ui()
        self.router.retranslate_ui()

    @QtCore.pyqtSlot(object)
    def _on_account_header(self, snapshot: object) -> None:
        from trading_ig_assistant.app.projections.account import AccountHeaderVM

        if isinstance(snapshot, AccountHeaderVM):
            if self.daily is not None:
                if snapshot.generation_id < self.daily.session.generation:
                    return
                self.daily.set_session(snapshot)
            if self._intraday is not None:
                self._intraday.account_changed(snapshot)
            self.account_header.set_snapshot(snapshot)
            if self._market_plans is not None:
                self._market_plans.set_session(snapshot)
            self.router.set_market_data_status(
                rest_status=snapshot.ig_rest_status,
                stream_status=snapshot.ig_stream_status,
                generation_id=snapshot.generation_id,
            )
            if self._trading_binding is not None:
                self.router.set_trading_account(
                    snapshot.ig_environment or self._config.environment.value,
                    snapshot.account_id if snapshot.ig_rest_status == "connected" else None,
                    snapshot.equity.currency if snapshot.equity is not None else None,
                )
                self._trading_binding.update_evidence()

    @QtCore.pyqtSlot(object)
    def _on_dashboard(self, snapshot: object) -> None:
        from trading_ig_assistant.app.projections.dashboard import DashboardVM

        if isinstance(snapshot, DashboardVM):
            self.router.set_dashboard_snapshot(snapshot)

    @QtCore.pyqtSlot(object)
    def _on_catalogue(self, snapshot: object) -> None:
        from trading_ig_assistant.app.projections.catalogue import CatalogueVM

        if isinstance(snapshot, CatalogueVM):
            if self.daily and (snapshot.generation_id != self.daily.session.generation
                               or not self.router.accepts_catalogue(snapshot)):
                return
            if self._market_plans is not None:
                self._market_plans.set_catalogue(snapshot)
            if self._trading_binding is not None:
                self._trading_binding.update_evidence()
            self.router.set_catalogue_snapshot(snapshot)
            if self._manual_demo_controller is not None:
                self._manual_demo_controller.set_catalogue(snapshot)
            if self._market_stream_controller is not None:
                self._market_stream_controller.sync_inventory(snapshot)

    @QtCore.pyqtSlot(object)
    def _on_market_quote(self, value: object) -> None:
        from trading_ig_assistant.domain.market_data import Quote

        if not isinstance(value, Quote):
            return
        followed = self._config.followed_epics_for(
            self._watchlist_environment,
            self._watchlist_account_id,
        )
        if value.epic not in followed:
            return
        update = self._quote_candle_fallback_service.update(
            value,
            observed_at_utc=datetime.now(UTC),
            environment=self._watchlist_environment.value,
            account_id=self._watchlist_account_id or "",
        )
        if update is not None:
            self.router.apply_chart_update(update)
            if self._scanner_session_controller is not None:
                self._scanner_session_controller.ingest_product_chart_update(update)
            if self._session_archive is not None:
                self._session_archive.ingest_product_chart_update(update)

    @QtCore.pyqtSlot(object)
    def _on_followed_product_epics_changed(self, epics: object) -> None:
        normalized = self._config.set_followed_epics(
            self._watchlist_environment,
            self._watchlist_account_id,
            epics,
        )
        if self._market_stream_controller is not None:
            self._market_stream_controller.track_epics(normalized)
        if self._market_plans is not None:
            self._market_plans.set_followed(normalized)
        if self._trading_binding is not None:
            self._trading_binding.set_followed(normalized)
            if self._catalogue_controller is not None:
                self._catalogue_controller.load_followed_details(normalized)
        if self._watchlist_account_id:
            self._save_followed_products()

    def _save_followed_products(self) -> None:
        if not self._workspace_persistence:
            return
        try:
            save_config(self._config, self._config_path)
        except OSError as exc:
            LOGGER.warning("GUI V2 followed products could not be saved: %s", exc)

    def _activate_watchlist_context(
        self,
        environment: object,
        account_id: str | None,
    ) -> None:
        normalized_environment = (
            environment
            if isinstance(environment, IGEnvironment)
            else IGEnvironment(str(environment).lower())
        )
        self._watchlist_environment = normalized_environment
        if self._session_archive is not None:
            self.retranslate_ui()
        self._watchlist_account_id = account_id
        self.router.set_market_context(normalized_environment.value.upper(), account_id)
        epics = self._config.followed_epics_for(normalized_environment, account_id)
        self.router.set_followed_product_epics(epics)
        if self._trading_binding is not None:
            self._trading_binding.set_followed(epics)
        if self._market_plans is not None:
            self._market_plans.set_followed(epics)
        if self._market_stream_controller is not None:
            self._market_stream_controller.track_epics(epics)
        if self._research_reads is not None:
            self._research_reads.set_scope(normalized_environment.value, account_id)

    def _initial_watchlist_account_id(self) -> str | None:
        profile = self._config.connection_profiles.get(self._config.environment)
        if profile is not None and profile.selected_account_id:
            return profile.selected_account_id
        return self._config.selected_account_id

    @QtCore.pyqtSlot(object)
    def _on_scanner(self, snapshot: object) -> None:
        from trading_ig_assistant.app.projections.scanner import ScannerVM

        if isinstance(snapshot, ScannerVM):
            self.router.set_scanner_snapshot(snapshot)
            if self._market_plans is not None:
                self._market_plans.set_scanner(snapshot)
            if self._trading_binding is not None:
                self._trading_binding.update_evidence()

    @QtCore.pyqtSlot(object)
    def _on_health(self, snapshot: object) -> None:
        if isinstance(snapshot, tuple):
            self.router.set_health_snapshot(snapshot)

    @QtCore.pyqtSlot(object)
    def _on_paper_history(self, snapshot: object) -> None:
        from trading_ig_assistant.app.projections.paper_history import PaperHistoryVM

        if isinstance(snapshot, PaperHistoryVM):
            self.router.set_paper_history_snapshot(snapshot)

    @QtCore.pyqtSlot(object)
    def _on_macro(self, snapshot: object) -> None:
        from trading_ig_assistant.app.projections.macro import MacroVM

        if isinstance(snapshot, MacroVM):
            self.router.set_macro_snapshot(snapshot)
            self.macro_bar.set_snapshot(snapshot)

    @QtCore.pyqtSlot(object)
    def _on_optimization(self, snapshot: object) -> None:
        from trading_ig_assistant.app.projections.optimization import OptimizationReviewVM

        if isinstance(snapshot, OptimizationReviewVM):
            self.router.set_optimization_snapshot(snapshot)

    @QtCore.pyqtSlot()
    def _report_scan_failure(self) -> None:
        self.statusBar().showMessage(self.language.text("technical_journal.scan_failed"), 12000)

    @QtCore.pyqtSlot()
    def _report_journal_failure(self) -> None:
        self.statusBar().showMessage(self.language.text("technical_journal.write_failed"), 12000)

    @QtCore.pyqtSlot(str)
    def _on_connection_error(self, message: str) -> None:
        if self._paper_session_controller is not None:
            self._paper_session_controller.publish_projection()
        rendered = (
            self.language.text(message)
            if message.startswith(("connection.", "catalogue.", "stream.", "macro."))
            else message
        )
        self.statusBar().showMessage(rendered, 12000)

    @QtCore.pyqtSlot(str)
    def _on_paper_message(self, message: str) -> None:
        message_id, separator, detail = message.partition("|")
        rendered = self.language.text(message_id)
        if separator:
            rendered = rendered.format(detail=detail)
        self.statusBar().showMessage(rendered, 12000)

    @QtCore.pyqtSlot()
    def _confirm_paper_restore(self) -> None:
        controller = self._paper_session_controller
        if controller is None:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            self.language.text("paper.restore_title"),
            self.language.text("paper.restore_question"),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        controller.confirm_restore(answer == QtWidgets.QMessageBox.Yes)

    @QtCore.pyqtSlot(str)
    def _confirm_paper_close(self, position_id: str) -> None:
        controller = self._paper_session_controller
        if controller is None:
            return
        answer = QtWidgets.QMessageBox.question(
            self,
            self.language.text("paper.close_title"),
            self.language.text("paper.close_question").format(position_id=position_id),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        controller.confirm_close(position_id, answer == QtWidgets.QMessageBox.Yes)

    @QtCore.pyqtSlot(object)
    def _confirm_paper_submission(self, value: object) -> None:
        from trading_ig_assistant.services.paper_session import PaperTicketSubmission

        controller = self._paper_session_controller
        if controller is None or not isinstance(value, PaperTicketSubmission):
            self.router.show_paper_submission_cancelled()
            return
        ticket = value.ticket
        intent = ticket.intent
        question = self.language.text("paper.open_question").format(
            product=intent.product_id,
            underlying=intent.underlying_id,
            direction=intent.direction.value,
            quantity=intent.quantity,
            entry=ticket.entry_price,
            stop=intent.requested_stop,
            target=intent.requested_target or "N/A",
            knockout=intent.requested_ko or "N/A",
            loss=format_money(ticket.estimated_loss),
            costs=format_money(ticket.spread_cost + ticket.fee_estimate + ticket.slippage_estimate),
            currency=value.quote.currency,
            source=value.quote.provenance,
            timestamp=value.quote.observed_at_utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
        )
        answer = QtWidgets.QMessageBox.question(
            self,
            self.language.text("paper.open_title"),
            question,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if answer != QtWidgets.QMessageBox.Yes:
            self.router.show_paper_submission_cancelled()
            return
        if value.scanner_strategy_id is not None and not self.router.confirms_scanner_origin(value):
            self._on_paper_message("paper.scanner_changed")
            return
        controller.submit(value)

    @QtCore.pyqtSlot()
    def _sync_paper_stream_scope(self) -> None:
        paper = self._paper_session_controller
        market = self._market_stream_controller
        if paper is None:
            return
        self.router.set_paper_preview_exposures(paper.session.open_exposures())
        if market is None:
            return
        epics = tuple(
            dict.fromkeys(
                snapshot.position.product_id
                for snapshot in paper.session.position_snapshots()
            )
        )
        market.protect_epics(epics)

    def _restore_workspace_state(self) -> None:
        workspace = self._config.workspace
        geometry_restored = False
        if workspace.window_geometry:
            encoded = workspace.window_geometry.encode("ascii", errors="ignore")
            geometry_restored = self.restoreGeometry(QtCore.QByteArray.fromBase64(encoded))
        if (
            not geometry_restored
            and workspace.window_width is not None
            and workspace.window_height is not None
        ):
            self.resize(workspace.window_width, workspace.window_height)
        page = workspace.active_page if self._trading_binding is None else "dashboard"
        self.router.open_page(page if page in PAGE_SPEC_BY_KEY else "dashboard")

    def _capture_workspace_state(self) -> WorkspaceState:
        previous = self._config.workspace
        return WorkspaceState(
            window_width=self.width(),
            window_height=self.height(),
            splitter_sizes=(
                tuple(self.daily.split.sizes()) if self.daily else previous.splitter_sizes
            ),
            layout_version=2,
            window_geometry=bytes(self.saveGeometry().toBase64()).decode("ascii"),
            active_page=self.router.current_key or "dashboard",
            active_subtabs=previous.active_subtabs,
            chart_studies=(
                self.daily.chart_page.studies.preferences()
                if self.daily and self.daily.chart_page else previous.chart_studies
            ),
            sidebar_collapsed=self.sidebar.collapsed,
            theme="dark",
            locale=self.language.locale,
        )

    def closeEvent(self, event: QtCore.QEvent) -> None:
        if self.daily is not None and not self.daily.can_leave():
            event.ignore()
            return
        if hasattr(self, "decisions") and not self.decisions.close():
            event.ignore()
            QtCore.QTimer.singleShot(200, self.close)
            return
        if self._market_plans is not None and not self._market_plans.close():
            event.ignore()
            return
        if self._trading_controller is not None and not self._trading_controller.close():
            event.ignore()
            return
        if (
            self._trading_binding is not None and self._catalogue_controller is not None
            and not self._catalogue_controller.close_followed_details()
        ):
            event.ignore()
            return
        if self._strategy_lab is not None and not self._strategy_lab.close():
            event.ignore()
            return
        if self._research_reads is not None and not self._research_reads.close():
            event.ignore()
            return
        if self._market_watch_controller is not None and not self._market_watch_controller.close():
            self.statusBar().showMessage(self.language.text("connection.closing"), 0)
            event.ignore()
            return
        if self._manual_demo_controller is not None and not self._manual_demo_controller.close():
            self.statusBar().showMessage(self.language.text("connection.closing"), 0)
            event.ignore()
            return
        if self._ig_profiles_controller is not None and self._ig_profiles_controller.busy:
            self.statusBar().showMessage(self.language.text("ig_profiles.wait_before_close"), 5000)
            event.ignore()
            return
        if self._market_stream_controller is not None:
            self._market_stream_controller.stop()
        if self._scanner_history is not None and not self._scanner_history.close():
            self.statusBar().showMessage(self.language.text("technical_journal.closing"), 0)
            event.ignore()
            return
        if self._scanner_session_controller is not None and (
            self._scan_queue is not None or self._technical_writer is not None
        ):
            self._scanner_session_controller.flush_pending_analysis()
        # First drain analysis results on the GUI thread, then drain the
        # corresponding journal writes. Closing never waits on a running job.
        if (
            self._scan_queue is not None and not self._scan_queue.close()
            or self._technical_writer is not None and not self._technical_writer.close()
        ):
            self.statusBar().showMessage(self.language.text("technical_journal.closing"), 0)
            event.ignore()
            return
        if self._connection_controller is not None and not self._connection_controller.close():
            self.statusBar().showMessage(self.language.text("connection.closing"), 0)
            event.ignore()
            return
        if (
            self._macro_context_controller is not None
            and not self._macro_context_controller.close()
        ):
            self.statusBar().showMessage(self.language.text("connection.closing"), 0)
            event.ignore()
            return
        if self._intraday is not None:
            self._intraday.close()
        self._bridge.close()
        if self._workspace_persistence:
            self._config.workspace = self._capture_workspace_state()
            try:
                save_config(self._config, self._config_path)
            except OSError as exc:
                LOGGER.warning("GUI V2 workspace settings could not be saved: %s", exc)
        self.language.close()
        super().closeEvent(event)


def run_gui_v2(*, manual_live_enabled: bool = False, x_watch_enabled: bool = False) -> int:
    social_sources = ()
    bearer = os.environ.get("TRADINGIG_X_BEARER_TOKEN", "").strip()
    if x_watch_enabled or bearer:
        if not bearer:
            print("--enable-x-watch requires TRADINGIG_X_BEARER_TOKEN.", file=sys.stderr)
            return 2
        from trading_ig_assistant.adapters.x_market_watch import x_market_watch_source

        try:
            social_sources = (x_market_watch_source(bearer),)
        except ValueError:
            if x_watch_enabled:
                print("The X bearer token has an invalid format.", file=sys.stderr)
                return 2
    configure_logging()
    session_id = emit_session_banner()
    if session_id:
        LOGGER.debug("GUI V2 session banner emitted session_id=%s", session_id)
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    config_path = default_config_path()
    config = load_config(config_path)
    api_credentials = ApiCredentialManager(
        KeyringApiKeyStore(),
        testers={
            "tavily": TavilyConnectionTester(),
            "gdelt": GdeltConnectionTester(),
            "fred": BoundedJsonConnectionTester(),
            "eia": BoundedJsonConnectionTester(),
            "openai": BoundedJsonConnectionTester(),
        },
    )
    for provider_id, default_enabled in (
        ("gdelt", True),
        ("tavily", api_credentials.has_api_key("tavily")),
        ("openai", api_credentials.has_api_key("openai")),
    ):
        config.api_providers.setdefault(
            provider_id,
            ApiProviderConfig(enabled=default_enabled),
        )

    def enabled_api_key(provider_id: str) -> str:
        settings = config.api_providers.get(provider_id)
        if settings is None or not settings.enabled:
            return ""
        secret = api_credentials.get_api_key(provider_id)
        return secret.reveal() if secret is not None else ""

    api_credentials_controller = ApiCredentialsController(
        api_credentials,
        config,
        config_path,
    )
    if manual_live_enabled:
        LOGGER.debug("The GUI V2 workspace uses trading permissions from Settings.")
    runtime = TradingRuntime(manual_live_enabled=manual_live_enabled)
    facade = RuntimeUIFacade(runtime)
    ig_store = KeyringCredentialStore()
    ig_profiles_controller = IGProfilesController(
        ig_store,
        config,
        config_path,
        connection_in_use=lambda: (
            connection_controller.busy or connection_controller.active_connection is not None
        ),
    )
    connection_controller = ReadOnlyConnectionController(
        runtime=runtime,
        config=config,
        config_path=config_path,
        credential_store=ig_store,
        profile_test_busy=lambda: ig_profiles_controller.busy,
    )
    candle_store = SQLiteStore(default_paper_database_path())
    candle_store.initialize()
    catalogue_controller = CatalogueSearchController(
        runtime, evidence_journal=JournalEventRepository(candle_store),
    )
    catalogue_controller.load_cached_inventory(config.environment)
    priority_epics = tuple(
        dict.fromkeys(
            (
                *DEFAULT_PRIORITY_REFERENCE_EPICS,
                *(binding.reference_epic for binding in config.product_market_bindings),
            )
        )
    )
    technical_writer = TechnicalJournalWriter(
        TechnicalResearchRecorder(candle_store, store_initialized=True),
        price_journal=JournalEventRepository(candle_store),
    )
    market_stream_controller = CatalogueMarketStreamController(
        runtime,
        demo_price_recorder=technical_writer.record_price,
        priority_epics=priority_epics,
        chart_epics=initial_ig_reference_epics(),
        plan_price_epics=initial_ig_reference_epics(),
        manual_demo_enabled=True,
        manual_live_enabled=manual_live_enabled,
    )
    ai_activity = OpenAIActivityJournal(JournalEventRepository(candle_store))

    def plans_analyzer(
        dossier: dict[str, object], *, api_key: SecretValue, model: str,
        request_allowed: Callable[[], bool], **options,
    ):
        markets = tuple(row["market"] for row in dossier["markets"])
        return analyze_market_plans(
            dossier, api_key=api_key, model=model, request_allowed=request_allowed, **options,
            web_transport=ai_activity.track(
                kind="plans_web", model=model, markets=markets,
                on_activity=market_plans.openai_activity_received.emit,
            ),
            transport=ai_activity.track(
                kind="plans_structured", model=model, markets=markets,
                on_activity=market_plans.openai_activity_received.emit,
            ),
        )

    def news_transport(
        request: MarketNewsAnalysisRequest, on_dispatch: Callable[[str], None] | None,
    ):
        return ai_activity.track(
            kind="watch_manual" if request.origin is AnalysisOrigin.MANUAL else "watch_automatic",
            origin=request.origin, on_dispatch=on_dispatch,
            model=request.model, markets=(request.market.value,),
            on_activity=market_plans.openai_activity_received.emit,
        )

    def read_plan_fx(generation: int, scope: str):
        from trading_ig_assistant.domain.market_data import opaque_ig_account_ref

        connection = runtime.active_ig_connection
        if (
            connection is None or connection.environment is not IGEnvironment.DEMO
            or not connection.current_account_id
            or opaque_ig_account_ref(connection.current_account_id) != scope
        ):
            return None
        return runtime.read_cfd_fx_quote(generation, connection, "EUR", "USD")

    market_plans = MarketPlansController(
        config, MarketCandleRepository(candle_store), JournalEventRepository(candle_store),
        key_reader=lambda: enabled_api_key("openai"), analyzer=plans_analyzer,
        activity_journal=ai_activity, eur_usd_reader=read_plan_fx,
    )
    market_plans.seance.attach_history(runtime)
    trading_controller = TradingWorkspaceController(
        runtime, JournalEventRepository(candle_store),
        candle_repository=MarketCandleRepository(candle_store),
        profile_catalog=config.scanner_profiles,
        cfd_fee_reader=lambda: config.scanner_execution_costs.cash_or_dfb_fee_per_unit_per_side,
    )
    trading_controller.session_decisions = True
    manual_demo_controller = ManualDemoController(
        runtime, JournalEventRepository(candle_store),
        cfd_fee_reader=lambda: config.scanner_execution_costs.cash_or_dfb_fee_per_unit_per_side,
        workspace_paused=lambda: trading_controller.paused,
        workspace_preferences=lambda environment, account_id: config.trading_preferences.account(
            environment.value, account_id,
        ),
    )
    archive = SessionArchive(
        runtime, config, initial_ig_reference_epics(), MarketCandleRepository(candle_store),
        MarketDataEventRepository(candle_store),
    )
    paper_session_controller = PaperSessionController(
        runtime=runtime,
        database_path=default_paper_database_path(),
    )
    official_news_providers = (
        federal_reserve_monetary_news_provider(),
        ecb_press_news_provider(),
    )
    tavily_enabled = config.api_providers["tavily"].enabled
    tavily_api_key = (
        api_credentials.get_api_key("tavily") if tavily_enabled else None
    )
    quota_manager = ResearchQuotaManager(
        JsonResearchQuotaStore(default_research_quota_path(config_path))
    )

    def watch_tavily_provider() -> TavilyNewsProvider | None:
        key = enabled_api_key("tavily")
        return TavilyNewsProvider(TavilyNewsConfig(api_key=key)) if key else None

    def watch_gdelt_provider() -> GdeltNewsProvider | None:
        return GdeltNewsProvider() if config.api_providers["gdelt"].enabled else None

    def save_watch_auto_start(enabled: bool) -> None:
        original = config.market_intelligence
        config.market_intelligence = replace(original, watch_auto_start=enabled)
        try:
            save_config(config, config_path)
        except (OSError, ValueError):
            config.market_intelligence = original
            raise

    market_watch_controller = MarketWatchController(
        MarketWatchService(
            (
                *official_market_watch_sources(),
                *social_sources,
                *market_watch_discovery_sources(
                    tavily_provider_reader=watch_tavily_provider,
                    quota_manager=quota_manager,
                    gdelt_provider_reader=watch_gdelt_provider,
                ),
            ),
            JournalEventRepository(candle_store),
            on_facts=trading_controller.demo_guard.receive,
        ),
        openai_key_reader=lambda: enabled_api_key("openai"),
        news_transport_factory=news_transport,
        auto_start_public=config.market_intelligence.watch_auto_start,
        save_auto_start_public=save_watch_auto_start,
    )
    intelligence_runtime = MarketIntelligenceRuntime(
        official_providers=official_news_providers,
        gdelt_provider=(
            GdeltNewsProvider() if config.api_providers["gdelt"].enabled else None
        ),
        tavily_provider=(
            TavilyNewsProvider(TavilyNewsConfig(api_key=tavily_api_key))
            if tavily_api_key is not None
            else None
        ),
        tavily_extractor=(
            TavilyExtractProvider(TavilyExtractConfig(api_key=tavily_api_key))
            if tavily_api_key is not None
            else None
        ),
        quota_manager=quota_manager,
        freshness_policy=IntelligenceFreshnessPolicy(
            breaking_news=timedelta(
                hours=config.market_intelligence.breaking_news_hours
            ),
            macroeconomics=timedelta(
                hours=config.market_intelligence.macroeconomics_hours
            ),
            monetary_policy=timedelta(
                hours=config.market_intelligence.monetary_policy_hours
            ),
            geopolitics=timedelta(
                hours=config.market_intelligence.geopolitics_hours
            ),
        ),
    )
    macro_context_controller = MacroContextController(
        runtime=runtime,
        providers=official_news_providers,
        openai_key_reader=lambda: enabled_api_key("openai"),
        intelligence_runtime=intelligence_runtime,
        analysis_repository=MarketAIAnalysisRepository(
            SQLiteStore(default_paper_database_path())
        ),
    )
    ThemeManager().apply(application)
    window = MainWindowV2(
        session_archive=archive,
        config=config,
        config_path=config_path,
        facade=facade,
        connection_controller=connection_controller,
        catalogue_controller=catalogue_controller,
        market_stream_controller=market_stream_controller,
        technical_writer=technical_writer,
        paper_session_controller=paper_session_controller,
        macro_context_controller=macro_context_controller,
        market_watch_controller=market_watch_controller,
        trading_controller=trading_controller,
        trading_runtime=runtime,
        market_plans_controller=market_plans,
        manual_demo_controller=manual_demo_controller,
        api_credentials_controller=api_credentials_controller,
        ig_profiles_controller=ig_profiles_controller,
        research_read_model_service=ResearchReadModelService(candle_store),
        strategy_lab_runner=lambda: StrategyLabRunner(
            StrategyLabDatasetService(
                MarketCandleRepository(candle_store),
                event_repository=MarketDataEventRepository(candle_store),
            ),
            ResearchExperimentService(ResearchExperimentRepository(candle_store)),
            market_watch_service=MarketWatchService(
                (*official_market_watch_sources(), *social_sources),
                JournalEventRepository(candle_store),
            ),
            proposal_repository=TradeProposalRepository(candle_store),
        ),
        strategy_lab_ai_key_reader=lambda: enabled_api_key("openai"),
        workspace_persistence=True,
    )
    from trading_ig_assistant.ui.shell.decision_v2 import DecisionBinding

    window.decisions = DecisionBinding(
        window, default_paper_database_path().parent / "tradingig-v2",
        JournalEventRepository(candle_store),
    )
    window.decisions.service.enable_reference_lookup = True
    window.show()
    responsiveness = GuiResponsivenessMonitor()
    try:
        return application.exec()
    finally:
        responsiveness.stop()
        # Covers an application-wide quit that bypasses the window close event.
        window.decisions.close()
        archive.history_queue.finish_after_event_loop()
        technical_writer.close()
        technical_writer.wait()
