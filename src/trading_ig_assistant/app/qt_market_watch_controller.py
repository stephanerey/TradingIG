"""Run observation work away from the GUI thread while TradingIG is open."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from threading import Event

from PyQt5 import QtCore

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.domain.market_sentiment import MarketNewsAnalysisState, SentimentHorizon
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_news_analysis import (
    MARKET_NEWS_PREVIEW_TTL,
    MarketNewsAnalysisExpired,
    MarketNewsAnalysisRequest,
    MarketNewsAssessment,
    NoMarketNewsEvidence,
    prepare_market_news_analysis,
    run_market_news_analysis,
)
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


class _MarketNewsAnalysisWorker(QtCore.QThread):
    def __init__(
        self,
        request: MarketNewsAnalysisRequest,
        key: SecretValue,
        runner: Callable[..., MarketNewsAssessment],
        now_provider: Callable[[], datetime],
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self.preview = request
        self._key = key
        self._runner = runner
        self._now = now_provider
        self.assessment: MarketNewsAssessment | None = None
        self.status = "failed"

    def run(self) -> None:
        try:
            self.assessment = self._runner(self.preview, api_key=self._key, now_provider=self._now)
            self.status = "ready"
        except MarketNewsAnalysisExpired:
            self.status = "expired"
        except Exception:
            self.status = "failed"


class MarketWatchController(QtCore.QObject):
    snapshot_changed = QtCore.pyqtSignal(object)
    news_analysis_preview_ready = QtCore.pyqtSignal(object)
    news_analysis_changed = QtCore.pyqtSignal(object)
    ready_to_close = QtCore.pyqtSignal()

    def __init__(
        self,
        service: MarketWatchService,
        *,
        openai_key_reader: Callable[[], str] | None = None,
        analysis_runner: Callable[..., MarketNewsAssessment] = run_market_news_analysis,
        now_provider: Callable[[], datetime] = lambda: datetime.now(UTC),
        auto_start_public: bool = False,
        save_auto_start_public: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__()
        self._service = service
        self._openai_key_reader = openai_key_reader or (lambda: "")
        self._analysis_runner = analysis_runner
        self._now = now_provider
        self._news_worker: _MarketNewsAnalysisWorker | None = None
        self._staged_news: MarketNewsAnalysisRequest | None = None
        self._worker: _MarketWatchWorker | None = None
        self._auto_start_public = auto_start_public
        self._save_auto_start_public = save_auto_start_public
        self._auto_start_save_failed = False
        self._running = auto_start_public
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

    @QtCore.pyqtSlot(bool)
    def set_auto_start_public(self, enabled: bool) -> None:
        if self._closing or self._auto_start_public == enabled:
            return
        try:
            if self._save_auto_start_public is not None:
                self._save_auto_start_public(enabled)
        except (OSError, ValueError):
            self._auto_start_save_failed = True
            self._publish()
            return
        self._auto_start_public = enabled
        self._auto_start_save_failed = False
        if enabled and not self._running:
            self.set_running(True)
        else:
            self._publish()

    @QtCore.pyqtSlot()
    def refresh(self) -> None:
        self._take_due_sources()
        self._publish()

    @QtCore.pyqtSlot(str, str, str)
    def prepare_news_analysis(self, market: str, horizon: str, locale: str) -> None:
        if self._closing or self._news_worker is not None:
            return

        scope = CanonicalUnderlyingId(market), SentimentHorizon(horizon)
        self._staged_news = None
        now = self._now()
        try:
            request = prepare_market_news_analysis(
                market=scope[0],
                horizon=scope[1],
                items=self._service.news_analysis_items(as_of_utc=now),
                as_of_utc=now,
                response_language=locale.partition("-")[0].partition("_")[0],
            )
        except NoMarketNewsEvidence:
            self.news_analysis_changed.emit(MarketNewsAnalysisState(*scope, "no_evidence"))
            return
        except ValueError:
            self.news_analysis_changed.emit(MarketNewsAnalysisState(*scope, "failed"))
            return

        if not self._openai_key_reader().strip():
            self.news_analysis_changed.emit(MarketNewsAnalysisState(*scope, "no_key"))
            return
        self._staged_news = request
        self.news_analysis_preview_ready.emit(request)

    @QtCore.pyqtSlot(object)
    def discard_news_analysis(self, preview: object) -> None:
        if preview is self._staged_news:
            self._staged_news = None

    @QtCore.pyqtSlot(object)
    def start_news_analysis(self, approved_preview: object) -> None:
        request = self._staged_news
        if (
            request is None
            or request is not approved_preview
            or self._closing
            or self._news_worker is not None
        ):
            return
        self._staged_news = None
        scope = request.market, request.horizon
        preview_deadline = min(request.expires_at_utc, request.as_of_utc + MARKET_NEWS_PREVIEW_TTL)
        if self._now() >= preview_deadline:
            self.news_analysis_changed.emit(MarketNewsAnalysisState(*scope, "expired"))
            return
        key = self._openai_key_reader().strip()
        if not key:
            self.news_analysis_changed.emit(MarketNewsAnalysisState(*scope, "no_key"))
            return

        worker = _MarketNewsAnalysisWorker(
            request, SecretValue(key), self._analysis_runner, self._now, self
        )
        self._news_worker = worker
        worker.finished.connect(self._finish_news_analysis)
        self.news_analysis_changed.emit(MarketNewsAnalysisState(*scope, "busy"))
        worker.start()

    @QtCore.pyqtSlot()
    def _finish_news_analysis(self) -> None:
        worker = self._news_worker
        assert worker is not None
        self._news_worker = None
        worker.deleteLater()
        if self._closing:
            if self._worker is None:
                self.ready_to_close.emit()
            return
        request = worker.preview
        self.news_analysis_changed.emit(
            MarketNewsAnalysisState(
                request.market, request.horizon, worker.status, worker.assessment
            )
        )

    def close(self) -> bool:
        self._closing = True
        self._running = False
        self._staged_news = None
        self._timer.stop()
        if self._worker is not None:
            self._worker.cancelled.set()
        return self._worker is None and self._news_worker is None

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
            if self._news_worker is None:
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
        snapshot = self._service.snapshot(
            running=self._running,
            busy=self._worker is not None,
            discovery_enabled=self._discovery_enabled,
            error=self._error,
        )
        self.snapshot_changed.emit(
            replace(
                snapshot,
                auto_start_public=self._auto_start_public,
                auto_start_save_failed=self._auto_start_save_failed,
            )
        )
