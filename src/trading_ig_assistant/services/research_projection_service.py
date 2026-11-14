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
from trading_ig_assistant.domain.proposal_lifecycle import (
    ProposalCorrelationRecord,
    ProposalCorrelationType,
    ProposalTransition,
    TradeProposalRecord,
)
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
) -> ResearchDashboardVM:
    proposal_rows: list[ProposalWatchVM] = []
    position_rows: list[PositionReviewVM] = []
    decision_rows: list[RecentDecisionVM] = []
    by_id = {proposal.proposal_id: proposal for proposal in proposals}
    for proposal in proposals:
        history = transitions.get(proposal.proposal_id, ())
        if not history:
            continue
        latest = history[-1]
        proposal_rows.append(
            ProposalWatchVM(
                proposal_id=proposal.proposal_id,
                instrument_id=proposal.instrument_id,
                strategy_id=proposal.strategy_id,
                state=latest.to_state.value,
                updated_at_utc=latest.occurred_at_utc,
                expires_at_utc=proposal.expires_at_utc,
                reason_codes=latest.reason_codes,
            )
        )
        decision_rows.extend(
            RecentDecisionVM(
                decision_id=transition.transition_id,
                proposal_id=proposal.proposal_id,
                decision=transition.to_state.value,
                occurred_at_utc=transition.occurred_at_utc,
                reason_codes=transition.reason_codes,
            )
            for transition in history[-5:]
        )
    for proposal_id, records in correlations.items():
        proposal = by_id.get(proposal_id)
        if proposal is None:
            continue
        latest_state = (
            transitions[proposal_id][-1].to_state.value
            if transitions.get(proposal_id)
            else "unknown"
        )
        position_rows.extend(
            PositionReviewVM(
                position_id=record.entity_id,
                proposal_id=proposal_id,
                instrument_id=proposal.instrument_id,
                state=latest_state,
                observed_at_utc=record.occurred_at_utc,
            )
            for record in records
            if record.entity_type is ProposalCorrelationType.POSITION
        )
    return ResearchDashboardVM(
        generated_at_utc=generated_at_utc,
        proposals=tuple(sorted(proposal_rows, key=lambda row: row.updated_at_utc, reverse=True)),
        positions=tuple(
            sorted(position_rows, key=lambda row: row.observed_at_utc, reverse=True)
        ),
        decisions=tuple(
            sorted(decision_rows, key=lambda row: row.occurred_at_utc, reverse=True)[:50]
        ),
    )
