"""Closed CHART batches in the actual Qt event loop, with an offline runtime."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import perf_counter

import pytest
from test_gui_v2_selected_market_stream import _application, _runtime_with_catalogue

from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.domain.market_data import (
    Candle,
    ChartCandleUpdate,
    ChartPriceBasis,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.market_navigation import (
    INITIAL_IG_REFERENCE_EPICS,
    IGProductMarketBinding,
)
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.persistence.repositories import MarketCandleRepository, MarketCandleScope
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.scanner_runtime_batch_service import (
    ScannerRuntimeBatchResult,
    ScannerRuntimeBatchService,
)

START = datetime(2026, 11, 9, 14, 0, tzinfo=UTC)
NOW = START + timedelta(minutes=3)
EPICS = tuple(epic for _, epic in INITIAL_IG_REFERENCE_EPICS)
VARIANT = "TEST.VARIANT.CFD"


class _Recorder:
    def __init__(self) -> None:
        self.results: list[ScannerRuntimeBatchResult] = []

    def record(self, result, *, environment, account_id) -> None:
        assert environment is IGEnvironment.DEMO
        assert account_id == "DEMO-A"
        self.results.append(result)


def _setup(repository=None, *, preload=False):
    app = _application()
    runtime = _runtime_with_catalogue()
    runtime.publish_catalogue(build_catalogue_projection(
        generation_id=runtime.generation_id, query="", generated_at_utc=NOW,
        products=tuple(
            TradableProduct(epic, epic, ProductType.CASH_OR_DFB, currency="EUR",
                            asset_class=AssetClass.INDICES, status="TRADEABLE", expiry="-")
            for epic in (*EPICS, VARIANT, "TEST.UNRELATED.CFD")
        ),
    ))
    recorder = _Recorder()
    bindings = () if preload else (IGProductMarketBinding(
        product_epic=VARIANT, canonical_underlying_id=INITIAL_IG_REFERENCE_EPICS[0][0],
        reference_epic=EPICS[0], provenance=("fixture",),
    ),)
    controller = ScannerSessionController(
        runtime, IGProductMarketBindingRegistry(bindings), AppConfig(),
        reference_epics=EPICS, now_provider=lambda: NOW,
        market_candle_repository=repository, research_recorder=recorder,
    )
    if not preload:
        _ingest(controller, 0)
        _ingest(controller, 1)
    assert not recorder.results
    return app, runtime, controller, recorder.results


def _ingest(controller, minute, epics=EPICS):
    for epic in epics:
        controller.ingest_chart_update(ChartCandleUpdate(
            epic, "1MINUTE", int((START + timedelta(minutes=minute)).timestamp() * 1000),
            open=25000.0, high=25001.0, low=24999.0, close=25000.0, end_of_candle=True,
        ))


def test_complete_burst_publishes_immediately_once_and_archives_every_bar(tmp_path):
    store = SQLiteStore(tmp_path / "candles.sqlite")
    store.initialize()
    repository = MarketCandleRepository(store)
    app, runtime, controller, results = _setup(repository)
    _ingest(controller, 2)
    assert len(results) == 1
    _ingest(controller, 2)
    app.processEvents()
    assert len(results) == 1
    assert set(results[0].configured_product_epics) == {*EPICS, VARIANT}
    assert len(results[0].batch.items) == len(EPICS) + 1
    assert {item.preview.used_closed_candles for item in results[0].batch.items} == {2}
    assert {row.observed_candles for row in runtime.read_scanner().rows} == {2}
    for epic in EPICS:
        for basis in ChartPriceBasis:
            candles = repository.load_latest(MarketCandleScope(
                environment="demo", account_ref=opaque_ig_account_ref("DEMO-A"),
                source_epic=epic, price_basis=basis, resolution_seconds=60,
            ))
            assert [bar.timestamp for bar in candles] == [
                START + timedelta(minutes=i) for i in range(3)
            ]


def test_split_burst_only_scores_new_closes_and_uses_latest_watch(monkeypatch):
    app, runtime, controller, results = _setup()
    captured = []
    scan = ScannerRuntimeBatchService.scan

    def capture(self, **kwargs):
        captured.append((set(kwargs["watch_by_market"]), {p.epic for p in kwargs["products"]}))
        return scan(self, **kwargs)

    monkeypatch.setattr(ScannerRuntimeBatchService, "scan", capture)
    _ingest(controller, 2, EPICS[:2])
    assert not results
    market = INITIAL_IG_REFERENCE_EPICS[0][0]
    controller.set_market_watch_snapshot(MarketWatchSnapshot(
        True, False, False, (), (), sentiments=(
            score_market_sentiment(market, (), as_of_utc=NOW, calendar_covered=True),
        ),
    ))
    app.processEvents()
    assert captured == [({market}, {*EPICS[:2], VARIANT})]
    _ingest(controller, 2)
    app.processEvents()
    assert len(results) == 2
    assert set(results[-1].configured_product_epics) == set(EPICS[2:])
    assert {row.observed_candles for row in runtime.read_scanner().rows} == {2}


@pytest.mark.parametrize("drain", ["next_minute", "shutdown"])
def test_pending_batch_cannot_be_overtaken_or_drained_twice(drain):
    app, _, controller, results = _setup()
    _ingest(controller, 2, EPICS[:1])
    assert not results
    if drain == "next_minute":
        _ingest(controller, 3, EPICS[:1])
    else:
        controller.flush_pending_analysis()
        controller.flush_pending_analysis()
    assert len(results) == 1
    app.processEvents()
    assert [r.batch.items[0].preview.used_closed_candles for r in results] == (
        [2, 3] if drain == "next_minute" else [2]
    )


@pytest.mark.parametrize("change", ["reset", "generation", "account", "connection"])
def test_pending_batch_is_not_applied_to_another_session(change):
    app, runtime, controller, results = _setup()
    _ingest(controller, 2, EPICS[:1])
    connection = runtime.active_ig_connection
    if change == "reset":
        controller.reset_context()
    elif change == "generation":
        runtime.begin_generation()
    elif change == "account":
        connection.current_account_id = "DEMO-B"
    else:
        runtime.replace_ig_connection_for_legacy_migration(replace(connection))
    app.processEvents()
    controller.flush_pending_analysis()
    assert not results


@pytest.mark.parametrize("bars", [500, 10_000])
def test_five_markets_match_full_analysis(tmp_path, monkeypatch, bars):
    # Preload historical data in memory, retain real SQLite commits for each incoming M1.
    store = SQLiteStore(tmp_path / "long-history.sqlite")
    store.initialize()
    repository = MarketCandleRepository(store)
    archive = tuple(
        Candle(
            timestamp=START - timedelta(minutes=minute),
            open=price, high=price + 1, low=price - 1, close=price,
        )
        for minute in range(bars, 0, -1)
        for price in (Decimal(25000 + minute % 9),)
    )
    monkeypatch.setattr(repository, "load_latest", lambda scope: archive)
    app, runtime, controller, results = _setup(repository, preload=True)
    started = perf_counter()
    _ingest(controller, 0)
    elapsed = perf_counter() - started
    app.processEvents()
    assert len(results) == 1
    assert {item.product.epic for item in results[0].batch.items} == set(EPICS)
    assert {item.preview.used_closed_candles for item in results[0].batch.items} == {bars}
    snapshot = runtime.read_scanner()

    started = perf_counter()
    controller._run_analysis()
    full = perf_counter() - started
    assert results[1] == results[0]
    assert runtime.read_scanner() == snapshot
    print(f"5 EPIC × {bars} M1 · burst {elapsed*1000:.1f} ms · full scan {full*1000:.1f} ms")
