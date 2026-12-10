"""Deterministic fictional market replay shared by the console and Strategy Lab."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import ChartPriceBasis
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.replay import ReplayDataset
from trading_ig_assistant.services.market_sentiment_economics_service import (
    ReplayEconomicsAssumptions,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

_MINUTE = timedelta(minutes=1)
_REFERENCE_EPICS = dict(INITIAL_IG_REFERENCE_EPICS)
FICTIONAL_REPLAY_ASSUMPTIONS = ReplayEconomicsAssumptions(
    initial_equity=Decimal("10000"),
    cash_per_point=Decimal("1"),
    spread_points=Decimal("0.02"),
    fee_per_unit_per_side=Decimal("0.01"),
    slippage_points_per_side=Decimal("0.01"),
)


def build_market_replay_example() -> tuple[
    ReplayDataset,
    CanonicalUnderlyingId,
    Callable[[CanonicalUnderlyingId, datetime], MarketSentiment],
]:
    start = datetime(2026, 6, 15, 10, tzinfo=UTC)
    market = CanonicalUnderlyingId.SPOT_GOLD
    release = start + 70 * _MINUTE
    step = Decimal("0.10")
    candles = []
    for index in range(126):
        price = Decimal("100") + index * step
        candles.append(
            AnalysisCandle(
                timestamp_utc=start + index * _MINUTE,
                open=price,
                high=price + Decimal("0.80"),
                low=price - Decimal("0.70"),
                close=price + step,
                volume=None,
                closed=True,
            )
        )
    dataset = ReplayDataset(
        dataset_id="replay-economics-fiction-or-spot",
        dataset_version="1",
        instrument_id=_REFERENCE_EPICS[market],
        timeframe="60s",
        source="SYNTHETIC",
        price_basis=ChartPriceBasis.MID.value,
        resolution_seconds=60,
        candles=tuple(candles),
        available_at_utc=tuple(
            candle.timestamp_utc + _MINUTE + timedelta(milliseconds=100) for candle in candles
        ),
    )
    watch = (
        WatchItem(
            "fiction-fomc",
            "FOMC Meeting",
            "Federal Reserve (fixture)",
            "https://www.federalreserve.gov/newsevents/fiction-calendar.htm",
            ContextCategory.CENTRAL_BANK,
            start,
            scheduled_at_utc=release,
            tags=("fomc", "us"),
            markets=(market,),
        ),
        WatchItem(
            "fiction-announcement",
            "Federal Reserve lowers the target range for the federal funds rate",
            "Federal Reserve (fixture)",
            "https://www.federalreserve.gov/newsevents/pressreleases/monetary-fiction.htm",
            ContextCategory.CENTRAL_BANK,
            release + _MINUTE,
            published_at_utc=release,
            markets=(market,),
        ),
    )

    def context(selected_market: CanonicalUnderlyingId, as_of_utc: datetime) -> MarketSentiment:
        return score_market_sentiment(
            selected_market, watch, as_of_utc=as_of_utc, calendar_covered=True
        )

    return dataset, market, context
