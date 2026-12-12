"""Separate local Paper positions from supervised IG DEMO operations."""

from __future__ import annotations

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.dashboard import DashboardVM
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoConfirmation,
    ManualDemoController,
    ManualDemoSubmissionStatus,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.models.position_table_model import PositionTableModel
from trading_ig_assistant.ui.pages.manual_demo_history_panel import ManualDemoHistoryPanel
from trading_ig_assistant.ui.pages.manual_demo_panel import ManualDemoPanel
from trading_ig_assistant.ui.pages.manual_demo_positions_panel import ManualDemoPositionsPanel
from trading_ig_assistant.ui.pages.manual_demo_working_orders_panel import (
    ManualDemoWorkingOrdersPanel,
)
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY


class PositionsPage(QtWidgets.QWidget):
    paper_save_requested = QtCore.pyqtSignal()
    paper_restore_requested = QtCore.pyqtSignal()
    paper_stop_requested = QtCore.pyqtSignal(str, str)
    paper_close_requested = QtCore.pyqtSignal(str)

    def __init__(
        self, language: LanguageManager, manual_demo: ManualDemoController | None = None
    ) -> None:
        super().__init__()
        self._language = language
        self._manual_environment = IGEnvironment.DEMO
        self._snapshot: DashboardVM | None = None
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        self.title = QtWidgets.QLabel()
        font = self.title.font()
        font.setPointSize(16)
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)
        self.safety = QtWidgets.QLabel()
        self.safety.setWordWrap(True)
        self.safety.setProperty("role", "muted")
        layout.addWidget(self.safety)
        self._submission_status: ManualDemoSubmissionStatus | None = None
        self.manual_demo_submission = QtWidgets.QLabel()
        self.manual_demo_submission.setObjectName("manualDemoSubmission")
        self.manual_demo_submission.setTextFormat(QtCore.Qt.PlainText)
        self.manual_demo_submission.setWordWrap(True)
        self.manual_demo_submission.hide()
        layout.addWidget(self.manual_demo_submission)
        self.tabs = QtWidgets.QTabWidget()
        self.open_model: PositionTableModel | None = None
        if manual_demo is None:
            (
                self.open_panel,
                self.open_table,
                self.open_model,
                self.open_empty,
            ) = self._position_panel()
        else:
            self.open_panel = ManualDemoPositionsPanel(language, manual_demo)
            self.open_table = self.open_panel.table
        self.tabs.addTab(self.open_panel, "")
        self._messages: dict[str, QtWidgets.QLabel] = {}
        self.working_orders_panel: ManualDemoWorkingOrdersPanel | None = None
        if manual_demo is None:
            self.tabs.addTab(self._message_panel("positions.pending_unavailable"), "")
        else:
            self.working_orders_panel = ManualDemoWorkingOrdersPanel(language, manual_demo)
            self.tabs.addTab(self.working_orders_panel, "")
        self.order_history_panel: ManualDemoHistoryPanel | None = None
        if manual_demo is None:
            self.tabs.addTab(self._message_panel("positions.order_history_unavailable"), "")
        else:
            self.order_history_panel = ManualDemoHistoryPanel(language, manual_demo)
            self.tabs.addTab(self.order_history_panel, "")
        (
            self.paper_panel,
            self.paper_table,
            self.paper_model,
            self.paper_empty,
        ) = self._position_panel()
        self._add_paper_persistence_controls()
        self.tabs.addTab(self.paper_panel, "")
        self.tabs.addTab(self._message_panel("positions.alerts_empty"), "")
        self.manual_demo_panel = None
        if manual_demo is not None:
            self.manual_demo_panel = self._add_manual_demo_panel(manual_demo)
        layout.addWidget(self.tabs, stretch=1)
        self.retranslate_ui()

    def _add_manual_demo_panel(self, controller: ManualDemoController) -> ManualDemoPanel:
        panel = ManualDemoPanel(self._language, workspace_managed=controller.workspace_managed)
        self.tabs.addTab(panel, "")
        panel.open_prepare_requested.connect(controller.prepare_open)
        panel.stop_prepare_requested.connect(controller.prepare_stop)
        panel.close_prepare_requested.connect(controller.prepare_close)
        panel.confirmation_requested.connect(controller.confirm)
        panel.confirmation_cancelled.connect(controller.cancel_confirmation)
        panel.refresh_requested.connect(controller.refresh)
        panel.initial_read_requested.connect(controller.refresh_if_unchecked)
        panel.reconcile_requested.connect(controller.reconcile)
        panel.openings_blocked_changed.connect(controller.set_openings_blocked)
        controller.context_changed.connect(panel.set_context)
        controller.environment_changed.connect(panel.set_environment)
        controller.environment_changed.connect(self._set_manual_environment)
        controller.candidates_changed.connect(panel.set_candidates)
        controller.positions_changed.connect(panel.set_positions)
        controller.busy_changed.connect(panel.set_busy)
        controller.openings_blocked_changed.connect(panel.set_openings_blocked)
        controller.reconciliation_required_changed.connect(panel.set_reconciliation_required)
        controller.status_changed.connect(panel.set_status_key)
        controller.submission_status_changed.connect(self._set_submission_status)
        controller.confirmation_ready.connect(self._show_manual_demo_ticket)
        if controller.workspace_managed:
            controller.context_changed.connect(
                lambda scope: self._set_workspace_manual_tabs(panel, bool(scope))
            )
        controller.publish_current()
        return panel

    def _set_workspace_manual_tabs(self, market_panel: ManualDemoPanel, enabled: bool) -> None:
        manual_tabs = (self.open_panel, self.working_orders_panel, self.order_history_panel)
        for panel in (*manual_tabs, market_panel):
            if panel is not None:
                self.tabs.setTabVisible(self.tabs.indexOf(panel), enabled)

    def _set_manual_environment(self, environment: IGEnvironment) -> None:
        if self._manual_environment is not environment:
            self._manual_environment = environment
            self.retranslate_ui()

    def _show_manual_demo_ticket(self, ticket: ManualDemoConfirmation) -> None:
        panel = (
            self.working_orders_panel if ticket.action.startswith("pending_")
            else self.manual_demo_panel
        )
        if panel is not None:
            panel.show_ticket(ticket)

    def _set_submission_status(self, status: ManualDemoSubmissionStatus | None) -> None:
        self._submission_status = status
        self._render_submission_status()

    def _render_submission_status(self) -> None:
        status = self._submission_status
        if status is None:
            self.manual_demo_submission.hide()
            return
        text = self._manual_text(status.status_key)
        if status.reason_key:
            text = text.format(reason=self._manual_text(status.reason_key))
        self.manual_demo_submission.setText(text)
        self.manual_demo_submission.show()

    def _manual_text(self, key: str) -> str:
        return self._language.text(key, ig_environment=self._manual_environment.value.upper())

    def _add_paper_persistence_controls(self) -> None:
        controls = QtWidgets.QWidget()
        controls_layout = QtWidgets.QGridLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        self.paper_save_button = QtWidgets.QPushButton()
        self.paper_restore_button = QtWidgets.QPushButton()
        self.paper_stop_button = QtWidgets.QPushButton()
        self.paper_close_button = QtWidgets.QPushButton()
        self.paper_save_button.clicked.connect(self.paper_save_requested)
        self.paper_restore_button.clicked.connect(self.paper_restore_requested)
        self.paper_stop_button.clicked.connect(self._request_paper_stop)
        self.paper_close_button.clicked.connect(self._request_paper_close)
        self.paper_table.selectionModel().selectionChanged.connect(
            self._update_paper_action_state
        )
        controls_layout.addWidget(self.paper_save_button, 0, 0)
        controls_layout.addWidget(self.paper_restore_button, 0, 1)
        controls_layout.addWidget(self.paper_stop_button, 1, 0)
        controls_layout.addWidget(self.paper_close_button, 1, 1)
        controls_layout.setColumnStretch(2, 1)
        panel_layout = self.paper_panel.layout()
        if isinstance(panel_layout, QtWidgets.QVBoxLayout):
            panel_layout.insertWidget(0, controls)

    def _position_panel(
        self,
    ) -> tuple[
        QtWidgets.QWidget,
        QtWidgets.QTableView,
        PositionTableModel,
        QtWidgets.QLabel,
    ]:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        model = PositionTableModel(self._language)
        table = QtWidgets.QTableView()
        table.setModel(model)
        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(table, stretch=1)
        empty = QtWidgets.QLabel()
        empty.setAlignment(QtCore.Qt.AlignCenter)
        empty.setProperty("role", "muted")
        layout.addWidget(empty)
        return panel, table, model, empty

    def _message_panel(self, key: str) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        message = QtWidgets.QLabel()
        message.setAlignment(QtCore.Qt.AlignCenter)
        message.setWordWrap(True)
        layout.addWidget(message)
        self._messages[key] = message
        return panel

    def set_snapshot(self, snapshot: DashboardVM) -> None:
        self._snapshot = snapshot
        self.paper_model.set_rows(snapshot.open_positions)
        if self.open_model is not None:
            self.open_model.set_rows(snapshot.open_positions)
        self._refresh()

    def retranslate_ui(self) -> None:
        self.title.setText(self._language.text("nav.positions"))
        safety_key = (
            "positions.safety"
            if self.manual_demo_panel is None
            else "positions.safety_manual_demo"
        )
        if self._manual_environment is IGEnvironment.LIVE:
            safety_key = "positions.safety_manual_live"
        self.safety.setText(self._language.text(safety_key))
        self._render_submission_status()
        spec = PAGE_SPEC_BY_KEY["positions"]
        for index, key in enumerate(spec.tab_keys):
            self.tabs.setTabText(index, self._language.text(key))
        if self.manual_demo_panel is not None:
            index = self.tabs.indexOf(self.manual_demo_panel)
            self.tabs.setTabText(index, self._manual_text("manual_demo.tab"))
            self.manual_demo_panel.retranslate_ui()
        self.paper_model.retranslate_ui()
        if isinstance(self.open_panel, ManualDemoPositionsPanel):
            self.open_panel.retranslate_ui()
        elif self.open_model is not None:
            self.open_model.retranslate_ui()
        if self.order_history_panel is not None:
            self.order_history_panel.retranslate_ui()
        if self.working_orders_panel is not None:
            self.working_orders_panel.retranslate_ui()
        for key, message in self._messages.items():
            message.setText(self._language.text(key))
        self.paper_save_button.setText(self._language.text("paper.save"))
        self.paper_restore_button.setText(self._language.text("paper.restore"))
        self.paper_stop_button.setText(self._language.text("paper.stop"))
        self.paper_close_button.setText(self._language.text("paper.close"))
        self.paper_save_button.setToolTip(self._language.text("paper.local_only"))
        self.paper_restore_button.setToolTip(self._language.text("paper.local_only"))
        self.paper_stop_button.setToolTip(self._language.text("paper.local_only"))
        self.paper_close_button.setToolTip(self._language.text("paper.local_only"))
        self._refresh()

    def _refresh(self) -> None:
        empty = self._snapshot is None or not self._snapshot.open_positions
        text = self._language.text("positions.paper_empty")
        self.paper_empty.setText(text)
        self.paper_empty.setVisible(empty)
        if self.open_model is not None:
            self.open_empty.setText(text)
            self.open_empty.setVisible(empty)
        self._update_paper_action_state()

    def _selected_paper_position_id(self) -> str | None:
        rows = self.paper_table.selectionModel().selectedRows()
        if not rows:
            return None
        value = self.paper_model.data(rows[0], QtCore.Qt.UserRole)
        return str(value) if value else None

    @QtCore.pyqtSlot()
    def _request_paper_stop(self) -> None:
        position_id = self._selected_paper_position_id()
        if position_id is None:
            return
        value, accepted = QtWidgets.QInputDialog.getText(
            self,
            self._language.text("paper.stop_title"),
            self._language.text("paper.stop_question"),
        )
        if accepted and value.strip():
            self.paper_stop_requested.emit(position_id, value.strip())

    @QtCore.pyqtSlot()
    def _request_paper_close(self) -> None:
        position_id = self._selected_paper_position_id()
        if position_id is not None:
            self.paper_close_requested.emit(position_id)

    @QtCore.pyqtSlot()
    def _update_paper_action_state(self, *_args: object) -> None:
        enabled = self._selected_paper_position_id() is not None
        self.paper_stop_button.setEnabled(enabled)
        self.paper_close_button.setEnabled(enabled)
