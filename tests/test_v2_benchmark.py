"""Les deux portefeuilles sur prix fictifs. Aucun service externe."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D

import pytest

from scripts.replay_v2_health import BASE, SOURCE, TERMS, session, synthetic
from trading_ig_assistant.v2.benchmark import GPT, TECH, Experiment, compare, virtual
from trading_ig_assistant.v2.health import Filter, HealthJournal, reconcile
from trading_ig_assistant.v2.health_report import limits_rows, report
from trading_ig_assistant.v2.health_validation import stressed


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_witness_and_control_use_identical_costs_and_limits(side):
    j = HealthJournal()
    exp = Experiment(j, SOURCE, 3200)
    session(exp, 0, "allow", 30, side=side)
    session(exp, 1, "allow", -15, side=side)
    diff = compare(j, SOURCE)
    assert diff.gpt == diff.technical == 15
    assert diff.difference == 0
    assert diff.missed == diff.avoided == 0
    assert diff.metrics[TECH]["positions"] == diff.metrics[GPT]["positions"] == 2
    assert diff.metrics[TECH]["seconds"] == diff.metrics[GPT]["seconds"] == 14400
    j.close()


def test_veto_and_crash_resume(tmp_path):
    path = tmp_path / "replay.sqlite"
    j = HealthJournal(path)
    exp = Experiment(j, SOURCE, 3200)
    session(exp, 0, "veto", 30)
    before = j.events(virtual(SOURCE, TECH), raw=True)
    j.close()
    j = HealthJournal(path)
    exp = Experiment(j, SOURCE, 3200)
    assert j.events(virtual(SOURCE, TECH), raw=True) == before
    session(exp, 1, "veto", -15)
    exp.quote("Indice", "X", BASE + timedelta(days=2), 1000, 1001, TERMS)
    j.record(SOURCE, "api", "first", BASE, amount_eur=D(".10"))
    diff = compare(j, SOURCE)
    assert diff.vetoes == 2 and diff.missed == 30 and diff.avoided == 15
    assert diff.difference == -15 and diff.after_api == D("-15.1")
    assert len(diff.sessions) == 3 and diff.differences[diff.sessions[-1]] == 0
    assert not reconcile(j.events(virtual(SOURCE, GPT)))
    with pytest.raises(ValueError):
        Experiment(j, SOURCE, 3210)
    j.close()


@pytest.mark.parametrize("action", ["failure", "missing", "rejected", "waiting"])
def test_failure_never_counts_as_veto(action):
    j = HealthJournal()
    exp = Experiment(j, SOURCE, 3200)
    session(exp, 0, action, -15)
    assert not exp.advice("Indice", "X", BASE, "late", "veto", BASE + timedelta(days=1))
    diff = compare(j, SOURCE)
    assert diff.technical == -15 and diff.gpt == 0 and diff.vetoes == diff.avoided == 0
    assert diff.quality[action] == 1
    j.close()


def test_suspension_and_execution_sensitivity():
    j = HealthJournal()
    exp = Experiment(j, SOURCE, 3200)
    for i in range(3):
        session(exp, i, "veto", -15)
    session(exp, 3, "allow", 30)
    assert exp.tech.locks and not exp.gpt.locks
    assert compare(j, SOURCE).technical == -45 and compare(j, SOURCE).gpt == 30
    assert report(j, exp.tech.scope, Filter()).status.color == "red"
    assert report(j, exp.gpt.scope, Filter()).status.color == "yellow"
    assert len(limits_rows(report(j, exp.tech.scope, Filter()).limits)) == 10
    j.close()


def test_partials_expiry_and_interruptions():
    j = HealthJournal()
    exp = Experiment(j, SOURCE, 3200)
    terms = stressed(
        replace(
            TERMS,
            commission_open=D(".25"),
            financing=D(".25"),
            conversion=D(".25"),
            slippage=D(".25"),
        ),
        D(2),
    )
    session(exp, 0, "allow", 30, terms=terms, capacity=D(".5"))
    session(exp, 1, "allow", -15, capacity=0)
    session(exp, 2, "allow", -15, tradable=False)
    diff = compare(j, SOURCE)
    assert diff.gpt == diff.technical == 14
    assert diff.quality["incident"] == 1
    assert diff.metrics[GPT]["positions"] == 1
    assert reconcile(j.events(exp.gpt.scope))[0].fees["Financement"] == D(".25")
    j.close()
    j = HealthJournal()
    exp = Experiment(j, SOURCE, 3200, latency_ms=6000)
    session(exp, 0, "allow", 30)
    assert not reconcile(j.events(exp.gpt.scope))
    assert not reconcile(j.events(exp.tech.scope))
    j.close()


def test_health_async_controls(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtCore import QEventLoop, QTimer
    from PyQt5.QtWidgets import QApplication

    from trading_ig_assistant.ui.pages.strategy_health import StrategyHealthPage

    app = QApplication.instance() or QApplication([])
    j = HealthJournal()
    r = synthetic(j)
    assert r.comparison.gpt == r.stats.net == 163
    assert r.comparison.technical == 195
    assert r.comparison.difference == -32
    assert r.comparison.missed == 58 and r.comparison.avoided == 13
    assert r.comparison.costs == D(".23")
    assert len(r.comparison.sessions) == 25 and len(r.groups) == 5
    p = StrategyHealthPage(j)
    p.resize(1280, 800)
    p.show()

    def wait():
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        p.summaryChanged.connect(loop.quit)
        timer.start(5000)
        loop.exec()
        assert timer.isActive() and p.view
        app.processEvents()

    p.set_scope(r.scope)
    wait()
    assert p.view.stats.count == 19 and "163" in p.values[2].text()
    assert p.groups.values.rowCount() == 5
    assert p.limits.values.rowCount() == 10
    p.window_buttons.button(20).click()
    wait()
    assert "incomplète" in p.sample.text()
    p.filters_button.click()
    p.combos["market"].setCurrentIndex(1)
    wait()
    assert len(p.view.groups) == 1
    p.set_scope(virtual(SOURCE, TECH))
    wait()
    assert p.view.stats.count == 20
    assert p.tabs.count() == 4
    p.close()
    j.close()
