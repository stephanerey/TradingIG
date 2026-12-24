"""Recette synthétique des mesures V2, sans transport."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.v2.health import (
    Event,
    Filter,
    HealthJournal,
    Scope,
    api_cost,
    capital_curve,
    funnel,
    reconcile,
    select,
    statistics,
)
from trading_ig_assistant.v2.health_review import (
    Protocol,
    Sampling,
    assess,
    freeze,
    interval,
    protocols,
    resume,
    review,
)
from trading_ig_assistant.v2.health_validation import (
    Fact,
    PriceRange,
    Sample,
    execution_differences,
    known,
    resolve,
    trials,
    walk_forward,
)

T = datetime(2026, 1, 1, 10, tzinfo=UTC)
SCOPE = Scope("SYNTHÉTIQUE", "fictif", "simulation")
META = dict(
    market="Indice",
    epic="X",
    side="BUY",
    strategy="cassure",
    version="2",
    setup="test",
    horizon="60",
)


def fills(i, pnl, **values):
    start = T + timedelta(days=i)
    d = META | dict(idea=f"i{i}", position=f"p{i}", point_value=1, quantity=1, fx=1, fee=0)
    return (
        Event("fill", f"{i}a", start, d | dict(opening=True, price=100, risk_eur=15)),
        Event(
            "fill",
            f"{i}b",
            start + timedelta(hours=1),
            d | dict(opening=False, price=100 + pnl) | values,
        ),
    )


def data(pnls):
    return tuple(e for i, pnl in enumerate(pnls) for e in fills(i, pnl))


def put(journal, rows):
    for e in rows:
        journal.record(SCOPE, e.kind, e.event_id, e.at, **e.data)


def test_group_and_corrections(tmp_path):
    path = tmp_path / "health.sqlite"
    j = HealthJournal(path)
    source = data([30, -15, 0, -5])
    put(j, source)
    put(j, source)
    stats = statistics(select(reconcile(j.events(SCOPE))))
    assert (stats.count, stats.fills, stats.sessions, stats.net) == (4, 8, 4, 10)
    assert (stats.expectancy, stats.win_rate, stats.profit_factor) == (
        D("2.50"),
        D(".25"),
        D("1.5"),
    )
    assert (
        stats.average_win * stats.wins - stats.average_loss * stats.losses
        == stats.expectancy * stats.count
    )
    assert (stats.streak, stats.worst_streak) == (1, 1)
    j.correct(SCOPE, "fill", "1b", "late", T + timedelta(days=5), "Commission", fee=2)
    j.close()
    j = HealthJournal(path)
    assert len(j.events(SCOPE, raw=True)) == 9
    assert statistics(select(reconcile(j.events(SCOPE)))).net == 8
    assert statistics(select(reconcile(j.events(SCOPE, until=T + timedelta(days=4))))).net == 10
    assert not j.events(Scope("SYNTHÉTIQUE", "autre", "simulation"))
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM v2_health_events")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE v2_health_events SET mode='x'")
    db.close()
    j.close()


def test_reject_foreign_and_sensitive(tmp_path):
    path = tmp_path / "foreign.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE user_data(id TEXT)")
    db.close()
    with pytest.raises(ValueError):
        HealthJournal(path)
    j = HealthJournal()
    for payload in ({"nested": [{"authorization": None}]}, {"amount": 0.1}, {"value": D("NaN")}):
        with pytest.raises(ValueError):
            j.record(SCOPE, "analysis", "input", T, **payload)
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert (
            sum(pool.map(lambda _: j.record(SCOPE, "analysis", "input", T, idea="i"), range(10)))
            == 1
        )
    with pytest.raises(ValueError):
        j.record(SCOPE, "analysis", "input", T, idea="mismatch")
    j.close()


@pytest.mark.parametrize(
    "pnls,n,pf", [([], 0, None), ([5, 0], 2, None), ([-1, -1], 2, 0), ([0], 1, None)]
)
def test_empty_groups(pnls, n, pf):
    s = statistics(select(reconcile(data(pnls))))
    assert s.count == n and s.profit_factor == pf
    assert s.expectancy == (D(sum(pnls)) / n if n else None)


@pytest.mark.parametrize("n", [19, 20, 21, 49, 50, 51, 99, 100, 101])
def test_windows(n):
    rows = list(data([1] * n))
    rows[-1] = replace(rows[-1], data=rows[-1].data | dict(fx=None))
    rows += [replace(e, data=e.data | dict(version="1")) for e in fills(n, 90)]
    rows += [fills(n + 1, 60)[0]]
    positions = reconcile(rows)
    for window in (0, 20, 50, 100):
        s = statistics(
            select(
                positions,
                Filter(
                    window=window,
                    version="2",
                    market="Indice",
                    strategy="cassure",
                    side="BUY",
                    setup="test",
                    horizon="60",
                ),
            )
        )
        assert len(s.positions) == min(window or n, n)
        assert s.incomplete == 1 and s.net == s.count and s.net == len(s.positions) - 1
        assert s.positions[-1].key == f"p{n - 1}"


def test_partial_gross_fee_and_excursions():
    a, b = fills(0, 20)
    early = replace(
        b,
        event_id="part",
        at=T + timedelta(minutes=30),
        data=b.data | dict(price=110, quantity=D(".5")),
    )
    end = replace(b, data=b.data | dict(quantity=D(".5")))
    fee = Event("fee", "fee", T + timedelta(minutes=7), dict(position="p0", fee=1))
    first = Event("mark", "m1", T + timedelta(minutes=10), dict(epic="X", fx=1, bid=95, ask=100))
    second = Event("mark", "m2", T + timedelta(minutes=31), dict(epic="X", fx=1, bid=130, ask=135))
    j = HealthJournal()
    put(j, (a, fee, fee, first, early, early, second, end))
    (p,) = reconcile(j.events(SCOPE))
    assert (p.fills, p.gross, p.net, p.multiple) == (3, 15, 14, D(14) / 15)
    assert (p.mfe, p.mae, p.marks, p.volume) == (19, -6, 2, 215)
    j.close()
    assert reconcile([a, replace(b, data=b.data | dict(final=False))])[0].net is None
    x = replace(a, data=a.data | dict(fee=None))
    y = replace(b, data=b.data | dict(net=19, fee=None))
    assert reconcile([x, y])[0].net == 19


def test_equity_and_api_and_funnel():
    rows = [
        Event("equity", str(i), T + timedelta(days=i), dict(equity=v, unit=u, flow=f))
        for i, (v, u, f) in enumerate(
            [(10000, 100, 0), (9500, 95, 0), (14500, 95, 5000), (12500, 95, -2000)]
        )
    ]
    curve = capital_curve(rows)
    assert curve.pnl == -500 and curve.flows == 3000 and curve.drawdowns[-1] == D(".05")
    assert curve.performance == D("-.05")
    assert capital_curve(rows, Filter(start=rows[-1].day)).drawdowns[0] == D(".05")
    api = Event("api", "common", T, dict(amount_eur=1))
    assert api_cost([api, api]) == (1, 0, 0)
    assert api_cost([api], Filter(market="Indice"))[0] is None
    d = META | dict(idea="i", stage="triggered", ticket={"reasons": ["Ratio net insuffisant"]})
    decision = Event("decision", "1", T, d)
    (f,) = funnel([decision, decision, replace(decision, data=d | dict(stage="price"))])
    assert f.ideas == f.rejected == f.counts["ratio"] == f.counts["triggered"] == 1


def test_protocol_states_and_persistence(tmp_path):
    day = (T + timedelta(days=36)).date()
    p = Protocol(
        "p",
        "cassure",
        "2",
        T.date(),
        D(4),
        D(1),
        30,
        30,
        (day,),
        Sampling(block=2, seed=10, draws=500),
        "preuve synthétique",
    )
    good = data([8, 9, 10, -1] * 9)
    weak = data([-4] * 36)
    assert assess(good, p, day).color == "green"
    assert assess(data([6] * 10), p, day).color == "yellow"
    assert assess(data([-1] * 20), p, day).color == "orange"
    assert assess(weak, replace(p, validation=""), day).color == "orange"
    assert assess(weak, p, day).color == "red"
    red = assess(good, p, day, financial=("Drawdown",))
    assert red.color == "red" and "positive" in red.performance
    grouped = {T.date() + timedelta(days=i): [D(i), D(-1)] for i in range(10)}
    assert interval(grouped, p.sampling) == interval(grouped, p.sampling)
    path = tmp_path / "health.sqlite"
    j = HealthJournal(path)
    freeze(j, SCOPE, T - timedelta(days=1), p)
    assert protocols(j.events(SCOPE)) == (p,)
    put(j, weak)
    review(j, SCOPE, T + timedelta(days=36))
    j.close()
    j = HealthJournal(path)
    assert j.suspended(SCOPE, "cassure")
    assert not j.suspended(SCOPE, "autre")
    with pytest.raises(ValueError):
        resume(j, SCOPE, T + timedelta(days=37), "cassure", "", approved=True)
    resume(j, SCOPE, T + timedelta(days=37), "cassure", "Revue fictive", approved=True)
    assert not j.suspended(SCOPE, "cassure")
    j.close()


def test_asof_walk_forward_and_ambiguity():
    later = T + timedelta(minutes=5)
    first = Fact("1", "publication", T, T, 1)
    revision = replace(first, received=later, value=2)
    advice = Fact("g", "advice", T, later, "accord", archived=later)
    future = Fact("c", "calendar", later, T, 3)
    level = Fact("l", "level", T, T, 4, confirmed=later)
    facts = (first, revision, advice, future, level)
    assert set(known(facts, T).values()) == {first, future}
    assert set(known(facts, later).values()) == {revision, advice, future, level}
    with pytest.raises(ValueError):
        Sample("x", T, later, 1, (advice,))
    samples = [
        Sample(str(i), T + timedelta(days=i), T + timedelta(days=i + 1), 1, synthetic=True)
        for i in range(15)
    ]
    folds, reserved = walk_forward(
        samples,
        start=T.date(),
        train_days=4,
        validate_days=2,
        step_days=2,
        holdout=(T + timedelta(days=12)).date(),
        end=(T + timedelta(days=16)).date(),
    )
    assert folds[0].purged == ("3", "5") and len(folds) == 4
    assert {s.key for s in reserved} == {"12", "13", "14"}
    attempts = list(
        trials(
            folds,
            version="1",
            candidates={"failed": lambda _: 1 / 0, "ok": lambda _: {"x": 3}},
            evaluate=lambda conf, rows: conf["x"],
        )
    )
    assert len(attempts) == 8 and attempts[0]["error"] and attempts[1]["result"] == 3
    bar = PriceRange(T, later, 90, 120, later)
    fine = PriceRange(T, T + timedelta(minutes=1), 99, 120, later)
    assert resolve("BUY", 95, 110, bar) == ("ambigu", 95, 110)
    assert resolve("BUY", 95, 110, bar, (fine,))[0] == "cible"
    assert resolve("SELL", 110, 95, bar, (fine,))[0] == "stop"


def test_execution_differences():
    row = Event("fill", "a", T, META | dict(decision_id="x", opening=True, price=10, quantity=1))
    second = replace(row, at=T + timedelta(seconds=2), data=row.data | dict(price=11, quantity=2))
    (match,) = execution_differences([row], [second])
    assert (match["quantity"], match["price"], match["delay"]) == (1, 1, timedelta(seconds=2))


def test_real_desk_projects_partial_closes_and_original_refusal(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from tests.integration.test_v2_delivery import Case
    from trading_ig_assistant.v2.health_report import report

    for capital in (3200, 6400):
        case = Case(tmp_path / str(capital), capital=capital)
        try:
            case.confirm_bars()
            if capital == 3200:
                case.tick("8320")
                result = report(case.health, case.desk._scope(), Filter())
                (row,) = result.funnel
                (refusal,) = row.refusals
                assert refusal.data["stage"] == "ratio"
                assert D(refusal.data["ticket"]["entry"]) == 8320
                assert not case.http.writes
            else:
                case.tick()
                key = case.http.writes[0]["dealReference"]
                for i in range(2):
                    case.desk.close_fill(
                        key,
                        f"exit{i}",
                        case.time + timedelta(hours=i + 1),
                        D(".5"),
                        D(8349),
                        D(15),
                        D(0),
                    )
                result = report(case.health, case.desk._scope(), Filter())
                assert (result.stats.count, result.stats.net, result.stats.fills) == (1, 30, 3)
                assert not result.unmatched
        finally:
            case.view.close()
            case.health.close()
            case.risk.close()
