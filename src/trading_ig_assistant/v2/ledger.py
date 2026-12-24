"""Journal V2 append-only, à côté du schéma V1. Aucune réécriture de la source."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path

from .capital import timestamp


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encode(obj):
    def default(value):
        if isinstance(value, datetime):
            return timestamp(value)
        if is_dataclass(value):
            return asdict(value)
        return str(value)

    return json.dumps(obj, default=default, ensure_ascii=False, sort_keys=True, allow_nan=False)


@contextmanager
def source(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


def inventory(path):
    """Fingerprint all V1 rows, including relationships, without exporting payloads."""
    with source(path) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != 7:
            raise ValueError("Schéma source incompatible")
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Intégrité SQLite insuffisante")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Lien V1 orphelin")
        manifest = {}
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if name.startswith("sqlite_"):
                continue
            table = name.replace('"', '""')
            h = hashlib.sha256()
            count = 0
            for row in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid'):
                count += 1
                h.update(encode(row).encode())
            manifest[name] = (count, h.hexdigest())
        expected = {
            "schema_migrations",
            "journal_events",
            "paper_session_snapshots",
            "market_ai_analyses",
            "market_facts",
            "market_candles",
            "market_data_events",
            "strategy_evaluations",
            "trade_proposals",
            "proposal_transitions",
            "proposal_correlations",
            "historical_market_contexts",
            "research_experiments",
            "research_results",
        }
        if not expected.issubset(manifest) or db.execute(
            "SELECT max(version) FROM schema_migrations"
        ).fetchone() != (7,):
            raise ValueError("Schéma source incomplet")
        return manifest


def backup(source_path, target):
    """SQLite online backup also captures committed WAL frames. Never overwrite."""
    target = Path(target)
    with target.open("xb"):
        pass
    with source(source_path) as db, closing(sqlite3.connect(target)) as dst:
        db.backup(dst, pages=256)
        if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Copie SQLite invalide")
    return target


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 2:
                columns = tuple(r[1] for r in db.execute("PRAGMA table_info(cycle)"))
                if columns != (
                    "n",
                    "scope",
                    "stamp",
                    "idea",
                    "revision",
                    "epic",
                    "attempt",
                    "stage",
                    "payload",
                    "event",
                ):
                    raise ValueError("Journal V2 non reconnu")
            if version not in (0, 2) or (
                not version
                and db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
            ):
                raise ValueError("Journal étranger ou version non prise en charge")
            db.execute("""CREATE TABLE IF NOT EXISTS cycle(
                n INTEGER PRIMARY KEY, scope TEXT NOT NULL, stamp TEXT NOT NULL,
                idea TEXT NOT NULL, revision TEXT NOT NULL, epic TEXT NOT NULL,
                attempt TEXT NOT NULL, stage TEXT NOT NULL,
                payload TEXT NOT NULL, event TEXT UNIQUE NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS cycle_account ON cycle(scope,stage,n)")
            for op in ("UPDATE", "DELETE"):
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS no_{op} BEFORE {op} ON cycle
                    BEGIN SELECT RAISE(ABORT,'journal immuable'); END""")
            db.execute("PRAGMA user_version=2")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def append(self, scope, at, stage, plan=None, attempt="", unique=None, **data):
        idea, rev, epic = (plan.plan_id, plan.revision, plan.epic) if plan else ("", "", "")
        row = (scope, timestamp(at), idea, rev, epic, attempt, stage, encode(data))
        event = digest(encode((scope, unique))) if unique else digest(encode(row))
        with self.transaction() as db:
            return (
                db.execute(
                    """INSERT INTO cycle
                (scope,stamp,idea,revision,epic,attempt,stage,payload,event)
                VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(event) DO NOTHING""",
                    (*row, event),
                ).rowcount
                == 1
            )

    def rows(self, scope, stages=(), limit=None):
        sql = "SELECT stamp,idea,revision,epic,attempt,stage,payload FROM cycle WHERE scope=?"
        args = [scope]
        if stages:
            sql += " AND stage IN (" + ",".join("?" for _ in stages) + ")"
            args.extend(stages)
        sql += " ORDER BY n DESC"
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        with source(self.path) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row) | {"payload": json.loads(row["payload"])} for row in db.execute(sql, args)
            ]

    def migrate(self, old):
        """On a V1 copy, register proof of parity and index legacy local proposals.
        Do not duplicate executions or replay events into the V2 state machine.
        """
        manifest = inventory(old)
        with source(old) as db:
            items = list(
                db.execute("""SELECT account_ref,instrument_id,proposal_id,
                created_at_utc FROM trade_proposals""")
            )
            latest = db.execute(
                "SELECT saved_at_utc,payload_json,payload_sha256 FROM paper_session_snapshots "
                "ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
        rows = []
        for account, epic, pid, at in items:
            scope = digest(account)
            payload = encode(
                dict(
                    contract=epic,
                    link=digest(pid),
                    reason="Ancienne proposition · reprise automatique interdite",
                )
            )
            rows.append(
                (
                    scope,
                    timestamp(datetime.fromisoformat(at)),
                    epic,
                    payload,
                    digest(encode((scope, ("ancienne", pid)))),
                )
            )
        if latest:
            at, body, checksum = latest
            if digest(body) != checksum:
                raise ValueError("Sauvegarde Paper altérée")
            for order in json.loads(body).get("pending_orders", ()):
                if order["state"] in {"cancelled", "expired", "executed", "failed"}:
                    continue
                intent = order["intent"]
                scope = digest(encode(intent["account"]))
                epic = intent["product_id"]
                link = digest(order["pending_id"])
                payload = encode(
                    dict(
                        contract=epic,
                        link=link,
                        previous=order["state"],
                        reason="Condition locale V1 suspendue · reprise automatique interdite",
                    )
                )
                rows.append(
                    (
                        scope,
                        timestamp(datetime.fromisoformat(at)),
                        epic,
                        payload,
                        digest(encode((scope, ("pending", link)))),
                    )
                )
        with self.transaction() as db:
            db.executemany(
                """INSERT INTO cycle(scope,stamp,idea,revision,epic,attempt,stage,payload,event)
                    VALUES (?,?,'','',?,'','v1-lecture',?,?)
                    ON CONFLICT(event) DO NOTHING""",
                rows,
            )
        return manifest


def historical_conditions(path, account_ref):
    """Lister les anciens suivis du compte sans charger de moteur d'exécution."""
    if not path or not Path(path).is_file():
        return ()
    old = []
    with source(path) as db:
        tables = {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "trade_proposals" in tables:
            rows = db.execute(
                """SELECT instrument_id,proposal_id,created_at_utc
                FROM trade_proposals WHERE account_ref=? ORDER BY sequence DESC LIMIT 50""",
                (account_ref,),
            )
            for epic, pid, stamp in rows:
                old.append((epic, pid, stamp, "Proposition de simulation V1 archivée"))
        if "paper_session_snapshots" in tables:
            row = db.execute("""SELECT saved_at_utc,payload_json,payload_sha256
                    FROM paper_session_snapshots ORDER BY sequence DESC LIMIT 1""").fetchone()
            if row:
                stamp, body, checksum = row
                if digest(body) != checksum:
                    raise ValueError("Instantané local V1 non vérifié")
                for order in json.loads(body).get("pending_orders", ()):
                    if order["state"] in {"cancelled", "expired", "executed", "failed"}:
                        continue
                    intent = order["intent"]
                    if intent["account"]["account_id"] == account_ref:
                        old.append(
                            (
                                intent["product_id"],
                                order["pending_id"],
                                stamp,
                                "Condition V1 suspendue · reprise automatique interdite",
                            )
                        )
    return tuple(
        dict(
            epic=epic,
            stamp=stamp,
            revision=digest(link),
            stage="Simulation V1",
            payload={"reason": reason},
        )
        for epic, link, stamp, reason in old
    )
