"""Versioned journal evidence from a confirmed simulated position closure."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.positions import (
    PaperExitReason,
    PaperPosition,
    PaperPositionStatus,
)
from trading_ig_assistant.domain.proposal_risk_audit import (
    proposal_audit_currency,
    proposal_audit_decimal,
)

_PREFIX = "proposal-close:v1:"
_MAX_PAYLOAD_LENGTH = 1024
_POSITION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,191}")


@dataclass(frozen=True)
class ProposalCloseAudit:
    position_id: str
    currency: str
    direction: OrderDirection
    quantity: Decimal
    entry_price: Decimal
    close_price: Decimal
    stop: Decimal | None
    target: Decimal | None
    net_pnl: Decimal
    exit_reason: PaperExitReason


def close_audit_provenance(position: PaperPosition) -> tuple[str, ...]:
    if (
        position.status is not PaperPositionStatus.CLOSED
        or position.closed_at_utc is None
        or position.close_price is None
        or position.closing_fee is None
        or position.realized_pnl is None
        or position.exit_reason is None
    ):
        return ()
    payload = [
        position.position_id,
        position.currency,
        position.direction,
        str(position.initial_quantity),
        str(position.entry_price),
        str(position.close_price),
        str(position.current_stop) if position.current_stop is not None else None,
        str(position.target) if position.target is not None else None,
        str(position.realized_pnl),
        position.exit_reason,
    ]
    try:
        _read_payload(payload)
    except (ValueError, InvalidOperation):
        return ()
    packed = json.dumps(payload, separators=(",", ":"))
    return (_PREFIX + packed,) if len(packed) <= _MAX_PAYLOAD_LENGTH else ()


def read_proposal_close_audit(provenance: tuple[str, ...]) -> ProposalCloseAudit | None:
    matches = tuple(item.removeprefix(_PREFIX) for item in provenance if item.startswith(_PREFIX))
    if len(matches) != 1 or len(matches[0]) > _MAX_PAYLOAD_LENGTH:
        return None
    try:
        return _read_payload(json.loads(matches[0]))
    except (ValueError, InvalidOperation, RecursionError):
        return None


def _read_payload(payload: object) -> ProposalCloseAudit:
    if not isinstance(payload, list) or len(payload) != 10:
        raise ValueError("Invalid simulated proposal close payload")
    (
        position_id,
        currency,
        direction,
        quantity,
        entry,
        close,
        stop,
        target,
        net_pnl,
        exit_reason,
    ) = payload
    if not isinstance(position_id, str) or not _POSITION_ID.fullmatch(position_id):
        raise ValueError("Invalid simulated proposal position ID")
    return ProposalCloseAudit(
        position_id=position_id,
        currency=proposal_audit_currency(currency),
        direction=OrderDirection(direction),
        quantity=_positive_amount(quantity),
        entry_price=_positive_amount(entry),
        close_price=_positive_amount(close),
        stop=_positive_amount(stop) if stop is not None else None,
        target=_positive_amount(target) if target is not None else None,
        net_pnl=proposal_audit_decimal(net_pnl),
        exit_reason=PaperExitReason(exit_reason),
    )


def _positive_amount(value: object) -> Decimal:
    amount = proposal_audit_decimal(value)
    if amount <= 0:
        raise ValueError("Simulated proposal quantity and levels must be positive")
    return amount
