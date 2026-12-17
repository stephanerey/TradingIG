"""Translate cited research into locally evaluable, time-scoped hypotheses."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlanAnalysis,
    MarketPlansAnalysis,
)
from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlanScenario as ResearchScenario,
)
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_plans import (
    MarketPlan,
    MarketPlanDecision,
    MarketPlanScenario,
    MarketSnapshot,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_plan_service import build_level_plan


def research_hypotheses(
    analysis: MarketPlansAnalysis,
    dossier: dict[str, object],
    snapshots: dict[CanonicalUnderlyingId, MarketSnapshot],
    received_at: datetime,
    refusals: dict[CanonicalUnderlyingId, list[str]] | None = None,
) -> dict[CanonicalUnderlyingId, tuple[MarketPlan, ...]]:
    rows = {item["market"]: item for item in dossier["markets"]}
    sources = {item["source_id"]: item for item in dossier.get("sources", ())}
    explanations = {} if refusals is None else refusals
    return {
        market: _market_hypotheses(
            item, rows[item.market], snapshots[market], received_at, sources,
            explanations.setdefault(market, list(item.rejections)),
        )
        for item in analysis.plans
        if item.market in rows and (market := CanonicalUnderlyingId(item.market)) in snapshots
    }


def _market_hypotheses(
    item: MarketPlanAnalysis,
    sent: dict[str, object],
    snapshot: MarketSnapshot,
    received_at: datetime,
    sources: dict[str, dict[str, object]],
    refused: list[str],
) -> tuple[MarketPlan, ...]:
    if snapshot.reference_epic != sent["reference_epic"] or snapshot.as_of_utc > received_at:
        refused.append("SNAPSHOT_CHANGED")
        return ()
    levels = {level["id"]: level for level in sent["levels"]}
    plans: dict[str, MarketPlan] = {}
    for idea in item.scenarios:
        if idea.decision not in {"ACTIVE", "CONDITIONAL"}:
            refused.append(idea.decision)
            continue
        if not _has_ready_event_evidence(idea, sources):
            refused.append("UNCONFIRMED_EVENT")
            continue
        if idea.bias not in {"LONG", "SHORT"} or not idea.trigger_operator:
            refused.append("TRIGGER_MISSING")
            continue
        if idea.trigger_basis != snapshot.price_basis.value.upper():
            refused.append("PRICE_BASIS_MISMATCH")
            continue
        try:
            zone = levels[idea.zone_ref]
            stop, target = levels[idea.invalidation_ref], levels[idea.target_ref]
            trigger = zone if idea.trigger_operator == "ENTER_ZONE" else levels[idea.trigger_ref]
            if any(row["basis"] != idea.trigger_basis for row in (zone, stop, target, trigger)):
                refused.append("PRICE_BASIS_MISMATCH")
                continue
            low, high = Decimal(zone["low"]), Decimal(zone["high"])
            plan = build_level_plan(
                replace(snapshot, as_of_utc=received_at),
                side=SignalSide.BUY if idea.bias == "LONG" else SignalSide.SELL,
                scenario=(
                    MarketPlanScenario.STRUCTURE_REBOUND
                    if idea.trigger_operator == "ENTER_ZONE"
                    else MarketPlanScenario.BREAKOUT_RETEST
                ),
                zone_low=low,
                zone_high=high,
                invalidation=Decimal(stop["price"]),
                target=Decimal(target["price"]),
                trigger=Decimal(trigger["price"]),
                trigger_operator=idea.trigger_operator,
                counter_case=idea.counter_case,
                expires_at_utc=received_at + timedelta(minutes=idea.horizon_minutes),
            )
        except (KeyError, ValueError, InvalidOperation, TypeError):
            refused.append("INVALID_GEOMETRY")
            continue
        plans[plan.plan_id] = _review_first_evidence(
            replace(
                plan,
                origin="ai", suggested_contract=idea.contract_id,
                source_ids=tuple(
                    dict.fromkeys(
                        (
                            *idea.source_ids,
                            *idea.event_source_ids,
                        )
                    )
                ),
            ),
            snapshot,
            received_at,
        )
        if plans[plan.plan_id].decision is MarketPlanDecision.DISCARDED:
            refused.append(plans[plan.plan_id].reason)
    return tuple(plans.values())


def _has_ready_event_evidence(
    idea: ResearchScenario,
    sources: dict[str, dict[str, object]],
) -> bool:
    if idea.event_status == "NONE":
        return not idea.event_source_ids
    if idea.event_status != "CONFIRMED" or not idea.event_source_ids:
        return False
    # A calendar can attest the schedule, without attesting the outcome.
    return not any(
        (entry := sources.get(source_id))
        and (entry.get("scheduled_at_utc") is not None or entry.get("scheduled_date") is not None)
        for source_id in idea.event_source_ids
    )


def _review_first_evidence(
    plan: MarketPlan,
    snapshot: MarketSnapshot,
    received_at: datetime,
) -> MarketPlan:
    """Use existing evidence to invalidate, then require a new observation to alert."""
    pending = replace(
        plan,
        decision=MarketPlanDecision.WAIT,
        evaluated_at_utc=received_at,
        reason="AWAIT_NEW_QUOTE",
        review_when=("FRESH_REFERENCE",),
    )
    if snapshot.event_risk is EventRisk.HIGH and snapshot.hold_until_utc is not None:
        pending = replace(
            pending,
            reason="SCHEDULED_EVENT_WAIT",
            review_when=("EVENT_REASSESSMENT",),
            next_review_at_utc=snapshot.hold_until_utc,
        )
    quote = snapshot.quote
    if quote is None or quote.epic != plan.reference_epic or not quote.is_fresh_at(received_at):
        return pending
    assert plan.invalidation is not None and plan.target is not None
    price = quote.price(plan.price_basis)
    buy = plan.side is SignalSide.BUY
    if price <= plan.invalidation if buy else price >= plan.invalidation:
        return replace(
            pending,
            decision=MarketPlanDecision.DISCARDED,
            reason="STRUCTURE_INVALIDATED",
            review_when=("NEW_STRUCTURE",),
        )
    if price >= plan.target if buy else price <= plan.target:
        return replace(
            pending,
            decision=MarketPlanDecision.DISCARDED,
            reason="MOVE_CONSUMED",
            review_when=("NEW_STRUCTURE",),
        )
    return pending
