"""Read-only positions for the current eligible IG DEMO connection."""

from __future__ import annotations

from datetime import datetime

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoController,
    ManualDemoPositionRow,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.manual_demo_panel import ManualDemoPositionsTable


class ManualDemoPositionsPanel(QtWidgets.QWidget):
    def __init__(
        self,
        language: LanguageManager,
        controller: ManualDemoController,
        *,
        allow_refresh: bool = True,
    ) -> None:
        super().__init__()
        self._language = language
        self._controller = controller
        self._scope: str | None = None
        self._checked_at: datetime | None = None
        self._busy = False
        self._initial_read_attempted = False
        self._initial_read = QtCore.QTimer(self)
        self._initial_read.setSingleShot(True)
        self._initial_read.timeout.connect(self._refresh_if_visible)

        layout = QtWidgets.QVBoxLayout(self)
        controls = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel()
        controls.addWidget(self.title, stretch=1)
        self.refresh = QtWidgets.QPushButton() if allow_refresh else None
        if self.refresh is not None:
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
        controller.environment_changed.connect(self.retranslate_ui)
        controller.positions_changed.connect(self._set_positions)
        controller.positions_checked_at_changed.connect(self._set_checked_at)
        controller.busy_changed.connect(self._set_busy)
        self.retranslate_ui()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.refresh is not None:
            self._initial_read_attempted = False
        self._schedule_initial_read()

    def retranslate_ui(self) -> None:
        self.title.setText(self._text("manual_demo.positions"))
        if self.refresh is not None:
            self.refresh.setText(self._language.text("manual_demo.refresh"))
        self.table.retranslate_ui()
        self._render_status()

    def _text(self, key: str) -> str:
        return self._language.text(
            key, ig_environment=self._controller.environment.value.upper()
        )

    def _schedule_initial_read(self) -> None:
        if self._can_read():
            self._initial_read.start(0)

    def _can_read(self) -> bool:
        return (
            self.isVisible()
            and self._scope is not None
            and self._checked_at is None
            and not self._initial_read_attempted
            and not self._busy
        )

    def _refresh_if_visible(self) -> None:
        if self._can_read():
            self._initial_read_attempted = True
            self._controller.refresh_if_unchecked()
            self._render_status()

    def _set_scope(self, scope: str | None) -> None:
        if scope == self._scope:
            return
        self._initial_read.stop()
        self._scope = scope
        self._checked_at = None
        self._initial_read_attempted = False
        self.table.set_positions(())
        self._render_status()
        self._schedule_initial_read()

    def _set_positions(self, rows: tuple[ManualDemoPositionRow, ...]) -> None:
        self.table.set_positions(rows if self._scope is not None else ())
        self._render_status()

    def _set_checked_at(self, checked_at: datetime | None) -> None:
        self._checked_at = checked_at if self._scope is not None else None
        self._render_status()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._render_status()
        if self.refresh is None:
            self._schedule_initial_read()

    def _render_status(self) -> None:
        if self.refresh is not None:
            self.refresh.setEnabled(self._scope is not None and not self._busy)
        text = self._text
        if self._scope is None:
            message = text("manual_demo.unavailable")
        elif self._busy:
            message = text("manual_demo.working")
        elif self._checked_at is not None:
            key = "positions.broker_checked" if self.table.rowCount() else "positions.broker_empty"
            timestamp = self._checked_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
            message = text(key).format(timestamp=timestamp)
        elif self.refresh is not None:
            message = text("positions.broker_unchecked")
        else:
            key = (
                "dashboard.ig_demo.positions_unavailable"
                if self._initial_read_attempted
                else "dashboard.ig_demo.positions_unchecked"
            )
            message = text(key)
        self.status.setText(message)
