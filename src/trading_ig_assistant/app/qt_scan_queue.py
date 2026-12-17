"""Serialize CPU-heavy analyses outside the GUI. Only the GUI publishes results."""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from PyQt5 import QtCore

from trading_ig_assistant.services.scanner_runtime_batch_service import ScannerRuntimeBatchResult

LOGGER = logging.getLogger(__name__)


class ScanQueue(QtCore.QObject):
    ready_to_close = QtCore.pyqtSignal()
    failed = QtCore.pyqtSignal()
    _completed = QtCore.pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scanner")
        self._pending: dict[
            Future[ScannerRuntimeBatchResult], Callable[[ScannerRuntimeBatchResult], None]
        ] = {}
        self._completed.connect(self._receive, type=QtCore.Qt.QueuedConnection)
        self._closing = False

    def submit(
        self, scan: Callable[[], ScannerRuntimeBatchResult],
        publish: Callable[[ScannerRuntimeBatchResult], None],
    ) -> None:
        if self._closing:
            return
        future = self._pool.submit(scan)
        self._pending[future] = publish
        future.add_done_callback(self._completed.emit)

    def reset(self) -> None:
        # A calculation already started may finish, but its result belongs
        # exclusively to the previous account/session.
        if self._closing:
            return
        for job in self._pending:
            job.cancel()
        self._pending.clear()

    @QtCore.pyqtSlot(object)
    def _receive(self, future: Future[ScannerRuntimeBatchResult]) -> None:
        publish = self._pending.pop(future, None)
        if publish is None:
            return
        try:
            publish(future.result())
        except Exception as exc:
            LOGGER.error("Scanner evaluation failed (%s)", type(exc).__name__)
            self.failed.emit()
        if self._closing and not self._pending:
            self.ready_to_close.emit()

    def close(self) -> bool:
        if not self._closing:
            self._closing = True
            self._pool.shutdown(wait=False)
        return not self._pending

    def finish_after_event_loop(self) -> None:
        """Handle application-wide quit bypassing the normal window close event."""
        self.close()
        self._pool.shutdown(wait=True)
        for job in tuple(self._pending):
            self._receive(job)

