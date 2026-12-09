from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.analysis import (
    AnalysisCandle,
    DataState,
    IndicatorInput,
    SignalSide,
    StrategySignal,
)
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.positions import PaperExitReason
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayExperimentConfig,
    ReplayPricePrecision,
)
from trading_ig_assistant.domain.risk import RiskLimits
from trading_ig_assistant.services.market_sentiment_economics_service import (
    REPLAY_OHLC_FILL_MODEL_VERSION,
    ReplayEconomicsAssumptions,
    ReplayEconomicsStatus,
    simulate_market_sentiment_economics,
)
from trading_ig_assistant.services.market_sentiment_replay_service import (
    run_market_sentiment_replay,
)
from trading_ig_assistant.services.replay_validation_service import build_rolling_walk_forward_plan

START = datetime(2026, 12, 9, 10, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
MARKET = CanonicalUnderlyingId.FRANCE_40
COSTS = ReplayEconomicsAssumptions(
    initial_equity=Decimal("10000"),
    cash_per_point=Decimal("2"),
    spread_points=Decimal("1"),
    fee_per_unit_per_side=Decimal("0.1"),
    slippage_points_per_side=Decimal("0.2"),
)


def _dataset(
    values: tuple[tuple[int, int, int, int], ...],
    *,
    basis: str = "mid",
    minutes: tuple[int, ...] | None = None,
    receipts: tuple[datetime, ...] = (),
) -> ReplayDataset:
    if minutes is None:
        minutes = tuple(range(len(values)))
    return ReplayDataset(
        dataset_id="SYNTHETIC",
        dataset_version="v1",
        instrument_id="TEST-FRANCE",
        timeframe="60s",
        source="SYNTHETIC",
        price_basis=basis,
        resolution_seconds=60,
        candles=tuple(
            AnalysisCandle(
                START + minute * MINUTE,
                Decimal(open_),
                Decimal(high),
                Decimal(low),
                Decimal(close),
                None,
                True,
            )
            for minute, (open_, high, low, close) in zip(minutes, values, strict=True)
        ),
        available_at_utc=receipts,
    )


class _Signals:
    strategy_id = "fixture"

    def __init__(
        self, sides: dict[int, SignalSide], *, expires_after: timedelta = 9 * MINUTE
    ) -> None:
        self.sides = sides
        self.expires_after = expires_after

    def evaluate(self, inputs: IndicatorInput) -> StrategySignal:
        index = len(inputs.candles) - 1
        decision_at = inputs.candles[-1].timestamp_utc + MINUTE
        side = self.sides.get(index, SignalSide.FLAT)
        stop, target = (96, 106) if side is SignalSide.BUY else (104, 95)
        return StrategySignal(
            signal_id=f"signal-{index}",
            strategy_id=self.strategy_id,
            strategy_version="v1",
            instrument_id=inputs.instrument_id,
            side=side,
            generated_at_utc=decision_at,
            valid_until_utc=decision_at + self.expires_after,
            data_state=DataState.READY,
            reason_codes=(),
            features=(),
            provenance=(),
            entry_zone=(Decimal("98"), Decimal("102")),
            invalidation=Decimal(stop),
            target=Decimal(target),
        )


def _sentiment(
    market: CanonicalUnderlyingId,
    at: datetime,
    *,
    covered: bool = True,
    bias: DirectionalBias = DirectionalBias.NEUTRAL,
) -> MarketSentiment:
    return MarketSentiment(
        market=market,
        as_of_utc=at,
        horizon=SentimentHorizon.INTRADAY,
        score=0 if bias is DirectionalBias.NEUTRAL else -30,
        bias=bias,
        confidence="medium",
        impact="medium",
        event_risk=EventRisk.LOW if covered else EventRisk.UNKNOWN,
        timing="clear" if covered else "unknown",
        hold_until_utc=None,
        next_event=None,
        contradictory=False,
        evidence=(),
        calendar_covered=covered,
    )


def _comparison(dataset, strategy, callback=_sentiment, *, validation_plan=None):
    config = ReplayExperimentConfig(
        experiment_id="SYNTHETIC",
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.dataset_version,
        strategy_id=strategy.strategy_id,
        rules_version="v1",
        code_revision="fixture",
        management_mode="signal-only",
        currency="EUR",
        fill_model_version="not-used",
        price_precision=ReplayPricePrecision.OHLC_APPROXIMATION,
    )
    return run_market_sentiment_replay(
        config,
        dataset,
        strategy,
        market=MARKET,
        sentiment_at=callback,
        validation_plan=validation_plan,
    )


def test_same_costs_and_adverse_ohlc_exit_for_all_three_variants() -> None:
    dataset = _dataset(
        ((100, 100, 100, 100), (100, 125, 80, 100), (100, 109, 94, 100), (100, 100, 100, 100))
    )
    comparison = _comparison(dataset, _Signals({0: SignalSide.BUY}))
    result = simulate_market_sentiment_economics(
        comparison, dataset, COSTS, sentiment_at=_sentiment
    )

    assert result.assumptions == COSTS
    assert result.dataset_sha256 == comparison.dataset_sha256
    assert result.starts_at_utc == START
    assert result.ends_at_utc == START + 4 * MINUTE
    assert len(result.variants) == 3
    for variant in result.variants:
        assert variant.metrics.config.fill_model_version == REPLAY_OHLC_FILL_MODEL_VERSION
        assert variant.metrics.config.price_precision is ReplayPricePrecision.OHLC_APPROXIMATION
        assert variant.decisions[0].status is ReplayEconomicsStatus.EXECUTED
        assert variant.decisions[0].entry_at_utc == START + 2 * MINUTE
        assert variant.decisions[0].decision_at_utc == START + MINUTE
        assert variant.metrics.net_pnl == Decimal("-10.2")
        assert variant.metrics.max_drawdown == Decimal("10.2")
        assert variant.metrics.uncertain_trade_count == 1
        (trade,) = variant.trades
        assert trade.position.entry_price == Decimal("100.7")
        assert trade.position.close_price == Decimal("95.8")
        assert trade.position.exit_reason is PaperExitReason.STOP
        assert trade.execution_uncertainty_codes == ("INTRABAR_STOP_FIRST",)


@pytest.mark.parametrize(
    ("basis", "opening", "low"), [("bid", 100, 92), ("mid", 100.5, 92.5), ("ask", 101, 93)]
)
def test_short_target_uses_executable_ask_with_common_slippage(basis, opening, low):
    dataset = _dataset(
        ((opening, opening, opening, opening),) * 2 + ((opening, opening, low, opening),),
        basis=basis,
    )
    comparison = _comparison(dataset, _Signals({0: SignalSide.SELL}))
    result = simulate_market_sentiment_economics(
        comparison, dataset, COSTS, sentiment_at=_sentiment
    )
    (trade,) = result.variants[0].trades
    assert trade.position.entry_price == Decimal("99.8")
    assert trade.position.close_price == Decimal("95.2")
    assert trade.position.realized_pnl == Decimal("8.8")
    assert trade.position.exit_reason is PaperExitReason.TARGET


def test_rechecks_calendar_and_news_before_executing_a_booked_decision():
    dataset = _dataset(
        ((100, 100, 100, 100),) * 5,
        receipts=tuple(START + MINUTE * delay for delay in (1.1, 2.1, 3.1, 4.1, 5.1)),
    )

    def context(market, at):
        # The BUY is admitted at decision time but new bearish evidence exists at its open.
        if at == START + 2 * MINUTE:
            return _sentiment(market, at, bias=DirectionalBias.BEARISH)
        if at == START + 3 * MINUTE:
            return replace(_sentiment(market, at), event_risk=EventRisk.HIGH, timing="hold")
        return _sentiment(market, at)

    comparison = _comparison(dataset, _Signals({0: SignalSide.BUY, 1: SignalSide.BUY}), context)
    cohort = simulate_market_sentiment_economics(comparison, dataset, COSTS, sentiment_at=context)
    technical, calendar, news = cohort.variants
    assert technical.metrics.trade_count == calendar.metrics.trade_count == 1
    assert not news.trades
    assert news.decisions[0].reason_codes == ("OPEN_NEWS_OPPOSES_TECHNICAL",)
    assert calendar.decisions[1].reason_codes == ("OPEN_CALENDAR_HOLD",)
    assert news.decisions[1].reason_codes == ("OPEN_CALENDAR_HOLD",)
    assert technical.trades[0].execution_uncertainty_codes == ("FORCED_CLOSE_AT_SAMPLE_END",)


def test_delayed_receipts_shift_entry_and_latest_eligible_candidate_wins() -> None:
    dataset = _dataset(
        ((100, 100, 100, 100),) * 6,
        receipts=tuple(START + MINUTE * delay for delay in (2.1, 2.4, 3.2, 4.2, 5.2, 6.2)),
    )
    comparison = _comparison(dataset, _Signals({0: SignalSide.BUY, 1: SignalSide.SELL}))
    result = simulate_market_sentiment_economics(
        comparison, dataset, COSTS, sentiment_at=_sentiment
    )

    technical = result.variants[0]
    assert technical.decisions[0].reason_codes == ("SUPERSEDED_AT_OPEN",)
    assert technical.decisions[1].entry_at_utc == START + 3 * MINUTE
    (trade,) = technical.trades
    assert trade.latest_source_at_utc == START + 2.4 * MINUTE
    assert trade.position.closed_at_utc == START + 6 * MINUTE
    assert trade.execution_uncertainty_codes == ("FORCED_CLOSE_AT_SAMPLE_END",)


def test_rejects_price_gap_at_entry_and_models_adverse_gap_for_held_trade() -> None:
    dataset = _dataset(
        ((100, 100, 100, 100),) * 3 + ((91, 94, 90, 92),) * 2,
        minutes=(0, 1, 2, 4, 5),
    )
    comparison = _comparison(dataset, _Signals({0: SignalSide.BUY, 1: SignalSide.BUY}))
    result = simulate_market_sentiment_economics(
        comparison, dataset, COSTS, sentiment_at=_sentiment
    )

    first = result.variants[0]
    assert first.decisions[0].entry_at_utc == START + 2 * MINUTE
    assert first.decisions[1].reason_codes == ("UNOBSERVED_ENTRY_GAP",)
    (trade,) = first.trades
    assert trade.position.close_price == Decimal("90.3")
    assert trade.position.closed_at_utc == START + 4 * MINUTE
    assert trade.execution_uncertainty_codes == ("STOP_GAP_AT_OPEN", "UNOBSERVED_GAP")


def test_execution_failures_are_reported_without_opening_a_position() -> None:
    dataset = _dataset(
        ((100, 100, 100, 100),) * 3 + ((103, 103, 103, 103),) + ((100, 100, 100, 100),) * 2
    )
    strategy = _Signals({0: SignalSide.BUY, 1: SignalSide.BUY, 5: SignalSide.BUY})
    comparison = _comparison(dataset, strategy)
    costs = replace(COSTS, risk_limits=RiskLimits(per_trade_fraction=Decimal("0")))
    result = simulate_market_sentiment_economics(
        comparison, dataset, costs, sentiment_at=_sentiment
    )

    technical = result.variants[0]
    assert technical.decisions[0].status is ReplayEconomicsStatus.RISK_REFUSED
    assert technical.decisions[0].reason_codes == ("per_trade_limit",)
    assert technical.decisions[1].reason_codes == ("OPEN_OUTSIDE_ENTRY_ZONE",)
    assert technical.decisions[5].reason_codes == ("NO_LATER_OPEN_IN_SAMPLE",)
    assert not technical.trades

    expired = _comparison(dataset, _Signals({0: SignalSide.BUY}, expires_after=MINUTE))
    result = simulate_market_sentiment_economics(expired, dataset, COSTS, sentiment_at=_sentiment)
    assert result.variants[0].decisions[0].reason_codes == ("SIGNAL_EXPIRED_BEFORE_OPEN",)


def test_partition_end_forces_exit_before_any_unused_tail_and_rejects_altered_bars():
    dataset = _dataset(((100, 100, 100, 100),) * 8 + ((100, 115, 100, 114),))
    plan = build_rolling_walk_forward_plan(
        dataset, train_points=2, validation_points=2, test_points=4, step_points=4
    )
    comparison = _comparison(
        dataset, _Signals({3: SignalSide.SELL, 4: SignalSide.BUY}), validation_plan=plan
    )
    result = simulate_market_sentiment_economics(
        comparison, dataset, COSTS, sentiment_at=_sentiment
    )

    assert plan.unused_tail_points == 1
    assert result.test_partition == plan.folds[0].test
    assert result.starts_at_utc == START + 4 * MINUTE
    assert result.ends_at_utc == START + 8 * MINUTE
    assert result.variants[0].decisions[0].signal_id == "signal-4"
    (trade,) = result.variants[0].trades
    assert trade.position.closed_at_utc == result.ends_at_utc
    assert trade.position.exit_reason is PaperExitReason.MANUAL
    assert trade.position.realized_pnl == Decimal("-3.2")
    changed = replace(
        dataset, candles=(*dataset.candles[:-1], replace(dataset.candles[-1], high=Decimal("116")))
    )
    with pytest.raises(ValueError, match="exact source candles"):
        simulate_market_sentiment_economics(comparison, changed, COSTS, sentiment_at=_sentiment)


def test_previous_intrabar_exit_must_be_observed_before_using_freed_capacity():
    dataset = _dataset(
        ((100, 100, 100, 100),) * 2 + ((100, 100, 94, 100),) + ((100, 100, 100, 100),) * 2,
        receipts=tuple(START + MINUTE * delay for delay in (1.1, 2.1, 3.4, 4.1, 5.1)),
    )
    comparison = _comparison(dataset, _Signals({0: SignalSide.BUY, 1: SignalSide.BUY}))
    result = simulate_market_sentiment_economics(
        comparison, dataset, COSTS, sentiment_at=_sentiment
    )

    technical = result.variants[0]
    assert technical.decisions[0].status is ReplayEconomicsStatus.EXECUTED
    assert technical.decisions[1].reason_codes == ("PRIOR_EXIT_NOT_YET_OBSERVED",)
    assert len(technical.trades) == 1


def test_never_trusts_current_research_results_or_future_opening_context():
    dataset = _dataset(((100, 100, 100, 100),) * 5)
    comparison = _comparison(dataset, _Signals({0: SignalSide.BUY}))

    def future(market, at):
        return _sentiment(market, at + MINUTE)

    with pytest.raises(ValueError, match="context at the decision boundary"):
        simulate_market_sentiment_economics(comparison, dataset, COSTS, sentiment_at=future)
