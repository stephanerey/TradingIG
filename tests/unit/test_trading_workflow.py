from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import cast

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC, IGClosedTrade, IGClosedTrades
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.analysis import StrategyId
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import (
    DEMO_ASSISTED_SCANNER_ORIGIN,
    DEMO_DECISION_ORIGIN,
    SCANNER_WORKSPACE_ORIGIN,
    DemoAction,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoTicket,
)
from trading_ig_assistant.services.trading_workflow import (
    TradingIdea,
    TradingWorkflow,
    WorkflowSnapshot,
    WorkspaceLedger,
    WorkspaceProposal,
)

_NOW = datetime(2026, 12, 12, 15, tzinfo=UTC)
_ACCOUNT = "fixture-account"
_STRATEGY = StrategyId.BREAKOUT.value
_MANUAL = AccountTradingPreferences(mode=TradingMode.MANUAL)
_AUTO = AccountTradingPreferences(mode=TradingMode.AUTOMATIC, approved_strategies=(_STRATEGY,))


class FixtureExecution:
    """Keep the real SQLite start/terminal protocol with a fictitious broker response."""

    def __init__(
        self, journal: JournalEventRepository, scope: TradingWorkflow,
        *, now: datetime = _NOW, confirm: bool = True,
    ) -> None:
        self._journal = journal
        self._environment = scope.environment
        self._account_ref = scope.account_ref
        self.now = now
        self.confirm = confirm
        self.prepared: list[ManualDemoTicket] = []
        self.sent: list[ManualDemoTicket] = []
        self.reconciliation_reads = 0

    def prepare_scanner_open(
        self, reference: str, direction: str, *, signal_id: str,
        entry_band: tuple[Decimal, Decimal], stop_level: Decimal, target_level: Decimal,
        assisted_news_proof: str | None = None,
        demo_revision: str | None = None, minimum_net_ratio: Decimal = Decimal("1"),
    ) -> ManualDemoTicket:
        if self.reconciliation_required():
            raise ManualDemoError("blocked")
        quote = entry_band[0]
        ticket = ManualDemoTicket(
            reference, DemoAction.OPEN, self._account_ref, PILOT_EPIC,
            OrderDirection(direction), Decimal("0.5"), self.now,
            stop_distance=abs(quote - stop_level), limit_distance=abs(target_level - quote),
            quote_price=quote, environment=self._environment, entry_band=entry_band,
            scanner_signal_id=signal_id, scanner_levels=(stop_level, target_level),
            assisted_news_proof=assisted_news_proof,
            demo_revision=demo_revision, minimum_net_ratio=minimum_net_ratio,
            estimated_loss_at_stop=abs(quote - stop_level),
            estimated_net_target_gain=abs(quote - target_level),
        )
        self.prepared.append(ticket)
        return ticket

    def submit(self, ticket: ManualDemoTicket, *, openings_blocked: bool) -> None:
        assert not openings_blocked
        assert ticket.account_ref == self._account_ref
        assert ticket.environment is self._environment
        origin = (
            DEMO_ASSISTED_SCANNER_ORIGIN if ticket.assisted_news_proof else SCANNER_WORKSPACE_ORIGIN
        )
        if ticket.demo_revision is not None:
            origin = DEMO_DECISION_ORIGIN
        started = self._event(
            ticket.ticket_id, "started", {"action": "open", "origin": origin},
        )
        if not self._journal.reserve_manual_ig_event(started, environment=self._environment.value):
            raise ManualDemoError("blocked")
        self.sent.append(ticket)
        if not self.confirm:
            raise ManualDemoError("pending")
        self._finish(ticket.ticket_id)

    def record_independent_order(self, reference: str) -> None:
        self._journal.append(self._event(reference, "started", {"action": "open"}))
        self._finish(reference)

    def reconciliation_required(self) -> bool:
        return self._pending_event() is not None

    def reconcile(self) -> None:
        self.reconciliation_reads += 1
        event = self._pending_event()
        if event is not None:
            if not self.confirm:
                raise ManualDemoError("pending")
            self._finish(event.correlation_id)

    def _pending_event(self) -> JournalEvent | None:
        return self._journal.pending_manual_ig_event(
            self._account_ref, environment=self._environment.value,
        )

    def _finish(self, reference: str) -> None:
        self._journal.append(self._event(
            reference, "confirmed", {"action": "open", "result": "confirmed"},
        ))

    def _event(self, reference: str, status: str, payload: dict[str, str]) -> JournalEvent:
        id_prefix = "live:" if self._environment is IGEnvironment.LIVE else ""
        suffix = "started" if status == "started" else "terminal"
        return JournalEvent(
            f"{id_prefix}{reference}:{suffix}", self.now, f"ig_{self._environment.value}_{status}",
            reference, self._account_ref, PILOT_EPIC, payload=payload,
        )


def _journal(directory: Path) -> JournalEventRepository:
    store = SQLiteStore(directory / "workflow.sqlite")
    store.initialize()
    return JournalEventRepository(store)


def _signal(
    signal_id: str = "first-signal",
    *,
    signalled_at: datetime = _NOW,
    valid_until: datetime = _NOW + timedelta(seconds=30),
) -> TradingIdea:
    return TradingIdea(
        signal_id, PILOT_EPIC, "France 40", _STRATEGY, "buy", signalled_at, valid_until,
        Decimal("8000"), Decimal("8002"), Decimal("7990"), Decimal("8020"),
        Decimal("75"), 12, "fixture-source", "candidate", "qualified",
    )


def _refresh(
    workflow: TradingWorkflow,
    execution: FixtureExecution,
    *,
    now: datetime = _NOW,
    ideas: tuple[TradingIdea, ...] = (),
    preferences: AccountTradingPreferences = _MANUAL,
    submissions: tuple[WorkspaceProposal, ...] = (),
    reconcile: bool = False,
) -> WorkflowSnapshot:
    execution.now = now
    return workflow.refresh(
        now=now, ideas=ideas, execution=cast(ManualDemoExecution, execution),
        preferences=preferences, submissions=submissions,
        automatic_suspended=False, reconcile=reconcile,
    )


def test_scanner_proposal_appears_without_a_click_and_missed_persists(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    idea = _signal()
    initial = _refresh(workflow, execution, ideas=(idea,))
    (proposal,) = initial.opportunities
    assert proposal.idea.state == "ready"
    assert proposal.ticket is not None and proposal.ticket.scanner_signal_id == idea.signal_id
    assert not execution.sent

    past_deadline = idea.valid_until + timedelta(seconds=1)
    reopened = _journal(tmp_path)
    restored = TradingWorkflow(reopened, IGEnvironment.DEMO, _ACCOUNT)
    after_expiry = _refresh(restored, execution, now=past_deadline)
    assert not after_expiry.opportunities
    (missed,) = after_expiry.history
    assert (missed.reference, missed.idea.state, missed.idea.reason) == (
        proposal.reference, "missed", "expired",
    )

    reopened_again = TradingWorkflow(_journal(tmp_path), IGEnvironment.DEMO, _ACCOUNT)
    again = _refresh(reopened_again, execution, now=past_deadline + timedelta(seconds=1))
    assert again.history == after_expiry.history
    assert not execution.sent


def test_manual_confirmation_requires_the_same_assisted_news_proof(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    idea = replace(_signal(), assisted_news_proof="d" * 64)
    (proposal,) = _refresh(workflow, execution, ideas=(idea,)).opportunities
    assert proposal.ticket is not None
    assert proposal.ticket.assisted_news_proof == idea.assisted_news_proof

    revoked = replace(idea, assisted_news_proof=None)
    current = _refresh(
        workflow, execution, now=_NOW + timedelta(seconds=1), ideas=(revoked,),
        submissions=(proposal,),
    )
    assert current.status == "proposal_changed"
    assert not execution.sent


def test_report_requires_new_signal_after_announcement_and_reuses_the_proposal(
    tmp_path: Path,
) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    hold_until = _NOW + timedelta(minutes=1)
    reported = replace(_signal(), state="waiting", reason="calendar_hold", hold_until=hold_until)
    (proposal,) = _refresh(workflow, execution, ideas=(reported,)).opportunities
    assert proposal.ticket is None and not execution.prepared

    # A previous M1 signal can remain individually valid just after the report.
    before_release = _signal(
        "pre-announcement", signalled_at=hold_until - timedelta(seconds=10),
        valid_until=hold_until + timedelta(seconds=20),
    )
    reopened = TradingWorkflow(_journal(tmp_path), IGEnvironment.DEMO, _ACCOUNT)
    missing_calendar = replace(before_release, state="waiting", reason="calendar_coverage_unknown")
    (waiting_for_coverage,) = _refresh(
        reopened, execution, now=hold_until + timedelta(seconds=1), ideas=(missing_calendar,),
    ).opportunities
    assert waiting_for_coverage.reference == proposal.reference
    assert waiting_for_coverage.idea.hold_until == hold_until

    paused = _refresh(
        reopened, execution, now=hold_until + timedelta(seconds=2), ideas=(before_release,),
    )
    (same_proposal,) = paused.opportunities
    assert same_proposal.reference == proposal.reference
    assert same_proposal.idea.reason == "await_fresh_signal"
    assert same_proposal.ticket is None and not execution.prepared

    after_release = _signal(
        "post-announcement", signalled_at=hold_until + timedelta(seconds=3),
        valid_until=hold_until + timedelta(seconds=30),
    )
    now = hold_until + timedelta(seconds=4)
    (ready,) = _refresh(reopened, execution, now=now, ideas=(after_release,)).opportunities
    assert ready.reference == proposal.reference
    assert ready.ticket is not None and ready.ticket.scanner_signal_id == after_release.signal_id
    assert not execution.sent

    confirmed = _refresh(
        reopened, execution, now=now + timedelta(seconds=1),
        ideas=(after_release,), submissions=(ready,),
    )
    assert len(execution.sent) == 1
    assert [(item.reference, item.idea.state) for item in confirmed.history] == [
        (proposal.reference, "sent"),
    ]


def test_pending_mutation_reconciles_after_relaunch_without_reemission(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow, confirm=False)
    idea = _signal()
    first = _refresh(workflow, execution, ideas=(idea,), preferences=_AUTO)
    assert first.pending
    (pending,) = first.history
    assert pending.idea.state == "reconcile"
    assert len(execution.sent) == 1

    reopened = _journal(tmp_path)
    restored = TradingWorkflow(reopened, IGEnvironment.DEMO, _ACCOUNT)
    resumed = FixtureExecution(reopened, restored, confirm=False)
    unresolved = _refresh(
        restored, resumed, now=_NOW + timedelta(seconds=1),
        ideas=(idea,), preferences=_AUTO, reconcile=True,
    )
    assert unresolved.pending
    assert unresolved.history[0].reference == pending.reference
    assert not resumed.sent and resumed.reconciliation_reads == 1

    resumed.confirm = True
    resolved = _refresh(
        restored, resumed, now=_NOW + timedelta(seconds=2),
        ideas=(idea,), preferences=_AUTO, reconcile=True,
    )
    assert not resolved.pending
    assert resolved.history[0].idea.state == "sent"
    assert not resumed.sent and resumed.reconciliation_reads == 2


def test_new_m1_signal_does_not_replace_the_evidence_of_the_sent_order(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    accepted = _refresh(workflow, execution, ideas=(_signal(),), preferences=_AUTO)
    now = _NOW + timedelta(seconds=2)
    renewed = _refresh(
        workflow, execution, now=now, ideas=(_signal("next-signal", signalled_at=now),),
        preferences=_AUTO,
    )
    assert renewed.history == accepted.history
    assert not renewed.opportunities and len(execution.sent) == 1


def test_closed_pnl_links_only_when_broker_identities_match(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    position = sha256(b"position-fixture").hexdigest()
    closed = sha256(b"transaction-fixture").hexdigest()
    journal.append(execution._event(
        "proposal-ref", "started", {"action": "open", "origin": "scanner_workspace"},
    ))
    journal.append(execution._event("proposal-ref", "confirmed", {
        "action": "open", "result": "confirmed", "position_fingerprint": position,
    }))
    journal.append(execution._event("fixture-close", "confirmed", {
        "action": "close", "result": "confirmed", "position_fingerprint": position,
        "confirmation_fingerprint": closed,
    }))
    trades = IGClosedTrades((
        IGClosedTrade("transaction-fixture", _NOW, "France 40", "EUR", Decimal(5), None, None),
        IGClosedTrade("unmatched-fixture", _NOW, "France 40", "EUR", Decimal(6), None, None),
    ), truncated=False)
    ledger = WorkspaceLedger((), (), trades)
    assert workflow.correlate_closures(ledger).proposal_links == ((closed, "proposal-ref"),)
    other_scope = TradingWorkflow(journal, IGEnvironment.LIVE, _ACCOUNT)
    assert not other_scope.correlate_closures(ledger).proposal_links


def test_manual_selection_from_demo_cannot_be_submitted_on_live(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    demo = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    demo_execution = FixtureExecution(journal, demo)
    idea = _signal()
    (selected,) = _refresh(demo, demo_execution, ideas=(idea,)).opportunities

    live = TradingWorkflow(journal, IGEnvironment.LIVE, _ACCOUNT)
    live_execution = FixtureExecution(journal, live)
    switched = _refresh(
        live, live_execution, now=_NOW + timedelta(seconds=1),
        ideas=(idea,), submissions=(selected,),
    )
    (live_proposal,) = switched.opportunities
    assert switched.status == "proposal_changed"
    assert live_proposal.reference != selected.reference
    assert not live_execution.sent


def test_demo_decision_episode_survives_strategy_switch_and_restart(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    policy = replace(_AUTO, approved_strategies=(_STRATEGY, StrategyId.TREND_FOLLOW.value))
    first = replace(_signal(), demo_revision="v2:1")
    accepted = _refresh(workflow, execution, ideas=(first,), preferences=policy)
    assert accepted.history[0].idea.state == "sent"
    assert len(execution.sent) == 1 and not journal.has_confirmed_demo_scanner_open()

    def update(seconds: int) -> WorkflowSnapshot:
        now = _NOW + timedelta(seconds=seconds)
        next_signal = replace(
            _signal(str(seconds), signalled_at=now, valid_until=now + timedelta(seconds=30)),
            strategy=StrategyId.TREND_FOLLOW.value, demo_revision=f"v2:{seconds}",
        )
        restarted = TradingWorkflow(_journal(tmp_path), IGEnvironment.DEMO, _ACCOUNT)
        return _refresh(restarted, execution, now=now, ideas=(next_signal,), preferences=policy)

    for offset in (20, 40, 60):
        state = update(offset)
        assert not state.opportunities and len(execution.sent) == 1
        assert state.history[0].idea.signal_id == first.signal_id
        assert state.history[0].idea.demo_revision == first.demo_revision
    update(100)
    assert len(execution.sent) == 2  # gap after the last signal expired
    assert not journal.has_confirmed_demo_scanner_open()


def test_demo_decision_stale_preview_and_origin_blocked_in_live(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    idea = replace(_signal(), demo_revision="v2:1", minimum_net_ratio=Decimal("1.2"))
    (preview,) = _refresh(workflow, execution, ideas=(idea,)).opportunities
    assert preview.ticket is not None and preview.ticket.minimum_net_ratio == Decimal("1.2")
    for changed in (
        replace(idea, demo_revision="v2:2"), replace(idea, minimum_net_ratio=Decimal("1.3")),
    ):
        state = _refresh(workflow, execution, ideas=(changed,), submissions=(preview,))
        assert state.status == "proposal_changed" and not execution.sent
    live = TradingWorkflow(journal, IGEnvironment.LIVE, _ACCOUNT)
    live_execution = FixtureExecution(journal, live)
    for policy in (_MANUAL, _AUTO):
        blocked = _refresh(live, live_execution, ideas=(idea,), preferences=policy)
        assert blocked.opportunities[0].idea.reason == "context_changed"
        assert not live_execution.sent and not live_execution.prepared


def test_demo_decision_compares_net_ratios_before_spending_single_attempt(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    first = replace(_signal("A"), demo_revision="v2:1")
    second = replace(
        _signal("B"), demo_revision="v2:2", epic="IX.TEST.B.IP", limit=Decimal("8030"),
    )
    third = replace(second, epic="IX.TEST.C.IP", signal_id="C", demo_revision="v2:3")
    state = workflow.refresh(
        now=_NOW, ideas=(first, third, second), execution=cast(ManualDemoExecution, execution),
        preferences=_AUTO, reconcile=False, automatic_suspended=False,
        execution_for_epic=lambda _: cast(ManualDemoExecution, execution),
    )
    assert len(execution.prepared) == 3 and len(execution.sent) == 1
    assert execution.sent[0].scanner_signal_id == "B"
    assert state.history[0].idea.signal_id == "B"
    assert not journal.has_confirmed_demo_scanner_open()


def test_demo_decision_closure_correlates_without_live_qualification(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    execution = FixtureExecution(journal, workflow)
    position = sha256(b"demo-new-position").hexdigest()
    closed = sha256(b"demo-closure").hexdigest()
    journal.append(execution._event(
        "v2ref", "started", {"action": "open", "origin": DEMO_DECISION_ORIGIN},
    ))
    journal.append(execution._event("v2ref", "confirmed", {
        "action": "open", "result": "confirmed", "position_fingerprint": position,
    }))
    journal.append(execution._event("v2closed", "confirmed", {
        "action": "close", "result": "confirmed", "position_fingerprint": position,
        "confirmation_fingerprint": closed,
    }))
    trades = IGClosedTrades((
        IGClosedTrade("demo-closure", _NOW, "France 40", "EUR", Decimal(5), None, None),
    ), truncated=False)
    ledger = WorkspaceLedger((), (), trades)
    assert workflow.correlate_closures(ledger).proposal_links == ((closed, "v2ref"),)
    assert not journal.has_confirmed_demo_scanner_open()
    live = TradingWorkflow(journal, IGEnvironment.LIVE, _ACCOUNT)
    other = FixtureExecution(journal, live)
    blocked = _refresh(live, other, ideas=(_signal(),), preferences=_AUTO)
    assert blocked.opportunities[0].idea.reason == "demo_qualification" and not other.sent


def test_live_automatic_uses_demo_scanner_qualification_and_its_own_reference(
    tmp_path: Path,
) -> None:
    journal = _journal(tmp_path)
    demo = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    live = TradingWorkflow(journal, IGEnvironment.LIVE, _ACCOUNT)
    demo_execution = FixtureExecution(journal, demo)
    live_execution = FixtureExecution(journal, live)
    demo_execution.record_independent_order("legacy-demo-order")
    first = _refresh(live, live_execution, ideas=(_signal(),), preferences=_AUTO)
    (blocked,) = first.opportunities
    assert blocked.idea.reason == "demo_qualification" and not live_execution.sent

    accepted = _refresh(demo, demo_execution, ideas=(_signal(),), preferences=_AUTO)
    assert accepted.history[0].idea.state == "sent"
    assert demo.account_ref != live.account_ref
    assert accepted.history[0].reference != blocked.reference
    accepted_live = _refresh(
        live, live_execution, now=_NOW + timedelta(seconds=1), ideas=(_signal(),),
        preferences=_AUTO,
    )
    assert accepted_live.history[0].reference == blocked.reference
    assert accepted_live.history[0].idea.state == "sent"
    assert len(live_execution.sent) == 1

    other_live = TradingWorkflow(journal, IGEnvironment.LIVE, "other-account")
    other_execution = FixtureExecution(journal, other_live)
    other = _refresh(other_live, other_execution)
    assert not other.opportunities and not other.history
