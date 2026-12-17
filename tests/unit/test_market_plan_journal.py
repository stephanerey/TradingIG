from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from scripts.replay_market_plans import france_40_replay_case
from trading_ig_assistant.adapters.openai_market_plans import MarketPlansAnalysis, MarketPlanSource
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_plans import MarketPlanDecision, MarketTriggerOperator
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_plan_journal import (
    MarketPlanJournal,
    analysis_event,
    outcome_event,
    plan_event,
)


@pytest.fixture
def archive(tmp_path):
    store = SQLiteStore(tmp_path / "local.sqlite")
    store.initialize()
    repository = JournalEventRepository(store)
    return repository, MarketPlanJournal(repository)


def test_market_plan_recovery_decodes_only_own_scoped_last_valid_revision(archive):
    repository, journal = archive
    snapshot, plan = france_40_replay_case(SignalSide.BUY)
    at = snapshot.as_of_utc + timedelta(minutes=1)
    later_snapshot = replace(snapshot, snapshot_id="later-fixture", as_of_utc=at)
    terminal = replace(
        plan, revision=plan.revision + 1, evaluated_at_utc=at, snapshot_id="later-fixture",
        decision=MarketPlanDecision.DISCARDED, reason="STRUCTURE_INVALIDATED", economics=None,
    )
    first = plan_event("private-demo", plan, snapshot)
    last = plan_event("private-demo", terminal, later_snapshot)
    other = plan_event("private-live", plan, snapshot)
    assisted = replace(plan, origin="ai", trigger_operator=MarketTriggerOperator.AT_OR_ABOVE)
    ai_event = plan_event("private-demo", assisted, snapshot)
    journal.append((last,))
    journal.append((last, first, first, other, ai_event))
    repository.append(replace(last, event_id=f"{last.event_id}-invalid"))

    events = repository.list_events()
    assert len(events) == 5
    assert "private-demo" not in repr(first)
    assert first.account_ref != other.account_ref
    assert journal.recover(
        "private-demo", (snapshot.market,), origins=("technical",),
    ) == (terminal,)
    assert journal.recover("private-demo", (snapshot.market,), origins=("ai",)) == (assisted,)
    assert journal.recover("private-live", (snapshot.market,)) == (plan,)
    assert journal.recover("private-unrelated", (snapshot.market,)) == ()
    assert first.payload["snapshot"]["quote"]["ask"] == "8232.60"
    with pytest.raises(ValueError, match="different evidence"):
        journal.append((replace(last, payload={**last.payload, "changed": True}),))


def test_analysis_outcome_and_broker_event_names_remain_distinct(archive):
    repository, journal = archive
    snapshot, plan = france_40_replay_case(SignalSide.SELL)
    received = snapshot.as_of_utc + timedelta(seconds=2)
    response = MarketPlansAnalysis(
        "model-test", "prompt-test", "Synthèse de marché", snapshot.market.value, (),
        (MarketPlanSource("src", "Publication", "https://example.test/announcement"),),
    )
    result = analysis_event(
        "private", response, (snapshot,), received_at_utc=received, status="late",
    )
    outcome = outcome_event("private", plan, snapshot, outcome="ABSTAINED", reason=plan.reason)
    journal.append((result, outcome))
    assert journal.recover("private", (snapshot.market,)) == ()
    assert result.payload["status"] == "late"
    assert result.payload["result"]["prompt_version"] == "prompt-test"
    assert result.payload["result"]["sources"][0]["url"] == "https://example.test/announcement"
    assert outcome.pnl_amount is None
    with pytest.raises(ValueError, match="only advisory"):
        journal.append((JournalEvent("broker", received, "ig_demo_started", "broker", "private"),))
    assert len(repository.list_events()) == 2


@pytest.mark.parametrize("side", (SignalSide.BUY, SignalSide.SELL))
def test_france_40_replay_reproduces_ask_bid_economics(side):
    snapshot, plan = france_40_replay_case(side)
    assert snapshot.quote is not None and plan.economics is not None
    assert plan.decision is MarketPlanDecision.REJECT_AT_PRICE
    assert plan.zone_low <= snapshot.quote.price(plan.price_basis) <= plan.zone_high
    assert plan.economics.entry == Decimal("8232.60" if side is SignalSide.BUY else "8230.10")
    assert plan.economics.risk_points == Decimal("5.56")
    assert plan.economics.reward_points == Decimal("3.02")
    assert plan.economics.reward_risk.quantize(Decimal("0.01")) == Decimal("0.54")
