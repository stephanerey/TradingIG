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
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import (
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.positions import PaperExitReason
from trading_ig_assistant.domain.replay import (
    ReplayDataset,
    ReplayExperimentConfig,
    ReplayPricePrecision,
)
from trading_ig_assistant.services.market_sentiment_economics_service import (
    ReplayEconomicsAssumptions,
    ReplayEconomicsStatus,
    ReplayEconomicsVariant,
    simulate_market_sentiment_economics,
)
from trading_ig_assistant.services.market_sentiment_replay_service import (
    run_market_sentiment_replay,
)
from trading_ig_assistant.services.replay_postmortem_service import (
    build_replay_postmortem,
    summarize_replay_context,
    technical_reference_for_filtered_signal,
)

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


class _FirstSignal:
    strategy_id = "fixture"

    def evaluate(self, inputs: IndicatorInput) -> StrategySignal:
        candle = inputs.candles[-1]
        decision_at = candle.timestamp_utc + MINUTE
        return StrategySignal(
            signal_id=f"signal-{len(inputs.candles)}",
            strategy_id=self.strategy_id,
            strategy_version="v1",
            instrument_id=inputs.instrument_id,
            side=SignalSide.BUY if len(inputs.candles) == 1 else SignalSide.FLAT,
            generated_at_utc=decision_at,
            valid_until_utc=decision_at + 9 * MINUTE,
            data_state=DataState.READY,
            reason_codes=(),
            features=(("local-test-feature", Decimal("3")),),
            provenance=(),
            entry_zone=(Decimal("98"), Decimal("102")),
            invalidation=Decimal("96"),
            target=Decimal("106"),
        )


def _make_replay(*, opening_veto: bool = True, offsets: tuple[int, ...] = (0, 1, 2, 3)):
    dataset = ReplayDataset(
        dataset_id="SYNTHETIC",
        dataset_version="v1",
        instrument_id="TEST-FRANCE",
        timeframe="60s",
        source="SYNTHETIC",
        price_basis="mid",
        resolution_seconds=60,
        candles=tuple(
            AnalysisCandle(
                START + minute * MINUTE,
                Decimal("100"),
                Decimal("108") if minute == 2 else Decimal("100"),
                Decimal("94") if minute == 2 else Decimal("100"),
                Decimal("100"),
                None,
                True,
            )
            for minute in offsets
        ),
        available_at_utc=tuple(START + (minute + 1) * MINUTE for minute in offsets),
    )
    article = WatchItem(
        "published-fixture",
        "Production rose",
        "Public fixture",
        "https://example.test/press",
        ContextCategory.GROWTH,
        START - MINUTE,
        published_at_utc=START - 2 * MINUTE,
        markets=(MARKET,),
    )

    def context(market, at):
        hold = opening_veto and at == START + 2 * MINUTE
        return MarketSentiment(
            market=market,
            as_of_utc=at,
            horizon=SentimentHorizon.INTRADAY,
            score=15,
            bias=DirectionalBias.BULLISH,
            confidence="medium",
            impact="low",
            event_risk=EventRisk.HIGH if hold else EventRisk.LOW,
            timing="hold" if hold else "clear",
            hold_until_utc=at + MINUTE if hold else None,
            next_event=None,
            contradictory=False,
            evidence=(SentimentEvidence(article, 15, "reported_growth", START + 9 * MINUTE),),
            calendar_covered=True,
        )

    strategy = _FirstSignal()
    advisory = run_market_sentiment_replay(
        ReplayExperimentConfig(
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
        ),
        dataset,
        strategy,
        market=MARKET,
        sentiment_at=context,
    )
    economics = simulate_market_sentiment_economics(advisory, dataset, COSTS, sentiment_at=context)
    return advisory, economics, dataset


def test_replay_postmortem_links_actual_trades_and_replays_opening_veto():
    report = build_replay_postmortem(*_make_replay())

    assert report.coverage.calendar_covered_decisions == 4
    assert report.coverage.calendar_hold_decisions == 1
    assert report.coverage.news_directional_decisions == 4
    assert report.coverage.timed_publications == 1
    assert report.coverage.maximum_publication_delay == MINUTE
    assert report.coverage.price_gap_count == 0
    assert report.price_basis == "mid"
    assert report.assumptions == COSTS

    candidate, *flat = report.rows
    assert candidate.changed
    assert candidate.context.evidence[0].item.item_id == "published-fixture"
    assert candidate.features == (("local-test-feature", Decimal("3")),)
    assert not any(row.changed for row in flat)
    technical, calendar, news = candidate.outcomes
    assert technical.variant is ReplayEconomicsVariant.TECHNICAL_ONLY
    assert technical.status is ReplayEconomicsStatus.EXECUTED
    assert technical.trade is not None
    assert technical.trade.position_id
    assert technical.trade.opened_at_utc == START + 2 * MINUTE
    assert technical.trade.closed_at_utc == START + 3 * MINUTE
    assert technical.trade.entry_delay == MINUTE
    assert technical.trade.opening_fee == technical.trade.closing_fee == Decimal("0.2")
    assert technical.trade.net_pnl == Decimal("-10.2")
    assert technical.trade.exit_reason is PaperExitReason.STOP
    assert technical.trade.uncertainty_codes == ("INTRABAR_STOP_FIRST",)
    for guarded in (calendar, news):
        assert guarded.status is ReplayEconomicsStatus.NOT_FILLED
        assert guarded.reason_codes == ("OPEN_CALENDAR_HOLD",)
        assert guarded.attempted_open_at_utc == START + 2 * MINUTE
        assert guarded.opening_context is not None
        assert guarded.opening_context.timing == "hold"
        assert guarded.trade is None
    assert dict(report.variants[1].reason_counts)["OPEN_CALENDAR_HOLD"] == 1


def test_position_identifiers_alone_do_not_mark_a_variant_difference():
    report = build_replay_postmortem(*_make_replay(opening_veto=False))

    assert not report.rows[0].changed
    assert all(outcome.trade is not None for outcome in report.rows[0].outcomes)


def test_context_summary_and_filtered_reference_preserve_same_signal_and_price_uncertainty():
    report = build_replay_postmortem(*_make_replay())
    bullish, event_hold = summarize_replay_context(report, ReplayEconomicsVariant.TECHNICAL_ONLY)
    assert (bullish.context, bullish.decisions, bullish.closed) == ("bullish", 3, 1)
    assert bullish.net_pnl == Decimal("-10.2")
    assert (event_hold.context, event_hold.decisions, event_hold.net_pnl) == ("event_hold", 1, None)

    candidate, *_ = report.rows
    technical, calendar, news = candidate.outcomes
    assert technical.trade is not None
    assert technical_reference_for_filtered_signal(candidate, calendar) == ("not_measurable", None)
    assert technical_reference_for_filtered_signal(candidate, technical) == (None, None)
    measurable = replace(technical.trade, uncertainty_codes=())
    exact = replace(candidate, outcomes=(replace(technical, trade=measurable), calendar, news))
    assert technical_reference_for_filtered_signal(exact, calendar) == (
        "technical_comparison", measurable,
    )
    assert calendar.trade is None


def test_reports_gap_without_inventing_a_trade_or_publication_in_it():
    report = build_replay_postmortem(*_make_replay(offsets=(0, 1, 4)))

    assert report.coverage.price_gap_count == 1
    assert report.coverage.missing_price_intervals == 2
    for outcome in report.rows[0].outcomes:
        assert outcome.reason_codes == ("UNOBSERVED_ENTRY_GAP",)
        assert outcome.trade is None
        assert outcome.attempted_open_at_utc is None


def test_projection_rejects_mismatched_fingerprint_and_missing_outcome():
    advisory, economics, dataset = _make_replay()
    with pytest.raises(ValueError, match="matching price and replay provenance"):
        build_replay_postmortem(advisory, replace(economics, dataset_sha256="wrong"), dataset)

    technical, *guarded = economics.variants
    incomplete = replace(technical, decisions=technical.decisions[:-1])
    with pytest.raises(ValueError, match="one outcome per signal per variant"):
        build_replay_postmortem(
            advisory,
            replace(economics, variants=(incomplete, *guarded)),
            dataset,
        )


def test_even_position_with_valid_metrics_requires_matching_intent_identity():
    advisory, economics, dataset = _make_replay()
    technical, *guarded = economics.variants
    (trade,) = technical.trades
    forged = replace(trade, position=replace(trade.position, intent_id="replay:other-signal"))
    with pytest.raises(ValueError, match="trade does not match"):
        build_replay_postmortem(
            advisory,
            replace(economics, variants=(replace(technical, trades=(forged,)), *guarded)),
            dataset,
        )


def test_projection_rejects_trades_from_another_replay_variant():
    advisory, economics, dataset = _make_replay(opening_veto=False)
    technical, calendar, news = economics.variants
    wrong_fills = replace(technical, trades=calendar.trades, decisions=calendar.decisions)

    with pytest.raises(ValueError, match="trade does not match"):
        build_replay_postmortem(
            advisory,
            replace(economics, variants=(wrong_fills, calendar, news)),
            dataset,
        )


def test_rejects_future_evidence_on_an_opening_attempt_and_early_decision_receipt():
    advisory, economics, dataset = _make_replay()
    technical, calendar, news = economics.variants
    open_review = calendar.decisions[0].opening_context
    assert open_review is not None
    original = open_review.evidence[0]
    future = replace(original, item=replace(original.item, observed_at_utc=START + 3 * MINUTE))
    forged = replace(open_review, evidence=(future,))
    bad_outcome = replace(calendar.decisions[0], opening_context=forged)
    with pytest.raises(ValueError, match="future evidence"):
        build_replay_postmortem(
            advisory,
            replace(
                economics,
                variants=(
                    technical,
                    replace(calendar, decisions=(bad_outcome, *calendar.decisions[1:])),
                    news,
                ),
            ),
            dataset,
        )

    source = advisory.decisions[0]
    early = replace(source, context=replace(source.context, as_of_utc=START))
    with pytest.raises(ValueError, match="outcome does not match"):
        build_replay_postmortem(
            replace(advisory, decisions=(early, *advisory.decisions[1:])),
            economics,
            dataset,
        )
