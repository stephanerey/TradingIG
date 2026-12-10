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
    exposure = audit.exposure
    payload = [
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
    return (_PREFIX + json.dumps(payload, separators=(",", ":")),)


def read_proposal_risk_audit(provenance: tuple[str, ...]) -> ProposalRiskAudit | None:
    """Treat ambiguous, unsupported and historical markers as missing evidence."""
    matches = tuple(item.removeprefix(_PREFIX) for item in provenance if item.startswith(_PREFIX))
    if len(matches) != 1 or len(matches[0]) > 256:
        return None
    try:
        payload = json.loads(matches[0])
        if not isinstance(payload, list) or len(payload) != 4:
            return None
        currency, budget, loss, exposure = payload
        if (
            not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
            or not currency.isupper()
        ):
            return None
        return ProposalRiskAudit(
            currency=currency,
            budget=_amount(budget),
            estimated_loss=_amount(loss),
            exposure=_exposure(exposure),
        )
    except (ValueError, InvalidOperation, RecursionError):
        return None


def _amount(value: object) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("Invalid proposal risk amount")
    amount = Decimal(value)
    if not amount.is_finite() or amount < 0 or abs(amount.adjusted()) > 32:
        raise ValueError("Invalid proposal risk amount")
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
