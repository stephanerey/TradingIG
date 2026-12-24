"""Lazy, stable page routing without runtime recreation."""

from __future__ import annotations

from collections.abc import Callable

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import AppConfig, ScannerExecutionCostConfig
from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.dashboard import DashboardVM
from trading_ig_assistant.app.projections.health import HealthServiceVM
from trading_ig_assistant.app.projections.macro import MacroVM
from trading_ig_assistant.app.projections.optimization import OptimizationReviewVM
from trading_ig_assistant.app.projections.paper_history import PaperHistoryVM
from trading_ig_assistant.app.projections.research_dashboard import ResearchDashboardVM
from trading_ig_assistant.app.projections.research_diagnostics import (
    MarketSeriesHealthVM,
    ResearchExperimentVM,
)
from trading_ig_assistant.app.projections.scanner import ScannerVM
from trading_ig_assistant.app.projections.trading_market_brief import ArchivedTechnicalNote
from trading_ig_assistant.app.qt_api_credentials_controller import ApiCredentialsController
from trading_ig_assistant.app.qt_ig_profiles_controller import IGProfilesController
from trading_ig_assistant.app.qt_manual_demo_controller import ManualDemoController
from trading_ig_assistant.app.qt_market_watch_controller import MarketWatchController
from trading_ig_assistant.app.qt_strategy_lab_controller import StrategyLabController
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.risk import ExposureState
from trading_ig_assistant.domain.trading_preferences import TradingPreferences
from trading_ig_assistant.services.openai_activity import OpenAIRequestActivity
from trading_ig_assistant.services.paper_session import PaperTicketSubmission
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.models.scanner_ticket_status import ScannerTicketStatus
from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
from trading_ig_assistant.ui.pages.diagnostics_page import DiagnosticsPage
from trading_ig_assistant.ui.pages.history_page import HistoryPage
from trading_ig_assistant.ui.pages.macro_page import MacroPage
from trading_ig_assistant.ui.pages.positions_page import PositionsPage
from trading_ig_assistant.ui.pages.scanner_page import ScannerPage
from trading_ig_assistant.ui.pages.settings_page import SettingsPage
from trading_ig_assistant.ui.pages.trading_workspace import TradingWorkspace
from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
from trading_ig_assistant.ui.shell.empty_page import EmptyPage
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY, PAGE_SPECS


class PageRouter(QtCore.QObject):
    page_changed = QtCore.pyqtSignal(str)
    manual_tool_changed = QtCore.pyqtSignal(bool)
    catalogue_search_requested = QtCore.pyqtSignal(str)
    catalogue_product_details_requested = QtCore.pyqtSignal(object)
    catalogue_stream_scope_changed = QtCore.pyqtSignal(object, int)
    followed_product_epics_changed = QtCore.pyqtSignal(object)
    locale_requested = QtCore.pyqtSignal(str)
    trading_preferences_changed = QtCore.pyqtSignal(object)
    paper_save_requested = QtCore.pyqtSignal()
    paper_restore_requested = QtCore.pyqtSignal()
    paper_stop_requested = QtCore.pyqtSignal(str, str)
    paper_close_requested = QtCore.pyqtSignal(str)
    paper_submission_requested = QtCore.pyqtSignal(object)
    scanner_draft_archival_requested = QtCore.pyqtSignal(object)
    scanner_draft_observed = QtCore.pyqtSignal(object)
    macro_news_refresh_requested = QtCore.pyqtSignal()
    macro_ai_analysis_requested = QtCore.pyqtSignal(str, int, str)

    def __init__(
        self,
        stack: QtWidgets.QStackedWidget,
        language: LanguageManager,
        config: AppConfig | None = None,
        api_credentials_controller: ApiCredentialsController | None = None,
        ig_profiles_controller: IGProfilesController | None = None,
        manual_demo_controller: ManualDemoController | None = None,
        market_watch_controller: MarketWatchController | None = None,
        *,
        strategy_lab_controller: StrategyLabController | None = None,
        trading_workspace: TradingWorkspace | None = None,
        save_trading_preferences: Callable[[TradingPreferences], None] | None = None,
        save_scanner_execution_costs: Callable[[ScannerExecutionCostConfig], None] | None = None,
    ) -> None:
        super().__init__(stack)
        self._stack = stack
        self._language = language
        self._config = config or AppConfig()
        self._api_credentials_controller = api_credentials_controller
        self._ig_profiles_controller = ig_profiles_controller
        self._manual_demo_controller = manual_demo_controller
        self._market_watch_controller = market_watch_controller
        self._strategy_lab_controller = strategy_lab_controller
        self._trading_workspace = trading_workspace
        self._save_trading_preferences = save_trading_preferences
        self._save_scanner_execution_costs = save_scanner_execution_costs
        self._trading_account: tuple[str, str | None, str | None] = ("demo", None, None)
        self._monitoring = None
        self._pages: dict[str, QtWidgets.QWidget] = {}
        self._current_key = ""
        self._dashboard_snapshot: DashboardVM | None = None
        self._catalogue_snapshot: CatalogueVM | None = None
        self._scanner_snapshot: ScannerVM | None = None
        self._archived_technical: tuple[ArchivedTechnicalNote, ...] = ()
        self._health_snapshot: tuple[HealthServiceVM, ...] = ()
        self._openai_activity: tuple[OpenAIRequestActivity, ...] = ()
        self._data_quality_snapshot: tuple[MarketSeriesHealthVM, ...] = ()
        self._research_snapshot: tuple[ResearchExperimentVM, ...] = ()
        self._research_dashboard_snapshot: ResearchDashboardVM | None = None
        self._paper_history_snapshot: PaperHistoryVM | None = None
        self._macro_snapshot: MacroVM | None = None
        self._optimization_snapshot: OptimizationReviewVM | None = None
        self._macro_ai_key_present = False
        self._ig_market_data_status = ("disconnected", "disconnected")
        self._scanner_generation: int | None = None
        self._market_sentiments: tuple[MarketSentiment, ...] = ()
        self._market_watch_snapshot: MarketWatchSnapshot | None = None
        self._paper_preview_exposures: tuple[ExposureState, ...] = ()
        self._stream_state = "disconnected"
        self._stream_subscribed = 0
        self._stream_total = 0
        self._stream_priority = 0
        self._chart_environment = self._config.environment.value.upper()
        self._chart_account_id: str | None = None
        self._followed_product_epics: tuple[str, ...] = ()

    @property
    def current_key(self) -> str:
        return self._current_key

    def open_page(self, key: str) -> None:
        workspace = self._trading_workspace
        requested = key
        if workspace is not None:
            key = {"orders": "positions", "simulations": "history", "watchlist": "dashboard"}.get(
                key, key,
            )
        if key not in PAGE_SPEC_BY_KEY and not (workspace is not None and key == "alerts"):
            requested = key = PAGE_SPECS[0].key
        page = self._ensure_page(key)
        if workspace is not None:
            if key == "positions":
                page.show_section(requested)
            elif key == "history":
                page.show_section(requested)
            elif key == "macro":
                page.set_selected_market(workspace.selection.market if workspace.selection else "")
            elif key == "diagnostics" and self._market_watch_controller is not None:
                page.install_source_details(self._ensure_page("macro").source_details)
            elif requested == "watchlist":
                workspace.proposals.setChecked(False)
                requested = "dashboard"
        self._stack.setCurrentWidget(page)
        if isinstance(page, SettingsPage):
            page.sync_trading_preferences()
        scanner_page = self._pages.get("scanner")
        if isinstance(scanner_page, ScannerPage):
            scanner_page.set_stream_scope_active(key == "scanner")
        if requested != self._current_key:
            self._current_key = requested
            self.page_changed.emit(requested)

    def integrate_workspace(self) -> None:
        workspace = self._trading_workspace
        workspace.install_chart(self._ensure_page("watchlist"))
        workspace.favourite_requested.connect(self._open_watchlist_product)
        workspace.remove_requested.connect(self._remove_followed_product)
        workspace.market_changed.connect(self._update_macro_market)
        workspace.manual_tool_changed.connect(self.manual_tool_changed)

    def _update_macro_market(self, market: str) -> None:
        page = self._pages.get("macro")
        if page is not None:
            page.set_selected_market(market)

    def _source_details(self) -> None:
        self.open_page("diagnostics")
        self._pages["diagnostics"].show_source_details()

    def _view_alert(self, market: str) -> None:
        if self._trading_workspace.open_market(market):
            self.open_page("dashboard")

    def _show_lab(self) -> None:
        self.open_page("simulations")
        self._pages["history"].show_strategy_lab()

    def _install_monitoring(self, history: HistoryPage) -> None:
        from trading_ig_assistant.ui.pages.simulation_monitoring_panel import (
            SimulationMonitoringPanel,
        )
        self._monitoring = panel = SimulationMonitoringPanel(self._language)
        panel.scanner_ticket_requested.connect(self._open_scanner_ticket)
        if self._paper_history_snapshot is not None:
            panel.set_paper_history(self._paper_history_snapshot)
        if self._dashboard_snapshot is not None:
            panel.set_dashboard(self._dashboard_snapshot)
        panel.set_research(self._research_dashboard_snapshot)
        panel.set_scanner_tickets(self._pages["watchlist"].scanner_ticket_statuses)
        history.install_simulations(self._ensure_page("positions"), panel)
        self._monitor_scanner()

    def _monitor_scanner(self) -> None:
        if self._monitoring is None:
            return
        from datetime import UTC, datetime

        from trading_ig_assistant.app.projections.scanner_observation import (
            project_scanner_observations,
        )
        scanner = self._scanner_snapshot
        if scanner is None or scanner.generation_id != self._scanner_generation:
            self._monitoring.set_scanner_observations(())
            return
        self._monitoring.set_scanner_observations(project_scanner_observations(
            scanner, now_utc=datetime.now(UTC), rest_status=self._ig_market_data_status[0],
            stream_status=self._ig_market_data_status[1], sentiments=self._market_sentiments,
        ))

    def _ensure_page(self, key: str) -> QtWidgets.QWidget:
        page = self._pages.get(key)
        if page is None:
            if key == "dashboard" and self._trading_workspace is not None:
                page = self._trading_workspace
            elif key == "dashboard":
                dashboard = DashboardPage(self._language, self._manual_demo_controller)
                if self._dashboard_snapshot is not None:
                    dashboard.set_snapshot(self._dashboard_snapshot)
                if self._optimization_snapshot is not None:
                    dashboard.set_optimization(self._optimization_snapshot)
                if self._paper_history_snapshot is not None:
                    dashboard.set_paper_history(self._paper_history_snapshot)
                if self._research_dashboard_snapshot is not None:
                    dashboard.set_research_snapshot(self._research_dashboard_snapshot)
                rest_status, stream_status = self._ig_market_data_status
                dashboard.set_scanner_status(
                    generation_id=self._scanner_generation,
                    rest_status=rest_status,
                    stream_status=stream_status,
                )
                if self._scanner_snapshot is not None:
                    dashboard.set_scanner_snapshot(self._scanner_snapshot)
                dashboard.set_market_sentiments(self._market_sentiments)
                monitoring = dashboard.simulation_monitoring
                monitoring.scanner_ticket_requested.connect(self._open_scanner_ticket)
                watchlist = self._pages.get("watchlist")
                if isinstance(watchlist, WatchlistPage):
                    dashboard.set_scanner_tickets(watchlist.scanner_ticket_statuses)
                if self._manual_demo_controller is not None:
                    self._manual_demo_controller.publish_current()
                page = dashboard
            elif key == "scanner":
                scanner = ScannerPage(self._language)
                scanner.search_requested.connect(self.catalogue_search_requested)
                scanner.stream_scope_changed.connect(self.catalogue_stream_scope_changed)
                scanner.market_open_requested.connect(self._open_watchlist_market)
                scanner.product_open_requested.connect(self._open_watchlist_product)
                scanner.product_preview_requested.connect(self._preview_product)
                scanner.market_preview_requested.connect(self._preview_market)
                if self._trading_workspace is not None:
                    scanner.workspace_navigation()
                    scanner.back_requested.connect(lambda: self.open_page("dashboard"))
                scanner.set_stream_coverage(
                    self._stream_state,
                    self._stream_subscribed,
                    self._stream_total,
                    self._stream_priority,
                )
                if self._catalogue_snapshot is not None:
                    scanner.set_snapshot(self._catalogue_snapshot)
                if self._scanner_snapshot is not None:
                    scanner.set_scanner_snapshot(self._scanner_snapshot)
                page = scanner
            elif key == "watchlist":
                watchlist = WatchlistPage(
                    self._language,
                    self._chart_environment,
                    self._config.product_market_bindings,
                )
                watchlist.set_market_context(
                    self._chart_environment,
                    self._chart_account_id,
                )
                rest_status, stream_status = self._ig_market_data_status
                watchlist.set_scanner_status(
                    generation_id=self._scanner_generation,
                    rest_status=rest_status,
                    stream_status=stream_status,
                )
                watchlist.set_market_sentiments(self._market_sentiments)
                watchlist.set_paper_preview_exposures(self._paper_preview_exposures)
                watchlist.paper_submission_requested.connect(self.paper_submission_requested)
                watchlist.scanner_draft_archival_requested.connect(
                    self.scanner_draft_archival_requested
                )
                watchlist.scanner_draft_observed.connect(self.scanner_draft_observed)
                watchlist.scanner_ticket_statuses_changed.connect(self._update_scanner_tickets)
                watchlist.macro_open_requested.connect(lambda: self.open_page("macro"))
                watchlist.product_remove_requested.connect(
                    self._remove_followed_product
                )
                if self._scanner_snapshot is not None:
                    watchlist.set_scanner_snapshot(self._scanner_snapshot)
                if self._catalogue_snapshot is not None:
                    watchlist.set_catalogue_snapshot(self._catalogue_snapshot)
                if self._macro_snapshot is not None:
                    watchlist.set_macro_snapshot(self._macro_snapshot)
                watchlist.set_tracked_products(self._resolved_followed_products())
                page = watchlist
            elif key == "positions":
                positions = PositionsPage(
                    self._language, self._manual_demo_controller, workspace=self._trading_workspace,
                )
                if self._trading_workspace is not None:
                    positions.manual_tool_changed.connect(self.manual_tool_changed)
                positions.paper_save_requested.connect(self.paper_save_requested)
                positions.paper_restore_requested.connect(self.paper_restore_requested)
                positions.paper_stop_requested.connect(self.paper_stop_requested)
                positions.paper_close_requested.connect(self.paper_close_requested)
                if self._dashboard_snapshot is not None:
                    positions.set_snapshot(self._dashboard_snapshot)
                page = positions
            elif key == "alerts":
                plans = self._trading_workspace.plans
                if plans is not None:
                    page = plans.alerts_page
                    page.analysis_requested.connect(self._view_alert)
                else:
                    page = QtWidgets.QLabel(self._language.text("daily.waiting"))
            elif key == "diagnostics":
                diagnostics = DiagnosticsPage(
                    self._language, archive_navigation=self._strategy_lab_controller is not None,
                    background_watch=(
                        self._trading_workspace is not None
                        and self._market_watch_controller is not None
                    ),
                )
                diagnostics.archive_requested.connect(self._open_archive_in_strategy_lab)
                diagnostics.set_health(self._health_snapshot)
                if self._market_watch_snapshot is not None:
                    diagnostics.set_public_watch(self._market_watch_snapshot)
                diagnostics.set_data_quality(self._data_quality_snapshot)
                diagnostics.set_openai_activity(self._openai_activity)
                page = diagnostics
            elif key == "history":
                history = HistoryPage(self._language, self._strategy_lab_controller)
                if self._trading_workspace is not None:
                    history.bind_workspace(self._trading_workspace)
                    history.simulations_requested.connect(self._show_lab)
                    self._install_monitoring(history)
                self._configure_strategy_lab(history)
                if history.strategy_lab is not None:
                    history.strategy_lab.suggest_dates(self._data_quality_snapshot)
                if self._dashboard_snapshot is not None:
                    history.set_snapshot(self._dashboard_snapshot)
                if self._paper_history_snapshot is not None:
                    history.set_paper_history(self._paper_history_snapshot)
                if self._optimization_snapshot is not None:
                    history.set_optimization(self._optimization_snapshot)
                history.set_research(self._research_snapshot)
                page = history
            elif key == "macro":
                macro = MacroPage(self._language)
                if self._market_watch_controller is not None:
                    macro.attach_market_watch(
                        self._market_watch_controller, initial_snapshot=self._market_watch_snapshot,
                    )
                    rest_status, stream_status = self._ig_market_data_status
                    macro.set_market_data_status(
                        rest_status=rest_status, stream_status=stream_status
                    )
                    if self._scanner_snapshot is not None:
                        macro.set_scanner_snapshot(self._scanner_snapshot)
                macro.news_refresh_requested.connect(self.macro_news_refresh_requested)
                macro.ai_analysis_requested.connect(self.macro_ai_analysis_requested)
                if self._macro_snapshot is not None:
                    macro.set_snapshot(self._macro_snapshot)
                macro.set_ai_key_present(self._macro_ai_key_present)
                if self._trading_workspace is not None:
                    macro.set_background_only()
                    macro.diagnostics_requested.connect(self._source_details)
                    macro.set_archived_technical(self._archived_technical)
                page = macro
            elif key == "settings":
                settings = SettingsPage(
                    self._language,
                    self._config,
                    self._api_credentials_controller,
                    self._ig_profiles_controller,
                    save_trading_preferences=self._save_trading_preferences,
                    save_scanner_execution_costs=self._save_scanner_execution_costs,
                )
                settings.locale_requested.connect(self.locale_requested)
                binding = getattr(self._trading_workspace, "v2_binding", None)
                if binding:
                    shortcut = QtWidgets.QPushButton("Profil de risque et protections V2")
                    def open_risk():
                        self.open_page("dashboard")
                        binding.tabs.setCurrentIndex(3)
                    shortcut.clicked.connect(open_risk)
                    settings.layout().insertWidget(1, shortcut)
                if self._save_trading_preferences is not None:
                    settings.set_trading_account(*self._trading_account)
                    settings.trading_preferences_changed.connect(self.trading_preferences_changed)
                page = settings
            else:
                page = EmptyPage(PAGE_SPEC_BY_KEY[key], self._language)
            self._pages[key] = page
            if key != "watchlist" or self._trading_workspace is None:
                self._stack.addWidget(page)
        return page

    def set_trading_account(
        self, environment: str, account_id: str | None, currency: str | None,
    ) -> None:
        scope = (environment, account_id, currency)
        if scope == self._trading_account:
            return
        self._trading_account = scope
        page = self._pages.get("settings")
        if isinstance(page, SettingsPage):
            page.set_trading_account(*scope)

    def set_archived_technical(self, notes: tuple[ArchivedTechnicalNote, ...]) -> None:
        if notes != self._archived_technical:
            self._archived_technical = notes
            page = self._pages.get("macro")
            if isinstance(page, MacroPage):
                page.set_archived_technical(notes)

    def open_product_catalogue(self) -> None:
        self.open_page("scanner")
        page = self._pages.get("scanner")
        if isinstance(page, ScannerPage):
            page.tabs.setCurrentWidget(page.catalogue_tab)

    def open_followed_market(self, epic: str) -> None:
        if self._trading_workspace is not None:
            self._preview_market(epic)
            return
        products = self._resolved_followed_products()
        product = next((row for row in products if row.epic == epic), None)
        if product is not None:
            self._open_watchlist_product(product)

    def set_dashboard_snapshot(self, snapshot: DashboardVM) -> None:
        self._dashboard_snapshot = snapshot
        if self._monitoring:
            self._monitoring.set_dashboard(snapshot)
        page = self._pages.get("dashboard")
        if isinstance(page, DashboardPage):
            page.set_snapshot(snapshot)
        positions = self._pages.get("positions")
        if isinstance(positions, PositionsPage):
            positions.set_snapshot(snapshot)
        history = self._pages.get("history")
        if isinstance(history, HistoryPage):
            history.set_snapshot(snapshot)

    def accepts_catalogue(self, snapshot: CatalogueVM) -> bool:
        current = self._catalogue_snapshot
        if (self._scanner_generation is not None
                and snapshot.generation_id < self._scanner_generation):
            return False
        return current is None or (
            snapshot.generation_id, snapshot.generated_at_utc
        ) >= (current.generation_id, current.generated_at_utc)

    def set_catalogue_snapshot(self, snapshot: CatalogueVM) -> None:
        if not self.accepts_catalogue(snapshot):
            return
        self._catalogue_snapshot = snapshot
        if self._trading_workspace is not None:
            self._trading_workspace.set_catalogue(snapshot)
        page = self._pages.get("scanner")
        if isinstance(page, ScannerPage):
            page.set_snapshot(snapshot)
        watchlist = self._pages.get("watchlist")
        if isinstance(watchlist, WatchlistPage) and self._trading_workspace is None:
            watchlist.set_catalogue_snapshot(snapshot)
            watchlist.set_tracked_products(self._resolved_followed_products())

    def set_followed_product_epics(self, epics: object) -> None:
        previous = self._followed_product_epics
        self._followed_product_epics = tuple(
            dict.fromkeys(
                text
                for epic in epics
                if (text := str(epic).strip())
            )
        )
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            for epic in set(previous).difference(self._followed_product_epics):
                page.close_scanner_ticket(epic)
            if self._trading_workspace is None:
                page.set_tracked_products(self._resolved_followed_products())

    def set_market_data_status(
        self, *, rest_status: str, stream_status: str, generation_id: int | None = None
    ) -> None:
        if generation_id is None:
            generation_id = self._scanner_generation
        if (
            generation_id is not None
            and self._scanner_generation is not None
            and generation_id < self._scanner_generation
        ):
            return
        status = (rest_status, stream_status)
        if status == self._ig_market_data_status and generation_id == self._scanner_generation:
            return
        self._ig_market_data_status = status
        self._scanner_generation = generation_id
        self._monitor_scanner()
        dashboard = self._pages.get("dashboard")
        if isinstance(dashboard, DashboardPage):
            dashboard.set_scanner_status(
                generation_id=generation_id, rest_status=rest_status, stream_status=stream_status
            )
        watchlist = self._pages.get("watchlist")
        if isinstance(watchlist, WatchlistPage):
            watchlist.set_scanner_status(
                generation_id=generation_id, rest_status=rest_status, stream_status=stream_status
            )
        macro = self._pages.get("macro")
        if isinstance(macro, MacroPage):
            macro.set_market_data_status(rest_status=rest_status, stream_status=stream_status)

    def set_scanner_snapshot(self, snapshot: ScannerVM) -> None:
        generation = self._scanner_generation
        if generation is not None and snapshot.generation_id < generation:
            return
        if self._scanner_snapshot is not None and (
            snapshot.generation_id < self._scanner_snapshot.generation_id
        ):
            return
        self._scanner_snapshot = snapshot
        self._monitor_scanner()
        dashboard = self._pages.get("dashboard")
        if isinstance(dashboard, DashboardPage):
            dashboard.set_scanner_snapshot(snapshot)
        page = self._pages.get("scanner")
        if isinstance(page, ScannerPage):
            page.set_scanner_snapshot(snapshot)
        watchlist = self._pages.get("watchlist")
        if isinstance(watchlist, WatchlistPage):
            watchlist.set_scanner_snapshot(snapshot)
        macro = self._pages.get("macro")
        if isinstance(macro, MacroPage):
            macro.set_scanner_snapshot(snapshot)

    def set_paper_preview_exposures(self, exposures: tuple[ExposureState, ...]) -> None:
        self._paper_preview_exposures = exposures
        watchlist = self._pages.get("watchlist")
        if isinstance(watchlist, WatchlistPage):
            watchlist.set_paper_preview_exposures(exposures)

    @QtCore.pyqtSlot(object)
    def _update_scanner_tickets(self, rows: tuple[ScannerTicketStatus, ...]) -> None:
        dashboard = self._pages.get("dashboard")
        if isinstance(dashboard, DashboardPage):
            dashboard.set_scanner_tickets(rows)
        if self._monitoring:
            self._monitoring.set_scanner_tickets(rows)

    @QtCore.pyqtSlot(str)
    def _open_scanner_ticket(self, epic: str) -> None:
        watchlist = self._pages.get("watchlist")
        if self._trading_workspace is not None:
            if not self._trading_workspace.select(self._trading_workspace._contract(epic)):
                return
        if isinstance(watchlist, WatchlistPage) and watchlist.open_scanner_ticket(epic):
            self.open_page("watchlist")

    @QtCore.pyqtSlot(object)
    def set_market_watch_snapshot(self, snapshot: object) -> None:
        if not isinstance(snapshot, MarketWatchSnapshot):
            return
        self._market_watch_snapshot = snapshot
        diagnostics = self._pages.get("diagnostics")
        if isinstance(diagnostics, DiagnosticsPage):
            diagnostics.set_public_watch(snapshot)
        self._market_sentiments = (
            () if snapshot.error else tuple(
                item for item in snapshot.sentiments if item.horizon == SentimentHorizon.INTRADAY
            )
        )
        dashboard = self._pages.get("dashboard")
        if isinstance(dashboard, DashboardPage):
            dashboard.set_market_sentiments(self._market_sentiments)
        watchlist = self._pages.get("watchlist")
        if isinstance(watchlist, WatchlistPage):
            watchlist.set_market_sentiments(self._market_sentiments)

    def confirms_scanner_origin(self, submission: PaperTicketSubmission) -> bool:
        watchlist = self._pages.get("watchlist")
        return (
            isinstance(watchlist, WatchlistPage) and watchlist.confirms_scanner_origin(submission)
        )

    def apply_chart_update(self, value: object) -> None:
        from trading_ig_assistant.domain.market_data import ChartCandleUpdate

        if not isinstance(value, ChartCandleUpdate):
            return
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            page.apply_chart_update(value)

    def set_chart_environment(self, environment: str) -> None:
        self._chart_environment = environment.strip().upper() or "INCONNU"
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            page.set_environment(self._chart_environment)

    def set_market_context(self, environment: str, account_id: str | None) -> None:
        self._chart_environment = environment.strip().upper() or "INCONNU"
        self._chart_account_id = account_id
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            page.set_market_context(self._chart_environment, account_id)
        history = self._pages.get("history")
        if isinstance(history, HistoryPage):
            self._configure_strategy_lab(history)

    def _configure_strategy_lab(self, history: HistoryPage) -> None:
        if history.strategy_lab is None:
            return
        account_refs = {
            environment.value: opaque_ig_account_ref(profile.selected_account_id)
            for environment, profile in self._config.connection_profiles.items()
            if profile.selected_account_id
        }
        environment = self._chart_environment.lower()
        if self._chart_account_id:
            account_refs[environment] = opaque_ig_account_ref(self._chart_account_id)
        history.strategy_lab.set_account_refs(account_refs, environment)

    def set_health_snapshot(self, snapshots: tuple[HealthServiceVM, ...]) -> None:
        self._health_snapshot = snapshots
        page = self._pages.get("diagnostics")
        if isinstance(page, DiagnosticsPage):
            page.set_health(snapshots)

    def set_openai_activity(self, rows: tuple[OpenAIRequestActivity, ...]) -> None:
        self._openai_activity = rows
        page = self._pages.get("diagnostics")
        if isinstance(page, DiagnosticsPage):
            page.set_openai_activity(rows)

    @QtCore.pyqtSlot(object)
    def _open_archive_in_strategy_lab(self, selection: MarketSeriesHealthVM) -> None:
        if (
            selection not in self._data_quality_snapshot or selection.scope is None
            or selection.first_candle_at_utc is None or selection.last_candle_at_utc is None
        ):
            return
        self.open_page("simulations" if self._trading_workspace is not None else "history")
        history = self._pages["history"]
        if (
            isinstance(history, HistoryPage) and history.strategy_lab is not None
            and history.strategy_lab.prefill_archive(
                selection.scope, selection.first_candle_at_utc, selection.last_candle_at_utc
            )
        ):
            if self._trading_workspace is not None:
                history.show_strategy_lab()
            else:
                history.tabs.setCurrentWidget(history.strategy_lab_tab)
            return
        self.open_page("diagnostics")
        diagnostics = self._pages["diagnostics"]
        if isinstance(diagnostics, DiagnosticsPage):
            diagnostics.show_archive_unavailable()

    def set_data_quality_snapshot(
        self,
        snapshots: tuple[MarketSeriesHealthVM, ...],
    ) -> None:
        self._data_quality_snapshot = snapshots
        page = self._pages.get("diagnostics")
        if isinstance(page, DiagnosticsPage):
            page.set_data_quality(snapshots)
        history = self._pages.get("history")
        if isinstance(history, HistoryPage) and history.strategy_lab is not None:
            history.strategy_lab.suggest_dates(snapshots)

    def set_research_snapshot(
        self,
        snapshots: tuple[ResearchExperimentVM, ...],
    ) -> None:
        self._research_snapshot = snapshots
        history = self._pages.get("history")
        if isinstance(history, HistoryPage):
            history.set_research(snapshots)

    def set_research_dashboard_snapshot(self, snapshot: ResearchDashboardVM | None) -> None:
        self._research_dashboard_snapshot = snapshot
        if self._monitoring:
            self._monitoring.set_research(snapshot)
        page = self._pages.get("dashboard")
        if isinstance(page, DashboardPage):
            page.set_research_snapshot(snapshot)

    def set_paper_history_snapshot(self, snapshot: PaperHistoryVM) -> None:
        self._paper_history_snapshot = snapshot
        if self._monitoring:
            self._monitoring.set_paper_history(snapshot)
        page = self._pages.get("history")
        if isinstance(page, HistoryPage):
            page.set_paper_history(snapshot)
        dashboard = self._pages.get("dashboard")
        if isinstance(dashboard, DashboardPage):
            dashboard.set_paper_history(snapshot)

    def set_macro_snapshot(self, snapshot: MacroVM) -> None:
        self._macro_snapshot = snapshot
        page = self._pages.get("macro")
        if isinstance(page, MacroPage):
            page.set_snapshot(snapshot)
        watchlist = self._pages.get("watchlist")
        if isinstance(watchlist, WatchlistPage):
            watchlist.set_macro_snapshot(snapshot)

    def set_optimization_snapshot(self, snapshot: OptimizationReviewVM) -> None:
        self._optimization_snapshot = snapshot
        dashboard = self._pages.get("dashboard")
        if isinstance(dashboard, DashboardPage):
            dashboard.set_optimization(snapshot)
        history = self._pages.get("history")
        if isinstance(history, HistoryPage):
            history.set_optimization(snapshot)

    def set_macro_busy(self, busy: bool) -> None:
        page = self._pages.get("macro")
        if isinstance(page, MacroPage):
            page.set_news_busy(busy)

    def set_macro_ai_key_present(self, present: bool) -> None:
        self._macro_ai_key_present = present
        page = self._pages.get("macro")
        if isinstance(page, MacroPage):
            page.set_ai_key_present(present)

    def set_macro_ai_busy(self, busy: bool) -> None:
        page = self._pages.get("macro")
        if isinstance(page, MacroPage):
            page.set_ai_busy(busy)

    def set_macro_ai_error(self, reason: str) -> None:
        page = self._pages.get("macro")
        if isinstance(page, MacroPage):
            page.set_ai_error(reason)

    def show_paper_submission_result(self, record: object) -> None:
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            page.show_paper_submission_result(record)

    def show_paper_submission_cancelled(self) -> None:
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            page.show_paper_submission_cancelled()

    @QtCore.pyqtSlot(str, str)
    def show_scanner_draft_archived(self, epic: str, draft_id: str) -> None:
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            page.complete_scanner_draft_archive(epic, draft_id)

    @QtCore.pyqtSlot(str)
    def _open_watchlist_market(self, epic: str) -> None:
        snapshot = self._catalogue_snapshot
        rows = snapshot.rows if snapshot is not None else ()
        exact = next((row for row in rows if row.epic == epic), None)
        if exact is not None:
            self._open_watchlist_product(exact)
            return

        bound_epics = {
            binding.product_epic
            for binding in self._config.product_market_bindings
            if binding.reference_epic == epic
        }
        choices = {f"{row.name} [{row.epic}]": row for row in rows if row.epic in bound_epics}
        title = self._language.text("catalogue.follow")
        if not choices:
            QtWidgets.QMessageBox.information(
                self._stack,
                title,
                self._language.text("scanner.follow.no_product").format(epic=epic),
            )
            return

        # A reference market can represent several instruments, including derivatives
        # with different directions. Let the user select the exact contract.
        context = (self._chart_environment, self._chart_account_id, snapshot.generation_id)
        selection, accepted = QtWidgets.QInputDialog.getItem(
            self._stack,
            title,
            self._language.text("scanner.follow.choose_product").format(epic=epic),
            tuple(choices),
            0,
            False,
        )
        current = self._catalogue_snapshot
        if (
            accepted
            and selection in choices
            and current is not None
            and context == (self._chart_environment, self._chart_account_id, current.generation_id)
        ):
            self._open_watchlist_product(choices[selection])

    def _preview_market(self, epic: str) -> None:
        if self._catalogue_snapshot:
            for row in self._catalogue_snapshot.rows:
                if row.epic == epic:
                    self._preview_product(row)
                    return
        workspace = self._trading_workspace
        if workspace and workspace.plans:
            for plan in workspace.plans.rows:
                if epic == plan.reference_epic:
                    self._view_alert(plan.market)
                    return

    def _preview_product(self, row: ProductRowVM) -> None:
        snapshot = self._catalogue_snapshot
        if not snapshot or row not in snapshot.rows:
            return
        workspace = self._trading_workspace
        if workspace is not None:
            if not workspace.open_product(row):
                return
            self.open_page("dashboard")
        else:
            self.open_page("watchlist")
            watch = self._pages["watchlist"]
            watch.focus_contract(row.epic, row, self._resolved_followed_products())
        if row.product_type == "barrier" or any(
            b.product_epic == row.epic for b in self._config.product_market_bindings
        ):
            self.catalogue_product_details_requested.emit(row)

    @QtCore.pyqtSlot(object)
    def _open_watchlist_product(self, value: object) -> None:
        if not isinstance(value, ProductRowVM):
            return
        binding = next(
            (
                item
                for item in self._config.product_market_bindings
                if item.product_epic == value.epic
            ),
            None,
        )
        if self._catalogue_snapshot is None:
            if binding is not None:
                self.catalogue_product_details_requested.emit(value)
            return
        if not any(
            row.epic == value.epic for row in self._catalogue_snapshot.rows
        ):
            return
        if self._trading_workspace is not None:
            if not self._trading_workspace.open_product(value):
                return
            if value.epic not in self._followed_product_epics:
                self._followed_product_epics = (*self._followed_product_epics, value.epic)
                self.followed_product_epics_changed.emit(self._followed_product_epics)
            self.open_page("dashboard")
            if binding is not None or value.product_type == "barrier":
                self.catalogue_product_details_requested.emit(value)
            return
        if value.epic not in self._followed_product_epics:
            self._followed_product_epics = (*self._followed_product_epics, value.epic)
            self.followed_product_epics_changed.emit(self._followed_product_epics)
        self.open_page("watchlist")
        page = self._pages.get("watchlist")
        barrier_details = (
            self._chart_environment in {"DEMO", "LIVE"} and value.product_type == "barrier"
        )
        if isinstance(page, WatchlistPage):
            page.set_tracked_products(self._resolved_followed_products())
            page.select_reference_epic(value.epic)
            if barrier_details:
                page.tabs.setCurrentWidget(page.trade_plan_panel)
        if binding is not None or barrier_details:
            self.catalogue_product_details_requested.emit(value)

    @QtCore.pyqtSlot(str)
    def _remove_followed_product(self, epic: str) -> None:
        normalized = epic.strip()
        if normalized not in self._followed_product_epics:
            return
        self._followed_product_epics = tuple(
            item for item in self._followed_product_epics if item != normalized
        )
        page = self._pages.get("watchlist")
        if isinstance(page, WatchlistPage):
            page.close_scanner_ticket(normalized)
            if self._trading_workspace is None:
                page.set_tracked_products(self._resolved_followed_products())
        self.followed_product_epics_changed.emit(self._followed_product_epics)

    def _resolved_followed_products(self) -> tuple[ProductRowVM, ...]:
        snapshot = self._catalogue_snapshot
        if snapshot is None:
            return ()
        by_epic = {row.epic: row for row in snapshot.rows}
        return tuple(
            by_epic[epic]
            for epic in self._followed_product_epics
            if epic in by_epic
        )

    def set_catalogue_busy(self, busy: bool) -> None:
        page = self._pages.get("scanner")
        if isinstance(page, ScannerPage):
            page.set_busy(busy)

    def set_catalogue_stream_coverage(
        self,
        state: str,
        subscribed: int,
        total: int,
        priority: int,
    ) -> None:
        self._stream_state = state
        self._stream_subscribed = subscribed
        self._stream_total = total
        self._stream_priority = priority
        page = self._pages.get("scanner")
        if isinstance(page, ScannerPage):
            page.set_stream_coverage(state, subscribed, total, priority)

    def retranslate_ui(self) -> None:
        if self._monitoring:
            self._monitoring.retranslate_ui()
        for page in self._pages.values():
            retranslate = getattr(page, "retranslate_ui", None)
            if callable(retranslate):
                retranslate()
