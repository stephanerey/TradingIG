from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import cast

from test_ig_session_runtime import FakeReadOnlyAdapter, _request
from test_trading_workflow import (
    _ACCOUNT,
    _AUTO,
    _MANUAL,
    _NOW,
    FixtureExecution,
    _journal,
    _signal,
)

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.products import ProductType, TradableProduct
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences
from trading_ig_assistant.services.manual_demo_execution import ManualDemoExecution
from trading_ig_assistant.services.trading_workflow import (
    TradingIdea,
    TradingWorkflow,
    WorkflowSnapshot,
    WorkspaceProposal,
)

_GOLD = "CS.D.CFEGOLD.CEF.IP"
_NASDAQ = "IX.D.NASDAQ.IFD.IP"


class _ContractExecution(FixtureExecution):
    def __init__(self, journal, workflow, epic, *, confirm=True):
        super().__init__(journal, workflow, confirm=confirm)
        self.epic = epic

    def prepare_scanner_open(self, *args, **kwargs):
        ticket = replace(super().prepare_scanner_open(*args, **kwargs), epic=self.epic)
        self.prepared[-1] = ticket
        return ticket

    def submit(self, ticket, *, openings_blocked):
        assert ticket.epic == self.epic
        super().submit(ticket, openings_blocked=openings_blocked)

    def _event(self, reference, status, payload):
        event = super()._event(reference, status, payload)
        started = self._pending_event() if status != "started" else None
        if started is not None and started.correlation_id == reference:
            return replace(event, instrument_id=started.instrument_id)
        return replace(event, instrument_id=self.epic)


def _refresh_cfds(
    workflow: TradingWorkflow,
    pilot: _ContractExecution,
    children: dict[str, _ContractExecution],
    ideas: tuple[TradingIdea, ...],
    *,
    preferences: AccountTradingPreferences = _MANUAL,
    submissions: tuple[WorkspaceProposal, ...] = (),
    reconcile: bool = False,
    after_seconds: int = 0,
) -> WorkflowSnapshot:
    now = _NOW + timedelta(seconds=after_seconds)
    for engine in (pilot, *children.values()):
        engine.now = now
    return workflow.refresh(
        now=now,
        ideas=ideas,
        execution=cast(ManualDemoExecution, pilot),
        execution_for_epic=cast(
            Callable[[str], ManualDemoExecution], {PILOT_EPIC: pilot, **children}.__getitem__,
        ),
        preferences=preferences,
        automatic_suspended=False,
        reconcile=reconcile,
        submissions=submissions,
    )


def test_demo_manual_routes_confirmed_proposals_to_their_exact_epics(tmp_path):
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    pilot = _ContractExecution(journal, workflow, PILOT_EPIC)
    gold, nasdaq = (_ContractExecution(journal, workflow, epic) for epic in (_GOLD, _NASDAQ))
    children = {_GOLD: gold, _NASDAQ: nasdaq}
    ideas = (
        _signal("pilot"),
        replace(_signal("gold"), epic=_GOLD),
        replace(_signal("tech"), epic=_NASDAQ),
    )

    visible = _refresh_cfds(workflow, pilot, children, ideas)
    assert tuple(item.ticket.epic for item in visible.opportunities) == (PILOT_EPIC, _GOLD, _NASDAQ)
    assert not any(engine.sent for engine in (pilot, gold, nasdaq))
    assert [len(engine.prepared) for engine in (pilot, gold, nasdaq)] == [1, 1, 1]
    finished = _refresh_cfds(
        workflow, pilot, children, ideas, submissions=visible.opportunities, after_seconds=1
    )
    assert [engine.sent[0].epic for engine in (pilot, gold, nasdaq)] == [PILOT_EPIC, _GOLD, _NASDAQ]
    assert {item.idea.epic: item.idea.state for item in finished.history} == {
        PILOT_EPIC: "sent",
        _GOLD: "sent",
        _NASDAQ: "sent",
    }
    assert {
        event.instrument_id
        for event in journal.list_events()
        if event.event_type == "ig_demo_started"
    } == {PILOT_EPIC, _GOLD, _NASDAQ}


def test_manual_confirmation_cannot_swap_epic_of_a_journaled_signal(tmp_path):
    journal = _journal(tmp_path)
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    pilot = _ContractExecution(journal, workflow, PILOT_EPIC)
    gold = _ContractExecution(journal, workflow, _GOLD)
    idea = _signal()
    (ready,) = _refresh_cfds(workflow, pilot, {_GOLD: gold}, (idea,)).opportunities
    assert ready.ticket is not None
    altered = replace(
        ready, idea=replace(ready.idea, epic=_GOLD), ticket=replace(ready.ticket, epic=_GOLD)
    )
    result = _refresh_cfds(
        workflow, pilot, {_GOLD: gold}, (idea,), submissions=(altered,), after_seconds=1
    )
    assert result.status == "proposal_changed"
    assert not pilot.sent and not gold.sent
    assert all(event.event_type != "ig_demo_started" for event in journal.list_events())


def test_manual_confirmation_requires_unchanged_levels_with_same_signal_id(tmp_path):
    workflow = TradingWorkflow(_journal(tmp_path), IGEnvironment.DEMO, _ACCOUNT)
    pilot = _ContractExecution(_journal(tmp_path), workflow, PILOT_EPIC)
    idea = _signal()
    (ready,) = _refresh_cfds(workflow, pilot, {}, (idea,)).opportunities

    result = _refresh_cfds(
        workflow, pilot, {}, (replace(idea, stop=idea.stop - Decimal(1)),),
        submissions=(ready,), after_seconds=1,
    )

    assert result.status == "proposal_changed"
    assert not pilot.sent


def test_live_automatic_uses_demo_permit_and_reconciles_exact_cfd_without_retry(tmp_path):
    journal = _journal(tmp_path)
    demo = TradingWorkflow(journal, IGEnvironment.DEMO, _ACCOUNT)
    live = TradingWorkflow(journal, IGEnvironment.LIVE, _ACCOUNT)
    demo_pilot, demo_gold = (
        _ContractExecution(journal, demo, epic) for epic in (PILOT_EPIC, _GOLD)
    )
    live_pilot = _ContractExecution(journal, live, PILOT_EPIC, confirm=False)
    live_gold = _ContractExecution(journal, live, _GOLD, confirm=False)
    live_children = {_GOLD: live_gold}
    idea = replace(_signal("gold"), epic=_GOLD)

    (blocked,) = _refresh_cfds(
        live, live_pilot, live_children, (idea,), preferences=_AUTO
    ).opportunities
    assert blocked.idea.reason == "demo_qualification" and not live_gold.prepared
    completed = _refresh_cfds(demo, demo_pilot, {_GOLD: demo_gold}, (idea,), preferences=_AUTO)
    assert completed.history[0].idea.state == "sent"
    assert journal.has_confirmed_demo_scanner_open()
    unknown = _refresh_cfds(
        live, live_pilot, live_children, (idea,), preferences=_AUTO, after_seconds=1
    )
    assert unknown.pending and unknown.history[0].idea.state == "reconcile"
    assert [ticket.epic for ticket in live_gold.sent] == [_GOLD] and not live_pilot.sent
    assert unknown.history[0].reference != completed.history[0].reference

    restored = TradingWorkflow(journal, IGEnvironment.LIVE, _ACCOUNT)
    live_pilot.confirm = live_gold.confirm = True
    reconciled = _refresh_cfds(
        restored,
        live_pilot,
        live_children,
        (idea,),
        preferences=_AUTO,
        reconcile=True,
        after_seconds=2,
    )
    assert reconciled.history[0].idea.state == "sent" and not reconciled.pending
    assert live_pilot.reconciliation_reads + live_gold.reconciliation_reads == 1
    assert len(live_gold.sent) == 1 and not live_pilot.sent
    assert [
        event.instrument_id
        for event in journal.list_events()
        if event.event_type == "ig_live_confirmed"
    ] == [_GOLD]


def test_scanner_cfd_quote_requires_exact_current_ig_owner_currency_and_live_tick():
    runtime = TradingRuntime(
        now_provider=lambda: _NOW, ig_adapter_factory=lambda _: FakeReadOnlyAdapter()
    )
    owner = runtime.connect_ig_read_only(_request())
    generation = runtime.begin_generation()
    runtime.publish_account_header(
        replace(
            runtime.read_account_header(),
            ig_rest_status="connected",
            ig_stream_status="live",
            account_id=owner.current_account_id,
        )
    )
    catalogue = build_catalogue_projection(
        generation_id=generation,
        query=None,
        generated_at_utc=_NOW,
        products=(TradableProduct(_GOLD, "Spot Gold", ProductType.CASH_OR_DFB, currency="USD"),),
    )
    assert runtime.publish_catalogue(
        replace(catalogue, rows=(replace(catalogue.rows[0], exact_identity=True),))
    )
    quote = Quote(
        _GOLD,
        3600,
        3601,
        timestamp_ms=int(_NOW.timestamp() * 1_000),
        raw={"CURRENCY0": "USD", "DELAY": "0"},
    )

    def publish(value: Quote) -> bool:
        return runtime.publish_live_catalogue_quote(
            generation_id=generation, quote=value, received_at_utc=_NOW
        )

    assert not publish(replace(quote, epic=_NASDAQ))
    assert publish(replace(quote, snapshot=True))
    assert runtime.read_scanner_cfd_quote(generation, owner, _GOLD, "USD") is None
    assert publish(quote)
    evidence = runtime.read_scanner_cfd_quote(generation, owner, _GOLD, "USD")
    assert evidence is not None and evidence.offer == Decimal("3601")
    assert runtime.read_scanner_cfd_quote(generation, owner, _GOLD, "EUR") is None
    assert runtime.read_scanner_cfd_quote(generation, replace(owner), _GOLD, "USD") is None
    assert runtime.read_scanner_cfd_quote(generation + 1, owner, _GOLD, "USD") is None
    assert publish(replace(quote, raw={"CURRENCY0": "USD", "DELAY": "1"}))
    assert runtime.read_scanner_cfd_quote(generation, owner, _GOLD, "USD") is None
    assert publish(quote)
    assert runtime.read_scanner_cfd_quote(generation, owner, _GOLD, "USD") is not None
    owner.current_account_id = "ACCOUNT-B"
    assert runtime.read_scanner_cfd_quote(generation, owner, _GOLD, "USD") is None
