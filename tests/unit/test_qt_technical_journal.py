"""An instrument history lookup must never be awaited by a navigation click."""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import replace

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets
from test_technical_research_journal import _runtime_result

from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.qt_technical_journal import TechnicalJournalWriter
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.technical_research_journal import (
    TechnicalResearchJournalError,
    TechnicalResearchRecorder,
)
from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2


def _until(predicate):
    end = time.monotonic() + 5
    while not predicate() and time.monotonic() < end:
        QtTest.QTest.qWait(5)
    assert predicate()


def test_desktop_navigates_while_journal_is_locked_and_drains_on_close(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    runtime = TradingRuntime()
    store = SQLiteStore(tmp_path / "offline.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    entered, release = threading.Event(), threading.Event()
    calls = []

    class BlockedRecorder(TechnicalResearchRecorder):
        def record(self, result, *, environment, account_id):
            calls.append((threading.get_ident(), environment, account_id))
            entered.set()
            assert release.wait(10)
            return super().record(result, environment=environment, account_id=account_id)

    writer = TechnicalJournalWriter(BlockedRecorder(store, store_initialized=True))
    window = MainWindowV2(
        config=AppConfig(), config_path=tmp_path / "settings.json",
        facade=RuntimeUIFacade(runtime), trading_runtime=runtime,
        trading_controller=TradingWorkspaceController(runtime, journal),
        technical_writer=writer,
    )
    window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    window.show()
    try:
        app.processEvents()
        result = _runtime_result()
        writer.record(result, environment=IGEnvironment.DEMO, account_id="scope-a")
        _until(entered.is_set)
        writer.record(result, environment=IGEnvironment.LIVE, account_id="scope-b")
        times = []
        for key in ("positions", "orders", "macro", "history", "diagnostics", "dashboard"):
            start = time.perf_counter()
            QtCore.QTimer.singleShot(0, window.sidebar._buttons[key].click)
            _until(lambda key=key: window.router.current_key == key)
            assert window.stack.currentWidget().isVisible()
            times.append(round((time.perf_counter() - start) * 1000))
        print("Navigation with journal held (ms)", times)
        assert not journal.list_events()
        assert len(calls) == 1 and calls[0][0] != threading.get_ident()
        assert not window.close() and window.isVisible()
        release.set()
        _until(lambda: not window.isVisible())
        assert [call[1:] for call in calls] == [
            (IGEnvironment.DEMO, "scope-a"), (IGEnvironment.LIVE, "scope-b"),
        ]
        rows = journal.list_events()
        assert len(rows) == 6 and len({row.account_ref for row in rows}) == 2
        assert writer.close()
    finally:
        release.set()
        writer.close()
        writer.wait(5000)
        app.processEvents()
        window.close()


def test_writer_error_is_reported_without_stopping_or_replaying_the_next_batch():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    calls = []

    class Recorder:
        def record(self, result, *, environment, account_id):
            calls.append(account_id)
            if len(calls) == 1:
                raise TechnicalResearchJournalError("technical_journal.write_failed")

    writer = TechnicalJournalWriter(Recorder())
    errors = QtTest.QSignalSpy(writer.failed)
    done = QtTest.QSignalSpy(writer.ready_to_close)
    for account_id in ("first", "next"):
        writer.record(_runtime_result(), environment=IGEnvironment.DEMO, account_id=account_id)
    assert not writer.close()
    with pytest.raises(TechnicalResearchJournalError):
        writer.record(_runtime_result(), environment=IGEnvironment.DEMO, account_id="late")
    assert writer.wait(5000)
    app.processEvents()
    assert len(done) == len(errors) == 1 and calls == ["first", "next"]
    assert writer.close() and TechnicalJournalWriter(Recorder()).close()


def test_writer_distinguishes_failed_batch_price_and_sqlite_without_logging_data(tmp_path, caplog):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store = SQLiteStore(tmp_path / "confidential-name.sqlite")
    store.initialize()
    with store.connection() as connection:
        connection.execute(
            """CREATE TRIGGER reject_fixture BEFORE INSERT ON strategy_evaluations
               BEGIN SELECT RAISE(ABORT, 'confidential diagnostic'); END"""
        )
    repository = JournalEventRepository(store)
    writer = TechnicalJournalWriter(
        TechnicalResearchRecorder(store, store_initialized=True), price_journal=repository,
    )
    errors = QtTest.QSignalSpy(writer.failed)
    result = _runtime_result()
    duplicate = replace(result, batch=replace(result.batch, items=result.batch.items * 2))
    writer.record(duplicate, environment=IGEnvironment.DEMO, account_id="confidential-account")
    writer.record_price(JournalEvent(
        "confidential-id", result.batch.evaluated_at_utc, "invalid", "ref", "confidential-owner",
        payload={"confidential": "example"},
    ))
    writer.record(result, environment=IGEnvironment.DEMO, account_id="confidential-account")
    writer.close()
    assert writer.wait(5000)
    app.processEvents()
    assert len(errors) == 3 and not repository.list_events()
    prefix = "Technical journal write failed operation="
    assert [m for m in caplog.messages if m.startswith(prefix)] == [
        prefix + "scanner_batch category=duplicate_event sqlite_code=- failed_writes=1",
        prefix + "price_m1 category=invalid_data sqlite_code=- failed_writes=1",
        prefix + "scanner_batch category=sqlite_constraint "
        f"sqlite_code={sqlite3.SQLITE_CONSTRAINT_TRIGGER} failed_writes=2",
    ]
    assert "confidential" not in caplog.text and "IX.TEST.IP" not in caplog.text

