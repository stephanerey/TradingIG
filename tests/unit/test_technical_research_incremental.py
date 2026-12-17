"""Regression coverage for appending Scanner evidence without rescanning the journal."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from threading import Barrier

import pytest
from test_technical_research_journal import NOW, _runtime_result

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_scanner_service import MarketScannerFailure
from trading_ig_assistant.services.technical_research_journal import (
    TechnicalResearchJournalError,
    TechnicalResearchRecorder,
    technical_research_account_ref,
)

SCOPE = {"environment": IGEnvironment.DEMO, "account_id": "DEMO-SYNTHETIC"}
EPIC = "IX.TEST.IP"
UNAVAILABLE = "technical_analysis_unavailable"
RECOVERY = "technical_analysis_recovered"


def _failure(minute, *epics):
    original = _runtime_result()
    return replace(original, batch=replace(
        original.batch, items=(), evaluated_at_utc=NOW + timedelta(minutes=minute),
        failures=tuple(MarketScannerFailure(epic, "no candle") for epic in epics or (EPIC,)),
    ))


def _success(minute):
    original = _runtime_result()
    return replace(original, batch=replace(
        original.batch, failures=(), evaluated_at_utc=NOW + timedelta(minutes=minute),
    ))


def _unrelated(event_id):
    return JournalEvent(
        event_id, NOW, "other_event", "fixture", technical_research_account_ref(**SCOPE), EPIC,
    )


def _store(path):
    store = SQLiteStore(path)
    store.initialize()
    return store


def test_one_tail_lookup_for_all_epics_and_one_commit_per_scanner_batch(tmp_path, monkeypatch):
    store = _store(tmp_path / "synthetic.sqlite")
    events = JournalEventRepository(store)
    events.append_many(tuple(_unrelated(str(i)) for i in range(500)))
    recorder = TechnicalResearchRecorder(store, store_initialized=True)
    epics = tuple(f"IX.TEST{i}.IP" for i in range(20))
    statements = []
    connect = store.connection

    @contextmanager
    def observed():
        with connect() as connection:
            connection.set_trace_callback(lambda sql: statements.append(" ".join(sql.split())))
            yield connection

    monkeypatch.setattr(store, "connection", observed)
    assert recorder.record(_failure(1, *epics), **SCOPE).appended_events == 20
    first = [sql for sql in statements if "GROUP BY instrument_id" in sql]
    assert len(first) == 1 and "sequence > 0 AND sequence <= 500" in first[0]
    assert statements.index("BEGIN IMMEDIATE") > statements.index(first[0])
    statements.clear()
    result = recorder.record(_failure(2, *epics), **SCOPE)
    assert (result.appended_events, result.skipped_events) == (0, 20)
    tail = [sql for sql in statements if "GROUP BY instrument_id" in sql]
    assert len(tail) == 1 and "sequence > 500 AND sequence <= 520" in tail[0]
    with connect() as db:
        plan = db.execute("EXPLAIN QUERY PLAN " + tail[0]).fetchall()
    assert any("INTEGER PRIMARY KEY" in row["detail"] for row in plan)
    assert not any("SCAN journal_events" in row["detail"] for row in plan)
    statements.clear()
    assert recorder.record(_success(3), **SCOPE).appended_events == 2
    assert not any("GROUP BY instrument_id" in sql for sql in statements)
    assert sum("INSERT INTO strategy_evaluations" in sql for sql in statements) == 2
    assert statements.count("COMMIT") == 1
    assert recorder.record(_success(3), **SCOPE).appended_events == 0
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM strategy_evaluations").fetchone()[0] == 2


def test_interleaved_recorders_recover_exact_last_transition_and_isolate_accounts(tmp_path):
    store = _store(tmp_path / "synthetic.sqlite")
    first = TechnicalResearchRecorder(store, store_initialized=True)
    second = TechnicalResearchRecorder(store, store_initialized=True)
    other = {**SCOPE, "account_id": "SECOND-SYNTHETIC"}
    assert first.record(_failure(0), **SCOPE).appended_events == 1
    assert first.record(_failure(1), **SCOPE).skipped_events == 1
    assert second.record(_success(2), **SCOPE).appended_events == 3
    assert first.record(_failure(3), **SCOPE).appended_events == 1
    assert first.record(_failure(4), **other).appended_events == 1
    assert first.record(_failure(5), **SCOPE).skipped_events == 1
    assert second.record(_success(6), **SCOPE).appended_events == 1
    assert first.record(_success(7), **SCOPE).appended_events == 0
    transitions = [
        e for e in JournalEventRepository(store).list_events()
        if e.account_ref == technical_research_account_ref(**SCOPE)
        and e.event_type in (UNAVAILABLE, RECOVERY)
    ]
    assert [e.event_type for e in transitions] == [UNAVAILABLE, RECOVERY] * 2
    assert transitions[1].payload["previous_event_id"] == transitions[0].event_id
    assert transitions[3].payload["previous_event_id"] == transitions[2].event_id


def test_two_writers_that_observed_the_same_initial_state_emit_a_single_transition(
    tmp_path, monkeypatch,
):
    store = _store(tmp_path / "synthetic.sqlite")
    before_write = Barrier(2, timeout=5)
    read = JournalEventRepository._read_availability

    def concurrent_read(self, connection, *args):
        cursor = read(self, connection, *args)
        if not connection.in_transaction:
            before_write.wait()
        return cursor

    monkeypatch.setattr(JournalEventRepository, "_read_availability", concurrent_read)

    def record(minute):
        recorder = TechnicalResearchRecorder(store, store_initialized=True)
        return recorder.record(_failure(minute), **SCOPE)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(pool.map(record, (1, 2)))
    assert sorted((r.appended_events, r.skipped_events) for r in reports) == [(0, 1), (1, 0)]
    assert len(JournalEventRepository(store).list_events()) == 1


def test_replaced_database_with_same_tail_id_and_sequence_resets_previous_state(tmp_path):
    store = _store(tmp_path / "synthetic.sqlite")
    recorder = TechnicalResearchRecorder(store, store_initialized=True)
    recorder.record(_failure(1), **SCOPE)
    JournalEventRepository(store).append(_unrelated("same-tail"))
    assert recorder.record(_failure(2), **SCOPE).skipped_events == 1
    fresh = _store(tmp_path / "replacement.sqlite")
    JournalEventRepository(fresh).append_many((_unrelated("other"), _unrelated("same-tail")))
    fresh.path.replace(store.path)
    assert recorder.record(_failure(3), **SCOPE).appended_events == 1


def test_evaluation_failure_rolls_back_events_and_preserves_a_safe_retry(tmp_path, monkeypatch):
    store = _store(tmp_path / "synthetic.sqlite")
    recorder = TechnicalResearchRecorder(store, store_initialized=True)
    connect = store.connection

    @contextmanager
    def reject_evaluation():
        with connect() as connection:
            connection.set_authorizer(
                lambda _op, table, *_: (
                    sqlite3.SQLITE_DENY if table == "strategy_evaluations" else sqlite3.SQLITE_OK
                )
            )
            yield connection

    with monkeypatch.context() as patch:
        patch.setattr(store, "connection", reject_evaluation)
        with pytest.raises(TechnicalResearchJournalError):
            recorder.record(_runtime_result(), **SCOPE)
    assert JournalEventRepository(store).list_events() == ()
    assert recorder.record(_runtime_result(), **SCOPE).appended_events == 3


def test_in_place_restore_with_same_sequence_but_different_event_id_resets_cursor(tmp_path):
    store = _store(tmp_path / "synthetic.sqlite")
    recorder = TechnicalResearchRecorder(store, store_initialized=True)
    recorder.record(_failure(1), **SCOPE)
    assert recorder.record(_failure(2), **SCOPE).skipped_events == 1
    fresh = _store(tmp_path / "backup.sqlite")
    JournalEventRepository(fresh).append(_unrelated("different-tail"))
    with fresh.connection() as source, store.connection() as target:
        source.backup(target)
    assert recorder.record(_failure(3), **SCOPE).appended_events == 1


def test_repeated_and_new_evaluations_in_same_batch_do_not_mask_new_signal(tmp_path):
    store = _store(tmp_path / "synthetic.sqlite")
    recorder = TechnicalResearchRecorder(store, store_initialized=True)
    assert recorder.record(_success(1), **SCOPE).appended_events == 2
    result = _success(2)
    item, = result.batch.items
    repeated, new = item.preview.signals
    preview = replace(item.preview, signals=(repeated, replace(new, signal_id="new-signal")))
    batch = replace(result.batch, items=(replace(item, preview=preview),))
    report = recorder.record(replace(result, batch=batch), **SCOPE)
    assert (report.appended_events, report.skipped_events) == (1, 1)
    with store.connection() as conn:
        ids = conn.execute("SELECT signal_id FROM strategy_evaluations ORDER BY sequence")
        assert [row["signal_id"] for row in ids] == [
            "signal-warming", "signal-ready", "new-signal",
        ]
