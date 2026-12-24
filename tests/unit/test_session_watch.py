"""France 40 fictif, horloge déterministe. Aucun compte ni accès externe."""

import socket
import sqlite3
from contextlib import closing
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import NamedTuple

import pytest

from trading_ig_assistant.adapters.ig_demo_probe import IGDemoExecutionProbeAdapter
from trading_ig_assistant.adapters.ig_manual_demo import IGManualDemoAdapter, IGManualLiveAdapter
from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.app.session_journal import SessionJournal
from trading_ig_assistant.services.intraday_money import MoneyEvidence
from trading_ig_assistant.services.manual_demo_execution import ManualDemoExecution
from trading_ig_assistant.services.session_ticket import ticket
from trading_ig_assistant.services.session_watch import Context, Quote, Thesis, Watch, advance

START = datetime(2026, 12, 21, 9, tzinfo=UTC)  # 10 h à Paris
EPIC = "TEST.FR40.CFD"


class Bar(NamedTuple):
    start: datetime
    ready: datetime
    minutes: int
    open: D
    high: D
    low: D
    close: D


def at(minutes, seconds=0):
    return START + timedelta(minutes=minutes, seconds=seconds)


def price(x, side="BUY"):
    return D(x) if side == "BUY" else 16630 - D(x)


def thesis(side="BUY", **values):
    low, high = sorted((price(8305, side), price(8315, side)))
    return replace(
        Thesis(
            "essai-1",
            EPIC,
            side,
            "BID" if side == "BUY" else "ASK",
            "zone-test",
            low,
            high,
            *(price(x, side) for x in (8315, 8320, 8298, 8290, 8380)),
            START,
            at(120),
            hold_minutes=180,
            expiry="DFB",
        ),
        **values,
    )


def candle(end, close, side="BUY", *, high=None, low=None):
    value = price(close, side)
    a, b = sorted((price(high or close, side), price(low or close, side)))
    return Bar(at(end - 5), at(end), 5, value, b, a, value)


def pair(now, entry=8319, side="BUY"):
    bid, ask = sorted((price(entry, side), price(D(entry) - 2, side)))
    return Quote(EPIC, bid, ask, now, "DFB")


def proof(now=START, **fields):
    e = MoneyEvidence(
        epic=EPIC,
        underlying="TEST.FR40",
        received_at=now,
        contract_at=now,
        currency="EUR",
        point_value=D(1),
        minimum_size=D("0.5"),
        size_step=D("0.5"),
        price_step=D("0.01"),
        min_distance=D(1),
        max_distance=D(500),
        fee_per_side=D(0),
        slippage_points=D(1),
        budget_eur=D(16),
        margin_fraction=D("0.05"),
        account_at=now,
        day_equity_eur=D(5000),
        equity_eur=D(5000),
        available_eur=D(4000),
        day_net_eur=D(0),
        max_positions=1,
        occupied=(),
        occupied_notional_eur=D(0),
    )
    return replace(e, **fields)


def confirmed(side="BUY", **fields):
    t = thesis(side, **fields)
    bars = [candle(5, 8316, side), candle(10, 8317, side)]
    return advance(Watch(t), at(10), bars=bars, basis=t.basis)


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_full_session_two_strict_closes_first_quote_and_single_spread(side):
    t = thesis(side)
    assert t.operator == (">" if side == "BUY" else "<")
    q = pair(START, 8312, side)
    w = advance(Watch(t), START, quote=q)
    p = ticket(w, START, quote=q, evidence=proof())
    assert w.context.action == "absent" and w.state == "watching"
    assert not p.confirmed and p.entry == price(8320, side)
    assert (p.quantity, p.loss_eur, p.gain_eur) == (D("0.5"), D("15.50"), D("29.50"))
    assert p.spread == 2 and p.stop_points == 30 and p.target_points == 60
    assert p.fees_eur == 0 and p.slippage_eur == D("0.5")
    assert p.margin_eur == p.quantity * p.entry * D("0.05")
    wick = candle(5, 8312, side, high=8318)
    w = advance(w, at(5), bars=[wick], basis=t.basis)
    assert w.count == 0
    one = candle(10, 8316, side)
    w = advance(w, at(10), bars=[one], basis=t.basis)
    assert w.count == 1
    w = advance(
        w, at(15), bars=[one, candle(15, 8317, side)], basis=t.basis, quote=pair(at(15), side=side)
    )
    assert w.state == "confirmed" and w.confirmed == at(15) and w.quote is None
    now = at(15, 1)
    w = advance(w, now, quote=pair(now, side=side))
    assert w.state == "alert" and w.alerted == now
    p = ticket(w, now, evidence=proof(now))
    assert p.confirmed and p.entry == price(8319, side)
    assert (p.quantity, p.loss_eur, p.gain_eur) == (D("0.5"), D("15"), D("30"))
    assert not ticket(w, at(16), evidence=proof(at(16))).priced
    assert advance(w, at(16), quote=pair(at(16), side=side)) == w
    out = advance(w, at(17), quote=pair(at(17), 8384, side))
    assert out.state == "closed" and out.exit_price == t.target
    assert advance(out, at(20), quote=pair(at(20), side=side)) == out
    with pytest.raises(FrozenInstanceError):
        t.trigger = D(9999)


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_first_price_outside_requires_new_confirmation_or_stops(side):
    w = confirmed(side)
    far = pair(at(10, 1), "8324.50", side)
    refused = advance(w, far.at, quote=far)
    assert refused.count == 0 and refused.state == "watching"
    assert refused.refused == far and "hors zone" in refused.reason
    assert advance(refused, at(11), quote=pair(at(11), side=side)) == refused
    renewed = advance(
        refused, at(25), basis=w.thesis.basis, bars=[candle(20, 8316, side), candle(25, 8317, side)]
    )
    assert renewed.confirmed == at(25)
    assert advance(renewed, at(25, 1), quote=pair(at(25, 1), side=side)).state == "alert"
    assert advance(confirmed(side, allow_return=False), far.at, quote=far).state == "missed"
    lost = advance(
        confirmed(side, allow_return=False),
        at(15),
        bars=[candle(15, 8312, side)],
        basis=w.thesis.basis,
    )
    assert lost.state == "missed"
    assert advance(w, far.at, quote=pair(far.at, 8382, side)).state == "missed"


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_close_invalidation_symmetry_and_expiry(side):
    t = thesis(side)
    w = advance(Watch(t), at(5), bars=[candle(5, 8298, side)], basis=t.basis)
    assert not w.terminal
    w = advance(w, at(10), bars=[candle(10, 8296, side)], basis=t.basis)
    assert w.state == "invalid" and w.thesis.side == side
    assert advance(w, at(15), quote=pair(at(15), side=side)) == w
    w = advance(confirmed(side), at(15), bars=[candle(15, 8296, side)], basis=t.basis)
    assert w.state == "invalid"
    assert advance(Watch(t), t.expires).state == "expired"
    due = advance(confirmed(side), at(15), quote=pair(at(15), side=side))
    assert due.state == "watching" and due.count == 0
    w = advance(confirmed(side), at(10, 1), quote=pair(at(10, 1), side=side))
    assert advance(w, at(121)).state == "alert"
    out = advance(w, at(190, 1), quote=pair(at(190, 1), side=side))
    assert out.exit_price == price(8317, side) and out.state == "closed"


def test_context_precedes_price_and_does_not_rearm_on_expiry():
    w = confirmed()
    q = pair(at(10, 1))
    fact = Context("suspend", "Fait contraire publié", "test-bce", at(11), at(10))
    blocked = advance(w, q.at, quote=q, context=fact)
    assert blocked.state == "suspended" and blocked.terminal and not blocked.count
    assert blocked.context.source == "test-bce" and blocked.context.until == at(11)
    assert advance(blocked, at(12), context=Context(), quote=pair(at(12))) == blocked
    assert advance(w, at(12), context=fact, quote=pair(at(12))).context.action == "expired"
    for ctx in (None, Context("neutral"), replace(fact, source=""), replace(fact, received=at(13))):
        assert advance(w, q.at, context=ctx, quote=q).state == "alert"
    stronger = replace(fact, action="strengthen", until=at(60))
    w = advance(w, q.at, quote=q, context=stronger)
    assert w.state == "watching" and w.required == 3 and not w.count
    assert advance(w, at(25), bars=[candle(20, 8316), candle(25, 8317)]).count == 2


def test_identical_early_late_future_partial_and_missing_bars():
    w = Watch(thesis(created=at(6), origin="GPT"))
    bars = [candle(5, 8317), candle(10, 8317)]
    assert advance(w, at(10), bars=bars) == w
    first = candle(15, 8316)
    assert advance(w, at(14), bars=[first]) == w
    assert advance(w, at(15), bars=[first._replace(ready=at(14))]) == w
    assert advance(w, at(15), bars=[first], basis="ASK") == w
    w = advance(w, at(15), bars=[first, first])
    assert w.count == 1
    assert not advance(w, at(20), bars=[candle(20, 8315)]).count
    gap = advance(w, at(25), bars=[candle(25, 8317)])
    assert gap.interrupted and gap.count == 1 and not gap.confirmed
    assert advance(w, at(21)).interrupted
    late = advance(Watch(thesis()), at(20), bars=[candle(5, 8316), candle(10, 8317)])
    assert not late.confirmed and late.state == "watching"


def test_quote_must_be_fresh_on_both_clocks_including_expiry_and_exact_contract():
    w = confirmed()
    q = pair(at(11))
    for bad in (
        replace(q, epic="OTHER"),
        replace(q, expiry="MAR-27"),
        replace(q, observed=at(10)),
        replace(q, at=at(10, 1)),
        replace(q, observed=at(11, 1)),
        replace(q, at=at(12)),
        replace(q, bid=q.ask),
        replace(q, ask=D("NaN")),
    ):
        assert advance(w, at(11), quote=bad) == w
    assert advance(w, at(11), quote=q).state == "alert"


def test_retest_rebound_and_technical_invalidation():
    w = confirmed(kind="retest", retest=True)
    assert w.state == "retest"
    assert advance(w, at(15), bars=[candle(15, 8316)]).state == "retest"
    assert advance(w, at(15), bars=[candle(15, 8316, low=8313)]).state == "confirmed"
    w = Watch(thesis(kind="rebound", required=1))
    assert not advance(w, at(5), bars=[candle(5, 8316)]).count
    assert advance(w, at(5), bars=[candle(5, 8316, low=8312)]).state == "confirmed"
    assert advance(w, at(5), bars=[candle(5, 8316, high=8381)]).state == "missed"


def test_incomplete_fields_are_identified_by_source_and_never_treated_as_zero():
    w = Watch(thesis())
    p = ticket(w, START)
    assert p.spread is None and p.stop_points == 30 and p.target_points == 60
    for field in (
        "paire Vente/Achat",
        "pas de quantité",
        "distance minimale",
        "distance maximale",
        "commission",
        "budget de risque",
        "horodatage du contrat",
        "marge",
        "expositions",
    ):
        assert any(field in source and " · " in source for source in p.missing)
    assert p.quantity is p.fees_eur is p.loss_eur is p.gain_eur is p.margin_eur is None
    q = pair(START, 8312)
    for problem in (
        {"epic": "OTHER"},
        {"received_at": at(-1)},
        {"size_step": None},
        {"fee_per_side": None},
        {"currency": ""},
        {"occupied": (EPIC,)},
        {"occupied": None},
        {"max_positions": None},
        {"broker_refused": True},
        {"day_net_eur": D(-151)},
        {"budget_eur": D(9)},
        {"min_distance": D(35)},
        {"available_eur": D(100)},
        {"margin_fraction": D("1.2")},
        {"currency": "USD"},
        {"point_value": D("NaN")},
        {"contract_at": at(1)},
    ):
        assert not ticket(w, START, quote=q, evidence=proof(**problem)).priced, problem
    stop = Watch(thesis(stop=D("8289.999")))
    assert not ticket(stop, START, quote=q, evidence=proof()).priced


def test_size_floored_commission_once_per_side_and_no_extra_spread_in_profit_or_loss():
    w = Watch(thesis())
    q = pair(START, 8312)
    e = proof(budget_eur=D("48"), fee_per_side=D(1), extra_spread_reserve=True)
    p = ticket(w, START, quote=q, evidence=e)
    assert p.quantity == 1 and p.fees_eur == 2 and p.slippage_eur == 1
    assert p.loss_eur == 33 and p.gain_eur == 57


@pytest.mark.parametrize("complete", [True, False])
def test_journal_restarts_no_backfill_no_alert_twice_and_no_revised_budget(tmp_path, complete):
    path = tmp_path / "seance.sqlite3"
    j = SessionJournal(path)
    w = confirmed()
    assert not j.save(w, at(10))
    with pytest.raises(ValueError, match="figée"):
        j.save(Watch(thesis(cap=D(8321))), at(10))
    now = at(12)
    restored = SessionJournal(path).restore(now)[EPIC]
    assert restored.interrupted == now and restored.state == "watching" and not restored.count
    assert (
        advance(restored, now, bars=[candle(5, 8316), candle(10, 8317)], quote=pair(now))
        == restored
    )
    recent = advance(restored, at(25), bars=[candle(20, 8316), candle(25, 8317)])
    now = at(25, 1)
    w = advance(recent, now, quote=pair(now))
    p = ticket(w, now, evidence=proof(now) if complete else None)
    assert p.priced is complete
    assert j.save(w, now, p)
    assert not j.save(w, now, ticket(w, now, evidence=proof(now)))
    assert j.frozen_ticket(w) == p
    closed = SessionJournal(path).restore(at(26))[EPIC]
    assert closed.terminal and closed.exit_price is None and closed.interrupted == at(26)
    assert j.frozen_ticket(closed) == p
    assert SessionJournal(path).restore(at(27))[EPIC] == closed
    with pytest.raises(ValueError, match="Réactivation"):
        j.save(w, at(27))
    assert j.has_version(EPIC, w.thesis.version)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM session_alerts").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM session_versions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM session_events").fetchone()[0] == 4


def test_short_session_strict_time_and_validation():
    t = thesis(expires=at(11))
    w = confirmed(expires=t.expires)
    assert w.entry_until == t.expires
    assert advance(w, at(11), quote=pair(at(11))).state == "expired"
    for kwargs in (
        {"expires": at(0)},
        {"created": START.replace(tzinfo=None)},
        {"trigger": D("NaN")},
        {"side": "LONG"},
        {"required": 0},
        {"basis": "MID"},
        {"target": D(8319)},
        {"invalidation": D(8280)},
        {"hold_minutes": 0},
        {"minutes": False},
    ):
        with pytest.raises(ValueError):
            thesis(**kwargs)


def test_local_alert_stop_and_recovery_cannot_send_or_register_orders(tmp_path, monkeypatch):
    attempts = []

    def forbidden(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("Transmission interdite")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(ManualDemoExecution, "submit", forbidden)
    for cls in (IGManualDemoAdapter, IGManualLiveAdapter):
        monkeypatch.setattr(cls, "open_position", forbidden)
        monkeypatch.setattr(cls, "create_working_order", forbidden)
        monkeypatch.setattr(cls, "close_position", forbidden)
    for cls in (IGRestAdapter, IGDemoExecutionProbeAdapter):
        monkeypatch.setattr(cls, "create_otc_position", forbidden)
        monkeypatch.setattr(cls, "create_working_order", forbidden)
        monkeypatch.setattr(cls, "close_position", forbidden)
    journal = SessionJournal(tmp_path / "test.sqlite3")
    now = at(10, 1)
    w = advance(confirmed(), now, quote=pair(now))
    assert journal.save(w, now, ticket(w, now, evidence=proof(now)))
    stopped = advance(w, at(11), quote=pair(at(11), 8289))
    assert stopped.exit_price == 8287 and stopped.terminal
    assert not journal.save(stopped, at(11))
    assert journal.restore(at(12))[EPIC] == stopped
    assert not attempts


def test_refusal_and_suspension_are_auditable_and_cannot_rearm_on_restart(tmp_path):
    journal = SessionJournal(tmp_path / "test.sqlite3")
    far = pair(at(10, 1), "8324.50")
    w = advance(confirmed(), far.at, quote=far)
    assert not journal.save(w, far.at)
    context = Context("suspend", "Fait majeur", "Publication-test", at(15), at(11))
    w = advance(w, at(11), context=context)
    assert not journal.save(w, at(11))
    restored = journal.restore(at(20))[EPIC]
    assert restored.terminal and restored.context == context and restored.refused == far
    with closing(sqlite3.connect(journal.path)) as db:
        reasons = db.execute("SELECT reason FROM session_events ORDER BY id").fetchall()
    assert "hors zone" in reasons[0][0] and "Fait majeur" in reasons[1][0]
