"""Serial M1 ingestion. The Qt thread only accepts immutable, scoped results."""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from time import perf_counter

from PyQt5 import QtCore

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import (
    ChartCandleSeries,
    ChartCandleUpdate,
    ChartPriceBasis,
)
from trading_ig_assistant.services.candle_history_service import CandleHistoryService

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Scope:
    connection: ActiveIGConnection
    generation: int
    environment: IGEnvironment
    account: str | None

    def current(self, runtime: TradingRuntime) -> bool:
        return (
            self.connection is runtime.active_ig_connection
            and self.generation == runtime.generation_id
            and self.connection.environment == self.environment
            and self.connection.current_account_id == self.account
        )


@dataclass(frozen=True)
class _Receipt:
    scope: _Scope
    product: bool
    update: ChartCandleUpdate


def _ingest(history: CandleHistoryService, item: _Receipt) -> ChartCandleSeries:
    # Never consult Qt, the active connection or a later account on this thread.
    started = perf_counter()
    update = item.update
    series = history.apply_session_m1_update(
        environment=item.scope.environment,
        account_id=item.scope.account,
        selected_product_epic=update.epic,
        chart_source_epic=update.epic,
        resolution_seconds=60,
        price_basis=ChartPriceBasis.BID,
        chart_update=update,
    )
    elapsed = perf_counter() - started
    if elapsed >= 0.5:
        _LOG.info(
            "Background scanner M1 ingestion %.3f s · %d BID bars", elapsed, len(series.candles)
        )
    return series


class ScannerHistoryQueue(QtCore.QObject):
    """One writer for the scanner's three bases, independent of CPU-bound analysis."""

    ready_to_close = QtCore.pyqtSignal()
    failed = QtCore.pyqtSignal()
    _completed = QtCore.pyqtSignal(object)

    def __init__(
        self,
        runtime: TradingRuntime,
        factory: Callable[[], CandleHistoryService],
        publish: Callable[[ChartCandleUpdate, ChartCandleSeries, bool], None],
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._factory = factory
        self._publish = publish
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scanner-m1")
        self._pending: dict[Future[ChartCandleSeries], _Receipt] = {}
        self._scope: _Scope | None = None
        self._histories: dict[bool, CandleHistoryService] = {}
        self._closing = False
        self._completed.connect(self._receive, type=QtCore.Qt.QueuedConnection)

    def reset(self) -> None:
        self._scope = None
        self._histories.clear()
        for job, item in self._pending.items():
            # A received explicit close still belongs to the old account's archive.
            # Do not publish it in the new session, even on a same-account reconnect.
            if not item.update.end_of_candle:
                job.cancel()

    def submit(self, update: ChartCandleUpdate, *, product: bool) -> None:
        connection = self._runtime.active_ig_connection
        if connection is None or self._closing:
            return
        if self._scope is None or not self._scope.current(self._runtime):
            self.reset()
            self._scope = _Scope(
                connection,
                self._runtime.generation_id,
                connection.environment,
                connection.current_account_id,
            )
        if product not in self._histories:
            self._histories[product] = self._factory()
        item = _Receipt(self._scope, product, replace(update, raw=dict(update.raw)))
        job = self._pool.submit(_ingest, self._histories[product], item)
        self._pending[job] = item
        job.add_done_callback(self._completed.emit)

    @QtCore.pyqtSlot(object)
    def _receive(self, job: Future[ChartCandleSeries]) -> None:
        item = self._pending.pop(job, None)
        if item is None:
            return
        try:
            if not job.cancelled():
                series = job.result()
                if item.scope is self._scope and item.scope.current(self._runtime):
                    self._publish(item.update, series, item.product)
        except Exception as exc:
            _LOG.error("Scanner M1 ingestion failed (%s)", type(exc).__name__)
            self.failed.emit()
        if self._closing and not self._pending:
            self.ready_to_close.emit()

    def close(self) -> bool:
        if not self._closing:
            self._closing = True
            self._pool.shutdown(wait=False)
        return not self._pending

    def finish_after_event_loop(self) -> None:
        self.close()
        self._pool.shutdown(wait=True)
        for job in tuple(self._pending):
            self._receive(job)
