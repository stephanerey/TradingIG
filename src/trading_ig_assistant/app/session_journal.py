"""Journal SQLite de séance par périmètre, sans écriture dans les bases de courtage."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from trading_ig_assistant.services.session_ticket import Ticket
from trading_ig_assistant.services.session_ticket import ticket as build_ticket
from trading_ig_assistant.services.session_watch import Context, Quote, Thesis, Watch, advance, utc

_SCHEMA = """
CREATE TABLE IF NOT EXISTS session_versions (
  epic TEXT, version TEXT, created TEXT NOT NULL, plan TEXT NOT NULL, PRIMARY KEY(epic, version)
);
CREATE TABLE IF NOT EXISTS session_events (
  id INTEGER PRIMARY KEY, epic TEXT NOT NULL, version TEXT NOT NULL, at TEXT NOT NULL,
  state TEXT NOT NULL, reason TEXT NOT NULL, body TEXT NOT NULL, preview TEXT,
  FOREIGN KEY(epic, version) REFERENCES session_versions(epic, version)
);
CREATE INDEX IF NOT EXISTS session_events_epic ON session_events(epic, id);
CREATE TABLE IF NOT EXISTS session_alerts (
  epic TEXT, version TEXT, at TEXT NOT NULL, ticket TEXT NOT NULL, PRIMARY KEY(epic, version),
  FOREIGN KEY(epic, version) REFERENCES session_versions(epic, version)
);
"""


def _encode(obj):
    if isinstance(obj, datetime) and utc(obj):
        return {"utc": obj.isoformat()}
    if isinstance(obj, Decimal) and obj.is_finite():
        return {"decimal": str(obj)}
    raise ValueError("Type ou valeur invalide dans le journal de séance")


def _decode(data):
    if data.keys() == {"utc"}:
        return datetime.fromisoformat(data["utc"])
    if data.keys() == {"decimal"}:
        return Decimal(data["decimal"])
    return data


def _dump(data):
    return json.dumps(data, default=_encode, ensure_ascii=False, separators=(",", ":"))


def _load(plan, body):
    t = Thesis(**json.loads(plan, object_hook=_decode))
    fields = json.loads(body, object_hook=_decode)
    fields["context"] = Context(**fields["context"])
    for key in ("quote", "refused"):
        if fields[key]:
            fields[key] = Quote(**fields[key])
    return Watch(t, **fields)


class SessionJournal:
    """Append-only. Une seule transaction lie version, transition et alerte locale."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(_SCHEMA)

    def has_version(self, epic: str, version: str) -> bool:
        with closing(sqlite3.connect(self.path)) as db:
            return (
                db.execute(
                    "SELECT 1 FROM session_versions WHERE epic=? AND version=?", (epic, version)
                ).fetchone()
                is not None
            )

    def frozen_ticket(self, watch: Watch) -> Ticket | None:
        t = watch.thesis
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT ticket FROM session_alerts WHERE epic=? AND version=?", (t.epic, t.version)
            ).fetchone()
        if row is None:
            return None
        values = json.loads(row[0], object_hook=_decode)
        values["missing"] = tuple(values["missing"])
        return Ticket(**values)

    def save(self, watch: Watch, now: datetime, ticket: Ticket | None = None) -> bool:
        """Retourne True uniquement à la première inscription durable d'une alerte."""
        t = watch.thesis
        if not utc(now) or now < t.created:
            raise ValueError("Date de journalisation invalide")
        key = (t.epic, t.version)
        fields = asdict(watch)
        plan = _dump(fields.pop("thesis"))
        body = _dump(fields)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT version, at, body, preview FROM session_events "
                "WHERE epic=? ORDER BY id DESC LIMIT 1",
                (t.epic,),
            ).fetchone()
            version = db.execute(
                "SELECT plan FROM session_versions WHERE epic=? AND version=?", key
            ).fetchone()
            if previous and datetime.fromisoformat(previous[1]) > now:
                raise ValueError("Retour en arrière de l’horloge du journal de séance")
            if version:
                if version[0] != plan:
                    raise ValueError("Modification interdite d’une version figée")
                if previous[0] != t.version:
                    raise ValueError("Version de séance déjà remplacée")
                if previous[2] == body and (previous[3] or ticket is None):
                    return False
                prior = _load(plan, previous[2])
                if prior.terminal or prior.quote and prior.quote != watch.quote:
                    raise ValueError("Réactivation interdite · nouvelle analyse requise")
            else:
                db.execute(
                    "INSERT INTO session_versions VALUES (?,?,?,?)",
                    (*key, t.created.isoformat(), plan),
                )
            alert = watch.state == "alert"
            if alert and ticket is None:
                ticket = build_ticket(watch, now)
            detail = _dump(asdict(ticket)) if ticket else None
            db.execute(
                "INSERT INTO session_events(epic,version,at,state,reason,body,preview) "
                "VALUES (?,?,?,?,?,?,?)",
                (*key, now.isoformat(), watch.state, watch.reason, body, detail),
            )
            if alert:
                if (
                    not ticket.confirmed
                    or watch.alerted != now
                    or not watch.quote
                    or ticket.entry != (watch.quote.ask if t.side == "BUY" else watch.quote.bid)
                ):
                    raise ValueError("Ticket non contemporain de l’alerte")
                return bool(
                    db.execute(
                        "INSERT OR IGNORE INTO session_alerts VALUES (?,?,?,?)",
                        (*key, now.isoformat(), detail),
                    ).rowcount
                )
        return False

    def restore(self, now: datetime) -> dict[str, Watch]:
        """Une coupure invalide la série de clôtures et censure toute sortie non observée."""
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                "SELECT v.plan, e.body FROM session_events e JOIN session_versions v "
                "USING(epic,version) WHERE id IN (SELECT MAX(id) FROM session_events GROUP BY epic)"
            ).fetchall()
        restored = {}
        for plan, body in rows:
            before = _load(plan, body)
            after = advance(before, now, interruption=True)
            if after != before:
                self.save(after, now)
            restored[after.thesis.epic] = after
        return restored
