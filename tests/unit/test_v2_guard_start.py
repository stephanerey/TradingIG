"""Qt must stay responsive without exposing partially restored trading protections."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore


@pytest.mark.parametrize("from_watch", [False, True])
def test_v2_qt_updates_during_protection_restore(tmp_path, monkeypatch, from_watch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    store = SQLiteStore(tmp_path / "guard.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    journal.append(JournalEvent(
        "test-event", now, "demo_market_protection", "test-hold", "market-watch:demo-guard-v1",
        "US_TECH_100", {
            "title": "Synthetic hold", "kind": "CRITICAL", "sides": ["buy", "sell"],
            "start": now.isoformat(), "received": now.isoformat(),
            "end": (now + timedelta(minutes=5)).isoformat(),
        },
    ))
    runtime = SimpleNamespace(
        active_ig_connection=SimpleNamespace(
            current_account_id="fixture", environment=IGEnvironment.DEMO,
        ),
        generation_id=1,
    )
    controller = TradingWorkspaceController(runtime, journal)
    controller._timer.stop()
    controller.session_decisions = True
    guard = controller.demo_guard
    fixtures = TradingRuntime()
    header, scanner = fixtures.read_account_header(), fixtures.read_scanner()
    reading, release = Event(), Event()
    read = journal.latest_account_events

    def slow_read(*args, **kwargs):
        events = read(*args, **kwargs)
        reading.set()
        assert release.wait(2), "Qt could not process its events during the read"
        return events

    monkeypatch.setattr(journal, "latest_account_events", slow_read)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(guard.receive, (), now) if from_watch else pool.submit(guard.load, now)
        try:
            assert reading.wait(3)
            controller.set_scope(AccountTradingPreferences())
            controller.set_followed_epics(("TEST",))
            controller.set_evidence(header, scanner, ())
            controller.set_decision_advice(())
            controller.suspend()
            assert controller.paused and controller._scanner is scanner
            assert not controller.demo_reviews(now)
            assert not controller._ideas(controller._scope, now, worker=True)
            assert not future.done()
            # A second reader cannot observe any partial or empty context.
            if guard.lock.acquire(blocking=False):
                guard.lock.release()
                pytest.fail("Protection lock released before restore completed")
            QtCore.QTimer.singleShot(0, release.set)
            app.processEvents()
            assert release.is_set()
        finally:
            release.set()
            controller.close()
        future.result(timeout=3)
    holds, material, _ = guard.context("US_TECH_100", now)
    assert [p.key for p in holds] == ["test-hold"] and material == now
