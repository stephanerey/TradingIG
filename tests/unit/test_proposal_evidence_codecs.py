import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.adapter_contracts import AccountRef, OrderDirection
from trading_ig_assistant.domain.positions import (
    PaperExitReason,
    PaperPosition,
    PaperPositionStatus,
)
from trading_ig_assistant.domain.proposal_close_audit import (
    close_audit_provenance,
    read_proposal_close_audit,
)
from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit
from trading_ig_assistant.domain.proposal_scanner_audit import (
    ScannerProposalReviewAudit,
    ScannerProposalReviewStep,
    read_scanner_review_audit,
    scanner_review_audit_provenance,
)
from trading_ig_assistant.domain.risk import RiskExposureFacts

NOW = datetime(2026, 12, 10, 15, 0, 0, 123456, tzinfo=UTC)
SCANNER_PREFIX = "proposal-scanner-review:v1:"
CLOSE_PREFIX = "proposal-close:v1:"


def _scanner_audit() -> ScannerProposalReviewAudit:
    hold_until = NOW + timedelta(minutes=15)
    risk = ProposalRiskAudit(
        "EUR", Decimal("12.500"), Decimal("13.4000"), RiskExposureFacts(1, 2, 1, 1)
    )
    return ScannerProposalReviewAudit(
        "trend_follow:IX.D.CAC.IMF.IP:2026-12-10T14:59:00+00:00",
        "trend_follow:IX.D.CAC.IMF.IP:2026-12-10T15:15:00+00:00",
        (
            ScannerProposalReviewStep(
                NOW, "waiting", ("CALENDAR_HOLD",), hold_until, None, False, None
            ),
            ScannerProposalReviewStep(
                hold_until, "blocked", ("per_trade_limit",), None, None, True, risk
            ),
            ScannerProposalReviewStep(
                hold_until,
                "ready",
                ("SCANNER_READY",),
                None,
                hold_until + timedelta(minutes=2),
                True,
                risk,
            ),
        ),
    )


def _closed_position() -> PaperPosition:
    return PaperPosition(
        position_id="PAPER-TEST-1",
        intent_id="TEST-1",
        account=AccountRef("paper", "simulation", "local"),
        product_id="SYNTHETIC-EUR",
        underlying_id="SYNTHETIC",
        direction=OrderDirection.SELL,
        quantity=Decimal("0.2500"),
        original_quantity=Decimal("1.2500"),
        entry_price=Decimal("100.1250"),
        current_stop=Decimal("101.200"),
        target=None,
        knockout=None,
        opened_at_utc=NOW,
        opening_fee=Decimal("0.00"),
        entry_slippage=Decimal("0.00"),
        currency="EUR",
        price_provenance="fixture-only-provider-text",
        fill_model_version="paper-fill-v1",
        status=PaperPositionStatus.CLOSED,
        closed_at_utc=NOW + timedelta(minutes=3),
        close_price=Decimal("101.1800"),
        closing_fee=Decimal("0.125"),
        realized_pnl=Decimal("-2.37500"),
        exit_reason=PaperExitReason.MANUAL,
    )


def test_scanner_round_trip_keeps_exact_instants_order_and_risk_amounts():
    audit = _scanner_audit()
    encoded = scanner_review_audit_provenance(audit)
    restored = read_scanner_review_audit(("legacy-evidence", *encoded))

    assert restored == audit
    assert restored is not None and restored.steps[1].risk_audit is not None
    assert str(restored.steps[1].risk_audit.estimated_loss) == "13.4000"


def test_scanner_rejects_non_tokens_non_utc_and_unbounded_history():
    audit = _scanner_audit()
    step = audit.steps[0]
    for rejected in (
        replace(audit, initial_signal_id="FOMC source title"),
        replace(audit, steps=(replace(step, reason_codes=("Attente de l’annonce",)),)),
        replace(audit, steps=(replace(step, at_utc=NOW.astimezone(timezone(timedelta(hours=1)))),)),
        replace(audit, steps=(step,) * 33),
        replace(audit, steps=()),
    ):
        assert scanner_review_audit_provenance(rejected) == ()


def test_scanner_reader_rejects_wrong_shapes_while_preserving_legacy_rows():
    encoded = scanner_review_audit_provenance(_scanner_audit())
    payload = json.loads(encoded[0].removeprefix(SCANNER_PREFIX))
    payload[2][0][5] = 1

    assert scanner_review_audit_provenance(None) == ()
    for provenance in (
        ("legacy-evidence",),
        (encoded[0].replace(":v1:", ":v9:", 1),),
        encoded * 2,
        (SCANNER_PREFIX + json.dumps(payload),),
        (SCANNER_PREFIX + "[" * 50_000,),
    ):
        assert read_scanner_review_audit(provenance) is None


def test_close_round_trip_carries_initial_quantity_and_attested_signed_result():
    closed = _closed_position()
    encoded = close_audit_provenance(closed)
    assert "fixture-only-provider-text" not in encoded[0]
    result = read_proposal_close_audit(encoded)

    assert result is not None
    assert result.position_id == closed.position_id and result.currency == closed.currency
    assert result.direction is OrderDirection.SELL
    assert str(result.quantity) == "1.2500"
    assert str(result.entry_price) == "100.1250" and str(result.close_price) == "101.1800"
    assert result.stop == closed.current_stop and result.target is None
    assert str(result.net_pnl) == "-2.37500" and result.exit_reason is PaperExitReason.MANUAL


def test_close_reader_handles_legacy_and_writer_requires_confirmed_finite_closure():
    assert read_proposal_close_audit(("legacy-evidence",)) is None
    closed = _closed_position()
    assert close_audit_provenance(replace(closed, status=PaperPositionStatus.OPEN)) == ()
    assert close_audit_provenance(replace(closed, realized_pnl=Decimal("NaN"))) == ()
    encoded = close_audit_provenance(closed)
    assert read_proposal_close_audit(encoded * 2) is None


@pytest.mark.parametrize(
    "index,value", [(2, "BUY-ish"), (3, "0"), (4, 100.125), (8, "Infinity"), (9, "estimated")]
)
def test_close_reader_rejects_invalid_enum_numeric_and_exit_fields(index, value):
    (encoded,) = close_audit_provenance(_closed_position())
    payload = json.loads(encoded.removeprefix(CLOSE_PREFIX))
    payload[index] = value
    assert read_proposal_close_audit((CLOSE_PREFIX + json.dumps(payload),)) is None
