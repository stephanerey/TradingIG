"""Append-only local evidence for the advisory market-plan workflow."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import TYPE_CHECKING

from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_advice import QualifiedAdvice
from trading_ig_assistant.domain.market_data import ChartPriceBasis
from trading_ig_assistant.domain.market_plans import (
    MarketEconomics,
    MarketPlan,
    MarketPlanDecision,
    MarketPlanScenario,
    MarketSnapshot,
    MarketTriggerOperator,
    require_plan_utc,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import (
    DuplicateJournalEventError,
    JournalEventRepository,
)

if TYPE_CHECKING:
    from trading_ig_assistant.adapters.openai_market_plans import MarketPlansAnalysis
    from trading_ig_assistant.services.market_plan_simulation import PlanSimulation

_VERSION = 1
_REVISION = "market_plan_revision"
_ANALYSIS = "market_plan_analysis"
_OUTCOME = "market_plan_outcome"
_CYCLE = "market_plan_cycle"
_REVIEW = "market_plan_review"
_SIMULATION = "market_plan_simulation"
_INDICATORS = "market_indicators_v2"
_OWN_EVENT_TYPES = frozenset({
    _REVISION, _ANALYSIS, _OUTCOME, _CYCLE, _SIMULATION, _INDICATORS, _REVIEW,
})
_ANALYSIS_SCOPE = "market-plans:analysis"
_RECOVERY_LIMIT = 128


def _same_episode(first: JournalEvent | None, later: JournalEvent) -> bool:
    """A later quote after a restart must never overwrite the first episode assessment."""
    if not first or first.event_type != _SIMULATION or later.event_type != _SIMULATION:
        return False
    if not _is_ours(first) or first.account_ref != later.account_ref:
        return False
    if first.timestamp_utc >= later.timestamp_utc or first.instrument_id != later.instrument_id:
        return False
    keys = ("session", "epic", "plan_id", "side", "origin", "episode")
    return first.correlation_id == later.correlation_id and all(
        key in first.payload and first.payload[key] == later.payload.get(key) for key in keys
    )


class MarketPlanJournal:
    def __init__(self, repository: JournalEventRepository) -> None:
        self._repository = repository

    def append(self, events: tuple[JournalEvent, ...]) -> None:
        """Append a batch atomically, accepting identical events during retry."""
        by_id: dict[str, JournalEvent] = {}
        for event in events:
            if not _is_ours(event):
                raise ValueError("only advisory market-plan events can enter this journal")
            first = by_id.setdefault(event.event_id, event)
            if first != event and not _same_episode(first, event):
                raise ValueError("conflicting market-plan events in the same batch")
        pending = tuple(by_id.values())
        while pending:
            # A concurrent identical append can win after our first read. A duplicate
            # causes the repository to roll the whole batch back before this retry.
            existing = self._repository.existing_event_ids(tuple(e.event_id for e in pending))
            if existing:
                for event in pending:
                    if event.event_id not in existing:
                        continue
                    first = self._repository.event(event.account_ref, event.event_id)
                    if first != event and not _same_episode(first, event):
                        raise ValueError("a stored market-plan event has different evidence")
                pending = tuple(e for e in pending if e.event_id not in existing)
            if not pending:
                return
            try:
                self._repository.append_many(pending)
                return
            except DuplicateJournalEventError:
                if not self._repository.existing_event_ids(tuple(e.event_id for e in pending)):
                    raise

    def recover(
        self, scope: str, markets: tuple[CanonicalUnderlyingId, ...],
        *, origins: tuple[str, ...] | None = None,
    ) -> tuple[MarketPlan, ...]:
        """Recover the final dated state per market, origin and side."""
        account_ref = _local_scope(scope)
        recovered: list[MarketPlan] = []
        for market in dict.fromkeys(markets):
            events = self._repository.recent_events_for_instrument(
                account_ref=account_ref, instrument_id=market.value,
                event_types=(_REVISION,), limit=_RECOVERY_LIMIT,
            )
            by_origin: dict[str, dict[SignalSide, MarketPlan]] = {}
            for event in events:
                plan = _decode(event, account_ref, market)
                if plan is None or (origins is not None and plan.origin not in origins):
                    continue
                by_side = by_origin.setdefault(plan.origin, {})
                earlier = by_side.get(plan.side)
                if earlier is None or _order(plan) > _order(earlier):
                    by_side[plan.side] = plan
            for by_side in by_origin.values():
                # A later flat observation replaces earlier hypotheses of that origin.
                flat = by_side.get(SignalSide.FLAT)
                directional = tuple(
                    by_side[side] for side in (SignalSide.BUY, SignalSide.SELL) if side in by_side
                    and (flat is None or by_side[side].evaluated_at_utc >= flat.evaluated_at_utc)
                )
                recovered.extend(directional or ((flat,) if flat is not None else ()))
        return tuple(recovered)

    def recent_simulations(
        self, scope: str, market: CanonicalUnderlyingId, *, limit: int = 8,
    ) -> tuple[JournalEvent, ...]:
        """Past outcomes are evidence only. Never restore an executable draft."""
        return tuple(
            e for e in self._repository.recent_events_for_instrument(
                account_ref=_local_scope(scope), instrument_id=market.value,
                event_types=(_SIMULATION,), limit=limit,
            ) if _is_ours(e)
        )

    def recent_analyses(self, scope: str) -> tuple[JournalEvent, ...]:
        """Only consultative reports for this environment and account, never executable plans."""
        owner = _local_scope(scope)
        events = self._repository.recent_events_for_instrument(
            account_ref=owner, instrument_id=_ANALYSIS_SCOPE,
            event_types=(_ANALYSIS,), limit=20,
        )
        return tuple(event for event in events if _valid_analysis(event, owner))

    def recent_indicators(self, scope: str) -> tuple[JournalEvent, ...]:
        owner = _local_scope(scope)
        rows = self._repository.recent_events_for_instrument(
            account_ref=owner, instrument_id=_ANALYSIS_SCOPE,
            event_types=(_INDICATORS,), limit=_RECOVERY_LIMIT,
        )
        return tuple(row for row in rows if _is_ours(row) and row.account_ref == owner
                     and row.event_type == _INDICATORS)

    def recent_outcomes(
        self, scope: str, market: CanonicalUnderlyingId, *, limit: int = 4,
    ) -> tuple[tuple[datetime, str], ...]:
        """Return recent local observations without inferring an order or a fill."""
        events = self._repository.recent_events_for_instrument(
            account_ref=_local_scope(scope), instrument_id=market.value,
            event_types=(_OUTCOME,), limit=limit,
        )
        return tuple(
            (event.timestamp_utc, event.payload["outcome"]) for event in events
            if _is_ours(event) and isinstance(event.payload.get("outcome"), str)
        )


def plan_event(scope: str, plan: MarketPlan, snapshot: MarketSnapshot) -> JournalEvent:
    """Record one decision and its exact, point-in-time reference evidence."""
    if (
        plan.market is not snapshot.market or plan.reference_epic != snapshot.reference_epic
        or plan.price_basis is not snapshot.price_basis or not snapshot.snapshot_id
        or plan.snapshot_id not in {"", snapshot.snapshot_id}
        or (plan.evaluated_at_utc or plan.created_at_utc) != snapshot.as_of_utc
    ):
        raise ValueError("market plan and snapshot must refer to the same decision")
    if plan.revision < 0:
        raise ValueError("plan revision must be nonnegative")
    plan = replace(plan, snapshot_id=snapshot.snapshot_id, evaluated_at_utc=snapshot.as_of_utc)
    account_ref = _local_scope(scope)
    identity = _fingerprint(account_ref, plan.market.value, plan.plan_id, plan.origin)
    payload = {"plan": asdict(plan), "snapshot": _snapshot_evidence(snapshot)}
    return _event(
        _REVISION, account_ref, identity, plan.market.value, snapshot.as_of_utc,
        payload, plan.created_at_utc.isoformat(), str(plan.revision), snapshot.snapshot_id,
    )


def simulation_event(
    scope: str, plan: MarketPlan, snapshot: MarketSnapshot, simulation: PlanSimulation,
) -> JournalEvent:
    """One immutable observation per active episode, with no broker account or ticket route."""
    if (
        plan.decision is not MarketPlanDecision.ACTIVE or plan.market is not snapshot.market
        or plan.reference_epic != snapshot.reference_epic
        or plan.evaluated_at_utc != snapshot.as_of_utc or plan.snapshot_id != snapshot.snapshot_id
    ):
        raise ValueError("simulation requires the current activation")
    account = _local_scope(scope)
    # A trading day belongs to the creation of the structure, not the process restart.
    session = _fingerprint(account, plan.created_at_utc.date().isoformat())
    identity = _fingerprint(
        session, plan.reference_epic, plan.plan_id, plan.side.value, plan.origin,
        str(plan.activation_count),
    )
    ticket = simulation.ticket
    draft = None
    if ticket is not None:
        intent = ticket.intent
        if (
            intent.account.broker_id != "paper" or intent.account.environment != "paper"
            or intent.product_id != plan.reference_epic or intent.signal_id != plan.plan_id
            or not simulation.risk or not simulation.risk.approved
            or not simulation.assessment or not ticket.estimated_gain or ticket.estimated_gain <= 0
        ):
            raise ValueError("only a matching approved local draft can be archived")
        draft = {
            "quantity": intent.quantity, "direction": intent.direction.value,
            "entry": ticket.entry_price, "stop": intent.requested_stop,
            "target": intent.requested_target, "expires_at_utc": intent.expires_at_utc,
            "exit_basis": "BID" if plan.side is SignalSide.BUY else "ASK",
            "margin": None, "currency": simulation.assessment.currency,
            "point_value": ticket.point_value, "spread": ticket.spread_cost,
            "commission": ticket.fee_estimate, "slippage": ticket.slippage_estimate,
            "financing": ticket.financing_cost, "gain": ticket.estimated_gain,
            "loss": ticket.estimated_loss,
        }
    terms = simulation.assessment.terms if simulation.assessment else None
    fx = terms.eur_usd if terms else None
    payload = {
        "session": session, "epic": plan.reference_epic, "side": plan.side.value,
        "eur_usd": {
            "bid": fx.bid, "ask": fx.ask, "observed_at_utc": fx.observed_at_utc,
            "received_at_utc": fx.received_at_utc, "source": fx.source,
        } if fx else None,
        "plan_id": plan.plan_id, "episode": plan.activation_count, "origin": plan.origin,
        "activation_at_utc": snapshot.as_of_utc, "snapshot_id": snapshot.snapshot_id,
        "reason": simulation.reason, "draft": draft, "detail": simulation.detail,
        "commission_source": (
            simulation.assessment.terms.commission_source if simulation.assessment else None
        ),
        "commission_minimum": (
            simulation.assessment.terms.fee_minimum_notional if simulation.assessment else None
        ),
        "zone_low": plan.zone_low, "zone_high": plan.zone_high, "trigger": plan.trigger,
        "invalidation": plan.invalidation, "target": plan.target,
        "entry_until_utc": plan.entry_until_utc,
        "price_basis": plan.price_basis.value, "market_status": snapshot.market_status,
        "context": snapshot.context_reason, "event_risk": snapshot.event_risk.value,
        "bid": snapshot.quote.bid if snapshot.quote else None,
        "ask": snapshot.quote.ask if snapshot.quote else None,
        "price_at_utc": snapshot.quote.observed_at_utc if snapshot.quote else None,
    }
    event = _event(_SIMULATION, account, identity, plan.market.value, snapshot.as_of_utc, payload)
    return replace(event, event_id=f"market-plans:v{_VERSION}:{identity}")


def cycle_event(
    *, cycle_id: str, origin: str, started_at_utc: datetime, ended_at_utc: datetime,
    duration_seconds: float, phase: str, status: str, sent: int, model: str,
    markets: tuple[str, ...], retained: int, cached_at: datetime | None,
    refusals: tuple[str, ...] = (), failure_code: str = "",
    scheduled_at: datetime | None = None, next_due: datetime | None = None,
    trigger: str = "", scheduling: dict | None = None,
) -> JournalEvent:
    """A usage entry is independent of the automatic budget and has no account identity."""
    return _event(_CYCLE, _ANALYSIS_SCOPE, cycle_id, _ANALYSIS_SCOPE, ended_at_utc, {
        "origin": origin, "started_at_utc": started_at_utc, "duration_seconds": duration_seconds,
        "phase": phase, "status": status, "sent": sent, "model": model,
        "markets": markets, "retained": retained, "cached_at_utc": cached_at,
        "refusals": refusals, "failure_code": failure_code,
        "scheduled_at_utc": scheduled_at, "ended_at_utc": ended_at_utc,
        "next_due_utc": next_due, "trigger": trigger,
        "scheduling": scheduling or {},
    })


def review_event(scope, review_id, now, *, epic, reason, until, due, cause, cycle=""):
    """Public level or closed M15 awaiting a permitted combined analysis."""
    return _event(_REVIEW, _local_scope(scope), review_id, epic, now, {
        "reason": reason, "until_utc": until, "next_due_utc": due,
        "remaining_seconds": max(0, (until - now).total_seconds()),
        "cause": cause, "cycle": cycle,
    }, cause, cycle)


def indicators_event(scope, result, cycle_id: str, *, applied: bool) -> JournalEvent:
    """Keep the sanitized public wire evidence. Never persist headers or a trading permission."""
    from trading_ig_assistant.v2.level_review import level_reports

    data = {
        "level_requests": level_reports(result) if applied else {},
        "applied": applied, "packet": result.packet, "response": result.response,
        "errors": result.errors, "links": result.links,
        "observations": [asdict(o) for o in result.observations],
        "revisions": [plan.revision for plan in result.plans],
    }
    return _event(_INDICATORS, _local_scope(scope), result.dossier_id, _ANALYSIS_SCOPE,
                  result.received_at, data, cycle_id)


def analysis_event(
    scope: str, result: MarketPlansAnalysis, snapshots: tuple[MarketSnapshot, ...], *,
    received_at_utc: datetime, status: str = "ready",
    fact_limits: tuple[str, ...] = (), advice: tuple[QualifiedAdvice, ...] = (),
) -> JournalEvent:
    """Archive the validated provider output and context receipts, locally only."""
    require_plan_utc(received_at_utc)
    if not snapshots or any(item.as_of_utc > received_at_utc for item in snapshots):
        raise ValueError("market analysis cannot precede its observation evidence")
    if status not in {"ready", "stale", "late", "expired", "cancelled", "rejected", "failed"}:
        raise ValueError("unknown market analysis status")
    account_ref = _local_scope(scope)
    identity = _fingerprint(account_ref, result.model, result.prompt_version,
                            *(snapshot.snapshot_id for snapshot in snapshots))
    # Historical observations are evidence only, never restored as live permissions.
    payload = {"status": status, "result": asdict(result), "fact_limits": fact_limits,
               "advice": tuple({k: v for k, v in asdict(note).items() if k != "account_ref"}
                               for note in advice),
               "snapshots": tuple(_snapshot_evidence(snapshot) for snapshot in snapshots)}
    return _event(
        _ANALYSIS, account_ref, identity, _ANALYSIS_SCOPE, received_at_utc, payload, status,
    )


def outcome_event(
    scope: str, plan: MarketPlan, snapshot: MarketSnapshot, *, outcome: str, reason: str = "",
) -> JournalEvent:
    """Archive a subsequent observation as evidence; never infer a fill or a P&L."""
    if (
        plan.market is not snapshot.market or plan.reference_epic != snapshot.reference_epic
        or plan.price_basis is not snapshot.price_basis or not snapshot.snapshot_id
        or snapshot.as_of_utc < (plan.evaluated_at_utc or plan.created_at_utc)
        or not outcome.strip()
    ):
        raise ValueError("outcome needs a dated observation of its own plan")
    account_ref = _local_scope(scope)
    identity = _fingerprint(account_ref, plan.market.value, plan.plan_id, plan.origin)
    payload = {"outcome": outcome, "reason": reason, "plan_id": plan.plan_id,
               "revision": plan.revision, "origin": plan.origin,
               "snapshot": _snapshot_evidence(snapshot)}
    return _event(_OUTCOME, account_ref, identity, plan.market.value, snapshot.as_of_utc,
                  payload, str(plan.revision), snapshot.snapshot_id, outcome)


def _event(
    kind: str, account_ref: str, identity: str, market: str, as_of: datetime, payload: dict,
    *revision: str,
) -> JournalEvent:
    return JournalEvent(
        _event_id(kind, market, identity, as_of, *revision), as_of, kind, identity,
        account_ref, market,
        payload=json.loads(json.dumps({"schema_version": _VERSION, **payload}, default=_encode,
                                     allow_nan=False, ensure_ascii=False)),
    )


def _encode(value: object) -> str:
    if isinstance(value, Decimal) and value.is_finite():
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError("market journal serialization requires finite public-domain values")


def _event_id(kind: str, market: str, identity: str, as_of: datetime, *revision: str) -> str:
    digest = _fingerprint(kind, market, identity, as_of.isoformat(), *revision)
    return f"market-plans:v{_VERSION}:{digest}"


def _fingerprint(*parts: str) -> str:
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _local_scope(scope: str) -> str:
    if not scope.strip():
        raise ValueError("local analysis scope must not be empty")
    return f"market-plans:{_fingerprint(scope)}"


def _snapshot_evidence(snapshot: MarketSnapshot) -> dict:
    event = snapshot.next_event
    return {
        "snapshot_id": snapshot.snapshot_id,
        "market": snapshot.market.value,
        "epic": snapshot.reference_epic,
        "as_of_utc": snapshot.as_of_utc,
        "price_basis": snapshot.price_basis.value,
        "quote": asdict(snapshot.quote) if snapshot.quote is not None else None,
        "levels": tuple(asdict(level) for level in snapshot.levels),
        "horizons": tuple({"timeframe": horizon.timeframe, "closed_count": len(horizon.candles),
                           "atr": horizon.atr, "bias": horizon.bias.value,
                           "excluded_incomplete": horizon.excluded_incomplete,
                           "excluded_pre_gap": horizon.excluded_pre_gap}
                          for horizon in snapshot.horizons),
        "sources": snapshot.sources,
        "missing": snapshot.missing,
        "event_risk": snapshot.event_risk.value,
        "next_event": None if event is None else {
            "item_id": event.item_id, "title": event.title, "source": event.source,
            "source_url": event.source_url, "verification": event.verification,
            "scheduled_at_utc": event.scheduled_at_utc, "scheduled_date": event.scheduled_date,
            "observed_at_utc": event.observed_at_utc, "published_at_utc": event.published_at_utc,
            "evidence_received_at_utc": event.evidence_received_at_utc,
        },
        "hold_until_utc": snapshot.hold_until_utc,
        "last_hold_end_utc": snapshot.last_hold_end_utc,
        "context_reason": snapshot.context_reason,
        "market_status": snapshot.market_status,
    }


def _is_ours(event: JournalEvent) -> bool:
    return (
        event.event_type in _OWN_EVENT_TYPES and event.account_ref.startswith("market-plans:")
        and event.event_id.startswith(f"market-plans:v{_VERSION}:")
        and event.payload.get("schema_version") == _VERSION
        and event.pnl_amount is None and event.pnl_currency is None
    )


def _valid_analysis(event: JournalEvent, owner: str) -> bool:
    if (
        not _is_ours(event) or event.event_type != _ANALYSIS or event.account_ref != owner
        or event.instrument_id != _ANALYSIS_SCOPE
    ):
        return False
    try:
        analysis = event.payload["result"]
        snapshots = event.payload["snapshots"]
        identity = _fingerprint(
            owner, analysis["model"], analysis["prompt_version"],
            *(item["snapshot_id"] for item in snapshots),
        )
        expected = _event_id(
            _ANALYSIS, _ANALYSIS_SCOPE, identity, event.timestamp_utc, event.payload["status"],
        )
        return (
            event.correlation_id == identity and event.event_id == expected
            and 0 < len(snapshots) <= len(CanonicalUnderlyingId)
            and all(_timestamp(s["as_of_utc"]) <= event.timestamp_utc for s in snapshots)
        )
    except (AttributeError, TypeError, KeyError, ValueError):
        return False


def _order(plan: MarketPlan) -> tuple[datetime, int, datetime]:
    return (plan.created_at_utc, plan.revision, plan.evaluated_at_utc or plan.created_at_utc)


def _decode(
    event: JournalEvent, account_ref: str, market: CanonicalUnderlyingId,
) -> MarketPlan | None:
    if (
        not _is_ours(event) or event.event_type != _REVISION
        or event.account_ref != account_ref or event.instrument_id != market.value
    ):
        return None
    try:
        fields = dict(event.payload["plan"])
        plan = _read_plan(fields)
        evidence = event.payload["snapshot"]
        identity = _fingerprint(account_ref, market.value, plan.plan_id, plan.origin)
        expected = _event_id(_REVISION, market.value, identity, event.timestamp_utc,
                             plan.created_at_utc.isoformat(), str(plan.revision), plan.snapshot_id)
        if (
            event.correlation_id != identity or event.event_id != expected
            or plan.market is not market or plan.evaluated_at_utc != event.timestamp_utc
            or not plan.snapshot_id or evidence["snapshot_id"] != plan.snapshot_id
            or evidence["market"] != market.value or evidence["epic"] != plan.reference_epic
            or evidence["price_basis"] != plan.price_basis.value
            or _timestamp(evidence["as_of_utc"]) != event.timestamp_utc
        ):
            return None
        return plan
    except (AttributeError, InvalidOperation, KeyError, TypeError, ValueError):
        return None


def _read_plan(fields: dict) -> MarketPlan:
    for key in ("created_at_utc", "expires_at_utc", "evaluated_at_utc", "next_review_at_utc"):
        fields[key] = _timestamp(fields[key]) if fields.get(key) is not None else None
    for key in ("zone_low", "zone_high", "invalidation", "target", "trigger"):
        fields[key] = _number(fields.get(key))
    for key in ("review_when", "source_ids"):
        fields[key] = _strings(fields.get(key))
    fields["trigger_operator"] = MarketTriggerOperator(
        fields.get("trigger_operator", MarketTriggerOperator.RETEST_M1),
    )
    fields.setdefault("origin", "technical")
    if fields["origin"] not in {"technical", "ai"}:
        raise ValueError("persisted plan origin is invalid")
    for key, enum in (
        ("market", CanonicalUnderlyingId), ("side", SignalSide),
        ("scenario", MarketPlanScenario), ("decision", MarketPlanDecision),
        ("price_basis", ChartPriceBasis),
    ):
        fields[key] = enum(fields[key])
    if type(fields.get("revision")) is not int or fields["revision"] < 0:
        raise ValueError("persisted plan revision is invalid")
    if type(fields.get("trigger_confirmed")) is not bool:
        raise ValueError("persisted plan trigger flag is invalid")
    for key in ("plan_id", "snapshot_id", "reference_epic", "reason", "counter_case"):
        if not isinstance(fields.get(key), str):
            raise TypeError("persisted plan text is invalid")
    economics = fields.get("economics")
    if economics is not None:
        economic_fields = {
            key: _number(value) for key, value in economics.items() if key != "assumptions"
        }
        if any(value is None for key, value in economic_fields.items() if key != "reward_risk"):
            raise ValueError("persisted economy data is incomplete")
        fields["economics"] = MarketEconomics(
            **economic_fields, assumptions=_strings(economics.get("assumptions")),
        )
    return MarketPlan(**fields)


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("persisted evidence labels must be strings")
    return tuple(value)


def _number(value: str | None) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str) or not (number := Decimal(value)).is_finite():
        raise ValueError("persisted prices must be finite decimal strings")
    return number


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    require_plan_utc(parsed)
    return parsed
