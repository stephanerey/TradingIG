"""Versioned numeric evidence for an attested, persisted proposal decision."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.domain.risk import RiskDecision, RiskExposureFacts

_PREFIX = "proposal-risk:v1:"


@dataclass(frozen=True)
class ProposalRiskAudit:
    currency: str
    budget: Decimal | None
    estimated_loss: Decimal | None
    exposure: RiskExposureFacts | None


def build_proposal_risk_audit(
    decision: RiskDecision, reference_currency: str
) -> ProposalRiskAudit | None:
    """Read the numeric facts of a risk decision without filling in absent values."""
    if not any(
        value is not None
        for value in (
            decision.budget_reference,
            decision.estimated_loss_reference,
            decision.exposure,
        )
    ):
        return None
    return ProposalRiskAudit(
        currency=reference_currency.strip().upper(),
        budget=decision.budget_reference,
        estimated_loss=decision.estimated_loss_reference,
        exposure=decision.exposure,
    )


def risk_audit_provenance(decision: RiskDecision, reference_currency: str) -> tuple[str, ...]:
    """Store only the allowed facts from the same authoritative risk decision."""
    audit = build_proposal_risk_audit(decision, reference_currency)
    if audit is None:
        return ()
    return (_PREFIX + json.dumps(proposal_risk_audit_payload(audit), separators=(",", ":")),)


def proposal_risk_audit_payload(audit: ProposalRiskAudit) -> list[object]:
    """Encode numeric evidence for standalone and embedded provenance markers."""
    exposure = audit.exposure
    return [
        audit.currency,
        str(audit.budget) if audit.budget is not None else None,
        str(audit.estimated_loss) if audit.estimated_loss is not None else None,
        [
            exposure.global_used,
            exposure.global_limit,
            exposure.underlying_used,
            exposure.underlying_limit,
        ]
        if exposure is not None
        else None,
    ]


def read_proposal_risk_audit(provenance: tuple[str, ...]) -> ProposalRiskAudit | None:
    """Treat ambiguous, unsupported and historical markers as missing evidence."""
    matches = tuple(item.removeprefix(_PREFIX) for item in provenance if item.startswith(_PREFIX))
    if len(matches) != 1 or len(matches[0]) > 256:
        return None
    try:
        return parse_proposal_risk_audit_payload(json.loads(matches[0]))
    except (ValueError, InvalidOperation, RecursionError):
        return None


def parse_proposal_risk_audit_payload(payload: object) -> ProposalRiskAudit:
    if not isinstance(payload, list) or len(payload) != 4:
        raise ValueError("Invalid proposal risk payload")
    currency, budget, loss, exposure = payload
    return ProposalRiskAudit(
        currency=proposal_audit_currency(currency),
        budget=_amount(budget),
        estimated_loss=_amount(loss),
        exposure=_exposure(exposure),
    )


def proposal_audit_currency(value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 3
        or not value.isascii()
        or not value.isalpha()
        or not value.isupper()
    ):
        raise ValueError("Invalid proposal audit currency")
    return value


def _amount(value: object) -> Decimal | None:
    if value is None:
        return None
    amount = proposal_audit_decimal(value)
    if amount < 0:
        raise ValueError("Invalid proposal risk amount")
    return amount


def proposal_audit_decimal(value: object) -> Decimal:
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("Invalid proposal audit amount")
    amount = Decimal(value)
    if not amount.is_finite() or abs(amount.adjusted()) > 32:
        raise ValueError("Invalid proposal audit amount")
    return amount


def _exposure(value: object) -> RiskExposureFacts | None:
    if value is None:
        return None
    if (
        not isinstance(value, list)
        or len(value) != 4
        or any(type(item) is not int for item in value)
    ):
        raise ValueError("Invalid proposal risk exposure")
    return RiskExposureFacts(*value)
