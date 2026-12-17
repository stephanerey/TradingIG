"""Run market observation and research without a broker or order controller."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Event
from time import monotonic
from uuid import uuid4

from PyQt5 import QtCore

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.openai_market_context import OpenAIContextProviderError
from trading_ig_assistant.adapters.openai_market_plans import (
    MARKET_PLANS_WEB_REQUEST_COST,
    MarketPlansAnalysis,
    analyze_market_plans,
)
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.market_plan_inputs import (
    dossier_market,
    exact_stream_quote,
    material_news_ids,
    reference_order,
    source_entry,
    terms_by_market,
    watch_health,
    watch_inputs,
)
from trading_ig_assistant.app.projections.market_plan_recommendation import research_hypotheses
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import (
    Candle,
    ChartPriceBasis,
    Quote,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.market_plans import (
    MarketPlan,
    MarketPlanDecision,
    MarketQuote,
    MarketSnapshot,
)
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.trading_preferences import MARKET_PLANS_CYCLE_TIMEOUT_SECONDS
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.services.market_news_automation import (
    AutomaticMarketNewsBudget,
    AutoNewsReservation,
)
from trading_ig_assistant.services.market_plan_journal import (
    MarketPlanJournal,
    analysis_event,
    cycle_event,
    outcome_event,
    plan_event,
)
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
    discard_opposed_plans,
    update_market_plan,
)
from trading_ig_assistant.services.market_plan_sources import select_market_sources
from trading_ig_assistant.services.openai_activity import (
    OpenAIActivityJournal,
    OpenAIRequestActivity,
    failure_detail,
)
from trading_ig_assistant.services.openai_web_research import WebResearchResult

_REFRESH = timedelta(minutes=15)
_RETRY = timedelta(minutes=5)
_MAX_ANALYSIS_LATENCY = timedelta(seconds=MARKET_PLANS_CYCLE_TIMEOUT_SECONDS)
_M1_LOAD = 1_500
_IMPULSE_ATR_MULTIPLE = 2


class _ArchiveWorker(QtCore.QThread):
    def __init__(
        self,
        *,
        candle_repo: MarketCandleRepository,
        journal: MarketPlanJournal,
        session: tuple[int, str, str] | None,
        references: tuple[tuple[CanonicalUnderlyingId, str], ...],
        read_minutes: bool,
        recover: bool,
        pending: tuple[JournalEvent, ...],
        activity_journal: OpenAIActivityJournal | None,
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self.candle_repo, self.journal = candle_repo, journal
        self.session, self.references, self.read_minutes = session, references, read_minutes
        self.recover, self.pending = recover, pending
        self.activity_journal = activity_journal
        self.activity: tuple[OpenAIRequestActivity, ...] = ()
        self.read_serial = parent._read_serial
        self.budget_serial = parent._budget_serial
        self.budget = parent._budget
        self.limit = parent._preferences.ai_daily_limit
        self.budget_now = parent._now()
        self.allowance = None
        self.minutes: dict[CanonicalUnderlyingId, tuple[Candle, ...]] = {}
        self.outcomes: dict[CanonicalUnderlyingId, tuple[tuple[datetime, str], ...]] = {}
        self.previous: tuple[MarketPlan, ...] = ()
        self.write_failed = self.read_failed = False

    def run(self) -> None:
        try:
            self.allowance = self.budget.status(
                max_requests_per_day=self.limit, now_utc=self.budget_now,
                request_count=MARKET_PLANS_WEB_REQUEST_COST,
            )
        except Exception:
            self.allowance = None
        if self.activity_journal is not None:
            try:
                self.activity = self.activity_journal.recent()
            except Exception:
                pass
        try:
            self.journal.append(self.pending)
        except Exception:
            self.write_failed = True
        if self.session is None or not self.read_minutes:
            return
        _, environment, account = self.session
        try:
            if self.recover:
                self.previous = self.journal.recover(
                    _journal_scope(self.session),
                    tuple(market for market, _epic in self.references),
                    origins=("technical",),
                )
            for market, epic in self.references:
                self.minutes[market] = self.candle_repo.load_latest(
                    MarketCandleScope(environment, account, epic, ChartPriceBasis.BID),
                    limit=_M1_LOAD,
                )
                self.outcomes[market] = self.journal.recent_outcomes(
                    _journal_scope(self.session), market,
                )
        except Exception:
            self.read_failed = True


class _ResearchWorker(QtCore.QThread):
    rebuild = QtCore.pyqtSignal(object)

    def __init__(
        self,
        *,
        dossier: dict[str, object],
        origin: AnalysisOrigin,
        clock: Callable[[], float],
        cached: tuple[datetime, WebResearchResult] | None,
        web_timeout: int,
        synthesis_timeout: int,
        candle_repo: MarketCandleRepository,
        snapshots: tuple[MarketSnapshot, ...],
        session: tuple[int, str, str] | None,
        revision: int,
        limit: int,
        model: str,
        budget: AutomaticMarketNewsBudget,
        key_reader: Callable[[], str],
        analyzer: Callable[..., MarketPlansAnalysis],
        now: Callable[[], datetime],
        parent: QtCore.QObject,
    ) -> None:
        super().__init__(parent)
        self.dossier, self.snapshots, self.session, self.revision = (
            dossier,
            snapshots,
            session,
            revision,
        )
        self.started_at = datetime.fromisoformat(str(dossier["as_of_utc"]))
        self.clock, self.started = clock, clock()
        self.deadline = self.started + _MAX_ANALYSIS_LATENCY.total_seconds()
        self.origin, self.cycle_id = origin, uuid4().hex
        self.phase = "Synthèse" if cached else "Recherche Web"
        self.cached, self.research = cached, cached
        self.web_timeout, self.synthesis_timeout = web_timeout, synthesis_timeout
        self.repository = candle_repo
        self.minutes = {}
        self.rebuilt = Event()
        self.refreshed = False
        self.sent = 0
        self.allowance = None
        self.lease = None
        self.limit, self.budget, self.key_reader = limit, budget, key_reader
        self.model = model
        self.analyzer, self.now = analyzer, now
        self.cancelled = Event()
        self.analysis: MarketPlansAnalysis | None = None
        self.received: datetime | None = None
        self.status = "Analyse suspendue"

    def _allowed(self) -> bool:
        return (
            not self.cancelled.is_set() and self.clock() < self.deadline
            and timedelta() <= self.now() - self.started_at < _MAX_ANALYSIS_LATENCY
        )

    def _capture(self, result: WebResearchResult) -> None:
        self.research = self.now(), result

    def _dispatched(self, phase: str) -> None:
        self.sent += 1
        if self.lease is not None:
            self.lease.mark_sent()

    def _refresh(self) -> dict[str, object]:
        # Read closed bars off-thread. The GUI thread owns quotes, watch and plan revisions.
        self.phase = "Synthèse"
        if self.session and self._allowed():
            _, environment, account = self.session
            for snapshot in self.snapshots:
                self.minutes[snapshot.market] = self.repository.load_latest(
                    MarketCandleScope(environment, account, snapshot.reference_epic,
                                      ChartPriceBasis.BID), limit=_M1_LOAD,
                )
            self.rebuild.emit(self)
            while self._allowed() and not self.rebuilt.wait(0.05):
                pass
        if not self.refreshed or not self._allowed():
            raise OpenAIContextProviderError("Cancelled", reason_code="AI_PLAN_CANCELLED")
        return self.dossier

    def run(self) -> None:
        try:
            key = self.key_reader().strip()
            if not key:
                self.status = "OpenAI indisponible · autorisation ou clé absente"
                return
            if not self._allowed():
                return
            if self.origin is AnalysisOrigin.AUTOMATIC:
                fingerprint = sha256(repr((
                    "market-plans", self.model,
                    sorted((s.market.value, s.reference_epic) for s in self.snapshots),
                    int(self.started_at.timestamp()) // int(_RETRY.total_seconds()),
                )).encode()).hexdigest()
                self.lease = self.budget.claim_analysis(
                    fingerprint, max_requests_per_day=self.limit, now_utc=self.now(),
                    request_count=MARKET_PLANS_WEB_REQUEST_COST,
                )
                if self.lease.status is not AutoNewsReservation.RESERVED:
                    self.status = "Automatique différé · " + _budget_reason(self.lease.reason)
                    return
            if not self._allowed():
                return
            self.analysis = self.analyzer(
                self.dossier, api_key=SecretValue(key), model=self.model,
                request_allowed=self._allowed, origin=self.origin, cycle_id=self.cycle_id,
                monotonic=self.clock, deadline=self.deadline,
                web_timeout_seconds=self.web_timeout,
                structured_timeout_seconds=self.synthesis_timeout,
                research=self.cached[1] if self.cached else None,
                on_research=self._capture, on_dispatch=self._dispatched,
                refresh_dossier=self._refresh,
            )
            self.received = self.now()
        except Exception as exc:
            self.status = f"{self.phase} · {failure_detail(exc)}"
        finally:
            if self.lease is not None:
                try:
                    self.lease.release()
                    self.allowance = self.budget.status(
                        max_requests_per_day=self.limit, now_utc=self.now(),
                        request_count=MARKET_PLANS_WEB_REQUEST_COST,
                    )
                except Exception:
                    self.status = "Journal du budget automatique indisponible"


def _budget_reason(reason: str) -> str:
    return {
        "disabled": "plafond nul",
        "insufficient_limit": "deux unités nécessaires",
        "daily_limit": "plafond quotidien atteint",
        "cooldown": "intervalle de cinq minutes",
        "duplicate": "recherche déjà réservée",
        "ready": "cycle programmé",
    }.get(reason, reason)


class MarketPlansController(QtCore.QObject):
    """Use immutable read projections and local calculations only."""

    changed = QtCore.pyqtSignal()
    alert = QtCore.pyqtSignal(str)
    active_alerts = QtCore.pyqtSignal(str)
    ready_to_close = QtCore.pyqtSignal()
    openai_activity_received = QtCore.pyqtSignal(object)
    openai_activity_changed = QtCore.pyqtSignal(tuple)

    def __init__(
        self,
        config: AppConfig,
        candle_repo: MarketCandleRepository,
        journal: JournalEventRepository,
        *,
        key_reader: Callable[[], str],
        parent: QtCore.QObject | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        analyzer: Callable[..., MarketPlansAnalysis] = analyze_market_plans,
        clock: Callable[[], float] = monotonic,
        activity_journal: OpenAIActivityJournal | None = None,
    ) -> None:
        super().__init__(parent)
        self.config, self._candle_repo = config, candle_repo
        self._journal, self._budget = MarketPlanJournal(journal), AutomaticMarketNewsBudget(journal)
        self._key_reader, self._now, self._analyzer = key_reader, now, analyzer
        self._clock = clock
        self._cached: tuple[datetime, WebResearchResult] | None = None
        self._allowance = None
        self._activity_journal = activity_journal
        self._activity_loaded = activity_journal is None
        self.openai_activity: tuple[OpenAIRequestActivity, ...] = ()
        self.openai_activity_received.connect(
            self._receive_openai_activity, QtCore.Qt.QueuedConnection,
        )
        self._session: tuple[int, str, str] | None = None
        self._stream_live = False
        self._currency: str | None = None
        self._account_type: str | None = None
        self._equity = None
        self.followed: tuple[str, ...] = ()
        self.refusals: dict[CanonicalUnderlyingId, list[str]] = {}
        self.coverage: dict[str, tuple[str, str]] = {}
        self.quote_refusals: dict[str, str] = {}
        self.references = reference_order(config, ())
        self.catalogue: tuple[ProductRowVM, ...] = ()
        self.quotes: dict[str, MarketQuote] = {}
        self._watch: MarketWatchSnapshot | None = None
        self._materials: frozenset[str] = frozenset()
        self._revision = 0
        self._archive: _ArchiveWorker | None = None
        self._research: _ResearchWorker | None = None
        self._pending: list[JournalEvent] = []
        self._closing = False
        self._recover = True
        self._minutes: dict[CanonicalUnderlyingId, tuple[Candle, ...]] = {}
        self._next_read: datetime | None = None
        self._read_serial = 0
        self._budget_serial = 0
        self._next_automatic: datetime | None = None
        self._last_request: datetime | None = None
        self._motion_episodes: dict[CanonicalUnderlyingId, int] = {}
        self._research_reason = "cycle"
        self._pending_origin: AnalysisOrigin | None = None
        self._alerted: set[str] = set()
        self._dirty = True
        self.snapshots: dict[CanonicalUnderlyingId, MarketSnapshot] = {}
        self.plans: dict[CanonicalUnderlyingId, tuple[MarketPlan, ...]] = {}
        self.assisted: dict[CanonicalUnderlyingId, tuple[MarketPlan, ...]] = {}
        self.outcomes: dict[CanonicalUnderlyingId, tuple[tuple[datetime, str], ...]] = {}
        self.analysis: MarketPlansAnalysis | None = None
        self.last_success: datetime | None = None
        self.status = "En attente de la première analyse"
        self.journal_status = ""
        self._preferences = config.trading_preferences
        self._timer = QtCore.QTimer(self, interval=1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @property
    def enabled(self) -> bool:
        return self._preferences.market_plans_enabled

    @property
    def can_analyze(self) -> bool:
        return (
            self.enabled
            and not self._closing
            and self._session is not None
            and self._research is None
            and not self._pending_origin
        )

    @property
    def next_automatic(self) -> datetime | None:
        if (not self._preferences.market_plans_automatic
                or self._preferences.ai_daily_limit < MARKET_PLANS_WEB_REQUEST_COST):
            return None
        due = self._next_automatic
        if self._allowance and self._allowance.next_utc:
            due = max(due or self._now(), self._allowance.next_utc)
        return due

    @property
    def analysis_status(self) -> str:
        auto = self._preferences.market_plans_automatic
        mode = "Plans automatiques" if auto else "Analyse des plans sur demande"
        budget = self._allowance
        remaining = budget.remaining if budget else "?"
        limit = self._preferences.ai_daily_limit
        reason = ""
        if auto:
            reason = (
                _budget_reason("disabled" if limit == 0 else "insufficient_limit")
                if limit < MARKET_PLANS_WEB_REQUEST_COST else _budget_reason(budget.reason)
                if budget and budget.reason != "ready" else self._research_reason
            )
        return " · ".join(filter(None, (
            self.status, mode, f"Quota auto restant {remaining}/{limit}", reason,
            "Clic manuel potentiellement facturé hors quota auto",
        )))

    @QtCore.pyqtSlot(object)
    def _receive_openai_activity(self, item: object) -> None:
        if isinstance(item, OpenAIRequestActivity):
            self._merge_openai_activity((item,))

    def _merge_openai_activity(self, incoming: tuple[OpenAIRequestActivity, ...]) -> None:
        by_id = {item.request_id: item for item in self.openai_activity}
        for item in incoming:
            previous = by_id.get(item.request_id)
            if previous is None or item.finished_at_utc is not None and (
                previous.finished_at_utc is None or item.request_text or item.cycle_status
            ):
                by_id[item.request_id] = item
        ordered = sorted(by_id.values(), key=lambda item: item.started_at_utc, reverse=True)
        updated = tuple(ordered[:20])
        if self.openai_activity != updated:
            self.openai_activity = updated
            self.openai_activity_changed.emit(updated)
            self._dirty = True

    @property
    def access_label(self) -> str:
        if self._session is None:
            return "IG déconnecté · observation"
        return f"IG {self._session[1].upper()} · analyse consultative"

    def set_preferences(self) -> None:
        preferences = self.config.trading_preferences
        if preferences == self._preferences:
            return
        previous = self._preferences
        self._preferences = preferences
        if (
            previous.market_plans_enabled, previous.ai_daily_limit, previous.public_watch,
            previous.market_plans_model, previous.market_plans_automatic,
            previous.market_plans_web_timeout_seconds,
            previous.market_plans_synthesis_timeout_seconds,
        ) != (
            preferences.market_plans_enabled,
            preferences.ai_daily_limit,
            preferences.public_watch,
            preferences.market_plans_model, preferences.market_plans_automatic,
            preferences.market_plans_web_timeout_seconds,
            preferences.market_plans_synthesis_timeout_seconds,
        ):
            self._revision += 1
            self._cancel_research()
            self.status = "Réglages mis à jour"
            self._budget_serial += 1
            self._allowance = None
            self._next_read = self._now()
            if preferences.market_plans_automatic:
                self._next_automatic = self._now()
        self._dirty = True

    def set_session(self, header: AccountHeaderVM) -> None:
        session = None
        if (
            header.ig_rest_status == "connected"
            and header.account_id
            and header.ig_environment in ("demo", "live")
        ):
            session = (
                header.generation_id,
                header.ig_environment,
                opaque_ig_account_ref(header.account_id),
            )
        self._currency = header.equity.currency if header.equity is not None else None
        self._account_type = header.product_account_type
        self._equity = header.equity.value if header.equity and not header.equity.estimate else None
        live = header.ig_stream_status == "live"
        if self._stream_live and not live:
            self.quotes.clear()
        self._dirty |= self._stream_live != live
        self._stream_live = live
        if session == self._session:
            return
        self._session = session
        self._revision += 1
        self._cancel_research()
        self.quotes.clear()
        self.quote_refusals.clear()
        self.coverage.clear()
        self.followed = ()
        self.refusals.clear()
        self.active_alerts.emit("")
        self._minutes.clear()
        self._last_request = None
        self._motion_episodes.clear()
        self._research_reason = "cycle"
        self.catalogue = ()
        self.snapshots.clear()
        self.plans.clear()
        self._alerted.clear()
        self.outcomes.clear()
        self.last_success = None
        self._recover = True
        self._next_read = self._now()
        self._next_automatic = self._now()
        self.status = (
            "En attente des données IG" if session else "Connecter un compte IG pour analyser"
        )
        self._dirty = True

    def set_followed(self, epics: tuple[str, ...]) -> None:
        self._dirty |= self.followed != epics
        self.followed = epics
        references = reference_order(self.config, epics)
        if references != self.references:
            self.references = references
            self._dirty = True

    def set_catalogue(self, snapshot: CatalogueVM) -> None:
        if self._session is not None and snapshot.generation_id == self._session[0]:
            self.catalogue = snapshot.rows
            # Detailed catalogue rows may arrive after the initial archive read.
            # PRICE does not necessarily supply a market state of its own.
            statuses = {row.epic: row.status for row in snapshot.rows if row.status_provenance}
            for market, previous in tuple(self.snapshots.items()):
                status = statuses.get(previous.reference_epic)
                if status and status != previous.market_status:
                    self._refresh_market(market, self._now(), status=status)
            self._dirty = True

    def set_watch(self, value: object) -> None:
        if not isinstance(value, MarketWatchSnapshot):
            return
        self._watch = value
        materials = material_news_ids(value, self._now())
        if materials - self._materials:
            self._revision += 1
            self._cached = None
            self.refusals.clear()
            if self._research:
                self._research.cancelled.set()
            self._end_assisted("MATERIAL_CONTEXT_CHANGED")
            self.analysis = None
            self._prioritize_research(self._now(), "événement matériel à vérifier")
            self.status = "Information récente · scénario à réexaminer"
        self._materials = materials
        self._dirty = True

    def source_health(self, market: CanonicalUnderlyingId, at: datetime) -> dict[str, int]:
        return watch_health(self._watch, market, at)

    def set_reference_coverage(self, coverage: dict[str, tuple[str, str]]) -> None:
        self.coverage = dict(coverage)
        for epic, (price, _) in coverage.items():
            if price != "demandé":
                self.quotes.pop(epic, None)
        self._dirty = True

    def ingest_quote(self, value: object) -> None:
        if self._session is None or not self.enabled or not isinstance(value, Quote):
            return
        now = self._now()
        quote = exact_stream_quote(value, now)
        prior = self.quotes.get(value.epic)
        if quote is not None and prior and quote.observed_at_utc < prior.observed_at_utc:
            self.quote_refusals[value.epic] = "Mise à jour plus ancienne ignorée"
            return
        if not quote or quote.delayed:
            reason = (
                "Instantané initial" if value.snapshot else "Flux différé" if value.delayed else
                "Bid absent" if value.bid is None else "Ask absent" if value.offer is None else
                "Cours ou horodatage incohérent"
            )
            self.quote_refusals[value.epic] = reason
            self.quotes.pop(value.epic, None)
        else:
            self.quotes[value.epic] = quote
            self.quote_refusals.pop(value.epic, None)
        if not self._stream_live:
            return
        for market, epic in self.references:
            if epic == value.epic and market in self.snapshots:
                self._refresh_market(market, now, status=value.market_state)
                if quote and not quote.delayed:
                    self._observe_impulse(market, quote, now)

    def _observe_impulse(
        self, market: CanonicalUnderlyingId, quote: MarketQuote, now: datetime,
    ) -> None:
        snapshot = self.snapshots[market]
        minute = snapshot.horizon("M1")
        if (
            not quote.is_fresh_at(now) or not minute.candles or minute.atr is None
            or minute.atr <= 0 or "REFERENCE_HISTORY_STALE" in snapshot.missing
        ):
            return
        last = minute.candles[-1]
        bucket = int(last.timestamp.timestamp()) // 300
        move = abs(quote.price(snapshot.price_basis) - last.close)
        if (
            move >= minute.atr * _IMPULSE_ATR_MULTIPLE
            and self._motion_episodes.get(market) != bucket
        ):
            self._motion_episodes[market] = bucket
            self._prioritize_research(now, f"mouvement inhabituel sur {market.value}")

    def _prioritize_research(self, now: datetime, reason: str) -> None:
        can_retry_at = self._last_request + _RETRY if self._last_request is not None else now
        next_attempt = max(now, can_retry_at)
        if self._next_automatic is None or next_attempt <= self._next_automatic:
            self._next_automatic = next_attempt
            self._research_reason = reason

    def terms(self) -> dict:
        return terms_by_market(
            self.config, self.catalogue, self.quotes if self._stream_live else {}, self._currency,
            environment=IGEnvironment(self._session[1]) if self._session else None,
            followed=self.followed, account_type=self._account_type,
        )

    def simulation(self, plan: MarketPlan, contracts: tuple):
        from trading_ig_assistant.services.market_plan_simulation import (
            simulate_plan,
            simulation_portfolio,
        )

        snapshot = self.snapshots[plan.market]
        return simulate_plan(
            plan, snapshot, tuple(c for c in contracts if c.epic in self.followed),
            portfolio=simulation_portfolio(self._equity, self._currency),
            as_of_utc=max(snapshot.as_of_utc, self._now()),
        )

    def analyze_now(self) -> None:
        if not self.can_analyze:
            return
        self._pending_origin = AnalysisOrigin.MANUAL
        if self.snapshots:
            self._start_research(self._now(), AnalysisOrigin.MANUAL)
        else:
            self._next_read = self._now()
            self.status = "Manuel · préparation des séries IG"
        self._dirty = True
        self._publish()

    def close(self) -> bool:
        self._closing = True
        self._timer.stop()
        self._cancel_research()
        if self._archive or self._research:
            return False
        if self._pending:
            self._start_archive(read_minutes=False)
            return False
        return True

    def _cancel_research(self) -> None:
        self._cached = None
        self._pending_origin = None
        if self._research is not None:
            self._research.cancelled.set()
        self.analysis = None
        self.assisted.clear()
        self.refusals.clear()

    def _tick(self) -> None:
        now = self._now()
        if self._watch and material_news_ids(self._watch, now) != self._materials:
            self.set_watch(self._watch)
        if self._cached and not timedelta() <= now - self._cached[0] < _REFRESH:
            self._cached = None
            self.status = "Recherche expirée · Relance disponible"
            self._dirty = True
        if self._archive is None and (
            self._pending or not self._activity_loaded
            or (
                self.enabled
                and self._session is not None
                and (self._next_read is None or now >= self._next_read)
            )
        ):
            read = (
                self.enabled
                and self._session is not None
                and (self._next_read is None or now >= self._next_read)
            )
            self._start_archive(read_minutes=read)
            if read:
                self._next_read = now + timedelta(seconds=20)
        if not self.enabled or self._session is None:
            self._publish()
            return
        for market in self.snapshots:
            self._refresh_market(market, now)
        if self.analysis and self.last_success and now - self.last_success >= _REFRESH:
            # At 15 minutes the local entry is closed. Retain the dated thesis for
            # consultation, without carrying forward its alert or a stale priority.
            deadline = max(
                (p.expires_at_utc for plans in self.assisted.values() for p in plans),
                default=self.last_success + _REFRESH,
            )
            if self.analysis.priority_market is not None:
                self.analysis = replace(self.analysis, priority_market=None)
            if now >= deadline:
                self.analysis = None
                self.refusals.clear()
                self._end_assisted("PLAN_EXPIRED")
                if self.status.startswith("Analyse OpenAI validée"):
                    self.status = "Analyse expirée · Relance disponible"
            elif self.status.startswith("Analyse OpenAI validée"):
                self.status = "Fenêtre d’entrée expirée · thèse conservée pour consultation"
            self._dirty = True
        if (
            self.snapshots
            and self._research is None
            and (
                self._pending_origin
                or (
                    self.can_analyze
                    and self._preferences.market_plans_automatic
                    and self.next_automatic is not None and now >= self.next_automatic
                    and (
                        self._materials
                        or any(quote.is_fresh_at(now) for quote in self.quotes.values())
                    )
                )
            )
        ):
            self._start_research(now, self._pending_origin or AnalysisOrigin.AUTOMATIC)
        self._publish()

    def _publish(self) -> None:
        if self._dirty:
            active = sorted(
                (p for states in (self.assisted, self.plans)
                 for plans in states.values() for p in plans
                 if p.decision is MarketPlanDecision.ACTIVE and p.entry_until_utc > self._now()),
                key=lambda p: (p.evaluated_at_utc or p.created_at_utc, p.plan_id), reverse=True,
            )
            labels = {}
            for p in active:
                key = (p.market, p.side)
                if key not in labels or p.origin == "ai":
                    side = "Achat" if p.side is SignalSide.BUY else "Vente"
                    labels[key] = (
                        f"{p.market.value} {side} "
                        f"({'IA' if p.origin == 'ai' else 'technique'} v{p.revision}, "
                        f"{(p.evaluated_at_utc or p.created_at_utc):%H:%M:%S UTC})"
                    )
            self.active_alerts.emit(
                " · ".join(labels.values()) if self.enabled and not self._closing else ""
            )
            self._dirty = False
            self.changed.emit()

    def _start_archive(self, *, read_minutes: bool) -> None:
        worker = _ArchiveWorker(
            candle_repo=self._candle_repo,
            journal=self._journal,
            session=self._session,
            references=self.references,
            read_minutes=read_minutes,
            recover=self._recover,
            pending=tuple(self._pending),
            activity_journal=self._activity_journal if not self._activity_loaded else None,
            parent=self,
        )
        self._pending.clear()
        self._archive = worker
        worker.finished.connect(self._finish_archive)
        worker.start()

    def _finish_archive(self) -> None:
        worker, self._archive = self._archive, None
        if worker is None:
            return
        if (worker.limit == self._preferences.ai_daily_limit and worker.allowance is not None
                and worker.budget_serial == self._budget_serial):
            self._allowance = worker.allowance
        if worker.activity_journal is not None:
            self._activity_loaded = True
            self._merge_openai_activity(worker.activity)
        if worker.write_failed:
            if not self._closing:
                self._pending[:0] = worker.pending
            self.journal_status = "Journal des plans indisponible"
        elif worker.pending:
            self.journal_status = ""
        if self._closing:
            worker.deleteLater()
            self._finish_close()
            return
        if (worker.session == self._session and worker.read_minutes and self.enabled
                and worker.read_serial == self._read_serial):
            if worker.read_failed:
                self.journal_status = "Séries locales indisponibles · nouvelle lecture programmée"
            else:
                self._recover = False
            self.outcomes.update(worker.outcomes)
            self._accept_minutes(worker.minutes, worker.previous)
        worker.deleteLater()
        self._dirty = True

    def _accept_minutes(
        self,
        minutes: dict[CanonicalUnderlyingId, tuple[Candle, ...]],
        previous: tuple[MarketPlan, ...],
    ) -> None:
        at = self._now()
        if self.status == "En attente des données IG" and any(minutes.values()):
            self.status = "Analyse technique locale · recherche OpenAI disponible sur demande"
        for market, epic in self.references:
            if market not in minutes and market in self.snapshots:
                continue
            if market in self.snapshots and minutes.get(market) == self._minutes.get(market):
                continue
            recovered = tuple(
                plan for plan in previous if plan.market is market and plan.origin == "technical"
            )
            if recovered:
                self.plans[market] = recovered
                self._alerted.update(plan.plan_id for plan in recovered if plan.trigger_confirmed)
            watch, coverage, events = watch_inputs(self._watch, market, at)
            row = next((item for item in self.catalogue if item.epic == epic), None)
            snapshot = build_market_snapshot(
                market=market,
                reference_epic=epic,
                as_of_utc=at,
                m1_candles=minutes.get(market, ()),
                quote=self.quotes.get(epic) if self._stream_live else None,
                sources=tuple(item.item_id for item in events[:8]),
                sentiment=watch,
                news_coverage_current=coverage,
                market_status=row.status if row else None,
            )
            self.snapshots[market] = snapshot
            self._minutes[market] = minutes.get(market, ())
            self._refresh_market(market, at, rebuild=True)

    def _refresh_market(
        self,
        market: CanonicalUnderlyingId,
        at: datetime,
        *,
        status: str | None = None,
        rebuild: bool = False,
    ) -> None:
        previous_snapshot = self.snapshots[market]
        sentiment, coverage, _events = watch_inputs(self._watch, market, at)
        context = "WATCH_UNAVAILABLE"
        if (sentiment is not None
                and timedelta() <= at - sentiment.as_of_utc < timedelta(seconds=30)):
            if sentiment.contradictory:
                context = "WATCH_CONTRADICTORY"
            elif sentiment.bias in (DirectionalBias.BULLISH, DirectionalBias.BEARISH):
                context = "WATCH_DIRECTIONAL"
            elif coverage and (sentiment.score == 0 or not sentiment.evidence):
                context = "WATCH_CALM"
            else:
                context = "WATCH_DIRECTION_UNKNOWN"
        else:
            sentiment = None
        old_history = previous_snapshot.horizon("M1").candles
        stale = not old_history or at - old_history[-1].timestamp > timedelta(minutes=3)
        missing = tuple(
            code
            for code in previous_snapshot.missing
            if code
            not in (
                "REFERENCE_HISTORY_STALE",
                "REFERENCE_QUOTE_UNAVAILABLE",
            )
        )
        if stale:
            missing += ("REFERENCE_HISTORY_STALE",)
        quote = self.quotes.get(previous_snapshot.reference_epic) if self._stream_live else None
        if quote is None or not quote.is_fresh_at(at):
            missing += ("REFERENCE_QUOTE_UNAVAILABLE",)
        key = sha256(repr((previous_snapshot.snapshot_id, at, quote)).encode()).hexdigest()[:32]
        snapshot = replace(
            previous_snapshot,
            snapshot_id=key,
            as_of_utc=at,
            quote=quote,
            missing=missing,
            market_status=status or previous_snapshot.market_status,
            context_reason=context,
            event_risk=sentiment.event_risk if sentiment else EventRisk.UNKNOWN,
            next_event=sentiment.next_event if sentiment else None,
            hold_until_utc=sentiment.hold_until_utc if sentiment else None,
            last_hold_end_utc=sentiment.last_hold_end_utc if sentiment else None,
        )
        technical = self._update_plans(market, self.plans, snapshot)
        if rebuild:
            built = build_market_plans(snapshot, technical)
            self._record(built, technical, snapshot)
            kept = {plan.plan_id for plan in built}
            retired = tuple(
                replace(
                    plan, decision=MarketPlanDecision.DISCARDED, reason="STRUCTURE_REVISED",
                    revision=plan.revision + 1, evaluated_at_utc=at, economics=None,
                    snapshot_id=snapshot.snapshot_id,
                )
                for plan in technical if plan.plan_id not in kept
                and plan.decision is not MarketPlanDecision.DISCARDED
            )
            self._record(retired, technical, snapshot)
            self.plans[market] = built
        self._update_plans(market, self.assisted, snapshot)
        self.snapshots[market] = snapshot
        self._dirty = True

    def _update_plans(
        self,
        market: CanonicalUnderlyingId,
        states: dict[CanonicalUnderlyingId, tuple[MarketPlan, ...]],
        snapshot: MarketSnapshot,
    ) -> tuple[MarketPlan, ...]:
        previous = states.get(market, ())
        updated = discard_opposed_plans(
            tuple(update_market_plan(plan, snapshot) for plan in previous), snapshot,
        )
        self._record(updated, previous, snapshot)
        states[market] = updated
        return updated

    def _record(
        self,
        plans: tuple[MarketPlan, ...],
        previous: tuple[MarketPlan, ...],
        snapshot: MarketSnapshot,
    ) -> None:
        scope = _journal_scope(self._session)
        prior = {item.plan_id: item for item in previous}
        for plan in plans:
            before = prior.get(plan.plan_id)
            if plan.snapshot_id != snapshot.snapshot_id or (
                before is not None
                and (
                    before.revision,
                    before.decision,
                    before.reason,
                )
                == (plan.revision, plan.decision, plan.reason)
            ):
                continue
            self._pending.append(plan_event(scope, plan, snapshot))
            if before is not None and plan.decision is MarketPlanDecision.DISCARDED:
                self._pending.append(outcome_event(scope, plan, snapshot, outcome=plan.reason))
            if plan.decision is MarketPlanDecision.ACTIVE and plan.plan_id not in self._alerted:
                self._alerted.add(plan.plan_id)
                side = "Achat" if plan.side is SignalSide.BUY else "Vente"
                self.alert.emit(
                    f"{plan.market.value} · {side} · v{plan.revision} "
                    f"· confirmé à {snapshot.as_of_utc:%H:%M:%S UTC}"
                )
                if plan.origin == "technical":
                    self._prioritize_research(
                        snapshot.as_of_utc, f"déclenchement sur {plan.market.value}",
                    )

    def _end_assisted(self, reason: str) -> None:
        for market, plans in self.assisted.items():
            snapshot = self.snapshots.get(market)
            if snapshot is not None:
                at = self._now()
                current = replace(snapshot, as_of_utc=at)
                ended = tuple(
                    replace(
                        plan,
                        decision=MarketPlanDecision.DISCARDED,
                        reason=reason,
                        revision=plan.revision + 1,
                        evaluated_at_utc=at,
                        economics=None,
                        snapshot_id=current.snapshot_id,
                    )
                    for plan in plans
                    if plan.decision is not MarketPlanDecision.DISCARDED
                )
                self._record(ended, plans, current)
        self.assisted.clear()

    def _linked_quote(self, epic: str, now: datetime) -> dict | None:
        item = self.quotes.get(epic)
        if not self._stream_live or not item or not item.is_fresh_at(now):
            return None
        return {
            "epic": epic, "bid": str(item.bid), "ask": str(item.ask),
            "observed": item.observed_at_utc.isoformat(),
            "received": item.received_at_utc.isoformat(),
        }

    def _dossier(self, now: datetime, reason: str) -> tuple[dict, tuple[MarketSnapshot, ...]]:
        for market in self.snapshots:
            self._refresh_market(market, now)
        snapshots = tuple(
            self.snapshots[market] for market, _ in self.references if market in self.snapshots
        )
        terms = self.terms()
        rows = []
        sources = {}
        for snapshot in snapshots:
            market = snapshot.market
            _sentiment, _coverage, items = watch_inputs(self._watch, market, now)
            records = tuple(
                entry for item in select_market_sources(market, items, now)
                if (entry := source_entry(item))
            )
            sources.update({entry["source_id"]: entry for entry in records})
            rows.append(
                dossier_market(snapshot, self.plans.get(market, ()), terms.get(market, ()), records)
            )
            rows[-1]["source_health"] = self.source_health(market, now)
        dossier = {
            "as_of_utc": now.isoformat(), "analysis_trigger": reason,
            "markets": sorted(rows, key=lambda row: row["market"]),
            "sources": [sources[key] for key in sorted(sources)],
            "related": {
                "rates": None, "dollar_index": None,
                "eur_usd": self._linked_quote("CS.D.EURUSD.CEF.IP", now),
            },
        }
        return dossier, snapshots

    @QtCore.pyqtSlot(object)
    def _refresh_dossier(self, worker: _ResearchWorker) -> None:
        try:
            if (
                worker is not self._research or worker.cancelled.is_set() or self._closing
                or worker.session != self._session or self._revision != worker.revision
                or self._clock() >= worker.deadline
            ):
                return
            self._read_serial += 1
            self._accept_minutes(worker.minutes, ())
            now = self._now()
            worker.dossier, worker.snapshots = self._dossier(
                now, str(worker.dossier["analysis_trigger"]),
            )
            worker.refreshed = True
            label = "Manuel" if worker.origin is AnalysisOrigin.MANUAL else "Automatique"
            self.status = f"{label} · synthèse des cinq marchés en cours"
            self._dirty = True
            self._publish()
        except Exception:
            self.status = "Dossier technique indisponible"
        finally:
            worker.rebuilt.set()

    def _start_research(self, now: datetime, origin: AnalysisOrigin) -> None:
        manual = origin is AnalysisOrigin.MANUAL
        reason = "analyse demandée" if manual else self._research_reason
        self._pending_origin = None
        dossier, snapshots = self._dossier(now, reason)
        if self._cached and not timedelta() <= now - self._cached[0] < _REFRESH:
            self._cached = None
        worker = _ResearchWorker(
            dossier=dossier,
            origin=origin, clock=self._clock, cached=self._cached if manual else None,
            candle_repo=self._candle_repo,
            web_timeout=self._preferences.market_plans_web_timeout_seconds,
            synthesis_timeout=self._preferences.market_plans_synthesis_timeout_seconds,
            snapshots=snapshots,
            session=self._session,
            revision=self._revision,
            limit=self._preferences.ai_daily_limit,
            model=self._preferences.market_plans_model,
            budget=self._budget,
            key_reader=self._key_reader,
            analyzer=self._analyzer,
            now=self._now,
            parent=self,
        )
        self._research = worker
        if not manual:
            self._last_request = now
            self._research_reason = "cycle"
            self._next_automatic = now + _RETRY
        self.status = ("Manuel" if manual else "Automatique") + f" · {worker.phase} en cours"
        worker.rebuild.connect(self._refresh_dossier, QtCore.Qt.QueuedConnection)
        self._dirty = True
        worker.finished.connect(self._finish_research)
        worker.start()

    def _finish_research(self) -> None:
        worker, self._research = self._research, None
        if worker is None:
            return
        now = self._now()
        elapsed = self._clock() - worker.started
        current = (
            not self._closing and self.enabled and worker.session == self._session
            and not worker.cancelled.is_set() and worker.revision == self._revision
        )
        applicable = (
            current and 0 <= elapsed < _MAX_ANALYSIS_LATENCY.total_seconds()
            and timedelta(0) <= now - worker.started_at < _MAX_ANALYSIS_LATENCY
        )
        retained = 0
        if worker.allowance is not None and worker.limit == self._preferences.ai_daily_limit:
            # An archive read started during the lease can finish after the unused
            # synthesis unit has been returned. Never overwrite the settled balance.
            self._budget_serial += 1
            self._allowance = worker.allowance
        if worker.analysis is not None and worker.received is not None:
            self._pending.append(
                analysis_event(
                    _journal_scope(worker.session),
                    worker.analysis,
                    worker.snapshots,
                    received_at_utc=worker.received,
                    status="ready" if applicable else "late",
                )
            )
            if applicable:
                self._end_assisted("ANALYSIS_REVISED")
                self.analysis = worker.analysis
                self.last_success = worker.received
                self._cached = None
                if worker.origin is AnalysisOrigin.AUTOMATIC and self._research_reason == "cycle":
                    self._next_automatic = worker.received + _REFRESH
                for market in self.snapshots:
                    self._refresh_market(market, now)
                dated = dict(self.snapshots)
                self.refusals = {}
                self.assisted = research_hypotheses(
                    worker.analysis,
                    worker.dossier,
                    dated,
                    now, refusals=self.refusals,
                )
                for market, plans in self.assisted.items():
                    self._record(plans, (), dated[market])
                    retained += sum(p.decision is not MarketPlanDecision.DISCARDED for p in plans)
                count = (
                    f"{retained} hypothèses retenues à réception" if retained > 1
                    else "1 hypothèse retenue à réception" if retained else "0 plan exploitable"
                )
                self.status = "Analyse OpenAI validée · " + count
                if not retained:
                    self.status += " · voir les motifs dans chaque fiche"
                if worker.research and not worker.research[1].sources:
                    self.status += " · aucune citation Web, couverture incertaine"
            elif worker.session == self._session and worker.revision == self._revision:
                self.status = "Réponse tardive archivée · réexamen nécessaire"
        elif current:
            if not applicable:
                self.status = "Cycle expiré · Relance disponible"
            elif worker.lease and worker.lease.status is not AutoNewsReservation.RESERVED:
                self.status = worker.status
            else:
                self._cached = worker.research if (
                    worker.research and timedelta() <= now - worker.research[0] < _REFRESH
                ) else None
                suffix = "Couverture Web dégradée · Relance disponible"
                if self._cached:
                    suffix = f"Reprise disponible · recherche du {self._cached[0]:%d/%m %H:%M UTC}"
                self.status = f"{worker.status} · {suffix}"
        cycle = cycle_event(
            cycle_id=worker.cycle_id, origin=worker.origin.value, started_at_utc=worker.started_at,
            ended_at_utc=now, duration_seconds=round(elapsed, 3), phase=worker.phase,
            status=("cancelled" if not current else "expired" if not applicable else
                    "validated" if worker.analysis else "failed"),
            sent=worker.sent, model=worker.model,
            markets=tuple(s.market.value for s in worker.snapshots),
            retained=retained, cached_at=worker.cached[0] if worker.cached else None,
            refusals=tuple(
                f"{market.value}_{reason}" for market, reasons in self.refusals.items()
                for reason in reasons
            ) if applicable and worker.analysis else (),
        )
        self._pending.append(cycle)
        self._merge_openai_activity(tuple(
            item.with_cycle(cycle) for item in self.openai_activity
            if item.cycle_id == worker.cycle_id
        ))
        self._dirty = True
        worker.deleteLater()
        self._publish()
        self._finish_close()

    def _finish_close(self) -> None:
        if self._closing and self._archive is None and self._research is None:
            if self._pending:
                self._start_archive(read_minutes=False)
            else:
                self.ready_to_close.emit()


def _journal_scope(session: tuple[int, str, str] | None) -> str:
    return f"plans:{session[1]}:{session[2]}" if session else "plans:disconnected"
