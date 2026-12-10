"""Append-only lifecycle of a local simulation proposal."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

SCANNER_PROPOSAL_ORIGIN = "proposal-origin:scanner-v1"
UNSUBMITTED_SCANNER_PROPOSAL = "proposal-origin:unsubmitted-scanner-v1"


class ProposalState(StrEnum):
    DETECTED = "detected"
    WATCHING = "watching"
    QUALIFIED = "qualified"
    BLOCKED = "blocked"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    APPROVED = "approved"
    SUBMITTED = "submitted"
    EXECUTED = "executed"
    FAILED = "failed"
    EXPIRED = "expired"
    CLOSED = "closed"


_ALLOWED_TRANSITIONS = {
    ProposalState.DETECTED: frozenset(
        {
            ProposalState.WATCHING,
            ProposalState.QUALIFIED,
            ProposalState.BLOCKED,
            ProposalState.REJECTED,
            ProposalState.EXPIRED,
            ProposalState.CANCELLED,
        }
    ),
    ProposalState.WATCHING: frozenset(
        {
            ProposalState.QUALIFIED,
            ProposalState.BLOCKED,
            ProposalState.REJECTED,
            ProposalState.EXPIRED,
            ProposalState.CANCELLED,
        }
    ),
    ProposalState.QUALIFIED: frozenset(
        {
            ProposalState.APPROVED,
            ProposalState.BLOCKED,
            ProposalState.REJECTED,
            ProposalState.EXPIRED,
            ProposalState.CANCELLED,
        }
    ),
    ProposalState.APPROVED: frozenset(
        {
            ProposalState.SUBMITTED,
            ProposalState.CANCELLED,
            ProposalState.FAILED,
            ProposalState.EXPIRED,
        }
    ),
    ProposalState.SUBMITTED: frozenset(
        {ProposalState.EXECUTED, ProposalState.FAILED, ProposalState.CANCELLED}
    ),
    ProposalState.EXECUTED: frozenset({ProposalState.CLOSED, ProposalState.FAILED}),
    ProposalState.BLOCKED: frozenset(),
    ProposalState.REJECTED: frozenset(),
    ProposalState.CANCELLED: frozenset(),
    ProposalState.FAILED: frozenset(),
    ProposalState.EXPIRED: frozenset(),
    ProposalState.CLOSED: frozenset(),
}


@dataclass(frozen=True)
class TradeProposalRecord:
    proposal_id: str
    created_at_utc: datetime
    environment: str
    account_ref: str
    instrument_id: str
    strategy_id: str
    signal_id: str
    expires_at_utc: datetime
    provenance: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_utc(self.created_at_utc)
        _require_utc(self.expires_at_utc)
        if self.environment not in {"demo", "live", "simulation"}:
            raise ValueError("Proposal evidence requires demo, live, or simulation context.")
        if self.expires_at_utc <= self.created_at_utc:
            raise ValueError("Proposal expiry must follow creation.")
        fields = (
            self.proposal_id,
            self.account_ref,
            self.instrument_id,
            self.strategy_id,
            self.signal_id,
        )
        if not all(value.strip() for value in fields) or not self.provenance:
            raise ValueError("Proposal identity and provenance are required.")


@dataclass(frozen=True)
class ProposalTransition:
    transition_id: str
    proposal_id: str
    occurred_at_utc: datetime
    from_state: ProposalState | None
    to_state: ProposalState
    reason_codes: tuple[str, ...]
    provenance: tuple[str, ...]
    risk_decision_id: str | None = None
    order_id: str | None = None
    position_id: str | None = None

    def __post_init__(self) -> None:
        _require_utc(self.occurred_at_utc)
        if not self.transition_id.strip() or not self.proposal_id.strip():
            raise ValueError("Proposal transition requires stable identities.")
        if not self.reason_codes or not self.provenance:
            raise ValueError("Proposal transition requires reasons and provenance.")
        validate_proposal_transition(self.from_state, self.to_state)


class ProposalCorrelationType(StrEnum):
    RISK_DECISION = "risk_decision"
    ORDER_INTENT = "order_intent"
    ORDER = "order"
    POSITION = "position"
    FILL = "fill"
    CLOSE = "close"


@dataclass(frozen=True)
class ProposalCorrelationRecord:
    correlation_id: str
    proposal_id: str
    occurred_at_utc: datetime
    entity_type: ProposalCorrelationType
    entity_id: str
    provenance: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_utc(self.occurred_at_utc)
        if not all(
            value.strip()
            for value in (self.correlation_id, self.proposal_id, self.entity_id)
        ):
            raise ValueError("Proposal correlation requires stable identities.")
        if not self.provenance:
            raise ValueError("Proposal correlation requires provenance.")


def proposal_scope_ref(environment: str, opaque_account_ref: str) -> str:
    """Store IG price provenance in the account scope of a local simulation proposal."""
    normalized_environment = environment.lower()
    if normalized_environment not in {"demo", "live"} or not opaque_account_ref.strip():
        raise ValueError(
            "Proposal scope requires an IG environment and an opaque account reference."
        )
    return f"{normalized_environment}:{opaque_account_ref}"


def validate_proposal_transition(
    from_state: ProposalState | None,
    to_state: ProposalState,
) -> None:
    if from_state is None:
        if to_state is not ProposalState.DETECTED:
            raise ValueError("A proposal lifecycle must start in DETECTED.")
        return
    if to_state not in _ALLOWED_TRANSITIONS[from_state]:
        raise ValueError(f"Illegal proposal transition: {from_state.value} -> {to_state.value}.")


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Proposal lifecycle timestamps must use UTC.")
