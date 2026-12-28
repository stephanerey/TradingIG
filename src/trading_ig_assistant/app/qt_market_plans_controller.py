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
    MARKET_PLANS_PROMPT_VERSION,
    MARKET_PLANS_WEB_REQUEST_COST,
    MarketPlansAnalysis,
    analyze_market_plans,
)
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.market_plan_history import (
    RELATED_FIELDS,
    REPORT_LIFETIME,
    MarketResearchReport,
    historic_reports,
)
from trading_ig_assistant.app.projections.market_plan_inputs import (
    dossier_market,
    exact_stream_quote,
    material_news_ids,
    reference_order,
    revised_advice_markets,
    source_entry,
    terms_by_market,
    watch_health,
    watch_inputs,
)
from trading_ig_assistant.app.projections.market_plan_recommendation import (
    ResearchBinding,
    contract_key,
    research_hypotheses,
)
from trading_ig_assistant.app.qt_session_feed import SessionFeed
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_advice import QualifiedAdvice
from trading_ig_assistant.domain.market_data import (
    Candle,
    ChartPriceBasis,
    Quote,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.market_navigation import resolve_ig_display_reference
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
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.market_news_automation import (
    AutomaticMarketNewsBudget,
    AutoNewsReservation,
)
from trading_ig_assistant.services.market_news_relevance import independent_reference
from trading_ig_assistant.services.market_plan_advice import (
    DEMO_ADVICE_MARKETS,
    qualify_advice,
)
from trading_ig_assistant.services.market_plan_history_packet import (
    HISTORY_M1,
    add_reactions,
    price_history,
    summarize_history,
)
from trading_ig_assistant.services.market_plan_journal import (
    MarketPlanJournal,
    analysis_event,
    cycle_event,
    indicators_event,
    outcome_event,
    plan_event,
    review_event,
    simulation_event,
)
from trading_ig_assistant.services.market_plan_retry import ProviderPause
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
    discard_opposed_plans,
    update_market_plan,
)
from trading_ig_assistant.services.market_plan_simulation import (
    PlanSimulation,
    simulate_plan,
    simulation_portfolio,
)
from trading_ig_assistant.services.market_plan_sources import (
    select_market_sources,
    verification_leads,
)
from trading_ig_assistant.services.openai_activity import (
    OpenAIActivityJournal,
    OpenAIRequestActivity,
    failure_detail,
    provider_failure,
)
from trading_ig_assistant.services.openai_web_research import WebResearchResult
from trading_ig_assistant.services.session_advice import SessionInput
from trading_ig_assistant.services.session_history import SessionHistory
from trading_ig_assistant.v2.analysis import digest
from trading_ig_assistant.v2.analysis_book import AnalysisBook
from trading_ig_assistant.v2.analysis_packet import technical

_REFRESH = REPORT_LIFETIME
_RETRY = timedelta(minutes=5)
_MAX_PROVIDER_RETRY = timedelta(hours=1)
_RESUME_SYNTHESIS = "reprise unique de synthèse"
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
        self.cost = 1 if parent._cached else MARKET_PLANS_WEB_REQUEST_COST
        self.reports = None, None
        self.indicators = None
        self.indicators_failed = False
        # Snapshot on the Qt thread. V2 discards legacy plans in both
        # _accept_minutes and _finish_archive, including variant revisions.
        self.v2 = bool(parent.seance.v2_monitoring)
        self.series = dict(parent.seance._loaded) if read_minutes else {}
        self.measures = {}
        self.variants = {} if self.v2 else {
            epic: ref.market for epic in parent.followed
            if (ref := resolve_ig_display_reference(epic, parent.config.product_market_bindings))
            and ref.reference_epic != epic and epic not in parent.contract_snapshots
        }
        self.previous_variants: dict[str, tuple[MarketPlan, ...]] = {}
        self.allowance = None
        self.minutes: dict[CanonicalUnderlyingId, tuple[Candle, ...]] = {}
        self.outcomes: dict[CanonicalUnderlyingId, tuple[tuple[datetime, str], ...]] = {}
        self.previous: tuple[MarketPlan, ...] = ()
        self.receipts: dict[CanonicalUnderlyingId, tuple[JournalEvent, ...]] = {}
        self.write_failed = self.read_failed = False

    def run(self) -> None:
        try:
            self.allowance = self.budget.status(
                max_requests_per_day=self.limit, now_utc=self.budget_now,
                request_count=self.cost,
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
        for epic, history in self.series.items():
            try:
                self.measures[epic] = history.expiry, technical(history)["indicators"]
            except (ArithmeticError, KeyError, TypeError, ValueError):
                self.indicators_failed = True
        if self.recover:
            try:
                self.indicators = AnalysisBook.restore(
                    self.journal.recent_indicators(_journal_scope(self.session)), self.budget_now,
                )
            except Exception:
                self.indicators_failed = True
            try:
                self.reports = historic_reports(
                    self.journal.recent_analyses(_journal_scope(self.session)), self.budget_now,
                )
            except Exception:
                # A missing commentary must not interrupt technical data collection.
                self.reports = None, None
        try:
            if self.recover and not self.v2:
                self.previous = self.journal.recover(
                    _journal_scope(self.session),
                    tuple(market for market, _epic in self.references),
                    origins=("technical",),
                )
            for epic, market in self.variants.items():
                self.previous_variants[epic] = self.journal.recover(
                    _journal_scope(self.session) + ":variant:" + epic, (market,),
                    origins=("technical",),
                )
            for market, epic in self.references:
                self.minutes[market] = self.candle_repo.load_latest(
                    MarketCandleScope(environment, account, epic, ChartPriceBasis.BID),
                    limit=_M1_LOAD,
                )
                self.receipts[market] = self.journal.recent_simulations(
                    _journal_scope(self.session), market,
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
        self.journal = parent._budget_repository
        self.followed = parent.followed
        self.session_inputs = {}
        self.v2 = parent.seance.v2_monitoring
        self.session_analysis = self.v2 or parent.seance.active
        self.retrying = False
        self.v2_results = []
        self.previous_indicators = parent.v2_book.prior()
        self.scheduled_at = parent.next_automatic if origin is AnalysisOrigin.AUTOMATIC else None
        self.transmissions = {}
        self.minutes = {}
        self.rebuilt = Event()
        self.refreshed = False
        self.sent = 0
        self.verification_keys: tuple[str, ...] = ()
        self.allowance = None
        self.lease = None
        self.limit, self.budget, self.key_reader = limit, budget, key_reader
        self.model = model
        self.analyzer, self.now = analyzer, now
        self.cancelled = Event()
        self.analysis: MarketPlansAnalysis | None = None
        self.received: datetime | None = None
        self.status = "Analyse suspendue"
        self.late = False
        self.failure_code = ""
        self.provider_failure = None

    def _allowed(self) -> bool:
        now = self.now()
        return (
            not self.cancelled.is_set() and self.clock() < self.deadline
            and (not self.cached or timedelta() <= now - self.cached[0] < _REFRESH)
            and (self.origin is AnalysisOrigin.MANUAL or now.date() == self.started_at.date())
            and timedelta() <= now - self.started_at < _MAX_ANALYSIS_LATENCY
        )

    def _capture(self, result: WebResearchResult) -> None:
        self.research = self.started_at, result

    def _capture_late(self, report: MarketPlansAnalysis) -> None:
        self.analysis, self.received = report, self.now()
        self.late = True

    def _dispatched(self, phase: str) -> None:
        self.sent += 1
        if self.lease is not None:
            self.lease.mark_sent()

    def _refresh(self) -> dict[str, object]:
        # Read closed bars off-thread. The GUI thread owns quotes, watch and plan revisions.
        self.phase = "Synthèse"
        if self.session and self._allowed():
            _, environment, account = self.session
            history = {}
            # V2 reads the exact per-contract series through SessionFeed at
            # rebuild time. Never reread the entire legacy M1 dossier for it.
            for snapshot in (() if self.v2 else self.snapshots):
                if not self._allowed():
                    break
                epic = snapshot.reference_epic
                bars = self.repository.load_latest(
                    MarketCandleScope(environment, account, epic, ChartPriceBasis.BID),
                    limit=HISTORY_M1,
                )
                self.minutes[snapshot.market] = bars[-_M1_LOAD:]
                history[epic] = bars
            if not self.v2 and environment == "demo":
                for epic in self.followed:
                    if epic in DEMO_ADVICE_MARKETS and epic not in history and self._allowed():
                        history[epic] = price_history(self.journal, account, epic, self.now())
            self.rebuild.emit(self)
            while self._allowed() and not self.rebuilt.wait(0.05):
                pass
        if not self.refreshed or not self._allowed():
            raise OpenAIContextProviderError("Cancelled", reason_code="AI_PLAN_CANCELLED")
        if self.session_analysis:
            return self.dossier
        # No GUI work here. All candles are closed by the newly dated dossier.
        stamp = datetime.fromisoformat(self.dossier["as_of_utc"])
        sources = self.dossier.get("sources", ())
        for row in self.dossier["markets"]:
            references = {ref["source_id"] for ref in row["events"]}
            for item in row["exact_history"]:
                epic = item["epic"]
                bars = history.get(epic, ())
                kind = "CHART_M1" if epic == row["reference_epic"] else "PRICE_M1"
                item.update(summarize_history(epic, bars, stamp, source=kind))
                add_reactions(item, bars, [s for s in sources if s["source_id"] in references])
        self.dossier["history_method"] = (
            "Fenêtres UTC observées, aucune séance attestée. Ouvertures des M1 en UTC. "
            "Indicateurs sur 200 bougies clôturées consécutives au maximum. MACD ligne, signal, "
            "histogramme. Supports et résistances sur les 20 bougies antérieures. "
            "Les variations mesurées depuis la clôture précédant une annonce restent descriptives."
        )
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
                    request_count=1 if self.cached else MARKET_PLANS_WEB_REQUEST_COST,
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
                on_research=self._capture, on_dispatch=self._dispatched, on_late=self._capture_late,
                refresh_dossier=self._refresh,
                **({"session_inputs": lambda: self.session_inputs,
                    "on_transmission": self.transmissions.update, "on_v2": self.v2_results.append,
                    "previous": self.previous_indicators, "now": self.now}
                   if self.session_analysis else {}),
            )
            self.received = self.now()
        except Exception as exc:
            self.failure_code = failure_detail(exc)
            self.provider_failure = provider_failure(exc)
            self.status = f"{self.phase} · {self.failure_code}"
        finally:
            if self.lease is not None:
                try:
                    self.lease.release()
                    self.allowance = self.budget.status(
                        max_requests_per_day=self.limit, now_utc=self.now(),
                        request_count=1 if self.research and self.research[1].sources
                        else MARKET_PLANS_WEB_REQUEST_COST,
                    )
                except Exception:
                    self.status = "Journal du budget automatique indisponible"


def _fact_limits(related: dict) -> tuple[str, ...]:
    return tuple(code for code in RELATED_FIELDS if related.get(code) is None)


def _scope_key(snapshots: tuple[MarketSnapshot, ...]) -> tuple:
    return tuple(sorted((s.market.value, s.reference_epic, s.price_basis.value) for s in snapshots))


def _budget_reason(reason: str) -> str:
    return {
        "disabled": "plafond nul",
        "insufficient_limit": "deux unités nécessaires",
        "daily_limit": "plafond quotidien atteint",
        "cooldown": "intervalle de cinq minutes",
        "duplicate": "recherche déjà réservée",
        "scheduled": "prochain créneau réservé aux Plans",
        "ready": "cycle programmé",
    }.get(reason, reason)


class MarketPlansController(QtCore.QObject):
    """Use immutable read projections and local calculations only."""

    changed = QtCore.pyqtSignal()
    alert = QtCore.pyqtSignal(str)
    active_alerts = QtCore.pyqtSignal(str)
    advice_changed = QtCore.pyqtSignal(object)
    v2_result = QtCore.pyqtSignal(object)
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
        eur_usd_reader: Callable[[int, str], DemoQuote | None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.config, self._candle_repo = config, candle_repo
        self.v2_book = AnalysisBook()
        self.v2_technical = {}
        self._reviewed: set[tuple[str, str]] = set()
        self._structure_seen = {}
        self._priority: dict[str, tuple[str, str, datetime]] = {}
        self._provider: ProviderPause | None = None
        self._provider_waiting = False
        self.seance = SessionFeed(self, getattr(getattr(candle_repo, "_store", None), "path", None))
        self.seance.changed.connect(self._session_changed)
        self._journal, self._budget_repository = MarketPlanJournal(journal), journal
        self._budget = AutomaticMarketNewsBudget(
            journal, priority_hours_utc=config.trading_preferences.plan_priority,
        )
        self._key_reader, self._now, self._analyzer = key_reader, now, analyzer
        self._clock = clock
        self._cached: tuple[datetime, WebResearchResult] | None = None
        self._cache_scope: tuple = ()
        self._automatic_pause: datetime | None = None
        self._synthesis_retry: datetime | None = None
        self._automatic_failure = ""
        self.last_report: MarketResearchReport | None = None
        self.late_report: MarketResearchReport | None = None
        self._allowance = None
        self._activity_journal = activity_journal
        self._eur_usd_reader = eur_usd_reader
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
        self.simulations: dict[str, PlanSimulation] = {}
        self.receipts: dict[CanonicalUnderlyingId, tuple[JournalEvent, ...]] = {}
        self.contract_snapshots: dict[str, MarketSnapshot] = {}
        self.contract_plans: dict[str, tuple[MarketPlan, ...]] = {}
        self.scanner_rows: dict = {}
        self._watch: MarketWatchSnapshot | None = None
        self._materials: frozenset[str] = frozenset()
        self._last_evidence: MarketWatchSnapshot | None = None
        self._searched_leads: dict[str, datetime] = {}
        self._revision = 0
        self.decision_advice: tuple[QualifiedAdvice, ...] = ()
        self._advice_issue = ""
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
        self._bindings: dict[str, ResearchBinding] = {}
        self.outcomes: dict[CanonicalUnderlyingId, tuple[tuple[datetime, str], ...]] = {}
        self.analysis: MarketPlansAnalysis | None = None
        self.last_success: datetime | None = None
        self.status = "En attente de la première analyse"
        self.journal_status = ""
        self._preferences = config.trading_preferences
        self._timer = QtCore.QTimer(self, interval=1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _session_changed(self):
        self._dirty = True

    @property
    def as_of_utc(self) -> datetime:
        return self._now()

    @property
    def fact_limits(self) -> tuple[str, ...]:
        # No approved feed carries a numeric rate or a dollar index. EUR/USD is
        # only available from the simultaneous IG quote, never a proxy for DXY.
        if self.last_report is not None:
            return self.last_report.fact_limits
        return _fact_limits(self._related(self._now()))

    @property
    def enabled(self) -> bool:
        return self._preferences.market_plans_enabled

    @property
    def observing(self) -> bool:
        return self.enabled or self.seance.v2_monitoring

    @property
    def can_analyze(self) -> bool:
        return (
            self.enabled
            and (not self._provider or self._now() >= self._provider.until)
            and not self._closing
            and self._session is not None
            and self._research is None
            and not self._pending_origin
            and (not self.seance.v2_monitoring or self.seance.active)
            and (not self.seance.engaged or self.seance.has_data)
        )

    @property
    def provider_status(self) -> str:
        if self._provider:
            failure = self._provider.failure
            codes = dict.fromkeys(filter(None, (failure.code, failure.error_type)))
            label = self._provider.label(self._now())
            return f"{label} · {' / '.join(codes)}" if codes else label
        if self._preferences.market_plans_automatic and self._allowance and (
            self._allowance.reason in ("daily_limit", "disabled", "insufficient_limit")
        ):
            return "Budget automatique local · " + _budget_reason(self._allowance.reason)
        return ""

    @property
    def next_automatic(self) -> datetime | None:
        if (
            not self.enabled or self._session is None
            or not self._preferences.market_plans_automatic
            or self._preferences.ai_daily_limit < MARKET_PLANS_WEB_REQUEST_COST
            or (self._provider and self._provider.stop)
        ):
            return None
        due = self._next_automatic
        if self._priority:
            due = self._last_request + _RETRY if self._last_request else self._now()
        elif (self.analysis and self.last_report
              and not self._research_reason.startswith("événement")):
            # A manual comparison can cover a pending automatic review. Never bill
            # twice for the same current report, or move the saved schedule.
            due = max(due or self._now(), self.last_report.expires_at_utc)
        if self._synthesis_retry:
            due = max(due or self._now(), self._synthesis_retry)
        elif self._automatic_pause:
            due = max(due or self._now(), self._automatic_pause)
        if self._provider:
            due = max(due or self._now(), self._provider.until)
        if self._allowance and self._allowance.next_utc:
            due = max(due or self._now(), self._allowance.next_utc)
        if self.seance.engaged:
            # Do not replace an already eligible slot by a moving wall-clock "now".
            check = self._now()
            deferred = self.seance.schedule(check)
            if deferred > check:
                due = max(due or check, deferred)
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
        if auto and self._synthesis_retry and not self._provider:
            reason = "Reprise unique de synthèse sous réserve de données fraîches et du budget"
        elif auto and self._automatic_pause and self._now() < self._automatic_pause:
            reason = f"{self._automatic_failure} · reprise au prochain créneau ou fait matériel"
        elif (
            auto and self._session and self.next_automatic
            and self.next_automatic <= self._now() and not self._has_inputs(self._now())
        ):
            reason = "Attente de cotations récentes ou d’un événement matériel"
        due = self.next_automatic
        provider = self.provider_status
        return " · ".join(filter(None, (
            self.status, provider if provider not in self.status else "",
            mode, f"Quota auto restant {remaining}/{limit}", reason,
            self.seance.wait_reason if auto else "",
            f"Échéance {due:%d/%m %H:%M UTC}" if due and due > self._now() else "",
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
            previous.tavily_enabled, previous.x_enabled,
            previous.market_plans_model, previous.market_plans_automatic,
            previous.market_plans_web_timeout_seconds,
            previous.market_plans_synthesis_timeout_seconds, previous.plan_priority,
            previous.session_hours, previous.idea_families,
        ) != (
            preferences.market_plans_enabled,
            preferences.ai_daily_limit,
            preferences.public_watch,
            preferences.tavily_enabled, preferences.x_enabled,
            preferences.market_plans_model, preferences.market_plans_automatic,
            preferences.market_plans_web_timeout_seconds,
            preferences.market_plans_synthesis_timeout_seconds, preferences.plan_priority,
            preferences.session_hours, preferences.idea_families,
        ):
            self._budget = AutomaticMarketNewsBudget(
                self._budget_repository, priority_hours_utc=preferences.plan_priority,
            )
            self._revision += 1
            self._cancel_research()
            if not self.seance.v2_monitoring:
                self.seance.reset()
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
        self.seance.reset()
        self.v2_book = AnalysisBook()
        self.v2_technical.clear()
        self._reviewed.clear()
        self._structure_seen.clear()
        self._priority.clear()
        self._session = session
        self._materials = frozenset()
        self._last_evidence = None
        self._searched_leads.clear()
        self._set_advice(())
        self.last_report = self.late_report = None
        self.simulations.clear()
        self.receipts.clear()
        self.scanner_rows.clear()
        self.contract_snapshots.clear()
        self.contract_plans.clear()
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
        if set(self.followed) != set(epics):
            if self.seance.v2_monitoring:
                self._drop_synthesis_retry()
                self._cached = None
            if self._research is not None:
                self._research.cancelled.set()
            self._set_advice(tuple(n for n in self.decision_advice if n.epic in epics))
        self._dirty |= self.followed != epics
        self.followed = epics
        for epic in (self.contract_snapshots.keys() | self.contract_plans.keys()) - set(epics):
            self.contract_snapshots.pop(epic, None)
            self.contract_plans.pop(epic, None)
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
            for epic, previous in tuple(self.contract_snapshots.items()):
                if statuses.get(epic) and statuses[epic] != previous.market_status:
                    self._refresh_contract(epic, self._now(), status=statuses[epic])
            self._dirty = True

    def set_watch(self, value: object) -> None:
        if not isinstance(value, MarketWatchSnapshot):
            return
        self._watch = value
        self._dirty = True
        if not value.running or value.error:
            # An interruption is not a correction. The same facts on recovery
            # must not retire a still-current opinion or start a duplicate search.
            return
        now = self._now()
        materials = material_news_ids(value, now)
        changed = materials - self._materials
        cited = {
            key for note in self.decision_advice if note.status == "QUALIFIED"
            for key in note.source_ids
        }
        if self._research:
            cited.update(s["source_id"] for s in self._research.dossier.get("sources", ()))
        affected = revised_advice_markets(self._last_evidence, value, cited, now)
        self._last_evidence = value
        if changed or affected:
            self._revision += 1
            affected.update(
                market.value for market in CanonicalUnderlyingId
                if material_news_ids(value, now, market=market) & changed
            )
            self._set_advice(tuple(
                note if note.market not in affected else replace(
                    note, status="REVISED", view="NO_EDGE", expires_at_utc=self._now(),
                    reason="Fait nouveau · réexamen nécessaire",
                ) for note in self.decision_advice
            ))
            self._automatic_pause = None
            self._drop_synthesis_retry()
            self._retire_report("invalidated")
            self._cached = None
            self.refusals.clear()
            if self._research:
                self._research.cancelled.set()
            self._end_assisted("MATERIAL_CONTEXT_CHANGED")
            self.seance.reviews.clear()
            self.analysis = None
            self._prioritize_research(self._now(), "événement matériel à vérifier")
            self.status = "Information récente · scénario à réexaminer"
        self._materials = materials
        if self._new_leads(now):
            self._prioritize_research(now, "Information non confirmée à vérifier")

    def _new_leads(self, now: datetime) -> dict[str, dict]:
        if (
            not self._session or self._session[1] != "demo"
            or not self._watch or not self._watch.running or self._watch.error
        ):
            return {}
        return {
            key: row for key, row in verification_leads(self._watch.events, now).items()
            if key not in self._searched_leads
        }

    def source_health(self, market: CanonicalUnderlyingId, at: datetime) -> dict[str, int]:
        return watch_health(self._watch, market, at)

    def set_reference_coverage(self, coverage: dict[str, tuple[str, str]]) -> None:
        self.coverage = dict(coverage)
        for epic, (price, _) in coverage.items():
            if price != "demandé":
                self.quotes.pop(epic, None)
        self._dirty = True

    def ingest_quote(self, value: object) -> None:
        if self._session is None or not self.observing or not isinstance(value, Quote):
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
        if value.epic in self.followed and value.market_state:
            self.seance.market_states[value.epic] = value.market_state
        if quote and not quote.delayed or value.market_state:
            self.seance.quote(value.epic, now)
        if not self.enabled:
            return
        if value.epic in self.contract_snapshots:
            self._refresh_contract(value.epic, now, status=value.market_state)
        for market, epic in self.references:
            if epic == value.epic and market in self.snapshots:
                self._refresh_market(market, now, status=value.market_state)
                if quote and not quote.delayed:
                    self._observe_impulse(market, quote, now)

    def set_scanner(self, scanner) -> None:
        if self._session and scanner.generation_id == self._session[0]:
            self.scanner_rows = {
                row.reference_epic: row for row in (*scanner.rows, *scanner.execution_rows)
            }
            self._dirty = True

    def ingest_contract_minutes(self, generation: int, epic: str, minutes: tuple[Candle, ...]):
        """A variant uses its own closed BID series. Its plans never feed reference alerts."""
        if (
            not self.enabled or not self._session or self._session[0] != generation
            or epic not in self.followed
        ):
            return
        ref = resolve_ig_display_reference(epic, self.config.product_market_bindings)
        if ref is None or ref.reference_epic == epic:
            return
        at = self._now()
        sentiment, coverage, events = watch_inputs(self._watch, ref.market, at)
        row = next((r for r in self.catalogue if r.epic == epic), None)
        self.contract_snapshots[epic] = build_market_snapshot(
            market=ref.market, reference_epic=epic, as_of_utc=at,
            m1_candles=minutes[-_M1_LOAD:],
            quote=self.quotes.get(epic) if self._stream_live else None,
            sources=tuple(item.item_id for item in events[:8]),
            sentiment=sentiment, news_coverage_current=coverage,
            market_status=row.status if row and row.status_provenance else None,
        )
        self._refresh_contract(epic, at, rebuild=True)

    def _refresh_contract(
        self, epic: str, now: datetime, *, status: str | None = None, rebuild: bool = False,
    ) -> None:
        snapshot = self._refresh_snapshot(self.contract_snapshots[epic], now, status)
        if self.seance.v2_monitoring:
            self.contract_snapshots[epic] = snapshot
            self._dirty = True
            return
        previous = self.contract_plans.get(epic, ())
        plans = build_market_plans(snapshot, previous) if rebuild else discard_opposed_plans(
            tuple(update_market_plan(plan, snapshot) for plan in previous), snapshot,
        )
        self.contract_snapshots[epic] = snapshot
        self.contract_plans[epic] = plans
        self._record(plans, previous, snapshot, variant=True)
        self._dirty = True

    def _observe_impulse(
        self, market: CanonicalUnderlyingId, quote: MarketQuote, now: datetime,
    ) -> None:
        snapshot = self.snapshots[market]
        minute = snapshot.horizon("M5" if self.seance.v2_monitoring else "M1")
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

    def request_v2_review(self, epic: str, reason: str) -> None:
        """Mutualiser la prochaine analyse autorisée. Aucun appel réseau sur le tick."""
        if epic not in self.followed or not self.seance.active or self._closing:
            return
        if not self._preferences.market_plans_automatic or self._research:
            return
        now = self._now()
        self._next_automatic = max(now, self._last_request + _RETRY if self._last_request else now)
        self._research_reason = "événement · " + reason
        self._dirty = True

    def _trace_priority(self, key, now, cause, cycle=""):
        epic, reason, until = self._priority[key]
        self._pending.append(review_event(
            _journal_scope(self._session), key, now, epic=epic, reason=reason,
            until=until, due=self.next_automatic, cause=cause, cycle=cycle,
        ))
        self._dirty = True

    def _queue_priority(self, key, epic, reason, until, now):
        if (key, reason) in self._reviewed or epic not in self.followed:
            return
        self._reviewed.add((key, reason))
        self._priority[key] = epic, reason, until
        due = self.next_automatic
        if until <= now:
            cause = "Validité épuisée"
        elif self._provider and (self._provider.stop or now < self._provider.until):
            cause = self.provider_status
        elif self._allowance and self._allowance.reason != "ready":
            cause = "Budget automatique local · " + _budget_reason(self._allowance.reason)
        elif not due:
            cause = "Budget automatique local ou autorisation indisponible"
        elif due > now:
            cause = self.seance.wait_reason or "Intervalle de recherche"
        elif not self._has_inputs(now):
            cause = "Cours ou dossier à actualiser"
        else:
            cause = "Priorité au prochain dossier"
        self._trace_priority(key, now, cause)
        if until <= now:
            del self._priority[key]

    def _review_v2(self, now: datetime) -> None:
        if not self.seance.active or self._research or not self._preferences.market_plans_automatic:
            return
        if self.seance.v2_monitoring:
            for key, (epic, _, until) in tuple(self._priority.items()):
                if now >= until or epic not in self.followed:
                    self._trace_priority(key, now, "Validité épuisée ou favori retiré")
                    del self._priority[key]
            for request in self.v2_book.level_requests.values():
                epic = request["epic"]
                h = self.seance._loaded.get(epic)
                if (not h or (request["expiry"], request["basis"]) != (h.expiry, h.basis)
                        or not request["operation"] or len(request["evidence"]) != 1):
                    continue
                self._queue_priority(
                    request["request_id"], epic, "niveau demandé par GPT",
                    datetime.fromisoformat(request["until"]), now,
                )
            for epic, h in self.seance._loaded.items():
                if epic not in self.followed or self._structure_seen.get(epic, (None,))[0] is h:
                    continue
                levels = frozenset(
                    z.id for z in h.levels
                    if z.minutes == 15 and z.observed_utc and z.observed_utc <= now
                )
                previous = self._structure_seen.get(epic)
                self._structure_seen[epic] = h, levels
                if previous and previous[0].expiry == h.expiry and levels - previous[1]:
                    # The priority lasts only as long as this M15 close is fresh.
                    # It does not shorten or extend the local plan's lifetime.
                    close = max((b.end for b in h.bars if b.minutes == 15
                                 and b.end <= now and b.ready <= now), default=None)
                    if close:
                        for level in sorted(levels - previous[1]):
                            self._queue_priority(
                                digest([epic, h.expiry, h.basis, level]), epic,
                                "nouvelle structure M15", close + timedelta(minutes=15), now,
                            )
        for result in reversed(self.v2_book.history):
            for plan in result.plans:
                action = self.v2_book.get(plan.market, "action")
                if (not action or not action.valid(now) or action.revision != plan.revision
                        or plan.epic not in self.followed):
                    continue
                reason = "réexamen du plan" if now >= plan.review_at else ""
                quote = self.quotes.get(plan.epic)
                if not reason and quote and quote.is_fresh_at(now):
                    price = quote.bid if plan.steps[-1].side == "BID" else quote.ask
                    if abs(price-plan.steps[-1].threshold) <= quote.spread:
                        reason = "niveau à un spread"
                if reason and (plan.revision, reason) not in self._reviewed:
                    self._reviewed.add((plan.revision, reason))
                    self.request_v2_review(plan.epic, reason)

    def _prioritize_research(self, now: datetime, reason: str) -> None:
        # A price observation can retire or activate a plan locally. It cannot
        # shorten the research interval while the current comparison is valid.
        if self._research is not None and not self._research.cancelled.is_set():
            return
        if self.analysis is not None and self.last_success and now < self.last_success + _REFRESH:
            return
        can_retry_at = self._last_request + _RETRY if self._last_request is not None else now
        next_attempt = max(now, can_retry_at)
        if self._next_automatic is None or next_attempt <= self._next_automatic:
            self._next_automatic = next_attempt
            self._research_reason = reason

    def _demo_eur_usd(self) -> DemoQuote | None:
        if (
            self._eur_usd_reader and self._stream_live and self._currency == "EUR"
            and self._session and self._session[1] == "demo"
        ):
            return self._eur_usd_reader(self._session[0], self._session[2])
        return None

    def terms(self) -> dict:
        return terms_by_market(
            self.config, self.catalogue, self.quotes if self._stream_live else {}, self._currency,
            environment=IGEnvironment(self._session[1]) if self._session else None,
            followed=self.followed, account_type=self._account_type,
            eur_usd=self._demo_eur_usd(), as_of_utc=self._now(),
        )

    def simulation(self, plan: MarketPlan, contracts: tuple):
        snapshot = self.contract_snapshots.get(plan.reference_epic) or self.snapshots[plan.market]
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
        self.seance.close()
        self._timer.stop()
        self._cancel_research()
        if self._archive or self._research:
            return False
        if self._pending:
            self._start_archive(read_minutes=False)
            return False
        return True

    def _retire_report(self, status: str) -> None:
        if self.last_report and self.last_report.status == "ready":
            self.last_report = self.last_report.retired(status)

    def _remove_stale_priority(self, market: CanonicalUnderlyingId, at: datetime) -> None:
        if not self.analysis or self.analysis.priority_market != market.value:
            return
        plans = self.assisted.get(market, ())
        if any(plan.entry_until_utc > at and plan.decision is not MarketPlanDecision.DISCARDED
               for plan in plans):
            return
        if plans or any(reason in {
            "PLAN_EXPIRED", "ZONE_MISSING", "ZONE_DIRECTION_CHANGED", "STRUCTURE_REVISED",
            "CONTRACT_CHANGED", "MOVE_CONSUMED", "STRUCTURE_INVALIDATED",
            "EVENT_REASSESSMENT_REQUIRED", "OPPOSING_HYPOTHESIS_CONFIRMED",
        } for reason in self.refusals.get(market, ())):
            self.analysis = replace(self.analysis, priority_market=None)
            if self.last_report:
                self.last_report = replace(self.last_report, analysis=self.analysis)

    def _drop_synthesis_retry(self) -> None:
        if self._synthesis_retry:
            self._synthesis_retry = None
            if self._research_reason == _RESUME_SYNTHESIS:
                self._research_reason = "cycle"

    def _cancel_research(self) -> None:
        self._set_advice(())
        self._advice_issue = ""
        self._retire_report("invalidated")
        self._automatic_pause = None
        self._drop_synthesis_retry()
        self._cached = None
        self._pending_origin = None
        if self._research is not None:
            self._research.cancelled.set()
        self.analysis = None
        self.assisted.clear()
        self._bindings.clear()
        self.refusals.clear()

    def _has_inputs(self, now: datetime) -> bool:
        eligible = {epic for _market, epic in self.references}
        if self.seance.active:
            eligible.update(self.followed)
        if self._session and self._session[1] == "demo":
            eligible.update(epic for epic in self.followed if epic in DEMO_ADVICE_MARKETS)
        return bool(
            self._watch and self._watch.running and not self._watch.error and self._materials
        ) or (
            self._stream_live and any(
                (quote := self.quotes.get(epic)) and quote.is_fresh_at(now)
                for epic in eligible
            )
        ) or bool(self._new_leads(now))

    def _tick(self) -> None:
        now = self._now()
        waiting = bool(self._provider and self._provider.until > now)
        if waiting != self._provider_waiting:
            self._provider_waiting = waiting
            if self._provider and "HTTP 429" in self.status:
                self.status = self.provider_status
            self._dirty = True
        if self._automatic_pause and now >= self._automatic_pause:
            self._automatic_pause = None
            self._drop_synthesis_retry()
        self._sync_material_context(now)
        updated = tuple(
            replace(note, status="EXPIRED", view="NO_EDGE", reason="Avis expiré")
            if note.expires_at_utc <= now and note.status not in {"REVISED", "EXPIRED"}
            else note for note in self.decision_advice
        )
        self._set_advice(updated)
        if self._cached and not timedelta() <= now - self._cached[0] < _REFRESH:
            self._cached = None
            if self.status.startswith("Synthèse · ") and "Reprise disponible" in self.status:
                self.status = f"{self.status.split(' · Reprise')[0]} · Recherche Web expirée"
            self._dirty = True
        if self._synthesis_retry and (
            not self._cached or now + _MAX_ANALYSIS_LATENCY >= self._cached[0] + _REFRESH
        ):
            # Never turn an expired one-unit retry into a two-unit Web cycle.
            self._drop_synthesis_retry()
            self._dirty = True
        if self._archive is None and (
            self._pending or not self._activity_loaded
            or (
                self.observing
                and self._session is not None
                and (self._next_read is None or now >= self._next_read)
            )
        ):
            read = (
                self.observing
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
        for epic in self.contract_snapshots:
            self._refresh_contract(epic, now)
        self._review_v2(now)
        if self.analysis and self.last_success and now - self.last_success >= _REFRESH:
            self._retire_report("expired")
            self.analysis = None
            self.refusals.clear()
            self._end_assisted("PLAN_EXPIRED")
            if self.status.startswith("Analyse OpenAI validée"):
                self.status = "Analyse expirée · historique consultable"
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
                    and self._has_inputs(now)
                )
            )
        ):
            self._start_research(now, self._pending_origin or AnalysisOrigin.AUTOMATIC)
        self._publish()

    def _publish(self) -> None:
        if self._dirty:
            current_ids = {
                p.plan_id for states in (self.assisted, self.plans, self.contract_plans)
                for plans in states.values() for p in plans
            }
            for key in self.simulations.keys() - current_ids:
                del self.simulations[key]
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
                " · ".join(labels.values())
                if self.enabled and not self.seance.v2_monitoring and not self._closing else ""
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
        if (worker.session == self._session and worker.read_minutes and self.observing
                and worker.read_serial == self._read_serial):
            if worker.read_failed:
                self.journal_status = "Séries locales indisponibles · nouvelle lecture programmée"
            else:
                self._recover = False
            previous, late = worker.reports
            self.v2_technical = worker.measures
            if worker.indicators_failed:
                self.journal_status = "Indicateurs V2 partiellement indisponibles"
            elif worker.indicators is not None:
                # Reconcile a response delivered while the read worker was running.
                for result in self.v2_book.history:
                    worker.indicators.apply(result)
                worker.indicators.active = self.v2_book.active
                self.v2_book = worker.indicators
            self.last_report = self.last_report or previous
            self.late_report = self.late_report or late
            self.outcomes.update(worker.outcomes)
            for market, archived in worker.receipts.items():
                current = self.receipts.get(market, ())
                unique = {e.event_id: e for e in (*current, *archived)}
                self.receipts[market] = tuple(sorted(
                    unique.values(), key=lambda e: e.timestamp_utc, reverse=True,
                )[:8])
            for epic, previous_plans in worker.previous_variants.items():
                if not self.seance.v2_monitoring and epic in self.followed and previous_plans:
                    self.contract_plans.setdefault(epic, previous_plans)
            if self.enabled:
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
            if recovered and not self.seance.v2_monitoring:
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
        snapshot = self._refresh_snapshot(self.snapshots[market], at, status)
        self._apply_reference(market, at, snapshot, rebuild)

    def _refresh_snapshot(
        self, previous_snapshot: MarketSnapshot, at: datetime, status: str | None,
    ) -> MarketSnapshot:
        sentiment, coverage, _events = watch_inputs(self._watch, previous_snapshot.market, at)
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
        return snapshot

    def _apply_reference(
        self, market: CanonicalUnderlyingId, at: datetime, snapshot: MarketSnapshot, rebuild: bool,
    ) -> None:
        if self.seance.v2_monitoring:
            self.snapshots[market] = snapshot
            self._dirty = True
            return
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
        self._remove_stale_priority(market, at)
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
            tuple(self._evaluate(plan, snapshot) for plan in previous), snapshot,
        )
        self._record(updated, previous, snapshot)
        states[market] = updated
        return updated

    def _evaluate(self, plan: MarketPlan, snapshot: MarketSnapshot) -> MarketPlan:
        evaluated = update_market_plan(plan, snapshot)
        if plan.origin != "ai" or evaluated.decision is MarketPlanDecision.DISCARDED:
            return evaluated
        binding = self._bindings.get(plan.plan_id)
        if not binding or not binding.still_matches(self.plans.get(plan.market, ())):
            reason = "STRUCTURE_REVISED"
        elif binding.contract and not any(
            contract_key(term) == binding.contract for term in self.terms().get(plan.market, ())
        ):
            reason = "CONTRACT_CHANGED"
        else:
            return evaluated
        return replace(
            evaluated, decision=MarketPlanDecision.DISCARDED, reason=reason,
            review_when=("NEW_STRUCTURE",), revision=plan.revision + 1,
            economics=None, next_review_at_utc=None,
        )

    def _record(
        self,
        plans: tuple[MarketPlan, ...],
        previous: tuple[MarketPlan, ...],
        snapshot: MarketSnapshot,
        *, variant: bool = False,
    ) -> None:
        if self.seance.v2_monitoring:
            # Seul le bureau V2 suit les scénarios, alertes et simulations.
            return
        scope = _journal_scope(self._session)
        if variant:
            scope += ":variant:" + snapshot.reference_epic
        prior = {item.plan_id: item for item in previous}
        for plan in plans:
            before = prior.get(plan.plan_id)
            if plan.snapshot_id == snapshot.snapshot_id:
                self._price_activation(plan, before, snapshot)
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
            if variant:
                continue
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

    def _price_activation(
        self, plan: MarketPlan, before: MarketPlan | None, snapshot: MarketSnapshot,
    ) -> None:
        active = plan.decision is MarketPlanDecision.ACTIVE
        # The price still moves inside an episode. Only its first assessment enters the journal.
        contracts = self.terms().get(plan.market, ()) if active else ()
        result = simulate_plan(
            plan, snapshot, contracts, as_of_utc=snapshot.as_of_utc,
            portfolio=simulation_portfolio(self._equity, self._currency) if active else None,
        )
        self.simulations[plan.plan_id] = result
        if not active or not self._session or (
            before is not None and before.activation_count == plan.activation_count
        ):
            return
        event = simulation_event(_journal_scope(self._session), plan, snapshot, result)
        recent = self.receipts.get(plan.market, ())
        if all(e.event_id != event.event_id for e in recent):
            self.receipts[plan.market] = (event, *recent[:7])
            self._pending.append(event)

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
        self._bindings.clear()

    def _linked_quote(self, epic: str, now: datetime) -> dict | None:
        item = self.quotes.get(epic)
        if not self._stream_live or not item or not item.is_fresh_at(now):
            return None
        return {
            "epic": epic, "bid": str(item.bid), "ask": str(item.ask),
            "observed": item.observed_at_utc.isoformat(),
            "received": item.received_at_utc.isoformat(),
        }

    def _related(self, now: datetime) -> dict:
        return {
            "rates": None, "dollar_index": None,
            "eur_usd": self._linked_quote("CS.D.EURUSD.CEF.IP", now),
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
            records = []
            stats = {}
            for item in select_market_sources(market, items, now, stats=stats):
                if entry := source_entry(item):
                    if self.seance.v2_monitoring and entry.get("material"):
                        # source_id identifie une édition. L'identité de la veille reste stable.
                        entry["event_key"] = digest([item.item_id])
                    records.append(entry)
            sources.update({entry["source_id"]: entry for entry in records})
            rows.append(
                dossier_market(
                    snapshot, self.plans.get(market, ()), terms.get(market, ()), tuple(records),
                )
            )
            rows[-1]["source_health"] = self.source_health(market, now)
            if self.seance.v2_monitoring:
                n = len({r["source_id"] for r in rows[-1]["events"]})
                if stats["joints"] > n:
                    stats["motifs"]["serialisation"] = stats["joints"] - n
                stats.update(joints=n, exclus=stats["lus"]-n)
                rows[-1]["selection_stats"] = stats
            requested = [
                epic for epic in self.followed
                if self._session and self._session[1] == "demo"
                and DEMO_ADVICE_MARKETS.get(epic) == market.value
            ]
            rows[-1]["exact_history"] = [
                {"epic": epic, "executable_quote": self._linked_quote(epic, now)}
                for epic in sorted(set(requested)) or [snapshot.reference_epic]
            ]
        dossier = {
            "as_of_utc": now.isoformat(), "analysis_trigger": reason,
            "markets": sorted(rows, key=lambda row: row["market"]),
            "sources": [sources[key] for key in sorted(sources)],
            "related": self._related(now),
        }
        dossier["missing_related"] = list(_fact_limits(dossier["related"]))
        return dossier, snapshots

    @QtCore.pyqtSlot(object)
    def _refresh_dossier(self, worker: _ResearchWorker) -> None:
        try:
            self._sync_material_context(self._now())
            if (
                worker is not self._research or worker.cancelled.is_set() or self._closing
                or worker.session != self._session or self._revision != worker.revision
                or self._clock() >= worker.deadline
            ):
                return
            if not worker.v2:
                self._read_serial += 1
                self._accept_minutes(worker.minutes, ())
            now = self._now()
            worker.dossier, worker.snapshots = self._dossier(
                now, str(worker.dossier["analysis_trigger"]),
            )
            if worker.cached:
                worker.dossier["reused_research_at_utc"] = worker.cached[0].isoformat()
            if worker.session_analysis:
                worker.session_inputs = self.seance.inputs(now)
                if worker.retrying and not any(
                    (data.quote(now) or {}).get("fresh") for data in worker.session_inputs.values()
                ):
                    self.status = "Reprise annulée · cotation fraîche indisponible"
                    return
                for epic, (market, expiry) in self.seance._targets.items():
                    if market and market.value not in worker.session_inputs:
                        empty = SessionHistory(
                            epic, expiry, as_of_utc=now, issues=("Historique IG indisponible",),
                        )
                        worker.session_inputs[market.value] = SessionInput(
                            empty, None, None, None, None,
                        )
                if worker.v2:
                    prefs = self._preferences
                    for name in tuple(worker.session_inputs):
                        if (worker.origin is AnalysisOrigin.AUTOMATIC and
                            not prefs.session_open(name, now)):
                            del worker.session_inputs[name]
                            continue
                        if prefs.idea_families != ("breakout","retest","rebound"):
                            indicators = worker.previous_indicators.setdefault(name, {})
                            indicators["families"] = list(prefs.idea_families)
                if not worker.session_inputs:
                    self.status = "Pas de dossier de séance vérifié · synthèse annulée"
                    return
            worker.refreshed = True
            label = "Manuel" if worker.origin is AnalysisOrigin.MANUAL else "Automatique"
            subject = "marchés suivis" if worker.v2 else "cinq marchés"
            self.status = f"{label} · synthèse des {subject} en cours"
            self._dirty = True
            self._publish()
        except Exception:
            self.status = "Dossier technique indisponible"
        finally:
            worker.rebuilt.set()

    def _sync_material_context(self, now: datetime) -> None:
        if (
            self._watch and self._watch.running and not self._watch.error
            and material_news_ids(self._watch, now) != self._materials
        ):
            self.set_watch(self._watch)

    def _start_research(self, now: datetime, origin: AnalysisOrigin) -> None:
        self._sync_material_context(now)
        manual = origin is AnalysisOrigin.MANUAL
        if self._provider and (now < self._provider.until or (not manual and self._provider.stop)):
            self._pending_origin = None
            self.status = self.provider_status
            self._dirty = True
            return
        retrying = not manual and self._synthesis_retry is not None
        reason = "analyse demandée" if manual else self._research_reason
        if self._priority and not manual and not reason.startswith("événement"):
            reason = "événement · " + next(iter(self._priority.values()))[1]
        self._drop_synthesis_retry()
        self._pending_origin = None
        leads = self._new_leads(now)
        if leads and not manual:
            reason = "Information non confirmée à vérifier"
        dossier, snapshots = self._dossier(now, reason)
        if leads:
            dossier["verification_leads"] = list(leads.values())[:3]
        if self._cached and (
            leads or not timedelta() <= now - self._cached[0] < _REFRESH
            or self._cache_scope != _scope_key(snapshots)
            or self._cached[1].model != self._preferences.market_plans_model
        ):
            self._cached = None
        if self._cached:
            dossier["reused_research_at_utc"] = self._cached[0].isoformat()
        elif retrying:
            self.status = "Reprise annulée · recherche ou périmètre à renouveler"
            self._next_automatic = now + _RETRY
            self._dirty = True
            return
        worker = _ResearchWorker(
            dossier=dossier,
            origin=origin, clock=self._clock, cached=self._cached,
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
        worker.verification_keys = tuple(leads)[:3]
        worker.retrying = retrying
        worker.review_keys = tuple(self._priority)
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

    def _set_advice(self, notes: tuple[QualifiedAdvice, ...]) -> None:
        if notes != self.decision_advice:
            self.decision_advice = notes
            self.advice_changed.emit(notes)
            self._dirty = True

    def _advice_for(self, worker: _ResearchWorker) -> tuple[QualifiedAdvice, ...]:
        if (
            not worker.session or worker.session[1] != "demo"
            or worker.analysis is None or worker.received is None
            or worker.model != worker.analysis.model
            or worker.analysis.prompt_version != MARKET_PLANS_PROMPT_VERSION
        ):
            return ()
        return tuple(
            qualify_advice(
                advice=plan.advice, market=plan.market, epic=epic, session=worker.session,
                revision=worker.revision, model=worker.model,
                prompt_version=worker.analysis.prompt_version, dossier=worker.dossier,
                received_at_utc=worker.received, lifetime=_REFRESH,
            )
            for plan in worker.analysis.plans if plan.advice is not None
            for epic in dict.fromkeys(worker.followed)
            if epic in self.followed and DEMO_ADVICE_MARKETS.get(epic) == plan.market
        )

    @property
    def advice_issue(self) -> str:
        """Coverage hint only. A failed request never invalidates a current observation."""
        if self._advice_issue:
            return self._advice_issue
        if self._preferences.market_plans_automatic and (
            self._preferences.ai_daily_limit < MARKET_PLANS_WEB_REQUEST_COST
            or self._allowance and self._allowance.reason in (
                "disabled", "insufficient_limit", "daily_limit",
            )
        ):
            return "QUOTA"
        return "ABSENT"

    def _finish_research(self) -> None:
        worker, self._research = self._research, None
        if worker is None:
            return
        now = self._now()
        self._sync_material_context(now)
        elapsed = self._clock() - worker.started
        current = (
            not self._closing and self.enabled and worker.session == self._session
            and not worker.cancelled.is_set() and worker.revision == self._revision
        )
        applicable = (
            current and not worker.late and 0 <= elapsed < _MAX_ANALYSIS_LATENCY.total_seconds()
            and (not worker.cached or timedelta() <= now - worker.cached[0] < _REFRESH)
            and timedelta(0) <= now - worker.started_at < _MAX_ANALYSIS_LATENCY
        )
        retained = 0
        if worker.allowance is not None and worker.budget is self._budget:
            # An archive read started during the lease can finish after the unused
            # synthesis unit has been returned. Never overwrite the settled balance.
            self._budget_serial += 1
            self._allowance = worker.allowance
        elif worker.lease and worker.budget is not self._budget:
            # Settings changed while a phase was in flight. Any balance read
            # during the old lease may predate restitution of its unused phase.
            self._budget_serial += 1
            self._allowance = None
            self._next_read = now
        if current and worker.sent and worker.verification_keys:
            self._searched_leads = {
                key: at for key, at in self._searched_leads.items()
                if now - at < timedelta(days=1)
            }
            self._searched_leads.update(dict.fromkeys(worker.verification_keys, now))
        if current and worker.research:
            at, research = worker.research
            if (
                timedelta() <= now - at < _REFRESH and research.model == worker.model
                and research.sources
                and all(independent_reference(title, url) for url, title in research.sources)
            ):
                self._cached = at, research
                self._cache_scope = _scope_key(worker.snapshots)
        if worker.analysis is not None and worker.received is not None and (
            worker.received > now
            or any(s.as_of_utc > worker.received for s in worker.snapshots)
        ):
            # A local clock jump cannot authorize decisions or crash the Qt callback.
            worker.analysis = None
            worker.failure_code = "AI_PLAN_INVALID"
            worker.status = "Horodatage de la réponse incohérent"
        if current:
            self.seance.accept(worker, applicable)
            self._advice_issue = _advice_issue(worker, applicable)
        published = None
        for result in worker.v2_results:
            keep = applicable and result.received_at <= now
            delta = self.v2_book.apply(result, applicable=keep)
            self._pending.append(indicators_event(
                _journal_scope(worker.session), delta, worker.cycle_id, applied=keep,
            ))
            if keep:
                published = delta
        if worker.analysis is not None and worker.received is not None:
            notes = self._advice_for(worker) if applicable else ()
            limits = _fact_limits(worker.dossier["related"])
            report = MarketResearchReport(worker.analysis, worker.received, "ready", limits)
            self._pending.append(
                analysis_event(
                    _journal_scope(worker.session),
                    worker.analysis,
                    worker.snapshots,
                    received_at_utc=worker.received,
                    status="ready" if applicable else "late", fact_limits=limits,
                    advice=notes,
                )
            )
            if applicable:
                # A WAIT with no usable price plan can still change a DEMO decision.
                if worker.retrying or self._provider:
                    self._automatic_pause = None
                if self._provider and worker.origin is AnalysisOrigin.MANUAL:
                    self._research_reason = "cycle"
                self._set_advice(notes)
                self._end_assisted("ANALYSIS_REVISED")
                self.analysis = worker.analysis
                self.last_success = worker.received
                self.last_report = report
                self.refusals = {}
                if worker.origin is AnalysisOrigin.AUTOMATIC and self._research_reason == "cycle":
                    self._next_automatic = worker.received + _REFRESH
                for market in self.snapshots:
                    self._refresh_market(market, now)
                dated = dict(self.snapshots)
                self.assisted = {} if self.seance.v2_monitoring else research_hypotheses(
                    worker.analysis,
                    worker.dossier,
                    dated,
                    now, refusals=self.refusals, current_plans=self.plans,
                    current_terms=self.terms(), bindings=self._bindings,
                )
                for market, plans in self.assisted.items():
                    self._remove_stale_priority(market, now)
                    self._record(plans, (), dated[market])
                    retained += sum(p.decision is not MarketPlanDecision.DISCARDED for p in plans)
                count = (
                    f"{retained} hypothèses retenues à réception" if retained > 1
                    else "1 hypothèse retenue à réception" if retained else "0 plan exploitable"
                )
                self.status = "Analyse OpenAI validée · " + count
                if not retained:
                    self.status += " · voir les motifs dans chaque fiche"
                if published:
                    retained = len(published.plans)
                    self.status = (
                        f"Séance · {len(published.observations)} indicateurs · {retained} plan(s)"
                        f" · {len(published.errors)} diagnostic(s)"
                    )
                elif worker.session_inputs:
                    retained = sum(bool(r.advice.idea) for r in self.seance.reviews.values())
                    self.status = (f"Séance · {len(self.seance.reviews)} avis reçus · "
                                   f"{retained} scénario(s) de surveillance")
                if worker.research and not worker.research[1].sources:
                    self.status += " · aucune citation Web, couverture incertaine"
            elif worker.session == self._session and not self._closing:
                self.late_report = report.retired("late")
                if worker.revision == self._revision:
                    self.status = "Cycle expiré · Réponse tardive archivée · réexamen nécessaire"
                    if worker.failure_code:
                        self.status += " · " + worker.failure_code
        elif current:
            if not applicable:
                self.status = "Cycle expiré · Relance disponible"
                if worker.failure_code:
                    self.status += " · " + worker.failure_code
            elif worker.lease and worker.lease.status is not AutoNewsReservation.RESERVED:
                self.status = worker.status
            else:
                suffix = "Couverture Web dégradée · Relance disponible"
                if self._cached:
                    suffix = f"Reprise disponible · recherche du {self._cached[0]:%d/%m %H:%M UTC}"
                self.status = f"{worker.status} · {suffix}"
        if worker.provider_failure:
            # This restriction belongs to the provider, even if a new fact or
            # a local change invalidated the dossier while the call was running.
            self._provider = ProviderPause.after(
                worker.provider_failure, now, worker.phase, self._provider,
                cache_until=self._cached[0] + _REFRESH if self._cached else None,
            )
            # Keep the full provider deadline even when automatic retries stop.
            if not self._provider.stop and (
                self._provider.until > now + _MAX_PROVIDER_RETRY
                or (worker.v2 and self._provider.attempt > 1)
            ):
                self._provider = replace(
                    self._provider,
                    stop="automatique suspendu · vérifier le fournisseur avant un essai manuel",
                )
            self._provider_waiting = True
            if current:
                self.status = self.provider_status
                if (
                    worker.origin is AnalysisOrigin.AUTOMATIC and not self._provider.stop
                    and (not worker.v2 or (
                        applicable and worker.phase == "Recherche Web"
                        and not self._preferences.plan_priority
                    ))
                ):
                    self._research_reason = "reprise après limite de débit"
                    start = now if worker.v2 else worker.started_at
                    self._next_automatic = max(self._provider.until, start + _RETRY)
                    if worker.phase == "Synthèse":
                        self._synthesis_retry = self._next_automatic
        elif applicable and worker.analysis:
            self._provider = None
            self._provider_waiting = False
        if (
            current and worker.origin is AnalysisOrigin.AUTOMATIC and worker.sent
            and (not worker.provider_failure or (worker.v2 and worker.phase == "Synthèse"))
            and now.date() == worker.started_at.date()
            and (not applicable or not worker.analysis)
        ):
            # A billed failure cannot cause a retry loop on each new price. Only a
            # new scheduled cycle, UTC day or material observation can start another.
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            hours = self._preferences.plan_priority or ()
            # V2 unscheduled cycles wait two report periods on a failed or
            # ambiguous analysis. Configured UTC slots keep their full authority.
            if worker.v2 and not hours:
                self._automatic_pause = now + 2 * _REFRESH
            else:
                self._automatic_pause = next(
                    (midnight + timedelta(hours=h) for h in hours if h > now.hour),
                    midnight + timedelta(days=1, hours=hours[0] if hours else 0),
                )
            self._automatic_failure = worker.failure_code or "Cycle expiré"
            # Resume the synthesis once, never the Web request. The original
            # pause remains the fallback after an expired cache, denied lease
            # or second timeout. Explicit UTC slots keep their full authority.
            retry_at = None
            if worker.provider_failure and self._provider and not self._provider.stop:
                retry_at = max(now + _RETRY, self._provider.until)
            elif worker.failure_code == "TIMEOUT" and not self._provider:
                retry_at = now + _RETRY
            if (
                worker.v2 and applicable and retry_at
                and worker.phase == "Synthèse" and not hours and not worker.cached
                and self._cached and worker.sent == MARKET_PLANS_WEB_REQUEST_COST
                # Respect the last comparison reserved for material events.
                and worker.allowance
                and worker.allowance.remaining >= 2 * MARKET_PLANS_WEB_REQUEST_COST
                and retry_at + _MAX_ANALYSIS_LATENCY < self._cached[0] + _REFRESH
                and retry_at < self._automatic_pause
            ):
                self._synthesis_retry = retry_at
                self._research_reason = _RESUME_SYNTHESIS
                self.status += (
                    " · reprise auto unique dès "
                    f"{self._synthesis_retry:%H:%M:%S} UTC si cotations et budget disponibles"
                )
        scheduling = {
            "automatic_limit": worker.limit,
            "automatic_remaining": self._allowance.remaining if self._allowance else None,
            "budget_reason": self._allowance.reason if self._allowance else None,
            "reservation": worker.lease.reason if worker.lease else None,
            "cached_web": bool(worker.cached),
            "review_ids": worker.review_keys,
        }
        if worker.provider_failure:
            scheduling.update(self._provider.diagnostic(now))
        elif worker.lease and worker.lease.status is not AutoNewsReservation.RESERVED:
            scheduling["category"] = "local_budget"
        elif worker.failure_code:
            scheduling["category"] = worker.failure_code
        if current:
            for key in worker.review_keys:
                if key not in self._priority:
                    continue
                epic = self._priority[key][0]
                covered = any(v.history.epic == epic for v in worker.session_inputs.values())
                done = bool(applicable and worker.analysis and covered)
                self._trace_priority(
                    key, now, "Dossier reçu" if done else self.provider_status or worker.status,
                    worker.cycle_id,
                )
                if done:
                    del self._priority[key]
        cycle = cycle_event(
            cycle_id=worker.cycle_id, origin=worker.origin.value, started_at_utc=worker.started_at,
            ended_at_utc=now, duration_seconds=round(elapsed, 3), phase=worker.phase,
            status=("cancelled" if not current else "expired" if not applicable else
                    "validated" if worker.analysis else "failed"),
            sent=worker.sent, model=worker.model, failure_code=worker.failure_code,
            markets=tuple(s.market.value for s in worker.snapshots),
            retained=retained, cached_at=worker.cached[0] if worker.cached else None,
            scheduled_at=worker.scheduled_at, trigger=worker.dossier["analysis_trigger"],
            next_due=self.next_automatic if current else None,
            scheduling=scheduling,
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
        if published and (published.observations or published.plans):
            self.v2_result.emit(published)
        self._publish()
        self._finish_close()

    def _finish_close(self) -> None:
        if self._closing and self._archive is None and self._research is None:
            if self._pending:
                self._start_archive(read_minutes=False)
            else:
                self.ready_to_close.emit()


def _advice_issue(worker: _ResearchWorker, applicable: bool) -> str:
    if not applicable:
        return "LATE"
    if worker.analysis is not None:
        return "UNCITED" if worker.research and not worker.research[1].sources else ""
    if worker.lease and worker.lease.reason in {"daily_limit", "insufficient_limit", "disabled"}:
        return "QUOTA"
    code = worker.failure_code
    if "QUOTA" in code:
        return "QUOTA"
    if code == "TIMEOUT":
        return "TIMEOUT"
    if code in {"AI_PROVIDER_REFUSED", "REFUSED"}:
        return "REFUSED"
    if "INVALID" in code or "INCOMPLETE" in code or code == "OUTPUT_LIMIT":
        return "INVALID"
    return "ERROR"


def _journal_scope(session: tuple[int, str, str] | None) -> str:
    return f"plans:{session[1]}:{session[2]}" if session else "plans:disconnected"
