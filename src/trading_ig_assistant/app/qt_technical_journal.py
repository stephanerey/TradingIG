"""Write technical research in order without holding up the desktop event loop."""

from __future__ import annotations

import logging
from queue import SimpleQueue

from PyQt5 import QtCore

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.services.scanner_runtime_batch_service import ScannerRuntimeBatchResult
from trading_ig_assistant.services.technical_research_journal import (
    TechnicalResearchJournalError,
    TechnicalResearchRecorder,
)

LOGGER = logging.getLogger(__name__)


class TechnicalJournalWriter(QtCore.QThread):
    """Single GUI producer, single SQLite writer. Never queues broker operations."""

    failed = QtCore.pyqtSignal()
    ready_to_close = QtCore.pyqtSignal()

    def __init__(self, recorder: TechnicalResearchRecorder) -> None:
        super().__init__()
        self._recorder = recorder
        self._jobs: SimpleQueue[
            tuple[ScannerRuntimeBatchResult, IGEnvironment, str | None] | None
        ] = SimpleQueue()
        self._started = False
        self._closing = False
        self._drained = False
        self.finished.connect(self._finished, type=QtCore.Qt.QueuedConnection)

    def record(
        self, result: ScannerRuntimeBatchResult, *,
        environment: IGEnvironment, account_id: str | None,
    ) -> None:
        # Capture the immutable analysis and its *original* scope, even when
        # the user changes accounts before this batch reaches SQLite.
        if self._closing:
            raise TechnicalResearchJournalError("technical_journal.write_failed")
        if not self._started:
            self._started = True
            self.start()
        self._jobs.put((result, environment, account_id))

    def run(self) -> None:
        while (job := self._jobs.get()) is not None:
            result, environment, account_id = job
            try:
                self._recorder.record(result, environment=environment, account_id=account_id)
            except Exception as exc:
                # The UI must learn of failures. Never log the account or the payload.
                LOGGER.error("Technical journal write failed (%s)", type(exc).__name__)
                self.failed.emit()
            finally:
                del job, result, account_id

    def close(self) -> bool:
        """Stop after the last accepted batch, without waiting on the GUI thread."""
        if not self._closing:
            self._closing = True
            if self._started:
                self._jobs.put(None)
        return not self._started or self._drained

    @QtCore.pyqtSlot()
    def _finished(self) -> None:
        self._drained = True
        self.ready_to_close.emit()

