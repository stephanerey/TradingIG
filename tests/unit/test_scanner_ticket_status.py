from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit
from trading_ig_assistant.ui.models.scanner_ticket_status import (
    ScannerTicketStatus,
    record_scanner_ticket_transition,
)

NOW = datetime(2026, 12, 10, 14, tzinfo=UTC)
WAITING = ScannerTicketStatus(
    epic="GOLD",
    instrument="Or Spot",
    side="buy",
    state="waiting",
    reason="Annonce attendue",
    hold_until_utc=NOW + timedelta(minutes=15),
    valid_until_utc=None,
    reevaluated=False,
)


def test_history_deduplicates_language_and_risk_refreshes_but_keeps_live_details():
    initial_audit = ProposalRiskAudit("EUR", Decimal("100"), Decimal("120"), None)
    blocked = replace(WAITING, state="blocked", reason="Plafond", risk_audit=initial_audit)
    initial = record_scanner_ticket_transition(
        blocked, None, at_utc=NOW, reason_code=("RISK_BUDGET",), signal_id="signal"
    )

    refreshed_audit = replace(initial_audit, estimated_loss=Decimal("125.50"))
    status = record_scanner_ticket_transition(
        replace(blocked, reason="Budget", risk_audit=refreshed_audit),
        initial,
        at_utc=NOW + timedelta(seconds=1),
        reason_code=("RISK_BUDGET",),
        signal_id="signal",
    )

    assert status.risk_audit == refreshed_audit and status.reason == "Budget"
    assert status.transitions is initial.transitions
    assert status.transitions[0].reason == "Plafond"
    assert status.transitions[0].risk_audit == initial_audit


def test_history_records_hold_signal_and_validity_changes():
    held = record_scanner_ticket_transition(
        WAITING, None, at_utc=NOW, reason_code="CALENDAR_HOLD", signal_id="signal"
    )
    extended = record_scanner_ticket_transition(
        replace(WAITING, hold_until_utc=NOW + timedelta(minutes=20)),
        held,
        at_utc=NOW + timedelta(minutes=5),
        reason_code="CALENDAR_HOLD",
        signal_id="signal",
    )
    assert held.transitions[0].hold_until_utc != extended.transitions[1].hold_until_utc

    valid_until = NOW + timedelta(minutes=22)
    ready = replace(
        WAITING, state="ready", hold_until_utc=None, valid_until_utc=valid_until, reevaluated=True
    )
    assessed = record_scanner_ticket_transition(
        ready,
        extended,
        at_utc=NOW + timedelta(minutes=20),
        reason_code="SCANNER_READY",
        signal_id="new-signal",
    )
    fresh_signal = record_scanner_ticket_transition(
        ready,
        assessed,
        at_utc=NOW + timedelta(minutes=20, seconds=30),
        reason_code="SCANNER_READY",
        signal_id="next-signal",
    )
    fresh_validity = record_scanner_ticket_transition(
        replace(ready, valid_until_utc=valid_until + timedelta(minutes=1)),
        fresh_signal,
        at_utc=NOW + timedelta(minutes=21),
        reason_code="SCANNER_READY",
        signal_id="next-signal",
    )
    assert [entry.state for entry in fresh_validity.transitions] == [
        "waiting",
        "waiting",
        "ready",
        "ready",
        "ready",
    ]
    assert fresh_validity.transitions[-1].reevaluated
    assert fresh_validity.transitions[-1].valid_until_utc == valid_until + timedelta(minutes=1)


def test_history_is_bounded_in_observation_order_and_isolated_by_contract():
    status = None
    for step in range(35):
        status = record_scanner_ticket_transition(
            WAITING,
            status,
            at_utc=NOW + timedelta(seconds=step),
            reason_code="CALENDAR_HOLD",
            signal_id=str(step),
        )
    assert status is not None
    assert len(status.transitions) == 32
    assert status.transitions[0].at_utc == NOW + timedelta(seconds=3)

    adjusted_clock = record_scanner_ticket_transition(
        WAITING, status, at_utc=NOW, reason_code="CALENDAR_HOLD", signal_id="new-signal"
    )
    assert adjusted_clock.transitions[-1].at_utc == NOW
    assert adjusted_clock.transitions[-2] == status.transitions[-1]

    isolated = record_scanner_ticket_transition(
        replace(WAITING, epic="FRANCE40"),
        adjusted_clock,
        at_utc=NOW,
        reason_code="CALENDAR_HOLD",
        signal_id="new-signal",
    )
    assert len(isolated.transitions) == 1 and isolated.transitions[0].at_utc == NOW
