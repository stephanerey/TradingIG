from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import SENTIMENT_POLICY_VERSION, SentimentHorizon
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

NOW = datetime(2026, 12, 8, 18, tzinfo=UTC)
OIL = CanonicalUnderlyingId.US_CRUDE
GOLD = CanonicalUnderlyingId.SPOT_GOLD
TECH = CanonicalUnderlyingId.US_TECH_100
FRANCE = CanonicalUnderlyingId.FRANCE_40


def _oil(
    identity="crude",
    *,
    title="U.S. crude oil production halted",
    observed=NOW,
    published=NOW,
    url=None,
    verification="official",
):
    return WatchItem(
        identity,
        title,
        "US EIA",
        url or f"https://www.eia.gov/todayinenergy/detail.php?id={identity}",
        ContextCategory.ENERGY,
        observed,
        published_at_utc=published,
        verification=verification,
        markets=(OIL,),
    )


def _fed(scheduled, *, name="FOMC Meeting"):
    return WatchItem(
        name,
        name,
        "Federal Reserve — FOMC",
        "https://www.federalreserve.gov/newsevents/2026-december.htm",
        ContextCategory.CENTRAL_BANK,
        NOW - timedelta(days=1),
        scheduled_at_utc=scheduled,
        markets=(TECH, GOLD),
        tags=("us", "fomc", "calendar"),
    )


def _score(market, *items, at=NOW, **options):
    return score_market_sentiment(market, items, as_of_utc=at, **options)


def test_sentiment_weights_a_qualified_oil_claim_by_publication_age_and_duration():
    item = _oil(published=NOW - timedelta(hours=3))
    intraday = _score(OIL, item)
    day = _score(OIL, item, horizon=SentimentHorizon.DAY)
    assert intraday.policy_version == SENTIMENT_POLICY_VERSION
    assert intraday.bias is DirectionalBias.BULLISH
    assert intraday.score == 25
    assert intraday.impact == "medium"
    assert intraday.confidence == "medium"
    assert day.score == 44
    assert day.impact == "high"
    (evidence,) = intraday.evidence
    assert evidence.item is item
    assert evidence.contribution == intraday.score
    assert evidence.reason_code == "oil_supply_drop"
    assert evidence.valid_until_utc == NOW + timedelta(hours=3)
    assert _score(TECH, item).score is None


def test_sentiment_sees_neither_future_receipt_nor_expired_publication():
    early = _oil("early", observed=NOW - timedelta(minutes=10), published=NOW - timedelta(hours=6))
    delayed = _oil(
        "late", observed=NOW + timedelta(minutes=5), published=NOW - timedelta(minutes=10)
    )
    empty = _score(OIL, early, delayed)
    assert empty.score is None
    assert empty.bias is DirectionalBias.UNKNOWN
    assert empty.confidence == "unknown"
    assert empty.evidence == ()
    assert _score(OIL, early, delayed, at=delayed.observed_at_utc).score == 48


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        (_oil(verification="original_link"), "unverified_source"),
        (_oil(published=None), "unknown_publication_time"),
        (_oil(url="https://news.example.org/supply"), "unsupported_claim"),
        (_oil(url="https://www.eia.gov:2301/todayinenergy/abc"), "unsupported_claim"),
        (_oil(title="U.S. crude oil production may halt"), "unsupported_claim"),
        (_oil(title="U.S. crude oil production halted?"), "unsupported_claim"),
        (_oil(title="Oil supply increased less than expected"), "unsupported_claim"),
        (_oil(title="U.S. crude oil production was not halted"), "unsupported_claim"),
    ],
)
def test_attribution_time_and_explicit_wording_are_required_for_direction(item, reason):
    result = _score(OIL, item)
    assert result.score is None
    assert result.evidence[0].reason_code == reason
    assert result.evidence[0].contribution is None


def test_sentiment_deduplicates_news_and_keeps_both_sides_of_a_contradiction():
    drop = _oil("one")
    alias = replace(drop, item_id="two", source_url=drop.source_url + "&utm_campaign=republication")
    rewrite = _oil("three", title="U.S. crude oil supply fell")
    resumed = _oil("four", title="U.S. crude oil production resumed")
    report = _score(OIL, drop, alias, rewrite, resumed)
    assert report.score == 0
    assert report.bias is DirectionalBias.NEUTRAL
    assert report.contradictory
    assert report.confidence == "low"
    assert sorted(row.contribution for row in report.evidence if row.contribution) == [-50, 50]
    assert [row.reason_code for row in report.evidence].count("duplicate_evidence") == 2


def test_an_unqualified_origin_cannot_hide_a_qualified_copy_of_a_title():
    official = _oil(
        "eia", observed=NOW - timedelta(minutes=1), published=NOW - timedelta(minutes=1)
    )
    other_origin = _oil("other", url="https://news.example.org/article")
    report = _score(OIL, official, other_origin)
    assert report.bias is DirectionalBias.BULLISH
    assert [row.reason_code for row in report.evidence] == ["oil_supply_drop", "unsupported_claim"]


def test_sentiment_keeps_latest_observed_revision_of_same_publication():
    old = _oil(observed=NOW - timedelta(minutes=1), published=NOW - timedelta(minutes=2))
    revised = replace(old, title="Oil production resumed", observed_at_utc=NOW, item_id="revised")
    report = _score(OIL, old, revised)
    assert report.bias is DirectionalBias.BEARISH
    assert [row.contribution for row in report.evidence] == [-50, None]


@pytest.mark.parametrize(
    ("verb", "score", "reason", "bias"),
    [
        ("lowers", 35, "fed_rate_cut", DirectionalBias.BULLISH),
        ("raises", -35, "fed_rate_hike", DirectionalBias.BEARISH),
    ],
)
def test_official_confirmed_fed_target_range_change_is_an_uncalibrated_gold_hypothesis(
    verb, score, reason, bias
):
    rate = WatchItem(
        "rate-change",
        f"Federal Reserve {verb} the target range for the federal funds rate",
        "Federal Reserve Board",
        "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261208a.htm",
        ContextCategory.CENTRAL_BANK,
        NOW,
        published_at_utc=NOW,
        markets=(TECH, GOLD),
    )
    assert _score(TECH, rate).score is None
    result = _score(GOLD, rate)
    assert result.score == score
    assert result.bias is bias
    assert result.evidence[0].reason_code == reason


def test_fed_hold_is_bounded_and_keeps_news_and_event_risk_independent():
    meeting = _fed(NOW + timedelta(minutes=30))
    conference = _fed(NOW + timedelta(hours=1), name="FOMC Press Conference")
    assert _score(TECH, meeting, conference, at=NOW - timedelta(seconds=1)).timing == "upcoming"
    at_open = _score(TECH, meeting, conference)
    assert at_open.score is None
    assert at_open.timing == "hold"
    assert at_open.event_risk is EventRisk.HIGH
    assert at_open.hold_until_utc == NOW + timedelta(minutes=45)
    at_overlap = _score(TECH, meeting, conference, at=NOW + timedelta(minutes=30))
    assert at_overlap.next_event is meeting
    assert at_overlap.hold_until_utc == NOW + timedelta(minutes=75)
    at_end = _score(
        TECH, meeting, conference, at=NOW + timedelta(minutes=75), calendar_covered=True
    )
    assert at_end.timing == "clear"
    assert at_end.calendar_covered
    assert at_end.hold_until_utc is None
    assert at_end.event_risk is EventRisk.LOW
    assert _score(FRANCE, meeting, conference).event_risk is EventRisk.UNKNOWN


def test_a_same_title_fomc_copy_without_qualified_origin_cannot_delay_a_decision():
    meeting = _fed(NOW + timedelta(minutes=1))
    suspicious = replace(meeting, source_url="https://news.example.com/calendar")
    no_tags = replace(meeting, tags=("us",))
    future = replace(meeting, observed_at_utc=NOW + timedelta(seconds=1))
    wrong_port = replace(meeting, source_url="https://www.federalreserve.gov:8888/newsevents/test")
    for item in (suspicious, no_tags, future, wrong_port):
        report = _score(TECH, item)
        assert report.timing == "unknown"
        assert not report.calendar_covered
        assert report.hold_until_utc is None


def test_date_only_eurostat_never_invents_a_hold_window():
    publication = WatchItem(
        "hicp",
        "Inflation (HICP)",
        "Eurostat",
        "https://ec.europa.eu/eurostat/web/main/news/release-calendar",
        ContextCategory.INFLATION,
        NOW,
        markets=(FRANCE,),
        scheduled_date=date(2026, 12, 8),
    )
    report = _score(FRANCE, publication, calendar_covered=True)
    assert report.timing == "date_only"
    assert report.next_event is publication
    assert report.event_risk is EventRisk.UNKNOWN
    assert report.score is None
    assert report.hold_until_utc is None
    assert _score(FRANCE, publication, at=NOW + timedelta(hours=6)).timing == "unknown"
