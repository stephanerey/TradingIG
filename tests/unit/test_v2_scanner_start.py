"""Cold IG connection, using only a temporary SQLite archive and synthetic ticks."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from threading import Event, get_ident
from time import perf_counter

import pytest
from PyQt5 import QtCore, QtTest
from test_scanner_chart_batch import EPICS, NOW, START, _ingest, _setup

from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.qt_scan_queue import ScanQueue
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.domain.market_data import (
    Candle,
    ChartCandleUpdate,
    ChartPriceBasis,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.persistence.repositories import MarketCandleRepository, MarketCandleScope
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)

VARIANT = "IX.D.NASDAQ.IEN.IP"


@pytest.fixture
def cold(tmp_path):
    app, runtime, _, _ = _setup(preload=True)
    store = SQLiteStore(tmp_path / "local.sqlite")
    store.initialize()
    repo = MarketCandleRepository(store)
    queue = ScanQueue()
    scanner = ScannerSessionController(
        runtime,
        IGProductMarketBindingRegistry(()),
        AppConfig(),
        reference_epics=EPICS,
        now_provider=lambda: NOW,
        market_candle_repository=repo,
        scan_queue=queue,
    )
    failures = []
    scanner.history_queue.failed.connect(lambda: failures.append("archive"))
    queue.failed.connect(lambda: failures.append("scan"))
    try:
        yield app, runtime, scanner, repo, failures
    finally:
        _drain(scanner)
        app.processEvents()
        assert not failures


def _drain(scanner):
    scanner.history_queue.finish_after_event_loop()
    scanner.flush_pending_analysis()
    scanner._scan_queue.finish_after_event_loop()


def _scope(epic, basis):
    return MarketCandleScope(
        environment="demo",
        account_ref=opaque_ig_account_ref("DEMO-A"),
        source_epic=epic,
        price_basis=basis,
        resolution_seconds=60,
    )


def _delay(monkeypatch, repo):
    entered, release = Event(), Event()
    read, write = repo.load_latest, repo.append_closed
    calls = []

    def slow(scope, **kwargs):
        calls.append(("read", get_ident()))
        if not entered.is_set():
            entered.set()
            assert release.wait(5)
        return read(scope, **kwargs)

    def save(*args, **kwargs):
        calls.append(("write", get_ident()))
        return write(*args, **kwargs)

    monkeypatch.setattr(repo, "load_latest", slow)
    monkeypatch.setattr(repo, "append_closed", save)
    return entered, release, calls, read


def test_slow_initial_sql_keeps_gui_live_and_retains_every_closed_minute(cold, monkeypatch):
    app, runtime, scanner, repo, _ = cold
    owner = get_ident()
    entered, release, calls, read = _delay(monkeypatch, repo)
    ready = QtTest.QSignalSpy(scanner.history_queue.ready_to_close)
    try:
        _ingest(scanner, 0)
        assert entered.wait(1)
        _ingest(scanner, 1)
        _ingest(scanner, 2)
        _ingest(scanner, 2)
        clicked = []
        QtCore.QTimer.singleShot(0, lambda: clicked.append(get_ident()))
        app.processEvents()
        assert clicked == [owner] and not release.is_set()
        assert not scanner._candle_progress
        assert not scanner.history_queue.close()
    finally:
        release.set()
    assert ready.wait(8000)
    _drain(scanner)
    assert len(ready) == 1
    assert {t for _, t in calls}.isdisjoint({owner})
    assert {what for what, _ in calls} == {"read", "write"}
    assert {r.observed_candles for r in runtime.read_scanner().rows} == {2}
    for epic in EPICS:
        for basis in ChartPriceBasis:
            assert [b.timestamp for b in read(_scope(epic, basis))] == [
                START + timedelta(minutes=i) for i in range(3)
            ]


@pytest.mark.parametrize("change", ["same_account", "generation", "reset", "account"])
def test_obsolete_history_never_becomes_a_new_account_signal(cold, monkeypatch, change):
    app, runtime, scanner, repo, _ = cold
    entered, release, _, read = _delay(monkeypatch, repo)
    try:
        _ingest(scanner, 0, EPICS[:1])
        assert entered.wait(1)
        _ingest(scanner, 1, EPICS[:1])
        if change == "same_account":
            runtime.replace_ig_connection_for_legacy_migration(
                replace(runtime.active_ig_connection)
            )
        elif change == "generation":
            runtime.begin_generation()
        elif change == "reset":
            scanner.reset_context()
        else:
            runtime.active_ig_connection.current_account_id = "OTHER"
    finally:
        release.set()
    _drain(scanner)
    app.processEvents()
    assert not scanner._candle_progress
    assert len(read(_scope(EPICS[0], ChartPriceBasis.BID))) == 2


def test_exact_followed_product_keeps_its_own_stream_while_loading(cold, monkeypatch):
    app, runtime, scanner, repo, _ = cold
    scanner._config.set_followed_epics(IGEnvironment.DEMO, "DEMO-A", (VARIANT,))
    runtime.publish_catalogue(
        build_catalogue_projection(
            generation_id=runtime.generation_id,
            query=None,
            generated_at_utc=NOW,
            products=(
                TradableProduct(
                    VARIANT, VARIANT, ProductType.CASH_OR_DFB, asset_class=AssetClass.INDICES
                ),
            ),
        )
    )
    minutes = []
    scanner.contract_minutes.connect(lambda _, key, bars: minutes.append((key, bars)))
    entered, release, _, read = _delay(monkeypatch, repo)
    try:
        for i in range(3):
            scanner.ingest_product_chart_update(
                ChartCandleUpdate(
                    VARIANT,
                    "1MINUTE",
                    int((START + timedelta(minutes=i)).timestamp() * 1000),
                    open=100 + i,
                    high=101 + i,
                    low=99 + i,
                    close=100 + i,
                    end_of_candle=i < 2,
                )
            )
        assert entered.wait(1) and not minutes
    finally:
        release.set()
    _drain(scanner)
    app.processEvents()
    key, bars = minutes[-1]
    assert key == VARIANT and [b.close for b in bars] == [100, 101]
    assert len(read(_scope(VARIANT, ChartPriceBasis.BID))) == 2


def test_hydration_can_retry_after_sql_error(cold, monkeypatch):
    app, _, scanner, repo, failures = cold
    original = repo.load_latest

    def transient(scope, **kwargs):
        monkeypatch.setattr(repo, "load_latest", original)
        raise OSError("fixture")

    for basis in ChartPriceBasis:
        repo.append_closed(
            _scope(EPICS[0], basis),
            Candle(START, Decimal(10), Decimal(12), Decimal(9), Decimal(11)),
        )
    monkeypatch.setattr(repo, "load_latest", transient)
    _ingest(scanner, 1, EPICS[:1])
    _ingest(scanner, 2, EPICS[:1])
    _drain(scanner)
    app.processEvents()
    assert failures == ["archive"]
    failures.clear()
    bars = repo.load_latest(_scope(EPICS[0], ChartPriceBasis.BID))
    assert bars[0].timestamp == START and bars[-1].timestamp == START + timedelta(minutes=2)


def test_archive_150000_bars_does_not_run_on_ui(cold, monkeypatch):
    app, _, scanner, repo, _ = cold
    archive = tuple(
        Candle(
            START - timedelta(minutes=n),
            Decimal(25000),
            Decimal(25001),
            Decimal(24999),
            Decimal(25000),
        )
        for n in range(10_000, 0, -1)
    )
    owners = []

    def load(scope):
        owners.append(get_ident())
        return archive

    monkeypatch.setattr(repo, "load_latest", load)
    started = perf_counter()
    _ingest(scanner, 0)
    submit = perf_counter() - started
    _drain(scanner)
    app.processEvents()
    assert len(owners) == 15 and get_ident() not in owners
    assert len(scanner._candle_progress) == 5
    assert {count for stamp, count in scanner._candle_progress.values()} == {10_000}
    print(
        f"150 000 M1, Qt {1000 * submit:.1f} ms, scan en {perf_counter() - started:.3f} s"
    )
