"""Exercise the same asynchronous Scanner path as the desktop, without any service calls."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from threading import Event, get_ident
from time import perf_counter

import pytest
from PyQt5 import QtCore, QtTest
from test_scanner_chart_batch import EPICS, START, _ingest, _setup

from trading_ig_assistant.app.qt_scan_queue import ScanQueue
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.persistence.repositories import MarketCandleRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.scanner_runtime_batch_service import ScannerRuntimeBatchService


@pytest.mark.parametrize("change", ["none", "session", "reset", "account", "generation"])
def test_scanner_snapshot_never_mixes_minutes_or_accounts(monkeypatch, change):
    app, runtime, scanner, results = _setup()
    queue = ScanQueue()
    scanner._scan_queue = queue
    entered, release = Event(), Event()
    original = ScannerRuntimeBatchService.scan
    owner = get_ident()

    def hold(service, **kwargs):
        assert get_ident() != owner
        entered.set()
        assert release.wait(5)
        return original(service, **kwargs)

    monkeypatch.setattr(ScannerRuntimeBatchService, "scan", hold)
    try:
        _ingest(scanner, 2)
        assert entered.wait(1)
        _ingest(scanner, 3)
        clicked = []
        QtCore.QTimer.singleShot(0, lambda: clicked.append(True))
        app.processEvents()
        assert clicked and not results
        if change == "session":
            runtime.replace_ig_connection_for_legacy_migration(replace(runtime.active_ig_connection))
        elif change == "generation":
            runtime.begin_generation()
        elif change == "reset":
            scanner.reset_context()
        elif change == "account":
            runtime.active_ig_connection.current_account_id = "DEMO-B"
    finally:
        release.set()
        queue.finish_after_event_loop()
        app.processEvents()
    if change == "none":
        assert len(results) == 2
        for expected, result in enumerate(results, 2):
            assert {item.preview.used_closed_candles for item in result.batch.items} == {expected}
    else:
        assert not results


def test_large_scanner_batch_yields_to_gui_and_matches_synchronous_result(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "long-history.sqlite")
    store.initialize()
    repository = MarketCandleRepository(store)
    archive = tuple(
        Candle(
            timestamp=START - timedelta(minutes=minute),
            open=price, high=price + 1, low=price - 1, close=price,
        )
        for minute in range(10_000, 0, -1)
        for price in (Decimal(25000 + minute % 9),)
    )
    monkeypatch.setattr(repository, "load_latest", lambda scope: archive)
    app, runtime, scanner, results = _setup(repository, preload=True)
    queue = ScanQueue()
    scanner._scan_queue = queue
    finished = QtTest.QSignalSpy(queue.ready_to_close)
    started = perf_counter()
    _ingest(scanner, 0)
    submitted = perf_counter()
    assert not results and not queue.close()
    try:
        assert finished.wait(15000)
        elapsed = perf_counter() - started
        assert queue.close() and len(results) == 1
        snapshot = runtime.read_scanner()
        scanner._scan_queue = None
        scanner._run_analysis()
        assert results[0] == results[1] and runtime.read_scanner() == snapshot
        assert {item.product.epic for item in results[0].batch.items} == set(EPICS)
        print(f"5 × 10 000 M1 · GUI {(submitted-started)*1000:.1f} ms · "
              f"result {elapsed*1000:.1f} ms")
    finally:
        queue.finish_after_event_loop()
        app.processEvents()

