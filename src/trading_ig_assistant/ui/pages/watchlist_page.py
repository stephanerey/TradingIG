"""Read-only GUI V2 watchlist backed by reference-market session streams."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil
from uuid import uuid4

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.macro import MacroVM
from trading_ig_assistant.app.projections.paper_ticket import (
    PaperTicketPreparationVM,
    build_paper_ticket_preparation,
)
from trading_ig_assistant.app.projections.scanner import (
    ScannerIndicatorVM,
    ScannerMarketRowVM,
    ScannerSignalVM,
    ScannerVM,
)
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationRow,
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.app.projections.scanner_ticket_review import (
    ScannerTicketReview,
    review_scanner_ticket,
    scanner_ticket_has_valid_levels,
)
from trading_ig_assistant.domain.analysis import (
    AnalysisCandle,
    DataState,
    IndicatorInput,
    IndicatorSeriesPoint,
)
from trading_ig_assistant.domain.market_data import (
    ChartCandleUpdate,
    ChartPriceBasis,
    Quote,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.market_navigation import (
    IGProductMarketBinding,
    resolve_ig_display_reference,
)
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.products import (
    AssetClass,
    ProductDirection,
    ProductType,
    TradableProduct,
)
from trading_ig_assistant.domain.proposal_lifecycle import ProposalState
from trading_ig_assistant.domain.proposal_risk_audit import build_proposal_risk_audit
from trading_ig_assistant.domain.proposal_scanner_audit import (
    ObservedScannerDraft,
    ScannerProposalReviewAudit,
    ScannerProposalReviewStep,
    UnsubmittedScannerDraft,
)
from trading_ig_assistant.domain.risk import ExposureState
from trading_ig_assistant.services.candle_aggregation_service import (
    chart_interval_seconds,
    chart_update_ohlc,
)
from trading_ig_assistant.services.indicator_service import (
    atr_series,
    ema_series,
    macd_series,
    rsi_series,
)
from trading_ig_assistant.services.paper_session import PaperOrderRecord, PaperTicketSubmission
from trading_ig_assistant.services.scanner_preview_service import default_scanner_strategy_profile
from trading_ig_assistant.ui.chart_view import (
    ChartCombo,
    ChartIndicatorPanel,
    ChartOverlayLevel,
    ChartOverlaySeries,
    ChartView,
    ChartViewport,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.models.scanner_ticket_status import (
    ScannerTicketStatus,
    record_scanner_ticket_transition,
)
from trading_ig_assistant.ui.pages.chart_options import (
    ChartOptions,
    chart_levels,
    closed_count,
    next_m1_close,
    no_signal,
    scanner_history_caption,
    signal_caption,
    signal_scope,
    signal_stop,
)
from trading_ig_assistant.ui.pages.demo_barrier_panel import DemoBarrierPanel
from trading_ig_assistant.ui.pages.paper_ticket_preparation import (
    PaperTicketPreparationWidget,
)
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY

_SCANNER_AUDIT_FALLBACK_REASONS = {
    "waiting": ("SCANNER_PRICE_CHECK_REQUIRED",),
    "blocked": ("TICKET_VALIDATION_BLOCKED",),
    "ready": ("SCANNER_READY",),
}
_CHART_PROFILE = default_scanner_strategy_profile()


@dataclass
class _PreparedScannerTicket:
    origin: ScannerSignalVM
    binding: IGProductMarketBinding
    instrument: str
    preparation: PaperTicketPreparationWidget
    draft_id: str
    prepared_at_utc: datetime
    environment: str
    account_ref: str
    hold_until_utc: datetime | None = None
    preview_review: ScannerTicketReview | None = None
    wait_reason_codes: tuple[str, ...] = ()
    last_status: ScannerTicketStatus | None = None
    expiry_requested: bool = False


class _IndicatorSelector(ChartCombo):
    popup_closed = QtCore.pyqtSignal()

    def hidePopup(self) -> None:
        was_open = self.view().isVisible()
        super().hidePopup()
        if was_open:
            self.popup_closed.emit()


def _sync_chart_choices(
    combo: QtWidgets.QComboBox, choices: list[tuple[str, str]], selected: int, enabled: bool,
) -> None:
    """Preserve the current model indexes when prices or signal timestamps change."""
    with QtCore.QSignalBlocker(combo):
        while combo.count() > len(choices):
            combo.removeItem(combo.count() - 1)
        for index, (key, label) in enumerate(choices):
            if index >= combo.count():
                combo.addItem(label, key)
                continue
            if combo.itemData(index) != key:
                combo.setItemData(index, key)
            if combo.itemText(index) != label:
                combo.setItemText(index, label)
        if combo.currentIndex() != selected:
            combo.setCurrentIndex(selected)
        combo.setEnabled(enabled)


class WatchlistPage(QtWidgets.QWidget):
    paper_submission_requested = QtCore.pyqtSignal(object)
    scanner_draft_archival_requested = QtCore.pyqtSignal(object)
    scanner_draft_observed = QtCore.pyqtSignal(object)
    scanner_ticket_statuses_changed = QtCore.pyqtSignal(object)
    macro_open_requested = QtCore.pyqtSignal()
    product_remove_requested = QtCore.pyqtSignal(str)

    def __init__(
        self,
        language: LanguageManager,
        environment: str = "DEMO",
        product_market_bindings: tuple[IGProductMarketBinding, ...] = (),
        *,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__()
        self._language = language
        self._snapshot: ScannerVM | None = None
        self._scanner_generation: int | None = None
        self._scanner_feed = ("disconnected", "disconnected")
        self._now = now_provider or (lambda: datetime.now(UTC))
        self._market_sentiments: tuple[MarketSentiment, ...] = ()
        self._scanner_tickets: dict[str, _PreparedScannerTicket] = {}
        self._scanner_ticket_statuses: tuple[ScannerTicketStatus, ...] = ()
        self._paper_preview_exposures: tuple[ExposureState, ...] = ()
        self._scanner_review_paused = False
        self._scanner_review_timer = QtCore.QTimer(self)
        self._scanner_review_timer.setSingleShot(True)
        self._scanner_review_timer.timeout.connect(self._refresh_scanner_tickets)
        self._macro_snapshot: MacroVM | None = None
        self._selected_epic: str | None = None
        self._selected_product: ProductRowVM | None = None
        self._selected_product_binding: IGProductMarketBinding | None = None
        self._product_market_bindings = {
            binding.product_epic: binding for binding in product_market_bindings
        }
        self._tracked_products: dict[str, ProductRowVM] = {}
        self._managed_watchlist = False
        self._embedded_chart = False
        self._return_scope: tuple[int, ChartPriceBasis, ChartViewport | None] | None = None
        self._scope_switching = False
        self._level_cache: tuple[IndicatorInput, bool, tuple[ChartOverlayLevel, ...]] | None = None
        self._expiry_timer = QtCore.QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.setTimerType(QtCore.Qt.PreciseTimer)
        self._expiry_timer.timeout.connect(self._expire_chart_signal)
        self._environment = environment.strip().upper() or "INCONNU"
        self._account_ref = "ig-account:unknown"
        self._chart_updates: dict[str, list[ChartCandleUpdate]] = {}
        self._chart_indicators_cache: tuple[
            tuple[object, ...], IndicatorInput, tuple[ChartOverlaySeries, ...],
            dict[str, ChartIndicatorPanel],
        ] | None = None
        self._analysis_signature: tuple[object, ...] | None = None
        self._current_signal_rows: tuple[ScannerSignalVM, ...] = ()
        self._selected_signal: ScannerSignalVM | None = None
        self._selected_strategy_by_epic: dict[str, str] = {}
        self._decision_signals: dict[str, str] = {}
        self._indicator_panel_by_signal_key: dict[tuple[str, str], str] = {}
        self._overlay_availability_signature: tuple[object, ...] | None = None
        self._chart_flush_timer = QtCore.QTimer(self)
        self._chart_flush_timer.setSingleShot(True)
        self._chart_flush_timer.setInterval(250)
        self._chart_flush_timer.timeout.connect(self._flush_chart_update)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        self.title = QtWidgets.QLabel()
        font = self.title.font()
        font.setPointSize(16)
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)
        self.tabs = QtWidgets.QTabWidget()
        self.chart_panel = QtWidgets.QWidget()
        chart_layout = QtWidgets.QHBoxLayout(self.chart_panel)
        self.market_list = QtWidgets.QListWidget()
        self.market_list.setMinimumWidth(180)
        self.market_list.setMaximumWidth(260)
        self.market_list.currentItemChanged.connect(self._on_market_selected)
        market_column = QtWidgets.QVBoxLayout()
        market_column.addWidget(self.market_list, stretch=1)
        self.remove_product_button = QtWidgets.QPushButton()
        self.remove_product_button.setEnabled(False)
        self.remove_product_button.clicked.connect(self._request_selected_product_removal)
        market_column.addWidget(self.remove_product_button)
        chart_layout.addLayout(market_column)
        chart_column = QtWidgets.QVBoxLayout()
        overlay_row = QtWidgets.QGridLayout()
        overlay_row.setContentsMargins(0, 0, 0, 0)
        overlay_row.setHorizontalSpacing(4)
        overlay_row.setVerticalSpacing(2)
        self.overlay_title = QtWidgets.QLabel()
        self.overlay_title.setMinimumWidth(0)
        self.overlay_title.setSizePolicy(
            QtWidgets.QSizePolicy.Preferred,
            QtWidgets.QSizePolicy.Preferred,
        )
        self.signal_overlay_combo = _IndicatorSelector()
        self.signal_overlay_combo.setEnabled(False)
        self.signal_overlay_combo.setMinimumWidth(150)
        self.signal_overlay_combo.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Fixed,
        )
        self.signal_overlay_combo.currentIndexChanged.connect(
            self._on_overlay_signal_selected
        )
        self.entry_overlay_check = QtWidgets.QCheckBox()
        self.invalidation_overlay_check = QtWidgets.QCheckBox()
        self.target_overlay_check = QtWidgets.QCheckBox()
        self.ema_overlay_check = QtWidgets.QCheckBox()
        self.structure_overlay_check = QtWidgets.QCheckBox()
        for checkbox in (
            self.entry_overlay_check,
            self.invalidation_overlay_check,
            self.target_overlay_check,
            self.ema_overlay_check,
            self.structure_overlay_check,
        ):
            checkbox.setChecked(True)
            checkbox.setEnabled(False)
            checkbox.setMinimumWidth(0)
            checkbox.setSizePolicy(
                QtWidgets.QSizePolicy.Preferred,
                QtWidgets.QSizePolicy.Fixed,
            )
            checkbox.toggled.connect(self._apply_selected_signal_overlay)
        overlay_row.addWidget(self.overlay_title, 0, 0)
        overlay_row.addWidget(self.signal_overlay_combo, 0, 1)
        overlay_row.setColumnStretch(1, 1)
        # Keep the levels and lower-chart controls on independent rows. The
        # longest translation must not widen every cell of the grid above.
        levels = QtWidgets.QHBoxLayout()
        levels.addWidget(self.entry_overlay_check)
        levels.addWidget(self.invalidation_overlay_check)
        levels.addWidget(self.target_overlay_check)
        levels.addWidget(self.ema_overlay_check)
        levels.addStretch()
        overlay_row.addLayout(levels, 1, 0, 1, 2)
        indicators = QtWidgets.QHBoxLayout()
        indicators.addWidget(self.structure_overlay_check)
        self.indicator_panel_label = QtWidgets.QLabel()
        self.indicator_panel_combo = _IndicatorSelector()
        # Qt hides the popup before it commits the selected row. Wait for
        # currentIndexChanged to record the user's choice before reconciling.
        self.indicator_panel_combo.popup_closed.connect(
            self._refresh_closed_indicator_selector, type=QtCore.Qt.QueuedConnection,
        )
        self.indicator_panel_combo.setMinimumWidth(145)
        self.indicator_panel_combo.setSizePolicy(
            QtWidgets.QSizePolicy.Preferred,
            QtWidgets.QSizePolicy.Fixed,
        )
        self.indicator_panel_combo.currentIndexChanged.connect(
            self._on_indicator_panel_selected
        )
        indicators.addWidget(self.indicator_panel_label)
        indicators.addWidget(self.indicator_panel_combo)
        indicators.addStretch()
        overlay_row.addLayout(indicators, 2, 0, 1, 2)
        self._chart_options = QtWidgets.QWidget()
        self._chart_options.setLayout(overlay_row)
        self._options_toggle = QtWidgets.QPushButton()
        self._options_toggle.setCheckable(True)
        self._options_toggle.setAutoDefault(False)
        self._options_toggle.hide()
        self._options_toggle.toggled.connect(self._chart_options.setVisible)
        self._chart_column = chart_column
        chart_column.addWidget(self._chart_options)
        self.indicator_snapshot_label = QtWidgets.QLabel()
        self.indicator_snapshot_label.setWordWrap(True)
        self.indicator_snapshot_label.setStyleSheet(
            "color: #8fb3d9; font-size: 11px;"
        )
        chart_column.addWidget(self.indicator_snapshot_label)
        self.chart = ChartView()
        self.chart.stream_status_label.setSizePolicy(
            QtWidgets.QSizePolicy.Minimum, QtWidgets.QSizePolicy.Preferred,
        )
        self.chart._plot.setMinimumHeight(160)
        self.chart._indicator_plot.setMinimumHeight(75)
        self.chart.resolution_changed.connect(self._on_chart_configuration_changed)
        self.chart.price_basis_changed.connect(self._on_chart_configuration_changed)
        chart_column.addWidget(self.chart, stretch=1)
        chart_layout.addLayout(chart_column, stretch=1)
        self.tabs.addTab(self.chart_panel, "")
        for index, _key in enumerate(PAGE_SPEC_BY_KEY["watchlist"].tab_keys[1:], start=1):
            if index == 1:
                self.technical_panel = self._build_technical_panel()
                self.tabs.addTab(self.technical_panel, "")
                continue
            if index == 2:
                self.ai_panel = self._build_ai_panel()
                self.tabs.addTab(self.ai_panel, "")
                continue
            if index == 3:
                self.trade_plan_panel = self._build_trade_plan_panel()
                self.tabs.addTab(self.trade_plan_panel, "")
                continue
            self.history_panel = self._build_history_panel()
            self.tabs.addTab(self.history_panel, "")
        self.indicator_heading.setWordWrap(True)
        self.tabs.setUsesScrollButtons(True)
        # A standalone watchlist must fit below the account header even with
        # large system fonts, a lower plot and the full order editor visible.
        self._tab_scroll = QtWidgets.QScrollArea()
        self._tab_scroll.setWidgetResizable(True)
        self._tab_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self._tab_scroll.setWidget(self.tabs)
        layout.addWidget(self._tab_scroll, stretch=1)
        self.tabs.currentChanged.connect(self._on_watchlist_tab_changed)
        self.retranslate_ui()

    def integrate_chart(self) -> None:
        """The workspace owns selection. Keep the existing indicators and replay controls."""
        if self._embedded_chart:
            return
        # The embedded chart already has a responsive splitter and a compact toolbar.
        self._tab_scroll.takeWidget()
        self.layout().replaceWidget(self._tab_scroll, self.tabs)
        self._tab_scroll.hide()
        self._tab_scroll.deleteLater()
        self.tabs.show()
        self.title.hide()
        self.demo_barrier.hide()
        self._embedded_chart = True
        self.chart.stream_status_label.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred,
        )
        self.layout().setSizeConstraint(QtWidgets.QLayout.SetNoConstraint)
        self.tabs.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
        self.indicator_snapshot_label.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred,
        )
        self._chart_options.hide()
        self.tabs.setCornerWidget(self._options_toggle)
        self._options_toggle.show()
        self.tabs.currentChanged.connect(self._fit_workspace_tab)
        self._options_toggle.toggled.disconnect(self._chart_options.setVisible)
        self.studies = ChartOptions()
        self.studies.hide()
        self.studies.changed.connect(self._apply_selected_signal_overlay)
        self._options_toggle.toggled.connect(self.studies.setVisible)
        signal_line = QtWidgets.QHBoxLayout()
        signal_line.addWidget(self.overlay_title)
        signal_line.addWidget(self.signal_overlay_combo, 1)
        self.signal_overlay_combo.setProperty("chartMenu", True)
        self.signal_overlay_combo.popup_closed.connect(
            self._refresh_analysis_panels, type=QtCore.Qt.QueuedConnection,
        )
        self.signal_overlay_combo.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed,
        )
        self._chart_column.insertLayout(0, signal_line)
        self.signal_basis = QtWidgets.QPushButton()
        self.signal_basis.setObjectName("chartBasis")
        self.signal_basis.clicked.connect(self._switch_chart_scope)
        self.signal_basis.hide()
        self._chart_column.insertWidget(1, self.signal_basis, alignment=QtCore.Qt.AlignLeft)
        self._chart_column.insertWidget(2, self.studies)
        self._chart_column.setSpacing(3)
        self.chart.set_workspace_locale(self._language.locale)
        self.chart.layout().setContentsMargins(2, 2, 2, 2)
        self._fit_workspace_tab(0)
        self.retranslate_ui()
        self.market_list.hide()
        self.remove_product_button.hide()
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.chart_panel.layout().setContentsMargins(4, 4, 4, 4)
        self.chart._plot.setMinimumHeight(155)
        self.chart._indicator_plot.setMinimumHeight(61)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(QtCore.Qt.ElideRight)
        self._managed_watchlist = True
        self._clear_selection()

    def _fit_workspace_tab(self, index: int) -> None:
        self._options_toggle.setVisible(index == 0)
        for i in range(self.tabs.count()):
            mode = (QtWidgets.QSizePolicy.Preferred if i == index
                    else QtWidgets.QSizePolicy.Ignored)
            self.tabs.widget(i).setSizePolicy(mode, mode)
        self.tabs.updateGeometry()
        self.updateGeometry()

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        if (getattr(self, "_embedded_chart", False)
                and self.tabs.currentWidget() is self.chart_panel):
            # Qt otherwise reserves the full order-form height for a hidden sibling tab.
            return self.minimumSizeHint().height() + (40 if width < 555 else 18)
        return super().heightForWidth(width)

    def minimumSizeHint(self) -> QtCore.QSize:  # noqa: N802
        if getattr(self, "_embedded_chart", False):
            size = self.tabs.currentWidget().minimumSizeHint()
            if self.tabs.currentWidget() is self.chart_panel:
                return QtCore.QSize(max(408, size.width() + 6), size.height() + 45)
            return QtCore.QSize(max(394, size.width() + 6), size.height() + 42)
        return super().minimumSizeHint()

    def reset_market_session(self) -> None:
        self._selected_strategy_by_epic.clear()
        self._decision_signals.clear()
        self._chart_indicators_cache = self._level_cache = None
        self._chart_updates.clear()
        self._snapshot = None
        self._tracked_products.clear()
        self._clear_scanner_tickets()
        self._clear_selection()

    def set_session_levels(self, mapping) -> None:
        previous = getattr(self, "_session_levels", {})
        self._session_levels = mapping
        selected = self._selected_epic
        if selected and previous.get(selected) != mapping.get(selected):
            self._apply_selected_signal_overlay()

    def set_decision_signals(self, mapping: dict[str, str]) -> None:
        """Align the chart's default selection with the exact workspace decision."""
        selected = self._selected_epic or ""
        previous = self._decision_signals.get(selected)
        self._decision_signals = dict(mapping)
        if self._embedded_chart and selected and mapping.get(selected) != previous:
            self._analysis_signature = None
            self._refresh_analysis_panels()

    def focus_contract(
        self, epic: str, product: ProductRowVM | None, tracked: tuple[ProductRowVM, ...],
    ) -> None:
        """A missing reference may still have real scanner data. Never retain another chart."""
        self._tracked_products = {row.epic: row for row in tracked}
        if product is not None:
            self._tracked_products[epic] = product
        if not epic or (product is None and self._row_for_epic(epic) is None):
            if self._selected_epic:
                self._clear_selection()
            return
        if self._selected_epic != epic or (
            self._selected_product is None
        ) != (product is None) or (
            product and self._selected_product and product.expiry != self._selected_product.expiry
        ):
            self._clear_selection()
            self._select_epic(epic)
        elif product != self._selected_product:
            self._selected_product = product
            self._refresh_paper_ticket()
            self._refresh_selected_quote()
            self._refresh_analysis_panels()
        elif product is None:
            self._refresh_selected_quote()

    def set_scanner_snapshot(self, snapshot: ScannerVM) -> None:
        self._snapshot = snapshot
        self._queue_scanner_review()
        if self._managed_watchlist:
            self._refresh_analysis_panels()
            return
        selected = self._selected_epic
        new_epics = tuple(row.reference_epic for row in snapshot.rows)
        current_epics = tuple(
            str(self.market_list.item(index).data(QtCore.Qt.UserRole))
            for index in range(self.market_list.count())
        )
        if new_epics == current_epics:
            for index, row in enumerate(snapshot.rows):
                self.market_list.item(index).setText(f"{row.name}  {_change_text(row)}")
            self._refresh_selected_quote()
            self._refresh_analysis_panels()
            return
        self.market_list.blockSignals(True)
        self.market_list.clear()
        for row in snapshot.rows:
            item = QtWidgets.QListWidgetItem(f"{row.name}  {_change_text(row)}")
            item.setData(QtCore.Qt.UserRole, row.reference_epic)
            self.market_list.addItem(item)
        self.market_list.blockSignals(False)
        target = next(
            (
                index
                for index in range(self.market_list.count())
                if self.market_list.item(index).data(QtCore.Qt.UserRole) == selected
            ),
            0,
        )
        if self.market_list.count():
            self.market_list.setCurrentRow(target)
        self._refresh_analysis_panels()

    def set_macro_snapshot(self, snapshot: MacroVM) -> None:
        """Project the latest advisory macro/AI result into the selected market."""

        self._macro_snapshot = snapshot
        self._refresh_ai_panel(self._row_for_epic(self._selected_epic or ""))

    def set_tracked_products(self, products: tuple[ProductRowVM, ...]) -> None:
        """Render only exact catalogue products followed in the active account context."""

        self._managed_watchlist = True
        selected = self._selected_epic
        self._tracked_products = {product.epic: product for product in products}
        self._queue_scanner_review()
        new_epics = tuple(product.epic for product in products)
        current_epics = tuple(
            str(self.market_list.item(index).data(QtCore.Qt.UserRole))
            for index in range(self.market_list.count())
        )
        if new_epics == current_epics:
            for index, product in enumerate(products):
                self.market_list.item(index).setText(_product_list_text(product))
            replacement = self._tracked_products.get(selected or "")
            if replacement is not None and replacement != self._selected_product:
                self._selected_product = replacement
                self._refresh_paper_ticket()
            self._refresh_selected_quote()
            self._refresh_analysis_panels()
            return

        self.market_list.blockSignals(True)
        self.market_list.clear()
        for product in products:
            item = QtWidgets.QListWidgetItem(_product_list_text(product))
            item.setData(QtCore.Qt.UserRole, product.epic)
            item.setToolTip(f"{product.name}\n{product.epic}")
            self.market_list.addItem(item)
        self.market_list.blockSignals(False)
        target = next(
            (
                index
                for index in range(self.market_list.count())
                if self.market_list.item(index).data(QtCore.Qt.UserRole) == selected
            ),
            0,
        )
        if self.market_list.count():
            self.market_list.setCurrentRow(target)
        else:
            self._clear_selection()

    def select_reference_epic(self, epic: str) -> None:
        for index in range(self.market_list.count()):
            if self.market_list.item(index).data(QtCore.Qt.UserRole) == epic:
                self.market_list.setCurrentRow(index)
                return

    def set_environment(self, environment: str) -> None:
        normalized = environment.strip().upper() or "INCONNU"
        if self._environment != normalized:
            self._clear_scanner_tickets()
        self._chart_flush_timer.stop()
        self._chart_updates.clear()
        self._analysis_signature = None
        self._environment = normalized
        self._set_preparation_scope(self._default_preparation)
        if self._selected_epic is not None:
            self.chart.set_data_context(self._environment, self._selected_epic)
        self._render_selected_history()
        self.chart.set_stream_status("WARMING_UP")
        self._refresh_history_panel()

    def set_market_context(self, environment: str, account_id: str | None) -> None:
        """Attach the exact non-secret IG context used by price evidence."""

        account_ref = opaque_ig_account_ref(account_id)
        if self._account_ref != account_ref:
            self._clear_scanner_tickets()
        self.set_environment(environment)
        self._account_ref = account_ref
        self._set_preparation_scope(self._default_preparation)

    def _set_preparation_scope(self, preparation: PaperTicketPreparationWidget) -> None:
        preparation.draft.set_expected_price_scope(
            self._environment if self._environment in {"DEMO", "LIVE"} else None,
            self._account_ref,
        )
        self._refresh_paper_ticket()

    def select_catalogue_product(
        self,
        product: ProductRowVM,
        binding: IGProductMarketBinding | None,
    ) -> None:
        self._show_paper_preparation(product.epic)
        self._selected_product = product
        self._selected_product_binding = binding
        self._refresh_paper_ticket()
        self.tabs.setCurrentIndex(3)

    def set_catalogue_snapshot(self, snapshot: CatalogueVM) -> None:
        if self._managed_watchlist:
            replacements = {row.epic: row for row in snapshot.rows}
            products = tuple(
                replacements.get(epic, product)
                for epic, product in self._tracked_products.items()
            )
            self.set_tracked_products(products)
            return
        selected = self._selected_product
        if selected is None:
            return
        replacement = next((row for row in snapshot.rows if row.epic == selected.epic), None)
        if replacement is not None:
            self._selected_product = replacement
            self._refresh_paper_ticket()

    def apply_chart_update(self, update: ChartCandleUpdate) -> None:
        updates = self._chart_updates.setdefault(update.epic, [])
        # Late M1 bars may fill a gap. They must never become the latest chart price.
        if updates and updates[-1].timestamp_ms >= update.timestamp_ms:
            index = bisect_left(updates, update.timestamp_ms, key=lambda bar: bar.timestamp_ms)
            if updates[index].timestamp_ms == update.timestamp_ms:
                updates[index] = update
            else:
                updates.insert(index, update)
        else:
            updates.append(update)
        if len(updates) > 500:
            del updates[:-500]
        if update.epic != self._selected_epic:
            return
        if self.history_panel.isVisible():
            self._refresh_history_panel()
        if self.chart_panel.isVisible() and not self._chart_flush_timer.isActive():
            self._chart_flush_timer.start()

    def retranslate_ui(self) -> None:
        self.title.setText(self._language.text("nav.watchlist"))
        spec = PAGE_SPEC_BY_KEY["watchlist"]
        for index, key in enumerate(spec.tab_keys):
            self.tabs.setTabText(index, self._language.text(key))
        if getattr(self, "_embedded_chart", False):
            french = self._language.locale == "fr_FR"
            self._options_toggle.setText("Indicateurs" if french else "Indicators")
            self.tabs.setTabText(2, "Contexte IA" if french else "AI context")
            self.tabs.setTabText(3, "Simulation locale" if french else "Local simulation")
            self.tabs.setTabText(4, "Cours" if french else "Prices")
            self.chart.set_workspace_locale(self._language.locale)
        self.indicator_heading.setText(
            self._language.text("watchlist.indicators.heading")
        )
        self.indicator_table.setHorizontalHeaderLabels(
            [
                self._language.text("watchlist.indicator.column.name"),
                self._language.text("watchlist.indicator.column.value"),
                self._language.text("watchlist.indicator.column.params"),
                self._language.text("watchlist.indicator.column.state"),
                self._language.text("watchlist.indicator.column.candles"),
                self._language.text("watchlist.indicator.column.source"),
            ]
        )
        self.technical_table.setHorizontalHeaderLabels(
            [
                self._language.text("watchlist.signal.strategy"),
                self._language.text("watchlist.signal.product"),
                self._language.text("watchlist.signal.direction"),
                self._language.text("watchlist.signal.state"),
                self._language.text("watchlist.signal.entry"),
                self._language.text("watchlist.signal.invalidation"),
                self._language.text("watchlist.signal.target"),
                self._language.text("watchlist.signal.valid_until"),
            ]
        )
        for box, title_key in (
            (self.long_plan_group, "watchlist.plan.long"),
            (self.short_plan_group, "watchlist.plan.short"),
            (self.no_trade_group, "watchlist.plan.no_trade"),
        ):
            box.setTitle(self._language.text(title_key))
        self.overlay_title.setText(self._language.text("watchlist.overlay.title"))
        self._populate_signal_overlay_combo(
            self._current_signal_rows,
            self.signal_overlay_combo.currentIndex(),
        )
        self.entry_overlay_check.setText(
            self._language.text("watchlist.overlay.entry")
        )
        self.invalidation_overlay_check.setText(
            self._language.text("watchlist.overlay.invalidation")
        )
        self.target_overlay_check.setText(
            self._language.text("watchlist.overlay.target")
        )
        self.ema_overlay_check.setText(self._language.text("watchlist.overlay.ema"))
        self.structure_overlay_check.setText(
            self._language.text("watchlist.overlay.structure")
        )
        self.indicator_panel_label.setText(
            self._language.text("watchlist.overlay.indicator_panel")
        )
        self._retranslate_indicator_panel_combo()
        overlay_tooltip = self._language.text("watchlist.overlay.availability_tooltip")
        for checkbox in (
            self.entry_overlay_check,
            self.invalidation_overlay_check,
            self.target_overlay_check,
            self.ema_overlay_check,
            self.structure_overlay_check,
        ):
            checkbox.setToolTip(overlay_tooltip)
        self.indicator_panel_combo.setToolTip(
            self._language.text("watchlist.overlay.indicator_panel_tooltip")
        )
        signal_selector_tooltip = self._language.text(
            "watchlist.overlay.signal_selector_tooltip"
        )
        self.overlay_title.setToolTip(signal_selector_tooltip)
        self.signal_overlay_combo.setToolTip(signal_selector_tooltip)
        self.ai_open_button.setText(self._language.text("watchlist.ai.open_macro"))
        self.remove_product_button.setText(
            self._language.text("watchlist.remove_product")
        )
        self._default_preparation.retranslate_ui()
        self.demo_barrier.retranslate_ui()
        for ticket in self._scanner_tickets.values():
            ticket.preparation.retranslate_ui()
        self._queue_scanner_review()
        self._refresh_analysis_panels()

    def _on_market_selected(self, current: object, _previous: object) -> None:
        if isinstance(current, QtWidgets.QListWidgetItem):
            self._select_epic(str(current.data(QtCore.Qt.UserRole)))
            self.remove_product_button.setEnabled(self._managed_watchlist)
            return
        self.remove_product_button.setEnabled(False)

    @QtCore.pyqtSlot()
    def _request_selected_product_removal(self) -> None:
        if self._managed_watchlist and self._selected_epic is not None:
            self.product_remove_requested.emit(self._selected_epic)

    def _on_overlay_signal_selected(self, index: int) -> None:
        if index < 0 or index >= len(self._current_signal_rows):
            return
        if self._embedded_chart and self._selected_epic:
            self._selected_strategy_by_epic[self._selected_epic] = (
                self._current_signal_rows[index].strategy_id
            )
        self.technical_table.selectRow(index)
        self._show_signal_detail(index)

    def _on_indicator_panel_selected(self, index: int) -> None:
        if index >= 0 and self._selected_epic is not None:
            signal = self._compatible_chart_signal(self._selected_signal)
            signal_key = (self._selected_epic, signal.strategy_id if signal else "")
            self._indicator_panel_by_signal_key[signal_key] = str(
                self.indicator_panel_combo.itemData(index) or "none"
            )
        self._apply_selected_signal_overlay()

    def _select_epic(self, epic: str) -> None:
        self._show_paper_preparation(epic)
        self._chart_flush_timer.stop()
        self._selected_epic = epic
        self._analysis_signature = None
        product = self._tracked_products.get(epic) if self._managed_watchlist else None
        if self._managed_watchlist:
            self._selected_product = product
            self._selected_product_binding = self._product_market_bindings.get(epic)
        if product is not None:
            self.chart.set_data_context(self._environment, product.epic)
            self.chart.set_selected_product(_tradable_product_from_row(product))
            self._render_selected_history()
            self._refresh_selected_quote()
            self._refresh_analysis_panels()
            self._refresh_paper_ticket()
            return
        row = self._row_for_epic(epic)
        if row is None:
            return
        self.chart.set_data_context(self._environment, row.reference_epic)
        self.chart.set_selected_product(
            TradableProduct(
                epic=row.reference_epic,
                name=row.name,
                product_type=ProductType.CASH_OR_DFB,
                asset_class=(
                    AssetClass.COMMODITIES
                    if row.asset_class == "commodities"
                    else AssetClass.INDICES
                ),
                bid=float(row.bid) if row.bid is not None else None,
                offer=float(row.offer) if row.offer is not None else None,
                net_change=float(row.net_change) if row.net_change is not None else None,
                percent_change=(
                    float(row.percent_change) if row.percent_change is not None else None
                ),
            )
        )
        self._render_selected_history()
        self._refresh_selected_quote()
        self._refresh_analysis_panels()

    def _refresh_selected_quote(self) -> None:
        epic = self._selected_epic
        if epic is None:
            return
        if self._managed_watchlist and epic in self._tracked_products:
            product = self._tracked_products.get(epic)
            if product is None:
                return
            self.chart.set_live_quote(_quote_from_product_row(product))
            self.chart.set_stream_status(
                "LIVE"
                if product.provenance.source == "ig-lightstreamer"
                or self._chart_updates.get(epic)
                else "WARMING_UP"
            )
            return
        row = self._row_for_epic(epic)
        if row is None:
            return
        self.chart.set_live_quote(
            Quote(
                epic=epic,
                bid=float(row.bid) if row.bid is not None else None,
                offer=float(row.offer) if row.offer is not None else None,
                net_change=float(row.net_change) if row.net_change is not None else None,
                percent_change=(
                    float(row.percent_change) if row.percent_change is not None else None
                ),
            )
        )
        self.chart.set_stream_status(
            "LIVE"
            if row.quote_provenance.source == "ig-lightstreamer"
            or self._chart_updates.get(epic)
            else "WARMING_UP"
        )

    @QtCore.pyqtSlot()
    def _flush_chart_update(self) -> None:
        if not self.chart_panel.isVisible():
            return
        self._render_selected_history(preserve_view=True)
        self._configure_overlay_controls(self._selected_signal)
        self._apply_selected_signal_overlay()
        self._refresh_selected_quote()

    def _on_chart_configuration_changed(self, _value: object) -> None:
        if not self._scope_switching:
            self._return_scope = None
        self._render_selected_history()
        self._configure_overlay_controls(self._selected_signal)
        self._apply_selected_signal_overlay()

    def _render_selected_history(self, *, preserve_view: bool = False) -> None:
        epic = self._selected_epic
        if epic is None:
            self.chart.set_bars([])
            return
        self.chart.set_chart_updates(
            self._chart_updates.get(epic, ()), preserve_view=preserve_view
        )

    @QtCore.pyqtSlot(int)
    def _on_watchlist_tab_changed(self, _index: int) -> None:
        self._chart_flush_timer.stop()
        self._refresh_history_panel()
        self._flush_chart_update()

    def showEvent(self, event: QtCore.QEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._on_watchlist_tab_changed(self.tabs.currentIndex())

    def _row_for_epic(self, epic: str) -> ScannerMarketRowVM | None:
        if self._snapshot is None:
            return None
        if self._embedded_chart:
            # The workspace displays the exact CFD even when its informational market
            # points at a different contract. Do not mix their bars, scores or levels.
            if self._snapshot.generation_id != self._scanner_generation:
                return None
            for rows in (self._snapshot.execution_rows, self._snapshot.rows):
                for row in rows:
                    if row.reference_epic == epic:
                        return replace(row, strategy_signals=tuple(
                            signal for signal in row.strategy_signals
                            if signal.product_epic == epic
                        ))
            return None
        if self._managed_watchlist:
            reference = resolve_ig_display_reference(
                epic, tuple(self._product_market_bindings.values()),
            )
            if reference is None:
                return None
            row = next(
                (
                    candidate
                    for candidate in self._snapshot.rows
                    if candidate.reference_epic == reference.reference_epic
                ),
                None,
            )
            if row is None:
                return None
            return replace(
                row,
                strategy_signals=tuple(
                    signal for signal in row.strategy_signals if signal.product_epic == epic
                ),
            )
        return next((row for row in self._snapshot.rows if row.reference_epic == epic), None)

    def _clear_selection(self) -> None:
        self._expiry_timer.stop()
        self._return_scope = None
        if self._embedded_chart:
            self.signal_basis.hide()
            self.signal_overlay_combo.hidePopup()
        self._show_paper_preparation(None)
        self._chart_flush_timer.stop()
        self._selected_epic = None
        self._selected_product = None
        self._selected_product_binding = None
        self._analysis_signature = None
        if self._embedded_chart:
            self.studies.render(0, None, self._language.locale == "fr_FR")
        self.remove_product_button.setEnabled(False)
        self.chart.clear_selected_product(self._language.text("watchlist.no_product"))
        self.chart.set_stream_status("WARMING_UP")
        self.demo_barrier.set_contract(None, None)
        self._refresh_analysis_panels()

    def _refresh_paper_ticket(self) -> None:
        product = self._selected_product
        if (
            not getattr(self, "_embedded_chart", False)
            and self._environment in {"DEMO", "LIVE"}
            and product is not None
            and product.product_type == "barrier"
        ):
            observation = product.demo_barrier
            if observation is not None and (
                observation.account_ref != self._account_ref
                or observation.environment.value.upper() != self._environment
            ):
                observation = None
            self.demo_barrier.set_contract(
                (self._environment, self._account_ref, product.epic), observation,
            )
        else:
            self.demo_barrier.set_contract(None, None)
        if product is None:
            return
        self.paper_ticket_preparation.set_snapshot(
            self._prepare_product(product, self._selected_product_binding, self._now())
        )
        self._queue_scanner_review()

    def _prepare_product(
        self, product: ProductRowVM, binding: IGProductMarketBinding | None, now: datetime
    ) -> PaperTicketPreparationVM:
        return build_paper_ticket_preparation(
            product=product, binding=binding, evaluated_at_utc=now,
            environment=self._environment, account_ref=self._account_ref,
        )

    def set_scanner_status(
        self, *, generation_id: int | None, rest_status: str, stream_status: str
    ) -> None:
        changed = self._scanner_generation != generation_id
        if changed:
            self._clear_scanner_tickets()
        self._scanner_generation = generation_id
        self._scanner_feed = (rest_status, stream_status)
        if changed and self._embedded_chart:
            self._selected_strategy_by_epic.clear()
            self._decision_signals.clear()
            self._analysis_signature = None
            self.signal_overlay_combo.hidePopup()
            self._refresh_analysis_panels()
        self._queue_scanner_review()

    def set_market_sentiments(self, sentiments: tuple[MarketSentiment, ...]) -> None:
        if sentiments != self._market_sentiments:
            self._market_sentiments = sentiments
            self._queue_scanner_review()

    def _current_scanner_observation(
        self, binding: IGProductMarketBinding, now: datetime
    ) -> ScannerObservationRow | None:
        snapshot = self._snapshot
        if snapshot is None or snapshot.generation_id != self._scanner_generation:
            return None
        row = next(
            (item for item in snapshot.rows if item.reference_epic == binding.reference_epic),
            None,
        )
        if row is None:
            return None
        rest_status, stream_status = self._scanner_feed
        (observation,) = project_scanner_observations(
            replace(snapshot, rows=(row,)), now_utc=now,
            rest_status=rest_status, stream_status=stream_status,
        )
        return observation

    def _current_scanner_candidate(self) -> ScannerSignalVM | None:
        binding = self._selected_product_binding
        if binding is None:
            return None
        observation = self._current_scanner_observation(binding, self._now())
        if observation is None:
            return None
        signal = observation.signal
        if (
            observation.state is not ScannerObservationState.CANDIDATE
            or signal is None or signal.product_epic != self._selected_epic
            or not scanner_ticket_has_valid_levels(signal)
        ):
            return None
        return signal

    def _review_scanner_ticket(
        self, ticket: _PreparedScannerTicket, now: datetime
    ) -> ScannerTicketReview:
        binding = ticket.binding
        market = binding.canonical_underlying_id
        assessment = next(
            (item for item in self._market_sentiments
             if item.market == market and item.horizon == SentimentHorizon.INTRADAY),
            None,
        )
        review = review_scanner_ticket(
            ticket.origin, self._current_scanner_observation(binding, now), market=market,
            assessment=assessment, hold_until_utc=ticket.hold_until_utc, now_utc=now,
        )
        ticket.hold_until_utc = review.hold_until_utc
        return review

    def _scanner_review_signal(self, ticket: _PreparedScannerTicket) -> ScannerSignalVM | None:
        if self._scanner_tickets.get(ticket.origin.product_epic) is not ticket:
            return None
        return self._review_scanner_ticket(ticket, self._now()).signal

    def _scanner_review_blocker(self, ticket: _PreparedScannerTicket) -> str | None:
        ticket.wait_reason_codes = ()
        epic = ticket.origin.product_epic
        if self._scanner_tickets.get(epic) is not ticket:
            ticket.wait_reason_codes = ("SCANNER_TICKET_UNAVAILABLE",)
            return self._language.text("watchlist.scanner_proposal.unavailable")
        now = self._now()
        review = self._review_scanner_ticket(ticket, now)
        ticket.preview_review = review
        if review.signal is None:
            ticket.wait_reason_codes = (review.reason_code,)
            return self._scanner_review_message(review)
        product = self._scanner_ticket_product(epic)
        if product is None:
            ticket.wait_reason_codes = ("CATALOGUE_QUOTE_UNAVAILABLE",)
            return self._language.text("watchlist.scanner_proposal.quote")
        if review.hold_until_utc is not None and (
            product.provenance.received_at_utc is None
            or product.provenance.received_at_utc < review.hold_until_utc
        ):
            ticket.wait_reason_codes = ("POST_ANNOUNCEMENT_QUOTE_REQUIRED",)
            return self._language.text("watchlist.scanner_proposal.post_announcement_quote")
        preparation = self._prepare_product(product, ticket.binding, now)
        ticket.wait_reason_codes = preparation.reason_codes
        return " · ".join(
            self._language.text(f"paper.ticket.reason.{reason}")
            for reason in preparation.reason_codes
        ) or None

    def _scanner_review_message(self, review: ScannerTicketReview) -> str:
        code = review.reason_code
        until = review.hold_until_utc
        tr = self._language.text
        if code == "CALENDAR_HOLD" and until is not None:
            event = review.calendar_event
            key = (
                "watchlist.scanner_proposal.event_hold" if event is not None
                else "watchlist.scanner_proposal.calendar_hold"
            )
            return tr(key).format(
                title=event.title if event is not None else "",
                until=until.strftime("%Y-%m-%d %H:%M:%S UTC"),
            )
        if code.startswith("SCANNER_"):
            return tr(f"watchlist.scanner_proposal.{code.lower()}")
        return tr(f"monitor.scanner.context.reason.{code.lower()}")

    def _queue_scanner_review(self) -> None:
        timer = self._scanner_review_timer
        if self._scanner_tickets and not self._scanner_review_paused and (
            not timer.isActive() or timer.interval() != 0
        ):
            timer.start(0)

    @property
    def scanner_ticket_statuses(self) -> tuple[ScannerTicketStatus, ...]:
        return self._scanner_ticket_statuses

    def _publish_scanner_tickets(self, rows: tuple[ScannerTicketStatus, ...]) -> None:
        if rows != self._scanner_ticket_statuses:
            self._scanner_ticket_statuses = rows
            self.scanner_ticket_statuses_changed.emit(rows)

    def _scanner_ticket_product(self, epic: str) -> ProductRowVM | None:
        if self._managed_watchlist:
            return self._tracked_products.get(epic)
        selected = self._selected_product
        return selected if selected is not None and selected.epic == epic else None

    def _refresh_scanner_tickets(self) -> None:
        if self._scanner_review_paused:
            return
        now = self._now()
        rows = []
        deadlines = []
        expired = []
        for epic, ticket in self._scanner_tickets.items():
            review = self._review_scanner_ticket(ticket, now)
            preparation = ticket.preparation
            product = self._scanner_ticket_product(epic)
            if product is None:
                preparation.clear_scanner_quote()
            else:
                snapshot = self._prepare_product(product, ticket.binding, now)
                preparation.set_snapshot(snapshot)
                if snapshot.price_evidence is not None:
                    # The exact cutoff is inclusive in PriceEvidence.is_usable_at.
                    deadlines.append(
                        snapshot.price_evidence.fresh_until_utc + timedelta(milliseconds=1)
                    )
            preparation.refresh_scanner_draft(review.signal)
            self._record_scanner_status(ticket)
            if ticket.last_status is not None:
                rows.append(ticket.last_status)
            if review.reevaluate_at_utc is not None:
                deadlines.append(review.reevaluate_at_utc)
            if ticket.hold_until_utc is None:
                expires = ticket.origin.valid_until_utc
                if now < expires:
                    deadlines.append(expires)
                elif not ticket.expiry_requested:
                    expired.append(ticket)
        self._publish_scanner_tickets(tuple(rows))
        deadline = min((value for value in deadlines if value > now), default=None)
        if deadline is not None:
            delay_ms = ceil((deadline - now).total_seconds() * 1000)
            self._scanner_review_timer.start(min(delay_ms, 2_147_483_647))
        for ticket in expired:
            ticket.expiry_requested = True
            self._archive_scanner_draft(ticket, ProposalState.EXPIRED)

    def _record_scanner_status(self, ticket: _PreparedScannerTicket) -> None:
        draft = ticket.preparation.draft
        feedback = draft.scanner_feedback
        signal = draft.scanner_signal
        if feedback is None or signal is None:
            return
        reason = " · ".join(
            self._language.text(f"monitor.reason.{code}") for code in feedback.reason_codes
        ) or feedback.reason
        hold = None
        calendar_title = None
        review = ticket.preview_review
        if review is not None and ticket.wait_reason_codes == ("CALENDAR_HOLD",):
            hold = review.hold_until_utc
            reason = (
                review.calendar_event.title if review.calendar_event is not None
                else self._language.text("monitor.tickets.calendar_hold")
            )
            if review.calendar_event is not None:
                calendar_title = " ".join(
                    "".join(char for char in reason if char.isprintable() or char.isspace()).split()
                )[:180].strip() or None
        risk = None
        if draft.last_decision is not None and draft.last_submission is not None:
            risk = build_proposal_risk_audit(
                draft.last_decision, draft.last_submission.risk_snapshot.reference_currency
            )
        status = ScannerTicketStatus(
            epic=signal.product_epic, instrument=ticket.instrument, side=signal.side,
            state=feedback.state, reason=reason, hold_until_utc=hold,
            valid_until_utc=signal.valid_until_utc if feedback.state == "ready" else None,
            reevaluated=signal.signal_id != ticket.origin.signal_id, risk_audit=risk,
            draft_id=ticket.draft_id, calendar_title=calendar_title,
        )
        reason_codes = feedback.reason_codes or ticket.wait_reason_codes
        previous = ticket.last_status
        ticket.last_status = record_scanner_ticket_transition(
            status, previous, at_utc=self._now(),
            reason_code=reason_codes or feedback.reason,
            signal_id=signal.signal_id,
        )
        generation = self._scanner_generation
        if (
            generation is not None
            and (previous is None or ticket.last_status.transitions != previous.transitions)
            and (ticket.environment, ticket.account_ref) == (self._environment, self._account_ref)
        ):
            self.scanner_draft_observed.emit(ObservedScannerDraft(
                generation, ticket.environment, ticket.account_ref, signal.product_epic,
                signal.strategy_id, ticket.prepared_at_utc, ticket.origin.valid_until_utc,
                self._scanner_audit(ticket, signal.signal_id),
            ))

    def _clear_scanner_tickets(self) -> None:
        for ticket in tuple(self._scanner_tickets.values()):
            ticket.preparation.close_scanner_draft()
        self._default_preparation.close_scanner_draft()
        self._scanner_review_timer.stop()
        self._publish_scanner_tickets(())

    def _on_scanner_draft_closed(self, preparation: PaperTicketPreparationWidget) -> None:
        epic = next((
            epic for epic, ticket in self._scanner_tickets.items()
            if ticket.preparation is preparation
        ), None)
        if epic is not None:
            self._remove_scanner_ticket(epic)

    def _remove_scanner_ticket(self, epic: str) -> None:
        ticket = self._scanner_tickets.pop(epic)
        preparation = ticket.preparation
        if preparation is self.paper_ticket_preparation:
            old_default = self._default_preparation
            self._default_preparation = preparation
            preparation = old_default
        self._paper_ticket_stack.removeWidget(preparation)
        preparation.deleteLater()
        self._publish_scanner_tickets(tuple(
            row for row in self.scanner_ticket_statuses if row.epic != epic
        ))
        self._queue_scanner_review()

    @property
    def paper_ticket_preparation(self) -> PaperTicketPreparationWidget:
        return self._paper_ticket_stack.currentWidget()

    def _new_paper_preparation(self) -> PaperTicketPreparationWidget:
        preparation = PaperTicketPreparationWidget(self._language, now_provider=lambda: self._now())
        self._set_preparation_scope(preparation)
        preparation.draft.set_open_exposures(self._paper_preview_exposures)
        preparation.draft.scanner_inputs_changed.connect(self._queue_scanner_review)
        preparation.paper_submission_requested.connect(
            lambda value: self._relay_paper_submission(preparation, value)
        )
        preparation.scanner_draft_closed.connect(lambda: self._on_scanner_draft_closed(preparation))
        preparation.scanner_draft_withdrawal_requested.connect(
            lambda: self._withdraw_scanner_draft(preparation)
        )
        self._paper_ticket_stack.addWidget(preparation)
        return preparation

    def _show_paper_preparation(self, epic: str | None) -> None:
        ticket = self._scanner_tickets.get(epic) if epic is not None else None
        self._paper_ticket_stack.setCurrentWidget(
            ticket.preparation if ticket is not None else self._default_preparation
        )

    def set_paper_preview_exposures(self, exposures: tuple[ExposureState, ...]) -> None:
        self._paper_preview_exposures = exposures
        self._default_preparation.draft.set_open_exposures(exposures)
        for ticket in self._scanner_tickets.values():
            ticket.preparation.draft.set_open_exposures(exposures)
        self._queue_scanner_review()

    def close_scanner_ticket(self, epic: str) -> None:
        if (ticket := self._scanner_tickets.get(epic)) is not None:
            ticket.preparation.close_scanner_draft()

    def open_scanner_ticket(self, epic: str) -> bool:
        if epic not in self._scanner_tickets:
            return False
        self.select_reference_epic(epic)
        if self._selected_epic != epic:
            self._select_epic(epic)
        self._show_paper_preparation(epic)
        self.tabs.setCurrentWidget(self.trade_plan_panel)
        self._queue_scanner_review()
        return True

    def _adopt_scanner_signal(self, row: int, _column: int) -> None:
        candidate = self._current_scanner_candidate()
        product = self._selected_product
        binding = self._selected_product_binding
        prepared_at = self._now()
        if (
            candidate is None or product is None or binding is None
            or product.epic != candidate.product_epic or binding.product_epic != product.epic
            or candidate.valid_until_utc <= prepared_at
            or not 0 <= row < len(self._current_signal_rows)
            or candidate != self._current_signal_rows[row]
        ):
            self.technical_detail.appendPlainText(
                self._language.text("watchlist.scanner_proposal.unavailable")
            )
            return
        self._refresh_paper_ticket()
        previous = self._scanner_tickets.get(product.epic)
        if previous is not None and (
            previous.origin == candidate
            or (
                previous.hold_until_utc is not None
                and previous.origin.strategy_id == candidate.strategy_id
                and previous.origin.side == candidate.side
            )
        ):
            self.open_scanner_ticket(product.epic)
            return
        prep = self.paper_ticket_preparation
        ticket = _PreparedScannerTicket(
            candidate, binding, product.name, prep,
            f"scanner-draft:{uuid4().hex}", prepared_at, self._environment, self._account_ref,
            hold_until_utc=previous.hold_until_utc if previous is not None else None,
        )
        self._scanner_tickets[product.epic] = ticket
        if prep.open_scanner_draft(
            candidate, lambda: self._scanner_review_signal(ticket),
            context_blocker=lambda: self._scanner_review_blocker(ticket),
        ):
            self._record_scanner_status(ticket)
            if prep is self._default_preparation:
                self._default_preparation = self._new_paper_preparation()
            self.tabs.setCurrentWidget(self.trade_plan_panel)
            self._queue_scanner_review()
        else:
            if previous is None:
                self._scanner_tickets.pop(product.epic)
            else:
                self._scanner_tickets[product.epic] = previous
            self.technical_detail.appendPlainText(
                self._language.text("watchlist.scanner_proposal.quote")
            )

    def confirms_scanner_origin(self, submission: PaperTicketSubmission) -> bool:
        evidence = submission.price_evidence
        intent = submission.ticket.intent
        ticket = self._scanner_tickets.get(intent.product_id)
        if ticket is None or ticket.preparation is not self.paper_ticket_preparation:
            return False
        signal = self._scanner_review_signal(ticket)
        return (
            signal is not None and signal.signal_id == intent.signal_id
            and signal.strategy_id == submission.scanner_strategy_id
            and signal.product_epic == intent.product_id
            and signal.side == intent.direction.value.lower()
            and signal.invalidation == intent.requested_stop
            and signal.target == intent.requested_target
            and signal.valid_until_utc == intent.expires_at_utc
            and signal.entry_low is not None and signal.entry_high is not None
            and signal.entry_low <= submission.ticket.entry_price <= signal.entry_high
            and evidence is not None
            and evidence.identity.environment.upper() == self._environment
            and evidence.identity.account_ref == self._account_ref
            and (
                ticket.hold_until_utc is None
                or evidence.received_at_utc >= ticket.hold_until_utc
            )
        )

    def _relay_paper_submission(
        self, preparation: PaperTicketPreparationWidget, value: object
    ) -> None:
        if preparation is not self.paper_ticket_preparation or self._scanner_review_paused:
            return
        if isinstance(value, PaperTicketSubmission) and value.scanner_strategy_id is not None:
            value = self._attach_scanner_review(value)
        self._scanner_review_paused = True
        try:
            self.paper_submission_requested.emit(value)
        finally:
            self._scanner_review_paused = False
            self._queue_scanner_review()

    def _attach_scanner_review(self, value: PaperTicketSubmission) -> PaperTicketSubmission:
        intent = value.ticket.intent
        ticket = self._scanner_tickets.get(intent.product_id)
        if ticket is None or intent.signal_id is None:
            return value
        draft = ticket.preparation.draft
        if (
            ticket.preparation is not self.paper_ticket_preparation
            or draft.last_submission != value
        ):
            return value
        self._record_scanner_status(ticket)
        status = ticket.last_status
        if status is None or status.state != "ready":
            return value
        audit = self._scanner_audit(ticket, intent.signal_id)
        return replace(value, scanner_review_audit=audit)

    @staticmethod
    def _scanner_audit(
        ticket: _PreparedScannerTicket, signal_id: str,
    ) -> ScannerProposalReviewAudit:
        status = ticket.last_status
        steps = tuple(
            ScannerProposalReviewStep(
                at_utc=step.at_utc, state=step.state,
                reason_codes=step.reason_codes or _SCANNER_AUDIT_FALLBACK_REASONS[step.state],
                hold_until_utc=step.hold_until_utc, valid_until_utc=step.valid_until_utc,
                reevaluated=step.reevaluated, risk_audit=step.risk_audit,
                calendar_title=step.calendar_title,
            )
            for step in (status.transitions if status else ())
        )
        return ScannerProposalReviewAudit(
            ticket.origin.signal_id, signal_id, steps, draft_id=ticket.draft_id,
        )

    def _withdraw_scanner_draft(self, preparation: PaperTicketPreparationWidget) -> None:
        signal = preparation.draft.scanner_signal
        if signal is None or preparation is not self.paper_ticket_preparation:
            return
        ticket = self._scanner_tickets.get(signal.product_epic)
        if ticket is not None:
            self._archive_scanner_draft(ticket, ProposalState.CANCELLED)

    def _archive_scanner_draft(self, ticket: _PreparedScannerTicket, state: ProposalState) -> None:
        signal = ticket.preparation.draft.scanner_signal
        if (
            self._scanner_review_paused
            or signal is None
            or self._scanner_tickets.get(ticket.origin.product_epic) is not ticket
            or (ticket.environment, ticket.account_ref) != (self._environment, self._account_ref)
        ):
            return
        self.scanner_draft_archival_requested.emit(UnsubmittedScannerDraft(
            draft_id=ticket.draft_id,
            environment=ticket.environment,
            account_ref=ticket.account_ref,
            instrument_id=signal.product_epic,
            strategy_id=signal.strategy_id,
            prepared_at_utc=ticket.prepared_at_utc,
            expires_at_utc=signal.valid_until_utc,
            decided_at_utc=self._now(),
            state=state,
            review=self._scanner_audit(ticket, signal.signal_id),
        ))

    def complete_scanner_draft_archive(self, epic: str, draft_id: str) -> None:
        ticket = self._scanner_tickets.get(epic)
        if ticket is not None and ticket.draft_id == draft_id:
            ticket.preparation.close_scanner_draft()

    def _build_technical_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        self.technical_summary = QtWidgets.QLabel()
        self.technical_summary.setWordWrap(True)
        self.technical_summary.setMinimumWidth(0)
        self.technical_summary.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        layout.addWidget(self.technical_summary)
        self.indicator_heading = QtWidgets.QLabel()
        self.indicator_heading.setProperty("role", "sectionHeading")
        layout.addWidget(self.indicator_heading)
        self.indicator_table = QtWidgets.QTableWidget(0, 6)
        self.indicator_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.indicator_table.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.indicator_table.setAlternatingRowColors(True)
        self.indicator_table.setMinimumWidth(0)
        self.indicator_table.setMaximumHeight(190)
        self.indicator_table.setSizeAdjustPolicy(QtWidgets.QAbstractScrollArea.AdjustIgnored)
        self.indicator_table.setHorizontalScrollMode(
            QtWidgets.QAbstractItemView.ScrollPerPixel
        )
        self.indicator_table.verticalHeader().setVisible(False)
        self.indicator_table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((155, 105, 115, 100, 90, 190)):
            self.indicator_table.setColumnWidth(column, width)
        layout.addWidget(self.indicator_table)
        self.technical_table = QtWidgets.QTableWidget(0, 8)
        self.technical_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.technical_table.cellDoubleClicked.connect(self._adopt_scanner_signal)
        self.technical_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.technical_table.setAlternatingRowColors(True)
        self.technical_table.setMinimumWidth(0)
        self.technical_table.setSizeAdjustPolicy(QtWidgets.QAbstractScrollArea.AdjustIgnored)
        self.technical_table.setHorizontalScrollMode(
            QtWidgets.QAbstractItemView.ScrollPerPixel
        )
        self.technical_table.verticalHeader().setVisible(False)
        self.technical_table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((110, 165, 105, 100, 115, 105, 105, 145)):
            self.technical_table.setColumnWidth(column, width)
        layout.addWidget(self.technical_table, stretch=1)
        self.technical_detail = QtWidgets.QPlainTextEdit()
        self.technical_detail.setReadOnly(True)
        self.technical_detail.setMaximumHeight(165)
        self.technical_table.currentCellChanged.connect(
            lambda row, _column, _previous_row, _previous_column: self._show_signal_detail(row)
        )
        layout.addWidget(self.technical_detail)
        return panel

    def _build_ai_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        self.ai_status = QtWidgets.QLabel()
        self.ai_status.setWordWrap(True)
        self.ai_status.setMinimumWidth(0)
        self.ai_status.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        self.ai_status.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        self.ai_status.setProperty("role", "card")
        layout.addWidget(self.ai_status)
        self.ai_sources = QtWidgets.QLabel()
        self.ai_sources.setWordWrap(True)
        self.ai_sources.setMinimumWidth(0)
        self.ai_sources.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        self.ai_sources.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        self.ai_sources.setProperty("role", "muted")
        layout.addWidget(self.ai_sources)
        self.ai_open_button = QtWidgets.QPushButton()
        self.ai_open_button.clicked.connect(self.macro_open_requested)
        layout.addWidget(self.ai_open_button)
        layout.addStretch(1)
        return panel

    def _build_history_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        self.history_summary = QtWidgets.QLabel()
        self.history_summary.setWordWrap(True)
        self.history_summary.setMinimumWidth(0)
        self.history_summary.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        self.history_summary.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        layout.addWidget(self.history_summary)
        layout.addStretch(1)
        return panel

    def _build_trade_plan_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        self.demo_barrier = DemoBarrierPanel(self._language, self._now)
        layout.addWidget(self.demo_barrier)
        scenario_row = QtWidgets.QHBoxLayout()
        self.long_plan_group, self.long_plan_text = self._scenario_group()
        self.short_plan_group, self.short_plan_text = self._scenario_group()
        self.no_trade_group, self.no_trade_text = self._scenario_group()
        scenario_row.addWidget(self.long_plan_group)
        scenario_row.addWidget(self.short_plan_group)
        scenario_row.addWidget(self.no_trade_group)
        layout.addLayout(scenario_row)
        self._paper_ticket_stack = QtWidgets.QStackedWidget()
        self._default_preparation = self._new_paper_preparation()
        layout.addWidget(self._paper_ticket_stack, stretch=1)
        return panel

    @staticmethod
    def _scenario_group() -> tuple[QtWidgets.QGroupBox, QtWidgets.QLabel]:
        group = QtWidgets.QGroupBox()
        group_layout = QtWidgets.QVBoxLayout(group)
        label = QtWidgets.QLabel()
        label.setWordWrap(True)
        label.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        label.setMinimumWidth(0)
        label.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        group.setMinimumWidth(0)
        group.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        group_layout.addWidget(label)
        return group, label

    def _refresh_analysis_panels(self) -> None:
        if self._embedded_chart and self.signal_overlay_combo.view().isVisible():
            # The row under the pointer must keep its identity until Qt commits the choice.
            # Remove obsolete levels immediately, even while the menu stays open.
            self._apply_selected_signal_overlay()
            return
        row = self._row_for_epic(self._selected_epic or "")
        if row is None:
            signature = (self._selected_epic, self._language.locale)
            if signature == self._analysis_signature:
                return
            self._analysis_signature = signature
            self.technical_summary.setText(self._language.text(
                "watchlist.technical.graph_indicators"
                if self._selected_epic else "watchlist.no_market"
            ))
            self.indicator_table.setRowCount(0)
            self.technical_table.setRowCount(0)
            self.technical_detail.clear()
            self._current_signal_rows = ()
            self._selected_signal = None
            self._populate_signal_overlay_combo((), -1)
            self._configure_overlay_controls(None)
            self._apply_selected_signal_overlay()
            self._refresh_ai_panel(None)
            self._refresh_trade_plan(None)
            self._refresh_history_panel()
            return
        signature = (
            row.reference_epic,
            row.selected_signal_id,
            row.technical_score,
            row.context_score,
            row.context_level,
            row.context_components,
            row.context_reason_codes,
            row.context_provenance,
            row.context_safety_veto,
            row.signal_direction,
            row.recommendation,
            row.observed_candles,
            row.required_candles,
            row.reason_codes,
            row.evaluated_at_utc,
            row.strategy_signals,
            row.indicators,
            self._language.locale,
        )
        if signature == self._analysis_signature:
            self._refresh_history_panel()
            return
        self._analysis_signature = signature
        technical = _optional_text(row.technical_score)
        context = self._context_text(row)
        evaluated = _datetime_text(row.evaluated_at_utc)
        technical_summary = self._language.text("watchlist.technical.summary").format(
                market=row.name,
                direction=row.signal_direction.upper(),
                decision=row.recommendation.upper(),
                technical=technical,
                context=context,
                observed=row.observed_candles,
                required=row.required_candles,
                evaluated=evaluated,
                reasons=", ".join(row.reason_codes) or "N/A",
            )
        if any(
            "gui-v2:exact-product-price-candle-fallback" in signal.provenance
            for signal in row.strategy_signals
        ):
            technical_summary = (
                f"{technical_summary}\n"
                f"{self._language.text('watchlist.technical.product_fallback')}"
            )
        if row.reference_epic != self._selected_epic:
            technical_summary += "\n" + self._language.text("watchlist.technical.reference").format(
                epic=row.reference_epic,
            )
        self.technical_summary.setText(
            technical_summary
        )
        self.technical_summary.setToolTip(self._context_tooltip(row))
        self._populate_indicator_table(row.indicators)
        self.technical_table.setRowCount(len(row.strategy_signals))
        self._current_signal_rows = row.strategy_signals
        for index, signal in enumerate(row.strategy_signals):
            values = (
                signal.strategy_id,
                signal.product_epic,
                signal.side.upper(),
                signal.data_state.upper(),
                _entry_text(signal.entry_low, signal.entry_high),
                _optional_text(signal.invalidation),
                _optional_text(signal.target),
                _datetime_text(signal.valid_until_utc),
            )
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                if signal.reason_codes:
                    item.setToolTip(", ".join(signal.reason_codes))
                self.technical_table.setItem(index, column, item)
        if row.strategy_signals:
            remembered_strategy = self._selected_strategy_by_epic.get(
                self._selected_epic or ""
            )
            default = _preferred_signal_row(row.strategy_signals)
            active = []
            if self._embedded_chart:
                now = self._now()
                active = [
                    i for i, s in enumerate(row.strategy_signals)
                    if s.generated_at_utc <= now < s.valid_until_utc
                    and s.side in ("buy", "sell") and s.data_state == DataState.READY
                ]
                order = (self._decision_signals.get(row.reference_epic), row.selected_signal_id)
                default = next(
                    (i for choice in order for i in active
                     if row.strategy_signals[i].signal_id == choice),
                    active[0] if active else default,
                )
            selected_row = next((
                i for i, s in enumerate(row.strategy_signals)
                if s.strategy_id == remembered_strategy
                and (not active or i in active)
            ), default)
            self._populate_signal_overlay_combo(row.strategy_signals, selected_row)
            self.technical_table.selectRow(selected_row)
            self._show_signal_detail(selected_row)
        else:
            self._populate_signal_overlay_combo((), -1)
            self.technical_detail.setPlainText(
                self._language.text("watchlist.technical.no_signal")
            )
            self._selected_signal = None
            self._configure_overlay_controls(None)
            self._apply_selected_signal_overlay()
        self._refresh_ai_panel(row)
        self._refresh_trade_plan(row)
        self._refresh_history_panel()

    def _populate_indicator_table(
        self,
        indicators: tuple[ScannerIndicatorVM, ...],
    ) -> None:
        self.indicator_table.setRowCount(len(indicators))
        for index, indicator in enumerate(indicators):
            name_key = f"watchlist.indicator.name.{indicator.name}"
            name = self._language.text(name_key)
            if indicator.component is not None:
                component_key = (
                    f"watchlist.indicator.component.{indicator.component}"
                )
                name = f"{name} · {self._language.text(component_key)}"
            state = self._language.text(
                f"watchlist.indicator.state.{indicator.state}"
            )
            values = (
                name,
                _optional_text(indicator.value),
                _indicator_parameters_text(indicator.parameters),
                state,
                f"{indicator.observed_points}/{indicator.required_points}",
                _indicator_source_text(indicator.provenance),
            )
            tooltip = self._language.text("watchlist.indicator.tooltip").format(
                reasons=", ".join(indicator.reason_codes) or "N/A",
                provenance="\n".join(indicator.provenance) or "N/A",
            )
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                item.setToolTip(tooltip)
                self.indicator_table.setItem(index, column, item)

    def _context_text(self, row: ScannerMarketRowVM) -> str:
        if row.context_level is None:
            return self._language.text("scanner.context.unknown")
        label = self._language.text(f"scanner.context.{row.context_level}")
        return label if row.context_score is None else f"{label} · {row.context_score}/100"

    def _context_tooltip(self, row: ScannerMarketRowVM) -> str:
        if row.context_level is None:
            return self._language.text("scanner.context.no_evidence")
        return self._language.text("scanner.context.tooltip").format(
            components="\n".join(f"• {item}" for item in row.context_components) or "N/A",
            reasons=", ".join(row.context_reason_codes) or "N/A",
            provenance=", ".join(row.context_provenance) or "N/A",
            veto=self._language.text(
                "scanner.context.veto_yes"
                if row.context_safety_veto
                else "scanner.context.veto_no"
            ),
        )

    def _refresh_ai_panel(self, row: ScannerMarketRowVM | None) -> None:
        if row is None:
            self.ai_status.setText(self._language.text("watchlist.no_market"))
            self.ai_sources.clear()
            return
        snapshot = self._macro_snapshot
        if snapshot is None or snapshot.ai_status is Availability.UNAVAILABLE:
            self.ai_status.setText(
                self._language.text("watchlist.ai.unavailable").format(
                    market=row.name,
                    epic=row.reference_epic,
                )
            )
            self.ai_sources.setText(
                self._language.text("watchlist.ai.unavailable_reasons").format(
                    reasons=(
                        ", ".join(snapshot.ai_reason_codes)
                        if snapshot is not None
                        else "AI_NOT_REQUESTED"
                    )
                )
            )
            return
        scope = snapshot.ai_scope or "N/A"
        scope_display = (
            self._language.text("watchlist.ai.scope_global")
            if scope == "GLOBAL-MARKET-CONTEXT"
            else scope
        )
        selected_epic = self._selected_epic or ""
        applies = scope in {
            "GLOBAL-MARKET-CONTEXT",
            row.reference_epic,
            selected_epic,
        }
        if not applies:
            self.ai_status.setText(
                self._language.text("watchlist.ai.scope_mismatch").format(
                    market=row.name,
                    scope=scope_display,
                )
            )
            self.ai_sources.setText(
                self._language.text("watchlist.ai.scope_mismatch_detail")
            )
            return
        generated = _datetime_text(snapshot.ai_generated_at_utc)
        valid_until = _datetime_text(snapshot.ai_valid_until_utc)
        if snapshot.ai_status is Availability.STALE:
            self.ai_status.setText(
                self._language.text("watchlist.ai.stale").format(
                    market=row.name,
                    scope=scope_display,
                    generated=generated,
                    valid_until=valid_until,
                )
            )
        else:
            self.ai_status.setText(
                self._language.text("watchlist.ai.summary").format(
                    market=row.name,
                    scope=scope_display,
                    bias=(snapshot.ai_directional_bias or "UNKNOWN").upper(),
                    risk=(snapshot.ai_event_risk or "UNKNOWN").upper(),
                    confidence=(
                        f"{snapshot.ai_confidence * 100:.1f}%"
                        if snapshot.ai_confidence is not None
                        else "N/A"
                    ),
                    generated=generated,
                    valid_until=valid_until,
                    summary=snapshot.ai_summary or "N/A",
                    flags=", ".join(snapshot.ai_risk_flags) or "N/A",
                )
            )
        sources = tuple(
            dict.fromkeys(
                f"{evidence.source} — {evidence.headline}"
                for evidence in snapshot.ai_evidence_rows
            )
        )
        self.ai_sources.setText(
            self._language.text("watchlist.ai.sources").format(
                count=len(sources),
                sources="\n".join(f"• {source}" for source in sources) or "N/A",
            )
        )

    def _show_signal_detail(self, row: int) -> None:
        if row < 0 or row >= len(self._current_signal_rows):
            self.technical_detail.clear()
            self._selected_signal = None
            self._configure_overlay_controls(None)
            self._apply_selected_signal_overlay()
            return
        signal = self._current_signal_rows[row]
        self._selected_signal = signal
        if self._selected_epic is not None and not self._embedded_chart:
            self._selected_strategy_by_epic[self._selected_epic] = signal.strategy_id
        if self.signal_overlay_combo.currentIndex() != row:
            self.signal_overlay_combo.blockSignals(True)
            self.signal_overlay_combo.setCurrentIndex(row)
            self.signal_overlay_combo.blockSignals(False)
        features = "\n".join(
            f"  • {name}: {_optional_text(value)}" for name, value in signal.features
        )
        if not features:
            features = "  • N/A"
        self.technical_detail.setPlainText(
            self._language.text("watchlist.technical.detail").format(
                signal_id=signal.signal_id,
                confidence=_optional_text(signal.confidence),
                quality=_optional_text(signal.data_quality),
                generated=_datetime_text(signal.generated_at_utc),
                valid_until=_datetime_text(signal.valid_until_utc),
                reasons=", ".join(signal.reason_codes) or "N/A",
                provenance=" · ".join(signal.provenance) or "N/A",
                features=features,
            )
        )
        self._configure_overlay_controls(signal)
        if signal == self._current_scanner_candidate():
            self.technical_detail.appendPlainText(
                self._language.text("watchlist.scanner_proposal.hint")
            )
        self._apply_selected_signal_overlay()

    def _populate_signal_overlay_combo(
        self,
        signals: tuple[ScannerSignalVM, ...],
        selected_row: int,
    ) -> None:
        if self._embedded_chart:
            if self.signal_overlay_combo.view().isVisible():
                return
            now = self._now()
            fr = self._language.locale == "fr_FR"
            row = self._row_for_epic(self._selected_epic or "")
            choices = [(s.signal_id, signal_caption(s, now, fr)) for s in signals]
            if not any(s.side in ("buy", "sell") for s in signals):
                label = no_signal(row, fr)
                choices = [(s.signal_id, label) for s in signals] or [("", label)]
            _sync_chart_choices(
                self.signal_overlay_combo, choices, max(0, selected_row),
                any(s.side in ("buy", "sell") for s in signals),
            )
            self._expiry_timer.stop()
            expiry = min((
                instant for s in signals
                for instant in (next_m1_close(s), s.valid_until_utc)
                if instant is not None and instant > now
            ), default=None)
            if expiry:
                delay = ceil((expiry - now).total_seconds() * 1000)
                self._expiry_timer.start(min(2_000_000_000, delay))
            return
        choices = [
            (
                signal.signal_id,
                self._language.text("watchlist.overlay.signal_option").format(
                    strategy=signal.strategy_id,
                    direction=signal.side.upper(),
                    state=self._language.text(
                        "watchlist.overlay.data_ready"
                        if signal.data_state == DataState.READY
                        else f"watchlist.indicator.state.{signal.data_state}"
                    ),
                ),
            )
            for signal in signals
        ]
        _sync_chart_choices(self.signal_overlay_combo, choices, selected_row, bool(signals))

    def _apply_selected_signal_overlay(self) -> None:
        epic = self._selected_epic
        if epic is None:
            self.indicator_snapshot_label.clear()
            self.chart.set_analysis_overlays((), (), None)
            return
        signal = self._compatible_chart_signal(self._selected_signal)
        if self._embedded_chart:
            self._draw_workspace_chart(epic, signal)
            return
        candle_input, ema_curves, indicator_panels = self._chart_indicators(epic, signal)
        selected_panel_key = str(self.indicator_panel_combo.currentData() or "none")
        if signal is not None:
            summary = _indicator_snapshot_text(signal, self._language)
            levels = _signal_overlay_levels(
                signal,
                self._language,
                include_entry=self.entry_overlay_check.isChecked(),
                include_invalidation=self.invalidation_overlay_check.isChecked(),
                include_target=self.target_overlay_check.isChecked(),
                include_structure=self.structure_overlay_check.isChecked(),
            )
        else:
            values = [
                f"{series.label} {series.points[-1][1]:.2f}"
                for series in ema_curves
            ]
            values.extend(
                f"{panel.label} {panel.series[0].points[-1][1]:.2f}"
                for panel in indicator_panels.values()
            )
            summary = self._language.text("watchlist.indicators.graph_current").format(
                epic=epic, basis=candle_input.price_basis.upper(), timeframe=candle_input.timeframe,
                count=len(candle_input.candles),
            )
            message = " · ".join(values) or self._language.text(
                "watchlist.indicators.graph_warming"
            )
            summary = f"{summary} · {message}"
            if self._selected_signal is not None:
                summary += " · " + self._language.text("watchlist.overlay.other_scope")
            levels = ()
        self.indicator_snapshot_label.setText(summary)
        self.chart.set_analysis_overlays(
            levels,
            ema_curves if self.ema_overlay_check.isChecked() else (),
            indicator_panels.get(selected_panel_key),
            source_label=signal.signal_id if levels and signal is not None else "",
        )

    def _compatible_chart_signal(self, signal: ScannerSignalVM | None) -> ScannerSignalVM | None:
        epic = self._selected_epic
        if signal is None or epic is None or signal.product_epic != epic:
            return None
        if self._scanner_generation is not None and (
            self._snapshot is None or self._snapshot.generation_id != self._scanner_generation
        ):
            return None
        if self._embedded_chart:
            row = self._row_for_epic(epic)
            scope = (
                _timeframe_for_seconds(self.chart.current_interval_seconds()),
                self.chart.current_price_basis().value.upper(),
            )
            if (
                row is None or signal not in row.strategy_signals or signal_scope(signal) != scope
                or signal.data_state != DataState.READY or signal.side not in ("buy", "sell")
                or not signal.generated_at_utc <= self._now() < signal.valid_until_utc
            ):
                return None
            return signal
        reference = resolve_ig_display_reference(
            epic, tuple(self._product_market_bindings.values()),
        )
        if reference is None or reference.reference_epic != epic:
            return None
        timeframe = _timeframe_for_seconds(self.chart.current_interval_seconds())
        basis = self.chart.current_price_basis().value
        if (
            f"timeframe:{timeframe}" not in signal.provenance
            or f"price_basis:{basis}" not in signal.provenance
        ):
            return None
        return signal

    def _expire_chart_signal(self) -> None:
        self._analysis_signature = None
        self._refresh_analysis_panels()

    def _switch_chart_scope(self) -> None:
        signal = self._selected_signal
        viewport = None
        if self._return_scope is not None:
            (seconds, basis, viewport), self._return_scope = self._return_scope, None
        elif (signal is not None and signal_scope(signal) == ("M1", "BID")
              and signal.generated_at_utc <= self._now() < signal.valid_until_utc):
            self._return_scope = (
                self.chart.current_interval_seconds(), self.chart.current_price_basis(),
                self.chart.viewport_anchor(),
            )
            seconds, basis = 60, ChartPriceBasis.BID
        else:
            return
        self._scope_switching = True
        try:
            self.chart.resolution_combo.setCurrentIndex(
                self.chart.resolution_combo.findData(seconds)
            )
            self.chart.price_basis_combo.setCurrentIndex(
                self.chart.price_basis_combo.findData(basis)
            )
        finally:
            self._scope_switching = False
        self.chart.restore_viewport(viewport)

    def _draw_workspace_chart(self, epic: str, compatible: ScannerSignalVM | None) -> None:
        if getattr(self, "decision_v2", False):
            compatible = None
        data, curves, panels = self._chart_indicators(epic, None)
        fr = self._language.locale == "fr_FR"
        count = len(data.candles)
        self.studies.render(count, compatible, fr)
        preferences = self.studies.preferences()
        levels = ()
        if "levels" in preferences:
            if not self._level_cache or self._level_cache[:2] != (data, fr):
                self._level_cache = data, fr, chart_levels(data, fr)
            levels = self._level_cache[2]
        source = ""
        if compatible is not None:
            projected = _signal_overlay_levels(
                compatible, self._language,
                include_entry="entry" in preferences,
                include_invalidation="invalidation" in preferences,
                include_target="target" in preferences,
                include_structure=False,
            )
            stop = signal_stop(compatible)
            if stop is not None and "stop" in preferences:
                projected += (ChartOverlayLevel("Stop", float(stop), "#ff7979", .35),)
            if projected:
                levels += projected
                source = compatible.signal_id
        thesis = getattr(self, "_session_levels", {}).get(epic)
        if thesis and hasattr(thesis, "steps"):
            base = data.price_basis.upper()
            exits, entry = ("BID", "ASK") if thesis.direction == "BUY" else ("ASK", "BID")
            options = getattr(self, "session_layers", (True,) * 5)
            first, inv = thesis.steps[0], thesis.invalidation
            values = [
                (0, first.side, "Seuil", first.threshold, "#ffcb62", .18),
                (0, first.side, "Zone", first.upper, "#ffcb62", .22),
                (0, entry, "Entrée", thesis.entry, "#80bfff", .31),
                (1, inv.side, "Invalidation", inv.threshold, "#ff977c", .46),
                (2, exits, "Stop", thesis.stop, "#ff7979", .30),
                (3, exits, "Limite", thesis.target, "#66dda9", .62),
            ]
            levels += tuple(
                ChartOverlayLevel(label + " · " + base, float(price), color, pos)
                for i, side, label, price, color, pos in values
                if options[i] and side == base and price and price > 0
            )
            source = ("Plan " + thesis.revision[:8] if base in (entry, exits)
                      else "Niveaux du plan disponibles sur Bid et Ask")
        elif thesis and data.price_basis.upper() == thesis.basis:
            # The cap and the exits may be on the opposite side of the book.
            lines = [("Seuil", thesis.trigger, "#ffcb62", .18),
                     ("Invalidation", thesis.invalidation, "#ff977c", .46)]
            if (thesis.side == "BUY") == (thesis.basis == "BID"):
                lines += [("Stop", thesis.stop, "#ff7979", .3),
                          ("Limite", thesis.target, "#66dda9", .62)]
            else:
                lines += [("Entrée", thesis.cap, "#80bfff", .31)]
            levels += tuple(ChartOverlayLevel("Séance · " + label, float(price), color, pos)
                            for label, price, color, pos in lines)
            source = " · ".join(filter(None, (source, "Séance " + thesis.version[:8])))
        series = tuple(s for s in curves if s.label.lower().replace(" ", "") in preferences)
        selected = tuple(p for key, p in panels.items() if key in preferences)
        self.chart.set_analysis_overlays(
            levels, series, selected[0] if selected else None, extra_panels=selected[1:],
            source_label=source,
        )
        chart = "Graphique" if fr else "Chart"
        scope = f"{data.timeframe}/{data.price_basis.upper()}"
        parts = [f"{chart} {scope} · {closed_count(count, fr)}"]
        parts.extend(f"{s.label} {s.points[-1][1]:.2f}" for s in series)
        parts.extend(f"{p.label} {p.series[0].points[-1][1]:.2f}" for p in selected)
        if fr:
            parts = [part.replace(".", ",") for part in parts]
        signal = self._selected_signal
        if signal is not None:
            row = self._row_for_epic(epic)
            if row is not None and signal in row.strategy_signals:
                parts.insert(0, scanner_history_caption(row, signal, fr))
        button = ""
        if self._return_scope:
            button = "Retour au graphique précédent" if fr else "Back to previous chart"
        if (signal is not None and compatible is None and signal.side in ("buy", "sell")
                and signal.data_state == DataState.READY
                and signal.generated_at_utc <= self._now() < signal.valid_until_utc):
            unit, basis = signal_scope(signal)
            parts.insert(0, "Niveaux masqués" if fr else "Levels hidden")
            if not button and (unit, basis) == ("M1", "BID"):
                button = ("Voir le signal en 1 min · Vente (BID)" if fr else
                          "View signal on 1 min · Bid")
        self.signal_basis.setText(button)
        self.signal_basis.setVisible(bool(button))
        self.indicator_snapshot_label.setText(" · ".join(parts))

    def _chart_indicators(
        self, epic: str, signal: ScannerSignalVM | None,
    ) -> tuple[IndicatorInput, tuple[ChartOverlaySeries, ...], dict[str, ChartIndicatorPanel]]:
        if self._embedded_chart:
            signal = None  # Studies reflect the displayed prices, regardless of strategy.
        updates = tuple(self._chart_updates.get(epic, ()))
        timeframe = self.chart.current_interval_seconds()
        basis = self.chart.current_price_basis()
        scope = epic, timeframe, basis, signal, self._language.locale
        # Exclude mutable values in the open interval from the indicator cache key.
        # A late update in a closed interval still invalidates the minute series.
        fingerprint = updates
        if self._embedded_chart and updates and updates[-1].timestamp_ms is not None:
            duration = timeframe * 1000
            start = updates[-1].timestamp_ms // duration * duration
            end = bisect_left(updates, start, key=lambda bar: bar.timestamp_ms)
            open_bar = any(
                chart_update_ohlc(bar, price_basis=basis) is not None for bar in updates[end:]
            )
            fingerprint = updates[:end], start, open_bar
        key = (*scope, fingerprint)
        cached = self._chart_indicators_cache
        if cached is not None and cached[0] == key:
            return cached[1], cached[2], cached[3]
        indicator_input = _closed_indicator_input_from_updates(
            epic=epic, updates=updates, interval_seconds=timeframe, price_basis=basis,
        )
        if cached is not None and cached[0][:-1] == scope and cached[1] == indicator_input:
            ema_curves, panels = cached[2], cached[3]
        else:
            ema_curves = self._ema_overlay_series(signal, indicator_input)
            panels = self._indicator_panels(signal, indicator_input)
        self._chart_indicators_cache = key, indicator_input, ema_curves, panels
        return indicator_input, ema_curves, panels

    def _ema_overlay_series(
        self,
        signal: ScannerSignalVM | None,
        indicator_input: IndicatorInput,
    ) -> tuple[ChartOverlaySeries, ...]:
        if signal is None:
            trend = _CHART_PROFILE.trend_follow
            periods = (trend.fast_ema_period, trend.slow_ema_period)
        else:
            features = dict(signal.features)
            if not any(
                name in features for name in ("fast_ema", "slow_ema", "ema_fast", "ema_slow")
            ):
                return ()
            periods = _ema_periods_from_signal(signal)
            if periods is None:
                return ()
        if self._embedded_chart:
            return tuple(
                _chart_series_from_indicator(f"EMA {period}", curve.points, color)
                for period, color in zip((9, 21), ("#20b8cd", "#998dfc"), strict=True)
                if (curve := ema_series(indicator_input, period)).state == DataState.READY
            )
        fast = ema_series(indicator_input, periods[0])
        slow = ema_series(indicator_input, periods[1])
        if fast.state is not DataState.READY or slow.state is not DataState.READY:
            return ()
        fast_label = self._language.text("chart.overlay.fast_ema")
        slow_label = self._language.text("chart.overlay.slow_ema")
        if signal is None:
            fast_label, slow_label = f"EMA {periods[0]}", f"EMA {periods[1]}"
        return (
            _chart_series_from_indicator(
                fast_label,
                fast.points,
                "#20b8cd",
            ),
            _chart_series_from_indicator(
                slow_label,
                slow.points,
                "#7a6ff0",
            ),
        )

    def _rsi_indicator_panel(
        self,
        signal: ScannerSignalVM | None,
        indicator_input: IndicatorInput,
    ) -> ChartIndicatorPanel | None:
        period = _CHART_PROFILE.pullback.rsi_period
        if signal is not None:
            period = _positive_config_period(signal, "rsi_period")
            if "rsi" not in dict(signal.features):
                return None
        if period is None:
            return None
        result = rsi_series(indicator_input, period)
        if result.state is not DataState.READY:
            return None
        return ChartIndicatorPanel(
            label=f"RSI {period}",
            series=(
                _chart_series_from_indicator(
                    f"RSI {period}",
                    result.points,
                    "#d7a93b",
                ),
            ),
            minimum=0.0,
            maximum=100.0,
            reference_levels=(
                (30.0, self._language.text("chart.panel.rsi.oversold"), "#2ca56c"),
                (50.0, "50", "#526784"),
                (70.0, self._language.text("chart.panel.rsi.overbought"), "#d75a5a"),
            ),
        )

    def _atr_indicator_panel(
        self,
        signal: ScannerSignalVM | None,
        indicator_input: IndicatorInput,
    ) -> ChartIndicatorPanel | None:
        period = _CHART_PROFILE.trend_follow.atr_period
        if signal is not None:
            period = _positive_config_period(signal, "atr_period")
            if "atr" not in dict(signal.features):
                return None
        if period is None:
            return None
        result = atr_series(indicator_input, period)
        if result.state is not DataState.READY:
            return None
        maximum = max(float(point.value) for point in result.points)
        maximum = max(maximum * 1.15, 1e-9)
        return ChartIndicatorPanel(
            label=f"ATR {period}",
            series=(
                _chart_series_from_indicator(
                    f"ATR {period}",
                    result.points,
                    "#20b8cd",
                ),
            ),
            minimum=0.0,
            maximum=maximum,
        )

    def _macd_indicator_panel(
        self,
        signal: ScannerSignalVM | None,
        indicator_input: IndicatorInput,
    ) -> ChartIndicatorPanel | None:
        periods = (12, 26, 9) if signal is None else (
            _macd_periods_from_signal(signal)
            if any(name.startswith("macd") for name, _ in signal.features) else None
        )
        if periods is None:
            return None
        result = macd_series(
            indicator_input,
            fast_period=periods[0],
            slow_period=periods[1],
            signal_period=periods[2],
        )
        if result.state is not DataState.READY:
            return None
        components = {series.name: series for series in result.series}
        if set(components) != {"line", "signal", "histogram"}:
            return None
        values = tuple(
            float(point.value)
            for series in result.series
            for point in series.points
        )
        amplitude = max((abs(value) for value in values), default=0.0)
        amplitude = max(amplitude * 1.15, 1e-9)
        return ChartIndicatorPanel(
            label=f"MACD {periods[0]}/{periods[1]}/{periods[2]}",
            series=(
                _chart_series_from_indicator(
                    self._language.text("chart.panel.macd.line"),
                    components["line"].points,
                    "#20b8cd",
                ),
                _chart_series_from_indicator(
                    self._language.text("chart.panel.macd.signal"),
                    components["signal"].points,
                    "#d7a93b",
                ),
                _chart_series_from_indicator(
                    self._language.text("chart.panel.macd.histogram"),
                    components["histogram"].points,
                    "#7a6ff0",
                ),
            ),
            minimum=-amplitude,
            maximum=amplitude,
            reference_levels=((0.0, "0", "#526784"),),
        )

    def _indicator_panels(
        self,
        signal: ScannerSignalVM | None,
        indicator_input: IndicatorInput,
    ) -> dict[str, ChartIndicatorPanel]:
        candidates = (
            ("rsi", self._rsi_indicator_panel(signal, indicator_input)),
            ("atr", self._atr_indicator_panel(signal, indicator_input)),
            ("macd", self._macd_indicator_panel(signal, indicator_input)),
        )
        return {
            key: panel
            for key, panel in candidates
            if panel is not None
        }

    @QtCore.pyqtSlot()
    def _refresh_closed_indicator_selector(self) -> None:
        self._configure_indicator_panel_selector(self._selected_signal)
        self._apply_selected_signal_overlay()

    def _retranslate_indicator_panel_combo(self) -> None:
        if self._embedded_chart:
            return
        preferred = str(self.indicator_panel_combo.currentData() or "none")
        self._configure_indicator_panel_selector(self._selected_signal, preferred=preferred)

    def _configure_indicator_panel_selector(
        self,
        signal: ScannerSignalVM | None,
        *,
        preferred: str | None = None,
    ) -> None:
        # Do not disturb the row under the pointer or the keyboard highlight.
        # The chart still computes and displays the most recent indicator data.
        if self.indicator_panel_combo.view().isVisible():
            return
        signal = self._compatible_chart_signal(signal)
        epic = self._selected_epic
        panels = self._chart_indicators(epic, signal)[2] if epic is not None else {}
        remembered = (
            self._indicator_panel_by_signal_key.get((epic, signal.strategy_id if signal else ""))
            if epic is not None
            else None
        )
        available_keys = tuple(panels)
        if preferred is not None:
            current = preferred
        elif remembered is not None:
            current = remembered
        else:
            displayed = str(self.indicator_panel_combo.currentData() or "none")
            current = (
                displayed
                if displayed != "none" and displayed in panels
                else next(
                    (key for key in ("rsi", "atr", "macd") if key in panels),
                    "none",
                )
            )
        # ``none`` is always a valid explicit user choice even though it is not an
        # indicator panel key.  Treating it as unavailable made every projection
        # refresh silently select the first computed panel again.
        if current != "none" and current not in available_keys:
            current = next(
                (key for key in ("rsi", "atr", "macd") if key in panels),
                "none",
            )
        options = [("none", self._language.text("watchlist.panel.none"))]
        for key in available_keys:
            options.append((key, panels[key].label))
        selected = next(i for i, (key, _) in enumerate(options) if key == current)
        _sync_chart_choices(self.indicator_panel_combo, options, selected, bool(panels))

    def _configure_overlay_controls(self, signal: ScannerSignalVM | None) -> None:
        if self._embedded_chart:
            return
        signal = self._compatible_chart_signal(signal)
        epic = self._selected_epic
        features = {} if signal is None else dict(signal.features)
        _, ema_curves, indicator_panels = (
            self._chart_indicators(epic, signal) if epic is not None else (None, (), {})
        )
        availability = (
            (
                self.entry_overlay_check,
                signal is not None
                and (signal.entry_low is not None or signal.entry_high is not None),
            ),
            (
                self.invalidation_overlay_check,
                signal is not None and signal.invalidation is not None,
            ),
            (
                self.target_overlay_check,
                signal is not None and signal.target is not None,
            ),
            (
                self.ema_overlay_check,
                bool(ema_curves),
            ),
            (
                self.structure_overlay_check,
                "support" in features or "resistance" in features,
            ),
        )
        availability_signature = (
            epic,
            None if signal is None else signal.signal_id,
            *(available for _checkbox, available in availability),
            *indicator_panels,
        )
        selection_changed = availability_signature != self._overlay_availability_signature
        self._overlay_availability_signature = availability_signature
        for checkbox, available in availability:
            checkbox.blockSignals(True)
            checkbox.setEnabled(available)
            if selection_changed or not available:
                checkbox.setChecked(available)
            checkbox.blockSignals(False)
        self._configure_indicator_panel_selector(signal)

    def _refresh_trade_plan(self, row: ScannerMarketRowVM | None) -> None:
        if row is None:
            text = self._language.text("watchlist.no_market")
            self.long_plan_text.setText(text)
            self.short_plan_text.setText(text)
            self.no_trade_text.setText(text)
            return
        long_signals = tuple(signal for signal in row.strategy_signals if signal.side == "buy")
        short_signals = tuple(signal for signal in row.strategy_signals if signal.side == "sell")
        flat_signals = tuple(signal for signal in row.strategy_signals if signal.side == "flat")
        self.long_plan_text.setText(self._scenario_text(long_signals, "LONG"))
        self.short_plan_text.setText(self._scenario_text(short_signals, "SHORT"))
        blockers = tuple(
            dict.fromkeys(
                (
                    *row.reason_codes,
                    *(
                        reason
                        for signal in flat_signals
                        for reason in signal.reason_codes
                    ),
                )
            )
        )
        self.no_trade_text.setText(
            self._language.text("watchlist.plan.blockers").format(
                decision=row.recommendation.upper(),
                blockers=", ".join(blockers) or "N/A",
            )
        )

    def _scenario_text(
        self,
        signals: tuple[ScannerSignalVM, ...],
        direction: str,
    ) -> str:
        ready = tuple(signal for signal in signals if signal.data_state == "ready")
        if not ready:
            return self._language.text("watchlist.plan.unavailable").format(
                direction=direction
            )
        signal = max(
            ready,
            key=lambda item: (
                item.confidence if item.confidence is not None else -1,
                item.data_quality if item.data_quality is not None else -1,
            ),
        )
        return self._language.text("watchlist.plan.scenario").format(
            direction=direction,
            strategy=signal.strategy_id,
            product=signal.product_epic,
            entry=_entry_text(signal.entry_low, signal.entry_high),
            invalidation=_optional_text(signal.invalidation),
            target=_optional_text(signal.target),
            validity=_datetime_text(signal.valid_until_utc),
        )

    def _refresh_history_panel(self) -> None:
        epic = self._selected_epic
        updates = () if epic is None else tuple(self._chart_updates.get(epic, ()))
        if epic is None:
            self.history_summary.setText(self._language.text("watchlist.no_market"))
            return
        timestamps = tuple(
            update.timestamp_ms for update in updates if update.timestamp_ms is not None
        )
        first = _timestamp_text(min(timestamps)) if timestamps else "N/A"
        last = _timestamp_text(max(timestamps)) if timestamps else "N/A"
        self.history_summary.setText(
            self._language.text("watchlist.history.session_only").format(
                epic=epic,
                candles=len({timestamp for timestamp in timestamps}),
                first=first,
                last=last,
            )
        )

    def show_paper_submission_result(self, record: object) -> None:
        if (
            isinstance(record, PaperOrderRecord)
            and record.submission.scanner_strategy_id is not None
        ):
            epic = record.submission.ticket.intent.product_id
            if (ticket := self._scanner_tickets.get(epic)) is not None:
                ticket.preparation.show_submission_result(record)
                self._remove_scanner_ticket(epic)
            return
        self.paper_ticket_preparation.show_submission_result(record)

    def show_paper_submission_cancelled(self) -> None:
        self.paper_ticket_preparation.show_submission_cancelled()


def _change_text(row: ScannerMarketRowVM) -> str:
    if row.percent_change is None:
        return "N/A"
    prefix = "+" if row.percent_change >= 0 else ""
    return f"{prefix}{row.percent_change}%"


def _product_list_text(product: ProductRowVM) -> str:
    if product.percent_change is None:
        change = "N/A"
    else:
        prefix = "+" if product.percent_change >= 0 else ""
        change = f"{prefix}{product.percent_change}%"
    return f"{product.name}  {change}"


def _quote_from_product_row(product: ProductRowVM) -> Quote:
    observed = product.provenance.observed_at_utc
    timestamp_ms = None if observed is None else int(observed.timestamp() * 1000)
    return Quote(
        epic=product.epic,
        bid=float(product.bid) if product.bid is not None else None,
        offer=float(product.offer) if product.offer is not None else None,
        net_change=(
            float(product.net_change) if product.net_change is not None else None
        ),
        percent_change=(
            float(product.percent_change)
            if product.percent_change is not None
            else None
        ),
        market_state=product.status,
        timestamp_ms=timestamp_ms,
    )


def _tradable_product_from_row(product: ProductRowVM) -> TradableProduct:
    return TradableProduct(
        epic=product.epic,
        name=product.name,
        product_type=ProductType(product.product_type),
        direction=ProductDirection(product.direction),
        asset_class=AssetClass(product.asset_class),
        currency=product.currency,
        status=product.status,
        min_size=float(product.min_size) if product.min_size is not None else None,
        max_size=float(product.max_size) if product.max_size is not None else None,
        lot_size=float(product.lot_size) if product.lot_size is not None else None,
        ko_level=float(product.ko_level) if product.ko_level is not None else None,
        strike=float(product.strike) if product.strike is not None else None,
        bid=float(product.bid) if product.bid is not None else None,
        offer=float(product.offer) if product.offer is not None else None,
        net_change=float(product.net_change) if product.net_change is not None else None,
        percent_change=(
            float(product.percent_change)
            if product.percent_change is not None
            else None
        ),
    )


def _optional_text(value: object) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, Decimal):
        rounded = value.quantize(Decimal("0.0001"))
        return format(rounded, "f").rstrip("0").rstrip(".") or "0"
    return str(value)


def _entry_text(low: object, high: object) -> str:
    if low is None or high is None:
        return "N/A"
    return f"{_optional_text(low)} – {_optional_text(high)}"


def _datetime_text(value: datetime | None) -> str:
    if value is None:
        return "N/A"
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def _timestamp_text(value: int) -> str:
    return datetime.fromtimestamp(value / 1000.0, tz=UTC).astimezone().strftime(
        "%Y-%m-%d %H:%M:%S %Z"
    )


def _indicator_parameters_text(parameters: tuple[str, ...]) -> str:
    if not parameters:
        return "—"
    return " · ".join(
        parameter.replace("_period:", "=").replace("period:", "P=")
        for parameter in parameters
    )


def _indicator_source_text(provenance: tuple[str, ...]) -> str:
    parts = []
    for prefix, label in (
        ("instrument:", ""),
        ("timeframe:", ""),
        ("price_basis:", ""),
        ("source:", ""),
    ):
        value = next(
            (item.removeprefix(prefix) for item in provenance if item.startswith(prefix)),
            None,
        )
        if value:
            parts.append(f"{label}{value}")
    return " · ".join(parts) or "N/A"


def _preferred_signal_row(signals: tuple[ScannerSignalVM, ...]) -> int:
    """Choose the most useful initial chart signal without changing its decision."""

    if not signals:
        return -1
    actionable = tuple(
        (index, signal)
        for index, signal in enumerate(signals)
        if signal.data_state == "ready" and signal.side in {"buy", "sell"}
    )
    ready = tuple(
        (index, signal)
        for index, signal in enumerate(signals)
        if signal.data_state == "ready"
    )
    candidates = actionable or ready or tuple(enumerate(signals))
    return max(
        candidates,
        key=lambda item: (
            item[1].confidence if item[1].confidence is not None else Decimal("-1"),
            item[1].data_quality if item[1].data_quality is not None else Decimal("-1"),
            -item[0],
        ),
    )[0]


def _indicator_snapshot_text(
    signal: ScannerSignalVM,
    language: LanguageManager,
) -> str:
    features = dict(signal.features)
    provenance_config = _provenance_config(signal.provenance)
    values: list[str] = []
    indicator_specs = (
        ("atr", "watchlist.indicators.atr", "atr_period"),
        ("rsi", "watchlist.indicators.rsi", "rsi_period"),
        ("fast_ema", "watchlist.indicators.fast_ema", "fast_ema_period"),
        ("slow_ema", "watchlist.indicators.slow_ema", "slow_ema_period"),
        ("support", "watchlist.indicators.support", "level_lookback"),
        ("resistance", "watchlist.indicators.resistance", "level_lookback"),
    )
    aliases = {"fast_ema": "ema_fast", "slow_ema": "ema_slow"}
    for feature_name, label_key, period_key in indicator_specs:
        value = features.get(feature_name, features.get(aliases.get(feature_name, "")))
        if value is None:
            continue
        period = provenance_config.get(period_key)
        label = language.text(label_key)
        if period:
            label = f"{label} {period}"
        values.append(f"{label} : {_optional_text(value)}")
    if not values:
        values.append(language.text("watchlist.indicators.none_for_signal"))
    return language.text("watchlist.indicators.snapshot_detailed").format(
        strategy=signal.strategy_id,
        values=" · ".join(values),
    )


def _provenance_config(provenance: tuple[str, ...]) -> dict[str, str]:
    config: dict[str, str] = {}
    for item in provenance:
        if not item.startswith("config:") or "=" not in item:
            continue
        key, value = item.removeprefix("config:").split("=", 1)
        config[key] = value
    return config


def _signal_overlay_levels(
    signal: ScannerSignalVM,
    language: LanguageManager,
    *,
    include_entry: bool,
    include_invalidation: bool,
    include_target: bool,
    include_structure: bool,
) -> tuple[ChartOverlayLevel, ...]:
    features = dict(signal.features)
    candidates = (
        (include_entry, "chart.overlay.entry_min", signal.entry_low, "#d7a93b", 0.62),
        (include_entry, "chart.overlay.entry_max", signal.entry_high, "#d7a93b", 0.70),
        (
            include_invalidation,
            "chart.overlay.invalidation",
            signal.invalidation,
            "#ff7179",
            0.78,
        ),
        (include_target, "chart.overlay.target", signal.target, "#34cd86", 0.86),
        (
            include_structure,
            "chart.overlay.support",
            features.get("support"),
            "#2ca56c",
            0.86,
        ),
        (
            include_structure,
            "chart.overlay.resistance",
            features.get("resistance"),
            "#d75a5a",
            0.94,
        ),
    )
    return tuple(
        ChartOverlayLevel(
            label=language.text(label_key),
            value=float(value),
            color=color,
            label_position=label_position,
        )
        for include, label_key, value, color, label_position in candidates
        if include and isinstance(value, Decimal)
    )


def _ema_periods_from_signal(signal: ScannerSignalVM) -> tuple[int, int] | None:
    config = _provenance_config(signal.provenance)
    try:
        fast = int(config["fast_ema_period"])
        slow = int(config["slow_ema_period"])
    except (KeyError, TypeError, ValueError):
        return None
    if fast <= 0 or slow <= fast:
        return None
    return fast, slow


def _positive_config_period(
    signal: ScannerSignalVM,
    config_key: str,
) -> int | None:
    try:
        period = int(_provenance_config(signal.provenance)[config_key])
    except (KeyError, TypeError, ValueError):
        return None
    return period if period > 0 else None


def _macd_periods_from_signal(
    signal: ScannerSignalVM,
) -> tuple[int, int, int] | None:
    config = _provenance_config(signal.provenance)
    try:
        fast = int(config["macd_fast_period"])
        slow = int(config["macd_slow_period"])
        signal_period = int(config["macd_signal_period"])
    except (KeyError, TypeError, ValueError):
        return None
    if fast <= 0 or slow <= fast or signal_period <= 0:
        return None
    return fast, slow, signal_period


def _closed_indicator_input_from_updates(
    *,
    epic: str,
    updates: tuple[ChartCandleUpdate, ...],
    interval_seconds: int,
    price_basis: ChartPriceBasis,
) -> IndicatorInput:
    """Project only the continuous, closed chart suffix used for GUI indicators."""

    buckets: dict[
        int,
        tuple[Decimal, Decimal, Decimal, Decimal, Decimal | None],
    ] = {}
    covered_parts: dict[int, set[tuple[int, int]]] = {}
    interval_ms = interval_seconds * 1000
    for update in sorted(
        (item for item in updates if item.timestamp_ms is not None),
        key=lambda item: int(item.timestamp_ms or 0),
    ):
        duration = chart_interval_seconds(update.interval)
        if (
            update.epic != epic or duration is None or interval_seconds % duration
            or update.timestamp_ms is None or update.timestamp_ms % (duration * 1000)
        ):
            continue
        ohlc = chart_update_ohlc(update, price_basis=price_basis)
        if ohlc is None:
            continue
        bucket_ms = (update.timestamp_ms // interval_ms) * interval_ms
        covered_parts.setdefault(bucket_ms, set()).add(
            (update.timestamp_ms - bucket_ms, duration * 1000)
        )
        open_price, high_price, low_price, close_price = (
            Decimal(str(value)) for value in ohlc
        )
        volume = Decimal(str(update.volume)) if update.volume is not None else None
        existing = buckets.get(bucket_ms)
        if existing is None:
            buckets[bucket_ms] = (
                open_price,
                high_price,
                low_price,
                close_price,
                volume,
            )
            continue
        buckets[bucket_ms] = (
            existing[0],
            max(existing[1], high_price),
            min(existing[2], low_price),
            close_price,
            volume if volume is not None else existing[4],
        )
    ordered = sorted(buckets.items())
    closed = []
    expected_timestamp = ordered[-1][0] - interval_ms if ordered else None
    for timestamp, values in reversed(ordered[:-1]):
        if timestamp != expected_timestamp:
            break
        covered = 0
        for offset, duration_ms in sorted(covered_parts[timestamp]):
            if offset != covered:
                break
            covered += duration_ms
        if covered != interval_ms:
            break
        closed.append((timestamp, values))
        expected_timestamp -= interval_ms
    candles = tuple(
        AnalysisCandle(
            timestamp_utc=datetime.fromtimestamp(timestamp_ms / 1000.0, tz=UTC),
            open=values[0],
            high=values[1],
            low=values[2],
            close=values[3],
            volume=values[4],
            closed=True,
        )
        for timestamp_ms, values in reversed(closed)
    )
    return IndicatorInput(
        instrument_id=epic,
        timeframe=_timeframe_for_seconds(interval_seconds),
        source="chart:watchlist-session:trailing-candle-excluded:continuous-suffix-only",
        price_basis=price_basis.value,
        candles=candles,
    )


def _chart_series_from_indicator(
    label: str,
    points: tuple[IndicatorSeriesPoint, ...],
    color: str,
) -> ChartOverlaySeries:
    return ChartOverlaySeries(
        label=label,
        points=tuple(
            (
                int(point.timestamp_utc.timestamp() * 1000),
                float(point.value),
            )
            for point in points
        ),
        color=color,
    )


def _timeframe_for_seconds(interval_seconds: int) -> str:
    if interval_seconds % 3600 == 0:
        return f"H{interval_seconds // 3600}"
    if interval_seconds % 60 == 0:
        return f"M{interval_seconds // 60}"
    return f"S{interval_seconds}"
