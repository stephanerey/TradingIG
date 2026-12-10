"""Read-only R10 dashboard projections for simulation monitoring."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from trading_ig_assistant.domain.proposal_close_audit import ProposalCloseAudit
from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit
from trading_ig_assistant.domain.proposal_scanner_audit import ScannerProposalReviewAudit


@dataclass(frozen=True)
class ProposalWatchVM:
    proposal_id: str
    instrument_id: str
    strategy_id: str
    state: str
    updated_at_utc: datetime
    expires_at_utc: datetime
    reason_codes: tuple[str, ...]
    created_at_utc: datetime | None = None
    signal_id: str | None = None
    scanner_origin: bool = False
    scanner_review_audit: ScannerProposalReviewAudit | None = None
    scanner_unsubmitted: bool = False

    def __post_init__(self) -> None:
        if not all(
            value.strip()
            for value in (
                self.proposal_id,
                self.instrument_id,
                self.strategy_id,
                self.state,
            )
        ):
            raise ValueError("proposal dashboard identity is required")
        _require_utc(self.updated_at_utc)
        _require_utc(self.expires_at_utc)
        if self.created_at_utc is not None:
            _require_utc(self.created_at_utc)


@dataclass(frozen=True)
class PositionReviewVM:
    position_id: str
    proposal_id: str
    instrument_id: str
    state: str
    observed_at_utc: datetime
    order_intent_id: str | None = None
    close_audit: ProposalCloseAudit | None = None

    def __post_init__(self) -> None:
        if not all(
            value.strip()
            for value in (
                self.position_id,
                self.proposal_id,
                self.instrument_id,
                self.state,
            )
        ):
            raise ValueError("position dashboard identity is required")
        _require_utc(self.observed_at_utc)


@dataclass(frozen=True)
class RecentDecisionVM:
    decision_id: str
    proposal_id: str
    decision: str
    occurred_at_utc: datetime
    reason_codes: tuple[str, ...]
    risk_decision_id: str | None = None
    order_id: str | None = None
    position_id: str | None = None
    risk_audit: ProposalRiskAudit | None = None

    def __post_init__(self) -> None:
        if not all(value.strip() for value in (self.decision_id, self.proposal_id, self.decision)):
            raise ValueError("decision dashboard identity is required")
        _require_utc(self.occurred_at_utc)


@dataclass(frozen=True)
class ResearchDashboardVM:
    generated_at_utc: datetime
    proposals: tuple[ProposalWatchVM, ...]
    positions: tuple[PositionReviewVM, ...]
    decisions: tuple[RecentDecisionVM, ...]
    simulation_only: bool = True
    scanner_draft_observations: tuple[ProposalWatchVM, ...] = ()

    def __post_init__(self) -> None:
        _require_utc(self.generated_at_utc)
        if not self.simulation_only:
            raise ValueError("R10 dashboard projections are simulation-only")


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("research dashboard timestamps must use UTC")
