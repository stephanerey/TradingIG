from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
from trading_ig_assistant.app.projections.scanner_projection import empty_scanner_projection
from trading_ig_assistant.app.projections.trading_market_brief import project_trading_market_brief
from trading_ig_assistant.domain.analysis import DataState, SignalSide
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import (
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

_NOW = datetime(2026, 12, 12, 10, tzinfo=UTC)
_FRANCE = CanonicalUnderlyingId.FRANCE_40
_GERMANY = CanonicalUnderlyingId.GERMANY_40
_GOLD = CanonicalUnderlyingId.SPOT_GOLD


def _sentiment(market, score):
    item = WatchItem(
        "official-news", "Publication", "Public statistics",
        "https://example.test/news", ContextCategory.GROWTH, _NOW - timedelta(minutes=5),
        published_at_utc=_NOW - timedelta(minutes=10), markets=(market,),
    )
    event = replace(
        item,
        item_id="calendar",
        published_at_utc=None,
        scheduled_at_utc=_NOW + timedelta(minutes=30),
    )
    return MarketSentiment(
        market=market,
        as_of_utc=_NOW,
        horizon=SentimentHorizon.INTRADAY,
        score=score,
        bias=DirectionalBias.BULLISH if score > 0 else DirectionalBias.BEARISH,
        confidence="medium",
        impact="medium",
        event_risk=EventRisk.LOW,
        timing="observe",
        hold_until_utc=None,
        next_event=event,
        contradictory=False,
        evidence=(SentimentEvidence(item, score, "observed", _NOW + timedelta(minutes=20)),),
    )


def test_market_brief_preserves_followed_order_and_excludes_gold_from_equity_bias():
    sources = (
        WatchSourceState(
            "news", "Public", "official", 180, "available",
            last_success_at_utc=_NOW - timedelta(minutes=1),
        ),
        WatchSourceState(
            "calendar", "Calendar", "calendar", 180, "available",
            last_success_at_utc=_NOW - timedelta(minutes=8),
        ),
        WatchSourceState("private", "Paid", "tavily", 180, "available", last_success_at_utc=_NOW),
    )
    snapshot = MarketWatchSnapshot(
        True, False, True, (), sources,
        sentiments=(_sentiment(_FRANCE, 20), _sentiment(_GERMANY, -8), _sentiment(_GOLD, 75)),
    )
    brief = project_trading_market_brief(
        snapshot, None, now_utc=_NOW, followed_markets=(_GOLD, _FRANCE, _FRANCE)
    )
    assert brief.global_basis == "news"
    assert (brief.global_bias, brief.global_score, brief.scored_indices, brief.total_indices) == (
        "mixed", 6, 2, 3,
    )
    assert (brief.available_sources, brief.total_sources) == (1, 2)
    assert brief.next_event is not None
    gold, france = brief.rows
    assert (gold.market, gold.news_score, gold.technical_score) == (_GOLD, 75, None)
    assert france.sources == ("Public statistics",)


def test_market_brief_marks_sparse_and_expired_evidence_unknown():
    snapshot = MarketWatchSnapshot(
        True, False, False, (), (), sentiments=(_sentiment(_FRANCE, 20),)
    )
    first = project_trading_market_brief(
        snapshot, None, now_utc=_NOW, followed_markets=(_FRANCE,)
    )
    assert first.global_score is None and first.scored_indices == 1
    expired = project_trading_market_brief(
        snapshot, None, now_utc=_NOW + timedelta(minutes=31), followed_markets=(_FRANCE,)
    )
    assert expired.global_bias == "unknown"
    assert expired.next_event is None
    assert expired.rows[0].news_score is None


def test_fresh_m1_signals_supply_a_labelled_equity_breadth_when_news_is_sparse():
    initial = empty_scanner_projection(1, _NOW)

    def qualify(row):
        if row.underlying_id not in {_FRANCE, _GERMANY}:
            return row
        side = SignalSide.BUY if row.underlying_id == _FRANCE else SignalSide.SELL
        signal = ScannerSignalVM(
            "fixture-signal", row.reference_epic, "fixture-strategy", side, DataState.READY,
            None, None, None, None, None, None, (), (), (),
            _NOW - timedelta(minutes=1), _NOW + timedelta(minutes=2),
        )
        return replace(
            row,
            technical_score=Decimal("70") if side is SignalSide.BUY else Decimal("50"),
            evaluated_at_utc=_NOW,
            strategy_signals=(signal,),
            selected_signal_id=signal.signal_id,
        )

    scanner = replace(
        initial, availability=Availability.READY, rows=tuple(map(qualify, initial.rows))
    )
    brief = project_trading_market_brief(None, scanner, now_utc=_NOW, followed_markets=(_FRANCE,))
    assert (brief.global_basis, brief.global_bias, brief.global_score) == ("technical", "mixed", 10)
    assert brief.rows[0].technical_score == 70
    expired = project_trading_market_brief(None, scanner, now_utc=_NOW + timedelta(minutes=2))
    assert expired.global_basis == "unknown"
