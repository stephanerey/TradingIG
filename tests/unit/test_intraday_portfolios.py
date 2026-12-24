"""Monetary paths, using synthetic M5 decisions and received quotes only."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.services.intraday_context import Bias
from trading_ig_assistant.services.intraday_engine import Context, IntradayEngine, Quote
from trading_ig_assistant.services.intraday_money import MoneyEvidence
from trading_ig_assistant.services.intraday_signal import Setup

FRANCE = "IX.D.CAC.IMF.IP"
GOLD = "CS.D.CFEGOLD.CEF.IP"
TECH = "IX.D.NASDAQ.IEN.IP"
BASE = datetime(2026, 12, 21, 9, 2, tzinfo=UTC)
MIN = timedelta(minutes=1)
SEC = timedelta(seconds=1)


def _proof(epic, now):
    # All account, margin, currency and commission terms here are fictional.
    return MoneyEvidence(
        epic=epic, underlying=epic, currency="EUR", received_at=now, contract_at=now,
        point_value=D(1), minimum_size=D("0.1"), size_step=D("0.1"), price_step=D("0.01"),
        min_distance=D(1), max_distance=D(50), fee_per_side=D("0.25"), slippage_points=D(1),
        budget_eur=D(10), margin_fraction=D("0.05"), account_at=now, day_equity_eur=D(10000),
        equity_eur=D(10000), available_eur=D(5000), day_net_eur=D(0), max_positions=1,
        occupied=(), occupied_notional_eur=D(0),
    )


def _mark(engine, epic, now, bid):
    engine.quote(Quote(epic, D(bid), D(bid) + 1, now, now))


def _entry(engine, epic, now, *, sign=1, bias=None, **changes):
    closed = (now - 2 * MIN).replace(second=0)
    proof = replace(_proof(epic, now), **changes)
    engine.context(Context(epic, now, evidence=proof, bias=bias))
    engine.tracks[epic].pending[5] = Setup(
        epic, closed, now - SEC, closed + 5 * MIN, sign, "trend_follow",
        D("99.5"), D("100.5"), D(2), D("4.003"),
    )
    _mark(engine, epic, now, 100)


def _last(engine, epic, lane="eurD"):
    return next(
        r for r in reversed(engine.records)
        if r["event"] == "candidate" and r["lane"] == lane and r["epic"] == epic
    )


def test_rejection_does_not_consume_a_place_while_technical_paths_keep_running():
    engine = IntradayEngine()
    _entry(engine, FRANCE, BASE, minimum_size=D(10))
    assert _last(engine, FRANCE)["money"]["state"] == "minimum"
    assert (FRANCE, "D") in engine.opened
    assert (FRANCE, "eurD") not in engine.opened
    _entry(engine, GOLD, BASE + SEC)
    assert (GOLD, "eurD") in engine.opened
    _entry(engine, TECH, BASE + 2 * SEC)
    assert _last(engine, TECH)["money"]["state"] == "capacity"
    assert (TECH, "eurD") not in engine.opened


@pytest.mark.parametrize("sign,hit", [(1, 112), (-1, 88)])
def test_money_target_and_pnl_are_specific_to_the_executable_side(sign, hit):
    engine = IntradayEngine()
    _entry(engine, FRANCE, BASE, sign=sign)
    booked = engine.opened[FRANCE, "eurD"]
    research = engine.opened[FRANCE, "D"]
    assert booked.entry == (101 if sign == 1 else 100)
    assert booked.target == (112 if sign == 1 else 89)
    assert booked.target != research.target and booked.stop != research.stop
    _mark(engine, FRANCE, BASE + 25 * MIN, hit)
    assert (FRANCE, "eurD") not in engine.opened
    assert (FRANCE, "D") in engine.opened
    assert engine.realized["eurD", BASE.date()] == booked.money.gain_eur
    assert engine.realized["eurGPT", BASE.date()] == booked.money.gain_eur
    assert engine.realized["eurB", BASE.date()] != booked.money.gain_eur
    _entry(engine, FRANCE, BASE + 30 * MIN)
    assert (FRANCE, "eurD") in engine.opened


def test_each_portfolio_owns_its_capacity_and_expired_advice_does_not_exit():
    engine = IntradayEngine()
    bias = Bias(FRANCE, -1, BASE - MIN, BASE, BASE + MIN, 30, ("test",),
                "Avis de test", "Sous condition", "QUALIFIED")
    _entry(engine, FRANCE, BASE, bias=bias)
    assert (FRANCE, "eurD") in engine.opened
    assert (FRANCE, "eurGPT") not in engine.opened
    _entry(engine, GOLD, BASE + SEC)
    assert (GOLD, "eurGPT") in engine.opened and (GOLD, "eurD") not in engine.opened
    _mark(engine, FRANCE, BASE + 2 * MIN, 106)
    assert (FRANCE, "eurD") in engine.opened and (FRANCE, "eurB") not in engine.opened
    _entry(engine, TECH, BASE + 5 * MIN)
    assert (TECH, "eurB") in engine.opened
    assert (TECH, "eurD") not in engine.opened and (TECH, "eurGPT") not in engine.opened


def test_floating_loss_and_then_realized_loss_count_once_toward_daily_stop():
    engine = IntradayEngine()
    _entry(engine, GOLD, BASE, max_positions=3)
    _mark(engine, GOLD, BASE + SEC, 98)
    loss = D("3.5") * engine.opened[GOLD, "eurD"].money.quantity
    _entry(engine, TECH, BASE + 2 * SEC, max_positions=3, day_net_eur=-300 + loss)
    assert _last(engine, TECH)["money"]["state"] == "daily"
    _mark(engine, GOLD, BASE + 3 * SEC, 94)
    realized = engine.realized["eurD", BASE.date()]
    assert realized < -loss
    _entry(engine, FRANCE, BASE + 4 * SEC, max_positions=3, day_net_eur=-300 - realized)
    assert _last(engine, FRANCE)["money"]["state"] == "daily"
    _entry(engine, TECH, BASE + 5 * MIN, max_positions=3, day_net_eur=-299 - realized)
    assert (TECH, "eurD") in engine.opened


def test_missing_quote_blocks_new_exposure_then_interruption_preserves_unknown_result():
    engine = IntradayEngine()
    _entry(engine, GOLD, BASE, max_positions=3)
    _entry(engine, TECH, BASE + 5 * MIN, max_positions=3)
    assert _last(engine, TECH)["money"]["state"] == "missing"
    engine.interrupt(GOLD, "Interruption de test")
    assert engine.opened[GOLD, "eurD"].missing
    engine.advance(BASE + 180 * MIN)
    assert (GOLD, "eurD") not in engine.opened
    _entry(engine, FRANCE, BASE + 185 * MIN)
    assert ("eurD", BASE.date()) in engine.unknown and (FRANCE, "eurD") not in engine.opened
    _entry(engine, FRANCE, BASE + timedelta(days=1))
    assert (FRANCE, "eurD") in engine.opened
