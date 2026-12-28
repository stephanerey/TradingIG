"""L'état de séance n'est ni le paramètre enregistré ni la disponibilité du signal."""

from datetime import timedelta
from decimal import Decimal as D

from PyQt5 import QtWidgets as W
from test_v2_recette_watch import ASSUMPTIONS, EPIC, Replay

from trading_ig_assistant.v2.dealing import Mode


def test_separate_authority_journal_and_economic_capacity(tmp_path):
    app = W.QApplication.instance() or W.QApplication([])
    r = Replay(tmp_path, "observation", app)
    try:
        r.connect()
        session, desk = r.session, r.session.desk
        assert r.preparation.preference == "automatic"
        assert r.preparation.status == "Inconnu"
        assert r.preparation.theoretical == D(16)
        assert r.preparation.usable is None and not r.preparation.authorized
        assert all(
            any(name in c for c in r.preparation.causes) for name in ("jour", "semaine", "sommet")
        )
        assert all(
            any(name in c for c in r.preparation.contracts[0].missing)
            for name in ("stop", "limite", "glissement", "commission", "marge")
        )
        r.poll(("mode_cancelled", Mode.AUTO, desk.scope))
        assert desk.mode == Mode.OBSERVE
        r.now += timedelta(milliseconds=10)
        r.poll(("mode", Mode.AUTO, "autre compte"))
        assert desk.mode == Mode.OBSERVE
        assert "refusée" in r.preparation.transition[1]
        r.now += timedelta(milliseconds=10)
        r.poll(("configure", EPIC, ASSUMPTIONS.copy()))
        assert r.preparation.status == "Disponible"
        assert r.preparation.usable == 0
        r.now += timedelta(milliseconds=10)
        r.poll(("mode", Mode.AUTO, desk.scope))
        assert desk.mode == Mode.AUTO and r.preparation.usable == D(16)
        r.now += timedelta(milliseconds=10)
        r.poll(("configure", EPIC, ASSUMPTIONS.copy()))
        assert desk.mode == Mode.OBSERVE and r.preparation.usable == 0
        assert "Hypothèses" in r.preparation.transition[1]
        transitions = list(reversed(session.log.rows(desk.scope)))
        stages = [x["stage"] for x in transitions]
        assert stages.count("demande de mode") == 3
        assert (
            stages.index("activation annulée")
            < stages.index("activation refusée")
            < stages.index("mode")
        )
        assert "retour en observation" in stages[stages.index("mode") + 1 :]
        assert not r.http.writes
    finally:
        r.close()


def test_explicit_capacity_exhaustion_not_confused_with_missing_data(tmp_path):
    app = W.QApplication.instance() or W.QApplication([])
    r = Replay(tmp_path, "observation", app)
    try:
        r.connect()
        r.poll(("configure", EPIC, dict(ASSUMPTIONS, day_start=D(3320), peak=D(3320))))
        assert r.preparation.status == "Épuisé"
        assert r.preparation.usable == 0 and not r.http.writes
    finally:
        r.close()


def test_automatic_choice_and_recovery_belong_to_the_confirmed_connection(tmp_path):
    app = W.QApplication.instance() or W.QApplication([])
    r = Replay(tmp_path, "observation", app)
    try:
        r.connect()
        r.poll(("configure", EPIC, ASSUMPTIONS.copy()))
        scope = r.session.desk.scope
        initial = r.conn
        r.connect()
        assert r.conn is not initial and r.session.desk.scope == scope
        assert r.preparation.can_activate
        r.poll(("mode", Mode.AUTO, scope, True, initial))
        assert r.session.desk.mode == Mode.OBSERVE and r.session.valid
        assert not r.session.allow_recovery and "remplacée" in r.session.notice
        r.poll(("mode", Mode.AUTO, scope, True, r.conn))
        assert r.session.desk.mode == Mode.AUTO and r.session.allow_recovery
        assert not r.http.writes
    finally:
        r.close()
