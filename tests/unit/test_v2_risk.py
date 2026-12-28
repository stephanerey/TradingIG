"""Recette synthétique DÉMO / simulation. Aucun accès à un compte ou transport."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from threading import Barrier

import pytest

from trading_ig_assistant.domain.risk import RiskLimits
from trading_ig_assistant.v2.capital import PARIS, periods
from trading_ig_assistant.v2.risk import (
    Account,
    Capital,
    ExitPolicy,
    Exposure,
    Profile,
    RiskBook,
    Terms,
    budget,
    manage_position,
    ticket,
)

NOW = datetime(2026, 12, 22, 10, 15, 1, tzinfo=PARIS)
H = D("0.5")
CFD = Terms(
    "TEST.FR", D(1), D(1), H, H, D(".01"), D(4), D(4), D(50), D(1), D(0), D(0), D(0), D(0), D(0)
)
FIXED = replace(CFD, size_step=None, fixed_minimum=H, fixed_profile=Profile().version)
A = Account("fictif", "DEMO", "EUR", *(D(3200) for _ in range(5)))
BUY = ("BUY", D("8317.50"), D(8319), D(8290), D(8380), D(8320))
SELL = ("SELL", D(8319), D("8320.50"), D(8348), D(8258), D(8318))
KW = {"underlying": "FR", "at": NOW}


def _account(value: int) -> Account:
    return Account("fictif", "DEMO", "EUR", *(D(value) for _ in range(5)))


def _reserve(book, key, a=A, market="FR", at=NOW, native=False):
    args = (a, CFD, *BUY)
    kw = dict(underlying=market, at=at)
    t = book.reserve(key, key, *args, **kw, native=native)
    assert t.ok, t.reasons
    assert book.recheck(key, *args, **kw).ok
    assert not book.recheck(key, *args, **kw).ok
    return t


@pytest.mark.parametrize("direction", [BUY, SELL])
@pytest.mark.parametrize("env", ["DEMO", "SIMULATION"])
def test_acceptance_even_at_exact_ratio(direction, env):
    t = ticket(replace(A, environment=env), CFD, *direction)
    assert t.ok and (t.entry, t.max_entry) == (8319, 8319)
    assert (t.size, t.budget, t.minimum_risk, t.margin) == (H, 16, 15, 25)
    assert (t.gross, t.net, t.risk, t.ratio) == (D("31.25"), 30, 15, 2)
    assert (t.spread, t.spread_cost, t.slippage_cost) == (D("1.5"), D(".75"), H)
    assert (t.cost, t.stop_cost, t.cost_fraction) == (D("1.25"), D("1.25"), D(".04"))
    assert round(t.break_even * 100, 2) == D("33.33")
    assert t.adverse_risk == D("15.5")


@pytest.mark.parametrize("direction", [BUY, SELL])
def test_verified_minimum_is_a_single_size_even_with_spare_capacity(direction):
    a = _account(10000)
    assert ticket(a, CFD, *direction).size > H
    expected = ticket(a, CFD, *direction, size=H)
    assert expected.ok and expected.max_entry == 8319
    assert FIXED.checked(direction[0], a, NOW).size_step is None
    assert ticket(a, FIXED, *direction) == ticket(a, FIXED, *direction, size=H) == expected
    for q in (D(".49"), D(".5000001"), 1):
        refused = ticket(a, FIXED, *direction, size=q)
        assert not refused.ok and "minimum uniquement" in refused.reasons[0]


@pytest.mark.parametrize(
    "change",
    [
        {"size_step": None},
        {"size_step": None, "fixed_minimum": True},
        {"size_step": None, "fixed_minimum": "yes"},
        {"fixed_minimum": H},
        {"size_step": 0, "fixed_minimum": H},
    ],
)
def test_no_implicit_or_contradictory_minimum_authority(change):
    terms = replace(CFD, fixed_profile=Profile().version, **change)
    assert not ticket(A, terms, *BUY).ok
    assert not ticket(A, terms, *BUY, size=H).ok


@pytest.mark.parametrize(
    "account,change",
    [
        (replace(A, available=D("24.99")), {}),
        (_account(2999), {}),
        (A, {"max_size": D(".49")}),
        (A, {"min_commission_open": D("1.01")}),
        (A, {"valid_until": NOW}),
        (A, {"min_size": 0}),
        (A, {"commission_open": None}),
        (replace(A, week_start=None), {}),
        (replace(A, environment="LIVE"), {}),
    ],
)
def test_single_size_retains_the_normal_risk_and_price_checks(account, change):
    regular = replace(CFD, **change)
    fixed = replace(
        regular, size_step=None, fixed_minimum=regular.min_size, fixed_profile=Profile().version
    )
    expected = ticket(account, regular, *BUY, size=H, at=NOW)
    assert not expected.ok
    assert ticket(account, fixed, *BUY, at=NOW) == expected
    assert ticket(account, fixed, *BUY, size=H, at=NOW) == expected


@pytest.mark.parametrize("direction", [BUY, SELL])
def test_minimum_only_reservation_and_claim(direction):
    a = _account(10000)
    with closing(RiskBook(":memory:")) as book:
        args = (a, FIXED, *direction)
        assert not book.reserve("larger", "other", *args, size=1, **KW).ok
        assert not book.commitments(a)
        quoted = book.quote(*args, **KW)
        assert quoted.ok and quoted.size == H
        assert book.reserve("fixed", "idea", *args, **KW) == quoted
        assert book.recheck("fixed", *args, **KW) == quoted
        assert not book.recheck("fixed", *args, **KW).ok


@pytest.mark.parametrize("terms,size", [(CFD, H), (None, D(1))])
def test_changed_rule_or_quantity_prevents_minimum_only_claim(terms, size):
    with closing(RiskBook(":memory:")) as book:
        assert book.reserve("fixed", "idea", A, FIXED, *BUY, **KW).ok
        assert not book.recheck("fixed", A, terms or FIXED, *BUY, size=size, **KW).ok
        assert not book.commitments(A)


@pytest.mark.parametrize(
    "ask,ok", [("8318.99", True), ("8319", True), ("8319.01", False), ("8320", False)]
)
def test_no_favourable_rounding(ask, ok):
    t = ticket(A, CFD, "BUY", D(ask) - D("1.5"), D(ask), 8290, 8380, 8320)
    assert t.ok == ok and t.max_entry == 8319
    if not ok:
        assert len(t.reasons) == 1 and "ASK maximal admissible 8319" in t.reasons[0]
    if ask == "8319.01":
        assert round(t.ratio, 2) == 2 and "29.995/15.005" in t.reasons[0]
    if ask == "8320":
        assert (t.net, t.risk) == (D("29.50"), D("15.50"))


@pytest.mark.parametrize("cost", ["9.99", "10.00", "10.01"])
def test_isolated_cost(cost):
    t = ticket(
        _account(10000), replace(CFD, slippage=D(cost)), "BUY", 100, 100, 70, 200, 120, size=1
    )
    assert t.ok == (D(cost) <= 10) and t.cost == D(cost) and t.ratio > 2
    if t.ok:
        assert t.max_entry >= 100
    else:
        assert len(t.reasons) == 1 and "Frais excessifs" in t.reasons[0]


def test_broker_geometry_minimum_size_and_asymmetric_charges():
    small = ticket(_account(400), CFD, *BUY)
    assert not small.ok and small.minimum_risk == 15 and small.budget == 2 and small.size == 0
    impossible = ticket(
        A, replace(CFD, price_step=D(".001")), "SELL", 8262, 8263, 8267, D("8260.455"), 8260
    )
    assert not impossible.ok and "6.545" in impossible.reasons[0]
    assert not ticket(A, CFD, "SELL", D("8262.50"), 8264, 8290, 8180, D("8267.60")).ok
    assert not ticket(A, CFD, *BUY, size=D(".25")).ok
    assert not ticket(replace(A, available=24), CFD, *BUY).ok
    assert not ticket(A, replace(CFD, min_commission_open=D("1.01")), *BUY).ok
    terms = replace(
        CFD,
        min_commission_open=1,
        commission_close=2,
        target_extra=1,
        stop_extra=3,
        stop_slippage=2,
        financing_events=(
            (NOW, 1),
            (NOW + timedelta(minutes=30), 1),
            (NOW + timedelta(days=1), 10),
        ),
        holding_until=NOW + timedelta(hours=1),
    )
    t = ticket(_account(10000), terms, "BUY", 100, 101, 80, 200, 110, size=H, at=NOW)
    assert (t.financing, t.commission_open, t.commission_close) == (H, 1, 1)
    assert (t.cost, t.stop_cost) == (4, D("5.5"))
    assert not ticket(A, terms, *BUY).ok


@pytest.mark.parametrize(
    "bad_terms",
    [
        dict(fx=None),
        dict(fx=D("Inf")),
        dict(fx=D("NaN")),
        dict(fx=0),
        dict(other=-1),
        dict(level_basis="MID"),
        dict(commission_open=None),
        dict(financing=None),
        dict(product="BARRIER"),
        dict(product="OPTION"),
        dict(market_open=False),
        dict(fresh=False),
        dict(valid_until=NOW),
        dict(price_step=D(".4")),
        dict(account_currency="USD"),
        dict(size_step=0),
        dict(min_limit=-1),
        dict(other=0.1),
    ],
)
def test_unattested_terms_veto(bad_terms):
    assert not ticket(A, replace(CFD, **bad_terms), *BUY, at=NOW).ok


@pytest.mark.parametrize(
    "change",
    [
        dict(day_start=None),
        dict(week_start=None),
        dict(peak=None),
        dict(equity=0),
        dict(equity=D("NaN")),
        dict(available=None),
        dict(reserved_risk=None),
        dict(open_risk=-1),
        dict(confirmed=False),
        dict(reconciled=False),
        dict(environment="LIVE"),
        dict(existing_limits=RiskLimits(max_open_global=0)),
        dict(existing_limits=RiskLimits(per_trade_fraction=D(".004"))),
        dict(correlation_remaining=D("14.99")),
    ],
)
def test_protections_do_not_derive_missing_facts(change):
    assert not ticket(replace(A, **change), CFD, *BUY).ok


@pytest.mark.parametrize("delta", [D("-.01"), D(0), D(".01")])
def test_risk_at_and_around_limits(delta):
    a = replace(_account(3000), equity=D(3000) + delta)
    assert ticket(a, CFD, *BUY).ok == (delta >= 0)
    # 3200 * 1.5% = 48. Other commitments leave 15 at the ceiling.
    b = replace(A, day_start=3100, open_risk=33 + delta)
    assert ticket(b, CFD, *BUY).ok == (delta <= 0)
    for field, floor, label in (
        ("day_start", 9850, "Jour"),
        ("week_start", 9700, "Semaine"),
        ("peak", 9200, "Drawdown"),
    ):
        a = replace(_account(floor), **{field: D(10000)}, equity=D(floor) + delta)
        assert (label in budget(a).locks) == (delta <= 0)
        a = replace(a, equity=a.equity + 15)
        assert ticket(a, CFD, *BUY, size=H).ok == (delta >= 0)


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_opening_counters_and_consecutive_losses(delta):
    assert ticket(replace(A, openings=4 + delta), CFD, *BUY).ok == (delta < 0)
    assert ticket(replace(A, underlying_openings=2 + delta), CFD, *BUY).ok == (delta < 0)
    assert budget(A, losses=3 + delta).ok == (delta < 0)


def test_current_liquidation_includes_unrealised_and_does_not_net_opposite_risk():
    e = Exposure("OTHER", "BUY", 200, 171, 1, 1, 1)
    a = replace(
        _account(10000),
        equity=9900,
        reserved_risk=10,
        exposures=(e,),
        existing_limits=RiskLimits(max_open_global=3),
    )
    b = budget(a, underlying="FR")
    assert (b.open_risk, b.day_loss, b.reserved_risk, b.day, b.remaining) == (30, 100, 10, 10, 10)
    assert b.ok and b.external == ("OTHER",)
    b = budget(replace(a, exposures=(e, replace(e, side="SELL"))))
    assert b.open_risk == 31
    assert not budget(replace(a, exposures=(replace(e, protected=False),))).ok


def test_atomic_claim_last_daily_slot_and_reconnect(tmp_path):
    path = tmp_path / "test.sqlite"
    a = replace(A, openings=3, existing_limits=RiskLimits(max_open_global=2))
    start = Barrier(2)

    def race(market):
        with closing(RiskBook(path)) as b:
            start.wait(timeout=10)
            r = b.reserve(market, market, a, CFD, *BUY, underlying=market, at=NOW)
            return market if r.ok else ""

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = list(filter(bool, pool.map(race, ["FR", "UK"])))
    assert len(winners) == 1
    key = winners[0]
    with closing(RiskBook(path)) as b:
        assert b.recheck(key, a, CFD, *BUY, underlying=key, at=NOW).ok
        b.uncertain(key, NOW)
    with closing(RiskBook(path)) as b:
        assert not b.release(key, NOW, confirmed=False)
        assert b.observe(a, NOW).reserved_risk == 15
        assert not b.reserve("other", key, a, CFD, *BUY, **KW).ok
        assert not b.recheck(key, a, CFD, *BUY, underlying=key, at=NOW).ok
        assert b.release(key, NOW)
        assert not b.reserve("retry", key, a, CFD, *BUY, **KW).ok
        assert b.reserve("retry", key, a, CFD, *BUY, retry_reason="rejet rapproché", **KW).ok


def test_partial_fills_cancel_race_and_closes(tmp_path):
    path = tmp_path / "partial.sqlite"
    a = _account(6400)
    with closing(RiskBook(path)) as b:
        assert _reserve(b, "p", a, native=True).size == 1
        b.pending("p", NOW)
        b.cancel_requested("p", NOW)
        assert b.fill("p", "f1", H, NOW)
        assert not b.fill("p", "f1", D("0.50"), NOW)
        s = b.observe(a, NOW, underlying="FR")
        assert (s.reserved_risk, s.open_risk, s.openings, s.underlying_openings) == (15, 15, 1, 1)
        assert b.fill("p", "f2", H, NOW, protected=False, price=D(8321))
        assert not b.release("p", NOW)
        e = Exposure("FR", "BUY", 8310, 8290, 1, 1, 1, key="p")
        marked = replace(a, exposures=(e,))
        s = b.observe(marked, NOW)
        assert (s.reserved_risk, s.open_risk, s.openings) == (0, 21, 1)
        assert "défavorable" in " ".join(s.reasons)
        b.protect("p", NOW)
        assert b.close_position("p", "c1", H, -5, NOW)
        assert not b.close_position("p", "c1", H, -5, NOW)
        assert b.observe(a, NOW).losses == 0
    with closing(RiskBook(path)) as b:
        assert b.close_position("p", "c2", H, -1, NOW)
        assert not b.close_position("p", "c2", H, -1, NOW)
        s = b.observe(a, NOW)
        assert s.openings == 1 and s.losses == 1 and s.open_risk == s.reserved_risk == 0
        assert not b.reserve("new", "p", a, replace(CFD, epic="ALIAS"), *BUY, **KW).ok
        assert b.commitment("p").net == -6


def test_four_daily_two_market_and_no_daily_refund():
    with closing(RiskBook(":memory:")) as b:
        for i, market in enumerate(["FR", "FR", "UK", "DE"]):
            key = str(i)
            _reserve(b, key, market=market)
            b.fill(key, key, H, NOW)
            b.close_position(key, key, H, 0, NOW)
            if i == 1:
                assert not b.reserve(
                    "third", "third", A, replace(CFD, epic="ALIAS"), *SELL, **KW
                ).ok
        assert b.observe(A, NOW).openings == 4
        assert not b.reserve("fifth", "fifth", A, CFD, *BUY, at=NOW, underlying="US").ok


def test_late_recheck_never_reuses_previous_quote():
    with closing(RiskBook(":memory:")) as b:
        assert b.reserve("a", "idea", A, CFD, *BUY, **KW).ok
        assert not b.recheck("a", replace(A, account_id="other"), CFD, *BUY, **KW).ok
        assert not b.recheck("a", A, replace(CFD, fx=D(".99")), *BUY, **KW).ok
        assert not b.recheck("a", A, CFD, *BUY, **KW).ok
        assert b.reserve("b", "next", A, CFD, *BUY, **KW).ok
        b.save_profile(A, replace(Profile(), max_openings_daily=3), NOW)
        assert not b.recheck("b", A, CFD, *BUY, **KW).ok
        assert b.reserve("c", "last", A, CFD, *BUY, **KW).ok
        b.observe(replace(A, equity=3000), NOW)
        assert not b.recheck("c", A, CFD, *BUY, **KW).ok


def test_native_suspension_midnight_monday_and_dst():
    # 23h59 CEST, day of summer time change.
    start = datetime(2026, 3, 29, 21, 59, tzinfo=UTC)
    after = start + timedelta(minutes=1)
    assert periods(start) == ("2026-03-29", "2026-03-23")
    assert periods(after) == ("2026-03-30", "2026-03-30")
    assert periods(datetime(2026, 10, 25, 22, 59, tzinfo=UTC))[0] == "2026-10-25"
    assert periods(datetime(2026, 10, 25, 23, tzinfo=UTC))[0] == "2026-10-26"
    with closing(RiskBook(":memory:")) as b:
        _reserve(b, "p", at=start, native=True)
        b.pending("p", start)
        brief = b.observe(replace(A, equity=3104), start)
        assert brief.cancel_native == ("p",) and set(brief.locks) == {"Jour", "Semaine"}
        assert b.observe(A, start).locks
        assert not b.observe(replace(A, day_start=None, week_start=None), after).ok
        nxt = b.observe(A, after)
        assert not nxt.locks and nxt.reserved_risk == 15 and nxt.openings == 1
        b.cancel_requested("p", after)
        b.fill("p", "f", H, after)
        assert not b.release("p", after)
        b.close_position("p", "closed", H, 0, after)
        assert b.observe(A, after).openings == 1


def test_transfer_keeps_performance_and_does_not_unlock(tmp_path):
    a = _account(10000)
    path = tmp_path / "fund.db"
    with closing(RiskBook(path)) as b:
        b.observe(a, NOW)
        assert b.observe(replace(a, equity=9500), NOW).drawdown == D(".05")
        for key, amount, equity in [("in", 5000, 14500), ("out", -2000, 12500)]:
            last = b.flow(replace(a, equity=equity), key, amount, NOW)
            assert "Jour" in last.locks and "Semaine" in last.locks
            c = b.capital(a)
            assert (c.nav, c.drawdown, c.pnl, c.performance) == (95, D(".05"), -500, D("-.05"))
    with closing(RiskBook(path)) as b:
        assert b.capital(a).flows == 3000
        assert b.capital(replace(a, environment="SIMULATION")) is None
        assert not b.observe(replace(a, equity=12500, day_start=None, week_start=None), NOW).ok
    with pytest.raises(ValueError):
        Capital.start(D("NaN"))
    with pytest.raises(ValueError):
        Capital.start(10000).flow(-10000)


def test_late_flow_correction_replays_attested_path():
    a = _account(10000)
    with closing(RiskBook(":memory:")) as b:
        b.observe(a, NOW)
        post = _account(11000)
        b.flow(post, "initial", 900, NOW)
        assert b.capital(post).pnl == 100
        b.flow(post, "correction", 1000, NOW, correction_of="initial")
        assert b.capital(post).pnl == 0 and b.capital(post).nav == 100
        b.flow(post, "correction", 1000, NOW, correction_of="initial")
        assert b.capital(post).flows == 1000


def test_losses_stay_locked_across_restarts_reconcile_and_review(tmp_path):
    path = tmp_path / "losses.sqlite"
    with closing(RiskBook(path)) as b:
        for i, value in enumerate([-1, -1, 0, -1, -1, -1]):
            b.result(A, str(i), value, NOW)
            b.result(A, str(i), value, NOW)
        assert b.observe(A, NOW).losses == 3
    with closing(RiskBook(path)) as b:
        assert "Pertes consécutives" in b.observe(A, NOW).locks
        assert not b.quote(A, CFD, *BUY, **KW).ok
        assert b.quote(replace(A, environment="SIMULATION"), CFD, *BUY, **KW).ok
        assert b.quote(replace(A, account_id="ailleurs"), CFD, *BUY, **KW).ok
        b.save_profile(A, replace(Profile(), suspend_after_consecutive_losses=4), NOW)
        assert not b.observe(A, NOW).ok
        with pytest.raises(ValueError):
            b.review(A, NOW, reason="Pertes consécutives", report="", approved=True)
        assert not b.review(
            A, NOW, reason="Pertes consécutives", report="Différer", approved=False
        ).ok
        assert b.review(A, NOW, reason="Pertes consécutives", report="Vérifié", approved=True).ok
        b.result(A, "incomplet", None, NOW + timedelta(minutes=1))
        assert not b.observe(A, NOW + timedelta(minutes=2)).ok
        b.result(A, "incomplet", -1, NOW + timedelta(minutes=3), correction=True)
        result = b.observe(A, NOW + timedelta(minutes=4))
        assert result.losses == 1 and result.ok


def test_drawdown_requires_both_recovery_and_review():
    a = replace(_account(9200), peak=10000)
    with closing(RiskBook(":memory:")) as b:
        assert b.observe(a, NOW).locks == ("Drawdown",)
        kw = dict(reason="Drawdown", report="Conditions vérifiées", approved=True)
        assert not b.review(a, NOW, **kw).ok
        recovered = replace(a, equity=9400)
        assert not b.observe(recovered, NOW).ok
        assert b.review(recovered, NOW, **kw).ok
        assert b.observe(a, NOW).locks == ("Drawdown",)


def test_profile_json_safety_and_persistence(tmp_path):
    original = Profile()
    changed = replace(original, min_net_reward_to_risk=D("2.100001234567890123456789"))
    assert Profile.from_json(changed.to_json()) == changed
    raw = json.loads(original.to_json())
    for bad in (
        dict(enable_order_submission_on_import=True),
        dict(scope=["LIVE"]),
        dict(schema_version=True),
        dict(max_openings_daily=True),
        dict(min_net_reward_to_risk=0),
        dict(max_trade_risk_fraction=1.1),
        dict(max_daily_loss_fraction=-1),
        dict(other=3),
        dict(max_openings_daily="4"),
    ):
        with pytest.raises(ValueError):
            Profile.from_json(json.dumps(raw | bad))
    with pytest.raises(ValueError):
        Profile.from_json('{"profile_id":"dupe",' + original.to_json()[1:])
    path = tmp_path / "profile.db"
    with closing(RiskBook(path)) as b:
        b.save_profile(A, changed, NOW)
        assert not b.quote(A, CFD, *BUY, **KW).ok
        with pytest.raises(ValueError):
            b.save_profile(A, original, NOW, expected_version=original.version)
        assert b.get_profile(replace(A, environment="SIMULATION")) == original
    with closing(RiskBook(path)) as b:
        b.reset_profile(A, NOW)
        assert b.profile_history(A) == (original, changed, original)
        assert b.quote(A, CFD, *BUY, **KW).ok
    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM protection_log")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE protection_log SET kind='FORGED'")
        assert all(
            A.account_id not in str(row) for row in db.execute("SELECT * FROM protection_log")
        )
    other = tmp_path / "untouched.db"
    with closing(sqlite3.connect(other)) as db:
        db.execute("CREATE TABLE unrelated(n INTEGER)")
    before = other.read_bytes()
    with pytest.raises(ValueError):
        RiskBook(other)
    assert other.read_bytes() == before


def test_management_is_proposal_only_and_never_loosens_a_stop():
    policy = ExitPolicy(trail=D(5), min_stop=D(4), price_step=D(".1"))
    buy = ("BUY", 100, 90, 120, D("108.09"), 109, NOW)
    sell = ("SELL", 100, 110, 80, 91, D("91.91"), NOW)
    assert manage_position(*buy, policy=policy).stop == D(103)
    assert manage_position(*sell, policy=policy).stop == D(97)
    assert manage_position(*buy, external=True, invalidated=True).action == "ALERT"
    assert manage_position(*buy, policy=ExitPolicy(end=NOW)).action == "CLOSE"
    assert manage_position(*buy, policy=ExitPolicy(review_at=NOW)).action == "REVIEW"
    assert manage_position(*buy, invalidated=True).action == "CLOSE"
    assert manage_position(*buy, fresh=False).action == "ALERT"
    assert manage_position("BUY", 100, 105, 120, 108, 109, NOW, policy=policy).action == "HOLD"


def test_qt_profile_draft_scope_and_explicit_save(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication

    from trading_ig_assistant.ui.pages.risk_v2 import RiskSettings

    application = QApplication.instance() or QApplication([])
    with closing(RiskBook(":memory:")) as b:
        widget = RiskSettings()
        widget.bind(b, A)
        assert len(widget.fields) == 10
        field = widget.fields["max_trade_risk_fraction"]
        assert field.text() == "0,5"
        field.setText("0,4")
        widget.bind(b, A)
        assert b.get_profile(A) == Profile() and field.text() == "0,4"
        widget.save.click()
        assert b.get_profile(A).max_trade_risk_fraction == D(".004")
        widget.reset.click()
        assert len(b.profile_history(A)) == 2
        widget.bind(b, replace(A, environment="LIVE"))
        assert not widget.panel.isEnabled()
        widget.close()
        application.processEvents()


def test_delayed_transfer_after_streaming_mark_preserves_original_reference():
    a = _account(10000)
    with closing(RiskBook(":memory:")) as b:
        b.observe(a, NOW)
        b.observe(replace(a, equity=9500), NOW)
        after = replace(a, equity=14500)
        b.observe(after, NOW)
        b.flow(after, "delayed", 5000, NOW)
        observed = b.observe(after, NOW)
        assert b.capital(a).nav == 95 and b.capital(a).high == 100
        assert round(observed.drawdown, 8) == D(".05")
        assert "Référence modifiée" not in str(observed.reasons)


def test_latched_drawdown_threshold_cannot_be_human_bypassed_by_profile_change():
    a = replace(_account(9150), peak=10000)
    with closing(RiskBook(":memory:")) as b:
        b.observe(replace(a, available=None), NOW)
        b.save_profile(a, replace(Profile(), max_drawdown_fraction=D(".2")), NOW)
        reviewed = b.review(a, NOW, reason="Drawdown", report="Mesure", approved=True)
        assert "Drawdown" in reviewed.locks


def test_late_loss_revealed_after_win_and_new_cycle_with_equal_timestamp():
    with closing(RiskBook(":memory:")) as b:
        for index, value in enumerate([-3, None, -2, 1]):
            b.result(A, str(index), value, NOW)
        b.result(A, "1", -1, NOW, correction=True)
        s = b.observe(A, NOW)
        assert "Pertes consécutives" in s.locks and s.losses == 0
        assert b.review(A, NOW, reason="Pertes consécutives", report="Examiné", approved=True).ok
        b.result(A, "next", -1, NOW)
        b.result(A, "next", D("-1.00"), NOW)
        assert b.observe(A, NOW).losses == 1


def test_missing_result_prevents_reset_and_live_is_never_transposed():
    with closing(RiskBook(":memory:")) as b:
        for i, v in enumerate([-3, -1, -1, None]):
            b.result(A, str(i), v, NOW)
        review = b.review(A, NOW, reason="Pertes consécutives", report="Incomplet", approved=True)
        assert "Pertes consécutives" in review.locks
        live = replace(A, environment="LIVE")
        with pytest.raises(ValueError):
            b.result(live, "external", 1, NOW)
        assert b.profile_history(live) == ()
