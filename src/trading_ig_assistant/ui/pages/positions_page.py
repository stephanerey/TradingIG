"""Separate local Paper positions from supervised IG DEMO operations."""

from __future__ import annotations

from datetime import datetime

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.dashboard import DashboardVM
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoController,
    ManualDemoPositionRow,
    ManualDemoSubmissionStatus,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.models.position_table_model import PositionTableModel
from trading_ig_assistant.ui.pages.manual_demo_history_panel import ManualDemoHistoryPanel
from trading_ig_assistant.ui.pages.manual_demo_panel import (
    ManualDemoPanel,
    ManualDemoPositionsTable,
)
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY


class _BrokerPositionsPanel(QtWidgets.QWidget):
    """Overview of IG DEMO positions scoped to the current connection."""

    def __init__(self, language: LanguageManager, controller: ManualDemoController) -> None:
        super().__init__()
        self._language = language
        self._controller = controller
        self._scope: str | None = None
        self._checked_at: datetime | None = None
        self._busy = False
        self._initial_read = QtCore.QTimer(self)
        self._initial_read.setSingleShot(True)
        self._initial_read.timeout.connect(self._refresh_if_visible)

        layout = QtWidgets.QVBoxLayout(self)
        controls = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel()
        controls.addWidget(self.title, stretch=1)
        self.refresh = QtWidgets.QPushButton()
        self.refresh.clicked.connect(controller.refresh)
        controls.addWidget(self.refresh)
        layout.addLayout(controls)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")
        layout.addWidget(self.status)
        self.table = ManualDemoPositionsTable(language)
        layout.addWidget(self.table, stretch=1)

        controller.context_changed.connect(self._set_scope)
        controller.positions_changed.connect(self._set_positions)
        controller.positions_checked_at_changed.connect(self._set_checked_at)
        controller.busy_changed.connect(self._set_busy)
        self.retranslate_ui()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._scope is not None:
            self._initial_read.start(0)

    def retranslate_ui(self) -> None:
        self.title.setText(self._language.text("manual_demo.positions"))
        self.refresh.setText(self._language.text("manual_demo.refresh"))
        self.table.retranslate_ui()
        self._render_status()

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self._controller.refresh_if_unchecked()

    def _set_scope(self, scope: str | None) -> None:
        if scope == self._scope:
            return
        self._scope = scope
        self._checked_at = None
        self.table.set_positions(())
        self._render_status()
        if scope is not None and self.isVisible():
            self._initial_read.start(0)

    def _set_positions(self, rows: tuple[ManualDemoPositionRow, ...]) -> None:
        self.table.set_positions(rows if self._scope is not None else ())
        self._render_status()

    def _set_checked_at(self, checked_at: datetime | None) -> None:
        self._checked_at = checked_at
        self._render_status()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._render_status()

    def _render_status(self) -> None:
        self.refresh.setEnabled(self._scope is not None and not self._busy)
        text = self._language.text
        if self._scope is None:
            message = text("manual_demo.unavailable")
        elif self._busy:
            message = text("manual_demo.working")
        elif self._checked_at is None:
            message = text("positions.broker_unchecked")
        else:
            key = "positions.broker_checked" if self.table.rowCount() else "positions.broker_empty"
            timestamp = self._checked_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            message = text(key).format(timestamp=timestamp)
        self.status.setText(message)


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
            self.open_panel = _BrokerPositionsPanel(language, manual_demo)
            self.open_table = self.open_panel.table
        self.tabs.addTab(self.open_panel, "")
        self._messages: dict[str, QtWidgets.QLabel] = {}
        self.tabs.addTab(self._message_panel("positions.pending_unavailable"), "")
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
        panel = ManualDemoPanel(self._language)
        self.tabs.addTab(panel, "")
        panel.open_prepare_requested.connect(controller.prepare_open)
        panel.stop_prepare_requested.connect(controller.prepare_stop)
        panel.close_prepare_requested.connect(controller.prepare_close)
        panel.confirmation_requested.connect(controller.confirm)
        panel.confirmation_cancelled.connect(controller.cancel_confirmation)
        panel.refresh_requested.connect(controller.refresh)
        panel.reconcile_requested.connect(controller.reconcile)
        panel.openings_blocked_changed.connect(controller.set_openings_blocked)
        controller.context_changed.connect(panel.set_context)
        controller.candidates_changed.connect(panel.set_candidates)
        controller.positions_changed.connect(panel.set_positions)
        controller.busy_changed.connect(panel.set_busy)
        controller.openings_blocked_changed.connect(panel.set_openings_blocked)
        controller.reconciliation_required_changed.connect(panel.set_reconciliation_required)
        controller.status_changed.connect(panel.set_status_key)
        controller.submission_status_changed.connect(self._set_submission_status)
        controller.confirmation_ready.connect(panel.show_ticket)
        controller.publish_current()
        return panel

    def _set_submission_status(self, status: ManualDemoSubmissionStatus | None) -> None:
        self._submission_status = status
        self._render_submission_status()

    def _render_submission_status(self) -> None:
        status = self._submission_status
        if status is None:
            self.manual_demo_submission.hide()
            return
        text = self._language.text(status.status_key)
        if status.reason_key:
            text = text.format(reason=self._language.text(status.reason_key))
        self.manual_demo_submission.setText(text)
        self.manual_demo_submission.show()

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
        self.safety.setText(self._language.text(safety_key))
        self._render_submission_status()
        spec = PAGE_SPEC_BY_KEY["positions"]
        for index, key in enumerate(spec.tab_keys):
            self.tabs.setTabText(index, self._language.text(key))
        if self.manual_demo_panel is not None:
            index = self.tabs.indexOf(self.manual_demo_panel)
            self.tabs.setTabText(index, self._language.text("manual_demo.tab"))
            self.manual_demo_panel.retranslate_ui()
        self.paper_model.retranslate_ui()
        if isinstance(self.open_panel, _BrokerPositionsPanel):
            self.open_panel.retranslate_ui()
        elif self.open_model is not None:
            self.open_model.retranslate_ui()
        if self.order_history_panel is not None:
            self.order_history_panel.retranslate_ui()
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
