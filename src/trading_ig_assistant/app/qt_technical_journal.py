"""Write technical research in order without holding up the desktop event loop."""

from __future__ import annotations

import logging
from queue import SimpleQueue

from PyQt5 import QtCore

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.services.price_minute_archive import decode_demo_price
from trading_ig_assistant.services.scanner_runtime_batch_service import ScannerRuntimeBatchResult
from trading_ig_assistant.services.technical_research_journal import (
    TechnicalResearchJournalError,
    TechnicalResearchRecorder,
)

LOGGER = logging.getLogger(__name__)
_Job = tuple[ScannerRuntimeBatchResult, IGEnvironment, str | None] | JournalEvent


class TechnicalJournalWriter(QtCore.QThread):
    """Single GUI producer, single SQLite writer. Never queues broker operations."""

    failed = QtCore.pyqtSignal()
    ready_to_close = QtCore.pyqtSignal()

    def __init__(
        self, recorder: TechnicalResearchRecorder, *,
        price_journal: JournalEventRepository | None = None,
    ) -> None:
        super().__init__()
        self._recorder = recorder
        self._price_journal = price_journal
        self._jobs: SimpleQueue[_Job | None] = SimpleQueue()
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
        self._enqueue((result, environment, account_id))

    def record_price(self, event: JournalEvent) -> None:
        """Queue a paired DEMO minute, never a generic journal command."""
        try:
            self._enqueue(event)
        except TechnicalResearchJournalError:
            self.failed.emit()

    def _enqueue(self, job: _Job) -> None:
        if self._closing:
            raise TechnicalResearchJournalError("technical_journal.write_failed")
        if not self._started:
            self._started = True
            self.start()
        self._jobs.put(job)

    def run(self) -> None:
        while (job := self._jobs.get()) is not None:
            try:
                if isinstance(job, JournalEvent):
                    if self._price_journal is None or decode_demo_price(job) is None:
                        raise ValueError("Invalid local DEMO observation")
                    self._price_journal.append(job)
                else:
                    self._recorder.record(job[0], environment=job[1], account_id=job[2])
            except Exception as exc:
                # The UI must learn of failures. Never log the account or the payload.
                LOGGER.error("Technical journal write failed (%s)", type(exc).__name__)
                self.failed.emit()
            finally:
                del job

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

