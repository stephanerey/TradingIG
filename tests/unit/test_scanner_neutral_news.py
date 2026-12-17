from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from trading_ig_assistant.app.projections.scanner_assisted_news import (
    demo_news_by_market,
    qualify_demo_neutral_news,
    select_demo_pilot_news,
)
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_news_analysis import MarketNewsAssessment
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

NOW = datetime(2026, 12, 14, 16, tzinfo=UTC)
MARKET = CanonicalUnderlyingId.FRANCE_40


def _coverage(*, at: datetime = NOW) -> tuple[WatchSourceState, ...]:
    return (
        WatchSourceState(
            "insee-conjoncture-rss", "Insee", "official", 180, "available",
            at, at, observed_items=35, useful_items=1, useful_markets=(MARKET,),
        ),
        WatchSourceState(
            "eurostat-euro-indicators-atom", "Eurostat", "official", 180, "available",
            at, at, observed_items=10, useful_items=2, useful_markets=(MARKET,),
        ),
        WatchSourceState("ecb-press-rss", "BCE", "official", 180, "unavailable"),
    )


def _article(published: datetime | None) -> WatchItem:
    return WatchItem(
        "fr-production", "La production manufacturière recule", "Insee",
        "https://www.insee.fr/fr/statistiques/1", ContextCategory.GROWTH, NOW,
        published_at_utc=published, markets=(MARKET,),
    )


def _snapshot(*events: WatchItem, at: datetime = NOW) -> MarketWatchSnapshot:
    sentiment = score_market_sentiment(MARKET, events, as_of_utc=at, calendar_covered=True)
    return MarketWatchSnapshot(
        True, False, False, events, _coverage(at=at), sentiments=(sentiment,),
    )


def test_fresh_feeds_without_relevant_intraday_news_yield_stable_neutral_proof():
    old_article = _article(NOW - timedelta(hours=8))
    first = _snapshot(old_article)
    original_sentiment = first.sentiments[0]
    result = qualify_demo_neutral_news(first, now=NOW)
    assert result is not None
    assert result.sentiment.score == 0
    assert result.sentiment.bias is DirectionalBias.NEUTRAL
    assert result.sentiment.event_risk is EventRisk.LOW
    assert result.sentiment.calendar_covered
    assert result.neutral_sources == ("eurostat-euro-indicators-atom", "insee-conjoncture-rss")
    assert result.model is None
    assert original_sentiment.score is None and original_sentiment.bias is DirectionalBias.UNKNOWN

    later = NOW + timedelta(seconds=10)
    after_poll = qualify_demo_neutral_news(_snapshot(old_article, at=later), now=later)
    assert after_poll is not None and after_poll.proof == result.proof
    assert after_poll.sentiment.as_of_utc == later


@pytest.mark.parametrize("published", (None, NOW - timedelta(seconds=30)))
def test_pending_attributed_article_prevents_assuming_neutrality(published):
    article = _article(published)
    assert qualify_demo_neutral_news(_snapshot(article), now=NOW) is None
    assert qualify_demo_neutral_news(replace(_snapshot(), events=(article,)), now=NOW) is None


@pytest.mark.parametrize(
    "changes",
    (
        {"status": "partial"},
        {"last_attempt_at_utc": NOW - timedelta(minutes=7),
         "last_success_at_utc": NOW - timedelta(minutes=7)},
        {"source_id": "gdelt"},
        {"kind": "discovery"},
        {"observed_items": 0},
        {"observed_items": None},
    ),
)
def test_missing_or_unproven_market_coverage_cannot_qualify_neutrality(changes):
    snapshot = _snapshot()
    changed = replace(snapshot.sources[0], **changes)
    assert qualify_demo_neutral_news(
        replace(snapshot, sources=(changed, *snapshot.sources[1:])), now=NOW,
    ) is None


def test_nonempty_quiet_official_feed_maintains_market_coverage():
    snapshot = _snapshot()
    quiet = replace(snapshot.sources[1], useful_items=0, useful_markets=())
    result = qualify_demo_neutral_news(
        replace(snapshot, sources=(snapshot.sources[0], quiet, snapshot.sources[2])), now=NOW,
    )
    assert result is not None and result.sentiment.bias is DirectionalBias.NEUTRAL


@pytest.mark.parametrize(
    "changes",
    (
        {"calendar_covered": False},
        {"event_risk": EventRisk.HIGH, "timing": "hold"},
        {"event_risk": EventRisk.UNKNOWN, "timing": "date_only"},
        {"contradictory": True},
        {"score": -10, "bias": DirectionalBias.BEARISH},
        {"as_of_utc": NOW - timedelta(seconds=30)},
        {"horizon": SentimentHorizon.DAY},
    ),
)
def test_calendar_and_other_attested_policies_still_prevent_a_neutral_proof(changes):
    snapshot = _snapshot()
    assessment = replace(snapshot.sentiments[0], **changes)
    assert qualify_demo_neutral_news(replace(snapshot, sentiments=(assessment,)), now=NOW) is None
    assert qualify_demo_neutral_news(replace(snapshot, running=False), now=NOW) is None


@pytest.mark.parametrize(
    ("contradictory", "score", "bias"),
    ((True, None, DirectionalBias.UNKNOWN), (False, 15, DirectionalBias.BULLISH)),
)
def test_fresh_ai_disagreement_blocks_the_neutral_route_even_without_enough_sources(
    contradictory, score, bias,
):
    snapshot = _snapshot()
    note = MarketNewsAssessment(
        MARKET, SentimentHorizon.INTRADAY, score, bias, "low", "low", (), contradictory,
        NOW - timedelta(seconds=2), NOW - timedelta(seconds=1), NOW + timedelta(minutes=5),
        "test-model",
    )
    assert qualify_demo_neutral_news(snapshot, now=NOW) is not None
    assert select_demo_pilot_news(note, snapshot.sentiments, snapshot, now=NOW) is None

    expired = replace(note, expires_at_utc=NOW)
    assert select_demo_pilot_news(expired, snapshot.sentiments, snapshot, now=NOW) is not None


def test_demo_neutral_sources_and_unresolved_ai_are_scoped_to_the_market():
    tech = CanonicalUnderlyingId.US_TECH_100
    gold = CanonicalUnderlyingId.SPOT_GOLD
    snapshot = _snapshot()
    unrelated = WatchItem(
        "company-noise", "Report on an individual car test", "News aggregator",
        "https://example.com/industry", ContextCategory.OTHER, NOW,
        markets=(tech,), verification="unconfirmed",
    )
    sentiments = (*snapshot.sentiments, *(
        score_market_sentiment(market, (unrelated,), as_of_utc=NOW, calendar_covered=True)
        for market in (tech, gold)
    ))
    assert sentiments[-2].evidence[0].reason_code == "unverified_source"
    assert sentiments[-2].evidence[0].contribution is None
    sources = (*snapshot.sources, *(
        WatchSourceState(source, source, "official", 180, "available", NOW, NOW, observed_items=2)
        for source in ("census-economic-indicators-rss", "federal-reserve-monetary-rss")
    ))
    snapshot = replace(snapshot, events=(unrelated,), sentiments=sentiments, sources=sources)
    notes = demo_news_by_market(snapshot, {}, now=NOW)
    assert set(notes) == {MARKET, tech, gold}
    assert len({note.proof for note in notes.values()}) == 3
    assert notes[tech].sentiment.score == 0
    assert notes[tech].neutral_sources == (
        "census-economic-indicators-rss", "federal-reserve-monetary-rss",
    )

    warning = MarketNewsAssessment(
        gold, SentimentHorizon.INTRADAY, -20, DirectionalBias.BEARISH, "low", "low", (), False,
        NOW - timedelta(seconds=2), NOW - timedelta(seconds=1), NOW + timedelta(minutes=5),
        "test-model",
    )
    assert set(demo_news_by_market(snapshot, {gold: warning}, now=NOW)) == {MARKET, tech}
    without_fed = replace(snapshot, sources=sources[:-1])
    assert set(demo_news_by_market(without_fed, {}, now=NOW)) == {MARKET}
