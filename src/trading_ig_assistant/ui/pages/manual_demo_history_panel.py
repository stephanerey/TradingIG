"""Read-only activity history of the selected IG DEMO account."""

from __future__ import annotations

from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoController,
    ManualDemoHistorySnapshot,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager


class ManualDemoHistoryPanel(QtWidgets.QWidget):
    _columns = (
        "positions.history.date",
        "positions.history.operation",
        "positions.history.market",
        "manual_demo.direction",
        "manual_demo.size",
        "positions.history.price",
        "manual_demo.currency",
        "positions.history.status",
    )

    def __init__(self, language: LanguageManager, controller: ManualDemoController) -> None:
        super().__init__()
        self._language = language
        self._controller = controller
        self._scope: str | None = None
        self._snapshot: ManualDemoHistorySnapshot | None = None
        self._busy = False
        self._read_on_idle = False
        self._initial_read = QtCore.QTimer(self)
        self._initial_read.setSingleShot(True)
        self._initial_read.timeout.connect(self._refresh_if_visible)

        layout = QtWidgets.QVBoxLayout(self)
        controls = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel()
        controls.addWidget(self.title, stretch=1)
        self.refresh = QtWidgets.QPushButton()
        self.refresh.clicked.connect(controller.refresh_history)
        controls.addWidget(self.refresh)
        layout.addLayout(controls)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setProperty("role", "muted")
        layout.addWidget(self.status)
        self.table = QtWidgets.QTableWidget(0, len(self._columns))
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        layout.addWidget(self.table, stretch=1)

        controller.context_changed.connect(self._set_scope)
        controller.environment_changed.connect(self.retranslate_ui)
        controller.history_changed.connect(self._set_snapshot)
        controller.busy_changed.connect(self._set_busy)
        self.retranslate_ui()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._schedule_read()

    def retranslate_ui(self) -> None:
        text = self._text
        self.title.setText(text("positions.history.title"))
        self.refresh.setText(text("manual_demo.refresh"))
        self.table.setAccessibleName(text("positions.history.title"))
        self.table.setHorizontalHeaderLabels([text(column) for column in self._columns])
        self._render_rows()
        self._render_status()

    def _text(self, key: str) -> str:
        return self._language.text(
            key, ig_environment=self._controller.environment.value.upper()
        )

    def _schedule_read(self) -> None:
        if self._scope is not None:
            self._read_on_idle = True
            self._initial_read.start(0)

    def _refresh_if_visible(self) -> None:
        if not self.isVisible() or self._scope is None:
            self._read_on_idle = False
        elif not self._busy:
            self._read_on_idle = False
            self._controller.refresh_history_if_unchecked()

    def _set_scope(self, scope: str | None) -> None:
        if scope == self._scope:
            return
        self._scope = scope
        self._initial_read.stop()
        self._read_on_idle = False
        self._set_snapshot(None)

    def _set_snapshot(self, snapshot: ManualDemoHistorySnapshot | None) -> None:
        self._snapshot = snapshot if self._scope is not None else None
        self._render_rows()
        self._render_status()
        if self.isVisible() and self._snapshot is None:
            self._schedule_read()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._render_status()
        if not busy and self._read_on_idle:
            self._initial_read.start(0)

    def _render_status(self) -> None:
        self.refresh.setEnabled(self._scope is not None and not self._busy)
        text = self._text
        snapshot = self._snapshot
        if self._scope is None:
            parts = [text("manual_demo.unavailable")]
        elif self._busy:
            parts = [text("manual_demo.working")]
        elif snapshot is None:
            parts = [text("positions.history.unchecked")]
        else:
            parts = []
            if snapshot.unavailable:
                parts.append(text("positions.history.unavailable"))
            elif not snapshot.rows and not snapshot.truncated:
                parts.append(text("positions.history.empty"))
            if snapshot.checked_at_utc is not None:
                timestamp = snapshot.checked_at_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
                parts.append(text("positions.history.checked").format(timestamp=timestamp))
            if snapshot.truncated:
                parts.append(text("positions.history.truncated"))
        self.status.setText(" ".join(parts))

    def _render_rows(self) -> None:
        rows = self._snapshot.rows if self._snapshot is not None else ()
        self.table.clearSelection()
        self.table.setRowCount(len(rows))
        text = self._language.text
        decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
        for index, row in enumerate(rows):
            direction = text(f"manual_demo.{row.direction.lower()}") if row.direction else "—"
            values = (
                row.timestamp_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
                text(f"positions.history.{row.kind}"),
                row.market,
                direction,
                _format_number(row.size, decimal_point),
                _format_number(row.level, decimal_point),
                row.currency or "—",
                text(f"positions.history.{row.status}"),
            )
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                if column == 0:
                    item.setToolTip(row.timestamp_utc.strftime("%Y-%m-%d %H:%M:%S UTC"))
                if column in (4, 5):
                    item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                self.table.setItem(index, column, item)


def _format_number(value: Decimal | None, decimal_point: str) -> str:
    if value is None:
        return "—"
    return format(value, "f").replace(".", decimal_point)
