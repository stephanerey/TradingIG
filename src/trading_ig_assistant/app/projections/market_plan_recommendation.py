"""Translate cited research into locally evaluable, time-scoped hypotheses."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlanAnalysis,
    MarketPlansAnalysis,
)
from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlanScenario as ResearchScenario,
)
from trading_ig_assistant.app.projections.market_plan_inputs import structure_key
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_plans import (
    ContractTerms,
    MarketPlan,
    MarketPlanDecision,
    MarketPlanScenario,
    MarketSnapshot,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType
from trading_ig_assistant.services.market_plan_service import (
    build_level_plan,
    build_market_plans,
    update_market_plan,
)


@dataclass(frozen=True)
class ResearchBinding:
    structure: str
    contract: tuple | None

    def still_matches(self, plans: tuple[MarketPlan, ...]) -> bool:
        return any(
            plan.decision is not MarketPlanDecision.DISCARDED
            and self.structure == structure_key(plan) for plan in plans
        )


def contract_key(terms: ContractTerms) -> tuple:
    return (
        terms.epic, terms.product_type.value, terms.direction.value, terms.currency,
        terms.minimum_size, terms.point_value, terms.knock_out, terms.strike, terms.expiry,
    )


def _sent_contract(row: dict) -> tuple:
    return (
        row["contract_id"], row["type"], row["direction"], row["currency"],
        *(Decimal(row[field]) if row[field] is not None else None
          for field in ("minimum_size", "point_value", "ko", "strike")),
        row["expiry"],
    )


def _matches_side(term: ContractTerms, side: SignalSide) -> bool:
    if term.product_type is ProductType.CASH_OR_DFB:
        return term.direction in (ProductDirection.UNKNOWN, ProductDirection(side.value))
    if term.product_type not in (ProductType.BARRIER, ProductType.OPTION):
        return False
    direction = ProductDirection.CALL if side is SignalSide.BUY else ProductDirection.PUT
    return (term.direction is direction or (
        term.product_type is ProductType.BARRIER and term.direction.value == side.value
    ))


def _validated_source(
    sent: dict, snapshot: MarketSnapshot, received_at: datetime, idea: ResearchScenario,
    current: tuple[MarketPlan, ...] | None, side: SignalSide, levels: dict,
) -> MarketPlan:
    source = next((p for p in sent["plans"] if idea.zone_ref == p["zone_ref"]), None)
    if not source or not idea.zone_ref or idea.zone_ref != source["id"] + ":zone":
        raise _Obsolete("ZONE_MISSING")
    if side.value != source["side"]:
        raise _Obsolete("ZONE_DIRECTION_CHANGED")
    if received_at >= datetime.fromisoformat(source["valid_until"]):
        raise _Obsolete("PLAN_EXPIRED")
    if source["decision"] == MarketPlanDecision.DISCARDED.value:
        raise _Obsolete("STRUCTURE_INVALIDATED")
    # The Qt path always supplies the local lifecycle, including any intermediate
    # invalidation. An offline replay has to reconstruct the *same* structure.
    candidates = current if current is not None else build_market_plans(snapshot)
    local = next((plan for plan in candidates if plan.plan_id == source["id"]), None)
    if local is None or local.market is not snapshot.market or local.side is not side:
        raise _Obsolete("STRUCTURE_REVISED")
    if current is None:
        local = replace(local, created_at_utc=datetime.fromisoformat(source["formed_at"]),
                        expires_at_utc=datetime.fromisoformat(source["thesis_until"]))
    if (
        local.origin != "technical" or local.reference_epic != snapshot.reference_epic
        or local.price_basis is not snapshot.price_basis
        or (local.evaluated_at_utc or local.created_at_utc) > received_at
        or structure_key(local) != source["structure"]
    ):
        raise _Obsolete("STRUCTURE_REVISED")
    local = update_market_plan(local, replace(snapshot, as_of_utc=received_at))
    if local.decision is MarketPlanDecision.DISCARDED:
        raise _Obsolete(local.reason)
    if local.decision is MarketPlanDecision.UNAVAILABLE:
        raise _Obsolete("STRUCTURE_REVISED")
    zone = levels[idea.zone_ref]
    if (Decimal(zone["low"]), Decimal(zone["high"])) != (local.zone_low, local.zone_high):
        raise _Obsolete("STRUCTURE_REVISED")
    for role, ref, expected in (
        ("invalidation", idea.invalidation_ref, local.invalidation),
        ("target", idea.target_ref, local.target),
        ("trigger", idea.trigger_ref, local.trigger),
    ):
        if role == "trigger" and ref is None and idea.trigger_operator == "ENTER_ZONE":
            continue
        if ref != f"{local.plan_id}:{role}":
            # Other observed chart levels are valid only if still attested.
            expected = next((level.price for level in snapshot.levels
                             if level.level_id == ref and level.price_basis is local.price_basis),
                            None)
        if expected is None or expected != Decimal(levels[ref]["price"]):
            raise _Obsolete("STRUCTURE_REVISED")
    return local


class _Obsolete(ValueError):
    """The idea remains readable but cannot provide a new entry."""


def research_hypotheses(
    analysis: MarketPlansAnalysis,
    dossier: dict[str, object],
    snapshots: dict[CanonicalUnderlyingId, MarketSnapshot],
    received_at: datetime,
    refusals: dict[CanonicalUnderlyingId, list[str]] | None = None,
    *,
    current_plans: dict[CanonicalUnderlyingId, tuple[MarketPlan, ...]] | None = None,
    current_terms: dict[CanonicalUnderlyingId, tuple[ContractTerms, ...]] | None = None,
    bindings: dict[str, ResearchBinding] | None = None,
) -> dict[CanonicalUnderlyingId, tuple[MarketPlan, ...]]:
    rows = {item["market"]: item for item in dossier["markets"]}
    sources = {item["source_id"]: item for item in dossier.get("sources", ())}
    explanations = {} if refusals is None else refusals
    return {
        market: _market_hypotheses(
            item, rows[item.market], snapshots[market], received_at, sources,
            explanations.setdefault(market, list(item.rejections)),
            current_plans.get(market, ()) if current_plans is not None else None,
            (current_terms or {}).get(market, ()), bindings,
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
    current: tuple[MarketPlan, ...] | None,
    terms: tuple[ContractTerms, ...],
    bindings: dict[str, ResearchBinding] | None,
) -> tuple[MarketPlan, ...]:
    if (
        snapshot.market.value != sent["market"] or snapshot.reference_epic != sent["reference_epic"]
        or snapshot.as_of_utc > received_at
    ):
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
            side = SignalSide.BUY if idea.bias == "LONG" else SignalSide.SELL
            local = _validated_source(sent, snapshot, received_at, idea, current, side, levels)
            contract = None
            if idea.contract_id:
                term = next((t for t in terms if t.epic == idea.contract_id), None)
                row = next((r for r in sent["contracts"]
                            if r["contract_id"] == idea.contract_id), None)
                if (
                    term is None or row is None or term.source_market not in (None, snapshot.market)
                    or not _matches_side(term, side) or contract_key(term) != _sent_contract(row)
                ):
                    raise _Obsolete("CONTRACT_CHANGED")
                contract = contract_key(term)
            zone = levels[idea.zone_ref]
            stop, target = levels[idea.invalidation_ref], levels[idea.target_ref]
            trigger = zone if idea.trigger_operator == "ENTER_ZONE" else levels[idea.trigger_ref]
            if any(row["basis"] != idea.trigger_basis for row in (zone, stop, target, trigger)):
                refused.append("PRICE_BASIS_MISMATCH")
                continue
            low, high = Decimal(zone["low"]), Decimal(zone["high"])
            plan = build_level_plan(
                replace(snapshot, as_of_utc=received_at),
                side=side,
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
                expires_at_utc=min(local.entry_until_utc,
                                   received_at + timedelta(minutes=idea.horizon_minutes)),
            )
        except _Obsolete as exc:
            refused.append(str(exc))
            continue
        except (KeyError, ValueError, InvalidOperation, TypeError):
            refused.append("INVALID_GEOMETRY")
            continue
        if bindings is not None:
            bindings[plan.plan_id] = ResearchBinding(structure_key(local), contract)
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
