from dataclasses import replace
from datetime import UTC, datetime

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.adapters.ig_rest import IGHTTPError, IGMarketResponseError
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.qt_catalogue_controller import CatalogueSearchController
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.instruments import Account, MarketDetails, MarketSummary
from trading_ig_assistant.domain.market_data import ChartPriceBasis, Quote, opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import initial_ig_reference_epics
from trading_ig_assistant.domain.products import (
    AssetClass,
    ProductDirection,
    ProductType,
    TradableProduct,
)
from trading_ig_assistant.services.product_discovery_service import (
    ProductDiscoveryResult,
    write_discovery_report,
)


def _application() -> QtWidgets.QApplication:
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeSearchAdapter:
    def __init__(self) -> None:
        self.queries: list[str] = []
        self.details_calls: list[str] = []

    def search_markets(self, query: str) -> list[MarketSummary]:
        self.queries.append(query)
        return [
            MarketSummary(
                epic="CS.D.CAC.CFD.IP",
                instrument_name="France 40",
                instrument_type="INDICES",
                expiry="DFB",
                market_status="TRADEABLE",
                raw={"bid": 8120.5, "offer": 8121.5, "percentageChange": 0.4},
            )
        ]

    def get_market_details(self, epic: str) -> MarketDetails:
        self.details_calls.append(epic)
        return MarketDetails(
            epic=epic,
            instrument_name="France 40",
            raw={
                "instrument": {
                    "currencies": [{"code": "EUR"}],
                    "lotSize": 1,
                    "accountType": "BARRIERS",
                },
                "dealingRules": {"minDealSize": 0.5},
            },
        )


def _connected_runtime(adapter: FakeSearchAdapter) -> TradingRuntime:
    runtime = TradingRuntime()
    runtime.replace_ig_connection_for_legacy_migration(
        ActiveIGConnection(
            environment=IGEnvironment.DEMO,
            current_account_id="DEMO-A",
            accounts=[Account(account_id="DEMO-A", account_name="Demo")],
            adapter=adapter,
        )
    )
    return runtime


def _wait(controller: CatalogueSearchController) -> None:
    loop = QtCore.QEventLoop()
    controller.busy_changed.connect(lambda busy: loop.quit() if not busy else None)
    QtCore.QTimer.singleShot(3000, loop.quit)
    loop.exec()
    assert controller.busy is False


def _wait_details(controller: CatalogueSearchController) -> None:
    loop = QtCore.QEventLoop()
    controller.details_busy_changed.connect(lambda busy: loop.quit() if not busy else None)
    QtCore.QTimer.singleShot(3000, loop.quit)
    loop.exec()
    assert controller.details_busy is False


def _wait_followed(controller: CatalogueSearchController) -> None:
    for _ in range(100):
        if controller._followed_job is None:
            break
        QtTest.QTest.qWait(20)
    assert controller._followed_job is None


def _closed_market_details(epic: str) -> MarketDetails:
    return MarketDetails(epic, f"Contrat {epic}", {
        "instrument": {"epic": epic, "name": f"Contrat {epic}", "type": "INDICES"},
        "snapshot": {
            "marketStatus": "CLOSED", "bid": 8110, "offer": 8112, "percentageChange": 0.4,
        },
    })


def test_catalogue_search_is_explicit_bounded_and_published() -> None:
    app = _application()
    adapter = FakeSearchAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)

    assert adapter.queries == []
    controller.search("France 40")
    _wait(controller)
    app.processEvents()

    snapshot = runtime.read_catalogue()
    assert adapter.queries == ["France 40"]
    assert snapshot.query == "France 40"
    assert len(snapshot.rows) == 1
    assert snapshot.rows[0].epic == "CS.D.CAC.CFD.IP"
    assert snapshot.rows[0].bid is not None


def test_catalogue_search_requires_connection_and_valid_query() -> None:
    _application()
    controller = CatalogueSearchController(TradingRuntime())
    errors: list[str] = []
    controller.error.connect(errors.append)

    controller.search("France 40")
    assert errors == ["catalogue.not_connected"]

    adapter = FakeSearchAdapter()
    controller = CatalogueSearchController(_connected_runtime(adapter))
    errors = []
    controller.error.connect(errors.append)
    controller.search("x")
    assert errors == ["catalogue.invalid_query"]
    assert adapter.queries == []


def test_connected_dashboard_restores_exact_followed_products_without_a_catalogue_cache() -> None:
    class FollowedAdapter(FakeSearchAdapter):
        requests: list[tuple[str, ...]] = []

        def get_markets_details(self, epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            self.requests.append(epics)
            return tuple(_closed_market_details(epic) for epic in epics)

    app = _application()
    adapter = FollowedAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    epics = ("IX.D.CAC.OPTCALL.IP", "IX.D.NASDAQ.IEN.IP", "CC.D.CL.UME.IP")
    controller.load_followed_details(epics)
    _wait_followed(controller)
    app.processEvents()
    assert adapter.requests == [(*epics, *initial_ig_reference_epics())]
    snapshot = runtime.read_catalogue()
    assert {row.epic for row in snapshot.rows} == set((*epics, *initial_ig_reference_epics()))
    row = next(item for item in snapshot.rows if item.epic == epics[1])
    assert row.name == f"Contrat {epics[1]}"
    assert row.provenance.source == "ig-rest-market-details"
    assert row.provenance.availability is Availability.STALE and row.bid is not None
    assert row.status_provenance is not None and row.status_provenance.status == "CLOSED"
    assert runtime.read_manual_demo_quote(runtime.generation_id) is None
    controller.load_followed_details(epics)
    assert len(adapter.requests) == 1
    assert controller.close_followed_details()


def test_exact_followed_details_correct_legacy_cfd_type_and_preserve_the_live_quote() -> None:
    epic = "IX.D.CAC.IMF.IP"
    name = "France 40 au comptant (1 €)"

    class FollowedAdapter(FakeSearchAdapter):
        def get_markets_details(self, epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            return (MarketDetails(epic, name, {
                "instrument": {
                    "epic": epic, "type": "INDICES", "expiry": "-",
                    "knockoutLevel": None, "currencies": [{"code": "EUR"}],
                },
                "snapshot": {"marketStatus": "TRADEABLE", "bid": 8110, "offer": 8112},
            }),)

        def get_market_details(self, epic: str) -> MarketDetails:
            return _closed_market_details(epic)

    app = _application()
    runtime = _connected_runtime(FollowedAdapter())
    controller = CatalogueSearchController(runtime)
    generation = runtime.generation_id
    now = datetime.now(UTC)
    assert runtime.publish_catalogue(build_catalogue_projection(
        generation_id=generation, query="", generated_at_utc=now, source="local-discovery-cache",
        products=(TradableProduct(
            epic, name, ProductType.BARRIER, direction=ProductDirection.BUY,
            asset_class=AssetClass.INDICES, currency="EUR",
        ),),
    ))
    assert runtime.publish_live_catalogue_quote(
        generation_id=generation, quote=Quote(epic, bid=8130.0, offer=8131.0), received_at_utc=now,
    )
    controller.load_followed_details((epic,))
    _wait_followed(controller)
    app.processEvents()

    row = next(row for row in runtime.read_catalogue().rows if row.epic == epic)
    assert row.product_type == "cash_or_dfb" and row.direction == "unknown"
    assert row.currency == "EUR" and row.ko_level is None and row.demo_barrier is None
    assert row.provenance.source == "ig-lightstreamer"
    assert str(row.bid) == "8130.0" and str(row.offer) == "8131.0"


def test_automatic_catalogue_recovers_only_exact_epics_when_batch_is_partial() -> None:
    france, nasdaq, crude = "IX.D.CAC.OPTCALL.IP", "IX.D.NASDAQ.IEN.IP", "CC.D.CL.UME.IP"
    wrong_crude = "CC.D.CL.OTHER.IP"

    class PartialAdapter(FakeSearchAdapter):
        def get_markets_details(self, epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            return tuple(
                _closed_market_details(epic) for epic in epics if epic not in (nasdaq, crude)
            )

        def get_market_details(self, epic: str) -> MarketDetails:
            self.details_calls.append(epic)
            return _closed_market_details(wrong_crude if epic == crude else epic)

        def search_markets(self, query: str) -> list[MarketSummary]:
            self.queries.append(query)
            return [MarketSummary(
                epic, name, "COMMODITIES", market_status="TRADEABLE",
                raw={"bid": 70.0, "offer": 70.2},
            ) for epic, name in ((wrong_crude, "Autre contrat"), (crude, "Pétrole US"))]

    app = _application()
    adapter = PartialAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.load_followed_details((france, nasdaq, crude))
    _wait_followed(controller)
    app.processEvents()

    rows = {row.epic: row for row in runtime.read_catalogue().rows}
    assert adapter.details_calls == [nasdaq, crude]
    assert adapter.queries == ["US Crude"]
    assert set(rows) == {france, nasdaq, crude, *initial_ig_reference_epics()}
    assert rows[nasdaq].provenance.source == "ig-rest-market-details"
    assert rows[crude].provenance.source == "ig-rest-search-markets"
    assert rows[crude].provenance.availability is Availability.STALE
    assert str(rows[crude].bid) == "70.0"
    assert rows[crude].status_provenance is None and rows[crude].demo_barrier is None
    assert runtime.read_manual_demo_quote(runtime.generation_id) is None


@pytest.mark.parametrize("batch_error", [
    IGHTTPError(400, {"errorCode": "invalid.input"}, "fixture"),
    IGHTTPError(400, {"errorCode": "error.public-api.too-many-epics"}, "fixture"),
    IGHTTPError(404, {"errorCode": "error.public-api.epic-not-found"}, "fixture"),
    IGHTTPError(403, {"errorCode": "endpoint.unavailable.for.api-key"}, "fixture"),
    IGMarketResponseError("fixture"),
])
def test_automatic_catalogue_recovers_other_rows_after_market_endpoint_error(
    batch_error: Exception,
) -> None:
    missing, nasdaq = "IX.D.CAC.OPTCALL.IP", "IX.D.NASDAQ.IEN.IP"

    class UnavailableBatchAdapter(FakeSearchAdapter):
        def get_markets_details(self, _epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            raise batch_error

        def get_market_details(self, epic: str) -> MarketDetails:
            self.details_calls.append(epic)
            if epic == missing:
                raise IGHTTPError(404, {"errorCode": "error.public-api.epic-not-found"}, "fixture")
            return _closed_market_details(epic)

    app = _application()
    adapter = UnavailableBatchAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.load_followed_details((missing, nasdaq))
    _wait_followed(controller)
    app.processEvents()

    assert adapter.details_calls == [missing, nasdaq, *initial_ig_reference_epics()]
    assert adapter.queries == ["France 40"]
    assert {row.epic for row in runtime.read_catalogue().rows} == {
        nasdaq, *initial_ig_reference_epics(),
    }


def test_automatic_catalogue_prioritizes_references_in_bounded_recovery_from_batch_500() -> None:
    watched = ("IX.D.CAC.OPTCALL.IP", "IX.D.NASDAQ.IEN.IP", "CC.D.CL.UME.IP", "IX.D.SUNNAS.IEN.IP")
    references = initial_ig_reference_epics()

    class BatchOnlyErrorAdapter(FakeSearchAdapter):
        def get_markets_details(self, _epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            raise IGHTTPError(500, {"errorCode": "system.error"}, "fixture")

        def get_market_details(self, epic: str) -> MarketDetails:
            self.details_calls.append(epic)
            return _closed_market_details(epic)

    app = _application()
    adapter = BatchOnlyErrorAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.load_followed_details(watched)
    _wait_followed(controller)
    app.processEvents()

    expected = [*references, *watched[:-1]]
    assert adapter.details_calls == expected
    assert adapter.queries == []
    assert set(row.epic for row in runtime.read_catalogue().rows) == set(expected)
    assert runtime.read_manual_demo_quote(runtime.generation_id) is None


@pytest.mark.parametrize(("failed_index", "term"), [
    (0, "US Tech 100"), (1, "France 40"), (5, "France 40"),
])
def test_automatic_catalogue_recovers_other_rows_after_an_individual_500(
    failed_index: int, term: str,
) -> None:
    watched = ("IX.D.CAC.OPTCALL.IP", "IX.D.NASDAQ.IEN.IP", "CC.D.CL.UME.IP")
    ordered = (*initial_ig_reference_epics(), *watched)
    failed_epic = ordered[failed_index]

    class IsolatedErrorAdapter(FakeSearchAdapter):
        def get_markets_details(self, _epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            raise IGHTTPError(500, {"errorCode": "system.error"}, "fixture")

        def get_market_details(self, epic: str) -> MarketDetails:
            self.details_calls.append(epic)
            if epic == failed_epic:
                raise IGHTTPError(500, {"errorCode": "system.error"}, "fixture")
            return _closed_market_details(epic)

        def search_markets(self, query: str) -> list[MarketSummary]:
            return [*super().search_markets(query), MarketSummary(
                failed_epic, "Produit exact", "INDICES", raw={"bid": 8120.5, "offer": 8121.5},
            )]

    app = _application()
    adapter = IsolatedErrorAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.load_followed_details(watched)
    _wait_followed(controller)
    app.processEvents()

    rows = {row.epic: row for row in runtime.read_catalogue().rows}
    assert adapter.details_calls == list(ordered)
    assert adapter.queries == [term]
    assert set(rows) == set(ordered)
    assert rows[failed_epic].provenance.source == "ig-rest-search-markets"
    assert rows[failed_epic].provenance.availability is Availability.STALE
    assert rows[failed_epic].status_provenance is None
    assert runtime.read_manual_demo_quote(runtime.generation_id) is None


@pytest.mark.parametrize(("detail_error", "maximum_attempts"), [
    (IGHTTPError(500, {"errorCode": "system.error"}, "fixture"), 2),
    (IGHTTPError(503, {"errorCode": "system.error"}, "fixture"), 1),
    (IGHTTPError(403, {"errorCode": "error.public-api.exceeded-account-allowance"}, "fixture"), 1),
    (OSError("fixture"), 1),
])
def test_automatic_catalogue_stops_recovery_after_repeated_500_or_incompatible_error(
    detail_error: Exception, maximum_attempts: int,
) -> None:
    probes = initial_ig_reference_epics()[:2]

    class OutageAdapter(FakeSearchAdapter):
        batch_calls = 0

        def get_markets_details(self, _epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            self.batch_calls += 1
            raise IGHTTPError(500, {"errorCode": "system.error"}, "fixture")

        def get_market_details(self, epic: str) -> MarketDetails:
            self.details_calls.append(epic)
            raise detail_error

    app = _application()
    adapter = OutageAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.load_followed_details((
        "IX.D.CAC.OPTCALL.IP", *probes, *(f"TEST.MARKET.{number:02d}" for number in range(60)),
    ))
    _wait_followed(controller)
    app.processEvents()

    assert adapter.batch_calls == 1
    assert adapter.details_calls == list(probes[:maximum_attempts])
    assert adapter.queries == []
    assert runtime.read_catalogue().rows == ()


@pytest.mark.parametrize(("status", "code"), [
    (401, "error.security.client-token-invalid"),
    (403, "error.public-api.exceeded-account-allowance"),
    (429, "error.public-api.exceeded-api-key-allowance"),
    (502, "system.error"),
    (503, "system.error"),
])
def test_automatic_catalogue_stops_requests_on_nonrecoverable_batch_error(
    status: int, code: str,
) -> None:
    class BlockedAdapter(FakeSearchAdapter):
        batch_calls = 0

        def get_markets_details(self, _epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            self.batch_calls += 1
            raise IGHTTPError(status, {"errorCode": code}, "fixture")

    app = _application()
    adapter = BlockedAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.load_followed_details(tuple(f"TEST.MARKET.{number:02d}" for number in range(60)))
    _wait_followed(controller)
    app.processEvents()

    assert adapter.batch_calls == 1
    assert adapter.details_calls == adapter.queries == []
    assert runtime.read_catalogue().rows == ()


def test_automatic_catalogue_keeps_batch_rows_when_fallback_hits_quota() -> None:
    france, nasdaq, crude = "IX.D.CAC.OPTCALL.IP", "IX.D.NASDAQ.IEN.IP", "CC.D.CL.UME.IP"

    class QuotaAdapter(FakeSearchAdapter):
        def get_markets_details(self, _epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
            return (_closed_market_details(france),)

        def get_market_details(self, epic: str) -> MarketDetails:
            self.details_calls.append(epic)
            code = "error.public-api.exceeded-account-allowance"
            raise IGHTTPError(403, {"errorCode": code}, "fixture")

    app = _application()
    adapter = QuotaAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.load_followed_details((france, nasdaq, crude))
    _wait_followed(controller)
    app.processEvents()

    assert adapter.details_calls == [nasdaq]
    assert adapter.queries == []
    assert [row.epic for row in runtime.read_catalogue().rows] == [france]


def test_selected_product_details_enrich_metadata_without_replacing_live_quote() -> None:
    app = _application()
    adapter = FakeSearchAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.search("France 40")
    _wait(controller)
    runtime.publish_live_catalogue_quote(
        generation_id=runtime.generation_id,
        quote=Quote(
            epic="CS.D.CAC.CFD.IP",
            bid=8130.0,
            offer=8131.0,
            market_state="TRADEABLE",
            raw={"DELAY": "0"},
        ),
        received_at_utc=datetime.now(UTC),
    )

    controller.resolve_product_details(runtime.read_catalogue().rows[0])
    _wait_details(controller)
    app.processEvents()

    row = runtime.read_catalogue().rows[0]
    assert adapter.details_calls == ["CS.D.CAC.CFD.IP"]
    assert row.currency == "EUR"
    assert row.product_type == "cash_or_dfb"
    assert row.min_size is not None and str(row.min_size) == "0.5"
    assert row.metadata_source == "ig-rest-market-details"
    assert row.bid is not None and str(row.bid) == "8130.0"
    assert row.provenance.source == "ig-lightstreamer"


def test_catalogue_reads_fixed_barrier_metadata_only_for_the_exact_demo_scope() -> None:
    class BarrierAdapter(FakeSearchAdapter):
        def search_markets(self, query: str) -> list[MarketSummary]:
            self.queries.append(query)
            return [MarketSummary(
                "FIXTURE.BARRIER.FR", "France 40 Barrières Vente", "KNOCKOUTS_INDICES",
            )]

        def get_market_details(self, epic: str) -> MarketDetails:
            self.details_calls.append(epic)
            return MarketDetails(epic, "France 40 Barrières Vente", {
                "instrument": {
                    "epic": epic, "type": "KNOCKOUTS_INDICES", "knockoutLevel": 8310,
                },
                "snapshot": {"marketStatus": "TRADEABLE"},
            })

    app = _application()
    adapter = BarrierAdapter()
    runtime = _connected_runtime(adapter)
    controller = CatalogueSearchController(runtime)
    controller.search("France 40")
    _wait(controller)
    summary = runtime.read_catalogue().rows[0]
    assert summary.demo_barrier is None
    controller.resolve_product_details(summary)
    _wait_details(controller)
    app.processEvents()
    row = runtime.read_catalogue().rows[0]
    assert adapter.details_calls == ["FIXTURE.BARRIER.FR"]
    assert row.demo_barrier is not None
    assert row.demo_barrier.account_ref == opaque_ig_account_ref("DEMO-A")
    assert row.demo_barrier.knockout == 8310
    assert row.demo_barrier.exposure == "PUT"
    assert row.demo_barrier.offer is None


def test_scanner_page_imports_independently_and_fits_1366_width() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage

    app = _application()
    language = LanguageManager("fr_FR")
    page = ScannerPage(language)
    page.resize(1100, 600)
    page.show()
    app.processEvents()
    page.set_stream_scope_active(True)

    assert page.minimumSizeHint().width() <= 1100
    assert page.tabs.count() == 5
    assert page.model.rowCount() == 0
    assert len(page._market_panels) == 4
    page.close()
    language.close()


def test_scanner_releases_visible_scope_while_hidden() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage

    app = _application()
    language = LanguageManager("fr_FR")
    page = ScannerPage(language)
    requested: list[tuple[tuple[str, ...], int]] = []
    page.stream_scope_changed.connect(
        lambda epics, total: requested.append((tuple(epics), total))
    )
    now = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    runtime.publish_catalogue(
        build_catalogue_projection(
            generation_id=runtime.generation_id,
            query="",
            products=(
                TradableProduct(
                    epic="CS.D.CAC.CFD.IP",
                    name="France 40",
                    product_type=ProductType.CASH_OR_DFB,
                    asset_class=AssetClass.INDICES,
                ),
                TradableProduct(
                    epic="CS.D.DAX.CFD.IP",
                    name="Germany 40",
                    product_type=ProductType.CASH_OR_DFB,
                    asset_class=AssetClass.INDICES,
                ),
            ),
            generated_at_utc=now,
            kind="inventory",
        )
    )

    page.set_snapshot(runtime.read_catalogue())
    app.processEvents()
    assert requested == []

    page.set_stream_scope_active(True)
    page._emit_stream_scope()
    assert requested[-1][0] == ("CS.D.CAC.CFD.IP", "CS.D.DAX.CFD.IP")

    page.set_stream_scope_active(False)
    assert requested[-1] == ((), 2)
    before = len(requested)
    page.set_snapshot(runtime.read_catalogue())
    app.processEvents()
    assert len(requested) == before

    page.close()
    language.close()


def test_scanner_scope_publication_is_not_starved_by_catalogue_ticks() -> None:
    """Frequent followed-product ticks must not postpone the visible 40-row scope forever."""

    from PyQt5 import QtTest

    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage

    app = _application()
    language = LanguageManager("fr_FR")
    page = ScannerPage(language)
    now = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    snapshot = build_catalogue_projection(
        generation_id=0,
        query="",
        products=tuple(
            TradableProduct(
                epic=f"LIVE.TEST.{index}",
                name=f"Test market {index}",
                product_type=ProductType.CASH_OR_DFB,
                asset_class=AssetClass.INDICES,
            )
            for index in range(50)
        ),
        generated_at_utc=now,
        kind="inventory",
    )
    requested: list[tuple[tuple[str, ...], int]] = []
    page.stream_scope_changed.connect(
        lambda epics, total: requested.append((tuple(epics), total))
    )
    page.set_stream_scope_active(True)
    for _index in range(8):
        page.set_snapshot(snapshot)
        QtTest.QTest.qWait(50)
        app.processEvents()

    assert requested
    assert len(requested[0][0]) == 40
    assert requested[0][1] == 50

    page.close()
    language.close()


def test_runtime_scanner_keeps_configured_markets_and_merges_reference_quote() -> None:
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    runtime.publish_catalogue(
        build_catalogue_projection(
            generation_id=runtime.generation_id,
            query="",
            products=(
                TradableProduct(
                    epic="IX.D.NASDAQ.IFD.IP",
                    name="US Tech 100",
                    product_type=ProductType.CASH_OR_DFB,
                    asset_class=AssetClass.INDICES,
                    bid=25000.0,
                    offer=25002.0,
                ),
            ),
            generated_at_utc=now,
            kind="inventory",
        )
    )

    scanner = runtime.read_scanner()
    assert len(scanner.rows) == 5
    assert scanner.rows[0].underlying_id == "US_TECH_100"
    assert scanner.rows[0].technical_score is None
    assert scanner.rows[0].reason_codes == ("SESSION_OHLC_WARMING_UP",)

    runtime.publish_live_catalogue_quote(
        generation_id=runtime.generation_id,
        quote=Quote(
            epic="IX.D.NASDAQ.IFD.IP",
            bid=25010.0,
            offer=25012.0,
            net_change=198.5,
            percent_change=0.8,
        ),
        received_at_utc=now,
    )
    row = runtime.read_scanner().rows[0]
    assert row.bid is not None and str(row.bid) == "25010.0"
    assert row.net_change is not None and str(row.net_change) == "198.5"
    assert row.quote_provenance.source == "ig-lightstreamer"


def test_scanner_opportunity_tabs_show_honest_warming_up_rows() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage

    app = _application()
    runtime = TradingRuntime(now_provider=lambda: datetime(2026, 11, 9, 15, 0, tzinfo=UTC))
    language = LanguageManager("fr_FR")
    page = ScannerPage(language)
    page.set_scanner_snapshot(runtime.read_scanner())
    page.tabs.setCurrentIndex(1)
    page.show()
    app.processEvents()

    opportunities = page._market_panels[0]
    assert opportunities.proxy.rowCount() == 5
    assert "INCONNU" in opportunities.status.text()
    assert opportunities.model.data(opportunities.model.index(0, 5)) == "INCONNU"
    assert opportunities.model.data(opportunities.model.index(0, 8)) == "INDISPONIBLE"
    assert page._market_panels[1].proxy.rowCount() == 0
    assert page._market_panels[3].proxy.rowCount() == 5

    page.close()
    language.close()


def test_scanner_context_column_explains_level_reasons_and_provenance() -> None:
    from dataclasses import replace
    from decimal import Decimal

    from PyQt5 import QtCore

    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.models.scanner_market_table_model import (
        ScannerMarketTableModel,
    )

    language = LanguageManager("fr_FR")
    runtime = TradingRuntime(now_provider=lambda: datetime(2026, 11, 9, 15, 0, tzinfo=UTC))
    row = replace(
        runtime.read_scanner().rows[0],
        context_score=Decimal("50"),
        context_level="caution",
        context_components=("index:bullish", "event:medium", "ai:bullish"),
        context_reason_codes=("PRODUCT_EVENT_YELLOW", "PRODUCT_AI_YELLOW"),
        context_provenance=("official-news:test", "openai:test"),
        context_safety_veto=False,
    )
    model = ScannerMarketTableModel(language)
    model.set_rows((row,))
    context_index = model.index(0, 6)

    assert model.data(context_index) == "PRUDENCE · 50/100"
    tooltip = str(model.data(context_index, QtCore.Qt.ToolTipRole))
    assert "ni recommandation, ni probabilité" in tooltip
    assert "index:bullish" in tooltip
    assert "PRODUCT_AI_YELLOW" in tooltip
    assert "official-news:test" in tooltip
    assert model.data(context_index, QtCore.Qt.ForegroundRole).name() == "#f59e0b"

    language.close()


def test_watchlist_uses_reference_selection_and_session_chart_updates() -> None:
    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    runtime = TradingRuntime(now_provider=lambda: datetime(2026, 11, 9, 15, 0, tzinfo=UTC))
    runtime.publish_catalogue(
        build_catalogue_projection(
            generation_id=runtime.generation_id,
            query="",
            products=(
                TradableProduct(
                    epic="IX.D.NASDAQ.IFD.IP",
                    name="US Tech 100",
                    product_type=ProductType.CASH_OR_DFB,
                    asset_class=AssetClass.INDICES,
                ),
            ),
            generated_at_utc=datetime(2026, 11, 9, 15, 0, tzinfo=UTC),
            kind="inventory",
        )
    )
    runtime.publish_live_catalogue_quote(
        generation_id=runtime.generation_id,
        quote=Quote(
            epic="IX.D.NASDAQ.IFD.IP",
            bid=25010.0,
            offer=25012.0,
            net_change=198.5,
            percent_change=0.8,
        ),
        received_at_utc=datetime(2026, 11, 9, 15, 0, tzinfo=UTC),
    )
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language)
    page.set_scanner_snapshot(runtime.read_scanner())
    page.apply_chart_update(
        ChartCandleUpdate(
            epic="IX.D.NASDAQ.IFD.IP",
            interval="1MINUTE",
            timestamp_ms=1_794_236_400_000,
            open=25000.0,
            high=25020.0,
            low=24990.0,
            close=25010.0,
        )
    )
    page.show()
    app.processEvents()

    assert page.market_list.count() == 5
    assert page.market_list.currentItem().data(QtCore.Qt.UserRole) == "IX.D.NASDAQ.IFD.IP"
    assert page.chart.display_bar_count() == 1
    assert "LIVE" in page.chart.stream_status_label.text()
    assert page.chart.change_label.text() == "Variation: +198.5"
    assert page.chart.percent_change_label.text() == "% Variation: +0.8"
    assert page.chart._plot.backgroundBrush().color().name().lower() == "#0c1627"
    assert "Source IG DEMO" in page.chart.data_context_label.text()
    assert "IX.D.NASDAQ.IFD.IP" in page.chart.data_context_label.text()
    assert "Bougies M1 observées : 1" in page.history_summary.text()

    page.close()
    language.close()


def test_watchlist_projects_explainable_scanner_signals_without_ai_call() -> None:
    from dataclasses import replace
    from decimal import Decimal

    from trading_ig_assistant.app.projections.scanner import (
        ScannerIndicatorVM,
        ScannerSignalVM,
    )
    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    snapshot = runtime.read_scanner()
    signal = ScannerSignalVM(
        signal_id="trend-france-40",
        product_epic="IX.D.CAC.IMF.IP",
        strategy_id="trend_follow",
        side="buy",
        data_state="ready",
        entry_low=Decimal("8280"),
        entry_high=Decimal("8282"),
        invalidation=Decimal("8272"),
        target=Decimal("8298"),
        confidence=Decimal("0.7"),
        data_quality=Decimal("0.9"),
        features=(
            ("fast_ema", Decimal("8281.5")),
            ("slow_ema", Decimal("8278.0")),
            ("atr", Decimal("7.25")),
            ("rsi", Decimal("54.5")),
            ("macd", Decimal("1.25")),
        ),
        reason_codes=("TREND_CONFIRMED",),
        provenance=(
            "chart:STREAM",
            "timeframe:M1",
            "price_basis:bid",
            "config:fast_ema_period=9",
            "config:slow_ema_period=21",
            "config:rsi_period=14",
            "config:atr_period=14",
            "config:macd_fast_period=3",
            "config:macd_slow_period=5",
            "config:macd_signal_period=2",
        ),
        generated_at_utc=now,
        valid_until_utc=now.replace(minute=10),
    )
    breakout = replace(
        signal,
        signal_id="breakout-france-40",
        strategy_id="breakout",
        side="flat",
        entry_low=None,
        entry_high=None,
        invalidation=None,
        target=None,
        features=(
            ("support", Decimal("8274")),
            ("resistance", Decimal("8286.5")),
            ("atr", Decimal("7.25")),
        ),
        reason_codes=("NO_CONFIRMED_BREAKOUT",),
    )
    france = replace(
        snapshot.rows[1],
        technical_score=Decimal("72"),
        context_score=Decimal("50"),
        context_level="caution",
        context_components=("index:bullish", "event:medium", "ai:bullish"),
        context_reason_codes=("PRODUCT_EVENT_YELLOW",),
        context_provenance=("official-news:test",),
        signal_direction="bullish",
        recommendation="watch",
        observed_candles=30,
        reason_codes=("MACRO_UNKNOWN",),
        evaluated_at_utc=now,
        strategy_signals=(breakout, signal),
        indicators=(
            ScannerIndicatorVM(
                indicator_id="ema:period:9:value",
                name="ema",
                component=None,
                state="ready",
                value=Decimal("8281.5"),
                required_points=9,
                observed_points=30,
                parameters=("period:9",),
                reason_codes=(),
                provenance=(
                    "timeframe:M1",
                    "source:chart:STREAM",
                    "price_basis:bid",
                    "period:9",
                ),
            ),
            ScannerIndicatorVM(
                indicator_id="recent_levels:period:20:support",
                name="recent_levels",
                component="support",
                state="ready",
                value=Decimal("8274"),
                required_points=20,
                observed_points=30,
                parameters=("period:20",),
                reason_codes=(),
                provenance=(
                    "timeframe:M1",
                    "source:chart:STREAM",
                    "price_basis:bid",
                    "period:20",
                ),
            ),
        ),
    )
    snapshot = replace(snapshot, rows=(snapshot.rows[0], france, *snapshot.rows[2:]))
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language, "DEMO")
    page.set_scanner_snapshot(snapshot)
    page.chart.resolution_combo.setCurrentIndex(
        page.chart.resolution_combo.findData(60)
    )
    page.chart.price_basis_combo.setCurrentIndex(
        page.chart.price_basis_combo.findData(ChartPriceBasis.BID)
    )
    first_timestamp_ms = int(now.timestamp() * 1000) - (30 * 60_000)
    for index in range(30):
        close = 8270.0 + index
        page.apply_chart_update(
            ChartCandleUpdate(
                epic=france.reference_epic,
                interval="1MINUTE",
                timestamp_ms=first_timestamp_ms + (index * 60_000),
                open=close - 0.5,
                high=close + 1.0,
                low=close - 1.0,
                close=close,
            )
        )
    page.select_reference_epic(france.reference_epic)
    app.processEvents()

    assert page.technical_table.rowCount() == 2
    assert page.indicator_table.rowCount() == 2
    assert page.indicator_table.item(0, 0).text() == "EMA"
    assert page.indicator_table.item(0, 1).text() == "8281.5"
    assert page.indicator_table.item(0, 3).text() == "PRÊT"
    assert page.indicator_table.item(0, 4).text() == "30/9"
    assert "M1" in page.indicator_table.item(0, 5).text()
    assert page.indicator_table.item(1, 0).text() == "Niveaux récents · Support"
    assert page.technical_table.item(0, 0).text() == "breakout"
    assert page.technical_table.item(0, 2).text() == "FLAT"
    assert page.technical_table.currentRow() == 1
    assert page.entry_overlay_check.isEnabled() is True
    assert page.signal_overlay_combo.currentText() == "trend_follow · BUY · Données prêtes"
    assert "stratégie projetée" in page.signal_overlay_combo.toolTip()
    page.signal_overlay_combo.setCurrentIndex(0)
    assert page.technical_table.currentRow() == 0
    assert page.entry_overlay_check.isEnabled() is False
    assert tuple(level.label for level in page.chart._analysis_levels) == (
        "Sup.",
        "Rés.",
    )
    assert "ATR 14 : 7.25" in page.indicator_snapshot_label.text()
    assert "Support : 8274" in page.indicator_snapshot_label.text()
    assert page.ema_overlay_check.isChecked() is False
    assert page.structure_overlay_check.isChecked() is True
    page.signal_overlay_combo.setCurrentIndex(1)
    assert page.technical_table.currentRow() == 1
    assert page.technical_table.item(1, 0).text() == "trend_follow"
    assert page.technical_table.item(1, 2).text() == "BUY"
    assert "Technique 72" in page.technical_summary.text()
    assert "Contexte PRUDENCE · 50/100" in page.technical_summary.text()
    assert "index:bullish" in page.technical_summary.toolTip()
    assert "official-news:test" in page.technical_summary.toolTip()
    assert "fast_ema" in page.technical_detail.toPlainText()
    assert "EMA rapide 9 : 8281.5" in page.indicator_snapshot_label.text()
    assert "EMA lente 21 : 8278" in page.indicator_snapshot_label.text()
    assert "RSI 14 : 54.5" in page.indicator_snapshot_label.text()
    assert "IX.D.CAC.IMF.IP" in page.long_plan_text.text()
    assert "aucun signal READY" in page.short_plan_text.text()
    assert "MACRO_UNKNOWN" in page.no_trade_text.text()
    assert "niveaux attestés trend-france-40" in page.chart.data_context_label.text()
    assert tuple(level.label for level in page.chart._analysis_levels) == (
        "Entrée−",
        "Entrée+",
        "Inv.",
        "Obj.",
    )
    assert tuple(level.label_position for level in page.chart._analysis_levels) == (
        0.62,
        0.70,
        0.78,
        0.86,
    )
    assert tuple(series.label for series in page.chart._analysis_series) == (
        "EMA R",
        "EMA L",
    )
    assert tuple(len(series.points) for series in page.chart._analysis_series) == (21, 9)
    assert len(page.chart._analysis_curve_items) == 2
    assert page.indicator_panel_combo.isEnabled() is True
    assert page.indicator_panel_combo.currentData() == "atr"
    assert page.indicator_panel_combo.currentText() == "ATR 14"
    assert page.chart._indicator_panel is not None
    assert page.chart._indicator_panel.label == "ATR 14"
    assert len(page.chart._indicator_panel.series[0].points) == 16
    assert page.chart._indicator_panel.minimum == 0.0
    assert page.chart._indicator_panel.maximum > 0.0
    page.indicator_panel_combo.setCurrentIndex(
        page.indicator_panel_combo.findData("none")
    )
    assert page.indicator_panel_combo.currentData() == "none"
    assert page.chart._indicator_panel is None
    page.signal_overlay_combo.setCurrentIndex(0)
    page.signal_overlay_combo.setCurrentIndex(1)
    assert page.indicator_panel_combo.currentData() == "none"
    assert page.chart._indicator_panel is None
    page.indicator_panel_combo.setCurrentIndex(
        page.indicator_panel_combo.findData("rsi")
    )
    assert page.indicator_panel_combo.currentData() == "rsi"
    assert page.indicator_panel_combo.currentText() == "RSI 14"
    assert page.chart._indicator_panel is not None
    assert page.chart._indicator_panel.label == "RSI 14"
    assert len(page.chart._indicator_panel.series[0].points) == 15
    assert len(page.chart._indicator_curve_items) == 1
    assert page.chart._indicator_plot.isHidden() is False
    assert page.chart._indicator_legend.isVisible() is False
    page.signal_overlay_combo.setCurrentIndex(0)
    page.signal_overlay_combo.setCurrentIndex(1)
    assert page.indicator_panel_combo.currentData() == "rsi"
    page.indicator_panel_combo.setCurrentIndex(
        page.indicator_panel_combo.findData("macd")
    )
    assert page.indicator_panel_combo.currentText() == "MACD 3/5/2"
    assert page.chart._indicator_panel is not None
    assert page.chart._indicator_panel.label == "MACD 3/5/2"
    assert len(page.chart._indicator_panel.series) == 3
    assert len(page.chart._indicator_curve_items) == 3
    assert page.chart._indicator_legend.isVisible() is True
    assert page.chart._indicator_panel.minimum < 0 < page.chart._indicator_panel.maximum
    page.indicator_panel_combo.setCurrentIndex(
        page.indicator_panel_combo.findData("rsi")
    )
    refreshed_signal = replace(
        signal,
        signal_id="trend-france-40-next-candle",
        generated_at_utc=now.replace(minute=1),
    )
    refreshed_breakout = replace(
        breakout,
        signal_id="breakout-france-40-next-candle",
        generated_at_utc=now.replace(minute=1),
    )
    refreshed_france = replace(
        france,
        strategy_signals=(refreshed_breakout, refreshed_signal),
        evaluated_at_utc=now.replace(minute=1),
    )
    page.set_scanner_snapshot(
        replace(
            snapshot,
            generation_id=snapshot.generation_id + 1,
            rows=(snapshot.rows[0], refreshed_france, *snapshot.rows[2:]),
        )
    )
    app.processEvents()
    assert page.technical_table.currentRow() == 1
    assert page.signal_overlay_combo.currentText() == "trend_follow · BUY · Données prêtes"
    assert page.indicator_panel_combo.currentData() == "rsi"
    assert page._selected_signal is not None
    assert page._selected_signal.signal_id == "trend-france-40-next-candle"
    page.invalidation_overlay_check.setChecked(False)
    assert tuple(level.label for level in page.chart._analysis_levels) == (
        "Entrée−",
        "Entrée+",
        "Obj.",
    )
    language.set_locale("en_US")
    page.retranslate_ui()
    assert page.overlay_title.text() == "Displayed signal:"
    assert page.technical_table.currentRow() == 1
    assert page.signal_overlay_combo.currentText() == "trend_follow · BUY · Data ready"
    assert "strategy projected" in page.signal_overlay_combo.toolTip()
    assert tuple(level.label for level in page.chart._analysis_levels) == (
        "Entry−",
        "Entry+",
        "Tgt.",
    )
    assert tuple(series.label for series in page.chart._analysis_series) == (
        "EMA F",
        "EMA S",
    )
    assert page.indicator_panel_label.text() == "Lower panel:"
    assert page.indicator_panel_combo.currentText() == "RSI 14"
    assert "UNKNOWN" in page.ai_status.text()
    emitted: list[bool] = []
    page.macro_open_requested.connect(lambda: emitted.append(True))
    page.ai_open_button.click()
    assert emitted == [True]

    page.close()
    language.close()


@pytest.mark.parametrize(("epic", "scanner_reference"), [
    ("CS.D.CFEGOLD.CEF.IP", "CS.D.CFEGOLD.CEF.IP"),
    ("IX.D.NASDAQ.IEN.IP", "IX.D.NASDAQ.IFD.IP"),
    ("EN.D.CL.FWE3.IP", None),
])
def test_watchlist_five_minute_indicators_are_exact_and_do_not_need_a_scanner_signal(
    epic, scanner_reference,
) -> None:
    from decimal import Decimal

    from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    now = datetime(2026, 12, 15, 17, tzinfo=UTC)
    snapshot = TradingRuntime(now_provider=lambda: now).read_scanner()
    if scanner_reference is not None:
        signal = ScannerSignalVM(
            signal_id="fixture-scanner-m1", product_epic=scanner_reference, strategy_id="breakout",
            side="buy", data_state="ready", entry_low=Decimal(70), entry_high=Decimal(71),
            invalidation=Decimal(68), target=Decimal(75), confidence=None, data_quality=None,
            features=(), reason_codes=(), provenance=("timeframe:M1", "price_basis:bid"),
            generated_at_utc=now, valid_until_utc=now.replace(minute=5),
        )
        snapshot = replace(snapshot, rows=tuple(
            replace(row, technical_score=Decimal(75), strategy_signals=(signal,))
            if row.reference_epic == scanner_reference else row for row in snapshot.rows
        ))
    catalogue = build_catalogue_projection(
        generation_id=0, query="fixture", generated_at_utc=now,
        products=(TradableProduct(epic, "Produit exact", ProductType.CASH_OR_DFB),),
    )
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language, "DEMO")
    try:
        page.set_tracked_products(catalogue.rows)
        page.set_scanner_snapshot(snapshot)
        page.show()
        start = int(now.timestamp()) * 1000

        def chart_update(index):
            price = 100.0 + index / 10
            return ChartCandleUpdate(
                epic=epic, interval="1MINUTE", timestamp_ms=start + index * 60_000,
                raw={
                    **{f"BID_{key}": price for key in ("OPEN", "HIGH", "LOW", "CLOSE")},
                    **{f"OFR_{key}": price + 0.4 for key in ("OPEN", "HIGH", "LOW", "CLOSE")},
                },
            )

        for index in range(111):
            if index != 107:
                page.apply_chart_update(chart_update(index))
        page._flush_chart_update()
        assert not page.ema_overlay_check.isEnabled()
        assert "Historique continu insuffisant" in page.indicator_snapshot_label.text()

        # A late M1 update completes the previous 5-minute candle without inventing its prices.
        page.apply_chart_update(chart_update(107))
        page._flush_chart_update()
        assert page.chart.current_interval_seconds() == 300
        assert page.chart.current_price_basis() is ChartPriceBasis.MID
        assert f"{epic} · M5/MID · 22 bougies clôturées" in page.indicator_snapshot_label.text()
        assert page.indicator_panel_combo.findData("rsi") > 0
        assert page.indicator_panel_combo.findData("atr") > 0
        assert page.ema_overlay_check.isEnabled()
        assert [series.label for series in page.chart._analysis_series] == ["EMA 9", "EMA 21"]
        assert not page.chart._analysis_levels and not page.entry_overlay_check.isEnabled()
        assert page.technical_table.rowCount() == (1 if epic == scanner_reference else 0)
        if scanner_reference is not None and epic != scanner_reference:
            assert scanner_reference in page.technical_summary.text()
            assert "Analyse indicative du Scanner" in page.technical_summary.text()
    finally:
        page.close()
        language.close()
        app.processEvents()


def test_watchlist_keeps_indicator_popup_stable_while_bars_arrive() -> None:
    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    now = datetime(2026, 12, 15, 17, tzinfo=UTC)
    epic = "CS.D.CFEGOLD.CEF.IP"
    catalogue = build_catalogue_projection(
        generation_id=0, query="fixture", generated_at_utc=now,
        products=(TradableProduct(epic, "Spot Gold", ProductType.CASH_OR_DFB),),
    )
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language, "DEMO")
    page.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    combo = page.indicator_panel_combo
    view = combo.view()
    view.window().setAttribute(QtCore.Qt.WA_DontShowOnScreen)

    def advance(first, last):
        for index in range(first, last):
            price = 100.0 + index / 10
            page.apply_chart_update(ChartCandleUpdate(
                epic=epic, interval="1MINUTE",
                timestamp_ms=int(now.timestamp()) * 1000 + index * 60_000,
                raw={
                    **{f"BID_{key}": price for key in ("OPEN", "HIGH", "LOW", "CLOSE")},
                    **{f"OFR_{key}": price + 0.4 for key in ("OPEN", "HIGH", "LOW", "CLOSE")},
                },
            ))
        page._flush_chart_update()
        app.processEvents()

    try:
        page.set_tracked_products(catalogue.rows)
        page.show()
        advance(0, 111)
        assert combo.currentData() == "rsi" and combo.findData("macd") < 0
        changed = QtTest.QSignalSpy(combo.currentIndexChanged)
        removed = QtTest.QSignalSpy(combo.model().rowsRemoved)
        combo.showPopup()
        app.processEvents()
        QtTest.QTest.keyClick(view, QtCore.Qt.Key_Down)
        assert view.currentIndex().data(QtCore.Qt.UserRole) == "atr"
        for start in range(111, 176, 5):
            advance(start, start + 5)
            assert view.isVisible() and len(removed) == 0
            assert view.currentIndex().data(QtCore.Qt.UserRole) == "atr"
            assert combo.findData("macd") < 0
        assert "35 bougies" in page.indicator_snapshot_label.text()
        QtTest.QTest.keyClick(view, QtCore.Qt.Key_Return)
        app.processEvents()
        assert combo.currentData() == "atr" and combo.findData("macd") > 0
        assert page.chart._indicator_panel.label == "ATR 14"
        assert len(changed) == 1
        combo.setCurrentIndex(combo.findData("none"))
        combo.showPopup()
        advance(176, 181)
        QtTest.QTest.keyClick(view, QtCore.Qt.Key_Escape)
        app.processEvents()
        assert combo.currentData() == "none" and page.chart._indicator_panel is None

        # Mouse hit target remains valid while the series is being updated.
        combo.showPopup()
        app.processEvents()
        target = combo.model().index(combo.findData("macd"), 0)
        point = view.visualRect(target).center()
        QtTest.QTest.mouseMove(view.viewport(), point)
        advance(181, 186)
        assert view.indexAt(point) == target
        QtTest.QTest.mouseClick(view.viewport(), QtCore.Qt.LeftButton, pos=point)
        app.processEvents()
        assert combo.currentData() == "macd"
        assert page.chart._indicator_panel.label.startswith("MACD")
        advance(186, 191)
        assert combo.currentData() == "macd"
    finally:
        combo.hidePopup()
        page.close()
        language.close()
        app.processEvents()


def test_watchlist_projects_advisory_ai_context_with_scope_and_ttl_guards() -> None:
    from dataclasses import replace
    from decimal import Decimal

    from trading_ig_assistant.app.projections.common import Availability
    from trading_ig_assistant.app.projections.macro import AIEvidenceRowVM
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    now = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    scanner = runtime.read_scanner()
    macro = replace(
        runtime.read_macro(),
        ai_status=Availability.READY,
        ai_model_id="gpt-test",
        ai_prompt_version="market-context-v1",
        ai_scope="GLOBAL-MARKET-CONTEXT",
        ai_summary="Contexte contrasté : attendre une confirmation technique.",
        ai_directional_bias="unknown",
        ai_event_risk="medium",
        ai_confidence=Decimal("0.42"),
        ai_risk_flags=("SOURCE_DIVERSITY_LIMITED",),
        ai_source_signal_ids=("news:1",),
        ai_generated_at_utc=now,
        ai_valid_until_utc=now.replace(minute=10),
        ai_reason_codes=(),
        ai_evidence_rows=(
            AIEvidenceRowVM(
                signal_id="news:1",
                headline="Central bank communication remains cautious",
                source="Official source",
                source_url="https://example.test/news/1",
                excerpt="Policy guidance remains conditional.",
                content_origin="official",
                published_at_utc=now,
            ),
        ),
    )
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language, "DEMO")
    page.set_scanner_snapshot(scanner)
    page.select_reference_epic(scanner.rows[1].reference_epic)
    page.set_macro_snapshot(macro)
    app.processEvents()

    assert "analyse consultative (contexte global de marché)" in page.ai_status.text()
    assert "Biais : UNKNOWN" in page.ai_status.text()
    assert "risque événementiel : MEDIUM" in page.ai_status.text()
    assert "indice interne non calibré : 42.0%" in page.ai_status.text()
    assert "ni un ordre ni une probabilité" in page.ai_status.text()
    assert "Official source" in page.ai_sources.text()
    assert "Central bank communication remains cautious" in page.ai_sources.text()

    page.set_macro_snapshot(replace(macro, ai_scope="IX.D.DAX.IFD.IP"))
    assert "hors périmètre" in page.ai_status.text()
    assert "Aucun biais propre" in page.ai_sources.text()

    page.set_macro_snapshot(replace(macro, ai_status=Availability.STALE))
    assert "analyse consultative périmée" in page.ai_status.text()

    page.close()
    language.close()


def test_watchlist_updates_quotes_incrementally_and_coalesces_chart_renders() -> None:
    from unittest import mock

    from PyQt5 import QtTest

    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    runtime = TradingRuntime(now_provider=lambda: datetime(2026, 11, 9, 15, 0, tzinfo=UTC))
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language)
    snapshot = runtime.read_scanner()
    page.set_scanner_snapshot(snapshot)
    page.show()
    app.processEvents()

    with (
        mock.patch.object(
            page.chart,
            "set_chart_updates",
            wraps=page.chart.set_chart_updates,
        ) as rebuild,
        mock.patch.object(
            page.chart,
            "_render_display_bars",
            wraps=page.chart._render_display_bars,
        ) as render,
    ):
        for _ in range(100):
            page.set_scanner_snapshot(snapshot)
        assert rebuild.call_count == 0

        for close in range(100):
            page.apply_chart_update(
                ChartCandleUpdate(
                    epic="IX.D.NASDAQ.IFD.IP",
                    interval="1MINUTE",
                    timestamp_ms=1_794_236_400_000,
                    open=25000.0,
                    high=25100.0,
                    low=24900.0,
                    close=25000.0 + close,
                )
            )
        QtTest.QTest.qWait(300)
        assert rebuild.call_count == 1
        assert render.call_count == 1

    page.close()
    language.close()


def test_watchlist_updates_keep_hidden_chart_idle_and_replay_all_cached_candles() -> None:
    from unittest import mock

    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    now = datetime(2026, 12, 14, 20, 6, tzinfo=UTC)
    product = TradableProduct(
        epic="GOLD.TEST",
        name="Spot Gold",
        product_type=ProductType.CASH_OR_DFB,
        asset_class=AssetClass.COMMODITIES,
    )
    catalogue = build_catalogue_projection(
        generation_id=0,
        query="",
        products=(product,),
        generated_at_utc=now,
        kind="inventory",
    )
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language)
    page.set_tracked_products(catalogue.rows)
    page.set_scanner_snapshot(TradingRuntime(now_provider=lambda: now).read_scanner())
    page.chart.resolution_combo.setCurrentIndex(page.chart.resolution_combo.findData(60))
    candle = ChartCandleUpdate(
        epic=product.epic,
        interval="1MINUTE",
        timestamp_ms=int(now.timestamp() * 1000),
        open=3680.0,
        high=3685.0,
        low=3670.0,
        close=3681.0,
    )
    page.apply_chart_update(candle)
    page.show()
    app.processEvents()
    assert page.chart.display_bar_count() == 1

    with mock.patch.object(
        page.chart, "_render_display_bars", wraps=page.chart._render_display_bars
    ) as render:
        for _ in range(100):
            page.set_catalogue_snapshot(catalogue)
        render.assert_not_called()

        page.tabs.setCurrentWidget(page.technical_panel)
        page.apply_chart_update(replace(candle, timestamp_ms=candle.timestamp_ms + 60_000))
        page.apply_chart_update(replace(candle, timestamp_ms=candle.timestamp_ms + 120_000))
        assert not page._chart_flush_timer.isActive()
        render.assert_not_called()
        assert page.chart.display_bar_count() == 1

        page.tabs.setCurrentWidget(page.chart_panel)
        render.assert_called_once()
        assert page.chart.display_bar_count() == 3

        page.apply_chart_update(replace(candle, timestamp_ms=candle.timestamp_ms + 180_000))
        page.apply_chart_update(replace(candle, timestamp_ms=candle.timestamp_ms + 240_000))
        QtTest.QTest.qWait(300)
        assert render.call_count == 2
        assert page.chart.display_bar_count() == 5

    page.close()
    language.close()


def test_catalogue_adds_and_watchlist_removes_only_exact_current_products() -> None:
    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
    from trading_ig_assistant.ui.shell.page_router import PageRouter

    app = _application()
    now = datetime(2026, 11, 10, 14, 0, tzinfo=UTC)
    snapshot = build_catalogue_projection(
        generation_id=0,
        query="",
        products=(
            TradableProduct(
                epic="LIVE.FRANCE.BARRIER.BUY",
                name="France 40 Barrières Achat",
                product_type=ProductType.BARRIER,
                asset_class=AssetClass.INDICES,
                bid=8300.0,
                offer=8302.0,
            ),
            TradableProduct(
                epic="LIVE.US.TECH.BARRIER.BUY",
                name="US Tech 100 Barrières Achat",
                product_type=ProductType.BARRIER,
                asset_class=AssetClass.INDICES,
            ),
        ),
        generated_at_utc=now,
        kind="inventory",
    )
    language = LanguageManager("fr_FR")
    stack = QtWidgets.QStackedWidget()
    router = PageRouter(stack, language, AppConfig())
    changes: list[tuple[str, ...]] = []
    router.followed_product_epics_changed.connect(changes.append)
    router.set_catalogue_snapshot(snapshot)
    router.set_followed_product_epics(())
    router.open_page("watchlist")

    watchlist = router._pages["watchlist"]
    assert isinstance(watchlist, WatchlistPage)
    assert watchlist.market_list.count() == 0

    router.open_page("scanner")
    scanner = router._pages["scanner"]
    assert isinstance(scanner, ScannerPage)
    source_row = scanner.model.row_for_epic("LIVE.FRANCE.BARRIER.BUY")
    assert source_row is not None
    proxy_index = scanner.proxy.mapFromSource(scanner.model.index(source_row, 0))
    scanner.table.selectRow(proxy_index.row())
    app.processEvents()
    scanner.follow_button.click()
    app.processEvents()

    assert router.current_key == "watchlist"
    assert changes == [("LIVE.FRANCE.BARRIER.BUY",)]
    assert watchlist.market_list.count() == 1
    assert watchlist.market_list.currentItem().data(QtCore.Qt.UserRole) == (
        "LIVE.FRANCE.BARRIER.BUY"
    )
    assert "France 40 Barrières Achat" in watchlist.chart.product_label.text()

    watchlist.remove_product_button.click()
    app.processEvents()
    assert changes[-1] == ()
    assert watchlist.market_list.count() == 0
    assert watchlist.remove_product_button.isEnabled() is False

    stack.close()
    language.close()


@pytest.mark.parametrize(
    ("tab", "direction", "recommendation"),
    [
        (1, "bullish", "candidate"),
        (2, "bullish", "candidate"),
        (3, "bearish", "candidate"),
        (4, "flat", "watch"),
    ],
)
def test_scanner_market_tabs_follow_the_exact_catalogue_product(
    tab, direction, recommendation
) -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.shell.page_router import PageRouter

    app = _application()
    language = LanguageManager()
    stack = QtWidgets.QStackedWidget()
    router = PageRouter(stack, language)
    scanner_snapshot = TradingRuntime().read_scanner()
    row = replace(
        scanner_snapshot.rows[0], signal_direction=direction, recommendation=recommendation
    )
    router.set_scanner_snapshot(replace(scanner_snapshot, rows=(row,)))
    router.set_catalogue_snapshot(_scanner_catalogue((row.reference_epic,)))
    router.open_page("scanner")
    scanner = stack.currentWidget()
    scanner.tabs.setCurrentIndex(tab)
    panel = scanner.tabs.currentWidget()
    changes = []
    router.followed_product_epics_changed.connect(changes.append)

    panel.table.selectRow(0)
    assert panel.follow_button.isEnabled()
    panel.follow_button.click()
    assert router.current_key == "watchlist"
    assert stack.currentWidget().market_list.currentItem().data(QtCore.Qt.UserRole) == (
        row.reference_epic
    )
    router.open_page("scanner")
    panel.table.activated.emit(panel.proxy.index(0, 0))
    assert router.current_key == "watchlist"
    assert changes == [(row.reference_epic,)]

    stack.close()
    language.close()
    app.processEvents()


@pytest.mark.parametrize("switch_account", [False, True])
def test_scanner_requires_an_explicit_choice_for_linked_products(monkeypatch, switch_account):
    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.domain.market_navigation import IGProductMarketBinding
    from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.shell.page_router import PageRouter

    app = _application()
    language = LanguageManager()
    stack = QtWidgets.QStackedWidget()
    snapshot = TradingRuntime().read_scanner()
    row = snapshot.rows[0]
    bound_products = ("PRODUCT.BUY", "PRODUCT.SELL")
    config = AppConfig(
        product_market_bindings=tuple(
            IGProductMarketBinding(
                product, CanonicalUnderlyingId(row.underlying_id), row.reference_epic, ("test",)
            )
            for product in bound_products
        )
    )
    router = PageRouter(stack, language, config)
    router.set_market_context("DEMO", "account-one")
    router.set_scanner_snapshot(replace(snapshot, rows=(row,)))
    router.set_catalogue_snapshot(_scanner_catalogue((*bound_products, "UNRELATED")))
    router.open_page("scanner")
    scanner = stack.currentWidget()
    scanner.tabs.setCurrentIndex(1)
    panel = scanner.tabs.currentWidget()
    changes = []
    router.followed_product_epics_changed.connect(changes.append)

    def choose(_parent, _title, _label, items, _index, _editable):
        assert items == tuple(f"Same market name [{epic}]" for epic in bound_products)
        if switch_account:
            router.set_market_context("DEMO", "account-two")
        return items[1], True

    monkeypatch.setattr(QtWidgets.QInputDialog, "getItem", choose)
    panel.table.selectRow(0)
    panel.table.activated.emit(panel.proxy.index(0, 0))
    assert router._followed_product_epics == ()
    panel.follow_button.click()
    assert changes == ([] if switch_account else [("PRODUCT.SELL",)])
    assert router.current_key == ("scanner" if switch_account else "watchlist")

    stack.close()
    language.close()
    app.processEvents()


def test_scanner_keeps_the_current_page_when_only_unlinked_products_exist(monkeypatch):
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.shell.page_router import PageRouter

    app = _application()
    language = LanguageManager()
    stack = QtWidgets.QStackedWidget()
    router = PageRouter(stack, language)
    snapshot = TradingRuntime().read_scanner()
    row = snapshot.rows[0]
    messages = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "information", lambda _parent, _title, text: messages.append(text)
    )
    router.set_scanner_snapshot(replace(snapshot, rows=(row,)))
    router.set_catalogue_snapshot(_scanner_catalogue(("UNRELATED",)))
    router.open_page("scanner")
    scanner = stack.currentWidget()
    scanner.tabs.setCurrentIndex(1)
    panel = scanner.tabs.currentWidget()
    panel.table.selectRow(0)
    panel.table.activated.emit(panel.proxy.index(0, 0))
    assert router._followed_product_epics == ()
    panel.follow_button.click()

    assert router.current_key == "scanner"
    assert len(messages) == 1 and row.reference_epic in messages[0]
    assert router._followed_product_epics == ()

    stack.close()
    language.close()
    app.processEvents()


def test_chart_restart_distinguishes_ready_strategies_from_directional_signals():
    from datetime import timedelta

    from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    closed = datetime(2026, 12, 18, 14, 6, tzinfo=UTC)
    now = closed + timedelta(seconds=59)
    epic = "IX.D.CAC.IMF.IP"
    base = TradingRuntime(now_provider=lambda: now).read_scanner()
    original = next(row for row in base.rows if row.reference_epic == epic)
    flat = ScannerSignalVM(
        signal_id="breakout", product_epic=epic, strategy_id="breakout", side="flat",
        data_state="ready", entry_low=None, entry_high=None, invalidation=None, target=None,
        confidence=None, data_quality=None, features=(), reason_codes=("NO_CONFIRMED_BREAKOUT",),
        provenance=("timeframe:M1", "price_basis:bid",
                    "source:chart:CACHE+STREAM:trailing-candle-excluded"),
        generated_at_utc=closed, valid_until_utc=closed + timedelta(minutes=5),
    )
    pullback = replace(flat, strategy_id="pullback", signal_id="pullback",
                       reason_codes=("NO_PULLBACK_ZONE",))
    trend = replace(flat, strategy_id="trend_follow", signal_id="trend", side="sell",
                    reason_codes=("TREND_CONFIRMED",))
    mixed = replace(original, observed_candles=406, strategy_signals=(flat, pullback, trend))
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language, "DEMO", now_provider=lambda: now)
    page.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    page.integrate_chart()
    try:
        page.set_scanner_status(generation_id=base.generation_id, rest_status="connected",
                                stream_status="live")
        page.set_scanner_snapshot(replace(base, execution_rows=(mixed,)))
        page.focus_contract(epic, None, ())
        page.chart.resolution_combo.setCurrentIndex(page.chart.resolution_combo.findData(60))
        basis = page.chart.price_basis_combo
        basis.setCurrentIndex(basis.findData(ChartPriceBasis.MID))
        page.show()
        for minute in (-1, 0):
            page.apply_chart_update(ChartCandleUpdate(
                epic=epic, interval="1MINUTE",
                timestamp_ms=int(closed.timestamp() + minute * 60) * 1000,
                raw={f"{side}_{key}": value for side, value in (("BID", 8099), ("OFR", 8101))
                     for key in ("OPEN", "HIGH", "LOW", "CLOSE")},
            ))
        page._flush_chart_update()
        app.processEvents()
        combo = page.signal_overlay_combo
        assert combo.count() == 3 and combo.currentData() == trend.signal_id
        assert combo.itemText(0).startswith("Cassure · Aucun signal")
        assert combo.itemText(1).startswith("Repli · Aucun signal")
        assert combo.currentText().endswith("Détecté")
        assert sum("Détecté" in combo.itemText(i) for i in range(3)) == 1
        counts = page.indicator_snapshot_label.text()
        assert "Scanner M1/BID · 406 bougies clôturées (historique inclus)" in counts
        assert "Graphique M1/MID · 1 bougie clôturée" in counts
        combo.setCurrentIndex(0)
        assert page.signal_basis.isHidden() and not page.chart._analysis_levels
        combo.setCurrentIndex(2)
        assert not page.signal_basis.isHidden()
        now += timedelta(seconds=1)
        page._expire_chart_signal()
        assert "Nouvelle clôture attendue" in combo.currentText()
        assert all("Détecté" not in combo.itemText(i) for i in range(3))
        language.set_locale("en_US")
        page.retranslate_ui()
        assert "No signal" in combo.itemText(0)
        assert "Awaiting next close" in combo.currentText()
        assert "1 closed bar" in page.indicator_snapshot_label.text()
        latest = replace(trend, generated_at_utc=now, signal_id="new")
        updated = replace(mixed, strategy_signals=(
            flat, replace(pullback, generated_at_utc=now, side="sell",
                          reason_codes=("PULLBACK_CONFIRMED",)), latest,
        ))
        page.set_scanner_snapshot(replace(base, execution_rows=(updated,)))
        assert sum("Detected" in combo.itemText(i) for i in range(3)) == 2
        assert combo.currentData() == latest.signal_id
    finally:
        page.close()
        page.deleteLater()
        app.processEvents()


def test_integrated_chart_exact_favourite():
    import os
    from datetime import timedelta
    from decimal import Decimal
    from math import sin
    from pathlib import Path

    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
    from trading_ig_assistant.domain.market_data import ChartCandleUpdate
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
    from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
    from trading_ig_assistant.ui.theme.theme_manager import ThemeManager

    app = _application()
    old_palette, old_sheet = app.palette(), app.styleSheet()
    ThemeManager().apply(app)
    now = datetime(2026, 12, 18, 10, 34, tzinfo=UTC)
    language = LanguageManager("fr_FR")
    desk = DailyWorkspace(language, AppConfig())
    page = WatchlistPage(language, "DEMO", now_provider=lambda: now)
    desk.install_chart(page)
    desk.setObjectName("AppShell")
    desk.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    desk.resize(1100, 847)
    desk.split.setSizes([625, 475])
    epic, ref = "IX.D.NASDAQ.IEN.IP", "IX.D.NASDAQ.IFD.IP"
    oil, crude = "EN.D.CL.FWE3.IP", "CC.D.CL.UEF.IP"
    products = _scanner_catalogue((epic, oil)).rows
    product = replace(products[0], name="US Tech 100", bid=Decimal(27004), offer=Decimal(27006))
    runtime = TradingRuntime(now_provider=lambda: now)
    base = runtime.read_scanner()
    desk.set_session(runtime.read_account_header())
    desk.set_catalogue(replace(_scanner_catalogue((epic, oil)), rows=(product, products[1])))
    desk.set_market(followed=(FollowedMarketRow(epic, "US Tech 100"),
                              FollowedMarketRow(oil, "Pétrole")))

    def row(code, level):
        template = next(r for r in base.rows if r.reference_epic in (
            (ref,) if code in (epic, ref) else (crude,)
        ))
        signal = ScannerSignalVM(
            signal_id=f"trend-{code}", product_epic=code, strategy_id="trend_follow",
            side="sell", data_state="ready", entry_low=Decimal(level), entry_high=Decimal(level+2),
            invalidation=Decimal(level+8), target=Decimal(level-12),
            confidence=None, data_quality=None, features=(), reason_codes=("TREND_CONFIRMED",),
            provenance=("timeframe:M1", "price_basis:bid"), generated_at_utc=now,
            valid_until_utc=now + timedelta(minutes=5),
        )
        return replace(template, reference_epic=code, strategy_signals=(signal,),
                       observed_candles=194, evaluated_at_utc=now, recommendation="no_trade")

    snapshot = replace(base, rows=(row(ref, 9000), row(crude, 6000)),
                       execution_rows=(row(epic, 27000), row(oil, 8100)))
    page.set_scanner_status(generation_id=base.generation_id, rest_status="connected",
                            stream_status="live")
    page.set_scanner_snapshot(snapshot)
    assert page._selected_epic == epic
    page.chart.resolution_combo.setCurrentIndex(page.chart.resolution_combo.findData(60))
    page.chart.price_basis_combo.setCurrentIndex(
        page.chart.price_basis_combo.findData(ChartPriceBasis.MID)
    )
    desk.show()
    page._options_toggle.click()

    def candle(i):
        def price(j):
            return 27001 + (194-j)*.18 + 5*sin(j/6) + sin(j/1.5)

        o, c = price(i-1), price(i)
        values = dict(OPEN=o, CLOSE=c, HIGH=max(o, c)+.6, LOW=min(o, c)-.6)
        return ChartCandleUpdate(
            epic=epic, interval="1MINUTE", timestamp_ms=int(now.timestamp()*1000)+(i-194)*60000,
            raw={f"{side}_{k}": value + extra for side, extra in (("BID", 0), ("OFR", 2))
                 for k, value in values.items()},
        )

    def screenshot(name):
        if os.environ.get("TRADINGIG_CHART_PROOF") == name:
            target = Path("docs/codex/tasks/2026-12-18_reprise/graphique")
            target.mkdir(parents=True, exist_ok=True)
            app.processEvents()
            assert page.grab().save(str(target / f"{name}.png"))

    try:
        for i in range(195):
            page.apply_chart_update(candle(i))
        page._flush_chart_update()
        app.processEvents()
        if os.environ.get("TRADINGIG_CHART_PROOF") == "avant":
            # Only the historical state of the selector qualifies as the "before" view.
            if not page.signal_overlay_combo.currentData():
                screenshot("avant")
        assert page.signal_overlay_combo.currentData() == f"trend-{epic}"
        assert not page.chart._analysis_levels
        assert "Vente · M1/BID" in page.signal_overlay_combo.currentText()
        assert "Niveaux masqués" in page.indicator_snapshot_label.text()
        assert "194 bougies" in page.indicator_snapshot_label.text()
        assert not page.signal_basis.isHidden()
        screenshot("mid")
        page.chart._on_zoom_requested(.76)
        span = page.chart._view_span_x
        checks = page.studies.checks
        QtTest.QTest.keyClick(checks["atr"], QtCore.Qt.Key_Space)
        QtTest.QTest.mouseClick(checks["macd"], QtCore.Qt.LeftButton)
        assert page.chart._view_span_x == span
        assert len(page.chart._indicator_panels) == 3
        QtTest.QTest.mouseClick(page.signal_basis, QtCore.Qt.LeftButton)
        assert page.chart.current_price_basis() == ChartPriceBasis.BID
        assert [x.value for x in page.chart._analysis_levels] == [27000, 27002, 27008, 26988]
        assert [x.label for x in page.chart._analysis_series] == ["EMA 9", "EMA 21"]
        assert [p.label for p in page.chart._indicator_panels] == [
            "RSI 14", "ATR 14", "MACD 12/26/9",
        ]
        app.processEvents()
        assert page.chart._plot.height() >= 155
        assert page.minimumSizeHint().width() <= page.width()
        screenshot("apres")
        # A new closing minute may change signal IDs, but never the menu being operated.
        original = snapshot.execution_rows[0]
        trend = original.strategy_signals[0]
        combo = page.signal_overlay_combo
        view = combo.view()
        view.window().setAttribute(QtCore.Qt.WA_DontShowOnScreen)

        def renewed(minute):
            breakout = replace(trend, strategy_id="breakout", signal_id=f"break-{minute}")
            fresh = replace(original, selected_signal_id=trend.signal_id,
                            strategy_signals=(breakout, trend))
            return replace(snapshot, execution_rows=(fresh, snapshot.execution_rows[1]))

        page.set_scanner_snapshot(renewed(0))
        assert combo.currentData() == trend.signal_id
        page.set_decision_signals({epic: "break-0"})
        assert combo.currentData() == "break-0"
        page.set_decision_signals({})
        assert combo.currentData() == trend.signal_id
        combo.showPopup()
        app.processEvents()
        QtTest.QTest.keyClick(view, QtCore.Qt.Key_Up)
        assert view.currentIndex().data(QtCore.Qt.UserRole) == "break-0"
        for i in range(1, 5):
            page.apply_chart_update(candle(194+i))
            page._flush_chart_update()
            page.set_scanner_snapshot(renewed(i))
            app.processEvents()
            assert view.isVisible() and view.currentIndex().data(QtCore.Qt.UserRole) == "break-0"
        QtTest.QTest.keyClick(view, QtCore.Qt.Key_Return)
        app.processEvents()
        assert combo.currentData() == "break-4"
        page.set_decision_signals({epic: trend.signal_id})
        assert combo.currentData() == "break-4"  # manual preference has priority
        combo.showPopup()
        app.processEvents()
        target = combo.model().index(1, 0)
        point = view.visualRect(target).center()
        QtTest.QTest.mouseMove(view.viewport(), point)
        page.set_scanner_snapshot(renewed(5))
        assert view.isVisible() and view.indexAt(point) == target
        QtTest.QTest.mouseClick(view.viewport(), QtCore.Qt.LeftButton, pos=point)
        app.processEvents()
        assert combo.currentData() == trend.signal_id
        assert len(page.chart._indicator_panels) == 3
        page.signal_basis.click()
        assert page.chart.current_price_basis() == ChartPriceBasis.MID
        assert page.chart._manual_zoom and page.chart._view_span_x == span
        assert not page.chart._analysis_levels
        checks["levels"].click()
        assert len(page.chart._analysis_levels) == 2  # local S/R, unrelated to the signal
        checks["levels"].click()
        page.signal_basis.click()
        # Clear the Scanner while retaining the studies on the actual price source.
        page.set_scanner_snapshot(replace(snapshot, execution_rows=()))
        assert not page.chart._analysis_levels
        assert "indisponible" in page.signal_overlay_combo.currentText()
        assert len(page.chart._indicator_panels) == 3
        assert checks["rsi"].isChecked()
        page.set_scanner_snapshot(snapshot)
        desk.followed_table.selectRow(1)
        assert page.signal_overlay_combo.currentData() == f"trend-{oil}"
        assert "0/34" in checks["macd"].text()
        assert not page.chart._indicator_panels
        assert all(level.value < 8200 for level in page.chart._analysis_levels)
        desk.followed_table.selectRow(0)
        assert len(page.chart._indicator_panels) == 3
        language.set_locale("en_US")
        page.retranslate_ui()
        assert "Sell · M1/BID" in page.signal_overlay_combo.currentText()
        assert len(page.chart._indicator_panels) == 3
        now += timedelta(minutes=6)
        page._expire_chart_signal()
        assert "expired" in page.signal_overlay_combo.currentText()
        assert not page.chart._analysis_levels
        assert len(page.chart._indicator_panels) == 3
        page.set_scanner_status(generation_id=base.generation_id + 1,
                                rest_status="connected", stream_status="live")
        assert page._selected_signal is None
        page.reset_market_session()
        assert not page.chart._indicator_panels and not page.chart._analysis_levels
        assert not page.chart.display_bar_count()
    finally:
        desk.close()
        app.setStyleSheet(old_sheet)
        app.setPalette(old_palette)


def _scanner_catalogue(epics: tuple[str, ...]):
    return build_catalogue_projection(
        generation_id=0,
        query="",
        products=tuple(
            TradableProduct(
                epic=epic,
                name="Same market name",
                product_type=ProductType.CASH_OR_DFB,
                asset_class=AssetClass.INDICES,
            )
            for epic in epics
        ),
        generated_at_utc=datetime(2026, 12, 8, 8, tzinfo=UTC),
        kind="inventory",
    )


def test_followed_product_uses_its_direct_price_quote_and_local_m1_candle() -> None:
    from trading_ig_assistant.services.quote_candle_fallback_service import (
        QuoteCandleFallbackService,
    )
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    now = datetime(2026, 11, 10, 14, 1, tzinfo=UTC)
    snapshot = build_catalogue_projection(
        generation_id=0,
        query="",
        products=(
            TradableProduct(
                epic="LIVE.FRANCE.BARRIER.BUY",
                name="France 40 Barrières Achat",
                product_type=ProductType.BARRIER,
                asset_class=AssetClass.INDICES,
                bid=8300.0,
                offer=8302.0,
            ),
        ),
        generated_at_utc=now,
        kind="inventory",
    )
    language = LanguageManager("fr_FR")
    page = WatchlistPage(language, "LIVE")
    page.set_tracked_products(snapshot.rows)
    quote = Quote(
        epic="LIVE.FRANCE.BARRIER.BUY",
        bid=8301.0,
        offer=8303.0,
        timestamp_ms=int(now.timestamp() * 1000),
    )
    update = QuoteCandleFallbackService().update(
        quote,
        observed_at_utc=now,
        environment="live",
        account_id="LIVE-A",
    )
    assert update is not None
    page.apply_chart_update(update)
    page.show()
    app.processEvents()

    assert page.market_list.count() == 1
    assert page.chart.display_bar_count() == 1
    assert "LIVE.FRANCE.BARRIER.BUY" in page.chart.data_context_label.text()
    assert "Source IG LIVE" in page.chart.data_context_label.text()

    page.close()
    language.close()


def test_catalogue_controller_loads_full_cached_inventory_without_ig_call(tmp_path) -> None:
    _application()
    cache_path = tmp_path / "product_discovery_demo.json"
    write_discovery_report(
        [
            ProductDiscoveryResult(
                search_term="all",
                candidates_count=2,
                products=[
                    TradableProduct(
                        epic="CS.D.CAC.CFD.IP",
                        name="France 40",
                        product_type=ProductType.CASH_OR_DFB,
                        asset_class=AssetClass.INDICES,
                    ),
                    TradableProduct(
                        epic="CS.D.DAX.CFD.IP",
                        name="Germany 40",
                        product_type=ProductType.CASH_OR_DFB,
                        asset_class=AssetClass.INDICES,
                    ),
                ],
            )
        ],
        cache_path,
    )
    runtime = TradingRuntime()
    controller = CatalogueSearchController(
        runtime,
        cache_path_provider=lambda _environment: cache_path,
    )

    assert controller.load_cached_inventory(IGEnvironment.DEMO) is True

    snapshot = runtime.read_catalogue()
    assert snapshot.kind == "inventory"
    assert snapshot.query is None
    assert [row.epic for row in snapshot.rows] == [
        "CS.D.CAC.CFD.IP",
        "CS.D.DAX.CFD.IP",
    ]
