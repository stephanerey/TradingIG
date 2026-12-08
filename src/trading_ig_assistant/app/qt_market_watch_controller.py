"""Run observation work away from the GUI thread while TradingIG is open."""

from __future__ import annotations

from threading import Event

from PyQt5 import QtCore

from trading_ig_assistant.services.market_watch_service import MarketWatchService


class _MarketWatchWorker(QtCore.QThread):
    def __init__(
        self,
        service: MarketWatchService,
        parent: QtCore.QObject,
        *,
        collect: bool,
        discovery_enabled: bool,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.collect = collect
        self._discovery_enabled = discovery_enabled
        self.cancelled = Event()
        self.failed = False

    def run(self) -> None:
        try:
            if self.collect:
                self._service.collect(
                    discovery_enabled=self._discovery_enabled, cancelled=self.cancelled.is_set
                )
            else:
                self._service.load()
        except Exception:
            self.failed = True


class MarketWatchController(QtCore.QObject):
    snapshot_changed = QtCore.pyqtSignal(object)
    ready_to_close = QtCore.pyqtSignal()

    def __init__(self, service: MarketWatchService) -> None:
        super().__init__()
        self._service = service
        self._worker: _MarketWatchWorker | None = None
        self._running = False
        self._loaded = False
        self._discovery_enabled = False
        self._closing = False
        self._error: str | None = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(10_000)
        self._timer.timeout.connect(self._tick)

    def publish_current(self) -> None:
        if not self._closing:
            self._timer.start()
        if not self._loaded and self._worker is None and self._error is None and not self._closing:
            self._start_worker(collect=False)
        else:
            self._publish()

    @QtCore.pyqtSlot(bool)
    def set_running(self, running: bool) -> None:
        if self._closing or self._running == running:
            return
        self._running = running
        if running:
            self._timer.start()
            self._take_due_sources()
        elif self._worker is not None:
            self._worker.cancelled.set()
        self._publish()

    @QtCore.pyqtSlot(bool)
    def set_discovery_enabled(self, enabled: bool) -> None:
        self._discovery_enabled = enabled
        if not enabled and self._worker is not None:
            self._worker.cancelled.set()
        if self._running:
            self._take_due_sources()
        self._publish()

    @QtCore.pyqtSlot()
    def refresh(self) -> None:
        self._take_due_sources()
        self._publish()

    def close(self) -> bool:
        self._closing = True
        self._running = False
        self._timer.stop()
        if self._worker is not None:
            self._worker.cancelled.set()
            return False
        return True

    @QtCore.pyqtSlot()
    def _tick(self) -> None:
        if self._running and self._take_due_sources():
            return
        self._publish()

    def _take_due_sources(self) -> bool:
        if (
            self._worker is None
            and not self._closing
            and self._service.due(discovery_enabled=self._discovery_enabled)
        ):
            self._start_worker(collect=True)
            return True
        return False

    def _start_worker(self, *, collect: bool) -> None:
        worker = _MarketWatchWorker(
            self._service, self, collect=collect, discovery_enabled=self._discovery_enabled
        )
        self._worker = worker
        self._error = None
        worker.finished.connect(self._finish)
        self._publish()
        worker.start()

    @QtCore.pyqtSlot()
    def _finish(self) -> None:
        worker = self._worker
        assert worker is not None
        self._worker = None
        worker.deleteLater()
        if self._closing:
            self.ready_to_close.emit()
            return
        if worker.failed:
            self._error = "storage_unavailable"
            self._running = False
            self._timer.stop()
        else:
            self._loaded = True
        if self._running and not worker.collect:
            self._take_due_sources()
        self._publish()

    def _publish(self) -> None:
        self.snapshot_changed.emit(
            self._service.snapshot(
                running=self._running,
                busy=self._worker is not None,
                discovery_enabled=self._discovery_enabled,
                error=self._error,
            )
        )
