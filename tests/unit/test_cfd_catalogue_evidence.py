"""Public CFD qualification evidence. Synthetic GET-only transport, no trading calls."""

import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from PyQt5 import QtCore, QtWidgets
from test_scanner_exact_cfd import ContractFeed, _watch
from test_scanner_neutral_news import NOW, _snapshot
from test_technical_research_journal import _runtime_result
from test_workspace_cfd_price_scope import GOLD, _conversion_tick, _restore, _tick
from test_workspace_cfd_price_scope import feed as feed

from trading_ig_assistant.adapters.ig_manual_demo import inspect_cfd_details
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.cfd_fx_quote import EUR_USD_EPIC
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.app.projections.order_ticket import manual_contract
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    demo_news_by_market,
    demo_news_scope,
)
from trading_ig_assistant.app.qt_market_watch_controller import AutomaticMarketNewsResult
from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, ChartCandleUpdate
from trading_ig_assistant.domain.market_sentiment import MarketNewsAnalysisState, SentimentHorizon
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import AssetClass
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.cfd_catalogue_evidence import catalogue_evidence
from trading_ig_assistant.services.cfd_commission import resolve_cash_cfd_fee
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_news_analysis import MarketNewsAssessment
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.product_context_projection_service import (
    ProductContextLevel,
    ProductContextProjection,
)
from trading_ig_assistant.services.scanner_runtime_batch_service import (
    ScannerInputAudit,
    ScannerNewsReading,
)
from trading_ig_assistant.services.technical_research_journal import TechnicalResearchRecorder
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow
from trading_ig_assistant.ui.pages.trading_workspace_presenter import render_scanner_readiness
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager

IEN = "IX.D.NASDAQ.IEN.IP"
OIL = "EN.D.CL.FWE3.IP"
DAX = "IX.D.DAX.IFMM.IP"


def test_ien_missing_native_default_is_distinct_from_absent_eur_terms(feed, monkeypatch):
    runtime, owner, stream, _, _, _ = feed
    gateway = owner.adapter._http_client
    fixture = ContractFeed()
    body = fixture._details(IEN)
    account = inspect_cfd_details(body, expected_epic=IEN, currency="EUR")
    native = inspect_cfd_details(body, expected_epic=IEN)
    assert account.field == "instrument.currencies[].code"
    assert account.detail == "not_offered"
    assert native.terms and native.terms.currency == "USD"

    def without_default(epic, *, full=True):
        raw = fixture._details(epic, full=full)
        if epic == IEN:
            raw["instrument"]["currencies"][0]["isDefault"] = False
        return raw

    monkeypatch.setattr(gateway, "_details", without_default)
    sink, rows = _restore(feed, (IEN,))
    row = rows[IEN]
    assert row.cfd_account.currency == "EUR"
    assert row.cfd_native.currency is None
    assert row.cfd_native.detail == row.cfd_account.detail == "no_default"
    assert row.cfd_field == "instrument.currencies[].isDefault"
    assert row.cfd_issue == "CFD_CURRENCY_UNVERIFIED"
    assert row.fx_lookup_currency == "USD"
    assert not row.cfd_terms and not manual_contract(row)
    assert EUR_USD_EPIC in stream.subscribed_epics
    sink.on_quote(replace(_tick(IEN), raw={"CURRENCY0": "USD", "DELAY": "0"}))
    sink.on_quote(_conversion_tick())
    assert runtime.read_cfd_fx_quote(runtime.generation_id, owner, "EUR", "USD")
    assert not manual_contract(next(r for r in runtime.read_catalogue().rows if r.epic == IEN))
    assert set(gateway.methods) == {"GET"}


def test_fx_discovery_lifecycle_and_incompatible_and_stale_price(feed):
    runtime, owner, _, _, _, clock = feed
    gateway = owner.adapter._http_client
    args = runtime.generation_id, owner, "EUR", "USD"
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_NOT_REQUESTED"
    gateway.fx_error = 404
    gateway.euro_terms = False
    sink, rows = _restore(feed, (GOLD,))
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_PAIR_NOT_FOUND"
    assert rows[GOLD].cfd_account.field == "instrument.currencies[].valueOfOnePip"
    assert rows[GOLD].cfd_native.terms == rows[GOLD].cfd_terms
    assert rows[GOLD].cfd_field is None
    gateway.fx_error = None
    gateway.fx_scale = 300
    broken = owner.adapter.get_market_details(EUR_USD_EPIC)
    assert not runtime.publish_cfd_fx_details(*args[:2], broken)
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_INCOMPATIBLE"
    gateway.fx_scale = 10000
    valid = owner.adapter.get_market_details(EUR_USD_EPIC)
    assert runtime.publish_cfd_fx_details(*args[:2], valid)
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_QUOTE_MISSING"
    sink.on_quote(replace(_tick(GOLD), raw={"CURRENCY0": "USD", "DELAY": "0"}))
    runtime.publish_cfd_fx_price(
        *args[:2],
        replace(
            _conversion_tick(),
            raw={"CURRENCY0": "GBP"},
        ),
        clock[0],
    )
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_INCOMPATIBLE"
    runtime.publish_cfd_fx_price(*args[:2], _conversion_tick(), clock[0])
    assert runtime.cfd_fx_blocker(*args) is None
    rate = runtime.read_cfd_fx_quote(*args)
    assert (rate.bid, rate.offer) == (Decimal("1.034"), Decimal("1.035"))
    clock[0] += timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
    assert runtime.cfd_fx_blocker(*args) == "CFD_FX_QUOTE_STALE"
    assert runtime.read_cfd_fx_quote(*args) is None
    assert runtime.cfd_fx_blocker(args[0] + 1, *args[1:]) == "CFD_FX_INCOMPATIBLE"
    assert set(gateway.methods) == {"GET"}


def test_followed_demo_records_both_ig_versions_without_unknown_fields(feed, monkeypatch, tmp_path):
    _, owner, _, details, _, _ = feed
    gateway = owner.adapter._http_client
    fixture = ContractFeed()
    store = SQLiteStore(tmp_path / "market.sqlite")
    store.initialize()
    details._evidence_journal = repository = JournalEventRepository(store)

    def private(epic, *, full=True):
        body = fixture._details(epic, full=full)
        body["headers"] = {"private": "do-not-store"}
        body["instrument"].update(name="do-not-store", accountId="do-not-store")
        body["instrument"]["currencies"][0]["comment"] = "do-not-store"
        body["snapshot"]["extra"] = "do-not-store"
        return body

    monkeypatch.setattr(gateway, "_details", private)
    _, rows = _restore(feed, (IEN,))
    saved = [event for event in repository.list_events() if event.instrument_id == IEN]
    assert [event.payload["source"] for event in saved] == ["batch_v2", "detail_v3"]
    assert {event.account_ref for event in saved} == {"public:demo:catalogue"}
    assert "unit" not in saved[0].payload["fields"]["instrument"]
    fields = saved[1].payload["fields"]
    assert fields["instrument"]["unit"] == "CONTRACTS"
    assert type(fields["instrument"]["lotSize"]) is int
    assert type(fields["instrument"]["contractSize"]) is str
    assert fields["instrument"]["currencies"] == [{"code": "USD", "isDefault": True}]
    assert inspect_cfd_details(fields, expected_epic=IEN) == rows[IEN].cfd_native
    assert inspect_cfd_details(fields, expected_epic=IEN, currency="EUR") == rows[IEN].cfd_account
    serialized = json.dumps([event.payload for event in repository.list_events()])
    assert "do-not-store" not in serialized and "headers" not in serialized
    assert owner.current_account_id not in serialized
    assert set(gateway.methods) == {"GET"}


def test_sanitized_evidence_preserves_null_and_rejects_live_and_mismatch():
    body = ContractFeed()._details(IEN)
    body["instrument"].update(onePipMeans="sensitive-free-text", unit=None)
    kw = dict(source="detail_v3", observed_at=NOW)
    event = catalogue_evidence(IGEnvironment.DEMO, IEN, body, **kw)
    assert event.payload["fields"]["instrument"]["unit"] is None
    assert event.payload["excluded"] == ["market.instrument.onePipMeans"]
    assert "sensitive-free-text" not in json.dumps(event.payload)
    assert catalogue_evidence(IGEnvironment.LIVE, IEN, body, **kw) is None
    assert catalogue_evidence(IGEnvironment.DEMO, GOLD, body, **kw) is None


@pytest.mark.parametrize(
    "epic, kind, expiry, ccy",
    [
        (GOLD, "CURRENCIES", "-", "USD"),
        (OIL, "COMMODITIES", "JAN-27", "EUR"),
    ],
)
def test_gold_broker_family_and_dated_crude_do_not_inherit_the_cash_tariff(
    epic,
    kind,
    expiry,
    ccy,
):
    body = ContractFeed()._details(epic)
    body["instrument"].update(type=kind, expiry=expiry)
    if epic == GOLD:
        # A bare number is not a unit for a broker CURRENCIES instrument.
        assert inspect_cfd_details(body, expected_epic=epic).field == "instrument.onePipMeans"
        body["instrument"]["onePipMeans"] = "1 USD"
    result = inspect_cfd_details(body, expected_epic=epic)
    terms = result.terms
    assert terms and (terms.instrument_type, terms.expiry, terms.currency) == (kind, expiry, ccy)
    assert terms.point_value == 1
    assert terms.scaling_factor == (100 if epic == OIL else 1)
    assert (
        resolve_cash_cfd_fee(
            None,
            environment=IGEnvironment.DEMO,
            account_currency="EUR",
            contract_currency=ccy,
            asset_class=AssetClass.OTHER if epic == GOLD else AssetClass.COMMODITIES,
            expiry=expiry,
            exact_followed_contract=True,
            size=terms.minimum_size,
            point_value=terms.point_value,
            prices=(Decimal("8020"), Decimal("8022")),
        )
        is None
    )
    if epic == OIL:
        body["snapshot"]["scalingFactor"] = 1
        failed = inspect_cfd_details(body, expected_epic=OIL)
        assert failed.field == "snapshot.scalingFactor"
        assert failed.issue == "CFD_PRICE_UNIT_UNVERIFIED"


def test_german_unfollowed_reference_fee_is_independent_of_ecb_news_coverage():
    market = CanonicalUnderlyingId.GERMANY_40
    snapshot = _snapshot()
    sentiment = score_market_sentiment(market, (), as_of_utc=NOW, calendar_covered=True)
    incomplete = replace(snapshot, sentiments=(sentiment,))
    assert market not in demo_news_by_market(incomplete, {}, now=NOW)
    sources = (
        *incomplete.sources[:-1],
        replace(
            incomplete.sources[-1],
            status="available",
            last_attempt_at_utc=NOW,
            last_success_at_utc=NOW,
            observed_items=2,
        ),
    )
    complete = replace(incomplete, sources=sources)
    assert demo_news_by_market(complete, {}, now=NOW)[market].neutral_sources
    kw = dict(
        environment=IGEnvironment.DEMO,
        account_currency="EUR",
        contract_currency="EUR",
        asset_class=AssetClass.INDICES,
        expiry="-",
        size=Decimal("1"),
        point_value=Decimal(1),
        prices=(Decimal("20000"), Decimal("20002")),
    )
    assert resolve_cash_cfd_fee(None, exact_followed_contract=False, **kw) is None
    assert resolve_cash_cfd_fee(None, exact_followed_contract=True, **kw).source.startswith(
        "ig_fr_"
    )


def test_effective_neutral_is_recorded_separately_from_raw_and_comparison(tmp_path):
    result = _runtime_result()
    item = result.batch.items[0]
    neutral = ProductContextProjection(
        level=ProductContextLevel.CAUTION,
        reason_codes=("NEWS_NEUTRAL",),
        components=("neutral",),
        provenance=("public_watch",),
    )
    first = item.preview.signals[0].signal_id
    audit = ScannerInputAudit(
        "US_TECH_100",
        IEN,
        True,
        True,
        ScannerNewsReading(None, "unknown", "unknown", False, NOW, calendar_covered=True),
        ScannerNewsReading(0, "neutral", "low", False, NOW),
        "COMPARISON_ONLY",
    )
    result = replace(
        result,
        batch=replace(result.batch, items=(replace(item, signal_contexts=((first, neutral),)),)),
        input_audit=((item.product.epic, audit),),
    )
    store = SQLiteStore(tmp_path / "scan.sqlite")
    TechnicalResearchRecorder(store).record(
        result,
        environment=IGEnvironment.DEMO,
        account_id="fiction",
    )
    signals = [
        event.payload
        for event in JournalEventRepository(store).list_events()
        if "signal" in event.payload
    ]
    assert all(row["context"]["reason_codes"] == ["MISSING_CONTEXT"] for row in signals)
    assert sum(row["effective_context"]["reason_codes"] == ["NEWS_NEUTRAL"] for row in signals) == 1
    reading = signals[0]["input_audit"]
    assert reading["deterministic"]["score"] is None
    assert reading["comparison"]["score"] == 0
    assert reading["assisted_policy"] == "COMPARISON_ONLY"


@pytest.mark.parametrize(
    "epic, issue, reference",
    [
        (IEN, "CFD_CURRENCY_UNVERIFIED", "IX.D.NASDAQ.IFD.IP"),
        (GOLD, "CFD_COMMISSION_CURRENCIES", GOLD),
        (OIL, "CFD_COMMISSION_DATED", "CC.D.CL.UEF.IP"),
        (DAX, "CFD_REFERENCE_NOT_FOLLOWED", DAX),
    ],
)
def test_normal_get_and_m1_replay_retain_actual_ig_family_and_blocking_route(
    epic,
    issue,
    reference,
    feed,
    tmp_path,
    monkeypatch,
):
    runtime, owner, _, _, _, clock = feed
    gateway = owner.adapter._http_client
    fixture = ContractFeed()
    now = clock[0]
    currency = "EUR" if epic in (OIL, DAX) else "USD"

    def read_details(code, *, full=True):
        body = fixture._details(code, full=full)
        if code == IEN:
            body["instrument"]["currencies"][0]["isDefault"] = False
        elif code == GOLD:
            body["instrument"].update(type="CURRENCIES", onePipMeans="1 USD")
        elif code == OIL:
            body["instrument"].update(expiry="JAN-27")
        return body

    monkeypatch.setattr(gateway, "_details", read_details)
    sink, rows = _restore(feed, (epic,))
    header = AccountHeaderVM(
        runtime.generation_id,
        owner.current_account_id,
        "demo",
        "CFD",
        "AUTO",
        Amount(
            Decimal("1000"),
            "EUR",
            DataProvenance("replay", now, now, "demo", Availability.READY),
        ),
        None,
        None,
        None,
        None,
        0,
        "connected",
        "live",
        "ready",
        now,
    )
    assert runtime.publish_account_header(header)
    config = AppConfig()
    config.trading_preferences = replace(
        config.trading_preferences,
        public_watch=True,
        ai_daily_limit=10,
    )
    followed = (IEN,) if epic == DAX else (epic,)
    config.set_followed_epics(IGEnvironment.DEMO, owner.current_account_id, followed)
    store = SQLiteStore(tmp_path / "replay.sqlite")
    scanner = ScannerSessionController(
        runtime,
        IGProductMarketBindingRegistry(()),
        config,
        reference_epics=(epic,) if epic == reference else (),
        now_provider=lambda: now,
        research_recorder=TechnicalResearchRecorder(store),
    )
    watch = _watch()
    if epic == DAX:
        watch = replace(
            watch,
            sources=tuple(
                source for source in watch.sources if source.source_id != "ecb-press-rss"
            ),
        )
    scanner.set_market_watch_snapshot(watch)
    if epic == GOLD:
        assert rows[epic].cfd_terms.instrument_type == "CURRENCIES"
        market = CanonicalUnderlyingId.SPOT_GOLD
        comparison = MarketNewsAssessment(
            market,
            SentimentHorizon.INTRADAY,
            -20,
            DirectionalBias.BEARISH,
            "low",
            "low",
            (),
            False,
            now - timedelta(seconds=2),
            now - timedelta(seconds=1),
            now + timedelta(minutes=5),
            "offline",
        )
        scanner.set_automatic_news(
            (
                AutomaticMarketNewsResult(
                    demo_news_scope(header),
                    MarketNewsAnalysisState(market, SentimentHorizon.INTRADAY, "ready", comparison),
                ),
            )
        )
    elif epic == OIL:
        assert rows[epic].cfd_terms.expiry == "JAN-27"
    elif epic == IEN:
        assert not rows[epic].cfd_terms
    errors = []
    scanner.error.connect(errors.append)
    sink.on_quote(replace(_tick(epic), offer=8000.1, raw={"CURRENCY0": currency, "DELAY": "0"}))
    if currency == "USD":
        sink.on_quote(_conversion_tick())
        assert runtime.read_cfd_fx_quote(runtime.generation_id, owner, "EUR", currency)
    ingest = (
        scanner.ingest_chart_update if epic == reference else scanner.ingest_product_chart_update
    )
    for index in range(31):
        price = Decimal(8000) + index
        at = now - timedelta(minutes=30 - index)
        ingest(
            ChartCandleUpdate(
                epic,
                "1MINUTE",
                int(at.timestamp() * 1000),
                end_of_candle=index < 30,
                raw={
                    "BID_OPEN": str(price),
                    "BID_LOW": str(price - 1),
                    "BID_HIGH": str(price + 1),
                    "BID_CLOSE": str(price + Decimal("0.5")),
                },
            )
        )
    assert not errors
    snapshot = runtime.read_scanner()
    row = next(
        item
        for item in (snapshot.rows if epic == DAX else snapshot.execution_rows)
        if item.reference_epic == epic
    )
    assert row.reference_epic == epic and row.observed_candles == 30
    assert issue in row.reason_codes and row.recommendation != "candidate"
    signals = [
        event.payload
        for event in JournalEventRepository(store).list_events()
        if event.payload.get("signal", {}).get("side") == "buy"
    ]
    assert signals
    last = signals[-1]
    audit = last["input_audit"]
    assert audit["reference_epic"] == reference and audit["series_epic"] == epic
    assert audit["followed"] == (epic != DAX) and issue in audit["cost_issues"]
    if epic == DAX:
        assert audit["missing_neutral_sources"] == ["ecb-press-rss"]
        assert "MISSING_CONTEXT" in row.reason_codes
        assert "CFD_COMMISSION_UNVERIFIED" in row.reason_codes
    assert audit["fee_per_unit_per_side"] is None
    if epic == OIL:
        assert audit["verified_expiry"] == "JAN-27"
    if epic == GOLD:
        assert audit["verified_type"] == "CURRENCIES"
        assert audit["comparison"]["score"] == -20
        assert audit["assisted_policy"] == "NEUTRAL_WITHHELD"
        assert last["context"] == last["effective_context"]
    if epic == IEN:
        assert audit["point_value"] is None
        assert audit["native_detail"] == "no_default"
        assert audit["native_field"] == "instrument.currencies[].isDefault"
        assert audit["fx_rate"]["contract_currency"] == "USD"
        assert "NEWS_NEUTRAL" in last["effective_context"]["reason_codes"]
        assert "NEWS_NEUTRAL" not in last["context"]["reason_codes"]
    assert set(gateway.methods) == {"GET"}

    if epic == IEN:
        _check_ien_panel(runtime, header, now, config, tmp_path)


def _check_ien_panel(runtime, header, now, config, tmp_path):
    language = LanguageManager()
    desk = DailyWorkspace(language, config)
    desk.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    desk.split.addWidget(desk.right)
    try:
        desk.setStyleSheet(ThemeManager().stylesheet())
        desk.resize(1300, 620)
        desk.set_session(header)
        desk.set_market(
            followed=(
                FollowedMarketRow(
                    IEN,
                    "US Tech 100",
                    market="US_TECH_100",
                    reference_epic="IX.D.NASDAQ.IFD.IP",
                ),
            )
        )
        catalogue = runtime.read_catalogue()
        desk.set_catalogue(catalogue)
        render_scanner_readiness(
            desk,
            runtime.read_scanner(),
            catalogue,
            header,
            language=language,
            now=now,
            followed_epics=frozenset({IEN}),
        )
        desk.show()
        QtWidgets.QApplication.processEvents()
        reason = "instrument.currencies[].isDefault"
        assert reason in desk.followed_table.model().index(0, 6).data()
        assert reason in desk.scanner_info.toPlainText()
        assert desk.scanner_info.isVisible()
        QtWidgets.QApplication.processEvents()
        assert "Change reçu" in desk.scanner_info.toPlainText()
        assert desk.scanner_info.grab().save(str(tmp_path / "scanner-ien.png"))
    finally:
        desk.close()
        desk.deleteLater()
