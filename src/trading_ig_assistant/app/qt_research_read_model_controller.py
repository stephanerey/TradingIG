"""Refresh the persisted research views without blocking the Qt event loop."""

from __future__ import annotations

import logging
from sqlite3 import Error as SQLiteError

from PyQt5 import QtCore

from trading_ig_assistant.services.research_read_model_service import ResearchReadModelService

LOGGER = logging.getLogger(__name__)
_READ_ERRORS = (OSError, RuntimeError, SQLiteError, ValueError)


class _ResearchReadWorker(QtCore.QThread):
    dashboard_changed = QtCore.pyqtSignal(int, object)
    data_quality_changed = QtCore.pyqtSignal(int, object)
    strategy_lab_changed = QtCore.pyqtSignal(int, object)

    def __init__(
        self,
        service: ResearchReadModelService,
        epoch: int,
        scope: tuple[str, str | None],
        *,
        include_diagnostics: bool,
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._epoch = epoch
        self._scope = scope
        self._include_diagnostics = include_diagnostics

    def run(self) -> None:
        environment, account_id = self._scope
        try:
            dashboard = self._service.dashboard(environment=environment, account_id=account_id)
        except _READ_ERRORS as exc:
            LOGGER.warning("Simulation monitoring could not be refreshed (%s)", type(exc).__name__)
            dashboard = None
        self.dashboard_changed.emit(self._epoch, dashboard)

        if not self._include_diagnostics or self.isInterruptionRequested():
            return
        try:
            quality = self._service.data_quality(environment=environment, account_id=account_id)
        except _READ_ERRORS as exc:
            LOGGER.warning("Research diagnostics could not be refreshed (%s)", type(exc).__name__)
        else:
            self.data_quality_changed.emit(self._epoch, quality)

        if self.isInterruptionRequested():
            return
        try:
            experiments = self._service.strategy_lab()
        except _READ_ERRORS as exc:
            LOGGER.warning("Strategy Lab could not be refreshed (%s)", type(exc).__name__)
        else:
            self.strategy_lab_changed.emit(self._epoch, experiments)


class ResearchReadModelController(QtCore.QObject):
    dashboard_changed = QtCore.pyqtSignal(object)
    data_quality_changed = QtCore.pyqtSignal(object)
    strategy_lab_changed = QtCore.pyqtSignal(object)
    ready_to_close = QtCore.pyqtSignal()

    def __init__(self, service: ResearchReadModelService, parent: QtCore.QObject) -> None:
        super().__init__(parent)
        self._service = service
        self._scope: tuple[str, str | None] | None = None
        self._epoch = 0
        self._worker: _ResearchReadWorker | None = None
        self._pending_diagnostics: bool | None = None
        self._closing = False
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(30_000)
        self._timer.timeout.connect(self._refresh_all)

    def set_scope(self, environment: str, account_id: str | None) -> None:
        scope = (environment, account_id)
        if self._closing or scope == self._scope:
            return
        self._scope = scope
        self._epoch += 1
        self.dashboard_changed.emit(None)
        self.data_quality_changed.emit(())
        if self._worker is not None:
            self._worker.requestInterruption()
        self._timer.start()
        self._refresh_all()

    @QtCore.pyqtSlot()
    def refresh_dashboard(self) -> None:
        self._request(include_diagnostics=False)

    @QtCore.pyqtSlot()
    def refresh_research(self) -> None:
        self._refresh_all()

    @QtCore.pyqtSlot()
    def _refresh_all(self) -> None:
        self._request(include_diagnostics=True)

    def _request(self, *, include_diagnostics: bool) -> None:
        if self._closing or self._scope is None:
            return
        if self._worker is not None:
            self._pending_diagnostics = bool(self._pending_diagnostics or include_diagnostics)
            return
        self._worker = _ResearchReadWorker(
            self._service,
            self._epoch,
            self._scope,
            include_diagnostics=include_diagnostics,
            parent=self,
        )
        self._worker.dashboard_changed.connect(self._publish_dashboard)
        self._worker.data_quality_changed.connect(self._publish_data_quality)
        self._worker.strategy_lab_changed.connect(self._publish_strategy_lab)
        self._worker.finished.connect(self._finished)
        self._worker.start()

    @QtCore.pyqtSlot(int, object)
    def _publish_dashboard(self, epoch: int, snapshot: object) -> None:
        if not self._closing and epoch == self._epoch:
            self.dashboard_changed.emit(snapshot)

    @QtCore.pyqtSlot(int, object)
    def _publish_data_quality(self, epoch: int, snapshot: object) -> None:
        if not self._closing and epoch == self._epoch:
            self.data_quality_changed.emit(snapshot)

    @QtCore.pyqtSlot(int, object)
    def _publish_strategy_lab(self, epoch: int, snapshot: object) -> None:
        if not self._closing and epoch == self._epoch:
            self.strategy_lab_changed.emit(snapshot)

    @QtCore.pyqtSlot()
    def _finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()
        if self._closing:
            self.ready_to_close.emit()
            return
        pending, self._pending_diagnostics = self._pending_diagnostics, None
        if pending is not None:
            self._request(include_diagnostics=pending)

    def close(self) -> bool:
        self._closing = True
        self._timer.stop()
        if self._worker is None:
            return True
        self._worker.requestInterruption()
        return False
