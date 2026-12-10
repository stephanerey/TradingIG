"""Versioned journal evidence for a prepared Scanner proposal."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import InvalidOperation

from trading_ig_assistant.domain.proposal_lifecycle import ProposalState
from trading_ig_assistant.domain.proposal_risk_audit import (
    ProposalRiskAudit,
    parse_proposal_risk_audit_payload,
    proposal_risk_audit_payload,
)

_PREFIX = "proposal-scanner-review:v1:"
_MAX_PAYLOAD_LENGTH = 48_000
_MAX_STEPS = 32
_MAX_STEP_REASONS = 16
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,191}")
_REASON_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
_STATES = ("waiting", "blocked", "ready")
_DRAFT_ID = re.compile(r"scanner-draft:[a-f0-9]{32}")
DRAFT_PROVENANCE_PREFIX = "prepared-draft:"
SCANNER_DRAFT_OBSERVED = "scanner_draft_observed"


@dataclass(frozen=True)
class ScannerProposalReviewStep:
    at_utc: datetime
    state: str
    reason_codes: tuple[str, ...]
    hold_until_utc: datetime | None
    valid_until_utc: datetime | None
    reevaluated: bool
    risk_audit: ProposalRiskAudit | None
    calendar_title: str | None = None


@dataclass(frozen=True)
class ScannerProposalReviewAudit:
    initial_signal_id: str
    final_signal_id: str
    steps: tuple[ScannerProposalReviewStep, ...]
    draft_id: str | None = None


@dataclass(frozen=True)
class ObservedScannerDraft:
    generation_id: int
    environment: str
    account_ref: str
    instrument_id: str
    strategy_id: str
    prepared_at_utc: datetime
    expires_at_utc: datetime
    review: ScannerProposalReviewAudit


@dataclass(frozen=True)
class UnsubmittedScannerDraft:
    draft_id: str
    environment: str
    account_ref: str
    instrument_id: str
    strategy_id: str
    prepared_at_utc: datetime
    expires_at_utc: datetime
    decided_at_utc: datetime
    state: ProposalState
    review: ScannerProposalReviewAudit


def scanner_review_audit_provenance(audit: ScannerProposalReviewAudit | None) -> tuple[str, ...]:
    if audit is None or not 1 <= len(audit.steps) <= _MAX_STEPS:
        return ()
    try:
        payload = [
            _signal_id(audit.initial_signal_id),
            _signal_id(audit.final_signal_id),
            [_step_payload(step) for step in audit.steps],
        ]
        if audit.draft_id is not None:
            payload.append(_draft_id(audit.draft_id))
        packed = json.dumps(payload, separators=(",", ":"))
    except (ValueError, InvalidOperation):
        return ()
    return (_PREFIX + packed,) if len(packed) <= _MAX_PAYLOAD_LENGTH else ()


def read_scanner_review_audit(provenance: tuple[str, ...]) -> ScannerProposalReviewAudit | None:
    matches = tuple(item.removeprefix(_PREFIX) for item in provenance if item.startswith(_PREFIX))
    if len(matches) != 1 or len(matches[0]) > _MAX_PAYLOAD_LENGTH:
        return None
    try:
        payload = json.loads(matches[0])
        if not isinstance(payload, list) or len(payload) not in (3, 4):
            return None
        initial_signal_id, final_signal_id, steps = payload[:3]
        if not isinstance(steps, list) or not 1 <= len(steps) <= _MAX_STEPS:
            return None
        return ScannerProposalReviewAudit(
            initial_signal_id=_signal_id(initial_signal_id),
            final_signal_id=_signal_id(final_signal_id),
            steps=tuple(_read_step(step) for step in steps),
            draft_id=_draft_id(payload[3]) if len(payload) == 4 else None,
        )
    except (ValueError, InvalidOperation, RecursionError):
        return None


def _step_payload(step: ScannerProposalReviewStep) -> list[object]:
    risk = proposal_risk_audit_payload(step.risk_audit) if step.risk_audit is not None else None
    if risk is not None:
        parse_proposal_risk_audit_payload(risk)
    payload = [
        _utc(step.at_utc).isoformat(),
        _state(step.state),
        _reasons(step.reason_codes),
        _utc(step.hold_until_utc).isoformat() if step.hold_until_utc is not None else None,
        _utc(step.valid_until_utc).isoformat() if step.valid_until_utc is not None else None,
        _reevaluated(step.reevaluated),
        risk,
    ]
    if step.calendar_title is not None:
        payload.append(_calendar_title(step.calendar_title))
    return payload


def _read_step(payload: object) -> ScannerProposalReviewStep:
    if not isinstance(payload, list) or len(payload) not in (7, 8):
        raise ValueError("Invalid Scanner proposal review step")
    at, state, reasons, hold_until, valid_until, reevaluated, risk = payload[:7]
    return ScannerProposalReviewStep(
        at_utc=_read_utc(at),
        state=_state(state),
        reason_codes=_reasons(reasons),
        hold_until_utc=_read_utc(hold_until) if hold_until is not None else None,
        valid_until_utc=_read_utc(valid_until) if valid_until is not None else None,
        reevaluated=_reevaluated(reevaluated),
        risk_audit=parse_proposal_risk_audit_payload(risk) if risk is not None else None,
        calendar_title=_calendar_title(payload[7]) if len(payload) == 8 else None,
    )


def scanner_draft_provenance(audit: ScannerProposalReviewAudit | None) -> tuple[str, ...]:
    if audit is not None and audit.draft_id is not None and _DRAFT_ID.fullmatch(audit.draft_id):
        return (DRAFT_PROVENANCE_PREFIX + audit.draft_id,)
    return ()


def _draft_id(value: object) -> str:
    if not isinstance(value, str) or not _DRAFT_ID.fullmatch(value):
        raise ValueError("Invalid Scanner draft ID")
    return value


def _calendar_title(value: object) -> str:
    if (
        not isinstance(value, str) or not 1 <= len(value) <= 180
        or not value.isprintable() or not value.strip()
    ):
        raise ValueError("Invalid Scanner calendar title")
    return value


def _signal_id(value: object) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError("Invalid Scanner proposal signal ID")
    return value


def _state(value: object) -> str:
    if not isinstance(value, str) or value not in _STATES:
        raise ValueError("Invalid Scanner proposal review state")
    return value


def _reasons(value: object) -> tuple[str, ...]:
    if not isinstance(value, (tuple, list)) or not 1 <= len(value) <= _MAX_STEP_REASONS:
        raise ValueError("Invalid Scanner proposal review reasons")
    codes = tuple(value)
    if any(not isinstance(code, str) or not _REASON_CODE.fullmatch(code) for code in codes):
        raise ValueError("Invalid Scanner proposal review reason code")
    return codes


def _reevaluated(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("Invalid Scanner proposal reevaluation indicator")
    return value


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Scanner proposal review requires UTC")
    return value


def _read_utc(value: object) -> datetime:
    if not isinstance(value, str) or len(value) > 32:
        raise ValueError("Invalid Scanner proposal review timestamp")
    return _utc(datetime.fromisoformat(value))
