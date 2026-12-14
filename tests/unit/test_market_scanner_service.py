from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.analysis import (
    ScannerRecommendation,
    ScoreBand,
    ScoreComponentName,
    SignalSide,
    StrategyId,
)
from trading_ig_assistant.domain.macro_context import (
    DirectionalBias,
    EventRisk,
    MacroRibbonState,
    MarketRegime,
)
from trading_ig_assistant.domain.market_data import (
    Candle,
    CandleSource,
    ChartCandleSeries,
    ChartPriceBasis,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.domain.scanner_profiles import (
    ScannerProfileCatalog,
    ScannerProfilePatch,
)
from trading_ig_assistant.services.market_scanner_service import (
    MarketScannerInput,
    MarketScannerService,
)
from trading_ig_assistant.services.scanner_component_service import ScannerWatchEvidence
from trading_ig_assistant.services.scanner_preview_service import (
    ScannerStrategyProfile,
    default_scanner_strategy_profile,
)
from trading_ig_assistant.services.scanner_profile_resolver import (
    ResolvedScannerStrategyProfile,
    resolve_scanner_profiles_from_catalog,
)
from trading_ig_assistant.services.setup_scoring_service import build_banded_score_component

NOW = datetime(2026, 11, 5, 16, 0, tzinfo=UTC)


def _product(epic: str) -> TradableProduct:
    return TradableProduct(
        epic=epic,
        name=epic,
        product_type=ProductType.CASH_OR_DFB,
        asset_class=AssetClass.INDICES,
        status="TRADEABLE",
    )


def _series(epic: str, *, stale: bool = False) -> ChartCandleSeries:
    end = NOW - (timedelta(hours=1) if stale else timedelta(0))
    candles = tuple(
        Candle(
            timestamp=end - timedelta(minutes=30 - index),
            open=Decimal("100") + Decimal(index),
            high=Decimal("101") + Decimal(index),
            low=Decimal("99") + Decimal(index),
            close=Decimal("100.8") + Decimal(index),
        )
        for index in range(31)
    )
    return ChartCandleSeries(
        selected_product_epic=epic,
        chart_source_epic=epic,
        resolution_seconds=60,
        price_basis=ChartPriceBasis.MID,
        candles=candles,
        sources=(CandleSource.STREAM,) * len(candles),
    )


def _context():
    return build_banded_score_component(
        ScoreComponentName.CONTEXT,
        ScoreBand.FAVORABLE,
        provenance=("context:fixture",),
    )


def _macro() -> MacroRibbonState:
    return MacroRibbonState(
        schema_version=1,
        regime=MarketRegime.NEUTRAL,
        index_bias=DirectionalBias.NEUTRAL,
        gold_bias=DirectionalBias.NEUTRAL,
        event_risk=EventRisk.LOW,
        signals=(),
        generated_at_utc=NOW,
        reason_codes=(),
        provenance=("macro:fixture",),
    )


def _input(epic: str, *, stale: bool = False) -> MarketScannerInput:
    return MarketScannerInput(
        product=_product(epic),
        candle_series=_series(epic, stale=stale),
        context_component=_context(),
        product_spread=Decimal("0.1"),
        fee_per_unit_per_side=Decimal("0"),
        execution_price_scale_verified=True,
    )


def test_multi_market_scan_is_deterministic_and_keeps_per_market_results() -> None:
    batch = MarketScannerService().scan(
        (_input("Z.EPIC"), _input("A.EPIC")),
        evaluated_at_utc=NOW,
        macro_state=_macro(),
    )

    assert tuple(item.product.epic for item in batch.items) == ("A.EPIC", "Z.EPIC")
    assert all(item.results for item in batch.items)
    assert len(batch.ranked_results) == sum(len(item.results) for item in batch.items)
    assert batch.failures == ()
    assert batch.evaluated_at_utc == NOW


def _watch(
    score: int | None, risk: EventRisk = EventRisk.LOW, *, confidence: str = "medium",
) -> ScannerWatchEvidence:
    return ScannerWatchEvidence(
        NOW, score, confidence, ("test:watch-news",), risk, ("test:watch-calendar",),
    )


@pytest.mark.parametrize(("side", "score", "confidence", "expected"), [
    (SignalSide.BUY, 35, "medium", ScoreBand.FAVORABLE),
    (SignalSide.BUY, -35, "medium", ScoreBand.UNFAVORABLE),
    (SignalSide.SELL, -35, "medium", ScoreBand.FAVORABLE),
    (SignalSide.SELL, 35, "medium", ScoreBand.UNFAVORABLE),
    (SignalSide.BUY, 4, "low", ScoreBand.CAUTION),
])
def test_watch_scoring_uses_the_cfd_signal_side(
    side: SignalSide, score: int, confidence: str, expected: ScoreBand,
):
    item = _input("EXACT.CFD")
    if side is SignalSide.SELL:
        series = item.candle_series
        mirrored = tuple(replace(
            candle, open=250 - candle.open, high=250 - candle.low,
            low=250 - candle.high, close=250 - candle.close,
        ) for candle in series.candles)
        item = replace(item, candle_series=replace(series, candles=mirrored))
    unknown = build_banded_score_component(ScoreComponentName.CONTEXT, ScoreBand.UNKNOWN)
    watch = _watch(score, confidence=confidence)
    batch = MarketScannerService().scan(
        (replace(item, context_component=unknown, watch_evidence=watch),),
        evaluated_at_utc=NOW, macro_state=None,
    )
    (market,) = batch.items
    signal_ids = {signal.signal_id for signal in market.preview.signals if signal.side is side}
    assert signal_ids
    for result in market.results:
        if result.signal_id in signal_ids:
            components = {component.name: component for component in result.components}
            assert components[ScoreComponentName.CONTEXT].band is expected
            assert "test:watch-news" in components[ScoreComponentName.CONTEXT].provenance
            assert "test:watch-calendar" in components[ScoreComponentName.MARKET_RISK].provenance
            assert dict(market.signal_contexts)[result.signal_id].score_band is expected


@pytest.mark.parametrize(("watch_risk", "macro", "veto_source"), [
    (EventRisk.HIGH, _macro(), "test:watch-calendar"),
    (EventRisk.LOW, replace(_macro(), event_risk=EventRisk.HIGH), "macro:fixture"),
])
def test_confirmed_critical_risk_vetoes_even_qualified_aligned_news(watch_risk, macro, veto_source):
    unknown = build_banded_score_component(ScoreComponentName.CONTEXT, ScoreBand.UNKNOWN)
    item = replace(
        _input("EXACT.CFD"), context_component=unknown, watch_evidence=_watch(35, watch_risk),
    )
    batch = MarketScannerService().scan((item,), evaluated_at_utc=NOW, macro_state=macro)

    assert batch.ranked_results
    for result in batch.ranked_results:
        risk = next(c for c in result.components if c.name is ScoreComponentName.MARKET_RISK)
        assert risk.veto
        assert veto_source in risk.provenance
        assert result.recommendation is ScannerRecommendation.NO_TRADE


def test_clear_calendar_does_not_replace_missing_news_or_execution_cost() -> None:
    unknown = build_banded_score_component(ScoreComponentName.CONTEXT, ScoreBand.UNKNOWN)
    item = replace(
        _input("EXACT.CFD"), context_component=unknown, watch_evidence=_watch(None),
        fee_per_unit_per_side=None,
    )
    batch = MarketScannerService().scan((item,), evaluated_at_utc=NOW, macro_state=None)

    assert batch.ranked_results
    assert all(
        result.recommendation is ScannerRecommendation.NO_TRADE
        and {"MISSING_CONTEXT", "MISSING_EXECUTION_COST"}.issubset(result.reason_codes)
        for result in batch.ranked_results
    )


def test_invalid_market_is_isolated_without_hiding_valid_market() -> None:
    batch = MarketScannerService().scan(
        (_input("VALID"), _input("STALE", stale=True)),
        evaluated_at_utc=NOW,
        macro_state=_macro(),
    )

    assert tuple(item.product.epic for item in batch.items) == ("VALID",)
    assert len(batch.failures) == 1
    assert batch.failures[0].product_epic == "STALE"
    assert "STALE_HISTORY" in batch.failures[0].reason


def test_scanner_scores_a_warm_current_window_independently_of_an_older_gap() -> None:
    service = MarketScannerService()
    item = _input("RECOVERED")
    series = item.candle_series
    old_candle = replace(series.candles[0], timestamp=NOW - timedelta(days=2))
    recovered = replace(item, candle_series=replace(series, candles=(old_candle, *series.candles)))
    clean_batch = service.scan((item,), evaluated_at_utc=NOW, macro_state=_macro())
    recovered_batch = service.scan((recovered,), evaluated_at_utc=NOW, macro_state=_macro())

    (market,) = recovered_batch.items
    assert market.preview.excluded_pre_gap_candles == 1
    assert "DATA_GAP_EARLIER_CANDLES_EXCLUDED" in market.preview.limitations
    assert market.preview.used_closed_candles == len(series.candles) - 1
    assert recovered_batch.ranked_results == clean_batch.ranked_results
    assert recovered_batch.ranked_results[0].recommendation is ScannerRecommendation.CANDIDATE

    unqualified_batch = service.scan(
        (replace(recovered, fee_per_unit_per_side=None),), evaluated_at_utc=NOW, macro_state=None,
    )
    assert all(
        result.recommendation is ScannerRecommendation.NO_TRADE
        and {"MISSING_EXECUTION_COST", "MISSING_MARKET_RISK"}.issubset(result.reason_codes)
        for result in unqualified_batch.ranked_results
    )


@pytest.mark.parametrize(("missing_at", "used_closed"), [(-2, 29), (-5, 3)])
def test_scanner_vetoes_recent_gaps_at_the_trailing_boundary_or_during_warmup(
    missing_at: int, used_closed: int,
) -> None:
    item = _input("CURRENT-GAP")
    series = item.candle_series
    sparse = replace(series, candles=series.candles[:missing_at] + series.candles[missing_at + 1:])
    batch = MarketScannerService().scan(
        (replace(item, candle_series=sparse),), evaluated_at_utc=NOW, macro_state=_macro(),
    )

    (market,) = batch.items
    assert market.preview.used_closed_candles == used_closed
    assert all(
        result.recommendation is ScannerRecommendation.NO_TRADE
        and "DATA_DISCONTINUOUS" in result.reason_codes
        for result in market.results
    )


def test_scanner_recovery_uses_the_largest_configured_warmup() -> None:
    item = _input("LAYERED-GAP")
    series = item.candle_series
    old = replace(series.candles[0], timestamp=NOW - timedelta(hours=4))
    catalog = ScannerProfileCatalog(strategy_patches=(
        (
            StrategyId.TREND_FOLLOW,
            ScannerProfilePatch(
                patch_id="slow-ema-35", overrides=(("trend_follow.slow_ema_period", 35),),
            ),
        ),
    ))
    profiles = resolve_scanner_profiles_from_catalog(
        catalog, canonical_underlying_id=CanonicalUnderlyingId.FRANCE_40,
    )
    batch = MarketScannerService().scan(
        (replace(item, resolved_strategy_profiles=profiles,
                 candle_series=replace(series, candles=(old, *series.candles))),),
        evaluated_at_utc=NOW,
        macro_state=_macro(),
        candidate_threshold=Decimal(0),
        watch_threshold=Decimal(0),
    )

    (market,) = batch.items
    assert market.preview.used_closed_candles == 30
    assert all(
        result.recommendation is ScannerRecommendation.NO_TRADE
        and "DATA_DISCONTINUOUS" in result.reason_codes
        for result in market.results
    )


def test_scanner_does_not_score_a_candle_whose_interval_has_not_ended() -> None:
    item = _input("FUTURE-CLOSE")
    series = item.candle_series
    ahead = replace(series, candles=tuple(
        replace(candle, timestamp=candle.timestamp + timedelta(minutes=1))
        for candle in series.candles
    ))
    batch = MarketScannerService().scan(
        (replace(item, candle_series=ahead),), evaluated_at_utc=NOW, macro_state=_macro(),
    )

    (market,) = batch.items
    assert all(
        result.recommendation is ScannerRecommendation.NO_TRADE
        and "DATA_STALE" in result.reason_codes
        for result in market.results
    )


def test_multi_market_scan_rejects_duplicate_epics_and_naive_time() -> None:
    item = _input("DUPLICATE")
    service = MarketScannerService()

    with pytest.raises(ValueError, match="unique"):
        service.scan((item, item), evaluated_at_utc=NOW, macro_state=_macro())
    with pytest.raises(ValueError, match="timezone-aware"):
        service.scan((item,), evaluated_at_utc=NOW.replace(tzinfo=None), macro_state=_macro())


def test_market_input_rejects_product_series_mismatch() -> None:
    with pytest.raises(ValueError, match="match"):
        MarketScannerInput(
            product=_product("PRODUCT"),
            candle_series=_series("OTHER"),
            context_component=_context(),
        )


def test_per_market_strategy_profile_can_enable_breakout_only() -> None:
    profile = replace(
        default_scanner_strategy_profile(),
        profile_id="breakout-only",
        enabled_strategies=(StrategyId.BREAKOUT,),
    )
    item = replace(_input("PROFILED"), strategy_profile=profile)

    batch = MarketScannerService().scan(
        (item,),
        evaluated_at_utc=NOW,
        macro_state=_macro(),
    )

    assert tuple(signal.strategy_id for signal in batch.items[0].preview.signals) == (
        StrategyId.BREAKOUT.value,
    )
    assert "STRATEGY_PROFILE:breakout-only" in batch.items[0].preview.limitations


def test_strategy_profile_rejects_empty_or_duplicate_selection() -> None:
    default = default_scanner_strategy_profile()
    with pytest.raises(ValueError, match="at least one"):
        ScannerStrategyProfile(
            profile_id="empty",
            enabled_strategies=(),
            trend_follow=default.trend_follow,
            breakout=default.breakout,
            pullback=default.pullback,
        )
    with pytest.raises(ValueError, match="duplicate"):
        replace(
            default,
            profile_id="duplicate",
            enabled_strategies=(StrategyId.BREAKOUT, StrategyId.BREAKOUT),
        )


def test_multi_strategy_profiles_are_evaluated_then_merged_with_provenance() -> None:
    catalog = ScannerProfileCatalog(
        strategy_patches=(
            (
                StrategyId.BREAKOUT,
                ScannerProfilePatch(
                    patch_id="breakout-18",
                    overrides=(("breakout.level_lookback", 18),),
                ),
            ),
            (
                StrategyId.PULLBACK,
                ScannerProfilePatch(
                    patch_id="pullback-10",
                    overrides=(("pullback.rsi_period", 10),),
                ),
            ),
        )
    )
    profiles = resolve_scanner_profiles_from_catalog(
        catalog,
        canonical_underlying_id=CanonicalUnderlyingId.US_TECH_100,
    )
    item = replace(_input("PROFILED-MULTI"), resolved_strategy_profiles=profiles)

    batch = MarketScannerService().scan(
        (item,),
        evaluated_at_utc=NOW,
        macro_state=_macro(),
    )

    market = batch.items[0]
    assert tuple(signal.strategy_id for signal in market.preview.signals) == (
        StrategyId.BREAKOUT.value,
        StrategyId.PULLBACK.value,
        StrategyId.TREND_FOLLOW.value,
    )
    assert len(market.results) == 3
    assert market.resolved_strategy_profiles == profiles
    assert profiles[1].source_for("breakout.level_lookback") == "strategy:breakout-18"
    assert profiles[2].source_for("pullback.rsi_period") == "strategy:pullback-10"
    assert any("STRATEGY_PROFILE:" in item for item in market.preview.limitations)


def test_market_input_rejects_conflicting_or_overlapping_resolved_profiles() -> None:
    profiles = resolve_scanner_profiles_from_catalog(
        ScannerProfileCatalog(),
        canonical_underlying_id=CanonicalUnderlyingId.US_TECH_100,
        strategy_ids=(StrategyId.BREAKOUT,),
    )
    with pytest.raises(ValueError, match="cannot combine"):
        replace(
            _input("CONFLICT"),
            strategy_profile=default_scanner_strategy_profile(),
            resolved_strategy_profiles=profiles,
        )
    with pytest.raises(ValueError, match="must not overlap"):
        replace(_input("OVERLAP"), resolved_strategy_profiles=(profiles[0], profiles[0]))


def test_market_input_rejects_event_driven_resolved_profile() -> None:
    default = default_scanner_strategy_profile()
    event_profile = replace(
        default,
        profile_id="event-invalid",
        enabled_strategies=(StrategyId.EVENT_DRIVEN,),
    )
    resolved = ResolvedScannerStrategyProfile(
        profile=event_profile,
        sources=(("enabled_strategies", "fixture"),),
    )

    with pytest.raises(ValueError, match="exactly one technical"):
        replace(_input("EVENT"), resolved_strategy_profiles=(resolved,))
