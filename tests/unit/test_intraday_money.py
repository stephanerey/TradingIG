"""Fictitious, deterministic intraday risk evidence. Never use a broker or network."""
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from trading_ig_assistant.app.projections.account_projection import build_account_header_projection
from trading_ig_assistant.app.projections.intraday_money import money_evidence
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences
from trading_ig_assistant.services.intraday_money import (
    MoneyEvidence,
    assess_money,
    close_money,
)

NOW = datetime(2026, 12, 18, 14, 19, tzinfo=UTC)
EPIC = "TEST.CFD"


def sample(epic=EPIC, now=NOW):
    return MoneyEvidence(
        epic=epic, underlying=epic, received_at=now, contract_at=now,
        currency="EUR", point_value=D(1), minimum_size=D("0.1"), size_step=D("0.1"),
        price_step=D("0.01"), min_distance=D("0.1"), max_distance=D(1000),
        fee_per_side=D("0.25"), slippage_points=D(1), budget_eur=D(10),
        margin_fraction=D("0.05"), account_at=now, day_equity_eur=D(10000),
        equity_eur=D(10000), available_eur=D(5000), day_net_eur=D(0), max_positions=3,
        occupied=(), occupied_notional_eur=D(0),
    )


def evaluate(proof, *, opened=(), day=D(0), epic=EPIC, side=1, **overrides):
    args = dict(
        epic=epic, side=side, entry=D(100), stop=D(100 - 5 * side),
        target=D(100 + 10 * side), spread=D(1), now=NOW, evidence=proof,
        opened=opened, realized_eur=day, floating_eur=D(0),
    )
    return assess_money(**(args | overrides))


@pytest.mark.parametrize("side", (-1, 1))
def test_spread_already_in_entry_and_exit_no_second_deduction(side):
    proof = sample()
    t = evaluate(proof, side=side)
    assert t.accepted and t.quantity == D("1.5")
    assert t.loss_eur == D("8.25") and t.gain_eur == D("14.25")
    assert t.margin_eur == D("7.5") and t.notional_eur == 150
    assert t.spread_eur == D("1.50") and t.cost_eur == D("0.75")
    assert t.reserved_eur == D("9.75") and t.extra_reserve_eur == D("1.5")
    assert close_money(t, D(10), proof, NOW) == t.gain_eur
    assert close_money(t, D(-5), proof, NOW) == -t.loss_eur
    assert close_money(t, D(-8), proof, NOW) == D("-12.75")
    assert close_money(t, D(-8), proof, NOW - timedelta(seconds=1)) is None
    other = evaluate(replace(proof, extra_spread_reserve=True), side=side)
    assert other.quantity == D("1.3") and other.reserved_eur == D("9.75")
    assert other.loss_eur == D("7.15")
    with pytest.raises(FrozenInstanceError):
        t.quantity = D(5)


def test_ceiling_never_raises_an_allocation_and_step_is_anchored_to_minimum():
    proof = replace(sample(), minimum_size=D("0.2"), size_step=D("0.3"))
    t = evaluate(proof)
    assert t.budget_eur == D(10) and t.quantity == D("1.4")
    assert evaluate(replace(proof, maximum_size=D("0.9"))).quantity == D("0.8")
    capped = evaluate(replace(proof, budget_eur=D(1000)))
    assert capped.budget_eur == 50 and capped.reserved_eur <= 50
    assert evaluate(replace(proof, minimum_size=D(2))).state == "minimum"
    assert evaluate(replace(proof, broker_refused=True)).state == "broker_refused"
    assert evaluate(replace(proof, size_step=None)).state == "missing"
    assert not evaluate(None).accepted


@pytest.mark.parametrize("change", (
    {"account_at": NOW - timedelta(seconds=31)}, {"received_at": NOW + timedelta(seconds=1)},
    {"size_step": D("NaN")}, {"occupied": None}, {"day_net_eur": None}, {"epic": "OTHER"},
    {"contract_at": NOW + timedelta(seconds=1)}, {"min_distance": None},
    {"fee_per_side": None}, {"margin_fraction": None}, {"point_value": None},
    {"budget_eur": None}, {"available_eur": None}, {"max_positions": None},
))
def test_missing_or_unusable_evidence_is_not_a_broker_refusal(change):
    ticket = evaluate(replace(sample(), **change))
    assert ticket.state == "missing" and ticket.reason
    assert not ticket.accepted and ticket.quantity is None


def test_minimum_and_maximum_distances_and_costs():
    assert evaluate(replace(sample(), min_distance=D("5.1"))).state == "levels"
    assert evaluate(replace(sample(), max_distance=D(9))).state == "levels"
    assert evaluate(replace(sample(), max_distance=D(10), max_unit="PERCENTAGE")).state == "levels"
    assert evaluate(replace(sample(), fee_per_side=D(6))).state == "cost"
    assert evaluate(sample(), spread=D(6)).state == "levels"
    assert evaluate(sample(), side=0).state == "levels"


def test_whole_path_pending_occupied_same_underlying_nominal_margin_and_daily_budget():
    t = evaluate(sample("A"), epic="A")
    assert t.accepted
    assert evaluate(sample("A"), epic="A", opened=(t,)).state == "occupied"
    assert evaluate(replace(sample(), underlying="A"), opened=(t,)).state == "occupied"
    assert evaluate(replace(sample(), occupied=(EPIC,))).state == "occupied"
    cap = replace(sample(), occupied=("B",), max_positions=2)
    assert evaluate(cap, opened=(t,)).state == "capacity"
    assert evaluate(cap).accepted
    rejected = evaluate(replace(sample(), minimum_size=D(9)))
    assert evaluate(cap, opened=(rejected,)).accepted
    assert evaluate(replace(sample(), max_notional_eur=D(299)), opened=(t,)).state == "capacity"
    assert evaluate(replace(sample(), day_net_eur=D(-200)), day=D(-100)).state == "daily"
    assert evaluate(replace(sample(), day_net_eur=D(-200)), day=D(-99)).accepted
    tight = replace(sample(), available_eur=D(1000), margin_fraction=D(1))
    expensive = dict(entry=D(665), stop=D(660), target=D(675))
    assert evaluate(tight, **expensive).accepted
    assert evaluate(tight, opened=(t,), **expensive).state == "margin"
    assert evaluate(sample(), opened=(t,), floating_eur=None).state == "missing"
    assert evaluate(sample(), opened=(t,), day=D(-291), floating_eur=D(-9)).state == "daily"


@pytest.mark.parametrize("side", (1, -1))
def test_distances_truncate_toward_entry_on_the_money_lane_only(side):
    t = evaluate(sample(), side=side, stop=D(100) - side * D("4.999"),
                 target=D(100) + side * D("9.013"))
    assert t.accepted and t.stop == D(100) - side * D("4.99")
    assert t.target == D(100) + side * D("9.01")
    assert t.loss_eur == -close_money(t, D("-4.99"), None, NOW)


def test_fx_is_contract_specific_timed_and_repriced_at_exit():
    proof = replace(
        sample(), currency="USD", fx_bid=D("1.05"), fx_offer=D("1.06"),
        fx_fee_rate=D("0.008"), fx_observed_at=NOW, fx_received_at=NOW,
    )
    t = evaluate(proof)
    assert t.accepted and t.quantity == D("1.6")
    assert t.loss_eur == D("8.448")
    assert evaluate(replace(proof, fx_received_at=NOW + timedelta(seconds=1))).state == "missing"
    assert evaluate(replace(proof, fx_observed_at=NOW - timedelta(seconds=31))).state == "missing"
    end = NOW + timedelta(minutes=45)
    assert close_money(t, D(10), proof, end) is None
    assert close_money(t, D(10), None, end) is None
    live = replace(proof, received_at=end, fx_received_at=end, fx_observed_at=end,
                   fx_bid=D("1.23"), fx_offer=D("1.24"))
    assert close_money(t, D(10), live, end) == D("12.8") - t.cost_eur
    assert close_money(t, D(10), replace(live, epic="X"), end) is None


def test_read_projection_has_no_transmission_and_never_promotes_a_lot_to_a_step():
    account = Account("fictif", "local", "CFD", "EUR", balance=10000, available=6000,
                      profit_loss=-50)
    connection = SimpleNamespace(
        current_account_id="fictif", accounts=[account], environment="demo"
    )
    header = build_account_header_projection(
        generation_id=12, account=account, environment="demo", execution_mode="local",
        open_positions_count=0, rest_status="connected", stream_status="live",
        ai_status="disabled", generated_at_utc=NOW,
    )
    contract = SimpleNamespace(
        epic=EPIC, unit="CONTRACTS", currency="USD", point_value=D(1), minimum_size=D("0.1"),
        max_size=None, size_step=None, lot_size=D(1), decimal_places=2,
    )
    status = SimpleNamespace(source="ig-rest-market-details", received_at_utc=NOW)
    row = SimpleNamespace(epic=EPIC, exact_identity=True, cfd_terms=contract,
                          status_provenance=status)
    catalogue = SimpleNamespace(generation_id=12, rows=(row,), generated_at_utc=NOW)
    fx = SimpleNamespace(bid=D("1.05"), offer=D("1.06"), observed_at_utc=NOW, received_at_utc=NOW)
    runtime = SimpleNamespace(
        generation_id=12, active_ig_connection=connection,
        read_account_header=lambda: header, read_catalogue=lambda: catalogue,
        read_cfd_fx_quote=lambda *_: fx,
    )
    proof = money_evidence(runtime, EPIC, NOW, preferences=AccountTradingPreferences(),
                           fee_per_side=D(0))
    assert proof.contract_at == NOW
    assert proof.fx_bid == D("1.05") and proof.minimum_size == D("0.1")
    assert proof.max_positions == 1 and proof.equity_eur == 9950
    assert proof.size_step is None and proof.occupied is None
    assert not evaluate(proof).accepted and "pas de quantité" in evaluate(proof).reason
    assert "fictif" not in repr(proof)
    connection.environment = "live"
    assert money_evidence(runtime, EPIC, NOW).minimum_size is None
    connection.environment = "demo"
    runtime.generation_id = 13
    assert money_evidence(runtime, EPIC, NOW).minimum_size is None
