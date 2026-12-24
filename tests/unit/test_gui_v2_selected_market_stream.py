from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Thread

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC
from trading_ig_assistant.adapters.ig_rest import IGSession
from trading_ig_assistant.app import qt_scanner_session_controller
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.qt_market_stream_controller import (
    CatalogueMarketStreamController,
)
from trading_ig_assistant.app.qt_scanner_session_controller import (
    ScannerSessionController,
    _reference_analysis_registry,
)
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.ai_context import (
    AIAnalysisStatus,
    MarketAIAnalysis,
    MarketContextSnapshot,
)
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.macro_context import (
    DirectionalBias,
    EventRisk,
    MacroRibbonState,
    MarketRegime,
)
from trading_ig_assistant.domain.market_data import (
    AccountMetricsUpdate,
    ChartCandleUpdate,
    Quote,
)
from trading_ig_assistant.domain.market_navigation import (
    IGProductMarketBinding,
    initial_ig_reference_epics,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.technical_research_journal import (
    TechnicalResearchJournalError,
)


def _application() -> QtWidgets.QApplication:
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeRestAdapter:
    def __init__(self) -> None:
        self.session = IGSession(
            cst="fake-cst",
            security_token="fake-token",
            current_account_id="DEMO-A",
            lightstreamer_endpoint="https://stream.example.test",
        )


class FakeStreamAdapter:
    def __init__(self, sink: object) -> None:
        self.sink = sink
        self.started = 0
        self.subscriptions: list[list[str]] = []
        self.individual_market_subscriptions: list[list[str]] = []
        self.account_subscriptions = 0
        self.position_subscriptions = 0
        self.chart_subscriptions: list[tuple[list[str], str]] = []
        self.individual_chart_subscriptions: list[tuple[list[str], str]] = []
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def subscribe_markets(self, epics: list[str]) -> None:
        self.subscriptions.append(epics)

    def subscribe_markets_individually(self, epics: list[str]) -> None:
        self.individual_market_subscriptions.append(epics)

    def subscribe_account(self) -> None:
        self.account_subscriptions += 1

    def subscribe_positions(self) -> None:
        self.position_subscriptions += 1

    def subscribe_charts(self, epics: list[str], scale: str = "1MINUTE") -> None:
        self.chart_subscriptions.append((epics, scale))

    def subscribe_charts_individually(
        self, epics: list[str], scale: str = "1MINUTE"
    ) -> None:
        self.individual_chart_subscriptions.append((epics, scale))

    def stop(self) -> None:
        self.stopped += 1


def _runtime_with_catalogue(
    extra_products: int = 0,
    *,
    include_priority: bool = False,
) -> TradingRuntime:
    now = datetime(2026, 11, 9, 14, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    runtime.replace_ig_connection_for_legacy_migration(
        ActiveIGConnection(
            environment=IGEnvironment.DEMO,
            current_account_id="DEMO-A",
            accounts=[Account(account_id="DEMO-A", account_name="Demo")],
            adapter=FakeRestAdapter(),
        )
    )
    runtime.publish_catalogue(
        build_catalogue_projection(
            generation_id=runtime.generation_id,
            query="France 40",
            products=(
                TradableProduct(
                    epic="CS.D.CAC.CFD.IP",
                    name="France 40",
                    product_type=ProductType.CASH_OR_DFB,
                    asset_class=AssetClass.INDICES,
                    bid=8120.0,
                    offer=8121.0,
                ),
                TradableProduct(
                    epic="CS.D.DAX.CFD.IP",
                    name="Germany 40",
                    product_type=ProductType.CASH_OR_DFB,
                    asset_class=AssetClass.INDICES,
                ),
                *tuple(
                    TradableProduct(
                        epic=f"CS.D.TEST{index}.CFD.IP",
                        name=f"Test market {index}",
                        product_type=ProductType.CASH_OR_DFB,
                        asset_class=AssetClass.INDICES,
                    )
                    for index in range(extra_products)
                ),
                *(
                    (
                        TradableProduct(
                            epic="IX.D.NASDAQ.IFD.IP",
                            name="US Tech 100",
                            product_type=ProductType.CASH_OR_DFB,
                            asset_class=AssetClass.INDICES,
                        ),
                    )
                    if include_priority
                    else ()
                ),
            ),
            generated_at_utc=now,
        )
    )
    return runtime


@pytest.mark.parametrize("environment", (IGEnvironment.DEMO, IGEnvironment.LIVE))
def test_manual_demo_price_scope_is_independent_of_catalogue(environment: IGEnvironment) -> None:
    app = _application()
    now = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    generation = runtime.generation_id
    runtime.replace_ig_connection_for_legacy_migration(ActiveIGConnection(
        environment=environment,
        current_account_id="DEMO-A",
        accounts=[Account("DEMO-A", "Demo", account_type="CFD", currency="EUR")],
        adapter=FakeRestAdapter(),
    ))
    adapters: list[FakeStreamAdapter] = []

    def factory(_session: IGSession, _account: str, sink: object) -> FakeStreamAdapter:
        adapter = FakeStreamAdapter(sink)
        adapters.append(adapter)
        return adapter

    controller = CatalogueMarketStreamController(
        runtime, adapter_factory=factory, now_provider=lambda: now, manual_demo_enabled=True
    )
    controller.sync_scope((), 0)
    if environment == IGEnvironment.LIVE:
        assert not adapters
        assert runtime.read_manual_demo_quote(generation) is None
        return

    assert adapters[0].subscriptions == [[PILOT_EPIC]]
    price = Quote(
        PILOT_EPIC, bid=8000.0, offer=8001.0, timestamp_ms=int(now.timestamp() * 1000),
        raw={"DELAY": "0"},
    )
    adapters[0].sink.on_quote(price)
    app.processEvents()
    evidence = runtime.read_manual_demo_quote(generation)
    assert evidence is not None and evidence.bid == Decimal("8000")
    assert not runtime.read_catalogue().rows
    adapters[0].sink.on_quote(replace(price, raw={"DELAY": "1"}))
    app.processEvents()
    assert runtime.read_manual_demo_quote(generation) is None
    adapters[0].sink.on_quote(replace(price, raw={"DELAY": "unknown"}))
    app.processEvents()
    assert runtime.read_manual_demo_quote(generation) is None
    adapters[0].sink.on_quote(replace(price, raw={"CURRENCY0": "EUR"}))
    app.processEvents()
    assert runtime.read_manual_demo_quote(generation) is not None
    controller.stop()
    assert runtime.read_manual_demo_quote(generation) is None


def test_live_pilot_price_is_bound_to_the_owning_connection_and_stream() -> None:
    app = _application()
    now = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now, manual_live_enabled=True)
    generation = runtime.generation_id
    connection = ActiveIGConnection(
        IGEnvironment.LIVE, "DEMO-A", [Account("DEMO-A", "Fixture live", "CFD", "EUR")],
        FakeRestAdapter(),
    )
    runtime.replace_ig_connection_for_legacy_migration(connection)
    adapters: list[FakeStreamAdapter] = []

    def factory(_session: IGSession, _account: str, sink: object) -> FakeStreamAdapter:
        adapter = FakeStreamAdapter(sink)
        adapters.append(adapter)
        return adapter

    controller = CatalogueMarketStreamController(
        runtime, adapter_factory=factory, now_provider=lambda: now, manual_live_enabled=True,
    )
    controller.sync_scope((), 0)
    price = Quote(
        PILOT_EPIC, bid=8000.0, offer=8001.0, timestamp_ms=int(now.timestamp() * 1000),
        raw={"DELAY": "0"},
    )
    assert adapters[0].subscriptions == [[PILOT_EPIC]]
    adapters[0].sink.on_quote(price)
    app.processEvents()
    assert runtime.read_manual_live_quote(generation).bid == Decimal("8000")
    assert runtime.read_manual_demo_quote(generation) is None

    runtime.replace_ig_connection_for_legacy_migration(
        replace(connection, adapter=FakeRestAdapter())
    )
    adapters[0].sink.on_quote(price)
    app.processEvents()
    assert runtime.read_manual_live_quote(generation) is None
    controller.sync_scope((), 0)
    assert adapters[0].stopped == 1
    adapters[0].sink.on_quote(price)
    app.processEvents()
    assert runtime.read_manual_live_quote(generation) is None
    adapters[1].sink.on_quote(replace(price, bid=7998.0))
    app.processEvents()
    assert runtime.read_manual_live_quote(generation).bid == Decimal("7998")
    controller.stop()
    assert runtime.read_manual_live_quote(generation) is None


def test_catalogue_stream_subscribes_visible_scope_and_merges_quote() -> None:
    app = _application()
    runtime = _runtime_with_catalogue()
    adapters: list[FakeStreamAdapter] = []

    def factory(_session: IGSession, _account_id: str, sink: object) -> FakeStreamAdapter:
        adapter = FakeStreamAdapter(sink)
        adapters.append(adapter)
        return adapter

    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=factory,
        now_provider=lambda: datetime(2026, 11, 9, 14, 1, tzinfo=UTC),
    )

    controller.sync_scope(("CS.D.CAC.CFD.IP", "CS.D.DAX.CFD.IP"), 2)
    assert len(adapters) == 1
    assert adapters[0].started == 1
    assert adapters[0].account_subscriptions == 1
    assert adapters[0].subscriptions == [["CS.D.CAC.CFD.IP", "CS.D.DAX.CFD.IP"]]
    assert runtime.read_account_header().ig_stream_status == "connecting"

    adapters[0].sink.on_stream_status("SUBSCRIBED:PRICE")
    adapters[0].sink.on_quote(
        Quote(
            epic="CS.D.CAC.CFD.IP",
            bid=8124.5,
            offer=8125.5,
            percent_change=0.8,
            market_state="TRADEABLE",
            timestamp_ms=1_794_232_860_000,
        )
    )
    app.processEvents()

    snapshot = runtime.read_catalogue()
    assert snapshot.rows[0].bid is not None
    assert str(snapshot.rows[0].bid) == "8124.5"
    assert snapshot.rows[0].provenance.source == "ig-lightstreamer"
    assert snapshot.rows[1].provenance.source == "ig-rest-search-markets"
    assert runtime.read_account_header().ig_stream_status == "live"

    controller.stop()
    assert adapters[0].stopped == 1
    assert runtime.read_account_header().ig_stream_status == "disconnected"


def test_stream_waits_for_confirmed_connection_before_starting() -> None:
    _application()
    now = datetime(2026, 11, 9, 14, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    runtime.publish_catalogue(
        build_catalogue_projection(
            generation_id=runtime.generation_id,
            query="France 40",
            products=(
                TradableProduct(
                    epic="CS.D.CAC.CFD.IP",
                    name="France 40",
                    product_type=ProductType.CASH_OR_DFB,
                    asset_class=AssetClass.INDICES,
                ),
            ),
            generated_at_utc=now,
        )
    )
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        priority_epics=(),
    )
    runtime.replace_ig_connection_for_legacy_migration(
        ActiveIGConnection(
            environment=IGEnvironment.LIVE,
            current_account_id="LIVE-A",
            accounts=[Account(account_id="LIVE-A", account_name="Live")],
            adapter=FakeRestAdapter(),
        )
    )

    controller.track_epics(("CS.D.CAC.CFD.IP",))
    assert adapters == []

    controller.set_connection_ready(True)
    assert len(adapters) == 1
    assert adapters[0].subscriptions == [["CS.D.CAC.CFD.IP"]]


def test_inventory_refresh_does_not_expand_followed_price_scope() -> None:
    _application()
    runtime = _runtime_with_catalogue(extra_products=3)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        priority_epics=(),
    )

    controller.track_epics(("CS.D.CAC.CFD.IP",))
    controller.sync_inventory(runtime.read_catalogue())

    assert adapters[0].subscriptions == [["CS.D.CAC.CFD.IP"]]
    assert controller.subscribed_epics == ("CS.D.CAC.CFD.IP",)


def test_catalogue_stream_caps_scope_at_ig_default_and_ignores_unknown_epics() -> None:
    _application()
    runtime = _runtime_with_catalogue(extra_products=45)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
    )
    requested = tuple(row.epic for row in runtime.read_catalogue().rows) + ("UNKNOWN",)

    controller.sync_scope(requested, len(requested))

    assert len(adapters) == 1
    assert adapters[0].account_subscriptions == adapters[0].position_subscriptions == 1
    assert len(adapters[0].subscriptions[-1]) == 38
    assert "UNKNOWN" not in adapters[0].subscriptions[-1]


def test_position_notifications_only_reach_current_stream_on_gui_thread() -> None:
    from test_ig_streaming_adapter import FakeLightstreamerClient, FakeUpdate

    from trading_ig_assistant.adapters.ig_streaming import IGStreamingAdapter

    app = _application()
    runtime = _runtime_with_catalogue()
    clients = []

    def factory(session, account, sink):
        client = FakeLightstreamerClient("https://stream.example", "DEFAULT")
        clients.append(client)
        return IGStreamingAdapter(
            session=session, account_id=account, event_sink=sink, client_factory=lambda *_: client,
        )

    def send_update(client):
        trade, = (s for s in client.subscriptions if s.getItems() == ["TRADE:DEMO-A"])
        update = FakeUpdate(
            {"OPU": '{"status":"DELETED","dealId":"fixture","dealStatus":"ACCEPTED"}'},
            item_name="TRADE:DEMO-A",
        )
        sender = Thread(target=trade.getListeners()[0].onItemUpdate, args=(update,))
        sender.start()
        sender.join()

    controller = CatalogueMarketStreamController(runtime, adapter_factory=factory)
    seen = []
    controller.positions_changed.connect(lambda: seen.append(QtCore.QThread.currentThread()))
    epics = tuple(row.epic for row in runtime.read_catalogue().rows)
    controller.sync_scope(epics, len(epics))
    controller.sync_scope(epics[:1], 1)
    assert len(clients) == 1
    send_update(clients[0])
    assert not seen
    # Reconnect to the same account and generation before the event is delivered.
    controller.stop()
    controller.sync_scope(epics, len(epics))
    app.processEvents()
    assert not seen and len(clients) == 2
    send_update(clients[-1])
    app.processEvents()
    assert seen == [app.thread()]
    runtime.begin_generation()
    send_update(clients[-1])
    app.processEvents()
    assert len(seen) == 1
    controller.stop()


def test_unavailable_positions_stream_keeps_account_charts_and_prices(caplog) -> None:
    _application()
    runtime = _runtime_with_catalogue()
    adapters = []

    class Denied(FakeStreamAdapter):
        def subscribe_positions(self):
            raise RuntimeError("private-trade")

    controller = CatalogueMarketStreamController(
        runtime, adapter_factory=lambda session, account, sink: (
            adapters.append(Denied(sink)) or adapters[-1]
        ),
        chart_epics=("CHART.EPIC",),
    )
    errors = []
    controller.error.connect(errors.append)
    epics = tuple(row.epic for row in runtime.read_catalogue().rows)
    controller.sync_scope(epics, len(epics))
    active, = adapters
    assert active.account_subscriptions == 1 and active.chart_subscriptions
    assert active.subscriptions == [list(epics)] and not active.stopped
    assert not errors and "private-trade" not in caplog.text
    controller.stop()


def test_stream_controller_rejects_chart_scope_that_would_exceed_global_cap() -> None:
    with pytest.raises(ValueError, match="item budget"):
        CatalogueMarketStreamController(
            TradingRuntime(),
            chart_epics=tuple(f"CHART.{index}" for index in range(40)),
        )


def test_priority_reference_market_remains_subscribed_when_visible_scope_changes() -> None:
    _application()
    runtime = _runtime_with_catalogue(extra_products=1, include_priority=True)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        item_budget=3,
        priority_epics=("IX.D.NASDAQ.IFD.IP",),
    )
    coverage: list[tuple[str, int, int, int]] = []
    controller.coverage_changed.connect(
        lambda state, active, total, priority: coverage.append((state, active, total, priority))
    )

    controller.sync_scope(("CS.D.CAC.CFD.IP", "CS.D.DAX.CFD.IP"), 2)
    controller.sync_scope(("CS.D.TEST0.CFD.IP",), 1)

    assert adapters[0].subscriptions[0] == [
        "IX.D.NASDAQ.IFD.IP",
        "CS.D.CAC.CFD.IP",
        "CS.D.DAX.CFD.IP",
    ]
    assert adapters[0].subscriptions[1] == [
        "IX.D.NASDAQ.IFD.IP",
        "CS.D.TEST0.CFD.IP",
    ]
    assert coverage[-1][1:] == (2, 1, 1)


def test_open_paper_product_is_protected_ahead_of_visible_catalogue_scope() -> None:
    _application()
    runtime = _runtime_with_catalogue()
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        item_budget=1,
        priority_epics=(),
    )

    controller.sync_scope(("CS.D.DAX.CFD.IP",), 1)
    controller.protect_epics(("CS.D.CAC.CFD.IP",))

    assert adapters[0].subscriptions[0] == ["CS.D.DAX.CFD.IP"]
    assert adapters[0].subscriptions[1] == ["CS.D.CAC.CFD.IP"]
    assert controller.subscribed_epics == ("CS.D.CAC.CFD.IP",)


def test_followed_product_is_prioritized_independently_from_open_simulation() -> None:
    _application()
    runtime = _runtime_with_catalogue()
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        item_budget=2,
        priority_epics=(),
    )

    controller.sync_scope(("CS.D.DAX.CFD.IP",), 1)
    controller.protect_epics(("CS.D.CAC.CFD.IP",))
    controller.track_epics(("CS.D.DAX.CFD.IP",))

    assert controller.subscribed_epics == (
        "CS.D.CAC.CFD.IP",
        "CS.D.DAX.CFD.IP",
    )
    assert adapters[0].subscriptions[-1] == [
        "CS.D.CAC.CFD.IP",
        "CS.D.DAX.CFD.IP",
    ]


def test_followed_exact_product_keeps_price_stream_when_it_is_also_a_chart_reference() -> None:
    _application()
    runtime = _runtime_with_catalogue(include_priority=True)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        priority_epics=(),
        chart_epics=("IX.D.NASDAQ.IFD.IP",),
    )

    controller.track_epics(("IX.D.NASDAQ.IFD.IP",))
    controller.sync_scope(("CS.D.CAC.CFD.IP",), 1)

    assert adapters[0].chart_subscriptions[-1] == (
        ["IX.D.NASDAQ.IFD.IP"],
        "1MINUTE",
    )
    assert "IX.D.NASDAQ.IFD.IP" in adapters[0].subscriptions[-1]


_NASDAQ_FOLLOWED = "IX.D.NASDAQ.IEN.IP"
_NASDAQ_REFERENCE = "IX.D.NASDAQ.IFD.IP"
_PRICE_TIME = datetime(2026, 12, 17, 7, 20, tzinfo=UTC)


def _plans_stream(
    *, references: tuple[str, ...] = (_NASDAQ_REFERENCE,),
    products: tuple[str, ...] = (_NASDAQ_FOLLOWED,),
    price_capacity: int = 39,
):
    runtime = _runtime_with_catalogue()
    runtime.publish_catalogue(build_catalogue_projection(
        generation_id=runtime.generation_id, query=None, generated_at_utc=_PRICE_TIME,
        products=tuple(
            TradableProduct(epic, epic, ProductType.CASH_OR_DFB, asset_class=AssetClass.INDICES)
            for epic in products
        ),
    ))
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        now_provider=lambda: _PRICE_TIME,
        chart_epics=references, plan_price_epics=references,
        item_budget=price_capacity,
    )
    coverage = []
    controller.reference_coverage.connect(coverage.append)
    return runtime, controller, adapters, coverage


def test_broker_positions_keep_exact_price_after_unfollowing_without_restarting():
    _application()
    products = (_NASDAQ_FOLLOWED, _NASDAQ_REFERENCE)
    _, controller, adapters, _ = _plans_stream(products=products)
    exact, advisory = [], []
    controller.quote_received.connect(exact.append)
    controller.reference_price.connect(advisory.append)
    controller.track_epics(products)
    controller.set_position_epics((_NASDAQ_REFERENCE,))
    controller.track_epics((_NASDAQ_FOLLOWED,))
    assert adapters[0].subscriptions == [list(products)]
    tick = Quote(_NASDAQ_REFERENCE, 123, 124, timestamp_ms=int(_PRICE_TIME.timestamp() * 1000))
    adapters[0].sink.on_quote(tick)
    assert exact == [tick] and not advisory
    controller.set_position_epics(())
    adapters[0].sink.on_quote(tick)
    assert exact == [tick] and advisory == [tick]
    assert adapters[0].subscriptions == [list(products)]
    controller.stop()


@pytest.mark.parametrize("include_ifd", [False, True])
def test_plans_nasdaq_ien_and_ifd_have_separate_price_and_chart_routes(include_ifd) -> None:
    app = _application()
    products = (_NASDAQ_FOLLOWED, _NASDAQ_REFERENCE) if include_ifd else (_NASDAQ_FOLLOWED,)
    runtime, controller, adapters, coverage = _plans_stream(products=products)
    exact, advisory, charts = [], [], []
    controller.quote_received.connect(exact.append)
    controller.reference_price.connect(advisory.append)
    controller.chart_update_received.connect(charts.append)
    controller.track_epics((_NASDAQ_FOLLOWED,))
    controller.sync_scope(products, len(products))
    assert adapters[0].subscriptions == [[_NASDAQ_FOLLOWED, _NASDAQ_REFERENCE]]
    assert adapters[0].chart_subscriptions == [([_NASDAQ_REFERENCE], "1MINUTE")]
    assert coverage[-1] == {_NASDAQ_REFERENCE: ("demandé", "demandé")}

    sink = adapters[0].sink
    now_ms = int(_PRICE_TIME.timestamp() * 1000)
    followed = Quote(_NASDAQ_FOLLOWED, 26567.4, 26569.9, timestamp_ms=now_ms)
    sink.on_quote(followed)
    for remaining in range(120, 0, -1):
        sink.on_chart(ChartCandleUpdate(
            _NASDAQ_REFERENCE, "1MINUTE", timestamp_ms=now_ms - remaining * 60_000,
            close=26000.0, end_of_candle=True,
            raw={"BID_CLOSE": "25999", "OFR_CLOSE": "26001"},
        ))
    app.processEvents()
    assert len(charts) == 120
    assert exact == [followed]
    assert advisory == []  # neither the watched price nor 120 two-sided CHARTs are IFD PRICE
    scanner, catalogue = runtime.read_scanner(), runtime.read_catalogue()
    reference = Quote(_NASDAQ_REFERENCE, 26580.0, 26584.0, timestamp_ms=now_ms)
    sink.on_quote(reference)
    app.processEvents()
    assert advisory == [reference] and exact == [followed]
    assert runtime.read_scanner() == scanner and runtime.read_catalogue() == catalogue
    execution = runtime.read_scanner_cfd_quote
    args = runtime.generation_id, runtime.active_ig_connection
    assert execution(*args, _NASDAQ_FOLLOWED, "USD").bid == Decimal("26567.4")
    assert execution(*args, _NASDAQ_REFERENCE, "USD") is None
    controller.stop()
    assert coverage[-1] == {_NASDAQ_REFERENCE: ("interrompu", "interrompu")}


@pytest.mark.parametrize("capacity", [39, 2])
def test_plans_stream_caps_shared_account_price_chart_budget_and_reports_missing_slots(
    capacity: int,
) -> None:
    app = _application()
    refs = initial_ig_reference_epics()
    products = (_NASDAQ_FOLLOWED,) + tuple(f"PRODUCT.{index}" for index in range(45))
    _, controller, adapters, coverage = _plans_stream(
        products=products, references=refs, price_capacity=capacity,
    )
    counts = []
    controller.coverage_changed.connect(lambda *args: counts.append(args))
    controller.track_epics((_NASDAQ_FOLLOWED,))
    app.processEvents()
    requested = min(1 + len(refs), capacity)
    assert counts[-1][1:] == (requested + len(refs), 0, requested + len(refs))
    controller.sync_scope(products, len(products))
    prices = adapters[0].subscriptions[-1]
    charts, scale = adapters[0].chart_subscriptions[-1]
    assert charts == list(refs) and scale == "1MINUTE"
    assert adapters[0].position_subscriptions == 1
    assert 2 + len(prices) + len(charts) <= 40
    assert len(set(prices)) == len(prices) == min(capacity, 38 - len(refs))
    assert prices[:requested] == [_NASDAQ_FOLLOWED, *refs[:requested - 1]]
    assert coverage[-1] == {
        epic: ("demandé" if epic in prices else "hors abonnement", "demandé")
        for epic in refs
    }
    controller.stop()


@pytest.mark.parametrize("price_error", ["21 Invalid group", "-1 Insufficient permissions"])
def test_plans_distinguish_denied_references_and_reject_late_ticks(price_error: str) -> None:
    app = _application()
    refs = (_NASDAQ_REFERENCE, "CC.D.CL.UEF.IP")
    _, controller, adapters, coverage = _plans_stream(references=refs)
    advisory, charts = [], []
    controller.reference_price.connect(advisory.append)
    controller.chart_update_received.connect(charts.append)
    controller.track_epics((_NASDAQ_FOLLOWED,))
    sink = adapters[0].sink
    sink.on_stream_error(f"Subscription error for PRICE: {price_error}")
    sink.on_stream_error(f"Subscription error for PRICE:{refs[0]}: {price_error}")
    sink.on_stream_error(
        "Subscription error for CHART:2-markets:1MINUTE: -1 Insufficient permissions"
    )
    sink.on_stream_error(
        f"Subscription error for CHART:{refs[1]}:1MINUTE: -1 Insufficient permissions"
    )
    app.processEvents()
    assert adapters[0].individual_market_subscriptions == [[_NASDAQ_FOLLOWED, *refs]]
    assert coverage[-1] == {refs[0]: ("refusé", "demandé"), refs[1]: ("demandé", "refusé")}
    for epic in refs:
        sink.on_quote(Quote(epic, 1, 2, timestamp_ms=int(_PRICE_TIME.timestamp() * 1000)))
        sink.on_chart(ChartCandleUpdate(epic, "1MINUTE", timestamp_ms=1_794_233_000_000, close=1))
    app.processEvents()
    assert [price.epic for price in advisory] == [refs[1]]
    assert [chart.epic for chart in charts] == [refs[0]]
    controller.stop()


def test_plans_single_chart_denial_preserves_exact_followed_price() -> None:
    app = _application()
    runtime, controller, adapters, coverage = _plans_stream(products=(_NASDAQ_REFERENCE,))
    controller.track_epics((_NASDAQ_REFERENCE,))
    sink = adapters[0].sink
    price = Quote(_NASDAQ_REFERENCE, 26580, 26581, timestamp_ms=int(_PRICE_TIME.timestamp() * 1000))
    sink.on_quote(price)
    args = runtime.generation_id, runtime.active_ig_connection, _NASDAQ_REFERENCE, "USD"
    assert runtime.read_scanner_cfd_quote(*args) is not None
    sink.on_stream_error(
        f"Subscription error for CHART:{_NASDAQ_REFERENCE}:1MINUTE: -1 Insufficient permissions"
    )
    app.processEvents()
    assert coverage[-1][_NASDAQ_REFERENCE] == ("demandé", "refusé")
    assert runtime.read_scanner_cfd_quote(*args) is not None
    controller.stop()


def test_plans_ignore_old_bridge_even_if_connection_replaced_in_same_generation() -> None:
    app = _application()
    runtime, controller, adapters, coverage = _plans_stream()
    advisory, charts = [], []
    controller.reference_price.connect(advisory.append)
    controller.chart_update_received.connect(charts.append)
    controller.track_epics((_NASDAQ_FOLLOWED,))
    old_sink = adapters[0].sink
    old_sink.on_stream_error("Subscription error for PRICE: 21 Invalid group")
    old_sink.on_stream_error(f"Subscription error for PRICE:{_NASDAQ_REFERENCE}: 21 Invalid group")
    assert coverage[-1][_NASDAQ_REFERENCE][0] == "refusé"
    price = Quote(_NASDAQ_REFERENCE, 26580, 26581, timestamp_ms=int(_PRICE_TIME.timestamp() * 1000))
    chart = ChartCandleUpdate(_NASDAQ_REFERENCE, "1MINUTE", timestamp_ms=price.timestamp_ms)

    def send_ticks(sink):
        sink.on_quote(price)
        sink.on_chart(chart)
        if sink is old_sink:
            sink.on_stream_status("DISCONNECTED")
            sink.on_stream_error("Subscription error for PRICE: 21 Invalid group")

    # Queue actual worker events on Qt, then reconnect before delivery.
    old_worker = Thread(target=send_ticks, args=(old_sink,))
    old_worker.start()
    old_worker.join()
    runtime.replace_ig_connection_for_legacy_migration(
        replace(runtime.active_ig_connection, adapter=FakeRestAdapter())
    )
    controller.track_epics((_NASDAQ_FOLLOWED,))
    assert adapters[0].stopped == 1
    assert adapters[1].subscriptions == [[_NASDAQ_FOLLOWED, _NASDAQ_REFERENCE]]
    app.processEvents()
    assert not charts and not advisory
    assert not adapters[1].individual_market_subscriptions
    assert coverage[-1][_NASDAQ_REFERENCE] == ("demandé", "demandé")
    new_worker = Thread(target=send_ticks, args=(adapters[1].sink,))
    new_worker.start()
    new_worker.join()
    app.processEvents()
    assert charts == [chart] and advisory == [price]
    controller.stop()


def test_unfollowing_exact_price_keeps_plans_without_stale_execution_evidence() -> None:
    app = _application()
    runtime, controller, adapters, _ = _plans_stream(products=(_NASDAQ_REFERENCE,))
    exact, advisory = [], []
    controller.quote_received.connect(exact.append)
    controller.reference_price.connect(advisory.append)
    controller.track_epics((_NASDAQ_REFERENCE,))
    sink = adapters[0].sink
    price = Quote(_NASDAQ_REFERENCE, 26580, 26581, timestamp_ms=int(_PRICE_TIME.timestamp() * 1000))
    sink.on_quote(price)
    app.processEvents()
    args = runtime.generation_id, runtime.active_ig_connection, _NASDAQ_REFERENCE, "USD"
    assert runtime.read_scanner_cfd_quote(*args) is not None
    controller.track_epics(())
    updated = replace(price, bid=26579)
    sink.on_quote(updated)
    app.processEvents()
    assert exact == [price] and advisory == [updated]
    assert runtime.read_scanner_cfd_quote(*args) is None
    controller.stop()


def test_account_stream_tick_updates_header_and_dashboard() -> None:
    app = _application()
    runtime = _runtime_with_catalogue()
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        now_provider=lambda: datetime(2026, 11, 9, 14, 2, tzinfo=UTC),
    )
    controller.sync_scope(("CS.D.CAC.CFD.IP",), 1)
    # The production connection projection supplies currency-bearing REST values.
    from trading_ig_assistant.app.projections.account_projection import (
        build_account_header_projection,
    )

    runtime.publish_account_header(
        build_account_header_projection(
            generation_id=runtime.generation_id,
            account=Account(
                account_id="DEMO-A",
                account_name="Demo",
                currency="EUR",
                balance=10000.0,
            ),
            environment="demo",
            execution_mode="PAPER",
            open_positions_count=0,
            rest_status="connected",
            stream_status="connecting",
            ai_status="not_configured",
            generated_at_utc=datetime(2026, 11, 9, 14, 0, tzinfo=UTC),
        )
    )
    adapters[0].sink.on_account_metrics(
        AccountMetricsUpdate(
            account_id="DEMO-A",
            funds=10020.0,
            available_to_deal=9270.0,
            profit_loss=20.0,
            margin=750.0,
            equity=10020.0,
        )
    )
    app.processEvents()

    header = runtime.read_account_header()
    dashboard = runtime.read_dashboard()
    assert header.equity is not None and str(header.equity.value) == "10020.0"
    assert header.equity.provenance.source == "ig-lightstreamer-account"
    assert header.available_funds is not None
    assert dashboard.equity == header.equity
    assert dashboard.account_profit_loss == header.account_profit_loss


def test_reference_chart_items_share_budget_without_creating_an_exact_catalogue_price() -> None:
    app = _application()
    runtime = _runtime_with_catalogue(include_priority=True)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        item_budget=39,
        priority_epics=("IX.D.NASDAQ.IFD.IP",),
        chart_epics=("IX.D.NASDAQ.IFD.IP",),
        now_provider=lambda: datetime(2026, 11, 9, 14, 3, tzinfo=UTC),
    )
    chart_updates: list[ChartCandleUpdate] = []
    quotes: list[Quote] = []
    controller.chart_update_received.connect(chart_updates.append)
    controller.quote_received.connect(quotes.append)

    controller.sync_scope(tuple(row.epic for row in runtime.read_catalogue().rows), 3)

    assert adapters[0].chart_subscriptions == [(["IX.D.NASDAQ.IFD.IP"], "1MINUTE")]
    assert "IX.D.NASDAQ.IFD.IP" not in adapters[0].subscriptions[-1]
    original_catalogue = runtime.read_catalogue()
    update = ChartCandleUpdate(
        epic="IX.D.NASDAQ.IFD.IP",
        interval="1MINUTE",
        timestamp_ms=1_794_233_000_000,
        close=25011.0,
        raw={
            "BID_CLOSE": "25010",
            "OFR_CLOSE": "25012",
            "DAY_NET_CHG_MID": "198.5",
            "DAY_PERC_CHG_MID": "0.8",
        },
    )
    adapters[0].sink.on_chart(update)
    app.processEvents()

    assert runtime.read_catalogue() == original_catalogue
    row = next(
        row for row in runtime.read_scanner().rows if row.reference_epic == "IX.D.NASDAQ.IFD.IP"
    )
    assert str(row.bid) == "25010.0"
    assert str(row.offer) == "25012.0"
    assert str(row.net_change) == "198.5"
    assert str(row.percent_change) == "0.8"
    assert row.reference_chart_provenance is not None
    assert chart_updates == [update]
    assert quotes == []

    adapters[0].sink.on_chart(replace(update, raw={"BID_CLOSE": "25300"}))
    app.processEvents()
    single_side = next(
        row for row in runtime.read_scanner().rows if row.reference_epic == update.epic
    )
    assert single_side.bid == Decimal("25300.0") and single_side.offer is None

    exact_price = Quote(update.epic, 25110.0, 25112.0, timestamp_ms=update.timestamp_ms)
    assert runtime.publish_live_catalogue_quote(
        generation_id=runtime.generation_id, quote=exact_price,
        received_at_utc=datetime(2026, 11, 9, 14, 3, tzinfo=UTC),
    )
    catalogue = runtime.read_catalogue()
    adapters[0].sink.on_chart(replace(update, raw={"BID_CLOSE": "25300"}))
    app.processEvents()
    assert runtime.read_catalogue() == catalogue
    after_reference = next(
        row for row in runtime.read_scanner().rows if row.reference_epic == update.epic
    )
    assert after_reference.bid == Decimal("25110.0")
    assert after_reference.offer == Decimal("25112.0")
    assert after_reference.quote_provenance.scope == f"ig-stream:{update.epic}"
    assert after_reference.reference_chart_provenance is not None
    assert quotes == []

    assert runtime.mark_catalogue_stream_stale(
        generation_id=runtime.generation_id, epics=frozenset({update.epic}),
        received_at_utc=datetime(2026, 11, 9, 14, 3, tzinfo=UTC),
        reason_code="STREAM_SCOPE_RELEASED",
    )
    assert runtime.publish_catalogue(original_catalogue)
    released = next(
        row for row in runtime.read_scanner().rows if row.reference_epic == update.epic
    )
    assert released.bid == Decimal("25110.0")
    assert released.quote_provenance.availability is Availability.STALE


def test_reference_chart_updates_scanner_when_live_catalogue_has_no_reference_product() -> None:
    app = _application()
    runtime = _runtime_with_catalogue()
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        chart_epics=("IX.D.NASDAQ.IFD.IP",),
        now_provider=lambda: datetime(2026, 11, 10, 12, 30, tzinfo=UTC),
    )
    controller.sync_scope(tuple(row.epic for row in runtime.read_catalogue().rows), 2)

    adapters[0].sink.on_chart(
        ChartCandleUpdate(
            epic="IX.D.NASDAQ.IFD.IP",
            interval="1MINUTE",
            timestamp_ms=1_794_309_000_000,
            close=27840.0,
            raw={
                "BID_CLOSE": "27839",
                "OFR_CLOSE": "27841",
                "DAY_OPEN_MID": "27700",
            },
        )
    )
    app.processEvents()

    row = next(
        row
        for row in runtime.read_scanner().rows
        if row.reference_epic == "IX.D.NASDAQ.IFD.IP"
    )
    assert str(row.bid) == "27839.0"
    assert str(row.offer) == "27841.0"
    assert str(row.net_change) == "140.0"
    assert row.percent_change is not None
    assert round(float(row.percent_change), 4) == pytest.approx(0.5054)
    assert row.quote_provenance.reason_codes == ("LIVE_REFERENCE_CHART_QUOTE",)

    runtime.publish_live_catalogue_quote(
        generation_id=runtime.generation_id,
        quote=Quote(
            epic="CS.D.CAC.CFD.IP",
            bid=8124.0,
            offer=8125.0,
            percent_change=0.8,
        ),
        received_at_utc=datetime(2026, 11, 10, 12, 31, tzinfo=UTC),
    )
    retained = next(
        row
        for row in runtime.read_scanner().rows
        if row.reference_epic == "IX.D.NASDAQ.IFD.IP"
    )
    assert retained.bid == row.bid
    assert retained.offer == row.offer
    assert retained.net_change == row.net_change
    assert retained.percent_change == row.percent_change
    assert retained.quote_provenance == row.quote_provenance


def test_watchlist_clears_session_candles_on_environment_or_account_change() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    assert app is not None
    page = WatchlistPage(LanguageManager("fr_FR"), "DEMO")
    update = ChartCandleUpdate(
        epic="IX.D.NASDAQ.IFD.IP",
        interval="1MINUTE",
        timestamp_ms=1_794_309_000_000,
        close=27840.0,
    )
    page.apply_chart_update(update)
    assert page._chart_updates == {"IX.D.NASDAQ.IFD.IP": [update]}

    page.set_environment("LIVE")
    assert page._chart_updates == {}
    page.apply_chart_update(update)
    page.set_environment("LIVE")
    assert page._chart_updates == {}
    page.close()


def test_live_grouped_chart_permission_error_retries_each_market_once() -> None:
    app = _application()
    runtime = _runtime_with_catalogue(include_priority=True)
    adapters: list[FakeStreamAdapter] = []
    chart_epics = ("IX.D.NASDAQ.IFD.IP", "CS.D.CAC.CFD.IP")
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        chart_epics=chart_epics,
    )
    errors: list[str] = []
    unavailable: list[str] = []
    controller.error.connect(errors.append)
    controller.chart_market_unavailable.connect(unavailable.append)

    controller.sync_scope(tuple(row.epic for row in runtime.read_catalogue().rows), 3)
    adapters[0].sink.on_stream_error(
        "Subscription error for CHART:2-markets:1MINUTE: -1 Insufficient permissions"
    )
    app.processEvents()

    assert adapters[0].individual_chart_subscriptions == [(list(chart_epics), "1MINUTE")]
    assert errors == ["stream.chart_group_degraded"]
    assert runtime.read_account_header().ig_stream_status == "subscribing"

    controller.sync_scope(("IX.D.NASDAQ.IFD.IP",), 1)
    assert adapters[0].chart_subscriptions == [(list(chart_epics), "1MINUTE")]
    assert adapters[0].individual_chart_subscriptions == [
        (list(chart_epics), "1MINUTE"),
        (list(chart_epics), "1MINUTE"),
    ]

    adapters[0].sink.on_stream_error(
        "Subscription error for CHART:CS.D.CAC.CFD.IP:1MINUTE: -1 Insufficient permissions"
    )
    adapters[0].sink.on_stream_error(
        "Subscription error for CHART:CS.D.CAC.CFD.IP:1MINUTE: -1 Insufficient permissions"
    )
    app.processEvents()

    assert adapters[0].individual_chart_subscriptions == [
        (list(chart_epics), "1MINUTE"),
        (list(chart_epics), "1MINUTE"),
    ]
    assert errors == [
        "stream.chart_group_degraded",
        "stream.chart_market_unavailable",
    ]
    # The visible scope now contains only references; the permitted CHART item remains covered.
    assert controller._coverage_count == 1
    assert controller._unavailable_chart_epics == {"CS.D.CAC.CFD.IP"}
    assert unavailable == ["CS.D.CAC.CFD.IP"]


def test_scope_reduction_commits_before_synchronous_catalogue_notification() -> None:
    """Leaving the Scanner must not recursively reapply the previous PRICE scope."""

    _application()
    runtime = _runtime_with_catalogue(extra_products=3)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        priority_epics=(),
    )
    errors: list[str] = []
    controller.error.connect(errors.append)
    runtime.subscribe("catalogue", controller.sync_inventory)
    all_epics = tuple(row.epic for row in runtime.read_catalogue().rows)

    controller.sync_scope(all_epics, len(all_epics))
    controller.track_epics((all_epics[0],))
    controller.sync_scope((), 0)

    assert controller.subscribed_epics == (all_epics[0],)
    assert adapters[0].subscriptions[-1] == [all_epics[0]]
    assert adapters[0].stopped == 0
    assert errors == []


def test_price_permission_error_still_fails_the_catalogue_stream() -> None:
    app = _application()
    runtime = _runtime_with_catalogue(include_priority=True)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        chart_epics=("IX.D.NASDAQ.IFD.IP", "CS.D.CAC.CFD.IP"),
    )
    errors: list[str] = []
    controller.error.connect(errors.append)
    controller.sync_scope(tuple(row.epic for row in runtime.read_catalogue().rows), 3)

    adapters[0].sink.on_stream_error(
        "Subscription error for PRICE: -1 Insufficient permissions"
    )
    app.processEvents()

    assert adapters[0].individual_chart_subscriptions == []
    assert errors == ["Subscription error for PRICE: -1 Insufficient permissions"]
    assert runtime.read_account_header().ig_stream_status == "failed"


def test_price_invalid_group_isolates_only_the_rejected_market() -> None:
    app = _application()
    runtime = _runtime_with_catalogue(extra_products=3)
    adapters: list[FakeStreamAdapter] = []
    controller = CatalogueMarketStreamController(
        runtime,
        adapter_factory=lambda _session, _account_id, sink: (
            adapters.append(FakeStreamAdapter(sink)) or adapters[-1]
        ),
        priority_epics=(),
    )
    errors: list[str] = []
    controller.error.connect(errors.append)
    epics = tuple(row.epic for row in runtime.read_catalogue().rows)
    controller.sync_scope(epics, len(epics))

    adapters[0].sink.on_stream_error("Subscription error for PRICE: 21 Invalid group")
    app.processEvents()

    assert adapters[0].individual_market_subscriptions == [list(epics)]
    assert errors == ["stream.price_group_degraded"]
    assert runtime.read_account_header().ig_stream_status == "subscribing"

    rejected = epics[1]
    adapters[0].sink.on_stream_error(
        f"Subscription error for PRICE:{rejected}: 21 Invalid group"
    )
    adapters[0].sink.on_stream_error(
        f"Subscription error for PRICE:{rejected}: 21 Invalid group"
    )
    app.processEvents()

    assert controller._unavailable_price_epics == {rejected}
    assert controller._coverage_count == len(epics) - 1
    assert errors == [
        "stream.price_group_degraded",
        "stream.price_market_unavailable",
    ]
    assert runtime.read_account_header().ig_stream_status != "failed"

    controller.sync_scope(epics, len(epics))
    expected = [epic for epic in epics if epic != rejected]
    assert adapters[0].individual_market_subscriptions[-1] == expected
    assert controller.subscribed_epics == tuple(expected)


def test_scanner_session_controller_reports_real_candle_progress_only() -> None:
    _application()
    runtime = _runtime_with_catalogue(include_priority=True)
    controller = ScannerSessionController(
        runtime,
        IGProductMarketBindingRegistry(
            (
                IGProductMarketBinding(
                    product_epic="IX.D.NASDAQ.IFD.IP",
                    canonical_underlying_id=CanonicalUnderlyingId.US_TECH_100,
                    reference_epic="IX.D.NASDAQ.IFD.IP",
                    provenance=("test",),
                ),
            )
        ),
        AppConfig(),
        reference_epics=("IX.D.NASDAQ.IFD.IP",),
        now_provider=lambda: datetime(2026, 11, 9, 14, 6, tzinfo=UTC),
    )

    controller.ingest_chart_update(
        ChartCandleUpdate(
            epic="IX.D.NASDAQ.IFD.IP",
            interval="1MINUTE",
            timestamp_ms=1_794_233_040_000,
            open=25000.0,
            high=25020.0,
            low=24990.0,
            close=25010.0,
            end_of_candle=True,
        )
    )

    row = runtime.read_scanner().rows[0]
    assert row.reference_epic == "IX.D.NASDAQ.IFD.IP"
    assert row.observed_candles == 0
    assert row.required_candles == 24
    assert row.reason_codes == ("SESSION_OHLC_WARMING_UP",)

    controller.ingest_chart_update(
        ChartCandleUpdate(
            epic="IX.D.NASDAQ.IFD.IP",
            interval="1MINUTE",
            timestamp_ms=1_794_233_100_000,
            open=25010.0,
            high=25030.0,
            low=25000.0,
            close=25020.0,
            end_of_candle=True,
        )
    )
    row = runtime.read_scanner().rows[0]
    assert row.observed_candles == 1
    assert row.evaluated_at_utc is None
    assert row.recommendation == "unavailable"

    runtime.publish_live_catalogue_quote(
        generation_id=runtime.generation_id,
        quote=Quote(epic="IX.D.NASDAQ.IFD.IP", bid=25021.0, offer=25023.0),
        received_at_utc=datetime(2026, 11, 9, 14, 6, tzinfo=UTC),
    )
    assert runtime.read_scanner().rows[0].observed_candles == 1


@pytest.mark.parametrize("product_fallback", (False, True))
def test_scanner_reuses_closed_progress_during_an_active_minute(
    monkeypatch, product_fallback: bool,
) -> None:
    _application()
    runtime = _runtime_with_catalogue(include_priority=True)
    reference_epic = "IX.D.NASDAQ.IFD.IP"
    product_epic = "IX.D.NASDAQ.IFE.IP"
    start = datetime(2026, 11, 9, 14, 0, tzinfo=UTC)
    controller = ScannerSessionController(
        runtime,
        IGProductMarketBindingRegistry((IGProductMarketBinding(
            product_epic=product_epic,
            canonical_underlying_id=CanonicalUnderlyingId.US_TECH_100,
            reference_epic=reference_epic,
            provenance=("test",),
        ),)),
        AppConfig(),
        reference_epics=(reference_epic,),
        now_provider=lambda: start + timedelta(minutes=5),
    )
    if product_fallback:
        controller.enable_product_quote_fallback(reference_epic)
        ingest = controller.ingest_product_chart_update
    else:
        ingest = controller.ingest_chart_update

    input_snapshots = []
    project = qt_scanner_session_controller.closed_continuous_candles

    def observe_projection(series):
        result = project(series)
        input_snapshots.append(result)
        return result

    monkeypatch.setattr(
        qt_scanner_session_controller, "closed_continuous_candles", observe_projection,
    )
    monkeypatch.setattr(controller, "_run_analysis", lambda **_kwargs: None)

    first = ChartCandleUpdate(
        epic=product_epic if product_fallback else reference_epic,
        interval="1MINUTE",
        timestamp_ms=int(start.timestamp() * 1000),
        close=25000,
    )
    for second in range(60):
        ingest(replace(
            first,
            timestamp_ms=int((start + timedelta(seconds=second)).timestamp() * 1000),
            close=25000 + second,
            end_of_candle=second == 59 and not product_fallback,
        ))

    assert input_snapshots == [()]

    ingest(replace(first, timestamp_ms=int((start + timedelta(minutes=1)).timestamp() * 1000)))
    assert len(input_snapshots) == 2
    assert [item.close for item in input_snapshots[-1]] == [Decimal("25059")]

    ingest(replace(first, close=25061, end_of_candle=not product_fallback))
    assert [item.close for item in input_snapshots[-1]] == [Decimal("25061")]

    for minute in (3, 4):
        ingest(replace(
            first, timestamp_ms=int((start + timedelta(minutes=minute)).timestamp() * 1000),
        ))
    assert [len(candles) for candles in input_snapshots] == [0, 1, 1, 2, 1]
    assert runtime.read_scanner().rows[0].observed_candles == 1

    controller.reset_context()
    if product_fallback:
        controller.enable_product_quote_fallback(reference_epic)
    ingest(first)
    assert len(input_snapshots) == 6
    assert input_snapshots[-1] == ()


def test_scanner_session_controller_uses_latest_attested_market_context() -> None:
    now = datetime(2026, 11, 9, 14, 6, tzinfo=UTC)
    runtime = _runtime_with_catalogue(include_priority=True)
    macro = MacroRibbonState(
        schema_version=1,
        regime=MarketRegime.RISK_ON,
        index_bias=DirectionalBias.BULLISH,
        gold_bias=DirectionalBias.NEUTRAL,
        event_risk=EventRisk.MEDIUM,
        signals=(),
        generated_at_utc=now,
        reason_codes=(),
        provenance=("test:attested-macro",),
    )
    analysis = MarketAIAnalysis(
        status=AIAnalysisStatus.AVAILABLE,
        model_id="fixture",
        prompt_version="fixture-v1",
        market_scope="GLOBAL-MARKET-CONTEXT",
        directional_bias=DirectionalBias.BULLISH,
        event_risk=EventRisk.MEDIUM,
        confidence=Decimal("0.60"),
        summary="Global advisory context fixture.",
        risk_flags=(),
        source_signal_ids=("news:fixture",),
        generated_at_utc=now,
        valid_until_utc=now + timedelta(minutes=10),
    )
    snapshot = MarketContextSnapshot(
        schema_version=1,
        snapshot_id="context:fixture",
        instrument_id="GLOBAL-MARKET-CONTEXT",
        macro_state=macro,
        ai_analysis=analysis,
        generated_at_utc=now,
        valid_until_utc=now + timedelta(minutes=10),
        reason_codes=(),
        provenance=("test:context",),
    )
    assert runtime.publish_market_context(
        generation_id=runtime.generation_id,
        snapshot=snapshot,
    )
    controller = ScannerSessionController(
        runtime,
        IGProductMarketBindingRegistry(()),
        AppConfig(),
        reference_epics=("IX.D.NASDAQ.IFD.IP",),
        now_provider=lambda: now,
    )
    captured: dict[str, object] = {}
    original_scan = controller._scanner.scan

    def capturing_scan(**kwargs: object):
        captured.update(kwargs)
        return original_scan(**kwargs)

    controller._scanner.scan = capturing_scan  # type: ignore[method-assign]
    controller._run_analysis()

    assert captured["macro_state"] is macro
    assert captured["ai_snapshot"] is snapshot


def test_scanner_publication_survives_research_journal_failure() -> None:
    now = datetime(2026, 11, 9, 14, 6, tzinfo=UTC)
    runtime = _runtime_with_catalogue(include_priority=True)
    calls: list[tuple[IGEnvironment, str | None]] = []
    published: list[bool] = []
    original_publish = runtime.publish_scanner_analysis

    def capturing_publish(**kwargs):
        published.append(True)
        return original_publish(**kwargs)

    runtime.publish_scanner_analysis = capturing_publish  # type: ignore[method-assign]

    class FailingRecorder:
        def record(self, _result, *, environment, account_id):
            assert published == [True]
            calls.append((environment, account_id))
            raise TechnicalResearchJournalError("technical_journal.write_failed")

    controller = ScannerSessionController(
        runtime,
        IGProductMarketBindingRegistry(()),
        AppConfig(),
        reference_epics=("IX.D.NASDAQ.IFD.IP",),
        now_provider=lambda: now,
        research_recorder=FailingRecorder(),  # type: ignore[arg-type]
    )
    errors: list[str] = []
    controller.error.connect(errors.append)

    controller._run_analysis()

    assert published == [True]
    assert calls == [(IGEnvironment.DEMO, "DEMO-A")]
    assert errors == ["technical_journal.write_failed"]


def test_scanner_uses_exact_product_candles_after_reference_chart_denial() -> None:
    _application()
    now = datetime(2026, 11, 9, 14, 30, tzinfo=UTC)
    runtime = _runtime_with_catalogue()
    binding = IGProductMarketBinding(
        product_epic="CS.D.CAC.CFD.IP",
        canonical_underlying_id=CanonicalUnderlyingId.FRANCE_40,
        reference_epic="IX.D.CAC.IMF.IP",
        provenance=("test:explicit-product-reference",),
    )
    controller = ScannerSessionController(
        runtime,
        IGProductMarketBindingRegistry((binding,)),
        AppConfig(product_market_bindings=(binding,)),
        reference_epics=("IX.D.CAC.IMF.IP",),
        now_provider=lambda: now,
    )
    errors: list[str] = []
    controller.error.connect(errors.append)

    first = ChartCandleUpdate(
        epic="CS.D.CAC.CFD.IP",
        interval="1MINUTE",
        timestamp_ms=1_794_233_040_000,
        open=8120.0,
        high=8121.0,
        low=8119.0,
        close=8120.5,
        raw={
            "BID_OPEN": 8120.0,
            "BID_HIGH": 8121.0,
            "BID_LOW": 8119.0,
            "BID_CLOSE": 8120.5,
        },
    )
    controller.ingest_product_chart_update(first)
    france = next(
        row for row in runtime.read_scanner().rows if row.reference_epic == "IX.D.CAC.IMF.IP"
    )
    assert france.observed_candles == 0

    controller.enable_product_quote_fallback("IX.D.CAC.IMF.IP")
    for index in range(25):
        price = 8120.0 + index
        controller.ingest_product_chart_update(
            ChartCandleUpdate(
                epic="CS.D.CAC.CFD.IP",
                interval="1MINUTE",
                timestamp_ms=1_794_233_040_000 + index * 60_000,
                open=price,
                high=price + 1.0,
                low=price - 1.0,
                close=price + 0.5,
                raw={
                    "BID_OPEN": price,
                    "BID_HIGH": price + 1.0,
                    "BID_LOW": price - 1.0,
                    "BID_CLOSE": price + 0.5,
                },
            )
        )

    france = next(
        row for row in runtime.read_scanner().rows if row.reference_epic == "IX.D.CAC.IMF.IP"
    )
    assert errors == []
    assert france.observed_candles == 24
    assert france.strategy_signals
    assert {signal.product_epic for signal in france.strategy_signals} == {
        "CS.D.CAC.CFD.IP"
    }
    assert any(
        "gui-v2:exact-product-price-candle-fallback" in signal.provenance
        for signal in france.strategy_signals
    )


def test_followed_cfd_variant_uses_own_prices_when_reference_chart_is_available() -> None:
    _application()
    now = datetime.fromtimestamp(1_794_234_540, tz=UTC)
    runtime = _runtime_with_catalogue()
    reference_epic = "IX.D.NASDAQ.IFD.IP"
    epics = ("IX.D.NASDAQ.IEN.IP", "TEST.NASDAQ.CFD")
    config = AppConfig(product_market_bindings=(
        IGProductMarketBinding(
            epics[1], CanonicalUnderlyingId.US_TECH_100, reference_epic, ("test:exact-cfd",),
        ),
    ))
    config.set_followed_epics(IGEnvironment.DEMO, "DEMO-A", epics)
    runtime.publish_catalogue(build_catalogue_projection(
        generation_id=runtime.generation_id, query=None, generated_at_utc=now,
        products=tuple(
            TradableProduct(epic, epic, ProductType.CASH_OR_DFB, asset_class=AssetClass.INDICES)
            for epic in epics
        ),
    ))
    controller = ScannerSessionController(
        runtime, IGProductMarketBindingRegistry(config.product_market_bindings), config,
        reference_epics=(reference_epic,), now_provider=lambda: now,
    )
    errors = []
    controller.error.connect(errors.append)

    for offset, epic in enumerate(epics, start=1):
        for index in range(25):
            price = 1000.0 * offset + index
            controller.ingest_product_chart_update(ChartCandleUpdate(
                epic=epic, interval="1MINUTE", timestamp_ms=1_794_233_040_000 + index * 60_000,
                open=price, high=price + 1, low=price - 1, close=price + 0.5,
                raw={"BID_OPEN": price, "BID_HIGH": price + 1, "BID_LOW": price - 1,
                     "BID_CLOSE": price + 0.5},
            ))

    scanner = runtime.read_scanner()
    assert errors == []
    exact_rows = {row.reference_epic: row for row in scanner.execution_rows}
    assert exact_rows.keys() == set(epics)
    for epic in epics:
        assert exact_rows[epic].observed_candles == 24
        assert {signal.product_epic for signal in exact_rows[epic].strategy_signals} == {epic}
    reference = next(row for row in scanner.rows if row.reference_epic == reference_epic)
    assert reference.evaluated_at_utc is None


def test_scanner_adds_all_reference_markets_as_analysis_only_bindings() -> None:
    configured = IGProductMarketBindingRegistry(())
    reference_epics = (
        "IX.D.NASDAQ.IFD.IP",
        "IX.D.CAC.IMF.IP",
        "IX.D.DAX.IFMM.IP",
        "CS.D.CFEGOLD.CEF.IP",
        "CC.D.CL.UEF.IP",
    )

    analysis = _reference_analysis_registry(
        configured,
        reference_epics=reference_epics,
    )

    assert configured.bindings() == ()
    assert tuple(binding.product_epic for binding in analysis.bindings()) == tuple(
        sorted(reference_epics)
    )
    assert all(
        binding.product_epic == binding.reference_epic
        and binding.provenance == ("gui-v2:analysis-only-reference-market",)
        for binding in analysis.bindings()
    )


def test_scanner_filters_locally_and_emits_visible_stream_scope() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage

    app = _application()
    language = LanguageManager("fr_FR")
    page = ScannerPage(language)
    page.set_snapshot(_runtime_with_catalogue().read_catalogue())
    requested: list[tuple[tuple[str, ...], int]] = []
    page.stream_scope_changed.connect(lambda epics, total: requested.append((tuple(epics), total)))
    page.show()
    app.processEvents()
    page.set_stream_scope_active(True)

    assert page.tabs.currentIndex() == 0
    assert page.table.columnWidth(0) == 30
    assert page.table.columnWidth(1) >= 300
    assert page.table.isSortingEnabled() is True
    assert page.proxy.rowCount() == 2
    page.query.setText("G")
    assert page.proxy.rowCount() == 1
    assert page.model.rowCount() == 2
    page._emit_stream_scope()
    assert requested[-1] == (("CS.D.DAX.CFD.IP",), 1)

    page.query.clear()
    page.table.sortByColumn(2, QtCore.Qt.DescendingOrder)
    app.processEvents()
    visible_epics = tuple(
        str(page.proxy.index(row, 0).data(QtCore.Qt.UserRole))
        for row in range(page.proxy.rowCount())
    )
    assert visible_epics == tuple(sorted(visible_epics, reverse=True))

    page.close()
    language.close()


def test_scanner_places_direct_major_markets_before_option_chains() -> None:
    from trading_ig_assistant.ui.pages.scanner_page import _prioritize_catalogue_rows

    now = datetime(2026, 11, 10, 14, 0, tzinfo=UTC)
    snapshot = build_catalogue_projection(
        generation_id=0,
        query="",
        products=(
            TradableProduct(
                epic="OP.D.OTCNAS4.20000P.IP",
                name="US Tech 100 20000 PUT ($1)",
                product_type=ProductType.OPTION,
                asset_class=AssetClass.INDICES,
            ),
            TradableProduct(
                epic="GENERIC",
                name="Generic market",
                product_type=ProductType.CASH_OR_DFB,
                asset_class=AssetClass.INDICES,
            ),
            TradableProduct(
                epic="IX.D.CAC.OPTCALL2.IP",
                name="France 40 Barrières Achat",
                product_type=ProductType.BARRIER,
                asset_class=AssetClass.INDICES,
            ),
            TradableProduct(
                epic="IX.D.NASDAQ.OPTCALL2.IP",
                name="US Tech 100 Barrières Achat",
                product_type=ProductType.BARRIER,
                asset_class=AssetClass.INDICES,
            ),
        ),
        generated_at_utc=now,
        kind="inventory",
    )

    ordered = _prioritize_catalogue_rows(snapshot.rows)

    assert tuple(row.epic for row in ordered) == (
        "IX.D.NASDAQ.OPTCALL2.IP",
        "IX.D.CAC.OPTCALL2.IP",
        "OP.D.OTCNAS4.20000P.IP",
        "GENERIC",
    )


def test_live_quote_update_keeps_model_index_and_selection_stable() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage

    app = _application()
    language = LanguageManager("fr_FR")
    runtime = _runtime_with_catalogue()
    page = ScannerPage(language)
    page.set_snapshot(runtime.read_catalogue())
    assert page.model.data(page.model.index(0, 0), QtCore.Qt.DecorationRole).name() == "#64748b"
    page.table.selectRow(0)
    persistent = QtCore.QPersistentModelIndex(page.model.index(0, 0))
    resets: list[bool] = []
    changes: list[bool] = []
    page.model.modelReset.connect(lambda: resets.append(True))
    page.model.dataChanged.connect(lambda *_args: changes.append(True))

    runtime.publish_live_catalogue_quote(
        generation_id=runtime.generation_id,
        quote=Quote(epic="CS.D.CAC.CFD.IP", bid=8130.0, offer=8131.0),
        received_at_utc=datetime(2026, 11, 9, 14, 2, tzinfo=UTC),
    )
    page.set_snapshot(runtime.read_catalogue())
    app.processEvents()

    assert page.model.data(page.model.index(0, 0), QtCore.Qt.DecorationRole).name() == "#22c55e"
    assert persistent.isValid()
    assert page.table.selectionModel().selectedRows()[0].row() == 0
    assert resets == []
    assert changes == [True]

    page.close()
    language.close()
