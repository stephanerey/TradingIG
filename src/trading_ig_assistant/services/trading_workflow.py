"""Journal and broker coordination for exact CFDs in the trading workspace."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_CURRENCY,
    PILOT_EPIC,
    DemoPosition,
    DemoWorkingOrder,
    IGClosedTrades,
    IGManualDemoAdapter,
    VerifiedCfdContract,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
)
from trading_ig_assistant.services.manual_demo_execution import (
    DEMO_ASSISTED_SCANNER_ORIGIN,
    DEMO_DECISION_ORIGIN,
    SCANNER_WORKSPACE_ORIGIN,
    DemoAction,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoTicket,
    event_cfd_contract,
    matches_cfd_position,
)

_OBSERVED = "trading_workspace_proposal"
_HISTORY = 300
_ACTIVE_STATES = frozenset({"candidate", "waiting", "ready", "blocked"})
_REVIEW_AFTER_HOLD = timedelta(minutes=5)


@dataclass(frozen=True)
class TradingIdea:
    signal_id: str
    epic: str
    label: str
    strategy: str
    side: str
    signalled_at: datetime
    valid_until: datetime
    entry_low: Decimal | None
    entry_high: Decimal | None
    stop: Decimal | None
    limit: Decimal | None
    technical: Decimal | None
    news: int | None
    provenance: str
    state: str
    reason: str
    hold_until: datetime | None = None
    assisted_news_proof: str | None = None
    demo_revision: str | None = None
    minimum_net_ratio: Decimal = Decimal("1")
    episode_until: datetime | None = None

    @property
    def episode(self) -> tuple[str, str, str]:
        family = DEMO_DECISION_ORIGIN if self.demo_revision is not None else self.strategy
        return (self.epic, family, self.side)


@dataclass(frozen=True)
class WorkspaceProposal:
    reference: str
    idea: TradingIdea
    ticket: ManualDemoTicket | None = None


@dataclass(frozen=True)
class WorkspaceLedger:
    positions: tuple[DemoPosition, ...]
    orders: tuple[DemoWorkingOrder, ...]
    closed: IGClosedTrades | None
    proposal_links: tuple[tuple[str, str], ...] = ()
    scanner_position_ids: frozenset[str] = frozenset()
    manual_position_ids: frozenset[str] = frozenset()
    # Display only. These values never qualify a subsequent execution.
    position_point_values: tuple[tuple[str, Decimal], ...] = ()


@dataclass(frozen=True)
class WorkflowSnapshot:
    opportunities: tuple[WorkspaceProposal, ...] = ()
    history: tuple[WorkspaceProposal, ...] = ()
    ledger: WorkspaceLedger | None = None
    status: str = ""
    pending: bool = False


class TradingWorkflow:
    def __init__(
        self, journal: JournalEventRepository, environment: IGEnvironment, account_id: str,
    ) -> None:
        self._journal = journal
        self.environment = environment
        scoped_id = f"live:{account_id}" if environment is IGEnvironment.LIVE else account_id
        self.account_ref = opaque_ig_account_ref(scoped_id)

    def refresh(
        self, *, now: datetime, ideas: tuple[TradingIdea, ...],
        execution: ManualDemoExecution, preferences: AccountTradingPreferences,
        automatic_suspended: bool,
        reconcile: bool,
        submissions: tuple[WorkspaceProposal, ...] = (),
        execution_for_epic: Callable[[str], ManualDemoExecution] | None = None,
    ) -> WorkflowSnapshot:
        observed = self._journal.latest_account_events(self.account_ref, _OBSERVED, limit=_HISTORY)
        previous = {event.correlation_id: _proposal_from_event(event) for event in observed}
        status = ""
        if reconcile and execution.reconciliation_required():
            try:
                execution.reconcile()
            except ManualDemoError as exc:
                status = exc.code
        active = self._observe(previous, ideas, now)
        allowed = {proposal.reference: proposal for proposal in active}
        if not execution.reconciliation_required() and preferences.mode is TradingMode.MANUAL:
            for requested in submissions:
                proposal = allowed.get(requested.reference)
                if (
                    proposal is None or proposal.idea.signal_id != requested.idea.signal_id
                    or proposal.idea.state != "candidate" or requested.ticket is None
                    or proposal.idea.epic != requested.idea.epic
                    or requested.ticket.epic != proposal.idea.epic
                    or requested.ticket.ticket_id != proposal.reference
                    or requested.ticket.action is not DemoAction.OPEN
                    or requested.ticket.scanner_signal_id != proposal.idea.signal_id
                    or requested.ticket.direction.value != proposal.idea.side.upper()
                    or requested.ticket.entry_band != (
                        proposal.idea.entry_low, proposal.idea.entry_high,
                    )
                    or requested.ticket.scanner_levels != (proposal.idea.stop, proposal.idea.limit)
                    or proposal.idea.assisted_news_proof != requested.ticket.assisted_news_proof
                    or proposal.idea.demo_revision != requested.ticket.demo_revision
                    or proposal.idea.minimum_net_ratio != requested.ticket.minimum_net_ratio
                    or proposal.idea.demo_revision is not None and (
                        self.environment is not IGEnvironment.DEMO
                        or requested.idea.strategy != proposal.idea.strategy
                        or requested.idea.demo_revision != proposal.idea.demo_revision
                    )
                ):
                    status = "proposal_changed"
                    continue
                try:
                    selected = _execution_for(requested.idea.epic, execution, execution_for_epic)
                except ManualDemoError as exc:
                    status = exc.code
                    continue
                status = self._submit(selected, requested)
                if execution.reconciliation_required():
                    break

        proposals = []
        attempted_automatic = bool(submissions)

        def prepare(proposal: WorkspaceProposal) -> tuple[WorkspaceProposal, ManualDemoExecution]:
            proposal = self._read_outcome(proposal, previous.get(proposal.reference))
            if proposal.idea.state == "candidate":
                return self._prepare(
                    proposal, execution, preferences, automatic_suspended=automatic_suspended,
                    execution_for_epic=execution_for_epic,
                )
            return proposal, execution

        prepared = map(prepare, active)
        # Compare actual economics after sizing and charges only among executable
        # DEMO candidates. Keep the existing lazy order of legacy and LIVE paths.
        rank_demo = (
            self.environment is IGEnvironment.DEMO and preferences.mode is TradingMode.AUTOMATIC
            and any(p.idea.demo_revision is not None for p in active)
        )
        ordered = sorted(prepared, key=_execution_priority) if rank_demo else prepared
        for proposal, selected in ordered:
            if (
                proposal.ticket is not None and not attempted_automatic
                and preferences.mode is TradingMode.AUTOMATIC
            ):
                attempted_automatic = True
                self._save(proposal, previous.get(proposal.reference), now)
                previous[proposal.reference] = proposal
                status = self._submit(selected, proposal)
                proposal = self._read_outcome(proposal)
            proposals.append(proposal)
            self._save(proposal, previous.get(proposal.reference), now)

        current_ids = {proposal.reference for proposal in proposals}
        for proposal in previous.values():
            if proposal.reference in current_ids:
                continue
            finished = self._read_outcome(proposal)
            idea = finished.idea
            if idea.state in _ACTIVE_STATES and now >= _review_deadline(idea):
                finished = replace(finished, idea=replace(idea, state="missed", reason="expired"))
            elif idea.state in ("ready", "candidate"):
                finished = _with_status(finished, "waiting", "proposal_changed")
            self._save(finished, proposal, now)
            proposals.append(finished)
        opportunities = tuple(item for item in proposals if item.idea.state in _ACTIVE_STATES)
        history = tuple(item for item in proposals if item.idea.state not in _ACTIVE_STATES)
        return WorkflowSnapshot(
            opportunities, history, status=status, pending=execution.reconciliation_required(),
        )

    def correlate_closures(self, ledger: WorkspaceLedger) -> WorkspaceLedger:
        prefix = "live:" if self.environment is IGEnvironment.LIVE else ""
        outcomes = self._journal.latest_account_events(
            self.account_ref, f"ig_{self.environment.value}_confirmed", limit=_HISTORY,
        )
        proposals: dict[str, set[str]] = {}
        closures: dict[str, set[str]] = {}
        confirmed_positions: set[tuple[str, str]] = set()
        manual_positions = set(ledger.manual_position_ids)
        points = dict(ledger.position_point_values)
        by_epic = {p.epic for p in ledger.positions}
        for result in outcomes:
            position_ref = result.payload.get("position_fingerprint")
            if not isinstance(position_ref, str):
                continue
            if result.payload.get("action") == "close":
                reference = result.payload.get("confirmation_fingerprint")
                if isinstance(reference, str):
                    closures.setdefault(reference, set()).add(position_ref)
            elif result.payload.get("action") in ("open", "pending_create", "pending_edit"):
                action = result.payload["action"]
                if action != "open" and result.instrument_id not in by_epic:
                    continue
                event = self._journal.event(
                    self.account_ref, f"{prefix}{result.correlation_id}:started",
                )
                if event is None:
                    continue
                if action == "open" and result.instrument_id in by_epic:
                    # A Scanner entry can have verified native terms even when
                    # the catalogue is still qualifying the account currency.
                    terms = event_cfd_contract(event)
                    if terms and terms.epic == result.instrument_id:
                        for position in ledger.positions:
                            if (
                                sha256(position.deal_id.encode()).hexdigest() == position_ref
                                and matches_cfd_position(position, terms)
                                and terms.point_value.is_finite() and terms.point_value > 0
                            ):
                                points.setdefault(position.deal_id, terms.point_value)
                if (
                    event.payload.get("origin") == "manual_cfd"
                    and event.payload.get("cfd_contract")
                ):
                    # A deferred fill can have a different deal ID from its working order.
                    # Recover the exact contract, not a fictional link to that order.
                    contract = event_cfd_contract(event)
                    if contract is not None and contract.epic == result.instrument_id:
                        manual_positions.update(
                            p.deal_id for p in ledger.positions if matches_cfd_position(p, contract)
                        )
                elif action == "open" and event.payload.get("origin") in (
                    SCANNER_WORKSPACE_ORIGIN, DEMO_ASSISTED_SCANNER_ORIGIN, DEMO_DECISION_ORIGIN,
                ):
                    confirmed_positions.add((result.instrument_id or "", position_ref))
                    proposals.setdefault(position_ref, set()).add(result.correlation_id)
                    reference = result.payload.get("confirmation_fingerprint")
                    if isinstance(reference, str):
                        proposals.setdefault(reference, set()).add(result.correlation_id)
        scanner_ids = frozenset(
            position.deal_id for position in ledger.positions if (
                position.epic, sha256(position.deal_id.encode()).hexdigest()
            ) in confirmed_positions
        )
        ledger = replace(
            ledger, scanner_position_ids=scanner_ids, position_point_values=tuple(points.items()),
            manual_position_ids=frozenset(manual_positions) - scanner_ids,
        )
        if ledger.closed is None:
            return ledger
        links = []
        for trade in ledger.closed.rows:
            reference = sha256(trade.reference.encode()).hexdigest()
            position_refs = closures.get(reference, set()) | {reference}
            candidates = {
                proposal_id for position_ref in position_refs
                for proposal_id in proposals.get(position_ref, set())
            }
            if len(candidates) == 1:
                links.append((reference, candidates.pop()))
        return replace(ledger, proposal_links=tuple(links))

    def _observe(
        self, previous: dict[str, WorkspaceProposal], ideas: tuple[TradingIdea, ...], now: datetime,
    ) -> tuple[WorkspaceProposal, ...]:
        by_episode: dict[tuple[str, str, str], WorkspaceProposal] = {}
        for item in previous.values():
            deadline = _review_deadline(item.idea)
            if now < deadline and (
                item.idea.state != "missed" or item.idea.demo_revision is not None
            ):
                by_episode.setdefault(item.idea.episode, item)
        results = []
        seen_contracts: set[str] = set()
        for idea in ideas:
            if not idea.signalled_at <= now < idea.valid_until:
                continue
            if idea.demo_revision is not None:
                # The decision service has already resolved cross-strategy vetoes
                # and selected one authorized hypothesis per contract.
                if idea.epic in seen_contracts:
                    continue
                seen_contracts.add(idea.epic)
            recent = by_episode.get(idea.episode)
            if (
                recent is not None and idea.demo_revision is not None
                and recent.idea.state == "missed"
            ):
                continue
            if recent is not None and recent.idea.state in ("sent", "reconcile", "rejected"):
                if (
                    idea.demo_revision is not None
                    and idea.valid_until > _review_deadline(recent.idea)
                ):
                    # Preserve the signal/levels which actually opened the position.
                    # A second strategy extending the episode only moves its end.
                    results.append(replace(
                        recent, idea=replace(recent.idea, episode_until=idea.valid_until),
                    ))
                continue
            earlier_hold = recent.idea.hold_until if recent is not None else None
            hold_until = max(
                (value for value in (idea.hold_until, earlier_hold) if value is not None),
                default=None,
            )
            if hold_until != idea.hold_until:
                idea = replace(idea, hold_until=hold_until)
            proposal = WorkspaceProposal(
                recent.reference if recent is not None else self._reference(idea.signal_id), idea,
            )
            if (
                hold_until is not None and idea.state == "candidate"
                and (now < hold_until or idea.signalled_at < hold_until)
            ):
                proposal = replace(proposal, idea=replace(
                    idea, state="waiting", reason="await_fresh_signal",
                ))
            results.append(proposal)
        return tuple(results)

    def _reference(self, signal_id: str) -> str:
        marker = "L" if self.environment is IGEnvironment.LIVE else "D"
        digest = sha256(f"{self.account_ref}|{signal_id}".encode()).hexdigest()
        return f"TIG{marker}{digest[:24]}"

    def _read_outcome(
        self, proposal: WorkspaceProposal, observed: WorkspaceProposal | None = None,
    ) -> WorkspaceProposal:
        recorded = (
            observed if observed is not None
            and (
                observed.idea.assisted_news_proof != proposal.idea.assisted_news_proof
                or observed.idea.demo_revision != proposal.idea.demo_revision
            ) else proposal
        )
        prefix = "live:" if self.environment is IGEnvironment.LIVE else ""
        result = self._journal.event(self.account_ref, f"{prefix}{proposal.reference}:terminal")
        if result is None:
            started = self._journal.event(self.account_ref, f"{prefix}{proposal.reference}:started")
            return _with_status(recorded, "reconcile", "pending") if started else proposal
        outcome = result.payload.get("result")
        if outcome == "confirmed":
            return _with_status(recorded, "sent", "confirmed")
        if outcome == "cancelled":
            return _with_status(recorded, "missed", str(result.payload.get("reason", "blocked")))
        return _with_status(recorded, "rejected", "rejected")

    def _prepare(
        self, proposal: WorkspaceProposal, execution: ManualDemoExecution,
        preferences: AccountTradingPreferences, *, automatic_suspended: bool,
        execution_for_epic: Callable[[str], ManualDemoExecution] | None,
    ) -> tuple[WorkspaceProposal, ManualDemoExecution]:
        idea = proposal.idea
        reason = None
        if idea.epic != PILOT_EPIC and execution_for_epic is None:
            reason = "product_unsupported"
        elif (
            idea.assisted_news_proof is not None or idea.demo_revision is not None
        ) and self.environment is not IGEnvironment.DEMO:
            reason = "context_changed"
        elif preferences.mode is TradingMode.READ_ONLY:
            reason = "read_only"
        elif preferences.mode is TradingMode.AUTOMATIC:
            if automatic_suspended:
                reason = "suspended"
            elif idea.strategy not in preferences.approved_strategies:
                reason = "strategy_unapproved"
            elif (
                self.environment is IGEnvironment.LIVE
                and not self._journal.has_confirmed_demo_scanner_open()
            ):
                reason = "demo_qualification"
        if reason is not None:
            return _with_status(proposal, "blocked", reason), execution
        if (
            idea.entry_low is None or idea.entry_high is None
            or idea.stop is None or idea.limit is None
        ):
            return _with_status(proposal, "blocked", "invalid_input"), execution
        try:
            execution = _execution_for(idea.epic, execution, execution_for_epic)
            ticket = execution.prepare_scanner_open(
                proposal.reference, idea.side.upper(), signal_id=idea.signal_id,
                entry_band=(idea.entry_low, idea.entry_high), stop_level=idea.stop,
                target_level=idea.limit, assisted_news_proof=idea.assisted_news_proof,
                **({
                    "demo_revision": idea.demo_revision,
                    "minimum_net_ratio": idea.minimum_net_ratio,
                } if idea.demo_revision is not None else {}),
            )
        except ManualDemoError as exc:
            return _with_status(proposal, "blocked", exc.code), execution
        return replace(proposal, ticket=ticket, idea=replace(idea, state="ready")), execution

    @staticmethod
    def _submit(execution: ManualDemoExecution, proposal: WorkspaceProposal) -> str:
        assert proposal.ticket is not None
        try:
            execution.submit(proposal.ticket, openings_blocked=False)
        except ManualDemoError as exc:
            return exc.code
        return "confirmed"

    def _save(
        self, proposal: WorkspaceProposal, previous: WorkspaceProposal | None, now: datetime,
    ) -> None:
        if previous is not None and previous.idea == proposal.idea:
            return
        idea = proposal.idea
        try:
            self._journal.append(JournalEvent(
                f"{proposal.reference}:observe:{uuid4().hex}",
                now, _OBSERVED, proposal.reference, self.account_ref, idea.epic,
                payload={
                    "signal": idea.signal_id, "label": idea.label, "strategy": idea.strategy,
                    "side": idea.side, "signalled_at": idea.signalled_at.isoformat(),
                    "valid_until": idea.valid_until.isoformat(), "state": idea.state,
                    "hold_until": idea.hold_until.isoformat() if idea.hold_until else None,
                    "reason": idea.reason, "entry_low": _decimal_text(idea.entry_low),
                    "entry_high": _decimal_text(idea.entry_high), "stop": _decimal_text(idea.stop),
                    "limit": _decimal_text(idea.limit), "technical": _decimal_text(idea.technical),
                    "news": idea.news, "provenance": idea.provenance,
                    "assisted_news_proof": idea.assisted_news_proof,
                    **({
                        "demo_revision": idea.demo_revision,
                        "minimum_net_ratio": str(idea.minimum_net_ratio),
                        "episode_until": (
                            idea.episode_until.isoformat() if idea.episode_until else None
                        ),
                    } if idea.demo_revision is not None else {}),
                },
            ))
        except DuplicateJournalEventError:
            pass


def read_workspace_ledger(
    broker: IGManualDemoAdapter, *, now: datetime, read_history: bool, currency: str | None = None,
    verified_contracts: tuple[VerifiedCfdContract, ...] = (),
) -> WorkspaceLedger:
    positions = broker.positions()
    orders = broker.working_orders()
    closed = None
    if read_history:
        end = now.replace(microsecond=0)
        currency_args = {"currency": currency} if currency and currency != PILOT_CURRENCY else {}
        closed = broker.closed_trades(
            starts_at_utc=end - timedelta(days=30), ends_at_utc=end, **currency_args,
        )
    contracts = {c.epic: c for c in verified_contracts}
    manual_ids = frozenset(
        p.deal_id for p in positions if p.epic in contracts
        and matches_cfd_position(p, contracts[p.epic])
    )
    return WorkspaceLedger(
        positions, orders, closed, manual_position_ids=manual_ids,
        position_point_values=tuple(
            (p.deal_id, contracts[p.epic].point_value) for p in positions if p.deal_id in manual_ids
        ),
    )


def _with_status(proposal: WorkspaceProposal, state: str, reason: str) -> WorkspaceProposal:
    return replace(proposal, ticket=None, idea=replace(proposal.idea, state=state, reason=reason))


def _execution_priority(
    prepared: tuple[WorkspaceProposal, ManualDemoExecution],
) -> tuple[bool, Decimal, str, str]:
    proposal, _ = prepared
    ratio = proposal.ticket.estimated_net_ratio if proposal.ticket else None
    return ratio is None, -(ratio or Decimal(0)), proposal.idea.epic, proposal.idea.signal_id


def _execution_for(
    epic: str, pilot: ManualDemoExecution,
    factory: Callable[[str], ManualDemoExecution] | None,
) -> ManualDemoExecution:
    if factory is not None:
        return factory(epic)
    if epic == PILOT_EPIC:
        return pilot
    raise ManualDemoError("product_unsupported")


def _decimal_text(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _proposal_from_event(event: JournalEvent) -> WorkspaceProposal:
    data = event.payload
    return WorkspaceProposal(event.correlation_id, TradingIdea(
        data["signal"], event.instrument_id or "", data["label"], data["strategy"], data["side"],
        datetime.fromisoformat(data["signalled_at"]), datetime.fromisoformat(data["valid_until"]),
        _decimal(data["entry_low"]), _decimal(data["entry_high"]), _decimal(data["stop"]),
        _decimal(data["limit"]), _decimal(data["technical"]), data["news"], data["provenance"],
        data["state"], data["reason"],
        datetime.fromisoformat(data["hold_until"]) if data.get("hold_until") else None,
        data.get("assisted_news_proof"),
        data.get("demo_revision"), Decimal(data.get("minimum_net_ratio", "1")),
        datetime.fromisoformat(data["episode_until"]) if data.get("episode_until") else None,
    ))


def _decimal(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def _review_deadline(idea: TradingIdea) -> datetime:
    deadline = max(idea.valid_until, idea.episode_until or idea.valid_until)
    return max(deadline, idea.hold_until + _REVIEW_AFTER_HOLD) if idea.hold_until else deadline
