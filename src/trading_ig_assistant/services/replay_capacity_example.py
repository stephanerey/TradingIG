"""Fictional simultaneous proposals used to check portfolio-capacity behavior."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.domain.analysis import (
    AnalysisCandle,
    DataState,
    IndicatorInput,
    SignalSide,
    StrategySignal,
)
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayExperimentConfig,
    ReplayPricePrecision,
)
from trading_ig_assistant.services.market_sentiment_economics_service import (
    REPLAY_OHLC_FILL_MODEL_VERSION,
    PortfolioReplayCapResult,
    PortfolioReplayLeg,
    ReplayEconomicsAssumptions,
    ReplayEconomicsVariant,
    compare_portfolio_position_caps,
)
from trading_ig_assistant.services.market_sentiment_replay_service import (
    run_market_sentiment_replay,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.strategy_clock_service import candle_available_at

_START = datetime(2026, 6, 15, 10, tzinfo=UTC)
_MINUTE = timedelta(minutes=1)
_CASES = (
    (CanonicalUnderlyingId.FRANCE_40, 3, True),
    (CanonicalUnderlyingId.GERMANY_40, 4, True),
    (CanonicalUnderlyingId.US_TECH_100, 4, False),
)
_REFERENCE_EPICS = dict(INITIAL_IG_REFERENCE_EPICS)


class _OneProposal:
    strategy_id = "fiction-capacity"

    def evaluate(self, inputs: IndicatorInput) -> StrategySignal:
        generated = candle_available_at(inputs.candles[-1], inputs.timeframe)
        opens = len(inputs.candles) == 1
        return StrategySignal(
            signal_id=f"{inputs.instrument_id}:{generated.isoformat()}",
            strategy_id=self.strategy_id,
            strategy_version="1",
            instrument_id=inputs.instrument_id,
            side=SignalSide.BUY if opens else SignalSide.FLAT,
            generated_at_utc=generated,
            valid_until_utc=generated + timedelta(minutes=3),
            data_state=DataState.READY,
            reason_codes=("FICTIONAL_SIMULTANEOUS_PROPOSAL",) if opens else ("FIXTURE_WAIT",),
            features=(),
            provenance=("fiction:capacity",),
            entry_zone=(Decimal("99"), Decimal("101")) if opens else None,
            invalidation=Decimal("98") if opens else None,
            target=Decimal("103") if opens else None,
        )


def run_capacity_example(
    *,
    assumptions: ReplayEconomicsAssumptions | None = None,
    currency: str = "EUR",
    variant: ReplayEconomicsVariant = ReplayEconomicsVariant.TECHNICAL_ONLY,
) -> tuple[PortfolioReplayCapResult, ...]:
    legs = []
    for market, exit_bar, target in _CASES:
        candles = tuple(
            AnalysisCandle(
                timestamp_utc=_START + index * _MINUTE,
                open=Decimal("100"),
                high=Decimal("103.5" if index == exit_bar and target else "100.5"),
                low=Decimal("97.5" if index == exit_bar and not target else "99.5"),
                close=Decimal("100"),
                volume=None,
                closed=True,
            )
            for index in range(6)
        )
        dataset = ReplayDataset(
            dataset_id=f"capacity-example-{market.value}",
            dataset_version="1",
            instrument_id=_REFERENCE_EPICS[market],
            timeframe="60s",
            source="SYNTHETIC",
            price_basis="mid",
            resolution_seconds=60,
            candles=candles,
            available_at_utc=tuple(
                candle.timestamp_utc + _MINUTE + timedelta(milliseconds=100) for candle in candles
            ),
        )
        config = ReplayExperimentConfig(
            experiment_id="fiction-capacity-v1",
            dataset_id=dataset.dataset_id,
            dataset_version=dataset.dataset_version,
            strategy_id=_OneProposal.strategy_id,
            rules_version="1",
            code_revision="fiction-capacity-v1",
            management_mode="capacity-example",
            currency=currency,
            fill_model_version=REPLAY_OHLC_FILL_MODEL_VERSION,
            price_precision=ReplayPricePrecision.OHLC_APPROXIMATION,
        )
        comparison = run_market_sentiment_replay(
            config, dataset, _OneProposal(), market=market, sentiment_at=_context
        )
        legs.append(PortfolioReplayLeg(comparison, dataset))

    assumptions = assumptions or ReplayEconomicsAssumptions(
        initial_equity=Decimal("10000"),
        cash_per_point=Decimal("1"),
        spread_points=Decimal("0.20"),
        fee_per_unit_per_side=Decimal("0.05"),
        slippage_points_per_side=Decimal("0.10"),
    )
    return compare_portfolio_position_caps(
        tuple(legs), assumptions, sentiment_at=_context, variant=variant
    )


def _context(market: CanonicalUnderlyingId, as_of_utc: datetime) -> MarketSentiment:
    return score_market_sentiment(market, (), as_of_utc=as_of_utc, calendar_covered=True)
