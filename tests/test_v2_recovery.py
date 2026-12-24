"""Parité V1 en utilisant SQLiteStore et le codec Paper sur données synthétiques."""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from tests.unit.test_paper_session import NOW, _submission
from trading_ig_assistant.app.config import AppConfig, save_config
from trading_ig_assistant.domain.journal import JournalEvent, PnlStatus
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.pending_orders import PendingTriggerType, SoftwarePendingOrder
from trading_ig_assistant.persistence.paper_session_codec import (
    decode_paper_session_state,
    encode_paper_session_state,
)
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    PaperSessionSnapshotRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.paper_session import PaperSessionService
from trading_ig_assistant.v2.ledger import Ledger, backup, inventory, source
from trading_ig_assistant.v2.recovery import audit, migrate, restore, snapshot, verify


def _legacy(folder):
    database = folder / "ancienne base #1.sqlite"
    config = folder / "config.json"
    log = folder / "historique.log.1"
    save_config(AppConfig(), config)
    log.write_text("Ancienne trace fictive, aucun accès externe\n", encoding="utf-8")
    store = SQLiteStore(database)
    store.initialize()
    clock = [NOW]
    paper = PaperSessionService(now_provider=lambda: clock[0])
    paper.submit(_submission("ordre-clôturé"))
    paper.process_market_quote(
        Quote(epic="PAPER.EUR.ONE", bid=105.0, offer=106.0, market_state="TRADEABLE"),
        observed_at_utc=NOW + timedelta(minutes=1),
    )
    clock[0] += timedelta(minutes=2)
    paper.submit(_submission("ordre-protégé", observed_at=clock[0], target="110"))
    pending = SoftwarePendingOrder(
        "attente",
        _submission("autre").ticket.intent,
        PendingTriggerType.CANDLE_CLOSE_ABOVE,
        D(102),
        None,
        D(0),
        0,
        NOW + timedelta(minutes=10),
        True,
    )
    paper.add_pending_order(pending)
    paper.arm_pending_order(pending.pending_id, clock[0])
    state = paper.checkpoint_state()
    PaperSessionSnapshotRepository(store).save(
        snapshot_id="paper",
        session_id=state.session_id,
        saved_at_utc=clock[0],
        payload=encode_paper_session_state(state),
    )
    journal = JournalEventRepository(store)
    journal.append_many(tuple(paper.events()))
    for i, amount in enumerate(("15.0001", "-1.10")):
        journal.append(
            JournalEvent(
                f"foreign{i}",
                clock[0],
                "SYNTHETIC_CLOSED",
                "C",
                "autre-compte",
                "CFD.USD",
                pnl_amount=D(amount),
                pnl_currency="USD",
                pnl_status=PnlStatus.REALIZED,
            )
        )
    when = NOW.isoformat()
    with store.connection() as db:
        db.execute(
            """INSERT INTO trade_proposals VALUES(
                    NULL,'PROPOSAL',?,'simulation','account','PAPER.EUR.ONE','old','s',?,'{}')""",
            (when, (NOW + timedelta(minutes=15)).isoformat()),
        )
        db.execute(
            """INSERT INTO proposal_transitions VALUES(
                    NULL,'t','PROPOSAL',?,NULL,'pending','[]','{}','r','o','p')""",
            (when,),
        )
        db.execute(
            """INSERT INTO proposal_correlations VALUES(
                    NULL,'link','PROPOSAL',?,'order','o','{}')""",
            (when,),
        )
    return database, config, log


def test_repeated_migration_and_restore(tmp_path):
    db, config, log = _legacy(tmp_path)
    bundle = tmp_path / "copie"
    index = tmp_path / "v2" / "cycles.sqlite"
    target = tmp_path / "restauration"
    initial = audit(db)
    assert len(initial["tables"]) == 14
    assert any(v.get("realized/USD") == "13.9001" for v in initial["money"].values())
    with source(db) as old:
        keys = old.execute(
            "SELECT DISTINCT account_ref,instrument_id FROM journal_events"
        ).fetchall()
    # Paper's pending-order stream and execution stream have different account keys.
    assert len(keys) == 3
    assert len(initial["dates"]) == len(initial["events"]) == len(keys)
    (latest,) = initial["latest_paper"].values()
    assert latest == {
        "pending_armed": 1,
        "positions_closed": 1,
        "positions_open": 1,
        "protected": 1,
    }
    manifest = snapshot(db, bundle, config=config, logs=(log,))
    assert manifest == verify(bundle) and manifest["legacy"] == initial
    assert "autre-compte" not in (bundle / "controle.json").read_text(encoding="utf-8")
    assert migrate(bundle, index) == 2
    assert migrate(bundle, index) == 2
    with source(index) as db2:
        rows = db2.execute("SELECT stage,payload FROM cycle").fetchall()
        assert all(r[0] == "v1-lecture" for r in rows)
        assert any("suspendue" in r[1] for r in rows)
    restored = restore(bundle, target)
    assert audit(db) == initial == audit(restored) == verify(bundle)["legacy"]
    assert log.read_bytes() == (target / "logs" / log.name).read_bytes()
    assert config.read_bytes() == (target / "config.json").read_bytes()
    original = SQLiteStore(db, read_only=True)
    reopened = SQLiteStore(restored, read_only=True)
    assert (
        JournalEventRepository(original).list_events()
        == JournalEventRepository(reopened).list_events()
    )
    previous = PaperSessionSnapshotRepository(original).latest()
    copied = PaperSessionSnapshotRepository(reopened).latest()
    assert decode_paper_session_state(previous.payload) == decode_paper_session_state(
        copied.payload
    )
    for attempt in (
        lambda: snapshot(db, bundle),
        lambda: restore(bundle, target),
        lambda: backup(db, db),
    ):
        with pytest.raises(FileExistsError):
            attempt()
    assert audit(db) == initial


def test_copy_with_wal_and_unsafe_paths(tmp_path):
    db, config, log = _legacy(tmp_path)
    bundle = tmp_path / "snapshot"
    with closing(sqlite3.connect(db)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute(
            """INSERT INTO journal_events VALUES(
            NULL,'last',?,'event','correlation','test',NULL,'{}',NULL,NULL,'unknown')""",
            (NOW.isoformat(),),
        )
        writer.commit()
        snapshot(db, bundle, config=config, logs=[log])
        assert verify(bundle)["legacy"] == audit(db)
    with pytest.raises(ValueError):
        migrate(bundle, bundle / "index.sqlite")
    manifest = bundle / "controle.json"
    payload = json.loads(manifest.read_text())
    payload["attachments"]["logs/../../foreign.log"] = "none"
    manifest.write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        restore(bundle, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_refuse_tampering_and_foreign_databases(tmp_path):
    db, config, log = _legacy(tmp_path)
    original = inventory(db)
    bundle = tmp_path / "bundle"
    snapshot(db, bundle, config=config, logs=[log])
    (bundle / "logs" / log.name).write_text("modifié", encoding="utf-8")
    with pytest.raises(ValueError):
        migrate(bundle, tmp_path / "index")
    assert not (tmp_path / "index").exists()
    foreign = tmp_path / "foreign.sqlite"
    with closing(sqlite3.connect(foreign)) as conn:
        conn.execute("PRAGMA user_version=2")
        conn.execute("CREATE TABLE unrelated(a INTEGER)")
    with pytest.raises(ValueError):
        Ledger(foreign)
    with pytest.raises(ValueError):
        snapshot(foreign, tmp_path / "copy")
    assert inventory(db) == original


def test_cli_round_trip(tmp_path):
    db, config, log = _legacy(tmp_path)
    bundle = tmp_path / "copy"
    cli = Path(__file__).resolve().parents[1] / "scripts" / "v2_recovery.py"
    for args in (
        ("snapshot", db, bundle, "--config", config, "--log", log),
        ("verify", bundle),
        ("migrate", bundle, tmp_path / "ledger.sqlite"),
        ("restore", bundle, tmp_path / "recovered"),
    ):
        result = subprocess.run([sys.executable, str(cli), *args], capture_output=True, timeout=20)
        assert result.returncode == 0
        assert b"autre-compte" not in result.stdout + result.stderr
