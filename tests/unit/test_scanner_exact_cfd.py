"""Offline PRICE → scanner → workflow → fake account for arbitrary verified watchlist CFDs."""

from contextlib import nullcontext
from copy import copy
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest
from PyQt5 import QtWidgets
from test_eia_petroleum_calendar import source_for as oil_calendar
from test_gui_v2_selected_market_stream import FakeRestAdapter
from test_manual_demo_execution import ACCOUNT, NOW, FakeDemoBroker
from test_workspace_cfd_price_scope import _conversion_tick
from test_workspace_cfd_price_scope import _Gateway as CatalogueFeed

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoDistance,
    DemoPosition,
    VerifiedCfdContract,
)
from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.app import qt_trading_workspace_controller as workspace
from trading_ig_assistant.app.config import AppConfig, IGEnvironment, ScannerExecutionCostConfig
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.projections.cfd_fx_quote import EUR_USD_EPIC
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.app.projections.scanner_exact_cfd import exact_cfd_context
from trading_ig_assistant.app.qt_catalogue_controller import CatalogueSearchController
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.ai_context import (
    AIAnalysisStatus,
    MarketAIAnalysis,
    MarketContextSnapshot,
)
from trading_ig_assistant.domain.analysis import TECHNICAL_STRATEGY_IDS
from trading_ig_assistant.domain.macro_context import (
    ContextSeverity,
    ContextSignal,
    DirectionalBias,
    EventRisk,
)
from trading_ig_assistant.domain.market_data import ChartCandleUpdate, Quote
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchSourceState
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services import manual_demo_execution
from trading_ig_assistant.services.macro_context_service import MacroContextService
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.trading_workspace import TradingWorkspace
from trading_ig_assistant.ui.shell import trading_workspace_binding as binding


class ContractFeed(CatalogueFeed):
    """GET-only synthetic v2/v3 responses. Units differ from our old hand-built terms."""

    def _details(self, epic, *, full=True):
        body = super()._details(epic, full=full)
        if epic in ("IX.D.NASDAQ.IEN.IP", "CS.D.CFEGOLD.CEF.IP", "EN.D.CL.FWE3.IP"):
            oil = epic == "EN.D.CL.FWE3.IP"
            body["instrument"].update(
                type="INDICES" if epic.startswith("IX.") else "COMMODITIES",
                currencies=[{"code": "EUR" if oil else "USD", "isDefault": True}],
                onePipMeans="0.01 USD per barrel" if oil else "1.00",
            )
            body["snapshot"].update(decimalPlacesFactor=4, scalingFactor=100 if oil else 1)
        return body


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


def _watch():
    feeds = (
        "insee-conjoncture-rss", "eurostat-euro-indicators-atom",
        "federal-reserve-monetary-rss", "census-economic-indicators-rss",
        "ecb-press-rss", "eia-today-in-energy",
    )
    return MarketWatchSnapshot(
        True, False, False, (),
        tuple(WatchSourceState(
            feed, feed, "official", 180, "available", NOW, NOW, observed_items=2,
        ) for feed in feeds),
        sentiments=tuple(
            score_market_sentiment(
                market, (), as_of_utc=NOW,
                calendar_covered=True,
            ) for market in CanonicalUnderlyingId
        ),
    )


def _macro(scope):
    until = NOW + timedelta(minutes=5)
    item = ContextSignal(
        "macro-source", "Test", ContextSeverity.GRAY, None, "A cited item", "Local replay",
        None, NOW, until, None, ("ai_evidence",),
    )
    return MarketContextSnapshot(
        1, "snapshot", scope, MacroContextService().build_state((item,), NOW),
        MarketAIAnalysis(
            AIAnalysisStatus.AVAILABLE, "offline", "1", scope, DirectionalBias.BULLISH,
            EventRisk.LOW, D("0.8"), "Fictitious replay", (), (item.signal_id,), NOW, until,
        ), NOW, until, (), ("offline",),
    )


class ReplayBroker(FakeDemoBroker):
    """No network transport. Require the exact catalogue contract, size, price and protections."""

    def for_scanner_cfd(self, epic, *, currency, account_currency="EUR"):
        assert account_currency == self.account.currency
        contract = self.terms
        assert epic == contract.epic and currency == contract.currency
        scoped = copy(self)
        scoped.cfd_contract = contract
        return scoped

    def daily_ledger(self, *, starts_at_utc, ends_at_utc, currency):
        assert self.account.currency == currency and starts_at_utc < ends_at_utc
        return self.ledger

    def market(self, epic):
        assert self.instrument.epic == epic
        return self.instrument

    def open_position(
        self, *, epic, expiry, currency, direction, size, stop_distance, deal_reference,
        before_send, limit_distance,
    ):
        assert (epic, expiry, currency) == (self.terms.epic, self.terms.expiry, self.terms.currency)
        assert size == self.terms.minimum_size and stop_distance > 0 and limit_distance > 0
        self._run_before_send(before_send)
        self._record_write("open", epic, size, direction.value)
        buy = direction == OrderDirection.BUY
        price = self.instrument.offer if buy else self.instrument.bid
        sign = 1 if buy else -1
        position = DemoPosition(
            "TEST", deal_reference, epic, direction, size, currency, price,
            price - sign * stop_distance, price + sign * limit_distance,
            False, False, self.terms.instrument_type, self.terms.contract_size, "TRADEABLE", expiry,
        )
        self.open_positions[position.deal_id] = position
        self._accept(deal_reference, position, "OPEN", "OPENED", direction)
        return deal_reference


def setup_contract_replay(tmp_path, monkeypatch, epic, asset, fee, scope, *, with_watch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(workspace, "datetime", Clock)
    monkeypatch.setattr(manual_demo_execution, "datetime", Clock)
    store = SQLiteStore(tmp_path / "workflow.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    broker = ReplayBroker(journal.list_events)
    familiar = {
        PILOT_EPIC: CanonicalUnderlyingId.FRANCE_40,
        "EN.D.CL.FWE3.IP": CanonicalUnderlyingId.US_CRUDE,
        "IX.D.NASDAQ.IEN.IP": CanonicalUnderlyingId.US_TECH_100,
        "CS.D.CFEGOLD.CEF.IP": CanonicalUnderlyingId.SPOT_GOLD,
    }
    reference = epic in ("CS.D.CFEGOLD.CEF.IP", PILOT_EPIC)
    account_currency = "USD" if epic == PILOT_EPIC and with_watch else "EUR"
    broker.account = replace(broker.account, currency=account_currency)
    native = "USD" if epic.endswith("USD") or familiar.get(epic) in (
        CanonicalUnderlyingId.US_TECH_100, CanonicalUnderlyingId.SPOT_GOLD,
    ) else "EUR"
    broker.terms = VerifiedCfdContract(
        epic, "-", asset.value.upper(), native, D("0.5"), D("1"), D("1"), decimal_places=4,
    )
    broker.instrument = replace(
        broker.instrument, epic=epic, instrument_type=broker.terms.instrument_type,
        decimal_places=4, min_stop=DemoDistance(D("0.1"), "POINTS"), currencies=(native,),
    )
    runtime = TradingRuntime(now_provider=lambda: NOW)
    adapter = FakeRestAdapter()
    adapter.session = replace(adapter.session, current_account_id=ACCOUNT)
    wire = None
    if epic in familiar and epic != PILOT_EPIC:
        wire = ContractFeed()
        rest = IGRestAdapter(IGEnvironment.DEMO, http_client=wire)
        rest._session = adapter.session
        adapter = rest
    connection = ActiveIGConnection(
        environment=IGEnvironment.DEMO, current_account_id=ACCOUNT,
        accounts=[broker.account], adapter=adapter,
    )
    runtime.replace_ig_connection_for_legacy_migration(connection)
    monkeypatch.setattr(runtime, "manual_demo_session", lambda *_: nullcontext(broker))
    gen = runtime.generation_id

    def fx_quote(generation, expected, account_ccy, contract_ccy):
        assert generation == gen and expected is connection
        assert account_ccy == account_currency and contract_ccy == native != account_ccy
        if account_currency == "USD":
            return manual_demo_execution.DemoQuote(D("0.88"), D("0.89"), NOW, NOW)
        if ".NOFX." in epic:
            return None
        timestamp = NOW - timedelta(seconds=60) if ".STALE." in epic else NOW
        return manual_demo_execution.DemoQuote(D("1.12"), D("1.13"), timestamp, timestamp)

    if wire is None:
        monkeypatch.setattr(runtime, "read_cfd_fx_quote", fx_quote)
    header = AccountHeaderVM(
        gen, ACCOUNT, "demo", "CFD", "AUTO", Amount(
            D("1000"), account_currency,
            DataProvenance("replay", NOW, NOW, "demo", Availability.READY),
        ), None, None, None, None, 0, "connected", "live", "ready", NOW,
    )
    assert runtime.publish_account_header(header)
    product = TradableProduct(
        epic, "Custom CFD", ProductType.CASH_OR_DFB, currency=native, asset_class=asset,
        status="TRADEABLE", expiry="-",
    )
    catalogue = build_catalogue_projection(
        generation_id=gen, products=(product,), query="", generated_at_utc=NOW,
    )
    if wire is None:
        assert runtime.publish_catalogue(replace(catalogue, rows=(
            replace(catalogue.rows[0], exact_identity=True, cfd_terms=broker.terms),
        )))
    else:
        from test_gui_v2_catalogue import _wait_followed

        details = CatalogueSearchController(runtime)
        details.load_followed_details((epic,))
        _wait_followed(details)
        contract = next(row for row in runtime.read_catalogue().rows if row.epic == epic)
        assert contract.cfd_terms and contract.cfd_terms.currency == native
        broker.terms = contract.cfd_terms
        broker.instrument = replace(
            broker.instrument, scaling_factor=broker.terms.scaling_factor,
            one_pip_means=wire._details(epic)["instrument"]["onePipMeans"],
        )
        if native != account_currency:
            assert wire.individual.count(EUR_USD_EPIC) == 1
            runtime.publish_cfd_fx_price(gen, connection, _conversion_tick(), NOW)
            assert runtime.read_cfd_fx_quote(gen, connection, account_currency, native)
        assert set(wire.methods) == {"GET"}
    if scope:
        assert runtime.publish_market_context(generation_id=gen, snapshot=_macro(scope))
    config = AppConfig(scanner_execution_costs=ScannerExecutionCostConfig(fee))
    config.trading_preferences = replace(config.trading_preferences, public_watch=True)
    scanner = ScannerSessionController(
        runtime, IGProductMarketBindingRegistry(()), config,
        reference_epics=(epic,) if reference else (),
        now_provider=lambda: NOW,
    )
    watch = _watch() if with_watch else None
    if with_watch and familiar.get(epic) is CanonicalUnderlyingId.US_CRUDE:
        collected = MarketWatchService((oil_calendar(),), journal, now=lambda: NOW)
        collected.collect(discovery_enabled=False, cancelled=lambda: False)
        snapshot = collected.snapshot(running=True, busy=False, discovery_enabled=False)
        watch = replace(snapshot, sources=(*snapshot.sources, *watch.sources))
        oil = next(row for row in watch.sentiments if row.market is CanonicalUnderlyingId.US_CRUDE)
        assert oil.calendar_covered and oil.next_event.source == "EIA"
    if watch is not None:
        scanner.set_market_watch_snapshot(watch)
    errors = []
    scanner.error.connect(errors.append)
    config.set_followed_epics(IGEnvironment.DEMO, ACCOUNT, (epic,))

    def quote(bid, offer):
        broker.instrument = replace(broker.instrument, bid=bid, offer=offer)
        assert runtime.publish_live_catalogue_quote(
            generation_id=gen, received_at_utc=NOW, quote=Quote(
                epic, float(bid), float(offer), timestamp_ms=int(NOW.timestamp() * 1000),
                raw={"CURRENCY0": native, "DELAY": "0"},
            ),
        )

    return (app, runtime, scanner, broker, journal, header, quote, reference, familiar, watch,
            errors, native, config)


@pytest.mark.parametrize(("epic", "asset", "step", "fee", "scope", "revoke"), (
    ("IX.TEST.OTHER.A", AssetClass.INDICES, 1, None, "", False),
    ("SH.TEST.OTHER.A", AssetClass.SHARES, 1, D("0.01"), "", False),
    ("CO.TEST.OTHER.USD", AssetClass.COMMODITIES, 1, None, "", False),
    ("IX.D.NASDAQ.IEN.IP", AssetClass.INDICES, 1, None, "", False),
    ("CS.D.CFEGOLD.CEF.IP", AssetClass.COMMODITIES, 1, None, "", False),
    (PILOT_EPIC, AssetClass.INDICES, 1, D("0.01"), "", False),
    ("EN.D.CL.FWE3.IP", AssetClass.COMMODITIES, -0.2, None, "", False),
    ("IX.TEST.NOFX.USD", AssetClass.INDICES, 1, D("0.01"), "", False),
    ("IX.TEST.STALE.USD", AssetClass.INDICES, 1, None, "", False),
    ("CO.TEST.OTHER.A", AssetClass.COMMODITIES, -0.2, None, "", False),
    ("IX.TEST.OTHER.B", AssetClass.INDICES, 1, D("0.01"), "GLOBAL-MARKET-CONTEXT", False),
    ("CO.TEST.OTHER.B", AssetClass.COMMODITIES, 1, D("0.01"), "CO.TEST.OTHER.B", False),
    ("IX.TEST.OTHER.C", AssetClass.INDICES, 1, None, "", True),
))
def test_exact_price_to_automatic_scanner_with_fake_broker(
    tmp_path, monkeypatch, epic, asset, step, fee, scope, revoke,
):
    (app, runtime, scanner, broker, journal, header, quote, reference, familiar, watch,
     errors, native, config) = setup_contract_replay(
        tmp_path, monkeypatch, epic, asset, fee, scope, with_watch=True,
    )
    quote(D(8000), D("8000.1"))
    ingest = scanner.ingest_chart_update if reference else scanner.ingest_product_chart_update
    for index in range(31):
        # Macro evidence is advisory. Require a second confirmed strategy, using
        # a gradual climb followed by a breakout on the last closed candle.
        if scope:
            price = D(8000) + index * D("0.2") + (1 if index >= 29 else 0)
        else:
            price = D(8000) + index * D(str(step))
        at = NOW - timedelta(minutes=30 - index)
        ingest(ChartCandleUpdate(
            epic, "1MINUTE", int(at.timestamp() * 1000), end_of_candle=index < 30,
            raw={
                "BID_OPEN": str(price), "BID_HIGH": str(price + 1), "BID_LOW": str(price - 1),
                "BID_CLOSE": str(price + D("0.5")),
            },
        ))
    assert not errors
    (row,) = runtime.read_scanner().execution_rows
    identity = familiar[epic].value if epic in familiar else "IG_CFD:" + epic
    assert row.reference_epic == epic and row.underlying_id == identity
    if ".NOFX." in epic or ".STALE." in epic:
        assert row.observed_candles == 30 and row.recommendation != "candidate"
        expected = "CFD_FX_QUOTE_STALE" if ".STALE." in epic else "CFD_FX_NOT_REQUESTED"
        assert expected in row.reason_codes
        assert not broker.writes
        return
    assert row.observed_candles == 30 and row.recommendation == "candidate", row.reason_codes
    assert all(s.product_epic == epic for s in row.strategy_signals)
    assert all(
        r.evaluated_at_utc is None or r.reference_epic == epic for r in runtime.read_scanner().rows
    )
    signal = next(s for s in row.strategy_signals if s.signal_id == row.selected_signal_id)
    entry = ((signal.entry_low + signal.entry_high) / 2).quantize(D("0.0001"))
    if step > 0:
        quote(entry - D("0.1"), entry)
    else:
        quote(entry, entry + D("0.1"))
    controller = workspace.TradingWorkspaceController(runtime, journal, cfd_fee_reader=lambda: fee)
    controller._timer.stop()
    monkeypatch.setattr(binding, "datetime", Clock)
    language = LanguageManager()
    view = TradingWorkspace(language)
    link = binding.TradingWorkspaceBinding(
        view, controller, runtime, config, language, watch=None, save=lambda _: None,
    )
    try:
        link.set_followed((epic,))
        link._set_watch(watch)
        link._render()
        (displayed,) = view._followed
        assert displayed.id == epic and displayed.technical.endswith("/100")
        assert "non identifiée" not in displayed.reason
        controller.set_scope(AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC,
            approved_strategies=tuple(strategy.value for strategy in TECHNICAL_STRATEGY_IDS),
        ))
        controller.set_evidence(
            header, runtime.read_scanner(), watch.sentiments, market_watch=watch,
        )
        controller.set_followed_epics(())
        assert not controller._ideas(controller._scope, NOW)
        controller.set_followed_epics((epic,))
        (idea,) = controller._ideas(controller._scope, NOW)
        assert idea.state == "candidate" and idea.epic == epic
        controller.set_manual_tool_open(True)
        started = []
        with monkeypatch.context() as context:
            context.setattr(controller, "_start", lambda **kwargs: started.append(kwargs))
            controller._tick()
        assert len(started) == 1
        if revoke:
            broker.after_session_attestation = lambda: controller.set_followed_epics(())
        worker = workspace._WorkspaceWorker(controller, controller._scope)
        first = controller.run_operation(worker)
        if revoke:
            assert not broker.writes and first.status == "proposal_changed"
            return
        assert first.status == "confirmed", first
        assert first.history[0].idea.epic == epic
        assert first.ledger.positions[0].epic == epic
        assert first.ledger.positions[0].currency == native
        controller.run_operation(worker)
        assert broker.writes == [("open", epic, D("0.5"), "BUY" if step > 0 else "SELL")]
    finally:
        link._timer.stop()
        controller.close()
        view.close()
        app.processEvents()


def test_exact_calendar_and_publications_cannot_be_borrowed_or_invented():
    watch = _watch()
    assert exact_cfd_context("A", watch, None, now=NOW) is None
    assert exact_cfd_context("A", watch, _macro("B"), now=NOW) is None
    first = exact_cfd_context("A", watch, None, now=NOW, demo_assessments={})
    second = exact_cfd_context("B", watch, None, now=NOW, demo_assessments={})
    assert first.marker != second.marker
    assert exact_cfd_context(
        "A", replace(watch, sources=watch.sources[1:]), None, now=NOW, demo_assessments={},
    ) is None
    calendar = watch.sentiments
    for changes in (dict(timing="hold", event_risk=EventRisk.HIGH),
                    dict(calendar_covered=False, timing="unknown"), dict(contradictory=True)):
        blocked = replace(watch, sentiments=(replace(calendar[0], **changes), *calendar[1:]))
        assert exact_cfd_context("A", blocked, None, now=NOW, demo_assessments={}) is None
        assert exact_cfd_context("A", blocked, _macro("A"), now=NOW) is None
    assert exact_cfd_context("A", watch, _macro("A"), now=NOW + timedelta(minutes=5)) is None


@pytest.mark.parametrize("pending", (False, True))
def test_controller_qualifies_and_manages_exact_manual_position_without_opening(
    tmp_path, monkeypatch, pending,
):
    from test_manual_multi_contract import _ACCOUNT, _EPIC, _ID, _NOW, _Gateway

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    class Current(datetime):
        @classmethod
        def now(cls, tz=None):
            return _NOW.astimezone(tz)

    monkeypatch.setattr(workspace, "datetime", Current)
    monkeypatch.setattr(manual_demo_execution, "datetime", Current)
    ig = _Gateway(tmp_path)
    manual = ig.manual()
    if pending:
        ticket = manual.prepare_pending(_EPIC, "BUY", "0.75", "LIMIT", "3600", "6", "10")
        manual.submit(ticket, openings_blocked=False)
        # Reconnect after execution with a different deal ID from the working order.
        ig.order = None
        ig.position = {
            "position": {
                "dealId": "FILLED", "dealReference": "fill-ref",
                "size": 0.75, "currency": "EUR", "level": 3600,
                "stopLevel": 3594, "limitLevel": 3610, "direction": "BUY",
                "contractSize": "5", "controlledRisk": False,
            },
            "market": {
                "epic": _EPIC, "expiry": "DFB", "instrumentType": "COMMODITIES",
                "marketStatus": "TRADEABLE",
            },
        }
        deal = "FILLED"
    else:
        ticket = manual.prepare_open(_EPIC, "BUY", "0.75", "6", "10")
        manual.submit(ticket, openings_blocked=False)
        deal = _ID
    runtime = TradingRuntime(now_provider=lambda: _NOW)
    connection = ActiveIGConnection(IGEnvironment.DEMO, _ACCOUNT, [], ig.rest)
    runtime.replace_ig_connection_for_legacy_migration(connection)
    gen = runtime.generation_id
    header = AccountHeaderVM(
        gen, _ACCOUNT, "demo", "CFD", "AUTO", Amount(
            D(5000), "EUR", DataProvenance("replay", _NOW, _NOW, "demo", Availability.READY),
        ), None, None, None, None, 1, "connected", "live", "ready", _NOW,
    )
    assert runtime.publish_account_header(header)
    controller = workspace.TradingWorkspaceController(runtime, ig.journal)
    controller._timer.stop()
    try:
        controller.set_scope(AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",),
        ))
        controller.set_evidence(header, runtime.read_scanner(), ())
        controller.set_manual_tool_open(True)
        started = []
        monkeypatch.setattr(controller, "_start", lambda **args: started.append(args))
        controller._tick()
        assert len(started) == 1
        # The exact manual contract can be recovered from confirmed account history.
        worker = workspace._WorkspaceWorker(controller, controller._scope, refresh_ledger=True)
        controller.snapshot = controller.run_operation(worker)
        assert not controller.snapshot.ledger.scanner_position_ids
        assert controller.snapshot.ledger.manual_position_ids == {deal}
        with runtime.manual_demo_session(connection, _ACCOUNT):
            delayed = controller.run_operation(worker)
        assert delayed.status == "busy" and delayed.ledger == controller.snapshot.ledger
        assert len(ig.writes) == 1
        monkeypatch.setattr(
            controller, "_ideas", lambda *_: pytest.fail("position management ran auto openings"),
        )
        if not pending:
            monkeypatch.setattr(runtime, "read_manual_cfd_quote", lambda *_: ig.quote())
            worker.positions_action = ("stop", deal, "3667")
            controller.snapshot = controller.run_operation(worker)
            assert controller.snapshot.ledger.positions[0].stop_level == D("3667")
            assert ig.writes[-1][0] == "PUT"
        # A change in the position after confirmation invalidates the action.
        before = len(ig.writes)
        worker.positions_action = ("close", deal, "")
        ig.position["position"]["size"] = 1
        changed = controller.run_operation(worker)
        assert changed.status == "changed" and len(ig.writes) == before
        ig.position["position"]["size"] = 0.75
        if pending:
            # The fake confirmation gateway uses a single ID for every fill.
            import test_manual_multi_contract as gateway
            monkeypatch.setattr(gateway, "_ID", deal)
        result = controller.run_operation(worker)
        assert result.ledger.positions == () and len(ig.writes) == before + 1
        assert ig.writes[-1][2]["size"] == 0.75
    finally:
        controller.close()
        app.processEvents()
