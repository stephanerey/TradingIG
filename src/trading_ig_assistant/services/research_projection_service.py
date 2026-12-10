"""Pure R10 projectors from attested records to read-only GUI contracts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from trading_ig_assistant.app.projections.research_dashboard import (
    PositionReviewVM,
    ProposalWatchVM,
    RecentDecisionVM,
    ResearchDashboardVM,
)
from trading_ig_assistant.app.projections.research_diagnostics import (
    DataQualityStatus,
    MarketSeriesHealthVM,
    ResearchExperimentVM,
)
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_history import (
    MarketDataEvent,
    MarketDataIssueKind,
)
from trading_ig_assistant.domain.proposal_close_audit import read_proposal_close_audit
from trading_ig_assistant.domain.proposal_lifecycle import (
    SCANNER_PROPOSAL_ORIGIN,
    UNSUBMITTED_SCANNER_PROPOSAL,
    ProposalCorrelationRecord,
    ProposalCorrelationType,
    ProposalState,
    ProposalTransition,
    TradeProposalRecord,
)
from trading_ig_assistant.domain.proposal_risk_audit import read_proposal_risk_audit
from trading_ig_assistant.domain.proposal_scanner_audit import read_scanner_review_audit
from trading_ig_assistant.domain.research_experiment import (
    ResearchExperimentRecord,
    ResearchResultRecord,
)
from trading_ig_assistant.persistence.repositories import MarketCandleScope


def project_market_series_health(
    *,
    instrument_id: str,
    scope: MarketCandleScope,
    candles: Sequence[Candle],
    events: Sequence[MarketDataEvent],
    observed_at_utc: datetime,
    dataset_version: str | None = None,
) -> MarketSeriesHealthVM:
    ordered = tuple(sorted(candles, key=lambda candle: candle.timestamp))
    relevant_events = tuple(
        event
        for event in events
        if event.source_epic == scope.source_epic
        and event.resolution_seconds == scope.resolution_seconds
    )
    gap_events = tuple(
        event
        for event in relevant_events
        if event.issue_kind
        in {
            MarketDataIssueKind.MISSING_CANDLE,
            MarketDataIssueKind.PROVIDER_INTERRUPTION,
            MarketDataIssueKind.UNKNOWN_GAP,
        }
    )
    reasons = tuple(dict.fromkeys(event.reason_code for event in relevant_events))
    if not ordered:
        status = DataQualityStatus.UNAVAILABLE
        reasons = (*reasons, "NO_ATTESTED_CANDLES")
        first = last = None
        freshness = None
    else:
        first = ordered[0].timestamp
        last = ordered[-1].timestamp
        freshness = max(0, int((observed_at_utc - last).total_seconds()))
        stale_after = max(scope.resolution_seconds * 3, 120)
        if gap_events or freshness > stale_after:
            status = DataQualityStatus.DEGRADED
            if freshness > stale_after:
                reasons = (*reasons, "STALE_SERIES")
        else:
            status = DataQualityStatus.READY
    return MarketSeriesHealthVM(
        instrument_id=instrument_id,
        source_epic=scope.source_epic,
        timeframe=f"{scope.resolution_seconds}s",
        candle_count=len(ordered),
        first_candle_at_utc=first,
        last_candle_at_utc=last,
        freshness_seconds=freshness,
        gap_count=len(gap_events),
        status=status,
        reason_codes=tuple(dict.fromkeys(reasons)),
        dataset_version=dataset_version,
        scope=scope,
    )


def project_research_experiment(
    experiment: ResearchExperimentRecord,
    result: ResearchResultRecord,
) -> ResearchExperimentVM:
    if result.experiment_id != experiment.experiment_id:
        raise ValueError("research result does not belong to experiment")
    return ResearchExperimentVM(
        experiment_id=experiment.experiment_id,
        strategy_id=experiment.strategy_id,
        dataset_version=experiment.dataset_version,
        replay_mode=experiment.replay_mode.value,
        partition_label=result.partition_label,
        candidate_status=result.candidate_status.value,
        trade_count=result.trade_count,
        expectancy_r=result.expectancy_r,
        profit_factor=result.profit_factor,
        max_drawdown=result.max_drawdown,
        uncertainty_codes=result.uncertainty_codes,
    )


def project_research_dashboard(
    *,
    generated_at_utc: datetime,
    proposals: Sequence[TradeProposalRecord],
    transitions: Mapping[str, tuple[ProposalTransition, ...]],
    correlations: Mapping[str, tuple[ProposalCorrelationRecord, ...]],
    ordered_transitions: Sequence[ProposalTransition] | None = None,
) -> ResearchDashboardVM:
    proposal_rows: list[ProposalWatchVM] = []
    position_rows: list[PositionReviewVM] = []
    by_id = {proposal.proposal_id: proposal for proposal in proposals}
    for proposal in proposals:
        history = transitions.get(proposal.proposal_id, ())
        if not history:
            continue
        latest = history[-1]
        scanner_origin = SCANNER_PROPOSAL_ORIGIN in proposal.provenance
        scanner_unsubmitted = (
            scanner_origin
            and UNSUBMITTED_SCANNER_PROPOSAL in proposal.provenance
            and latest.to_state in {ProposalState.CANCELLED, ProposalState.EXPIRED}
        )
        review = read_scanner_review_audit(proposal.provenance) if scanner_origin else None
        timeline_limit = latest.occurred_at_utc if scanner_unsubmitted else proposal.created_at_utc
        if review is not None and (
            review.final_signal_id != proposal.signal_id
            or any(step.at_utc > timeline_limit for step in review.steps)
        ):
            review = None
        proposal_rows.append(
            ProposalWatchVM(
                proposal_id=proposal.proposal_id,
                instrument_id=proposal.instrument_id,
                strategy_id=proposal.strategy_id,
                state=latest.to_state.value,
                updated_at_utc=latest.occurred_at_utc,
                expires_at_utc=proposal.expires_at_utc,
                reason_codes=latest.reason_codes,
                created_at_utc=proposal.created_at_utc,
                signal_id=proposal.signal_id,
                scanner_origin=scanner_origin,
                scanner_review_audit=review,
                scanner_unsubmitted=scanner_unsubmitted,
            )
        )
    for proposal_id, records in correlations.items():
        proposal = by_id.get(proposal_id)
        if proposal is None:
            continue
        history = transitions.get(proposal_id, ())
        latest_state = history[-1].to_state.value if history else "unknown"
        order_intents = {
            record.entity_id
            for record in records
            if record.entity_type is ProposalCorrelationType.ORDER_INTENT
        }
        executed_intents = {
            transition.position_id: transition.order_id
            for transition in history
            if transition.to_state is ProposalState.EXECUTED
            and transition.order_id in order_intents
        }
        closures = {
            transition.position_id: transition
            for transition in history if transition.to_state is ProposalState.CLOSED
        }
        seen_position_ids: set[str] = set()
        for record in records:
            if (
                record.entity_type is not ProposalCorrelationType.POSITION
                or record.entity_id in seen_position_ids
            ):
                continue
            seen_position_ids.add(record.entity_id)
            closure = closures.get(record.entity_id)
            close_audit = (
                read_proposal_close_audit(closure.provenance) if closure is not None else None
            )
            if close_audit is not None and close_audit.position_id != record.entity_id:
                close_audit = None
            position_rows.append(
                PositionReviewVM(
                    position_id=record.entity_id,
                    proposal_id=proposal_id,
                    instrument_id=proposal.instrument_id,
                    state=latest_state,
                    observed_at_utc=(
                        closure.occurred_at_utc if closure is not None else record.occurred_at_utc
                    ),
                    order_intent_id=executed_intents.get(record.entity_id),
                    close_audit=close_audit,
                )
            )

    if ordered_transitions is None:
        ordered_transitions = tuple(
            transition
            for proposal in proposals
            for transition in transitions.get(proposal.proposal_id, ())
        )
    decision_rows = tuple(
        RecentDecisionVM(
            decision_id=transition.transition_id,
            proposal_id=transition.proposal_id,
            decision=transition.to_state.value,
            occurred_at_utc=transition.occurred_at_utc,
            reason_codes=transition.reason_codes,
            risk_decision_id=transition.risk_decision_id,
            order_id=transition.order_id,
            position_id=transition.position_id,
            risk_audit=(
                read_proposal_risk_audit(transition.provenance)
                if transition.risk_decision_id is not None
                and transition.to_state in {ProposalState.QUALIFIED, ProposalState.BLOCKED}
                else None
            ),
        )
        for transition in reversed(ordered_transitions)
        if transition.proposal_id in by_id
    )
    return ResearchDashboardVM(
        generated_at_utc=generated_at_utc,
        proposals=tuple(sorted(proposal_rows, key=lambda row: row.updated_at_utc, reverse=True)),
        positions=tuple(sorted(position_rows, key=lambda row: row.observed_at_utc, reverse=True)),
        decisions=tuple(sorted(decision_rows, key=lambda row: row.occurred_at_utc, reverse=True)),
    )
