"""Build the same closed, exact-contract observations for the runtime and offline replay."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from trading_ig_assistant.domain.market_data import ChartCandleSeries, ChartPriceBasis
from trading_ig_assistant.services.demo_decision import Frame
from trading_ig_assistant.services.indicator_service import _ema_series_values, atr
from trading_ig_assistant.services.scanner_preview_service import (
    ScannerStrategyProfile,
    chart_series_to_closed_indicator_input,
    evaluate_technical_strategies,
)

_MINUTE = timedelta(minutes=1)


def build_frame(series: ChartCandleSeries, profiles: tuple[ScannerStrategyProfile, ...],
                now: datetime) -> Frame | None:
    if (series.selected_product_epic != series.chart_source_epic
            or series.resolution_seconds != 60 or series.price_basis != ChartPriceBasis.BID
            or not profiles or len(series.candles) < 2):
        return None
    data = chart_series_to_closed_indicator_input(series)
    candles = data.candles
    last = candles[-1]
    closed = last.timestamp_utc + _MINUTE
    prior = replace(data, candles=candles[:-1])
    previous = tuple(
        (s.strategy_id, s.side.value)
        for profile in profiles if prior.candles
        for s in evaluate_technical_strategies(prior, profile)
        if s.data_state.value == "ready" and s.generated_at_utc == closed - _MINUTE
    )
    trend = next((p for p in profiles if "trend_follow" in p.enabled_strategies), profiles[0])
    cfg = trend.trend_follow
    fast, slow, slope = cfg.fast_ema_period, cfg.slow_ema_period, cfg.slope_lookback

    def direction(minutes: int) -> str:
        # Only the closing prices of complete, UTC-aligned groups from a continuous suffix.
        values = [bar.close for i, bar in enumerate(candles, 1)
                  if i >= minutes and (bar.timestamp_utc.minute + 1) % minutes == 0]
        if len(values) < slow + slope:
            return "unknown"
        f = _ema_series_values(values, fast)[-1]
        s = _ema_series_values(values, slow)
        if f > s[-1] > s[-1 - slope]:
            return "buy"
        if f < s[-1] < s[-1 - slope]:
            return "sell"
        return "flat"

    return Frame(
        series.selected_product_epic, closed, previous,
        tuple((m, direction(m)) for m in (1, 5, 15, 60)), (fast, slow, slope),
        series.candles[-1].timestamp == closed and closed <= now < closed + _MINUTE,
        last.high - last.low, atr(data, cfg.atr_period).value,
    )
