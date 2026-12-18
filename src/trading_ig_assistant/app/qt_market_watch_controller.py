"""Run observation work away from the GUI thread while TradingIG is open."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from threading import Event

from PyQt5 import QtCore

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.x_market_watch import X_WATCH_SOURCE_ID
from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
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
from trading_ig_assistant.services.market_news_automation import (
    AUTO_MARKET_NEWS_MAX_DAILY_REQUESTS,
    AutomaticNewsLease,
    AutoNewsReservation,
)
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.openai_activity import ActivityTransport, failure_detail

_TAVILY_WATCH_SOURCES = frozenset({"tavily-trump", "tavily-musk"})
_AUTO_NEWS_CHECK_INTERVAL = timedelta(minutes=1)
_NewsTransportFactory = Callable[
    [MarketNewsAnalysisRequest, Callable[[str], None] | None], ActivityTransport
]


def _review(
    runner: Callable[..., MarketNewsAssessment], request: MarketNewsAnalysisRequest,
    key: SecretValue, now: Callable[[], datetime], cancelled: Event,
    factory: _NewsTransportFactory | None, lease: AutomaticNewsLease | None = None,
) -> MarketNewsAssessment:
    if cancelled.is_set():
        raise MarketNewsAnalysisExpired("News analysis cancelled")
    if factory is None:
        # Standalone providers own their transport and expose no finer dispatch boundary.
        if lease is not None:
            lease.mark_sent()
        return runner(request, api_key=key, now_provider=now)

    transport = factory(request, None if lease is None else lambda _kind: lease.mark_sent())

    transport.allowed = lambda: not cancelled.is_set()
    try:
        result = runner(request, api_key=key, now_provider=now, transport=transport)
    except MarketNewsAnalysisExpired:
        transport.validate("EXPIRED")
        raise
    except Exception as exc:
        transport.validate(failure_detail(exc))
        raise
    transport.validate("VALID")
    return result


@dataclass(frozen=True)
class AutomaticMarketNewsResult:
    account_scope: str
    state: MarketNewsAnalysisState


@dataclass(frozen=True)
class _AutomaticNewsPreference:
    account_scope: str
    markets: tuple[CanonicalUnderlyingId, ...]
    max_requests_per_day: int
    language: str
    priority_hours_utc: tuple[int, ...] | None


class _MarketWatchWorker(QtCore.QThread):
    def __init__(
        self,
        service: MarketWatchService,
        parent: QtCore.QObject,
        *,
        collect: bool,
        discovery_enabled: bool,
        allowed_paid_sources: frozenset[str] | None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.collect = collect
        self._discovery_enabled = discovery_enabled
        self._allowed_paid_sources = allowed_paid_sources
        self.cancelled = Event()
        self.failed = False

    def run(self) -> None:
        try:
            if self.collect:
                self._service.collect(
                    discovery_enabled=self._discovery_enabled,
                    allowed_paid_sources=self._allowed_paid_sources,
                    cancelled=self.cancelled.is_set,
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
        transport_factory: _NewsTransportFactory | None,
        now_provider: Callable[[], datetime],
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self.preview = request
        self._key = key
        self._runner = runner
        self._transport_factory = transport_factory
        self._now = now_provider
        self.cancelled = Event()
        self.assessment: MarketNewsAssessment | None = None
        self.status = "failed"

    def run(self) -> None:
        try:
            self.assessment = _review(
                self._runner, self.preview, self._key, self._now, self.cancelled,
                self._transport_factory,
            )
            self.status = "ready"
        except MarketNewsAnalysisExpired:
            self.status = "expired"
        except Exception:
            self.status = "failed"


class _AutomaticMarketNewsWorker(QtCore.QThread):
    def __init__(
        self,
        preference: _AutomaticNewsPreference,
        service: MarketWatchService,
        key_reader: Callable[[], str],
        runner: Callable[..., MarketNewsAssessment],
        transport_factory: _NewsTransportFactory | None,
        now_provider: Callable[[], datetime],
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self.preference = preference
        self._service = service
        self._read_key = key_reader
        self._runner = runner
        self._transport_factory = transport_factory
        self._now = now_provider
        self.cancelled = Event()
        self.result: MarketNewsAnalysisState | None = None

    def run(self) -> None:
        horizon = SentimentHorizon.INTRADAY
        active_market = self.preference.markets[0]
        try:
            now = self._now()
            items = self._service.news_analysis_items(as_of_utc=now)
            for market in self.preference.markets:
                active_market = market
                if self.cancelled.is_set():
                    return
                try:
                    request = prepare_market_news_analysis(
                        market=market,
                        horizon=horizon,
                        items=items,
                        as_of_utc=now,
                        response_language=self.preference.language,
                        origin=AnalysisOrigin.AUTOMATIC,
                    )
                except NoMarketNewsEvidence:
                    continue
                key = self._read_key().strip()
                if not key:
                    self.result = MarketNewsAnalysisState(market, horizon, "no_key")
                    return
                if self.cancelled.is_set():
                    return
                lease = self._service.claim_automatic_news(
                    request,
                    max_requests_per_day=self.preference.max_requests_per_day,
                    priority_hours_utc=self.preference.priority_hours_utc,
                    now_utc=self._now(),
                )
                if lease.status is AutoNewsReservation.ALREADY_REVIEWED:
                    continue
                if lease.status is not AutoNewsReservation.RESERVED:
                    return
                try:
                    assessment = _review(
                        self._runner, request, SecretValue(key), self._now, self.cancelled,
                        self._transport_factory, lease,
                    )
                finally:
                    lease.release()
                self.result = MarketNewsAnalysisState(market, horizon, "ready", assessment)
                return
        except MarketNewsAnalysisExpired:
            self.result = MarketNewsAnalysisState(active_market, horizon, "expired")
        except Exception:
            self.result = MarketNewsAnalysisState(active_market, horizon, "failed")


class MarketWatchController(QtCore.QObject):
    snapshot_changed = QtCore.pyqtSignal(object)
    news_analysis_preview_ready = QtCore.pyqtSignal(object)
    news_analysis_changed = QtCore.pyqtSignal(object)
    automatic_news_analysis_changed = QtCore.pyqtSignal(object)
    automatic_news_busy_changed = QtCore.pyqtSignal(bool)
    ready_to_close = QtCore.pyqtSignal()

    def __init__(
        self,
        service: MarketWatchService,
        *,
        openai_key_reader: Callable[[], str] | None = None,
        analysis_runner: Callable[..., MarketNewsAssessment] = run_market_news_analysis,
        automatic_analysis_runner: Callable[..., MarketNewsAssessment] | None = None,
        news_transport_factory: _NewsTransportFactory | None = None,
        now_provider: Callable[[], datetime] = lambda: datetime.now(UTC),
        auto_start_public: bool = False,
        save_auto_start_public: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__()
        self._service = service
        self._openai_key_reader = openai_key_reader or (lambda: "")
        self._analysis_runner = analysis_runner
        self._transport_factory = news_transport_factory
        self._account_scope: str | None = None
        self._automatic_analysis_runner = automatic_analysis_runner or analysis_runner
        self._now = now_provider
        self._news_worker: _MarketNewsAnalysisWorker | None = None
        self._automatic_news_worker: _AutomaticMarketNewsWorker | None = None
        self._automatic_news_preference: _AutomaticNewsPreference | None = None
        self._automatic_attempted_at: datetime | None = None
        self._staged_news: MarketNewsAnalysisRequest | None = None
        self._worker: _MarketWatchWorker | None = None
        self._auto_start_public = auto_start_public
        self._save_auto_start_public = save_auto_start_public
        self._auto_start_save_failed = False
        self._running = auto_start_public
        self._loaded = False
        self._discovery_enabled = False
        self._allowed_paid_sources: frozenset[str] | None = None
        self._closing = False
        self._error: str | None = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(10_000)
        self._timer.timeout.connect(self._tick)

    @property
    def automatic_news_busy(self) -> bool:
        return self._automatic_news_worker is not None

    def publish_current(self) -> None:
        if not self._closing:
            self._timer.start()
        if not self._loaded and self._worker is None and self._error is None and not self._closing:
            self._start_worker(collect=False)
        else:
            self._publish()

    @QtCore.pyqtSlot(bool)
    def set_running(self, running: bool) -> None:
        if self._allowed_paid_sources is None:
            self._set_running(running)

    def _set_running(self, running: bool) -> None:
        if self._closing or self._running == running:
            return
        self._running = running
        if running:
            self._timer.start()
            self._take_due_sources()
        else:
            if self._worker is not None:
                self._worker.cancelled.set()
            self._cancel_automatic_news()
        self._publish()

    def configure_background(self, *, public: bool, tavily: bool = False, x: bool = False) -> None:
        """Apply paid-source permissions explicitly; startup uses only the approved sources."""
        if self._closing:
            return
        allowed = _TAVILY_WATCH_SOURCES if public and tavily else frozenset()
        if public and x:
            allowed = allowed | {X_WATCH_SOURCE_ID}
        changed = allowed != self._allowed_paid_sources
        self._allowed_paid_sources = allowed
        self._discovery_enabled = bool(allowed)
        self._auto_start_public = public
        if changed and self._worker is not None and self._worker.collect:
            self._worker.cancelled.set()
        if public != self._running:
            self._set_running(public)
        if public:
            if not self._loaded:
                self.publish_current()
                return
            if not self._take_due_sources():
                self._maybe_start_automatic_news()
        self._publish()

    def configure_automatic_analysis(
        self,
        account_scope: str | None,
        *,
        markets: tuple[CanonicalUnderlyingId, ...] = (),
        max_requests_per_day: int = 0,
        locale: str = "fr",
        priority_hours_utc: tuple[int, ...] | None = None,
    ) -> None:
        """Apply persistent operator opt-in from the currently selected account settings."""
        if self._closing:
            return
        if account_scope != self._account_scope:
            self._account_scope = account_scope
            self._staged_news = None
            if self._news_worker is not None:
                self._news_worker.cancelled.set()
        approved_markets = tuple(dict.fromkeys(markets))
        language = locale.partition("-")[0].partition("_")[0]
        if (
            account_scope
            and approved_markets
            and all(isinstance(market, CanonicalUnderlyingId) for market in approved_markets)
            and type(max_requests_per_day) is int
            and 1 <= max_requests_per_day <= AUTO_MARKET_NEWS_MAX_DAILY_REQUESTS
            and language in {"fr", "en"}
        ):
            preference = _AutomaticNewsPreference(
                account_scope, approved_markets, max_requests_per_day, language,
                priority_hours_utc,
            )
        else:
            preference = None
        if preference == self._automatic_news_preference:
            return
        self._automatic_news_preference = preference
        self._automatic_attempted_at = None
        self._cancel_automatic_news()
        self._maybe_start_automatic_news()

    @QtCore.pyqtSlot(bool)
    def set_discovery_enabled(self, enabled: bool) -> None:
        if self._allowed_paid_sources is not None:
            return
        self._discovery_enabled = enabled
        if not enabled and self._worker is not None:
            self._worker.cancelled.set()
        if self._running:
            self._take_due_sources()
        self._publish()

    @QtCore.pyqtSlot(bool)
    def set_auto_start_public(self, enabled: bool) -> None:
        if (
            self._closing
            or self._allowed_paid_sources is not None
            or self._auto_start_public == enabled
        ):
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
        if self._allowed_paid_sources is None or self._running:
            self._take_due_sources()
        self._publish()

    @QtCore.pyqtSlot(str, str, str)
    def prepare_news_analysis(self, market: str, horizon: str, locale: str) -> None:
        if (
            self._closing
            or self._news_worker is not None
            or self._staged_news is not None
            or self._automatic_news_worker is not None
        ):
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
                origin=AnalysisOrigin.MANUAL,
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
            or self._automatic_news_worker is not None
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
            request, SecretValue(key), self._analysis_runner, self._transport_factory,
            self._now, self,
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
            self._announce_ready_to_close()
            return
        request = worker.preview
        cancelled = worker.cancelled.is_set()
        self.news_analysis_changed.emit(
            MarketNewsAnalysisState(
                request.market, request.horizon, "idle" if cancelled else worker.status,
                None if cancelled else worker.assessment,
            )
        )

    def close(self) -> bool:
        self._closing = True
        self._running = False
        self._staged_news = None
        self._timer.stop()
        if self._news_worker is not None:
            self._news_worker.cancelled.set()
        if self._worker is not None:
            self._worker.cancelled.set()
        self._cancel_automatic_news()
        return all(
            worker is None for worker in (
                self._worker, self._news_worker, self._automatic_news_worker
            )
        )

    @QtCore.pyqtSlot()
    def _tick(self) -> None:
        if self._running and self._take_due_sources():
            return
        self._maybe_start_automatic_news()
        self._publish()

    def _take_due_sources(self) -> bool:
        if (
            self._worker is None
            and not self._closing
            and self._service.due(
                discovery_enabled=self._discovery_enabled,
                allowed_paid_sources=self._allowed_paid_sources,
            )
        ):
            self._start_worker(collect=True)
            return True
        return False

    def _start_worker(self, *, collect: bool) -> None:
        worker = _MarketWatchWorker(
            self._service,
            self,
            collect=collect,
            discovery_enabled=self._discovery_enabled,
            allowed_paid_sources=self._allowed_paid_sources,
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
            self._announce_ready_to_close()
            return
        if worker.failed:
            self._error = "storage_unavailable"
            self._running = False
            self._timer.stop()
        else:
            self._loaded = True
        if self._running and (not worker.collect or worker.cancelled.is_set()):
            self._take_due_sources()
        self._maybe_start_automatic_news()
        self._publish()

    def _maybe_start_automatic_news(self) -> None:
        preference = self._automatic_news_preference
        if (
            preference is None
            or not self._running
            or not self._loaded
            or self._closing
            or self._worker is not None
            or self._news_worker is not None
            or self._automatic_news_worker is not None
            or self._staged_news is not None
        ):
            return
        now = self._now()
        if (
            self._automatic_attempted_at is not None
            and now < self._automatic_attempted_at + _AUTO_NEWS_CHECK_INTERVAL
        ):
            return
        self._automatic_attempted_at = now
        worker = _AutomaticMarketNewsWorker(
            preference,
            self._service,
            self._openai_key_reader,
            self._automatic_analysis_runner,
            self._transport_factory,
            self._now,
            self,
        )
        self._automatic_news_worker = worker
        self.automatic_news_busy_changed.emit(True)
        worker.finished.connect(self._finish_automatic_news)
        worker.start()

    @QtCore.pyqtSlot()
    def _finish_automatic_news(self) -> None:
        worker = self._automatic_news_worker
        assert worker is not None
        self._automatic_news_worker = None
        self.automatic_news_busy_changed.emit(False)
        worker.deleteLater()
        if self._closing:
            self._announce_ready_to_close()
            return
        if (
            worker.result is not None
            and not worker.cancelled.is_set()
            and worker.preference == self._automatic_news_preference
        ):
            self.automatic_news_analysis_changed.emit(
                AutomaticMarketNewsResult(worker.preference.account_scope, worker.result)
            )
        if worker.cancelled.is_set():
            self._maybe_start_automatic_news()

    def _cancel_automatic_news(self) -> None:
        if self._automatic_news_worker is not None:
            self._automatic_news_worker.cancelled.set()

    def _announce_ready_to_close(self) -> None:
        if all(
            worker is None for worker in (
                self._worker, self._news_worker, self._automatic_news_worker
            )
        ):
            self.ready_to_close.emit()

    def _publish(self) -> None:
        snapshot = self._service.snapshot(
            running=self._running,
            busy=self._worker is not None,
            discovery_enabled=self._discovery_enabled,
            allowed_paid_sources=self._allowed_paid_sources,
            error=self._error,
        )
        self.snapshot_changed.emit(
            replace(
                snapshot,
                auto_start_public=self._auto_start_public,
                auto_start_save_failed=self._auto_start_save_failed,
            )
        )
