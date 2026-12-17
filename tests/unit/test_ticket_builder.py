from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.adapter_contracts import (
    AccountRef,
    ExecutionStatus,
    OrderDirection,
)
from trading_ig_assistant.domain.positions import PaperExitReason, PaperFillAssumptions, PaperQuote
from trading_ig_assistant.domain.risk import AccountRiskState, PortfolioRiskSnapshot
from trading_ig_assistant.services.order_execution_coordinator import PaperOrderExecutionCoordinator
from trading_ig_assistant.services.paper_broker import PaperBroker
from trading_ig_assistant.services.risk_engine import RiskEngine
from trading_ig_assistant.services.ticket_builder import TicketBuilder, TicketValidationError

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
ACCOUNT = AccountRef("paper", "paper", "PAPER-A")
QUOTE = PaperQuote("WTI-PAPER", NOW, Decimal("100"), Decimal("101"), "EUR")
ASSUMPTIONS = PaperFillAssumptions(Decimal("1"), Decimal("0.5"), "fixture-v1")


def test_ticket_contains_net_estimates_and_simulation_warning() -> None:
    ticket = TicketBuilder().build(
        intent_id="INTENT-1",
        account=ACCOUNT,
        quote=QUOTE,
        underlying_id="WTI",
        direction=OrderDirection.BUY,
        quantity=Decimal("2"),
        stop=Decimal("96.5"),
        target=Decimal("111.5"),
        knockout=Decimal("90"),
        expires_at_utc=NOW + timedelta(hours=1),
        assumptions=ASSUMPTIONS,
        scanner_ranking=Decimal("80"),
        scanner_commentary="ranking, not a probability",
    )

    assert ticket.entry_price == Decimal("101.5")
    assert ticket.spread_cost == Decimal("2")
    assert ticket.fee_estimate == Decimal("4")
    assert ticket.slippage_estimate == Decimal("2.0")
    assert ticket.estimated_loss == Decimal("15.0")
    assert ticket.estimated_gain == Decimal("15.0")
    assert "PAPER_SIMULATION_ONLY" in ticket.warnings


def test_ticket_rejects_levels_that_contradict_direction() -> None:
    with pytest.raises(TicketValidationError, match="contradict"):
        TicketBuilder().build(
            intent_id="BAD",
            account=ACCOUNT,
            quote=QUOTE,
            underlying_id="WTI",
            direction=OrderDirection.BUY,
            quantity=Decimal("1"),
            stop=Decimal("105"),
            target=Decimal("110"),
            knockout=Decimal("90"),
            expires_at_utc=NOW + timedelta(hours=1),
            assumptions=ASSUMPTIONS,
        )


def test_ticket_builder_rejects_ig_account_scope() -> None:
    with pytest.raises(TicketValidationError, match="paper"):
        TicketBuilder().build(
            intent_id="LIVE",
            account=AccountRef("ig", "live", "LIVE-A"),
            quote=QUOTE,
            underlying_id="WTI",
            direction=OrderDirection.BUY,
            quantity=Decimal("1"),
            stop=Decimal("95"),
            target=None,
            knockout=None,
            expires_at_utc=NOW + timedelta(hours=1),
            assumptions=ASSUMPTIONS,
        )


def test_ticket_maps_to_risk_request_with_all_costs() -> None:
    ticket = TicketBuilder().build(
        intent_id="RISK",
        account=ACCOUNT,
        quote=QUOTE,
        underlying_id="WTI",
        direction=OrderDirection.SELL,
        quantity=Decimal("1"),
        stop=Decimal("105"),
        target=Decimal("90"),
        knockout=Decimal("110"),
        expires_at_utc=NOW + timedelta(hours=1),
        assumptions=ASSUMPTIONS,
    )

    request = TicketBuilder.risk_request(ticket, maximum_ko_loss=Decimal("12"))

    assert request.estimated_stop_loss == Decimal("5.5")
    assert request.anticipated_costs == Decimal("2")
    assert request.scenario_slippage == Decimal("0.5")
    assert ticket.estimated_loss == (
        request.estimated_stop_loss + request.anticipated_costs + request.scenario_slippage
    )
    assert request.maximum_ko_loss == Decimal("12")


@pytest.mark.parametrize("direction,stop,target,closing_bid,closing_ask,exit_reason,net", [
    (OrderDirection.BUY, "98", "105", "98", "99", PaperExitReason.STOP, "-3.20"),
    (OrderDirection.BUY, "98", "105", "105", "106", PaperExitReason.TARGET, "3.80"),
    (OrderDirection.SELL, "103", "96", "102", "103", PaperExitReason.STOP, "-3.20"),
    (OrderDirection.SELL, "103", "96", "95", "96", PaperExitReason.TARGET, "3.80"),
])
def test_paper_ticket_and_reservation_match_broker_fill(
    direction: OrderDirection,
    stop: str,
    target: str,
    closing_bid: str,
    closing_ask: str,
    exit_reason: PaperExitReason,
    net: str,
) -> None:
    assumptions = PaperFillAssumptions(Decimal("0"), Decimal("0.10"), "fixture-v1")
    ticket = TicketBuilder().build(
        intent_id="FILL",
        account=ACCOUNT,
        quote=QUOTE,
        underlying_id="WTI",
        direction=direction,
        quantity=Decimal("1"),
        stop=Decimal(stop),
        target=Decimal(target),
        knockout=None,
        expires_at_utc=NOW + timedelta(minutes=5),
        assumptions=assumptions,
    )
    # The 1% risk boundary is exactly the expected simulated stop loss.
    snapshot = PortfolioRiskSnapshot("EUR", (
        AccountRiskState(ACCOUNT, "EUR", Decimal("320"), Decimal("320"), Decimal("0"),
                         confirmed=True),
    ))
    broker = PaperBroker((ACCOUNT,), assumptions)
    engine = RiskEngine()
    coordinator = PaperOrderExecutionCoordinator(engine, broker)
    broker.publish_quote(QUOTE)

    outcome = coordinator.execute(
        ticket.intent, TicketBuilder.risk_request(ticket, maximum_ko_loss=None), snapshot,
    )

    assert outcome.execution_result.status is ExecutionStatus.CONFIRMED
    assert outcome.risk_decision.budget_reference == Decimal("3.20")
    assert ticket.estimated_loss == Decimal("3.20")
    assert outcome.risk_decision.estimated_loss_reference == ticket.estimated_loss
    assert ticket.estimated_gain == Decimal("3.80")
    assert len(engine.reservations()) == 1

    exits = coordinator.process_quote(PaperQuote(
        QUOTE.product_id, NOW + timedelta(seconds=1), Decimal(closing_bid), Decimal(closing_ask),
        QUOTE.currency,
    ))

    assert exits[0].status is ExecutionStatus.CONFIRMED
    closed = broker.positions(ACCOUNT)[0]
    assert closed.entry_price == ticket.entry_price
    assert closed.exit_reason is exit_reason
    assert closed.realized_pnl == Decimal(net)
    assert engine.reservations() == ()
