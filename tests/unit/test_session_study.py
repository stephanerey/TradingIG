"""Petits journaux prospectifs fictifs, sans accès aux données du poste."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from scripts.session_study import study
from trading_ig_assistant.app.session_journal import SessionJournal

EPIC = "TEST.CFD"
BASE = datetime(2026, 12, 21, 9, tzinfo=UTC)
KEY = "a" * 20


def ts(m):
    return (BASE + timedelta(minutes=m)).isoformat()


def journal(tmp_path):
    path = tmp_path / f"seance-v1-{KEY}.sqlite3"
    SessionJournal(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE session_measures(utc,epic,version,event,detail)")

        def add(m, event, **info):
            db.execute(
                "INSERT INTO session_measures VALUES(?,?,?,?,?)",
                (ts(m), EPIC, "v1", event, json.dumps(info)),
            )

        add(0, "coverage", previous=4, partial=True, counts={"M5": 74}, expiry="DFB")
        add(0, "plan", before=True)
        for i in [1, 2, 3]:
            add(i, "pulse", expiry="DFB")
        add(1, "review", changed=True, reason="Privé")
        add(1, "alert", monetary=False)
        add(3, "exit", exit="8289")
        db.execute(
            "INSERT INTO session_versions VALUES(?,?,?,?)",
            (EPIC, "v1", ts(0), json.dumps({"side": "SELL"})),
        )
        db.execute(
            "INSERT INTO session_alerts VALUES(?,?,?,?)",
            (
                EPIC,
                "v1",
                ts(1),
                json.dumps({"entry": {"decimal": "8319"}, "stop_points": {"decimal": "30"}}),
            ),
        )
    return path


def control(tmp_path, key=KEY, *, gap=False):
    path = tmp_path / f"intraday-1.1-{key}.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        for name in ("theory", "money"):
            db.execute(f"CREATE TABLE {name}(seq INTEGER PRIMARY KEY,utc,epic,event,lane,payload)")

        def add(m, event, lane="", **fields):
            db.execute(
                "INSERT INTO theory(utc,epic,event,lane,payload) VALUES(?,?,?,?,?)",
                (ts(m), EPIC, event, lane, json.dumps(fields)),
            )

        for m in range(5):
            add(m, "minute")
        add(0, "candidate", "D", action="enter")
        add(1, "candidate", "D", action="occupied")
        add(1, "candidate", "B", action="enter")
        if gap:
            add(2, "gap")
        add(3, "exit", "D", opened={"utc": ts(0)}, net_R={"decimal": "2"})
        add(3, "exit", "B", opened={"utc": ts(1)}, net_R={"decimal": "-0.8"})
        db.execute(
            "INSERT INTO money(utc,epic,event,lane,payload) VALUES(?,?,?,?,?)",
            (ts(1), EPIC, "candidate", "eurB", json.dumps({"action": "enter"})),
        )
    return path


def test_matching_account_epic_and_utc_minutes_only_and_read_only(tmp_path):
    path = journal(tmp_path)
    witness = control(tmp_path)
    before = path.read_bytes(), witness.read_bytes()
    data = study(path)
    assert "Privé" not in repr(data) and KEY not in repr(data)
    assert (path.read_bytes(), witness.read_bytes()) == before
    metrics = data["mesures"][EPIC]
    assert metrics["avant_franchissement"] == metrics["décisions_modifiées_GPT"] == 1
    assert metrics["déclenchements"] == 1 and not metrics["tickets_chiffrés"]
    assert metrics["dernière_couverture"]["previous"] == 4
    assert metrics["révisions_couverture"] == 1
    assert metrics["révisions_cinq_séances_sans_lacune_signalée"] == 0
    comparison = data["comparaison"][EPIC]
    assert comparison["minutes_communes"] == 3 and comparison["plages_distinctes"] == 1
    assert comparison["séance"]["somme_R"] == "1"
    assert comparison["B"]["somme_R"] == "-0.8"
    assert comparison["B"]["tickets_chiffrés"] == 1
    assert comparison["D"]["entrées"] == 0 and comparison["D"]["somme_R"] is None
    limited = study(path, BASE, BASE + timedelta(minutes=3))["comparaison"][EPIC]
    assert limited["minutes_communes"] == 2 and limited["B"]["censurées_ou_ouvertes"] == 1
    assert limited["séance"]["somme_R"] is None


def test_no_matching_database_or_period_no_invented_outcome(tmp_path):
    path = journal(tmp_path)
    control(tmp_path, "b" * 20)
    assert not study(path)["comparaison"]
    assert not (tmp_path / f"intraday-1.1-{KEY}.sqlite3").exists()
    control(tmp_path)
    assert not study(path, BASE + timedelta(minutes=4))["comparaison"]
    with pytest.raises(ValueError):
        study(path, BASE.replace(tzinfo=None))
    with pytest.raises(ValueError):
        study(path, BASE, BASE)


def test_internal_and_explicit_breaks_are_excluded(tmp_path):
    path = journal(tmp_path)
    control(tmp_path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "INSERT INTO session_events(epic,version,at,state,reason,body) VALUES(?,?,?,?,?,?)",
            (EPIC, "v1", ts(3), "watching", "Coupure", json.dumps({"interrupted": {"utc": ts(2)}})),
        )
        db.execute(
            "INSERT INTO session_measures VALUES(?,?,?,?,?)",
            (ts(3), "", "", "interrupt", json.dumps({"epics": [EPIC]})),
        )
    result = study(path)["comparaison"][EPIC]
    assert result["minutes_communes"] == 1
    assert result["séance"]["censurées_ou_ouvertes"] == 1


def test_gap_censors_returns_without_erasing_entries(tmp_path):
    path = journal(tmp_path)
    control(tmp_path, gap=True)
    data = study(path)["comparaison"][EPIC]
    assert data["plages_distinctes"] == data["minutes_communes"] == 2
    for lane in ["séance", "B"]:
        assert data[lane]["entrées"] == 1 and data[lane]["somme_R"] is None
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "INSERT INTO session_measures VALUES(?,?,?,?,?)",
            (ts(4), EPIC, "", "pulse", json.dumps({"expiry": "AUTRE"})),
        )
    assert not study(path)["comparaison"]
