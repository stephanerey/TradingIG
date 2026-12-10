"""Read-only dashboard status for an explicitly prepared Scanner ticket."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit

ScannerTicketState = Literal["waiting", "blocked", "ready"]
_ReasonCode = str | tuple[str, ...]
_TransitionKey = tuple[
    ScannerTicketState, _ReasonCode, datetime | None, datetime | None, str | None, bool, str | None
]
_TRANSITION_LIMIT = 32


@dataclass(frozen=True)
class ScannerTicketTransition:
    at_utc: datetime
    state: ScannerTicketState
    reason: str
    hold_until_utc: datetime | None
    valid_until_utc: datetime | None
    reevaluated: bool
    risk_audit: ProposalRiskAudit | None
    reason_codes: tuple[str, ...] = ()
    calendar_title: str | None = None


@dataclass(frozen=True)
class ScannerTicketStatus:
    epic: str
    instrument: str
    side: str
    state: ScannerTicketState
    reason: str
    hold_until_utc: datetime | None
    valid_until_utc: datetime | None
    reevaluated: bool
    risk_audit: ProposalRiskAudit | None = None
    transitions: tuple[ScannerTicketTransition, ...] = ()
    draft_id: str | None = None
    calendar_title: str | None = None
    _transition_key: _TransitionKey | None = field(default=None, repr=False)


def record_scanner_ticket_transition(
    status: ScannerTicketStatus,
    previous: ScannerTicketStatus | None,
    *,
    at_utc: datetime,
    reason_code: _ReasonCode,
    signal_id: str | None,
) -> ScannerTicketStatus:
    """Record semantic changes while preserving the original facts in each transition."""
    if previous is not None and previous.epic != status.epic:
        previous = None
    transitions = previous.transitions if previous is not None else ()
    key = (
        status.state,
        reason_code,
        status.hold_until_utc,
        status.valid_until_utc,
        signal_id,
        status.reevaluated,
        status.calendar_title,
    )
    if previous is not None and previous._transition_key == key:
        return replace(status, transitions=transitions, _transition_key=key)

    transition = ScannerTicketTransition(
        at_utc=at_utc,
        state=status.state,
        reason=status.reason,
        hold_until_utc=status.hold_until_utc,
        valid_until_utc=status.valid_until_utc,
        reevaluated=status.reevaluated,
        risk_audit=status.risk_audit,
        reason_codes=reason_code if isinstance(reason_code, tuple) else (),
        calendar_title=status.calendar_title,
    )
    return replace(
        status, transitions=(*transitions, transition)[-_TRANSITION_LIMIT:], _transition_key=key
    )
