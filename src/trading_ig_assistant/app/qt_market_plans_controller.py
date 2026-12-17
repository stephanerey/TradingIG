"""Run market observation and research without a broker or order controller."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Event

from PyQt5 import QtCore

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.openai_market_context import OpenAIContextProviderError
from trading_ig_assistant.adapters.openai_market_plans import (
    MARKET_PLANS_WEB_REQUEST_COST,
    MarketPlansAnalysis,
    analyze_market_plans,
)
from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.market_plan_inputs import (
    dossier_market,
    exact_stream_quote,
    material_news_ids,
    reference_order,
    source_entry,
    terms_by_market,
    watch_inputs,
)
from trading_ig_assistant.app.projections.market_plan_recommendation import research_hypotheses
from trading_ig_assistant.domain.analysis import SignalSide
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
    outcome_event,
    plan_event,
)
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
    discard_opposed_plans,
    update_market_plan,
)
from trading_ig_assistant.services.openai_activity import (
    OpenAIActivityJournal,
    OpenAIRequestActivity,
)

_REFRESH = timedelta(minutes=15)
_RETRY = timedelta(minutes=5)
_MAX_ANALYSIS_LATENCY = timedelta(minutes=3)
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
        self.minutes: dict[CanonicalUnderlyingId, tuple[Candle, ...]] = {}
        self.outcomes: dict[CanonicalUnderlyingId, tuple[tuple[datetime, str], ...]] = {}
        self.previous: tuple[MarketPlan, ...] = ()
        self.write_failed = self.read_failed = False

    def run(self) -> None:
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
    def __init__(
        self,
        *,
        dossier: dict[str, object],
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
        self.limit, self.budget, self.key_reader = limit, budget, key_reader
        self.model = model
        self.analyzer, self.now = analyzer, now
        self.cancelled = Event()
        self.analysis: MarketPlansAnalysis | None = None
        self.received: datetime | None = None
        self.status = "Analyse suspendue"

    def run(self) -> None:
        try:
            key = self.key_reader().strip()
            if not key:
                self.status = "OpenAI indisponible · autorisation ou clé absente"
                return
            now = self.now()
            fingerprint = sha256(f"market-plans:{self.dossier['as_of_utc']}".encode()).hexdigest()
            if self.cancelled.is_set():
                return
            reservation = self.budget.reserve_analysis(
                fingerprint,
                max_requests_per_day=self.limit,
                now_utc=now,
                request_count=MARKET_PLANS_WEB_REQUEST_COST,
            )
            if reservation is not AutoNewsReservation.RESERVED:
                self.status = "OpenAI différé · budget quotidien ou intervalle entre recherches"
                return
            if self.cancelled.is_set():
                return
            self.analysis = self.analyzer(
                self.dossier,
                api_key=SecretValue(key),
                model=self.model,
                request_allowed=lambda: not self.cancelled.is_set(),
            )
            self.received = self.now()
        except OpenAIContextProviderError as exc:
            self.status = f"OpenAI indisponible · {getattr(exc, 'code', exc.reason_code)}"
        except Exception:
            self.status = "Analyse indisponible · vérifier la connexion ou le journal local"


class MarketPlansController(QtCore.QObject):
    """Use immutable read projections and local calculations only."""

    changed = QtCore.pyqtSignal()
    alert = QtCore.pyqtSignal(str)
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
        activity_journal: OpenAIActivityJournal | None = None,
    ) -> None:
        super().__init__(parent)
        self.config, self._candle_repo = config, candle_repo
        self._journal, self._budget = MarketPlanJournal(journal), AutomaticMarketNewsBudget(journal)
        self._key_reader, self._now, self._analyzer = key_reader, now, analyzer
        self._activity_journal = activity_journal
        self._activity_loaded = activity_journal is None
        self.openai_activity: tuple[OpenAIRequestActivity, ...] = ()
        self.openai_activity_received.connect(
            self._receive_openai_activity, QtCore.Qt.QueuedConnection,
        )
        self._session: tuple[int, str, str] | None = None
        self._stream_live = False
        self._currency: str | None = None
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
        self._next_automatic: datetime | None = None
        self._last_request: datetime | None = None
        self._motion_episodes: dict[CanonicalUnderlyingId, int] = {}
        self._research_reason = "cycle"
        self._manual_pending = False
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
            and self._preferences.ai_daily_limit >= MARKET_PLANS_WEB_REQUEST_COST
            and self._research is None
            and not self._manual_pending
        )

    @property
    def next_automatic(self) -> datetime | None:
        return self._next_automatic if self._preferences.market_plans_automatic else None

    @property
    def analysis_status(self) -> str:
        if self._session and self._preferences.ai_daily_limit < MARKET_PLANS_WEB_REQUEST_COST:
            return "OpenAI · définir au moins deux requêtes quotidiennes dans Paramètres"
        if self._session and not self._preferences.market_plans_automatic:
            return self.status + " · Analyse des plans sur demande"
        return self.status

    @QtCore.pyqtSlot(object)
    def _receive_openai_activity(self, item: object) -> None:
        if isinstance(item, OpenAIRequestActivity):
            self._merge_openai_activity((item,))

    def _merge_openai_activity(self, incoming: tuple[OpenAIRequestActivity, ...]) -> None:
        by_id = {item.request_id: item for item in self.openai_activity}
        for item in incoming:
            previous = by_id.get(item.request_id)
            if previous is None or item.finished_at_utc is not None and (
                previous.finished_at_utc is None or item.request_text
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
        ) != (
            preferences.market_plans_enabled,
            preferences.ai_daily_limit,
            preferences.public_watch,
            preferences.market_plans_model, preferences.market_plans_automatic,
        ):
            self._revision += 1
            self._cancel_research()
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
        self._stream_live = header.ig_stream_status == "live"
        if session == self._session:
            return
        self._session = session
        self._revision += 1
        self._cancel_research()
        self.quotes.clear()
        self._minutes.clear()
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
        references = reference_order(self.config, epics)
        if references != self.references:
            self.references = references
            self._dirty = True

    def set_catalogue(self, snapshot: CatalogueVM) -> None:
        if self._session is not None and snapshot.generation_id == self._session[0]:
            self.catalogue = snapshot.rows

    def set_watch(self, value: object) -> None:
        if not isinstance(value, MarketWatchSnapshot):
            return
        self._watch = value
        materials = material_news_ids(value, self._now())
        if materials - self._materials:
            self._revision += 1
            self._end_assisted("MATERIAL_CONTEXT_CHANGED")
            self.analysis = None
            self._prioritize_research(self._now(), "événement matériel à vérifier")
            self.status = "Information récente · scénario à réexaminer"
        self._materials = materials
        self._dirty = True

    def ingest_quote(self, value: object) -> None:
        if self._session is None or not self.enabled or not isinstance(value, Quote):
            return
        now = self._now()
        quote = exact_stream_quote(value, now)
        if quote is None or (
            value.epic in self.quotes
            and quote.observed_at_utc < self.quotes[value.epic].observed_at_utc
        ):
            return
        self.quotes[value.epic] = quote
        if not self._stream_live:
            return
        for market, epic in self.references:
            if epic == value.epic and market in self.snapshots:
                self._refresh_market(market, now, status=value.market_state)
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
        return terms_by_market(self.config, self.catalogue, self.quotes, self._currency)

    def analyze_now(self) -> None:
        if not self.can_analyze:
            return
        self._manual_pending = True
        if self.snapshots:
            self._start_research(self._now())
        else:
            self._next_read = self._now()
            self.status = "Préparation des séries IG"
        self._dirty = True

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
        self._manual_pending = False
        if self._research is not None:
            self._research.cancelled.set()
        self.analysis = None
        self.assisted.clear()

    def _tick(self) -> None:
        now = self._now()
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
        if self.last_success is not None and now - self.last_success >= _REFRESH:
            self.analysis = None
        if (
            self.snapshots
            and self._research is None
            and (
                self._manual_pending
                or (
                    self.can_analyze
                    and self._preferences.market_plans_automatic
                    and (self._next_automatic is None or now >= self._next_automatic)
                    and (
                        self._materials
                        or any(quote.is_fresh_at(now) for quote in self.quotes.values())
                    )
                )
            )
        ):
            self._start_research(now)
        self._publish()

    def _publish(self) -> None:
        if self._dirty:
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
        if worker.session == self._session and worker.read_minutes and self.enabled:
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
        if sentiment is not None and at - sentiment.as_of_utc < timedelta(seconds=30):
            if sentiment.contradictory:
                context = "WATCH_CONTRADICTORY"
            elif sentiment.bias in (DirectionalBias.BULLISH, DirectionalBias.BEARISH):
                context = "WATCH_DIRECTIONAL"
            elif sentiment.score == 0 or (coverage and not sentiment.evidence):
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
                self.alert.emit(f"{plan.market.value} · {side} · déclencheur confirmé")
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

    def _start_research(self, now: datetime) -> None:
        reason = "analyse demandée" if self._manual_pending else self._research_reason
        self._manual_pending = False
        snapshots = tuple(
            self.snapshots[market] for market, _ in self.references if market in self.snapshots
        )
        terms = self.terms()
        rows = []
        sources = {}
        for snapshot in snapshots:
            market = snapshot.market
            _sentiment, _coverage, items = watch_inputs(self._watch, market, now)
            records = tuple(entry for item in items[:8] if (entry := source_entry(item)))
            sources.update({entry["source_id"]: entry for entry in records})
            rows.append(
                dossier_market(snapshot, self.plans.get(market, ()), terms.get(market, ()), records)
            )
        dossier = {
            "as_of_utc": now.isoformat(), "analysis_trigger": reason,
            "markets": rows, "sources": list(sources.values()),
        }
        worker = _ResearchWorker(
            dossier=dossier,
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
        self._last_request = now
        self._research_reason = "cycle"
        self._next_automatic = now + _RETRY
        self.status = "OpenAI · recherche et analyse en cours"
        self._dirty = True
        worker.finished.connect(self._finish_research)
        worker.start()

    def _finish_research(self) -> None:
        worker, self._research = self._research, None
        if worker is None:
            return
        if worker.analysis is not None and worker.received is not None:
            requested_at = datetime.fromisoformat(worker.dossier["as_of_utc"])
            applicable = (
                not self._closing
                and self.enabled
                and worker.session == self._session
                and not worker.cancelled.is_set()
                and worker.revision == self._revision
                and timedelta(0) <= worker.received - requested_at < _MAX_ANALYSIS_LATENCY
            )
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
                if self._research_reason == "cycle":
                    self._next_automatic = worker.received + _REFRESH
                self.status = "Analyse OpenAI reçue · plans soumis aux contrôles locaux"
                dated = {
                    market: replace(snapshot, as_of_utc=worker.received)
                    for market, snapshot in self.snapshots.items()
                }
                self.assisted = research_hypotheses(
                    worker.analysis,
                    worker.dossier,
                    dated,
                    worker.received,
                )
                for market, plans in self.assisted.items():
                    self._record(plans, (), dated[market])
            elif worker.session == self._session and worker.revision == self._revision:
                self.status = "Réponse tardive archivée · réexamen nécessaire"
        elif (
            worker.session == self._session and worker.revision == self._revision
            and not worker.cancelled.is_set()
        ):
            self.status = worker.status
        self._dirty = True
        worker.deleteLater()
        self._publish()
        self._finish_close()

    def _finish_close(self) -> None:
        if self._closing and self._archive is None and self._research is None:
            self.ready_to_close.emit()


def _journal_scope(session: tuple[int, str, str] | None) -> str:
    return f"plans:{session[1]}:{session[2]}" if session else "plans:disconnected"
