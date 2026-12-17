from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest
from test_manual_demo_execution import Clock, FakeDemoBroker

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoDistance,
    IGManualDemoAdapter,
)
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import (
    CatalogueVM,
    build_catalogue_projection,
    merge_live_quote,
)
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    DEMO_ASSISTED_NEWS_PROVENANCE,
    demo_news_by_market,
    select_demo_pilot_news,
)
from trading_ig_assistant.app.projections.scanner_context import scanner_watch_evidence
from trading_ig_assistant.app.projections.scanner_projection import (
    _consensus_signal_direction,
    build_scanner_projection,
    empty_scanner_projection,
    merge_scanner_analysis,
)
from trading_ig_assistant.app.projections.workspace_scanner_readiness import (
    project_scanner_readiness,
)
from trading_ig_assistant.app.qt_trading_workspace_controller import project_trading_ideas
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.analysis import (
    DataState,
    ScannerRecommendation,
    ScoreBand,
    ScoreComponentName,
    SignalSide,
)
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import (
    ContextSeverity,
    ContextSignal,
    DirectionalBias,
    EventRisk,
    MacroRibbonState,
    MarketRegime,
)
from trading_ig_assistant.domain.market_data import ChartCandleUpdate, ChartPriceBasis, Quote
from trading_ig_assistant.domain.market_navigation import IGProductMarketBinding
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import (
    AssetClass,
    ProductDirection,
    ProductType,
    TradableProduct,
)
from trading_ig_assistant.domain.scanner_profiles import ScannerProfileCatalog
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.macro_context_service import MacroContextService
from trading_ig_assistant.services.manual_demo_execution import ManualDemoExecution
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_news_analysis import (
    MarketNewsAssessment,
    MarketNewsEvidence,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.multi_market_session_candle_service import (
    MultiMarketSessionCandleService,
)
from trading_ig_assistant.services.scanner_component_service import ScannerWatchEvidence
from trading_ig_assistant.services.scanner_preview_service import (
    default_scanner_strategy_profile,
    required_closed_candles,
)
from trading_ig_assistant.services.scanner_runtime_batch_service import (
    ScannerRuntimeBatchService,
)
from trading_ig_assistant.services.technical_research_journal import TechnicalResearchRecorder
from trading_ig_assistant.services.trading_workflow import TradingWorkflow

NOW = datetime(2026, 11, 6, 10, 30, tzinfo=UTC)


def test_consensus_direction_uses_all_ready_actionable_strategies() -> None:
    scored = SimpleNamespace()

    def choice(side: SignalSide, state: DataState = DataState.READY):
        return scored, SimpleNamespace(side=side, data_state=state)

    assert _consensus_signal_direction([choice(SignalSide.FLAT), choice(SignalSide.BUY)]) == (
        "bullish"
    )
    assert _consensus_signal_direction([choice(SignalSide.FLAT), choice(SignalSide.SELL)]) == (
        "bearish"
    )
    assert _consensus_signal_direction([choice(SignalSide.BUY), choice(SignalSide.SELL)]) == (
        "neutral"
    )
    assert _consensus_signal_direction(
        [choice(SignalSide.BUY, DataState.WARMING_UP), choice(SignalSide.FLAT)]
    ) == "neutral"
REFERENCE_EPIC = "IX.D.NASDAQ.IFD.IP"
BUY_EPIC = "IX.D.NASDAQ.OPTCALL2.IP"
SELL_EPIC = "IX.D.NASDAQ.OPTPUT2.IP"


def test_default_scanner_profile_requires_24_closed_continuous_candles() -> None:
    assert required_closed_candles(default_scanner_strategy_profile()) == 24


def _binding(product_epic: str) -> IGProductMarketBinding:
    return IGProductMarketBinding(
        product_epic=product_epic,
        canonical_underlying_id=CanonicalUnderlyingId.US_TECH_100,
        reference_epic=REFERENCE_EPIC,
        provenance=("test:exact-binding",),
    )


def _product(product_epic: str, direction: ProductDirection) -> TradableProduct:
    return TradableProduct(
        epic=product_epic,
        name=product_epic,
        product_type=ProductType.BARRIER,
        asset_class=AssetClass.INDICES,
        direction=direction,
        status="TRADEABLE",
    )


def _macro() -> MacroRibbonState:
    return MacroRibbonState(
        schema_version=1,
        regime=MarketRegime.RISK_ON,
        index_bias=DirectionalBias.BULLISH,
        gold_bias=DirectionalBias.UNKNOWN,
        event_risk=EventRisk.LOW,
        signals=(),
        generated_at_utc=NOW,
        reason_codes=(),
        provenance=("test:macro",),
    )


def _session_service(
    registry: IGProductMarketBindingRegistry,
    reference_epic: str = REFERENCE_EPIC,
    *,
    step: Decimal = Decimal("1"),
) -> MultiMarketSessionCandleService:
    service = MultiMarketSessionCandleService(
        registry,
        reference_epics=(reference_epic,),
    )
    for index in range(31):
        value = Decimal("100") + index * step
        timestamp = NOW - timedelta(minutes=30 - index)
        service.ingest_m1_update(
            environment=IGEnvironment.DEMO,
            account_id="DEMO-ACCOUNT",
            chart_update=ChartCandleUpdate(
                epic=reference_epic,
                interval="1MINUTE",
                timestamp_ms=int(timestamp.timestamp() * 1000),
                end_of_candle=index < 30,
                raw={
                    "BID_OPEN": str(value),
                    "BID_HIGH": str(value + 1),
                    "BID_LOW": str(value - 1),
                    "BID_CLOSE": str(value + Decimal("0.5")),
                    "OFR_OPEN": str(value + Decimal("0.2")),
                    "OFR_HIGH": str(value + Decimal("1.2")),
                    "OFR_LOW": str(value - Decimal("0.8")),
                    "OFR_CLOSE": str(value + Decimal("0.7")),
                },
            ),
            resolution_seconds=60,
            price_basis=ChartPriceBasis.MID,
        )
    return service


def test_demo_france_reference_scans_its_own_session_candles() -> None:
    epic = "IX.D.CAC.IMF.IP"
    registry = IGProductMarketBindingRegistry(AppConfig().product_market_bindings)
    service = ScannerRuntimeBatchService(registry, _session_service(registry, epic))
    product = TradableProduct(
        epic=epic,
        name="France 40 CFD",
        product_type=ProductType.CASH_OR_DFB,
        asset_class=AssetClass.INDICES,
        status="TRADEABLE",
    )

    result = service.scan(
        products=(product,),
        environment=IGEnvironment.DEMO,
        account_id="DEMO-ACCOUNT",
        resolution_seconds=60,
        price_basis=ChartPriceBasis.MID,
        macro_state=_macro(),
        evaluated_at_utc=NOW,
        profile_catalog=ScannerProfileCatalog(),
    )

    assert len(result.batch.items) == 1
    assert result.batch.items[0].product.epic == epic
    assert len(result.batch.items[0].results) == 3


def test_exact_scan_journals_only_the_requested_contract(tmp_path) -> None:
    registry = IGProductMarketBindingRegistry((_binding(BUY_EPIC), _binding(SELL_EPIC)))
    scanner = ScannerRuntimeBatchService(registry, _session_service(registry))
    buy = _product(BUY_EPIC, ProductDirection.BUY)
    sell = _product(SELL_EPIC, ProductDirection.SELL)
    store = SQLiteStore(tmp_path / "scanner.sqlite")
    recorder = TechnicalResearchRecorder(store)

    def scan(products, at, exact_epic=None):
        result = scanner.scan(
            products=products,
            environment=IGEnvironment.DEMO,
            account_id="DEMO-ACCOUNT",
            resolution_seconds=60,
            price_basis=ChartPriceBasis.MID,
            macro_state=_macro(),
            evaluated_at_utc=at,
            profile_catalog=ScannerProfileCatalog(),
            exact_epic=exact_epic,
        )
        recorder.record(result, environment=IGEnvironment.DEMO, account_id="DEMO-ACCOUNT")
        return result

    scan((buy, sell), NOW)
    exact = scan((buy,), NOW + timedelta(seconds=1), BUY_EPIC)
    assert exact.configured_product_epics == (BUY_EPIC,)
    assert [item.product.epic for item in exact.batch.items] == [BUY_EPIC]
    assert exact.batch.failures == ()

    absent_at = NOW + timedelta(seconds=2)
    scan((buy,), absent_at)
    recovery_at = NOW + timedelta(seconds=3)
    scan((buy, sell), recovery_at)
    availability = [
        (event.instrument_id, event.event_type, event.timestamp_utc)
        for event in JournalEventRepository(store).list_events()
        if event.event_type in ("technical_analysis_unavailable", "technical_analysis_recovered")
    ]
    assert availability == [
        (SELL_EPIC, "technical_analysis_unavailable", absent_at),
        (SELL_EPIC, "technical_analysis_recovered", recovery_at),
    ]


@pytest.mark.parametrize(
    ("step", "side", "direction"),
    [(Decimal("0.2"), SignalSide.BUY, "bullish"), (Decimal("-0.2"), SignalSide.SELL, "bearish")],
)
def test_scanner_reports_missing_trade_evidence_when_technical_direction_is_present(
    step: Decimal, side: SignalSide, direction: str,
) -> None:
    epic = "IX.D.CAC.IMF.IP"
    registry = IGProductMarketBindingRegistry(AppConfig().product_market_bindings)
    service = ScannerRuntimeBatchService(registry, _session_service(registry, epic, step=step))
    product = TradableProduct(
        epic, "France 40 CFD", ProductType.CASH_OR_DFB, asset_class=AssetClass.INDICES,
    )
    unknown = replace(
        _macro(), regime=MarketRegime.UNKNOWN, index_bias=DirectionalBias.UNKNOWN,
        event_risk=EventRisk.UNKNOWN,
    )
    result = service.scan(
        products=(product,), environment=IGEnvironment.DEMO, account_id="DEMO-ACCOUNT",
        resolution_seconds=60, price_basis=ChartPriceBasis.MID, macro_state=unknown,
        evaluated_at_utc=NOW, profile_catalog=ScannerProfileCatalog(),
    )
    (market,) = result.batch.items
    assert all(
        scored.recommendation is ScannerRecommendation.NO_TRADE and scored.ranking_score is None
        for scored in market.results
    )
    first_signal = min(market.preview.signals, key=lambda signal: signal.signal_id)
    assert first_signal.side is SignalSide.FLAT

    discovered = build_catalogue_projection(
        generation_id=0, query=None, products=(product,), generated_at_utc=NOW,
    )
    catalogue = merge_live_quote(
        discovered, quote=Quote(epic, 104, 106, timestamp_ms=int(NOW.timestamp() * 1000)),
        received_at_utc=NOW,
    )
    assert catalogue is not None
    projection = merge_scanner_analysis(
        build_scanner_projection(generation_id=0, catalogue=catalogue, generated_at_utc=NOW),
        result=result, binding_registry=registry, generated_at_utc=NOW,
    )
    row = next(row for row in projection.rows if row.reference_epic == epic)
    selected = next(
        signal for signal in row.strategy_signals if signal.signal_id == row.selected_signal_id
    )
    assert selected.side == side
    assert row.signal_direction == direction
    assert row.recommendation == "no_trade"

    header = replace(
        TradingRuntime(now_provider=lambda: NOW).read_account_header(),
        ig_rest_status="connected", ig_stream_status="live",
    )
    readiness = project_scanner_readiness(projection, catalogue, header, now_utc=NOW)
    france = next(row for row in readiness if row.name == "France 40")
    assert france.state == "restricted"
    assert france.blockers == (
        "execution_cost_input_missing", "missing_context", "missing_market_risk",
    )


def test_runtime_scanner_scores_and_displays_only_the_exact_market_watch_context() -> None:
    epic = "IX.D.CAC.IMF.IP"
    registry = IGProductMarketBindingRegistry(AppConfig().product_market_bindings)
    service = ScannerRuntimeBatchService(registry, _session_service(registry, epic))
    product = TradableProduct(
        epic, "France 40 CFD", ProductType.CASH_OR_DFB, asset_class=AssetClass.INDICES,
    )
    unknown = MacroRibbonState(
        schema_version=1, regime=MarketRegime.UNKNOWN, index_bias=DirectionalBias.UNKNOWN,
        gold_bias=DirectionalBias.UNKNOWN, event_risk=EventRisk.UNKNOWN, signals=(),
        generated_at_utc=NOW, reason_codes=(), provenance=("test:macro",),
    )
    result = service.scan(
        products=(product,), environment=IGEnvironment.DEMO, account_id="DEMO-ACCOUNT",
        resolution_seconds=60, price_basis=ChartPriceBasis.MID, macro_state=unknown,
        evaluated_at_utc=NOW, profile_catalog=ScannerProfileCatalog(),
        watch_by_market={
            CanonicalUnderlyingId.FRANCE_40: ScannerWatchEvidence(
                NOW, 35, "medium", ("test:france-news",), EventRisk.LOW, ("test:france-calendar",),
            ),
            CanonicalUnderlyingId.US_TECH_100: ScannerWatchEvidence(
                NOW, -35, "medium", ("test:other-news",), EventRisk.HIGH, ("test:other-calendar",),
            ),
        },
    )
    (market,) = result.batch.items
    buys = {signal.signal_id for signal in market.preview.signals if signal.side is SignalSide.BUY}
    assert buys
    assert result.context_for(epic).score_band is ScoreBand.UNKNOWN
    for scored in market.results:
        if scored.signal_id in buys:
            projection = result.context_for(epic, scored.signal_id)
            components = {component.name: component for component in scored.components}
            assert projection.score_band is components[ScoreComponentName.CONTEXT].band
            assert projection.score_band is ScoreBand.FAVORABLE
            assert "test:france-news" in projection.provenance
            assert "test:france-calendar" in components[ScoreComponentName.MARKET_RISK].provenance
            assert not components[ScoreComponentName.MARKET_RISK].veto


@pytest.mark.parametrize(
    ("neutral", "side", "source_stops_before_send"),
    ((False, "buy", False), (True, "buy", False), (True, "sell", False), (True, "buy", True)),
)
def test_official_watch_and_live_price_reach_the_demo_workflow_without_qualifying_live(
    tmp_path, monkeypatch, neutral, side, source_stops_before_send,
) -> None:
    market = CanonicalUnderlyingId.FRANCE_40
    registry = IGProductMarketBindingRegistry(AppConfig().product_market_bindings)
    step = Decimal(1) if side == "buy" else Decimal("-0.2")
    feed = _session_service(registry, PILOT_EPIC, step=step)
    service = ScannerRuntimeBatchService(registry, feed)
    product = TradableProduct(
        PILOT_EPIC, "France 40 CFD", ProductType.CASH_OR_DFB,
        asset_class=AssetClass.INDICES, currency="EUR", status="TRADEABLE",
    )
    actual = NOW - timedelta(seconds=4)
    industry = WatchItem(
        "fr-output", "La production manufacturière augmente", "Insee",
        "https://www.insee.fr/fr/statistiques/1", ContextCategory.GROWTH, actual,
        published_at_utc=actual - timedelta(hours=1), markets=(market,),
    )
    rates = WatchItem(
        "ecb-rates", "ECB lowers its key interest rates", "BCE",
        "https://www.ecb.europa.eu/press/pr/date/2026/index.en.html", ContextCategory.CENTRAL_BANK,
        actual, published_at_utc=actual - timedelta(minutes=30), markets=(market,),
    )
    articles = () if neutral else (industry, rates)
    coverage = score_market_sentiment(market, articles, as_of_utc=NOW, calendar_covered=True)
    notes = MarketNewsAssessment(
        market, SentimentHorizon.INTRADAY, 26, DirectionalBias.BULLISH, "low", "medium",
        (
            MarketNewsEvidence(industry, 12, "growth", industry.title, DirectionalBias.BULLISH),
            MarketNewsEvidence(rates, 14, "rates", rates.title, DirectionalBias.BULLISH),
        ),
        False, actual, actual + timedelta(seconds=1), NOW + timedelta(minutes=5), "test-model",
    )
    sources = tuple(WatchSourceState(
        source_id, name, "official", 180, "available", NOW, NOW,
        observed_items=2, useful_items=1, useful_markets=(market,),
    ) for source_id, name in (
        ("insee-conjoncture-rss", "Insee"), ("eurostat-euro-indicators-atom", "Eurostat"),
    ))
    watch = MarketWatchSnapshot(True, False, False, articles, sources, sentiments=(coverage,))
    assessment = None if neutral else notes
    qualified = select_demo_pilot_news(assessment, (coverage,), watch, now=NOW)
    assert qualified is not None
    evidence = scanner_watch_evidence(qualified.sentiment, NOW)
    original_watch = scanner_watch_evidence(coverage, NOW)
    assert evidence is not None and original_watch is not None
    assisted = replace(
        evidence, news_score=qualified.sentiment.score, neutral_coverage=neutral,
        news_provenance=(
            *evidence.news_provenance, DEMO_ASSISTED_NEWS_PROVENANCE + qualified.proof,
        ),
    )
    unknown = replace(_macro(), index_bias=DirectionalBias.UNKNOWN, event_risk=EventRisk.UNKNOWN)
    batch = service.scan(
        products=(product,), environment=IGEnvironment.DEMO, account_id="DEMO-ACCOUNT",
        resolution_seconds=60, price_basis=ChartPriceBasis.MID, macro_state=unknown,
        evaluated_at_utc=NOW, profile_catalog=ScannerProfileCatalog(),
        product_spreads={PILOT_EPIC: Decimal("0.1")},
        fee_per_unit_per_side={PILOT_EPIC: Decimal(0)},
        fee_source_by_epic={PILOT_EPIC: "ig_fr_cash_index_cfd_fee_per_unit_per_side"},
        watch_by_market={market: original_watch}, demo_assisted_watch=assisted,
    )
    catalogue = build_catalogue_projection(
        generation_id=0, query=None, products=(product,), generated_at_utc=NOW,
    )
    last_bid = 129.5 if side == "buy" else 94.7
    catalogue = merge_live_quote(
        catalogue,
        quote=Quote(PILOT_EPIC, last_bid, last_bid + 0.1, timestamp_ms=int(NOW.timestamp() * 1000)),
        received_at_utc=NOW,
    )
    assert catalogue is not None
    scanner = merge_scanner_analysis(
        build_scanner_projection(generation_id=0, catalogue=catalogue, generated_at_utc=NOW),
        result=batch, binding_registry=registry, generated_at_utc=NOW,
    )
    account_provenance = DataProvenance("ig-fixture", NOW, NOW, "demo", Availability.READY)
    header = AccountHeaderVM(
        0, "DEMO-ACCOUNT", "demo", "CFD", "AUTO",
        Amount(Decimal(1000), "EUR", account_provenance),
        None, None, None, None, 0, "connected", "live", "ready", NOW,
    )
    (idea,) = project_trading_ideas(scanner, header, (coverage,), NOW, assisted_news=qualified)
    assert idea.state == "candidate" and idea.side == side and idea.news == (0 if neutral else 26)
    assert idea.assisted_news_proof == qualified.proof
    scored = next(
        result for result in batch.batch.ranked_results if result.signal_id == idea.signal_id
    )
    context = next(component for component in scored.components
                   if component.name is ScoreComponentName.CONTEXT)
    assert context.weight == (Decimal(0) if neutral else Decimal(15))
    if neutral:
        assert idea.reason == "NEWS_NEUTRAL"
    (waiting,) = project_trading_ideas(
        scanner, header, (coverage,), NOW,
    )
    assert waiting.state == "waiting" and waiting.reason == "NEWS_EVIDENCE_UNKNOWN"

    store = SQLiteStore(tmp_path / "scanner.sqlite3")
    store.initialize()
    journal = JournalEventRepository(store)
    broker = FakeDemoBroker(journal.list_events)
    assert idea.entry_low is not None and idea.entry_high is not None
    entry = (idea.entry_low + idea.entry_high) / 2
    spread = Decimal("0.1")
    bid, offer = (entry - spread, entry) if side == "buy" else (entry, entry + spread)
    clock = Clock(NOW, NOW, NOW, bid, offer)
    broker.open_fill_level = entry
    broker.instrument = replace(
        broker.instrument, bid=clock.bid, offer=clock.offer, decimal_places=4,
        min_stop=DemoDistance(Decimal("0.1"), "POINTS"),
    )
    monkeypatch.setattr(broker, "daily_ledger", lambda **_kwargs: broker.ledger)
    preferences = AccountTradingPreferences(
        mode=TradingMode.AUTOMATIC, approved_strategies=(idea.strategy,),
    )

    def authorize(ticket):
        latest = replace(watch, running=False) if source_stops_before_send else watch
        verdict = select_demo_pilot_news(assessment, (coverage,), latest, now=NOW)
        current = project_trading_ideas(scanner, header, (coverage,), NOW, assisted_news=verdict)
        return any(
            item.state == "candidate" and item.signal_id == ticket.scanner_signal_id
            and item.assisted_news_proof == ticket.assisted_news_proof
            for item in current
        )

    execution = ManualDemoExecution(
        cast(IGManualDemoAdapter, broker), broker.account.account_id, journal, clock.quote,
        now=lambda: NOW, sleep=lambda _delay: None, portfolio_preferences=preferences,
        opening_authorized=lambda: True,
        scanner_authorized=authorize,
    )
    workflow = TradingWorkflow(journal, IGEnvironment.DEMO, broker.account.account_id)
    snapshot = workflow.refresh(
        now=NOW, ideas=(idea,), execution=execution,
        preferences=preferences, automatic_suspended=False, reconcile=False,
    )
    if source_stops_before_send:
        assert snapshot.status == "proposal_changed", snapshot
        assert not broker.writes and not broker.open_positions
    else:
        assert snapshot.status == "confirmed", snapshot
        assert len(broker.writes) == 1 and len(broker.open_positions) == 1
    assert not journal.has_confirmed_demo_scanner_open()


def test_runtime_batch_scans_only_exact_bound_products_and_preserves_context() -> None:
    registry = IGProductMarketBindingRegistry((_binding(BUY_EPIC), _binding(SELL_EPIC)))
    service = ScannerRuntimeBatchService(registry, _session_service(registry))
    buy = _product(BUY_EPIC, ProductDirection.BUY)
    sell = _product(SELL_EPIC, ProductDirection.SELL)
    unbound = _product("UNBOUND.PRODUCT", ProductDirection.BUY)

    result = service.scan(
        products=(unbound, sell, buy),
        environment=IGEnvironment.DEMO,
        account_id="DEMO-ACCOUNT",
        resolution_seconds=60,
        price_basis=ChartPriceBasis.MID,
        macro_state=_macro(),
        evaluated_at_utc=NOW,
        profile_catalog=ScannerProfileCatalog(),
        product_spreads={BUY_EPIC: Decimal("1.8"), SELL_EPIC: Decimal("1.8")},
        fee_per_unit_per_side={BUY_EPIC: Decimal("0.1"), SELL_EPIC: Decimal("0.1")},
    )

    assert tuple(item.product.epic for item in result.batch.items) == (BUY_EPIC, SELL_EPIC)
    assert result.configured_product_epics == (BUY_EPIC, SELL_EPIC)
    assert result.context_for(BUY_EPIC).label == "ALIGNÉ"
    assert result.context_for(SELL_EPIC).label == "DÉFAVORABLE"
    assert result.batch.failures == ()
    assert all(len(item.results) == 3 for item in result.batch.items)
    assert "UNBOUND.PRODUCT" not in result.configured_product_epics

    projection = merge_scanner_analysis(
        empty_scanner_projection(0, NOW),
        result=result,
        binding_registry=registry,
        generated_at_utc=NOW,
    )
    row = projection.rows[0]
    assert row.context_level in {"aligned", "unfavorable"}
    assert row.context_components
    assert row.context_reason_codes
    assert "test:macro" in row.context_provenance
    assert len(row.strategy_signals) == 6
    selected_signal = next(
        signal for signal in row.strategy_signals if signal.signal_id == row.selected_signal_id
    )
    assert row.context_level == result.context_for(selected_signal.product_epic).level.value
    assert {signal.product_epic for signal in row.strategy_signals} == {
        BUY_EPIC,
        SELL_EPIC,
    }
    assert {signal.strategy_id for signal in row.strategy_signals} == {
        "trend_follow",
        "breakout",
        "pullback",
    }
    assert {indicator.name for indicator in row.indicators} == {
        "atr",
        "ema",
        "recent_levels",
        "rsi",
    }
    assert all(indicator.state == "ready" for indicator in row.indicators)
    assert all(
        indicator.observed_points >= indicator.required_points
        for indicator in row.indicators
    )

    quote_refresh = build_scanner_projection(
        generation_id=projection.generation_id,
        catalogue=CatalogueVM(
            generation_id=projection.generation_id,
            query=None,
            rows=(),
            availability=Availability.UNAVAILABLE,
            generated_at_utc=NOW,
            kind="test-refresh",
        ),
        generated_at_utc=NOW,
        previous=projection,
    )
    refreshed_row = quote_refresh.rows[0]
    assert quote_refresh.availability is Availability.READY
    assert refreshed_row.strategy_signals == row.strategy_signals
    assert refreshed_row.selected_signal_id == row.selected_signal_id
    assert refreshed_row.indicators == row.indicators


def test_runtime_batch_isolates_missing_configured_product_and_warmup() -> None:
    registry = IGProductMarketBindingRegistry((_binding(BUY_EPIC), _binding(SELL_EPIC)))
    empty_session = MultiMarketSessionCandleService(
        registry,
        reference_epics=(REFERENCE_EPIC,),
    )
    service = ScannerRuntimeBatchService(registry, empty_session)

    result = service.scan(
        products=(_product(BUY_EPIC, ProductDirection.BUY),),
        environment=IGEnvironment.DEMO,
        account_id="DEMO-ACCOUNT",
        resolution_seconds=60,
        price_basis=ChartPriceBasis.MID,
        macro_state=_macro(),
        evaluated_at_utc=NOW,
        profile_catalog=ScannerProfileCatalog(),
    )

    assert result.batch.items == ()
    failures = {failure.product_epic: failure.reason for failure in result.batch.failures}
    assert "requires chart candles" in failures[BUY_EPIC]
    assert "absent from product discovery" in failures[SELL_EPIC]


def test_runtime_batch_revalidates_expired_market_risk() -> None:
    from trading_ig_assistant.domain.analysis import ScoreComponentName

    registry = IGProductMarketBindingRegistry((_binding(BUY_EPIC),))
    service = ScannerRuntimeBatchService(registry, _session_service(registry))
    event = ContextSignal(
        signal_id="EVENT",
        label="Event",
        severity=ContextSeverity.GREEN,
        score=None,
        summary="fixture",
        source="fixture",
        source_url=None,
        observed_at_utc=NOW - timedelta(minutes=1),
        valid_until_utc=NOW,
        confidence=None,
        tags=("event",),
    )
    state = MacroContextService().build_state((event,), NOW - timedelta(seconds=1))
    assert state.event_risk is EventRisk.LOW
    result = service.scan(
        products=(_product(BUY_EPIC, ProductDirection.BUY),),
        environment=IGEnvironment.DEMO,
        account_id="DEMO-ACCOUNT",
        resolution_seconds=60,
        price_basis=ChartPriceBasis.MID,
        macro_state=state,
        evaluated_at_utc=NOW,
        profile_catalog=ScannerProfileCatalog(),
    )
    assert result.batch.items
    for scored in result.batch.items[0].results:
        risk = next(c for c in scored.components if c.name is ScoreComponentName.MARKET_RISK)
        assert risk.score is None


def test_runtime_batch_rejects_conflicting_duplicate_product_identity() -> None:
    registry = IGProductMarketBindingRegistry((_binding(BUY_EPIC),))
    service = ScannerRuntimeBatchService(registry, _session_service(registry))
    first = _product(BUY_EPIC, ProductDirection.BUY)
    conflicting = TradableProduct(
        epic=BUY_EPIC,
        name="Conflicting product",
        product_type=ProductType.OPTION,
        asset_class=AssetClass.INDICES,
        direction=ProductDirection.BUY,
    )

    try:
        service.scan(
            products=(first, conflicting),
            environment=IGEnvironment.DEMO,
            account_id="DEMO-ACCOUNT",
            resolution_seconds=60,
            price_basis=ChartPriceBasis.MID,
            macro_state=_macro(),
            evaluated_at_utc=NOW,
            profile_catalog=ScannerProfileCatalog(),
        )
    except ValueError as exc:
        assert "conflicting duplicate product" in str(exc)
    else:
        raise AssertionError("conflicting duplicate product identity must fail closed")


def test_qualified_neutral_watch_can_promote_an_exact_nonpilot_demo_contract():
    market = CanonicalUnderlyingId.US_TECH_100
    epic = "IX.D.NASDAQ.IFD.IP"
    registry = IGProductMarketBindingRegistry((
        IGProductMarketBinding(epic, market, epic, ("test:exact-cfd",)),
    ))
    candles = _session_service(registry, epic, step=Decimal(1))
    service = ScannerRuntimeBatchService(registry, candles)
    product = TradableProduct(
        epic, "US Tech 100 CFD", ProductType.CASH_OR_DFB, currency="EUR",
        asset_class=AssetClass.INDICES, status="TRADEABLE",
    )
    sources = tuple(
        WatchSourceState(source, source, "official", 180, "available", NOW, NOW, observed_items=3)
        for source in ("federal-reserve-monetary-rss", "census-economic-indicators-rss")
    )
    coverage = score_market_sentiment(market, (), as_of_utc=NOW, calendar_covered=True)
    watch = MarketWatchSnapshot(True, False, False, (), sources, sentiments=(coverage,))
    qualified = demo_news_by_market(watch, {}, now=NOW)
    note = qualified[market]
    evidence = scanner_watch_evidence(coverage, NOW)
    assert evidence is not None
    neutral = replace(
        evidence, news_score=0, neutral_coverage=True,
        news_provenance=(DEMO_ASSISTED_NEWS_PROVENANCE + note.proof,),
    )
    unknown = replace(_macro(), index_bias=DirectionalBias.UNKNOWN, event_risk=EventRisk.UNKNOWN)
    params = dict(
        products=(product,), account_id="DEMO-ACCOUNT", resolution_seconds=60,
        price_basis=ChartPriceBasis.MID, macro_state=unknown, evaluated_at_utc=NOW,
        profile_catalog=ScannerProfileCatalog(), product_spreads={epic: Decimal("0.1")},
        fee_per_unit_per_side={epic: Decimal(0)}, watch_by_market={market: evidence},
        demo_neutral_watch={market: neutral},
    )
    result = service.scan(environment=IGEnvironment.DEMO, **params)
    assert result.batch.ranked_results[0].recommendation is ScannerRecommendation.CANDIDATE
    live = service.scan(environment=IGEnvironment.LIVE, **params)
    assert not any(row.recommendation is ScannerRecommendation.CANDIDATE
                   for row in live.batch.ranked_results)
    catalogue = build_catalogue_projection(
        generation_id=0, query=None, products=(product,), generated_at_utc=NOW,
    )
    projection = merge_scanner_analysis(
        build_scanner_projection(generation_id=0, catalogue=catalogue, generated_at_utc=NOW),
        result=result, binding_registry=registry, generated_at_utc=NOW, catalogue=catalogue,
    )
    account = DataProvenance("ig-fixture", NOW, NOW, "demo", Availability.READY)
    header = AccountHeaderVM(
        0, "DEMO-ACCOUNT", "demo", "CFD", "AUTO", Amount(Decimal(1000), "EUR", account),
        None, None, None, None, 0, "connected", "live", "ready", NOW,
    )
    (idea,) = project_trading_ideas(projection, header, (coverage,), NOW, news_by_market=qualified)
    assert (idea.epic, idea.state, idea.news) == (epic, "candidate", 0)
    (withdrawn,) = project_trading_ideas(projection, header, (coverage,), NOW)
    assert withdrawn.state == "waiting"
