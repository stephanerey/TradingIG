"""Causally computed indicator series reused by successive replay frames."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from trading_ig_assistant.domain.analysis import (
    IndicatorInput,
    IndicatorSeriesValue,
    IndicatorSetValue,
    IndicatorValue,
)
from trading_ig_assistant.domain.replay import ReplayDataset
from trading_ig_assistant.services.indicator_service import IndicatorService


class ReplayIndicatorService(IndicatorService):
    """Same indicators as live strategies for immutable prefixes from the replay feed."""

    def __init__(self, dataset: ReplayDataset) -> None:
        self._source = IndicatorInput(
            instrument_id=dataset.instrument_id,
            timeframe=dataset.timeframe,
            source=dataset.source,
            price_basis=dataset.price_basis,
            candles=dataset.candles,
        )
        self._series: dict[tuple[str, int], IndicatorSeriesValue] = {}

    def ema(self, indicator_input: IndicatorInput, period: int) -> IndicatorValue:
        return self._value(indicator_input, period, "ema", self.ema_series, super().ema)

    def rsi(self, indicator_input: IndicatorInput, period: int) -> IndicatorValue:
        return self._value(indicator_input, period, "rsi", self.rsi_series, super().rsi)

    def atr(self, indicator_input: IndicatorInput, period: int) -> IndicatorValue:
        return self._value(indicator_input, period, "atr", self.atr_series, super().atr)

    def recent_levels(self, indicator_input: IndicatorInput, period: int) -> IndicatorSetValue:
        count = self._prefix_count(indicator_input)
        tail = replace(indicator_input, candles=indicator_input.candles[-period:])
        return replace(super().recent_levels(tail, period), observed_points=count)

    def volume_ratio(self, indicator_input: IndicatorInput, period: int) -> IndicatorValue:
        count = self._prefix_count(indicator_input)
        tail = replace(indicator_input, candles=indicator_input.candles[-(period + 1):])
        return replace(super().volume_ratio(tail, period), observed_points=count)

    def _value(
        self,
        indicator_input: IndicatorInput,
        period: int,
        name: str,
        build: Callable[[IndicatorInput, int], IndicatorSeriesValue],
        direct: Callable[[IndicatorInput, int], IndicatorValue],
    ) -> IndicatorValue:
        count = self._prefix_count(indicator_input)
        key = name, period
        series = self._series.get(key)
        if series is None:
            series = self._series[key] = build(self._source, period)
        index = count - series.required_points
        if index < 0:
            return direct(indicator_input, period)
        point = series.points[index]
        if point.timestamp_utc != indicator_input.candles[-1].timestamp_utc:
            raise ValueError("Replay indicator is not aligned with its closed candle.")
        return IndicatorValue(
            name=series.name,
            state=series.state,
            value=point.value,
            required_points=series.required_points,
            observed_points=count,
            reason_codes=series.reason_codes,
            provenance=series.provenance,
        )

    def _prefix_count(self, indicator_input: IndicatorInput) -> int:
        candles = indicator_input.candles
        count = len(candles)
        # The replay feed owns prefix construction. Check its source and endpoints.
        if (
            count > len(self._source.candles)
            or indicator_input.provenance() != self._source.provenance()
            or (
                count
                and (
                    candles[0] is not self._source.candles[0]
                    or candles[-1] is not self._source.candles[count - 1]
                )
            )
        ):
            raise ValueError("Replay indicator requires a prefix of the same candle source.")
        return count
