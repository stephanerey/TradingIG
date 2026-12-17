"""Foreground account ownership and background I/O for the trading workspace."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic

from PyQt5 import QtCore

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC
from trading_ig_assistant.adapters.ig_rest import IGAPIError
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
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
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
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
    ) -> None:
        super().__init__(owner)
        self.owner = owner
        self.scope = scope
        self.positions_action = positions_action
        self.submissions = submissions
        self.refresh_ledger = refresh_ledger
        self.refresh_history = refresh_history
        self.result = WorkflowSnapshot(status="unavailable")

    def run(self) -> None:
        if self.refresh_history:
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
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @property
    def busy(self) -> bool:
        return self._worker is not None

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
                    self._suspended_accounts.discard(self._account_key(current))
                    self._next_refresh = 0
                    self.changed.emit(self.snapshot)
                return
        elif previous is None and current is None:
            return
        self._scope = current
        if current is not None and explicitly_saved and preferences.mode is TradingMode.AUTOMATIC:
            self._suspended_accounts.discard(self._account_key(current))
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
        self._header, self._scanner = header, scanner
        self._news_context = sentiments, automatic_news, market_watch

    def set_followed_epics(self, epics: tuple[str, ...]) -> None:
        self._followed_epics = frozenset(epics)

    def suspend(self) -> None:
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
    ) -> None:
        scope, header = self._scope, self._header
        if (
            self._closing or self.busy or scope is None or header is None
            or header.generation_id != scope.generation or header.ig_rest_status != "connected"
            or header.product_account_type != "CFD" and not refresh_history
        ):
            return
        started = monotonic()
        self._next_refresh = started + 12
        if refresh_ledger:
            self._next_ledger = started + 24
        if refresh_history:
            self._next_history = started + 90
        worker = _WorkspaceWorker(
            self, scope, positions_action=positions_action, submissions=submissions,
            refresh_ledger=refresh_ledger, refresh_history=refresh_history,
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
            if new.status == "busy":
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

    def _scanner_allowed(self, scope: WorkspaceScope, ticket: ManualDemoTicket) -> bool:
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
            for idea in self._ideas(scope, datetime.now(UTC))
        )

    def _ideas(self, scope: WorkspaceScope, now: datetime) -> tuple[TradingIdea, ...]:
        scanner, header = self._scanner, self._header
        if (
            not self._scope_current(scope) or scanner is None or header is None
            or scanner.generation_id != scope.generation or header.generation_id != scope.generation
        ):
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
                workflow = TradingWorkflow(self._journal, connection.environment, account_id)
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
                else:
                    result = workflow.refresh(
                        now=now, ideas=self._ideas(scope, now), execution=execution,
                        preferences=scope.preferences, automatic_suspended=self.paused,
                        reconcile=worker.refresh_ledger, submissions=worker.submissions,
                        execution_for_epic=execution_for,
                    )
                if not (
                    worker.refresh_ledger or worker.submissions or result.status == "confirmed"
                ):
                    return result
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
