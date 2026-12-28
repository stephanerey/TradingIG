"""Opt-in local de la séance DÉMO. Uniquement des transports fictifs."""

import json
from datetime import timedelta

import pytest
from PyQt5 import QtWidgets as W
from test_v2_recette_watch import ASSUMPTIONS, EPIC, Replay

from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.demo_restart import FILE_NAME, restart_choice
from trading_ig_assistant.v2.ledger import source
from trading_ig_assistant.v2.runtime import Session


@pytest.fixture
def enrolled(tmp_path):
    app = W.QApplication.instance() or W.QApplication([])
    r = Replay(tmp_path, "observation", app)
    try:
        r.connect()
        s = r.session
        r.poll(("configure", EPIC, ASSUMPTIONS.copy()))
        r.poll(("mode", Mode.AUTO, s.desk.scope))
        assert s.desk.mode == Mode.AUTO
        with source(s.log.path) as db:
            (event,) = db.execute("SELECT event FROM cycle WHERE stage='mode'").fetchone()
        (tmp_path / FILE_NAME).write_text(
            json.dumps(dict(version=1, confirmation=event)), encoding="utf-8"
        )
        yield r
        assert not r.http.writes
    finally:
        r.close()


def reconnect(r, *commands, transport=None):
    original = r.session
    original.update(None, None, (), {}, {}, ())
    original.risk.close()
    original.health.close()
    r.session = Session(
        original.log.path.parent, r.runtime, original.config, original.guard, clock=lambda: r.now
    )
    if transport:
        r.session.broker = transport
    r.now += timedelta(seconds=1)
    r.quote(8310)
    r.poll(*commands)
    return r.session.desk.mode


def test_reprise_exact_scope_and_no_execution_without_capacity(enrolled):
    r = enrolled
    s = r.session
    scope = s.desk.scope
    assert restart_choice(s.log, scope, r.now) == (True, True)
    for other in ("LIVE" + scope[4:], "DEMO:" + "0" * 64):
        assert restart_choice(s.log, other, r.now) == (False, False)
    assert reconnect(r) == Mode.AUTO
    assert r.preparation.authorized and r.preparation.usable == 16
    assert not r.session.desk.watches
    r.now += timedelta(days=1)
    assert reconnect(r) == Mode.OBSERVE
    assert not r.preparation.authorized and r.preparation.usable is None
    assert not r.session.restart_pending and not r.http.writes


@pytest.mark.parametrize(
    "stop", ["pause_all", "pause_entries", Mode.OBSERVE, Mode.MANUAL, Mode.SIM]
)
def test_revoke_pause_and_other_modes_survive_disconnect(enrolled, stop):
    r = enrolled
    assert reconnect(r) == Mode.AUTO
    scope = r.session.desk.scope
    r.now += timedelta(milliseconds=10)
    r.poll(("mode", stop, scope) if isinstance(stop, Mode) else (stop,))
    assert reconnect(r) == Mode.OBSERVE
    assert reconnect(r) == Mode.OBSERVE
    r.poll(("mode", Mode.AUTO, scope))
    assert reconnect(r) == Mode.AUTO


def test_stop_precedes_reconciliation_and_automatic_preference_alone_is_insufficient(enrolled):
    r = enrolled
    assert reconnect(r, ("pause_all",)) == Mode.OBSERVE
    assert reconnect(r) == Mode.OBSERVE
    s = r.session
    r.poll(("mode", Mode.AUTO, s.desk.scope))
    original = s.config.trading_preferences
    s.config.trading_preferences = original.with_account(
        "demo", r.conn.current_account_id, AccountTradingPreferences(mode=TradingMode.MANUAL)
    )
    assert reconnect(r) == Mode.OBSERVE
    s.config.trading_preferences = original
    assert reconnect(r) == Mode.OBSERVE


def test_pending_consent_waits_for_actual_inventory(enrolled, monkeypatch):
    r = enrolled

    def busy():
        raise RuntimeError("manual_demo.error.busy")

    assert reconnect(r, transport=busy) == Mode.OBSERVE
    assert r.session.restart_pending and not r.session.desk.ready
    monkeypatch.setattr(r.session, "broker", Session.broker.__get__(r.session))
    r.now += timedelta(seconds=3)
    r.poll()
    assert r.session.desk.mode == Mode.AUTO
    assert not r.session.restart_pending
    r.poll()
    assert len(r.session.log.rows(r.session.desk.scope, ["mode"])) == 2


@pytest.mark.parametrize("bad", ["[]", "not-json", '{"version":1,"confirmation":"bad"}'])
def test_bad_proof_leaves_monitoring_available(enrolled, bad):
    r = enrolled
    (r.session.log.path.parent / FILE_NAME).write_text(bad, encoding="utf-8")
    assert reconnect(r) == Mode.OBSERVE
    assert "Reprise DÉMO refusée" in r.session.notice


def test_no_cross_account_approval_or_old_trigger(enrolled):
    r = enrolled
    assert reconnect(r) == Mode.AUTO
    s = r.session
    r.now += timedelta(seconds=1)
    r.poll(("mode", Mode.AUTO, "DEMO:another"))
    assert s.desk.mode == Mode.OBSERVE
    r.poll()
    assert s.desk.mode == Mode.OBSERVE and not s.desk.watches


def test_restarted_watcher_requires_a_fresh_analysis(tmp_path):
    app = W.QApplication.instance() or W.QApplication([])
    r = Replay(tmp_path, "achat", app)
    try:
        r.start()
        r.close_m5(8316)
        assert r.session.desk.watches[EPIC].counts
        with source(r.session.log.path) as db:
            (event,) = db.execute("SELECT event FROM cycle WHERE stage='mode'").fetchone()
        (tmp_path / FILE_NAME).write_text(
            json.dumps(dict(version=1, confirmation=event)), encoding="utf-8"
        )
        assert reconnect(r) == Mode.AUTO
        w = r.session.desk.watches[EPIC]
        assert w.suspended and not w.counts and not w.completed
        r.now = r.now.replace(second=0, microsecond=0)
        r.close_m5(8318)
        r.now += timedelta(seconds=1)
        r.quote(8317)
        r.poll()
        assert w.suspended and not w.counts and not r.http.writes
    finally:
        r.close()


def test_same_application_disconnection_is_not_a_new_start(enrolled):
    r = enrolled
    r.session.update(None, None, (), {}, {}, ())
    r.now += timedelta(seconds=1)
    r.quote(8310)
    r.poll()
    assert r.session.desk.mode == Mode.OBSERVE
    assert not r.session.restart_pending and r.preparation.can_activate
    assert not r.http.writes
