"""Foreground account ownership and background I/O for the trading workspace."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import RLock
from time import monotonic
from uuid import uuid4

from PyQt5 import QtCore

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC
from trading_ig_assistant.adapters.ig_rest import IGAPIError
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.demo_workspace import Review, assess_row
from trading_ig_assistant.app.projections.scanner import ScannerVM
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    DEMO_ASSISTED_NEWS_PROVENANCE,
    DemoAssistedNews,
    demo_news_by_market,
    demo_news_scope,
)
from trading_ig_assistant.app.projections.scanner_context import project_scanner_context
from trading_ig_assistant.app.projections.scanner_exact_cfd import (
    ExactCfdContext,
    exact_cfd_context,
)
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.app.projections.trading_market_brief import (
    ArchivedTechnicalNote,
    load_archived_technical_notes,
)
from trading_ig_assistant.app.qt_market_watch_controller import AutomaticMarketNewsResult
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_advice import QualifiedAdvice
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId, ExactCfdMarket
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.domain.scanner_profiles import ScannerProfileCatalog
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
)
from trading_ig_assistant.services.demo_decision import PROFILE
from trading_ig_assistant.services.demo_guard import DemoGuard
from trading_ig_assistant.services.manual_demo_execution import (
    DemoAction,
    DemoQuote,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoTicket,
    is_pilot_position,
)
from trading_ig_assistant.services.trading_workflow import (
    TradingIdea,
    TradingWorkflow,
    WorkflowSnapshot,
    WorkspaceProposal,
    read_workspace_ledger,
)


@dataclass(frozen=True)
class WorkspaceScope:
    connection: ActiveIGConnection
    account_id: str
    generation: int
    preferences: AccountTradingPreferences


class _WorkspaceWorker(QtCore.QThread):
    archive_loaded = QtCore.pyqtSignal(object, object)

    def __init__(
        self, owner: TradingWorkspaceController, scope: WorkspaceScope, *,
        positions_action: tuple[str, str, str] | None = None,
        submissions: tuple[WorkspaceProposal, ...] = (),
        refresh_ledger: bool = False, refresh_history: bool = False,
        ledger_only: bool = False,
    ) -> None:
        super().__init__(owner)
        self.ledger_only = ledger_only
        self.owner = owner
        self.scope = scope
        self.positions_action = positions_action
        self.submissions = submissions
        self.refresh_ledger = refresh_ledger
        self.refresh_history = refresh_history
        self.result = WorkflowSnapshot(status="unavailable")

    def run(self) -> None:
        if self.refresh_history and not self.ledger_only:
            self.archive_loaded.emit(self.scope, self.owner.read_technical_archive(self.scope))
        self.result = self.owner.run_operation(self)


class TradingWorkspaceController(QtCore.QObject):
    changed = QtCore.pyqtSignal(object)
    busy_changed = QtCore.pyqtSignal(bool)
    ready_to_close = QtCore.pyqtSignal()

    def __init__(
        self, runtime: TradingRuntime, journal: JournalEventRepository, *,
        candle_repository: MarketCandleRepository | None = None,
        profile_catalog: ScannerProfileCatalog | None = None,
        cfd_fee_reader: Callable[[], Decimal | None] | None = None,
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._journal = journal
        self.demo_guard = DemoGuard(journal)
        self._projection_lock = RLock()
        self._advice: dict[str, QualifiedAdvice] = {}
        self._lifted: dict[tuple[str, str], datetime] = {}
        self.advice_issue = "ABSENT"
        self._last_record: dict[str, tuple] = {}
        self._candle_repository = candle_repository
        self._profile_catalog = profile_catalog
        self._cfd_fee_reader = cfd_fee_reader or (lambda: None)
        self._followed_epics: frozenset[str] = frozenset()
        self._scope: WorkspaceScope | None = None
        self._worker: _WorkspaceWorker | None = None
        self._header: AccountHeaderVM | None = None
        self._scanner: ScannerVM | None = None
        self._news_context: tuple[
            tuple[MarketSentiment, ...],
            tuple[AutomaticMarketNewsResult, ...],
            MarketWatchSnapshot | None,
        ] = ((), (), None)
        self._closing = False
        self._manual_tool_open = False
        self._suspended_accounts: set[tuple[IGEnvironment, str | None]] = set()
        self._next_refresh = 0.0
        self._next_ledger = 0.0
        self._next_history = 0.0
        self.snapshot = WorkflowSnapshot()
        self.archived_technical: tuple[ArchivedTechnicalNote, ...] = ()
        self._position_timer = QtCore.QTimer(self)
        self._position_timer.setSingleShot(True)
        self._position_timer.timeout.connect(self._read_changed_positions)
        self._next_position_read = 0.0
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @property
    def busy(self) -> bool:
        return self._worker is not None

    @property
    def _workspace_lock(self):
        # With V2, Session owns entries and reads protections under DemoGuard.lock.
        # Qt updates only the workspace projection and must not wait for journal I/O.
        # Legacy decisions still share the guard with these updates through the final check.
        if getattr(self, "session_decisions", False):
            return self._projection_lock
        return self.demo_guard.lock

    @property
    def paused(self) -> bool:
        if self._scope is None:
            return False
        return self._account_key(self._scope) in self._suspended_accounts

    @staticmethod
    def _account_key(scope: WorkspaceScope) -> tuple[IGEnvironment, str | None]:
        return scope.connection.environment, scope.account_id

    def set_scope(
        self, preferences: AccountTradingPreferences, *, explicitly_saved: bool = False,
    ) -> None:
        connection = self._runtime.active_ig_connection
        current = None
        if connection is not None and connection.current_account_id:
            current = WorkspaceScope(
                connection, connection.current_account_id, self._runtime.generation_id, preferences,
            )
        previous = self._scope
        if (
            previous is not None and current is not None
            and previous.connection is current.connection
            and previous.generation == current.generation
            and previous.account_id == current.account_id
        ):
            if previous.preferences == current.preferences:
                if explicitly_saved and preferences.mode is TradingMode.AUTOMATIC and self.paused:
                    with self._workspace_lock:
                        self._suspended_accounts.discard(self._account_key(current))
                    self._next_refresh = 0
                    self.changed.emit(self.snapshot)
                return
        elif previous is None and current is None:
            return
        with self._workspace_lock:
            if not previous or not current or previous.generation != current.generation or (
                previous.account_id != current.account_id
                or previous.connection is not current.connection
            ):
                self._advice.clear()
                self.advice_issue = 'ABSENT'
                self._lifted.clear()
                self._last_record.clear()
            self._scope = current
            if current and explicitly_saved and preferences.mode is TradingMode.AUTOMATIC:
                self._suspended_accounts.discard(self._account_key(current))
        self._position_timer.stop()
        self._next_position_read = 0.0
        self._next_refresh = self._next_ledger = self._next_history = 0
        self.snapshot = WorkflowSnapshot()
        self.archived_technical = ()
        self.changed.emit(self.snapshot)

    def read_technical_archive(self, scope: WorkspaceScope) -> tuple[ArchivedTechnicalNote, ...]:
        try:
            return load_archived_technical_notes(
                self._journal, environment=scope.connection.environment,
                account_id=scope.account_id, now_utc=datetime.now(UTC),
                candle_repository=self._candle_repository, profile_catalog=self._profile_catalog,
            )
        except (OSError, ValueError, sqlite3.Error):
            return ()

    def set_evidence(
        self, header: AccountHeaderVM, scanner: ScannerVM, sentiments: tuple[MarketSentiment, ...],
        *, automatic_news: tuple[AutomaticMarketNewsResult, ...] = (),
        market_watch: MarketWatchSnapshot | None = None,
    ) -> None:
        with self._workspace_lock:
            self._header, self._scanner = header, scanner
            self._news_context = sentiments, automatic_news, market_watch

    def set_followed_epics(self, epics: tuple[str, ...]) -> None:
        with self._workspace_lock:
            self._followed_epics = frozenset(epics)

    def suspend(self) -> None:
        with self._workspace_lock:
            if self._scope is not None:
                self._suspended_accounts.add(self._account_key(self._scope))
        self.changed.emit(self.snapshot)

    def set_manual_tool_open(self, opened: bool) -> None:
        self._manual_tool_open = opened
        if not opened:
            self._next_refresh = 0

    def close(self) -> bool:
        self._closing = True
        self._timer.stop()
        self._position_timer.stop()
        return not self.busy

    def submit(self, proposals: tuple[WorkspaceProposal, ...]) -> None:
        if self._scope is not None and self._scope.preferences.mode is TradingMode.MANUAL:
            self._start(submissions=proposals)

    def manage_position(self, action: str, deal_id: str, level: str = "") -> None:
        if (
            self._scope is not None and self._scope.preferences.mode is not TradingMode.READ_ONLY
            and action in ("stop", "close")
        ):
            self._start(
                positions_action=(action, deal_id, level), refresh_ledger=True,
                refresh_history=action == "close",
            )

    @QtCore.pyqtSlot()
    def positions_changed(self) -> None:
        # Coalesce broker notifications. They must never initiate an execution cycle.
        if self._scope and self._scope_current(self._scope) and not self._position_timer.isActive():
            delay = int((self._next_position_read - monotonic()) * 1000)
            self._position_timer.start(max(350, delay))

    def _read_changed_positions(self) -> None:
        if self.busy:
            self.positions_changed()
        elif self._scope and self._scope_current(self._scope):
            self._next_position_read = monotonic() + 2
            self._start(refresh_ledger=True, refresh_history=True, ledger_only=True)

    def _tick(self) -> None:
        automatic = self._scope and self._scope.preferences.mode is TradingMode.AUTOMATIC
        if (
            (automatic or not self._manual_tool_open)
            and not self.busy and monotonic() >= self._next_refresh
        ):
            when = monotonic()
            self._start(
                refresh_ledger=when >= self._next_ledger,
                refresh_history=when >= self._next_history,
            )

    def _start(
        self, *, positions_action: tuple[str, str, str] | None = None,
        submissions: tuple[WorkspaceProposal, ...] = (),
        refresh_ledger: bool = False, refresh_history: bool = False,
        ledger_only: bool = False,
    ) -> None:
        scope, header = self._scope, self._header
        if (
            self._closing or self.busy or scope is None or header is None
            or header.generation_id != scope.generation or header.ig_rest_status != "connected"
            or header.product_account_type != "CFD" and not refresh_history
        ):
            return
        started = monotonic()
        if not ledger_only:
            self._next_refresh = started + 12
            if refresh_ledger:
                self._next_ledger = started + 24
            if refresh_history:
                self._next_history = started + 90
        worker = _WorkspaceWorker(
            self, scope, positions_action=positions_action, submissions=submissions,
            refresh_ledger=refresh_ledger, refresh_history=refresh_history, ledger_only=ledger_only,
        )
        self._worker = worker
        worker.archive_loaded.connect(self._receive_archive, type=QtCore.Qt.QueuedConnection)
        worker.finished.connect(self._finish, type=QtCore.Qt.QueuedConnection)
        self.busy_changed.emit(True)
        worker.start()

    def _receive_archive(
        self, scope: WorkspaceScope, notes: tuple[ArchivedTechnicalNote, ...],
    ) -> None:
        if self._scope_current(scope) and notes != self.archived_technical:
            self.archived_technical = notes
            self.changed.emit(self.snapshot)

    def _finish(self) -> None:
        worker = self._worker
        assert worker is not None
        self._worker = None
        self.busy_changed.emit(False)
        if worker.scope is self._scope:
            new = worker.result
            if worker.ledger_only and (new.ledger is None or new.status == "busy"):
                if new.status == "busy":
                    self.positions_changed()
                new = replace(self.snapshot, status=new.status)
                self._next_ledger = 0
            elif new.status == "busy":
                # A concurrent manual ticket owns the session. Retry observation only.
                self._next_refresh = self._next_ledger = self._next_history = 0
            if new.ledger is None and not worker.refresh_ledger and not worker.submissions:
                new = replace(new, ledger=self.snapshot.ledger)
            elif new.ledger is not None and new.ledger.closed is None and self.snapshot.ledger:
                new = replace(new, ledger=replace(
                    new.ledger, closed=self.snapshot.ledger.closed,
                    proposal_links=self.snapshot.ledger.proposal_links,
                ))
            self.snapshot = new
            self.changed.emit(new)
        worker.deleteLater()
        if self._closing:
            self.ready_to_close.emit()

    def _scope_current(self, scope: WorkspaceScope) -> bool:
        return (
            not self._closing and self._scope is scope
            and self._runtime.active_ig_connection is scope.connection
            and scope.account_id == scope.connection.current_account_id
            and self._runtime.read_account_header().account_id == scope.account_id
            and self._runtime.generation_id == scope.generation
        )

    def _opening_allowed(self, scope: WorkspaceScope) -> bool:
        return (
            self._scope_current(scope) and scope.preferences.mode is not TradingMode.READ_ONLY
            and not (
                scope.preferences.mode is TradingMode.AUTOMATIC
                and self._account_key(scope) in self._suspended_accounts
            )
        )

    def set_decision_advice(self, entries: tuple[QualifiedAdvice, ...]) -> None:
        """A response updates evidence only. The existing worker owns all ticket actions."""
        now = datetime.now(UTC)
        with self._workspace_lock:
            scope = self._scope
            if scope is None or scope.connection.environment is not IGEnvironment.DEMO:
                return
            ref = opaque_ig_account_ref(scope.account_id)
            fresh = {a.epic: a for a in entries if (
                a.generation == scope.generation and a.environment == "demo"
                and a.account_ref == ref and a.received_at_utc <= now
            )}
            if entries and not fresh:
                return
            for epic, old in tuple(self._advice.items()):
                new = fresh.get(epic)
                if new and (new.as_of_utc < old.as_of_utc or new.revision < old.revision):
                    fresh[epic] = old
                    continue
                if (old.current_at(now) and new and new.status in {
                    "ERROR", "QUOTA", "TIMEOUT", "REFUSED", "LATE", "INVALID", "UNCITED",
                } and new.revision == old.revision):
                    fresh[epic] = old
                    continue
                if old.status == "QUALIFIED" and new != old:
                    for side in self._opposed_sides(old):
                        self._lifted[(epic, side)] = min(now, old.expires_at_utc)
            self._advice = fresh
        self.changed.emit(self.snapshot)

    @staticmethod
    def _opposed_sides(advice):
        return {"FAVOR_LONG": ("sell",), "FAVOR_SHORT": ("buy",),
                "WAIT": ("buy", "sell")}.get(advice.view, ())

    def demo_reviews(self, now: datetime, *, worker: bool = False) -> dict[str, Review]:
        if getattr(self, "session_decisions", False):
            return {}
        scope = self._scope
        if not scope or scope.connection.environment is not IGEnvironment.DEMO:
            return {}
        with self.demo_guard.lock:
            scanner, header = self._scanner, self._header
            if (
                scanner is None or header is None or scope.generation != scanner.generation_id
                or scope.account_id != header.account_id or header.generation_id != scope.generation
                or not self._scope_current(scope) or header.ig_environment != "demo"
            ):
                return {}
            ref = opaque_ig_account_ref(scope.account_id)
            catalogue = self._runtime.read_catalogue()
            products = {p.epic: p for p in catalogue.rows if p.epic in self._followed_epics}
            watch = self._news_context[2]
            reviews = {}
            for row in scanner.execution_rows:
                epic, market, frame = row.reference_epic, row.underlying_id, row.demo_frame
                if (frame is None or frame.account_ref != ref
                        or epic not in self._followed_epics):
                    continue
                product = products.get(epic)
                checks = "OK"
                quote = None
                if self.paused and scope.preferences.mode is TradingMode.AUTOMATIC:
                    checks = "SUSPENDED_ACCOUNT"
                elif scanner.paused or header.ig_rest_status != "connected" or (
                    header.ig_stream_status != "live"
                ):
                    checks = "STALE_QUOTE"
                elif (
                    catalogue.generation_id != scope.generation or not product
                    or not product.exact_identity or not product.cfd_terms
                    or product.cfd_terms.epic != epic or product.cfd_terms.expiry != product.expiry
                    or product.product_type != ProductType.CASH_OR_DFB
                ):
                    checks = "CFD_IDENTITY_UNVERIFIED"
                else:
                    quote = self._runtime.read_scanner_cfd_quote(
                        scope.generation, scope.connection, epic, product.cfd_terms.currency,
                    )
                    if quote is None or quote.spread_at(now) is None:
                        checks = "STALE_QUOTE"
                if worker:
                    self.demo_guard.review(
                        market, now, frame, quote.spread_at(now) if quote else None,
                    )
                holds, material, revision = self.demo_guard.context(market, now)
                advice = self._advice.get(epic)
                lifted = {side: t for (code, side), t in self._lifted.items() if code == epic}
                if advice and advice.status == "QUALIFIED":
                    ended = advice.expires_at_utc
                    if material and advice.as_of_utc < material:
                        ended = min(ended, material)
                    if now >= ended:
                        for side in self._opposed_sides(advice):
                            lifted[side] = max(lifted.get(side, ended), ended)
                coverage = "Veille indisponible"
                if watch and watch.running and not watch.error:
                    covered = any(s.market.value == market and s.calendar_covered
                                  for s in watch.sentiments)
                    coverage = "Veille active" if covered else "Calendrier incomplet"
                    if not any(market in {m.value for m in event.markets}
                               for event in watch.events):
                        coverage += " · Aucun fait exploitable"
                coverage = self.demo_guard.coverage(market, now, coverage)
                reviews[epic] = assess_row(
                    row, account_ref=ref, generation=scope.generation,
                    now=now, preferences=scope.preferences, advice=advice,
                    holds=holds, revision=revision, material_at=material, checks=checks,
                    coverage=coverage, advisory_status=self.advice_issue,
                    lifted=tuple(sorted(lifted.items())),
                )
            return reviews

    def _record_reviews(self, now: datetime, reviews: dict[str, Review]) -> None:
        for epic, review in reviews.items():
            a, e = review.assessment, review.evidence
            d = a.decision
            marker = (d.revision, d.state, d.reason, e.coverage, a.advice)
            if self._last_record.get(epic) == marker:
                continue
            self._journal.append(JournalEvent(
                "demo-decision:" + uuid4().hex, now, "demo_decision_v1",
                d.revision, e.account_ref, epic, {
                    "version": PROFILE.version, "generation": e.generation, "mode": e.mode,
                    "side": a.signal.side if a.signal else None,
                    "strategy": a.signal.strategy if a.signal else None,
                    "technical": a.technical, "confirmations": list(a.confirmations),
                    "trends": list(e.frame.trends), "ema_periods": list(e.frame.periods),
                    "closed": e.frame.closed.isoformat(), "coverage": e.coverage,
                    "advice": a.advice, "without_advice": review.without_advice,
                    "changed_by_advice": review.without_advice != d.state,
                    "model": e.advice.model if e.advice else None,
                    "prompt_version": e.advice.prompt_version if e.advice else None,
                    "advice_fingerprint": e.advice.fingerprint if e.advice else None,
                    "received": e.advice.received_at_utc.isoformat() if e.advice else None,
                    "status": d.state, "reason": d.reason, "details": list(d.details),
                    "fact": d.fact, "review": d.review, "revision": d.revision,
                    "review_at": d.next_review.isoformat() if d.next_review else None,
                    "until": d.valid_until.isoformat() if d.valid_until else None,
                },
            ))
            self._last_record[epic] = marker

    def _scanner_allowed(self, scope: WorkspaceScope, ticket: ManualDemoTicket) -> bool:
        with self.demo_guard.lock:
            return self._check_ticket(scope, ticket)

    def _check_ticket(self, scope: WorkspaceScope, ticket: ManualDemoTicket) -> bool:
        if ticket.demo_revision is not None:
            current = self._runtime.read_scanner()
            if not self._scanner or current.generation_id != scope.generation or not any(
                active.reference_epic == cached.reference_epic == ticket.epic
                and active.demo_frame == cached.demo_frame
                and active.strategy_signals == cached.strategy_signals
                for active in current.execution_rows for cached in self._scanner.execution_rows
            ):
                return False
        return self._opening_allowed(scope) and ticket.action is DemoAction.OPEN and (
            ticket.epic in self._followed_epics or (
                scope.preferences.mode is TradingMode.MANUAL and ticket.epic == PILOT_EPIC
            )
        ) and any(
            idea.signal_id == ticket.scanner_signal_id and idea.state == "candidate"
            and idea.epic == ticket.epic and idea.side.upper() == ticket.direction.value
            and (idea.entry_low, idea.entry_high) == ticket.entry_band
            and (idea.stop, idea.limit) == ticket.scanner_levels
            and idea.assisted_news_proof == ticket.assisted_news_proof
            and idea.demo_revision == ticket.demo_revision
            and idea.minimum_net_ratio == ticket.minimum_net_ratio
            for idea in self._ideas(scope, datetime.now(UTC))
        )

    def _ideas(
        self, scope: WorkspaceScope, now: datetime, *, worker: bool = False,
    ) -> tuple[TradingIdea, ...]:
        if getattr(self, "session_decisions", False):
            return ()
        scanner, header = self._scanner, self._header
        if (
            not self._scope_current(scope) or scanner is None or header is None
            or scanner.generation_id != scope.generation or header.generation_id != scope.generation
        ):
            return ()
        if scope.connection.environment is IGEnvironment.DEMO:
            if worker:
                self.demo_guard.load(now)
            reviews = self.demo_reviews(now, worker=worker)
            if worker:
                self._record_reviews(now, reviews)
            return tuple(r.idea for r in reviews.values() if r.idea is not None)
        return self._legacy_ideas(scope, now)

    def _legacy_ideas(self, scope: WorkspaceScope, now: datetime) -> tuple[TradingIdea, ...]:
        """V1 projection retained for LIVE and the comparison tests only."""
        header, scanner = self._header, self._scanner
        if not header or not scanner:
            return ()
        sentiments, automatic, market_watch = self._news_context
        account_scope = demo_news_scope(header)
        assisted = {}
        assessments = None
        if (
            scope.connection.environment is IGEnvironment.DEMO and account_scope
            and header.account_id == scope.account_id
            and market_watch is not None and market_watch.running and not market_watch.error
        ):
            assessments = {
                entry.state.market: entry.state.assessment for entry in automatic
                if entry.account_scope == account_scope and entry.state.status == "ready"
                and entry.state.assessment is not None
            }
            assisted = demo_news_by_market(market_watch, assessments, now=now)
        exact = {}
        if market_watch is not None:
            macro = self._runtime.read_market_context()
            for row in scanner.execution_rows:
                epic = row.reference_epic
                if (
                    epic in self._followed_epics
                    and row.underlying_id == ExactCfdMarket(epic).value
                    and row.recommendation == "candidate"
                ):
                    verified = exact_cfd_context(
                        epic, market_watch, macro, now=now, demo_assessments=assessments,
                    )
                    if verified is not None:
                        exact[epic] = verified
        ideas = project_trading_ideas(
            scanner, header, sentiments, now, news_by_market=assisted, exact_contexts=exact,
        )
        if scope.preferences.mode is TradingMode.AUTOMATIC:
            return tuple(idea for idea in ideas if idea.epic in self._followed_epics)
        return ideas

    def run_operation(self, worker: _WorkspaceWorker) -> WorkflowSnapshot:
        scope = worker.scope
        connection = scope.connection
        live = connection.environment is IGEnvironment.LIVE
        account_id = scope.account_id
        if not account_id or not self._scope_current(scope):
            return WorkflowSnapshot(status="context_changed")
        header = self._header
        if (
            header is None or header.generation_id != scope.generation
            or header.product_account_type != "CFD"
        ):
            return WorkflowSnapshot()
        currency = header.equity.currency if header.equity is not None else None
        session = self._runtime.manual_live_session if live else self._runtime.manual_demo_session
        read_quote = (
            self._runtime.read_manual_live_quote if live else self._runtime.read_manual_demo_quote
        )
        try:
            with session(connection, account_id) as broker:
                def opening_allowed() -> bool:
                    return self._opening_allowed(scope)

                catalogue = self._runtime.read_catalogue()
                verified = tuple(
                    row.cfd_terms for row in catalogue.rows
                    if catalogue.generation_id == scope.generation and row.exact_identity
                    and row.product_type == ProductType.CASH_OR_DFB and row.cfd_terms is not None
                    and row.cfd_terms.epic == row.epic and row.cfd_terms.expiry == row.expiry
                )
                denominations = {contract.epic: contract.currency for contract in verified}

                def contract_quote(exact_epic: str, native: str | None = None) -> DemoQuote | None:
                    if not currency:
                        return None
                    return self._runtime.read_scanner_cfd_quote(
                        scope.generation, connection, exact_epic,
                        native or denominations.get(exact_epic, currency),
                    )

                workflow = TradingWorkflow(self._journal, connection.environment, account_id)

                def with_ledger(result: WorkflowSnapshot) -> WorkflowSnapshot:
                    now = datetime.now(UTC)
                    try:
                        ledger = read_workspace_ledger(
                            broker, now=now, read_history=worker.refresh_history, currency=currency,
                            verified_contracts=verified,
                        )
                    except (IGAPIError, OSError):
                        if not worker.refresh_history:
                            return replace(result, status="ledger_unavailable")
                        try:
                            ledger = read_workspace_ledger(
                                broker, now=now, read_history=False, currency=currency,
                                verified_contracts=verified,
                            )
                        except (IGAPIError, OSError):
                            return replace(result, status="ledger_unavailable")
                        result = replace(result, status="history_unavailable")
                    return replace(result, ledger=workflow.correlate_closures(ledger))

                if worker.ledger_only:
                    # An earlier busy result belongs to a previous request. Only an
                    # actual lock collision on this read should schedule another retry.
                    previous = self.snapshot
                    if previous.status in ("busy", "ledger_unavailable", "history_unavailable"):
                        previous = replace(previous, status="")
                    return with_ledger(previous)
                execution = ManualDemoExecution(
                    broker, account_id, self._journal, lambda: read_quote(scope.generation),
                    environment=connection.environment, portfolio_preferences=scope.preferences,
                    opening_authorized=opening_allowed, live_opening_armed=opening_allowed,
                    scanner_authorized=lambda ticket: self._scanner_allowed(scope, ticket),
                    mutation_authorized=lambda: (
                        self._scope_current(scope)
                        and scope.preferences.mode is not TradingMode.READ_ONLY
                    ),
                    account_currency=currency or "EUR", portfolio_quote=contract_quote,
                    fx_quote=lambda native: self._runtime.read_cfd_fx_quote(
                        scope.generation, connection, currency, native,
                    ) if currency else None,
                    fee_per_side=self._cfd_fee_reader(),
                    allow_published_fee=not live and PILOT_EPIC in self._followed_epics,
                )
                scoped_executions: dict[str, ManualDemoExecution] = {}

                def execution_for(
                    epic: str, *, opening: bool = True, native: str | None = None,
                ) -> ManualDemoExecution:
                    if epic == PILOT_EPIC and epic not in denominations and currency == "EUR":
                        return execution
                    if not self._scope_current(scope) or not currency:
                        raise ManualDemoError("context_changed")
                    if opening and epic not in self._followed_epics:
                        raise ManualDemoError("product_not_followed")
                    if epic not in scoped_executions:
                        scoped_executions[epic] = execution.for_scanner_cfd(
                            epic, currency=native or denominations.get(epic, currency),
                            quote=lambda: contract_quote(epic, native),
                            portfolio_quote=contract_quote, fee_per_side=self._cfd_fee_reader(),
                            allow_published_fee=not live and epic in self._followed_epics,
                        )
                    return scoped_executions[epic]
                now = datetime.now(UTC)
                if worker.positions_action is not None:
                    # One confirmation authorizes one position action. Never run the
                    # automated opening pass as a side effect of tightening or closing.
                    action, deal_id, new_level = worker.positions_action
                    ledger = self.snapshot.ledger
                    positions = tuple(
                        p for p in (ledger.positions if ledger else ()) if p.deal_id == deal_id
                    )
                    try:
                        if (
                            not self._scope_current(scope) or not currency
                            or action not in ("stop", "close")
                            or ledger is None or len(positions) != 1
                            or scope.preferences.mode is TradingMode.READ_ONLY
                        ):
                            raise ManualDemoError("context_changed")
                        (position,) = positions
                        epic = position.epic
                        if deal_id in ledger.scanner_position_ids:
                            selected = execution_for(epic, opening=False, native=position.currency)
                        elif deal_id in ledger.manual_position_ids:
                            selected = execution.for_manual_cfd(
                                epic, currency=position.currency,
                                quote=lambda: self._runtime.read_manual_cfd_quote(
                                    scope.generation, connection, epic, position.currency,
                                ),
                                portfolio_quote=contract_quote, fee_per_side=self._cfd_fee_reader(),
                                allow_published_fee=not live and epic in self._followed_epics,
                            )
                        elif is_pilot_position(position):
                            selected = execution
                        else:
                            raise ManualDemoError("position")
                        ticket = (
                            selected.prepare_stop(deal_id, new_level) if action == "stop"
                            else selected.prepare_close(deal_id)
                        )
                        if not self._scope_current(scope) or ticket.position != position:
                            raise ManualDemoError("changed")
                        selected.submit(ticket, openings_blocked=True)
                        action_status = "confirmed"
                    except ManualDemoError as exc:
                        action_status = exc.code
                    result = replace(
                        self.snapshot, status=action_status,
                        pending=execution.reconciliation_required(),
                    )
                elif getattr(self, "session_decisions", False):
                    # V2 owns all new entries. Keep the existing ledger and reductions.
                    result = WorkflowSnapshot(pending=execution.reconciliation_required())
                else:
                    result = workflow.refresh(
                        now=now, ideas=self._ideas(scope, now, worker=True), execution=execution,
                        preferences=scope.preferences, automatic_suspended=self.paused,
                        reconcile=worker.refresh_ledger, submissions=worker.submissions,
                        execution_for_epic=execution_for,
                    )
                if not (
                    worker.refresh_ledger or worker.refresh_history
                    or worker.submissions or result.status == "confirmed"
                ):
                    return result
                return with_ledger(result)
        except RuntimeError as exc:
            if str(exc) == "manual_demo.error.busy":
                return replace(self.snapshot, status="busy")
            return WorkflowSnapshot(status="unavailable")
        except (IGAPIError, OSError, sqlite3.Error):
            return WorkflowSnapshot(status="unavailable")


def project_trading_ideas(
    scanner: ScannerVM, header: AccountHeaderVM, sentiments: tuple[MarketSentiment, ...],
    now: datetime, *, assisted_news: DemoAssistedNews | None = None,
    news_by_market: Mapping[CanonicalUnderlyingId, DemoAssistedNews] | None = None,
    exact_contexts: Mapping[str, ExactCfdContext] | None = None,
) -> tuple[TradingIdea, ...]:
    ideas = []
    exact_contracts = bool(scanner.execution_rows)
    observations = project_scanner_observations(
        scanner, now_utc=now, rest_status=header.ig_rest_status,
        stream_status=header.ig_stream_status, sentiments=sentiments,
        exact_contracts=exact_contracts,
    )
    markets = scanner.execution_rows if exact_contracts else scanner.rows
    for market, row in zip(markets, observations, strict=True):
        signal, context = row.signal, row.context
        if row.state is not ScannerObservationState.CANDIDATE or signal is None:
            continue
        proof = next((
            evidence.removeprefix(DEMO_ASSISTED_NEWS_PROVENANCE)
            for evidence in market.context_provenance
            if evidence.startswith(DEMO_ASSISTED_NEWS_PROVENANCE)
        ), None)
        evidence = news_by_market.get(market.underlying_id) if news_by_market else None
        if evidence is None and signal.product_epic == PILOT_EPIC:
            evidence = assisted_news
        verified_news = None
        if (
            proof is not None and evidence is not None and proof == evidence.proof
            and evidence.sentiment.market.value == market.underlying_id
            and (
                signal.product_epic == PILOT_EPIC
                or (exact_contracts and signal.product_epic == market.reference_epic)
            )
            and demo_news_scope(header) and scanner.generation_id == header.generation_id
        ):
            verified_news = evidence
            context = project_scanner_context(row, verified_news.sentiment, now_utc=now)
        sentiment = context.assessment if context else None
        hold_until = sentiment.hold_until_utc if sentiment else None
        verified = context is not None and context.combined_direction.value == signal.side
        reason = context.news_reason if context is not None else "NEWS_EVIDENCE_UNKNOWN"
        if proof is not None and verified_news is None:
            verified = False
            if reason not in ("CALENDAR_HOLD", "CALENDAR_COVERAGE_UNKNOWN"):
                reason = "NEWS_EVIDENCE_UNKNOWN"
        elif (
            proof is not None and sentiment is not None
            and sentiment.event_risk is EventRisk.UNKNOWN
        ):
            verified = False
            reason = "CALENDAR_COVERAGE_UNKNOWN"
        sources = (
            ", ".join(sorted({fact.item.source for fact in sentiment.evidence}))
            if sentiment else ""
        )
        if verified_news is not None:
            if verified_news.neutral_sources:
                sources = f"Veille DEMO neutre · {', '.join(verified_news.neutral_sources)}"
            else:
                sources = f"IA DEMO · {verified_news.model} · {sources}"
        news = sentiment.score if sentiment else None
        if exact_contracts and market.underlying_id == ExactCfdMarket(signal.product_epic).value:
            # A global note is independent from every individual family's watch score.
            scoped = exact_contexts.get(signal.product_epic) if exact_contexts else None
            verified = False
            reason = "NEWS_EVIDENCE_UNKNOWN"
            if (
                scoped and market.reference_epic == signal.product_epic
                and scanner.generation_id == header.generation_id
                and scoped.marker in market.context_provenance
                and (proof is None or (
                    scoped.marker == DEMO_ASSISTED_NEWS_PROVENANCE + proof
                    and demo_news_scope(header)
                ))
            ):
                sources = scoped.sources
                news = scoped.evidence.news_score
                if scoped.last_hold_end and signal.generated_at_utc < scoped.last_hold_end:
                    reason = "AWAIT_FRESH_SIGNAL"
                elif scoped.evidence.neutral_coverage and proof:
                    verified, reason = True, "NEWS_NEUTRAL"
                elif scoped.evidence.directional_bias in (
                    DirectionalBias.BULLISH, DirectionalBias.BEARISH,
                ):
                    bullish = scoped.evidence.directional_bias is DirectionalBias.BULLISH
                    verified = (signal.side == "buy") == bullish
                    reason = "NEWS_CONFIRMS_TECHNICAL" if verified else "NEWS_OPPOSES_TECHNICAL"
        ideas.append(TradingIdea(
            signal.signal_id, signal.product_epic, row.name, signal.strategy_id, signal.side,
            signal.generated_at_utc, signal.valid_until_utc, signal.entry_low, signal.entry_high,
            signal.invalidation, signal.target, row.technical_score,
            news, sources,
            "candidate" if verified else "waiting", reason,
            hold_until if hold_until and now < hold_until < now + timedelta(days=1) else None,
            assisted_news_proof=proof,
        ))
    return tuple(ideas)
