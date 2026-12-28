"""Run one bounded local experiment without blocking Qt."""

from __future__ import annotations

import logging
from collections.abc import Callable
from sqlite3 import Error as SQLiteError

from PyQt5 import QtCore

from trading_ig_assistant.services.strategy_lab_dataset_service import StrategyLabDatasetUnavailable
from trading_ig_assistant.services.strategy_lab_runner import (
    StrategyLabArchiveSelection,
    StrategyLabRunCancelled,
    StrategyLabRunner,
    StrategyLabRunRequest,
)

LOGGER = logging.getLogger(__name__)


class _StrategyLabWorker(QtCore.QThread):
    progress = QtCore.pyqtSignal(int, int)
    completed = QtCore.pyqtSignal(object)
    capacity_completed = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str, object)
    cancelled = QtCore.pyqtSignal()

    def __init__(
        self,
        runner: StrategyLabRunner,
        request: StrategyLabRunRequest,
        capacity: tuple[StrategyLabArchiveSelection, ...] | None,
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self._runner = runner
        self._request = request
        self._capacity = capacity

    def run(self) -> None:
        try:
            if self._capacity is not None:
                result = self._runner.run_capacity(
                    self._request, self._capacity,
                    on_progress=self.progress.emit,
                    is_cancelled=self.isInterruptionRequested,
                )
                self.capacity_completed.emit(result)
            else:
                result = self._runner.run(
                    self._request,
                    on_progress=self.progress.emit,
                    is_cancelled=self.isInterruptionRequested,
                )
                self.completed.emit(result)
        except StrategyLabRunCancelled:
            self.cancelled.emit()
        except StrategyLabDatasetUnavailable as exc:
            self.failed.emit(f"dataset.{exc.reason.value}", exc.first_gap_utc)
        except (ValueError, ArithmeticError, OSError, RuntimeError, SQLiteError) as exc:
            LOGGER.warning("Strategy Lab run failed (%s)", type(exc).__name__)
            self.failed.emit("run", None)
        except Exception as exc:
            LOGGER.error("Unexpected Strategy Lab run error (%s)", type(exc).__name__)
            self.failed.emit("run", None)


class StrategyLabController(QtCore.QObject):
    busy_changed = QtCore.pyqtSignal(bool)
    progress = QtCore.pyqtSignal(int, int)
    completed = QtCore.pyqtSignal(object)
    capacity_completed = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str, object)
    cancelled = QtCore.pyqtSignal()
    ready_to_close = QtCore.pyqtSignal()

    def __init__(
        self,
        runner: StrategyLabRunner,
        parent: QtCore.QObject,
        *,
        openai_key_reader: Callable[[], str | None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._runner = runner
        self.openai_key_reader = openai_key_reader
        self._worker: _StrategyLabWorker | None = None
        self._closing = False

    def start(
        self,
        request: StrategyLabRunRequest,
        *,
        capacity: tuple[StrategyLabArchiveSelection, ...] | None = None,
    ) -> bool:
        if self._worker is not None or self._closing:
            return False
        if callable(self._runner) and not hasattr(self._runner, "run"):
            self._runner = self._runner()
        worker = _StrategyLabWorker(self._runner, request, capacity, self)
        worker.progress.connect(self.progress)
        worker.completed.connect(self.completed)
        worker.capacity_completed.connect(self.capacity_completed)
        worker.failed.connect(self.failed)
        worker.cancelled.connect(self.cancelled)
        worker.finished.connect(self._finished)
        self._worker = worker
        self.busy_changed.emit(True)
        worker.start()
        return True

    def cancel(self) -> None:
        if self._worker is not None:
            self._worker.requestInterruption()

    def close(self) -> bool:
        self._closing = True
        if self._worker is None:
            return True
        self.cancel()
        return False

    @QtCore.pyqtSlot()
    def _finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()
        self.busy_changed.emit(False)
        if self._closing:
            self.ready_to_close.emit()
