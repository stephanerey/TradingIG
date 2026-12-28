"""Collecte de séance sans calcul de signal ni autorité de transmission."""

from PyQt5 import QtCore

from trading_ig_assistant.app.qt_scanner_history import ScannerHistoryQueue
from trading_ig_assistant.domain.market_data import ChartCandleUpdate
from trading_ig_assistant.services.candle_history_service import CandleHistoryService
from trading_ig_assistant.services.scanner_preview_service import closed_continuous_candles


class SessionArchive(QtCore.QObject):
    contract_minutes = QtCore.pyqtSignal(int, str, object)

    def __init__(self, runtime, config, references, candles, events, *, clock=None):
        super().__init__()
        self.runtime, self.config = runtime, config
        self.references = frozenset(references)
        self.denied = set()
        self.latest = {}
        self.history_queue = ScannerHistoryQueue(
            runtime,
            lambda: CandleHistoryService(
                market_candle_repository=candles,
                market_data_event_repository=events,
                now_provider=clock,
            ),
            self._publish,
        )

    def enable_product_fallback(self, epic):
        self.denied.add(epic)

    def reset_context(self):
        self.denied.clear()
        self.latest.clear()
        self.history_queue.reset()

    def ingest_chart_update(self, update):
        if isinstance(update, ChartCandleUpdate) and update.epic in self.references:
            self.denied.discard(update.epic)
            self.history_queue.submit(update, product=False)

    def ingest_product_chart_update(self, update):
        conn = self.runtime.active_ig_connection
        if not conn or not isinstance(update, ChartCandleUpdate):
            return
        if update.epic in self.references and update.epic not in self.denied:
            return
        if update.epic in self.config.followed_epics_for(conn.environment, conn.current_account_id):
            self.history_queue.submit(update, product=True)

    def _publish(self, update, series, product):
        closed = closed_continuous_candles(series)
        if not closed or self.latest.get(update.epic) == closed[-1]:
            return
        self.latest[update.epic] = closed[-1]
        self.contract_minutes.emit(self.runtime.generation_id, update.epic, closed)
