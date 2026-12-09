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
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_watch import WatchItem, WatchResult, WatchSource
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayExperimentConfig,
    ReplayMode,
    ReplayPricePrecision,
)
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.market_sentiment_replay_service import (
    ReplayDirectionCounts,
    run_market_sentiment_replay,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.replay_validation_service import (
    build_chronological_validation_plan,
    fingerprint_replay_dataset,
)
from trading_ig_assistant.services.strategy_clock_service import candle_available_at
from trading_ig_assistant.services.strategy_lab_dataset_service import (
    StrategyLabDatasetRequest,
    StrategyLabDatasetService,
)
from trading_ig_assistant.services.technical_strategy_service import (
    LevelParameters,
    TrendFollowConfig,
    TrendFollowStrategy,
)

GOLD = CanonicalUnderlyingId.SPOT_GOLD
FED_DECISION = datetime(2026, 12, 9, 19, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
PHASES = (-120, -5, 25, 35, 36, 37)


def _dataset() -> ReplayDataset:
    return ReplayDataset(
        dataset_id="SENTIMENT-REPLAY-FIXTURE",
        dataset_version="v1",
        instrument_id="SYNTHETIC-GOLD",
        timeframe="60s",
        source="SYNTHETIC",
        price_basis="mid",
        resolution_seconds=60,
        candles=tuple(
            AnalysisCandle(
                timestamp_utc=FED_DECISION + MINUTE * (offset - 1),
                open=Decimal("100"),
                high=Decimal("101"),
                low=Decimal("99"),
                close=Decimal("100"),
                volume=None,
                closed=True,
            )
            for offset in PHASES
        ),
    )


def _config(dataset: ReplayDataset, strategy_id: str = "fixture") -> ReplayExperimentConfig:
    return ReplayExperimentConfig(
        experiment_id="SENTIMENT-FIXTURE",
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.dataset_version,
        strategy_id=strategy_id,
        rules_version="v1",
        code_revision="fixture",
        management_mode="signal-only",
        currency="EUR",
        fill_model_version="not-used",
        price_precision=ReplayPricePrecision.OHLC_APPROXIMATION,
    )


class _FixedStrategy:
    strategy_id = "fixture"
    sides = (
        SignalSide.BUY,
        SignalSide.BUY,
        SignalSide.BUY,
        SignalSide.BUY,
        SignalSide.SELL,
        SignalSide.FLAT,
    )

    def evaluate(self, inputs: IndicatorInput) -> StrategySignal:
        index = len(inputs.candles) - 1
        decision_at = candle_available_at(inputs.candles[-1], inputs.timeframe)
        return StrategySignal(
            signal_id=f"signal-{index}",
            strategy_id=self.strategy_id,
            strategy_version="v1",
            instrument_id=inputs.instrument_id,
            side=self.sides[index],
            generated_at_utc=decision_at,
            valid_until_utc=decision_at + MINUTE,
            data_state=DataState.READY,
            reason_codes=("SYNTHETIC_TEST",),
            features=(),
            provenance=(),
        )


def _fed_items() -> tuple[WatchItem, ...]:
    return (
        WatchItem(
            "fomc",
            "FOMC Meeting",
            "Federal Reserve",
            "https://www.federalreserve.gov/newsevents/2026-december.htm",
            ContextCategory.CENTRAL_BANK,
            FED_DECISION - timedelta(days=1),
            scheduled_at_utc=FED_DECISION,
            tags=("us", "calendar", "fomc"),
            markets=(GOLD,),
        ),
        WatchItem(
            "fed-rate-cut",
            "Federal Reserve lowers the target range for the federal funds rate",
            "Federal Reserve",
            "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm",
            ContextCategory.CENTRAL_BANK,
            FED_DECISION + MINUTE * 30,
            published_at_utc=FED_DECISION + MINUTE,
            markets=(GOLD,),
        ),
    )


def _sentiment_at(market: CanonicalUnderlyingId, as_of_utc: datetime):
    return score_market_sentiment(market, _fed_items(), as_of_utc=as_of_utc, calendar_covered=True)


def test_same_replay_waits_for_fed_and_tests_only_received_news():
    dataset = _dataset()
    config = _config(dataset)
    result = run_market_sentiment_replay(
        config, dataset, _FixedStrategy(), market=GOLD, sentiment_at=_sentiment_at
    )
    assert result == run_market_sentiment_replay(
        config, dataset, _FixedStrategy(), market=GOLD, sentiment_at=_sentiment_at
    )
    assert result.technical_only == ReplayDirectionCounts(4, 1, 1)
    assert result.calendar_guarded == ReplayDirectionCounts(3, 1, 2)
    assert result.calendar_and_news == ReplayDirectionCounts(1, 0, 5)

    prior, hold, delayed, confirmation, opposition, flat = result.decisions
    assert prior.calendar_guarded is ConsultativeDirection.BUY
    assert prior.news_reason == "NEWS_EVIDENCE_UNKNOWN"
    assert all(proof.item.item_id != "fed-rate-cut" for proof in prior.context.evidence)
    assert hold.calendar_reason == "CALENDAR_HOLD"
    assert hold.calendar_and_news is ConsultativeDirection.WAIT
    assert hold.context.next_event.item_id == "fomc"
    assert delayed.calendar_reason == "CALENDAR_PASSED"
    assert delayed.news_reason == "NEWS_EVIDENCE_UNKNOWN"
    assert all(proof.item.item_id != "fed-rate-cut" for proof in delayed.context.evidence)
    assert confirmation.news_reason == "NEWS_CONFIRMS_TECHNICAL"
    assert any(proof.item.item_id == "fed-rate-cut" for proof in confirmation.context.evidence)
    assert opposition.news_reason == "NEWS_OPPOSES_TECHNICAL"
    assert flat.news_reason == "TECHNICAL_WAIT"


def test_replay_partition_filters_results_after_preserving_warmup_and_fingerprint():
    dataset = _dataset()
    config = _config(dataset)
    plan = build_chronological_validation_plan(
        dataset, train_points=1, validation_points=1, test_points=4
    )
    result = run_market_sentiment_replay(
        config,
        dataset,
        _FixedStrategy(),
        market=GOLD,
        sentiment_at=_sentiment_at,
        validation_plan=plan,
    )
    assert result.test_partition == plan.folds[0].test
    assert [row.signal.signal_id for row in result.decisions] == [
        "signal-2",
        "signal-3",
        "signal-4",
        "signal-5",
    ]
    assert result.technical_only == ReplayDirectionCounts(2, 1, 1)
    assert result.calendar_and_news == ReplayDirectionCounts(1, 0, 3)
    changed = replace(dataset, candles=dataset.candles[:-1])
    with pytest.raises(ValueError, match="does not match dataset content"):
        run_market_sentiment_replay(
            config,
            changed,
            _FixedStrategy(),
            market=GOLD,
            sentiment_at=_sentiment_at,
            validation_plan=plan,
        )


def test_replay_refuses_ex_post_or_a_context_for_another_observation():
    dataset = _dataset()
    config = _config(dataset)
    with pytest.raises(ValueError, match="point-in-time"):
        run_market_sentiment_replay(
            replace(config, replay_mode=ReplayMode.EX_POST_DISCOVERY),
            dataset,
            _FixedStrategy(),
            market=GOLD,
            sentiment_at=_sentiment_at,
        )
    with pytest.raises(ValueError, match="decision boundary"):
        run_market_sentiment_replay(
            config,
            dataset,
            _FixedStrategy(),
            market=GOLD,
            sentiment_at=lambda market, as_of: _sentiment_at(market, as_of + MINUTE),
        )


def test_replay_rejects_late_strategy_decisions_and_future_proof():
    dataset = _dataset()
    config = _config(dataset)

    class LateStrategy(_FixedStrategy):
        def evaluate(self, inputs: IndicatorInput) -> StrategySignal:
            signal = super().evaluate(inputs)
            return replace(signal, generated_at_utc=signal.generated_at_utc + MINUTE)

    with pytest.raises(ValueError, match="signal at candle close"):
        run_market_sentiment_replay(
            config,
            dataset,
            LateStrategy(),
            market=GOLD,
            sentiment_at=_sentiment_at,
        )

    late_context = _sentiment_at(GOLD, FED_DECISION + MINUTE * 35)
    with pytest.raises(ValueError, match="future evidence"):
        run_market_sentiment_replay(
            config,
            dataset,
            _FixedStrategy(),
            market=GOLD,
            sentiment_at=lambda _market, as_of: replace(late_context, as_of_utc=as_of),
        )


def test_qualified_sqlite_60s_dataset_drives_an_existing_technical_strategy(tmp_path):
    store = SQLiteStore(tmp_path / "strategy-lab.sqlite")
    store.initialize()
    repository = MarketCandleRepository(store)
    scope = MarketCandleScope("demo", "fixture", "SYNTHETIC-GOLD", ChartPriceBasis.MID, 60)
    start = FED_DECISION + timedelta(hours=4)
    for index in range(8):
        value = Decimal(100 + index)
        repository.append_closed(
            scope,
            Candle(
                timestamp=start + MINUTE * index,
                open=value,
                high=value + 1,
                low=value - 1,
                close=value,
                volume=None,
            ),
        )
    qualified = StrategyLabDatasetService(
        repository, now_provider=lambda: start + MINUTE * 9
    ).qualify(
        StrategyLabDatasetRequest(
            scope=scope,
            starts_at_utc=start,
            ends_at_utc=start + MINUTE * 8,
            required_warmup_points=4,
            synthetic_data=True,
        )
    )
    strategy = TrendFollowStrategy(
        TrendFollowConfig(
            strategy_version="v1",
            fast_ema_period=2,
            slow_ema_period=3,
            slope_lookback=1,
            atr_period=2,
            max_extension_atr=Decimal("10"),
            levels=LevelParameters(Decimal("0.5"), Decimal("1"), Decimal("2")),
            valid_for=MINUTE * 5,
        )
    )
    dataset = qualified.replay_dataset
    replay = run_market_sentiment_replay(
        _config(dataset, strategy.strategy_id),
        dataset,
        strategy,
        market=GOLD,
        required_warmup_points=qualified.required_warmup_points,
        sentiment_at=lambda market, as_of: score_market_sentiment(market, (), as_of_utc=as_of),
    )

    assert dataset.timeframe == "60s"
    assert len(replay.decisions) == len(dataset.candles)
    assert replay.decisions[-1].signal.generated_at_utc == start + MINUTE * 8
    assert replay.decisions[-1].technical_only is ConsultativeDirection.BUY
    assert replay.decisions[-1].calendar_reason == "CALENDAR_COVERAGE_UNKNOWN"
    assert replay.decisions[-1].calendar_and_news is ConsultativeDirection.WAIT


def test_replay_reads_observations_and_calendar_coverage_from_the_sqlite_journal(tmp_path):
    store = SQLiteStore(tmp_path / "watch-replay.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    event, headline = _fed_items()
    sources = (
        WatchSource(
            "fed-fomc-calendar", "Fed", "calendar", 3600, lambda _now: WatchResult((event,))
        ),
        WatchSource(
            "fed-rss",
            "Fed",
            "official",
            300,
            lambda now: WatchResult((headline,) if headline.observed_at_utc <= now else ()),
        ),
    )
    clock = [FED_DECISION - MINUTE * 125]
    collector = MarketWatchService(sources, journal, now=lambda: clock[0])
    for offset in (-125, -10, 30):
        clock[0] = FED_DECISION + MINUTE * offset
        collector.collect(discovery_enabled=False, cancelled=lambda: False)
    reopened = MarketWatchService(sources, journal, now=lambda: FED_DECISION + MINUTE * 50)
    history = reopened.prepare_replay_history(
        starts_at_utc=FED_DECISION + MINUTE * PHASES[0],
        ends_at_utc=FED_DECISION + MINUTE * PHASES[-1],
    )
    dataset = _dataset()
    result = run_market_sentiment_replay(
        _config(dataset), dataset, _FixedStrategy(), market=GOLD, sentiment_at=history.score
    )

    assert result.technical_only == ReplayDirectionCounts(4, 1, 1)
    assert result.calendar_guarded == ReplayDirectionCounts(3, 1, 2)
    assert result.calendar_and_news == ReplayDirectionCounts(1, 0, 5)
    _, hold, delayed, confirmed, _, _ = result.decisions
    assert hold.context.next_event.title == event.title
    assert hold.context.hold_until_utc > hold.signal.generated_at_utc
    assert delayed.signal.generated_at_utc > headline.published_at_utc
    assert delayed.news_reason == "NEWS_EVIDENCE_UNKNOWN"
    assert all(proof.item.title != headline.title for proof in delayed.context.evidence)
    assert confirmed.news_reason == "NEWS_CONFIRMS_TECHNICAL"
    assert any(proof.item.title == headline.title for proof in confirmed.context.evidence)


def test_partial_calendar_waits_despite_a_known_upcoming_event():
    dataset = _dataset()
    result = run_market_sentiment_replay(
        _config(dataset),
        dataset,
        _FixedStrategy(),
        market=GOLD,
        sentiment_at=lambda market, as_of: score_market_sentiment(
            market,
            _fed_items(),
            as_of_utc=as_of,
            calendar_covered=False,
        ),
    )
    prior, hold, *_ = result.decisions
    assert prior.context.timing == "upcoming"
    assert prior.calendar_reason == "CALENDAR_COVERAGE_UNKNOWN"
    assert hold.calendar_reason == "CALENDAR_HOLD"


def test_replay_waits_for_receipt_and_fingerprints_the_decision_clock():
    original = _dataset()
    receipts = tuple(
        candle.timestamp_utc + MINUTE + timedelta(seconds=2) for candle in original.candles
    )
    dataset = replace(original, available_at_utc=receipts)
    looked_up = []

    def known_at(market, decision_at):
        looked_up.append(decision_at)
        return _sentiment_at(market, decision_at)

    plan = build_chronological_validation_plan(
        dataset, train_points=1, validation_points=1, test_points=4
    )
    result = run_market_sentiment_replay(
        _config(dataset),
        dataset,
        _FixedStrategy(),
        market=GOLD,
        sentiment_at=known_at,
        validation_plan=plan,
    )

    assert looked_up == list(receipts[2:])
    assert result.test_partition.first_available_at_utc == receipts[2]
    assert result.test_partition.last_available_at_utc == receipts[-1]
    assert result.dataset_sha256 == fingerprint_replay_dataset(dataset).sha256
    assert result.dataset_sha256 != fingerprint_replay_dataset(original).sha256
    row = result.decisions[0]
    assert row.signal.generated_at_utc == receipts[2] - timedelta(seconds=2)
    assert row.decision_at_utc == receipts[2]


def test_received_after_expiry_cannot_create_a_technical_candidate():
    original = _dataset()
    receipts = tuple(candle.timestamp_utc + 3 * MINUTE for candle in original.candles)
    dataset = replace(original, available_at_utc=receipts)
    result = run_market_sentiment_replay(
        _config(dataset),
        dataset,
        _FixedStrategy(),
        market=GOLD,
        sentiment_at=_sentiment_at,
    )

    assert result.technical_only.buy == result.technical_only.sell == 0
    assert result.technical_only.wait == len(receipts)
    assert result.decisions[0].calendar_reason == "TECHNICAL_SIGNAL_EXPIRED"
    assert result.decisions[0].news_reason == "TECHNICAL_SIGNAL_EXPIRED"


def test_replay_receipts_must_cite_each_closed_candle_in_order():
    dataset = _dataset()
    closes = tuple(candle.timestamp_utc + MINUTE for candle in dataset.candles)
    with pytest.raises(ValueError, match="cover every candle"):
        replace(dataset, available_at_utc=closes[:-1])
    with pytest.raises(ValueError, match="cannot predate candle close"):
        replace(dataset, available_at_utc=(closes[0] - MINUTE, *closes[1:]))
    with pytest.raises(ValueError, match="advance chronologically"):
        replace(dataset, available_at_utc=(*closes[:-2], closes[-1], closes[-1]))
