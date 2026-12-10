"""Safe orchestration of the local simulation proposal lifecycle."""

from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256

from trading_ig_assistant.domain.proposal_lifecycle import (
    ProposalCorrelationRecord,
    ProposalCorrelationType,
    ProposalState,
    ProposalTransition,
    TradeProposalRecord,
)
from trading_ig_assistant.persistence.repositories import (
    DuplicateResearchRecordError,
    TradeProposalRepository,
)


class ProposalLifecycleService:
    """Records state changes only; it has no IG adapter and cannot transmit orders."""

    def __init__(self, repository: TradeProposalRepository) -> None:
        self._repository = repository

    def detect(self, proposal: TradeProposalRecord) -> ProposalTransition:
        self._repository.append_proposal(proposal)
        transition = self._detected(proposal)
        self._repository.append_transition(transition)
        return transition

    def _detected(self, proposal: TradeProposalRecord) -> ProposalTransition:
        return self._transition(
            proposal.proposal_id,
            occurred_at_utc=proposal.created_at_utc,
            from_state=None,
            to_state=ProposalState.DETECTED,
            reason_codes=("LOCAL_SIMULATION_PROPOSAL_DETECTED",),
            provenance=proposal.provenance,
        )

    def archive_unsubmitted(
        self,
        proposal: TradeProposalRecord,
        *,
        occurred_at_utc: datetime,
        state: ProposalState,
        reason_code: str,
    ) -> None:
        detected = self._detected(proposal)
        outcome = self._transition(
            proposal.proposal_id,
            occurred_at_utc=occurred_at_utc,
            from_state=ProposalState.DETECTED,
            to_state=state,
            reason_codes=(reason_code,),
            provenance=("execution:unsubmitted-local-simulation",),
        )
        self._repository.append_unsubmitted_proposal(proposal, detected, outcome)

    def ensure_detected(self, proposal: TradeProposalRecord) -> ProposalTransition:
        """Create the immutable proposal once and return its initial transition."""

        existing = self._repository.proposal(proposal.proposal_id)
        if existing is not None:
            if existing != proposal:
                raise ValueError("Proposal ID already exists with different evidence.")
            history = self._repository.transitions(proposal.proposal_id)
            if not history:
                raise ValueError("Persisted proposal is missing its initial transition.")
            return history[0]
        return self.detect(proposal)

    def correlate(
        self,
        proposal_id: str,
        *,
        occurred_at_utc: datetime,
        entity_type: ProposalCorrelationType,
        entity_id: str,
        provenance: tuple[str, ...],
    ) -> ProposalCorrelationRecord:
        """Append an auditable link without mutating or transmitting anything."""
        if occurred_at_utc.tzinfo is None or occurred_at_utc.utcoffset() != UTC.utcoffset(
            occurred_at_utc
        ):
            raise ValueError("Proposal correlation timestamps must use UTC.")
        identity = "|".join(
            (proposal_id, occurred_at_utc.isoformat(), entity_type.value, entity_id)
        )
        record = ProposalCorrelationRecord(
            correlation_id=f"proposal-correlation:{sha256(identity.encode()).hexdigest()}",
            proposal_id=proposal_id,
            occurred_at_utc=occurred_at_utc,
            entity_type=entity_type,
            entity_id=entity_id,
            provenance=provenance,
        )
        try:
            self._repository.append_correlation(record)
        except DuplicateResearchRecordError:
            existing = self._repository.correlations(proposal_id)
            match = next(
                (item for item in existing if item.correlation_id == record.correlation_id),
                None,
            )
            if match != record:
                raise
            return match
        return record

    def transition(
        self,
        proposal_id: str,
        *,
        occurred_at_utc: datetime,
        to_state: ProposalState,
        reason_codes: tuple[str, ...],
        provenance: tuple[str, ...],
        risk_decision_id: str | None = None,
        order_id: str | None = None,
        position_id: str | None = None,
    ) -> ProposalTransition:
        history = self._repository.transitions(proposal_id)
        from_state = history[-1].to_state if history else None
        transition = self._transition(
            proposal_id,
            occurred_at_utc=occurred_at_utc,
            from_state=from_state,
            to_state=to_state,
            reason_codes=reason_codes,
            provenance=provenance,
            risk_decision_id=risk_decision_id,
            order_id=order_id,
            position_id=position_id,
        )
        self._repository.append_transition(transition)
        return transition

    def ensure_transition(
        self,
        proposal_id: str,
        *,
        occurred_at_utc: datetime,
        to_state: ProposalState,
        reason_codes: tuple[str, ...],
        provenance: tuple[str, ...],
        risk_decision_id: str | None = None,
        order_id: str | None = None,
        position_id: str | None = None,
    ) -> ProposalTransition:
        """Advance once while making repeated GUI submission callbacks harmless."""

        history = self._repository.transitions(proposal_id)
        existing = next(
            (transition for transition in reversed(history) if transition.to_state is to_state),
            None,
        )
        if existing is not None:
            return existing
        return self.transition(
            proposal_id,
            occurred_at_utc=occurred_at_utc,
            to_state=to_state,
            reason_codes=reason_codes,
            provenance=provenance,
            risk_decision_id=risk_decision_id,
            order_id=order_id,
            position_id=position_id,
        )

    @staticmethod
    def _transition(
        proposal_id: str,
        *,
        occurred_at_utc: datetime,
        from_state: ProposalState | None,
        to_state: ProposalState,
        reason_codes: tuple[str, ...],
        provenance: tuple[str, ...],
        risk_decision_id: str | None = None,
        order_id: str | None = None,
        position_id: str | None = None,
    ) -> ProposalTransition:
        if occurred_at_utc.tzinfo is None or occurred_at_utc.utcoffset() != UTC.utcoffset(
            occurred_at_utc
        ):
            raise ValueError("Proposal lifecycle timestamps must use UTC.")
        identity = "|".join(
            (
                proposal_id,
                occurred_at_utc.isoformat(),
                from_state.value if from_state else "none",
                to_state.value,
                *reason_codes,
            )
        )
        return ProposalTransition(
            transition_id=f"proposal-transition:{sha256(identity.encode()).hexdigest()}",
            proposal_id=proposal_id,
            occurred_at_utc=occurred_at_utc,
            from_state=from_state,
            to_state=to_state,
            reason_codes=reason_codes,
            provenance=provenance,
            risk_decision_id=risk_decision_id,
            order_id=order_id,
            position_id=position_id,
        )
