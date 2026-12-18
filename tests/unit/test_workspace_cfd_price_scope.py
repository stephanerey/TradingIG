"""Exact-contract PRICE and preflight regressions. Read-only synthetic IG data."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest
from PyQt5 import QtWidgets
from test_cfd_fx_quote import _night_eur_usd
from test_gui_v2_catalogue import _wait_followed
from test_gui_v2_selected_market_stream import FakeStreamAdapter
from test_ig_manual_demo import _market_body, _transaction_body
from test_manual_demo_execution import ACCOUNT, NOW

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    IGManualDemoAdapter,
)
from trading_ig_assistant.adapters.ig_rest import HttpResponse, IGRestAdapter, IGSession
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.projections.cfd_fx_quote import EUR_USD_EPIC
from trading_ig_assistant.app.projections.order_ticket import manual_contract
from trading_ig_assistant.app.qt_catalogue_controller import CatalogueSearchController
from trading_ig_assistant.app.qt_market_stream_controller import CatalogueMarketStreamController
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, Quote
from trading_ig_assistant.domain.market_navigation import (
    initial_demo_watchlist_epics,
    initial_ig_reference_epics,
)
from trading_ig_assistant.domain.products import ProductType, TradableProduct
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import ManualDemoExecution

FAVOURITES = initial_demo_watchlist_epics()
GOLD = "CS.D.CFEGOLD.CEF.IP"
OTHER = "SH.D.NEW.CFD.IP"
STERLING = {"EUR/GBP": "CS.D.EURGBP.CFD.IP", "GBP/EUR": "CS.D.GBPEUR.CFD.IP"}


class _Gateway:
    """No connection, no broker command. A v2 batch and v3 details have different fields."""

    def __init__(self):
        self.individual = []
        self.euro_terms = True
        self.methods = []
        self.failure = None
        self.fx_error = None
        self.fx_scale = 10000
        self.fx_instrument = {}
        self.other_currency = "EUR"
        self.sterling_pair = None
        self.searches = []

    def _details(self, epic, *, full=True):
        body = _market_body()
        kind = "COMMODITIES" if epic.startswith(("CS.", "CC.")) else "INDICES"
        instrument = body["instrument"]
        instrument.update(epic=epic, type="SHARES" if epic == OTHER else kind)
        if epic == "CC.D.CL.SYN.IP":
            instrument.update(type="COMMODITIES", expiry="JUN-29")
        if full:
            instrument["unit"] = "CONTRACTS"
        if epic == OTHER:
            instrument["currencies"] = [{"code": self.other_currency, "isDefault": True}]
        if epic in STERLING.values():
            assert epic == STERLING[self.sterling_pair]
            base, counter = self.sterling_pair.split("/")
            instrument.update(
                type="CURRENCIES", name=self.sterling_pair, onePipMeans=f"0.0001 {counter}/{base}",
                currencies=[{"code": counter, "isDefault": True}],
            )
            bid = 8460 if base == "EUR" else 11810
            body["snapshot"].update(scalingFactor=10000, bid=bid, offer=bid + 1)
        if epic == EUR_USD_EPIC:
            instrument.update(
                type="CURRENCIES", name="EUR/USD", onePipMeans="0.0001 USD per EUR",
                currencies=[{"code": "USD", "isDefault": True}],
            )
            instrument.update(self.fx_instrument)
            body["snapshot"].update(
                scalingFactor=self.fx_scale, bid=1.033 * self.fx_scale,
                offer=1.034 * self.fx_scale,
            )
        if epic == GOLD or (epic == "IX.D.NASDAQ.IFD.IP" and not self.euro_terms):
            eur = {"code": "EUR", "isDefault": False}
            if self.euro_terms and full:
                eur["valueOfOnePip"] = "0.75"
            # The first listed currency isn't necessarily the default.
            instrument["currencies"] = [eur, {"code": "USD", "isDefault": True}]
        return body

    def request(self, method, url, *, headers, json_body, timeout):
        self.methods.append(method)
        assert method == "GET"
        request = urlsplit(url)
        path = request.path.removeprefix("/gateway/deal/")
        if path == "accounts":
            result = {"accounts": [{
                "accountId": ACCOUNT, "accountType": "CFD", "accountName": "Fictif",
                "currency": "EUR", "preferred": True, "status": "ENABLED",
                "balance": {"balance": 1000, "available": 1000, "deposit": 0, "profitLoss": 0},
            }]}
        elif path == "markets" and "searchTerm" in parse_qs(request.query):
            assert headers["VERSION"] == "1"
            term, = parse_qs(request.query)["searchTerm"]
            self.searches.append(term)
            # Ignore an unrelated pair even when the search returns it first.
            result = {"markets": [{
                "epic": EUR_USD_EPIC, "instrumentName": "EUR/USD",
                "instrumentType": "CURRENCIES", "expiry": "-", "marketStatus": "TRADEABLE",
            }]}
            if term == self.sterling_pair:
                result["markets"].append({
                    "epic": STERLING[term], "instrumentName": term,
                    "instrumentType": "CURRENCIES", "expiry": "-", "marketStatus": "TRADEABLE",
                })
        elif path == "markets":
            epics = parse_qs(request.query)["epics"][0].split(",")
            result = {"marketDetails": [self._details(epic, full=False) for epic in epics]}
        elif path.startswith("markets/"):
            epic = path.split("/")[1]
            self.individual.append(epic)
            if epic == EUR_USD_EPIC and self.fx_error:
                return HttpResponse(self.fx_error, {}, {"errorCode": "invalid.input"})
            if self.failure:
                return HttpResponse(self.failure, {}, {"errorCode": "invalid.input"})
            result = self._details(epic)
        elif path == "history/transactions":
            result = _transaction_body()
        elif path == "workingorders":
            result = {"workingOrders": []}
        elif path == "positions":
            result = {"positions": []}
        else:
            raise AssertionError(path)
        return HttpResponse(200, {}, result)


@pytest.fixture
def feed():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    broker = IGRestAdapter(IGEnvironment.DEMO, http_client=_Gateway())
    broker._session = IGSession("fake", "fake", ACCOUNT, "https://stream.example.test")
    clock = [NOW]
    owner = ActiveIGConnection(IGEnvironment.DEMO, ACCOUNT, broker.get_accounts(), broker)
    runtime = TradingRuntime(now_provider=lambda: clock[0])
    runtime.replace_ig_connection_for_legacy_migration(owner)
    details = CatalogueSearchController(runtime)
    adapters = []

    def make_stream(_session, _account, sink):
        adapters.append(FakeStreamAdapter(sink))
        return adapters[-1]

    refs = initial_ig_reference_epics()
    stream = CatalogueMarketStreamController(
        runtime, adapter_factory=make_stream, now_provider=lambda: clock[0],
        chart_epics=refs, plan_price_epics=refs, manual_demo_enabled=True,
    )
    yield runtime, owner, stream, details, adapters, clock
    _wait_followed(details)
    stream.stop()
    app.processEvents()


def _restore(feed, epics=FAVOURITES):
    runtime, owner, stream, details, adapters, _clock = feed
    details.load_followed_details(epics)
    _wait_followed(details)
    stream.track_epics(epics)
    return adapters[-1].sink, {row.epic: row for row in runtime.read_catalogue().rows}


def _tick(epic, price=8000):
    return Quote(
        epic, price, price + 1, timestamp_ms=int(NOW.timestamp() * 1000),
        raw={"DELAY": "0", "CURRENCY0": "EUR"},
    )


@pytest.mark.parametrize("mode", [TradingMode.MANUAL, TradingMode.AUTOMATIC])
@pytest.mark.parametrize("use_native_usd", [False, True])
def test_four_favourites_prepare_in_their_own_market_without_placing_an_order(
    feed, tmp_path, mode, use_native_usd,
):
    runtime, owner, stream, details, adapters, _clock = feed
    owner.adapter._http_client.euro_terms = not use_native_usd
    sink, rows = _restore(feed)
    broker = IGManualDemoAdapter(owner.adapter, ACCOUNT)
    expected = set(FAVOURITES) - {PILOT_EPIC}
    if use_native_usd:
        expected.add(EUR_USD_EPIC)
    assert set(owner.adapter._http_client.individual) == expected
    details.load_followed_details(FAVOURITES)
    assert details._followed_job is None
    assert all(manual_contract(rows[epic]) for epic in FAVOURITES)
    assert (rows[GOLD].currency, rows[GOLD].point_value) == (
        ("USD", D("1")) if use_native_usd else ("EUR", D("0.75"))
    )
    assert set(FAVOURITES).issubset(stream.subscribed_epics)
    assert len(adapters) == 1
    db = SQLiteStore(tmp_path / "synthetic.sqlite3")
    db.initialize()
    journal = JournalEventRepository(db)
    generation = runtime.generation_id
    prices = (8100, 3600, 26000, 7700)
    for epic, bid in zip(FAVOURITES, prices, strict=True):
        tick = _tick(epic, bid)
        sink.on_quote(replace(tick, raw={**tick.raw, "CURRENCY0": rows[epic].currency}))
    if use_native_usd:
        sink.on_quote(_conversion_tick())

    for epic, bid in zip(FAVOURITES, prices, strict=True):
        native = rows[epic].currency
        read = (
            runtime.read_manual_cfd_quote if mode == TradingMode.MANUAL
            else runtime.read_scanner_cfd_quote
        )

        def quote(epic=epic, read=read, native=native):
            return read(generation, owner, epic, native)

        assert quote().bid == D(bid)
        base = ManualDemoExecution(
            broker, ACCOUNT, journal, lambda: runtime.read_manual_demo_quote(generation),
            now=lambda: NOW, opening_authorized=lambda: True, mutation_authorized=lambda: True,
            fx_quote=lambda code: runtime.read_cfd_fx_quote(generation, owner, "EUR", code),
            portfolio_preferences=AccountTradingPreferences(
                mode=mode, approved_strategies=("breakout",),
            ), fee_per_side=D("0.1"),
        )
        qualify = base.for_manual_cfd if mode == TradingMode.MANUAL else base.for_scanner_cfd
        execution = base if epic == PILOT_EPIC else qualify(
            epic, currency=native, quote=quote, fee_per_side=D("0.1"),
        )
        if mode == TradingMode.MANUAL:
            ticket = execution.prepare_open(epic, "BUY", "0.5", "6", "10")
        else:
            ticket = execution.prepare_scanner_open(
                "TIGD" + "0" * 24, "BUY", signal_id="scanner:breakout:1",
                entry_band=(D(bid), D(bid + 1)), stop_level=D(bid - 5), target_level=D(bid + 11),
            )
        assert ticket.epic == epic and ticket.quote_price == D(bid + 1)
        assert ticket.stop_distance == 6 and ticket.limit_distance == 10
        if native == "USD":
            assert ticket.account_currency == "EUR" and ticket.cfd_contract.currency == "USD"
            assert ticket.fx_rate.bid == D("1.034")
            assert ticket.fx_rate.offer == D("1.035")
            assert ticket.estimated_loss_at_stop == (
                D("3") / D("1.034") * D("1.008") + D("0.1") / D("1.034") * D("1.008")
            )
            assert ticket.estimated_target_gain == D("5") / D("1.035") * D("0.992")
    assert set(owner.adapter._http_client.methods) == {"GET"}


def test_native_usd_is_not_inferred_to_be_eur_from_the_account_or_currency_list(feed):
    runtime, owner, _stream, _details, _adapters, _clock = feed
    owner.adapter._http_client.euro_terms = False
    sink, rows = _restore(feed)
    assert rows[GOLD].currency == rows[GOLD].cfd_terms.currency == "USD"
    sink.on_quote(replace(_tick(GOLD), raw={"DELAY": "0"}))
    for read in runtime.read_manual_cfd_quote, runtime.read_scanner_cfd_quote:
        assert read(runtime.generation_id, owner, GOLD, "EUR") is None
        assert read(runtime.generation_id, owner, GOLD, "USD").offer == 8001


@pytest.mark.parametrize("invalid", [
    {"bid": None}, {"offer": None}, {"snapshot": True}, {"timestamp_ms": None},
    {"raw": {"DELAY": "1"}}, {"raw": {"MARKET_DELAY": "unknown"}},
    {"raw": {"CURRENCY0": "USD"}}, {"raw": {"CURRENCY0": 123}},
    {"bid": 8100}, {"timestamp_ms": int(NOW.timestamp() * 1000) + 1},
])
def test_no_old_pair_reused_for_an_invalid_or_one_sided_update(feed, invalid):
    runtime, owner, _stream, _details, _adapters, _clock = feed
    sink, _rows = _restore(feed, (GOLD,))
    tick = _tick(GOLD)
    args = runtime.generation_id, owner, GOLD, "EUR"
    sink.on_quote(tick)
    assert runtime.read_manual_cfd_quote(*args)
    sink.on_quote(replace(tick, **invalid))
    assert runtime.read_manual_cfd_quote(*args) is None


def test_price_expiry_session_and_generation_are_bound_to_selection(feed):
    runtime, owner, stream, _details, adapters, clock = feed
    sink, _rows = _restore(feed, (GOLD,))
    generation = runtime.generation_id
    read = runtime.read_manual_cfd_quote
    args = generation, owner, GOLD, "EUR"
    sink.on_quote(_tick(GOLD))
    assert read(*args)
    assert read(generation, replace(owner), GOLD, "EUR") is None
    assert read(generation + 1, owner, GOLD, "EUR") is None
    clock[0] += timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
    assert read(*args) is None
    clock[0] = NOW
    owner.adapter._session = replace(owner.adapter.session)
    assert read(*args) is None
    sink.on_quote(_tick(GOLD))
    assert read(*args) is None
    stream.track_epics((GOLD,))
    assert len(adapters) == 2
    adapters[-1].sink.on_quote(_tick(GOLD))
    assert read(*args)
    owner.current_account_id = "another"
    assert read(*args) is None


def test_selecting_indicative_chart_and_unfollowed_stock_uses_only_exact_price(feed):
    runtime, owner, stream, details, adapters, _clock = feed
    products = tuple(
        TradableProduct(epic, epic, ProductType.CASH_OR_DFB) for epic in (GOLD, OTHER)
    )
    runtime.publish_catalogue(build_catalogue_projection(
        generation_id=runtime.generation_id, query="fixture", generated_at_utc=NOW,
        products=products,
    ))
    stream.sync_inventory(runtime.read_catalogue())
    sink = adapters[-1].sink
    read = runtime.read_manual_cfd_quote
    generation = runtime.generation_id
    previous = stream.subscribed_epics
    sink.on_quote(_tick(GOLD))
    assert read(generation, owner, GOLD, "EUR") is None
    for epic in (GOLD, OTHER):
        details.focus_contract(epic)
        stream.focus_contract(epic)
        _wait_followed(details)
        assert epic in stream.subscribed_epics
        assert set(previous).issubset(stream.subscribed_epics)
        assert read(generation, owner, epic, "EUR") is None
        sink.on_quote(_tick(epic))
        assert read(generation, owner, epic, "EUR")
        details.focus_contract(epic)
        assert details._followed_job is None
    assert owner.adapter._http_client.individual == [GOLD, OTHER]
    assert read(generation, owner, GOLD, "EUR") is None
    stream.focus_contract("")
    assert stream.subscribed_epics == previous
    assert read(generation, owner, OTHER, "EUR") is None


@pytest.mark.parametrize("failure", [404, 403, 500])
def test_failed_detail_retries_only_after_selection_change_and_never_on_403(feed, failure):
    runtime, owner, stream, details, _adapters, _clock = feed
    gateway = owner.adapter._http_client
    gateway.failure = failure
    details.focus_contract(GOLD)
    _sink, rows = _restore(feed, (GOLD,))
    assert rows[GOLD].cfd_terms is None
    for _ in range(3):
        stream.sync_inventory(runtime.read_catalogue())
        details.focus_contract(GOLD)
        details.load_followed_details((GOLD,))
        _wait_followed(details)
    assert gateway.individual == [GOLD]
    gateway.failure = None
    details.focus_contract(PILOT_EPIC)
    details.focus_contract(GOLD)
    _wait_followed(details)
    assert gateway.individual == ([GOLD] if failure == 403 else [GOLD, GOLD])
    restored = next(r for r in runtime.read_catalogue().rows if r.epic == GOLD)
    assert (restored.cfd_terms is not None) == (failure != 403)


def test_dated_cfd_enriched_once_and_bound_to_expiry(feed):
    runtime, owner, _stream, details, _adapters, _clock = feed
    epic = "CC.D.CL.SYN.IP"
    sink, rows = _restore(feed, (epic,))
    row = rows[epic]
    assert row.expiry == row.cfd_terms.expiry == "JUN-29"
    assert manual_contract(row)
    details.focus_contract(epic)
    assert details._followed_job is None
    assert owner.adapter._http_client.individual == [epic]
    adapter = IGManualDemoAdapter(owner.adapter, ACCOUNT)
    for qualify in adapter.for_manual_cfd, adapter.for_scanner_cfd:
        child = qualify(epic, currency="EUR")
        assert child.cfd_contract == row.cfd_terms
        assert child.market(epic).expiry == "JUN-29"
    sink.on_quote(_tick(epic))
    args = runtime.generation_id, owner, epic, "EUR"
    assert runtime.read_manual_cfd_quote(*args)
    assert runtime.read_scanner_cfd_quote(*args)
    snapshot = runtime.read_catalogue()
    changed = replace(row, expiry="JUL-29", cfd_terms=replace(row.cfd_terms, expiry="JUL-29"))
    runtime.publish_catalogue(replace(snapshot, rows=(changed,)))
    assert runtime.read_manual_cfd_quote(*args) is None
    assert runtime.read_scanner_cfd_quote(*args) is None


def _conversion_tick(factor=10000):
    return replace(
        _tick(EUR_USD_EPIC), bid=float(D("1.034") * factor), offer=float(D("1.035") * factor),
        raw={"DELAY": "0", "CURRENCY0": "USD", "DLG_FLAG": "DEAL "},
    )


def test_demo_decimal_fx_subscription_waits_for_matching_price_and_expires(feed, monkeypatch):
    runtime, owner, stream, _, _, clock = feed
    gateway = owner.adapter._http_client
    gateway.euro_terms = False
    original = gateway._details

    def details(epic, *, full=True):
        if epic == EUR_USD_EPIC:
            return _night_eur_usd().raw
        return original(epic, full=full)

    monkeypatch.setattr(gateway, "_details", details)
    sink, _ = _restore(feed, (GOLD,))
    args = runtime.generation_id, owner, "EUR", "USD"
    assert stream.subscribed_epics.count(EUR_USD_EPIC) == 1
    sink.on_quote(replace(_tick(GOLD), raw={"CURRENCY0": "USD", "DELAY": "0"}))
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_QUOTE_MISSING"
    assert runtime.read_cfd_fx_quote(*args) is None
    tick = replace(_conversion_tick(1), bid=1.07244, offer=1.07259)
    sink.on_quote(tick)
    quote = runtime.read_cfd_fx_quote(*args)
    assert (quote.bid, quote.offer) == (D("1.07244"), D("1.07259"))
    assert quote.observed_at_utc == quote.received_at_utc == NOW
    # IG DEMO PRICE, 18 December. The catalogue says delayTime=0, whereas
    # the live stream leaves DELAY null, with a padded dealing flag.
    raw = {"CURRENCY0": "USD", "DLG_FLAG": "DEAL         ", "DELAY": None}
    live = replace(tick, bid=1.07304, offer=1.07317, raw=raw)
    sink.on_quote(live)
    current = runtime.read_cfd_fx_quote(*args)
    assert (current.bid, current.offer) == (D("1.07304"), D("1.07317"))
    assert runtime.cfd_fx_blocker(*args) is None
    for invalid in (
        replace(live, raw={**raw, "DELAY": "1"}),
        replace(live, raw={**raw, "DELAY": "unknown"}),
        replace(live, raw={**raw, "MARKET_DELAY": "1"}),
        replace(live, raw={**raw, "CURRENCY0": "EUR"}),
        replace(live, raw={**raw, "DLG_FLAG": "SUSPEND"}),
        replace(live, raw={"CURRENCY0": "USD"}),
        replace(live, raw={"DLG_FLAG": "DEAL"}),
        replace(live, market_state="CLOSED"),
        replace(live, snapshot=True), replace(live, timestamp_ms=None),
        replace(live, bid=10730.4, offer=10731.7), replace(live, offer=None),
        replace(tick, bid=10724.4, offer=10725.9), replace(tick, bid=None),
        replace(tick, raw={"CURRENCY0": "EUR", "DELAY": "0"}), replace(tick, snapshot=True),
    ):
        sink.on_quote(invalid)
        assert runtime.read_cfd_fx_quote(*args) is None
        assert runtime.cfd_fx_blocker(*args) == "CFD_FX_INCOMPATIBLE"
        sink.on_quote(tick)
        assert runtime.read_cfd_fx_quote(*args) == quote
    sink.on_quote(live)
    assert runtime.read_cfd_fx_quote(*args) == current
    clock[0] += timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_QUOTE_STALE"
    assert runtime.read_cfd_fx_quote(*args) is None
    assert set(gateway.methods) == {"GET"}


@pytest.mark.parametrize("factor", [1, 10000])
@pytest.mark.parametrize("account,contract", [("EUR", "USD"), ("USD", "EUR")])
def test_one_attested_fx_lookup_preserves_native_contract_and_normalizes_both_sides(
    feed, factor, account, contract,
):
    runtime, owner, stream, details, _adapters, clock = feed
    owner.accounts[0] = replace(owner.accounts[0], currency=account)
    gateway = owner.adapter._http_client
    gateway.euro_terms = False
    gateway.fx_scale = factor
    epic = GOLD if account == "EUR" else OTHER
    sink, rows = _restore(feed, (epic,))
    args = runtime.generation_id, owner, account, contract
    read = runtime.read_cfd_fx_quote
    assert rows[epic].cfd_terms.currency == contract
    assert EUR_USD_EPIC not in rows
    assert stream.subscribed_epics.count(EUR_USD_EPIC) == 1
    assert gateway.individual.count(EUR_USD_EPIC) == 1
    sink.on_quote(replace(_tick(epic), raw={"CURRENCY0": contract, "DELAY": "0"}))
    assert read(*args) is None
    sink.on_quote(_conversion_tick(factor))
    quote = read(*args)
    assert quote is not None
    assert (quote.bid, quote.offer) == (
        (D("1.034"), D("1.035")) if account == "EUR"
        else (1 / D("1.035"), 1 / D("1.034"))
    )
    assert quote.observed_at_utc == quote.received_at_utc == NOW
    assert read(runtime.generation_id, owner, contract, account) is None
    assert read(runtime.generation_id, replace(owner), account, contract) is None
    assert read(runtime.generation_id + 1, owner, account, contract) is None
    details.focus_contract(epic)
    details.load_followed_details((epic,))
    assert details._followed_job is None and gateway.individual.count(EUR_USD_EPIC) == 1
    clock[0] += timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
    assert read(*args) is None
    clock[0] = NOW
    owner.adapter._session = replace(owner.adapter.session)
    assert read(*args) is None


@pytest.mark.parametrize("change", [
    {"name": "USD/EUR"}, {"type": "INDICES"}, {"expiry": "JAN-29"},
    {"epic": "CS.D.WRONG.CEF.IP"}, {"onePipMeans": "0.01 USD"},
    {"onePipMeans": "0.0001 EUR per USD"},
])
def test_mismatched_exchange_identity_or_units_never_provide_a_rate(feed, change):
    runtime, owner, _stream, _details, _adapters, _clock = feed
    gateway = owner.adapter._http_client
    gateway.euro_terms = False
    gateway.fx_instrument = change
    sink, _rows = _restore(feed, (GOLD,))
    sink.on_quote(_tick(GOLD))
    sink.on_quote(_conversion_tick())
    assert runtime.read_cfd_fx_quote(runtime.generation_id, owner, "EUR", "USD") is None


@pytest.mark.parametrize("invalid", [
    {"bid": None}, {"offer": None}, {"snapshot": True},
    {"raw": {"DELAY": "1"}}, {"raw": {}}, {"raw": {"CURRENCY0": "EUR", "DELAY": "0"}},
    {"market_state": "CLOSED"}, {"bid": 1.034, "offer": 1.035},
    {"raw": {"DLG_FLAG": "SUSPEND ", "DELAY": "0"}},
    {"raw": {"DLG_FLAG": "CLOSED ", "DELAY": "0"}},
])
def test_invalid_fx_tick_clears_previous_rate_without_removing_followed_price(feed, invalid):
    runtime, owner, stream, _details, _adapters, _clock = feed
    owner.adapter._http_client.euro_terms = False
    sink, _rows = _restore(feed, (GOLD,))
    args = runtime.generation_id, owner, "EUR", "USD"
    sink.on_quote(replace(_tick(GOLD), raw={"CURRENCY0": "USD", "DELAY": "0"}))
    sink.on_quote(_conversion_tick())
    assert runtime.read_cfd_fx_quote(*args)
    sink.on_quote(replace(_conversion_tick(), **invalid))
    assert runtime.read_cfd_fx_quote(*args) is None
    assert runtime.read_manual_cfd_quote(runtime.generation_id, owner, GOLD, "USD")
    assert GOLD in stream.subscribed_epics


def test_selecting_a_foreign_stock_requests_fx_once_and_releases_it(feed):
    runtime, owner, stream, details, adapters, _clock = feed
    gateway = owner.adapter._http_client
    gateway.euro_terms = False
    gateway.fx_error = 404
    runtime.publish_catalogue(build_catalogue_projection(
        generation_id=runtime.generation_id, query="fixture", generated_at_utc=NOW,
        products=(TradableProduct(GOLD, GOLD, ProductType.CASH_OR_DFB),),
    ))
    stream.sync_inventory(runtime.read_catalogue())
    previous = stream.subscribed_epics
    assert EUR_USD_EPIC not in previous
    for _ in range(3):
        details.focus_contract(GOLD)
        stream.focus_contract(GOLD)
        _wait_followed(details)
        stream.sync_inventory(runtime.read_catalogue())
    assert gateway.individual == [GOLD, EUR_USD_EPIC]
    assert set(previous).issubset(stream.subscribed_epics)
    sink = adapters[-1].sink
    sink.on_quote(_tick(GOLD))
    sink.on_quote(_conversion_tick())
    assert runtime.read_cfd_fx_quote(runtime.generation_id, owner, "EUR", "USD") is None
    details.focus_contract("")
    stream.focus_contract("")
    assert stream.subscribed_epics == previous

    gateway.fx_error = None
    details.focus_contract(GOLD)
    stream.focus_contract(GOLD)
    _wait_followed(details)
    stream.sync_inventory(runtime.read_catalogue())
    assert gateway.individual == [GOLD, EUR_USD_EPIC, EUR_USD_EPIC]
    sink.on_quote(replace(_tick(GOLD), raw={"CURRENCY0": "USD", "DELAY": "0"}))
    sink.on_quote(_conversion_tick())
    assert runtime.read_cfd_fx_quote(runtime.generation_id, owner, "EUR", "USD")


@pytest.mark.parametrize("price_capacity", [8, 9])
def test_fx_displaces_only_background_catalogue_rows_at_saturation(feed, price_capacity):
    runtime, owner, stream, _details, adapters, _clock = feed
    owner.adapter._http_client.euro_terms = False
    stream._item_budget = price_capacity
    _restore(feed, (GOLD, OTHER))
    protected, focused = "SH.PROTECTED.IP", "SH.SELECTED.IP"
    background = tuple(f"SH.BACKGROUND.{i}.IP" for i in range(5))
    products = tuple(
        TradableProduct(epic, epic, ProductType.CASH_OR_DFB)
        for epic in (protected, focused, *background)
    )
    addition = build_catalogue_projection(
        generation_id=runtime.generation_id, query="fixture", generated_at_utc=NOW,
        products=products,
    )
    snapshot = runtime.read_catalogue()
    runtime.publish_catalogue(replace(snapshot, rows=snapshot.rows + addition.rows))
    stream.protect_epics((protected,))
    stream.sync_scope(background, len(background))
    stream.focus_contract(focused)
    required = {*initial_ig_reference_epics(), GOLD, OTHER, protected, focused}
    assert required.issubset(stream.subscribed_epics)
    assert len(set(stream.subscribed_epics)) == price_capacity
    assert (EUR_USD_EPIC in stream.subscribed_epics) == (price_capacity > len(required))
    assert adapters[-1].chart_subscriptions[-1] == (list(initial_ig_reference_epics()), "1MINUTE")


@pytest.mark.parametrize("pair", ["EUR/GBP", "GBP/EUR"])
def test_discover_sterling_pair_alongside_usd_and_expire_each_rate_independently(feed, pair):
    runtime, owner, stream, details, _adapters, clock = feed
    gateway = owner.adapter._http_client
    gateway.euro_terms = False
    gateway.other_currency = "GBP"
    gateway.sterling_pair = pair
    sink, rows = _restore(feed, (OTHER, GOLD))
    fx_epic = STERLING[pair]
    assert gateway.searches == (["EUR/GBP"] if pair == "EUR/GBP" else ["EUR/GBP", "GBP/EUR"])
    assert gateway.individual.count(fx_epic) == gateway.individual.count(EUR_USD_EPIC) == 1
    assert {fx_epic, EUR_USD_EPIC, GOLD, OTHER} <= set(stream.subscribed_epics)
    assert not {fx_epic, EUR_USD_EPIC}.intersection(rows)
    assert (rows[OTHER].cfd_terms.currency, rows[GOLD].cfd_terms.currency) == ("GBP", "USD")
    scope = runtime.generation_id, owner
    for epic, currency in ((GOLD, "USD"), (OTHER, "GBP")):
        sink.on_quote(replace(_tick(epic), raw={"CURRENCY0": currency, "DELAY": "0"}))
        assert runtime.read_manual_cfd_quote(*scope, epic, currency)
        assert runtime.read_scanner_cfd_quote(*scope, epic, currency)
    read = runtime.read_cfd_fx_quote
    assert read(*scope, "EUR", "GBP") is None
    sink.on_quote(_conversion_tick())
    usd = read(*scope, "EUR", "USD")
    assert (usd.bid, usd.offer) == (D("1.034"), D("1.035"))
    assert read(*scope, "EUR", "GBP") is None
    direct = pair == "EUR/GBP"
    bid = 8500 if direct else 11750
    sterling = replace(
        _tick(fx_epic), bid=bid, offer=bid + 10,
        raw={"DELAY": "0", "CURRENCY0": pair[-3:], "DLG_FLAG": "DEAL  "},
    )
    sink.on_quote(sterling)
    gbp = read(*scope, "EUR", "GBP")
    assert (gbp.bid, gbp.offer) == (
        (D("0.85"), D("0.851")) if direct else (1 / D("1.176"), 1 / D("1.175"))
    )
    assert read(*scope, "EUR", "USD") == usd
    assert read(*scope, "GBP", "USD") is None
    clock[0] += timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
    assert read(*scope, "EUR", "USD") is read(*scope, "EUR", "GBP") is None
    sink.on_quote(replace(sterling, timestamp_ms=int(clock[0].timestamp() * 1000)))
    assert read(*scope, "EUR", "GBP").bid == gbp.bid
    assert read(*scope, "EUR", "USD") is None
    details.load_followed_details((OTHER, GOLD))
    assert details._followed_job is None
    assert set(gateway.methods) == {"GET"}


def test_unsuccessful_pair_discovery_stops_until_reselection_and_does_not_block_usd(feed):
    runtime, owner, stream, details, adapters, _clock = feed
    gateway = owner.adapter._http_client
    gateway.euro_terms = False
    gateway.other_currency = "GBP"
    details.focus_contract(OTHER)
    _restore(feed, (OTHER, GOLD))
    for _ in range(3):
        stream.sync_inventory(runtime.read_catalogue())
        details.load_followed_details((OTHER, GOLD))
        details.focus_contract(OTHER)
        _wait_followed(details)
    assert gateway.searches == ["EUR/GBP", "GBP/EUR"]
    assert not set(STERLING.values()).intersection(stream.subscribed_epics)
    assert not set(STERLING.values()).intersection(gateway.individual)
    sink = adapters[-1].sink
    sink.on_quote(replace(_tick(GOLD), raw={"CURRENCY0": "USD", "DELAY": "0"}))
    sink.on_quote(_conversion_tick())
    args = runtime.generation_id, owner, "EUR"
    assert runtime.read_cfd_fx_quote(*args, "USD")
    assert runtime.read_cfd_fx_quote(*args, "GBP") is None
    gateway.sterling_pair = "EUR/GBP"
    details.focus_contract(GOLD)
    details.focus_contract(OTHER)
    _wait_followed(details)
    stream.sync_inventory(runtime.read_catalogue())
    assert gateway.searches == ["EUR/GBP", "GBP/EUR", "EUR/GBP"]
    assert gateway.individual.count(STERLING["EUR/GBP"]) == 1
    assert {STERLING["EUR/GBP"], EUR_USD_EPIC} <= set(stream.subscribed_epics)
    assert set(gateway.methods) == {"GET"}


def test_unverified_pip_keeps_the_fx_feed_separate_from_execution(feed, monkeypatch):
    runtime, owner, stream, details, _adapters, _clock = feed
    gateway = owner.adapter._http_client
    gateway.euro_terms = False
    normal = gateway._details

    def incomplete(epic, *, full=True):
        body = normal(epic, full=full)
        if epic == GOLD:
            body["instrument"]["onePipMeans"] = "0.01 $/Troy Ounce"
        return body

    monkeypatch.setattr(gateway, "_details", incomplete)
    sink, rows = _restore(feed, (GOLD,))
    assert rows[GOLD].cfd_terms is None and not manual_contract(rows[GOLD])
    assert rows[GOLD].cfd_issue == "CFD_PRICE_UNIT_UNVERIFIED"
    assert gateway.individual.count(EUR_USD_EPIC) == 1
    assert EUR_USD_EPIC in stream.subscribed_epics
    args = runtime.generation_id, owner, "EUR", "USD"
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_QUOTE_MISSING"
    sink.on_quote(replace(_tick(GOLD), raw={"CURRENCY0": "USD", "DELAY": "0"}))
    sink.on_quote(_conversion_tick())
    assert runtime.read_cfd_fx_quote(*args)
    assert runtime.read_manual_cfd_quote(runtime.generation_id, owner, GOLD, "USD") is None
    assert set(gateway.methods) == {"GET"}
