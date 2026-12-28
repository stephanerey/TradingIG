"""Des lectures réelles du moteur aux transitions, sur double HTTP en mémoire."""

from datetime import timedelta

import pytest
from PyQt5 import QtWidgets as W
from test_v2_recette_watch import ASSUMPTIONS, EPIC, Replay

from trading_ig_assistant.v2.dealing import Mode


@pytest.fixture
def desk(tmp_path):
    app = W.QApplication.instance() or W.QApplication([])
    r = Replay(tmp_path, "observation", app)
    try:
        r.connect()
        r.poll(("configure", EPIC, ASSUMPTIONS.copy()))
        assert r.preparation.can_activate and not r.preparation.armed
        yield r
        assert not r.http.writes
    finally:
        r.close()


def advance(r, seconds, *commands):
    r.now += timedelta(seconds=seconds)
    r.quote(8310)
    r.poll(*commands)


def fail_once(r, monkeypatch, path, error):
    request = r.http.request
    calls = []

    def interrupted(method, url, **kwargs):
        if method == "GET" and url.split("?")[0].endswith(path):
            calls.append(r.now)
            if len(calls) == 1:
                raise error("panne fictive")
        return request(method, url, **kwargs)

    monkeypatch.setattr(r.http, "request", interrupted)
    return calls


@pytest.mark.parametrize("path", ["/accounts", "/positions"])
@pytest.mark.parametrize(
    ("opt_in", "error", "recovered"),
    [(True, TimeoutError, True), (False, TimeoutError, False), (True, RuntimeError, False)],
)
def test_account_or_book_interruption(desk, monkeypatch, path, opt_in, error, recovered):
    r = desk
    s = r.session
    r.poll(("mode", Mode.AUTO, s.desk.scope, opt_in))
    assert s.desk.mode == Mode.AUTO and r.preparation.authorized
    calls = fail_once(r, monkeypatch, path, error)
    advance(r, 61)
    assert len(calls) == 1 and s.desk.mode == Mode.OBSERVE
    assert not r.preparation.authorized and s.preparation_reason
    assert ("compte" if path == "/accounts" else "carnet") in s.preparation_reason
    assert bool(s.recovery) == recovered
    advance(r, 2)
    assert len(calls) == 1 and s.desk.mode == Mode.OBSERVE
    advance(r, 29)
    assert len(calls) >= 2 and r.preparation.can_activate
    assert r.preparation.armed == recovered and not s.desk.watches
    if not recovered:
        assert s.preparation_reason
        r.poll(("mode", Mode.AUTO, s.desk.scope))
        assert s.desk.mode == Mode.AUTO and not s.preparation_reason


@pytest.mark.parametrize("action", ["pause_all", "pause_entries", "generation", "identity"])
def test_opt_in_invalid_after_revocation_or_other_identity(desk, monkeypatch, action):
    r = desk
    s = r.session
    r.poll(("mode", Mode.AUTO, s.desk.scope, True))
    fail_once(r, monkeypatch, "/accounts", TimeoutError)
    advance(r, 61)
    assert s.recovery and s.desk.mode == Mode.OBSERVE
    if action == "generation":
        r.runtime.begin_generation()
        s.update(r.identity, r.conn, (EPIC,), {}, {}, ())
    elif action == "identity":
        other = (*r.identity[:2], "autre compte")
        s.update(other, r.conn, (EPIC,), {}, {}, ())
        assert s.desk is None
        advance(r, 31)
    else:
        advance(r, 1, (action,))
        advance(r, 32)
    assert not s.recovery and s.desk.mode == Mode.OBSERVE


def test_quote_lost_between_confirmation_and_worker_no_delayed_arm(desk):
    r = desk
    s = r.session
    r.now += timedelta(seconds=60)
    r.poll(("mode", Mode.AUTO, s.desk.scope, True))
    assert not r.preparation.can_activate and not s.allow_recovery
    assert s.desk.mode == Mode.OBSERVE and not s.restart_pending
    advance(r, 1)
    assert r.preparation.can_activate and s.desk.mode == Mode.OBSERVE
    assert s.log.rows(s.desk.scope, ["activation refusée"])
    r.poll(("mode", Mode.AUTO, s.desk.scope))
    assert r.preparation.armed and not r.preparation.planned
