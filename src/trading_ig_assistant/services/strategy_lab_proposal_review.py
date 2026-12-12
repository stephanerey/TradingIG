"""Read scope-bound declined proposals without imputing their financial outcome."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from trading_ig_assistant.domain.proposal_lifecycle import (
    SCANNER_PROPOSAL_ORIGIN,
    ProposalCorrelationType,
    ProposalState,
    proposal_scope_ref,
)
from trading_ig_assistant.persistence.repositories import MarketCandleScope, TradeProposalRepository

_REVIEW_LIMIT = 400
_DECLINED_STATES = frozenset({
    ProposalState.BLOCKED, ProposalState.REJECTED, ProposalState.EXPIRED, ProposalState.CANCELLED,
})


@dataclass(frozen=True)
class DeclinedProposalReview:
    proposal_id: str
    decided_at_utc: datetime
    state: ProposalState
    reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class DeclinedProposalReviews:
    rows: tuple[DeclinedProposalReview, ...] = ()
    limited: bool = False


def review_declined_proposals(
    repository: TradeProposalRepository,
    scope: MarketCandleScope,
    starts_at_utc: datetime,
    ends_at_utc: datetime,
    strategy_id: str,
) -> DeclinedProposalReviews:
    """Keep actual proposal states separate from reconstructed replay signals."""
    snapshot = repository.scoped_journal(
        account_ref=proposal_scope_ref(scope.environment, scope.account_ref),
        limit=_REVIEW_LIMIT + 1,
    )
    latest = {item.proposal_id: item for item in snapshot.transitions}
    executed = {
        item.proposal_id for item in snapshot.transitions
        if item.position_id is not None or item.to_state is ProposalState.EXECUTED
    }
    executed.update(
        item.proposal_id for item in snapshot.correlations
        if item.entity_type in {ProposalCorrelationType.POSITION, ProposalCorrelationType.FILL}
    )
    rows = []
    for proposal in snapshot.proposals[:_REVIEW_LIMIT]:
        if (
            proposal.instrument_id != scope.source_epic
            or proposal.strategy_id != strategy_id
            or SCANNER_PROPOSAL_ORIGIN not in proposal.provenance
            or proposal.proposal_id in executed
        ):
            continue
        decision = latest.get(proposal.proposal_id)
        if (
            decision is not None and decision.to_state in _DECLINED_STATES
            and starts_at_utc <= decision.occurred_at_utc < ends_at_utc
        ):
            rows.append(DeclinedProposalReview(
                proposal.proposal_id, decision.occurred_at_utc, decision.to_state,
                decision.reason_codes,
            ))
    rows.sort(key=lambda item: (item.decided_at_utc, item.proposal_id), reverse=True)
    return DeclinedProposalReviews(tuple(rows), limited=len(snapshot.proposals) > _REVIEW_LIMIT)
