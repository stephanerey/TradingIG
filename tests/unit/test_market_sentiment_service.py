from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.app.projections.scanner_context import scanner_watch_evidence
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import SENTIMENT_POLICY_VERSION, SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    EUROSTAT_CALENDAR_REFERENCE,
    EUROSTAT_STANDARD_TIME_TAG,
    QuarterlyGdpRelease,
    WatchItem,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.market_sentiment_replay_service import (
    evaluate_market_sentiment_guards,
)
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


def test_scanner_watch_requires_current_signed_intraday_evidence() -> None:
    assessment = _score(OIL, _oil())
    evidence = scanner_watch_evidence(assessment, NOW)
    assert evidence is not None
    assert evidence.news_score == 50
    assert evidence.event_risk is EventRisk.UNKNOWN
    assert "market_watch_proof:crude" in evidence.news_provenance
    assert scanner_watch_evidence(assessment, NOW - timedelta(seconds=1)) is None
    assert scanner_watch_evidence(assessment, NOW + timedelta(seconds=30)) is None
    assert scanner_watch_evidence(_score(OIL, _oil(), horizon=SentimentHorizon.DAY), NOW) is None
    resumed = _oil("resumed", title="U.S. crude oil production resumed")
    assert scanner_watch_evidence(_score(OIL, _oil(), resumed), NOW) is None
    assert scanner_watch_evidence(_score(OIL, _oil(verification="original_link")), NOW) is None


def test_scanner_watch_requires_covered_clear_calendar_or_an_official_timed_hold() -> None:
    clear = _score(TECH, calendar_covered=True)
    evidence = scanner_watch_evidence(clear, NOW)
    assert evidence is not None and evidence.event_risk is EventRisk.LOW
    assert evidence.news_score is None
    assert scanner_watch_evidence(replace(clear, calendar_covered=False), NOW) is None

    scheduled = _fed(NOW + timedelta(hours=1))
    incomplete = _score(TECH, scheduled)
    assert incomplete.event_risk is EventRisk.MEDIUM
    assert scanner_watch_evidence(incomplete, NOW) is None
    covered = scanner_watch_evidence(_score(TECH, scheduled, calendar_covered=True), NOW)
    assert covered is not None and covered.event_risk is EventRisk.MEDIUM

    date_only = WatchItem(
        "hicp", "Inflation (HICP)", "Eurostat",
        "https://ec.europa.eu/eurostat/web/main/news/release-calendar",
        ContextCategory.INFLATION, NOW, markets=(FRANCE,), scheduled_date=NOW.date(),
    )
    assert scanner_watch_evidence(_score(FRANCE, date_only, calendar_covered=True), NOW) is None

    hold = _score(TECH, _fed(NOW + timedelta(minutes=10)))
    held = scanner_watch_evidence(hold, NOW)
    assert held is not None and held.event_risk is EventRisk.HIGH
    assert hold.next_event is not None
    unverified = replace(hold, next_event=replace(hold.next_event, verification="original_link"))
    assert scanner_watch_evidence(unverified, NOW) is None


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
    ("action", "points", "reason"),
    [
        ("raise", -35, "fed_rate_hike"),
        ("lower", 35, "fed_rate_cut"),
        ("maintain", None, "fed_rate_hold"),
    ],
)
def test_verified_federal_reserve_decision_drives_gold_only_after_receipt(action, points, reason):
    item = WatchItem(
        "fed-primary", "Federal Reserve issues FOMC statement", "Federal Reserve",
        "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261208a.htm",
        ContextCategory.CENTRAL_BANK, NOW, published_at_utc=NOW,
        tags=(f"fed-rate-action:{action}",), markets=(GOLD, TECH),
    )
    assert _score(GOLD, item, at=NOW - timedelta(seconds=1)).evidence == ()
    current = _score(GOLD, item)
    assert current.score == points
    assert current.evidence[0].reason_code == reason
    assert _score(TECH, item).score is None
    assert _score(GOLD, replace(item, verification="original_link")).score is None
    assert _score(GOLD, replace(item, tags=())).score is None
    upgraded = replace(item, evidence_received_at_utc=NOW + timedelta(seconds=5))
    assert _score(GOLD, upgraded).evidence == ()
    assert _score(GOLD, item, at=NOW + timedelta(hours=6)).score is None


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


def test_distant_date_only_keeps_the_agenda_without_qualifying_missing_news():
    publication = WatchItem(
        "hicp", "Inflation (HICP)", "Eurostat",
        "https://ec.europa.eu/eurostat/web/main/news/release-calendar",
        ContextCategory.INFLATION, NOW, markets=(FRANCE,), scheduled_date=date(2026, 12, 10),
    )
    # Midnight on 10 December in Luxembourg is 23:00 UTC on 9 December.
    boundary = datetime(2026, 12, 9, 17, tzinfo=UTC)
    before = boundary - timedelta(seconds=1)
    assessment = _score(FRANCE, publication, at=before, calendar_covered=True)
    assert assessment.timing == "distant"
    assert assessment.next_event is publication
    evidence = scanner_watch_evidence(assessment, before)
    assert evidence is not None and evidence.event_risk is EventRisk.LOW
    assert evidence.news_score is None
    assert scanner_watch_evidence(assessment, boundary) is None
    assert _score(FRANCE, publication, at=boundary, calendar_covered=True).timing == "date_only"
    assert _score(FRANCE, publication, at=before).event_risk is EventRisk.UNKNOWN
    assert _score(
        FRANCE, publication, at=before, calendar_covered=True, horizon=SentimentHorizon.DAY,
    ).event_risk is EventRisk.UNKNOWN


def test_documented_eurostat_release_guards_the_minutes_surrounding_the_announcement():
    release_at = datetime(2026, 12, 15, 10, tzinfo=UTC)
    publication = WatchItem(
        "production", "Industrial production", "Eurostat", EUROSTAT_CALENDAR_REFERENCE,
        ContextCategory.GROWTH, release_at - timedelta(days=1),
        scheduled_at_utc=release_at, markets=(FRANCE,), tags=(EUROSTAT_STANDARD_TIME_TAG,),
    )

    def report(now, item=publication):
        return _score(FRANCE, item, at=now, calendar_covered=True)

    morning = datetime(2026, 12, 15, 7, 27, tzinfo=UTC)
    distant = report(release_at - timedelta(hours=7))
    assert (distant.event_risk, distant.timing) == (EventRisk.LOW, "distant")
    known = report(morning)
    assert (known.event_risk, known.timing) == (EventRisk.MEDIUM, "upcoming")

    before = release_at - timedelta(minutes=30, seconds=1)
    at_start = before + timedelta(seconds=1)
    assert scanner_watch_evidence(report(before), at_start) is None
    held = report(at_start)
    assert (held.event_risk, held.timing) == (EventRisk.HIGH, "hold")
    assert held.hold_until_utc == release_at + timedelta(minutes=15)
    just_before_end = release_at + timedelta(minutes=14, seconds=59)
    assert report(just_before_end).timing == "hold"
    end = just_before_end + timedelta(seconds=1)
    assert scanner_watch_evidence(report(just_before_end), end) is None
    assert (report(end).event_risk, report(end).timing) == (EventRisk.LOW, "clear")
    neutral_after_release = replace(report(end), score=0, bias=DirectionalBias.NEUTRAL)
    assert neutral_after_release.last_hold_end_utc == end
    stale = evaluate_market_sentiment_guards(
        ConsultativeDirection.BUY, neutral_after_release, signal_at_utc=just_before_end,
    )
    fresh = evaluate_market_sentiment_guards(
        ConsultativeDirection.BUY, neutral_after_release, signal_at_utc=end,
    )
    assert stale[2:] == (ConsultativeDirection.WAIT, "AWAIT_FRESH_SIGNAL")
    assert fresh[2:] == (ConsultativeDirection.BUY, "NEWS_NEUTRAL")

    for unqualified in (
        replace(publication, tags=()),
        replace(publication, title="Surprise release"),
        replace(publication, scheduled_at_utc=release_at + timedelta(minutes=1)),
    ):
        assert report(release_at, unqualified).event_risk is EventRisk.UNKNOWN

    informational = tuple(
        replace(
            publication, item_id=f"agenda-{i}", title=title, tags=(),
            scheduled_date=release_at.date(), scheduled_at_utc=None,
        ) for i, title in enumerate(("Job vacancy", "Labour cost index"))
    )
    upcoming = _score(FRANCE, publication, *informational, at=morning, calendar_covered=True)
    assert (upcoming.event_risk, upcoming.timing) == (EventRisk.MEDIUM, "upcoming")
    assert upcoming.next_event is publication
    clear = _score(FRANCE, *informational, at=morning, calendar_covered=True)
    assert (clear.event_risk, clear.timing, clear.next_event) == (EventRisk.LOW, "clear", None)

    untimed_hicp = replace(informational[0], title="Inflation (HICP)")
    uncertain = _score(FRANCE, publication, untimed_hicp, at=morning, calendar_covered=True)
    assert (uncertain.event_risk, uncertain.timing) == (EventRisk.UNKNOWN, "date_only")
    assert uncertain.next_event is untimed_hicp


def _fr_gdp(change: str, *, quarter: int = 3, observed: datetime = NOW) -> WatchItem:
    return WatchItem(
        f"fr-gdp-2026-q{quarter}",
        "PIB réel de la France",
        "Eurostat",
        "https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table?lang=fr",
        ContextCategory.GROWTH,
        observed,
        updated_at_utc=observed - timedelta(minutes=5),
        markets=(FRANCE,),
        gdp_release=QuarterlyGdpRelease(2026, quarter, Decimal(change)),
    )


@pytest.mark.parametrize(
    ("change", "expected"), [("-0.2", -10), ("0.3", 15), ("0", 0), ("1.9", 20), ("-1.2", -20)]
)
def test_france_gdp_has_separate_bounded_background_points(change, expected):
    item = _fr_gdp(change)
    intraday = _score(FRANCE, item)
    day = _score(FRANCE, item, horizon=SentimentHorizon.DAY)

    assert intraday.background is not None
    assert intraday.background.contribution == expected
    assert intraday.background.reason_code == "fr_gdp_background"
    assert intraday.background.item is item
    assert day.background == intraday.background
    assert intraday.policy_version == "sentiment-watch-v8"
    assert intraday.bias is DirectionalBias.UNKNOWN
    assert intraday.score is None
    assert intraday.evidence == ()
    assert day.score is None
    assert day.evidence == ()


def test_quarterly_gdp_is_only_france_background_with_verified_update_and_source():
    official = _fr_gdp("-0.2")
    untrusted = replace(official, source_url="https://news.example.com/gdp")
    wrong_series = replace(
        official, source_url=official.source_url.replace("namq_10_gdp", "namq_10_a10")
    )
    undisclosed_update = replace(official, updated_at_utc=None)
    unofficial = replace(official, verification="unconfirmed")
    future_quarter = _fr_gdp("0.3", quarter=4)
    for item in (untrusted, wrong_series, undisclosed_update, unofficial, future_quarter):
        assert _score(FRANCE, item).background is None
    assert _score(TECH, replace(official, markets=(TECH,))).background is None


def test_gdp_precedence_is_latest_reference_quarter_then_latest_known_revision():
    observed = datetime(2026, 10, 15, 11, tzinfo=UTC)
    latest_quarter = _fr_gdp("-0.1", observed=observed)
    earlier_period = _fr_gdp("0.2", quarter=2, observed=observed + timedelta(hours=1))
    late_revision = _fr_gdp("-0.2", observed=observed + timedelta(hours=2))
    items = earlier_period, latest_quarter, late_revision

    assert _score(FRANCE, *items, at=observed - timedelta(seconds=1)).background is None
    before_revision = _score(FRANCE, *items, at=earlier_period.observed_at_utc)
    assert before_revision.background.contribution == -5
    assert before_revision.background.item is latest_quarter
    assert _score(FRANCE, *items, at=late_revision.observed_at_utc).background.contribution == -10


def test_gdp_expires_at_midnight_in_france_on_120th_day():
    item = _fr_gdp("-0.2")
    expiry = datetime(2027, 1, 27, 23, tzinfo=UTC)  # 28 January 00:00 in France.
    result = _score(FRANCE, item, at=expiry - timedelta(seconds=1))
    assert result.background is not None
    assert result.background.valid_until_utc == expiry
    assert _score(FRANCE, item, at=expiry).background is None


@pytest.mark.parametrize(
    ("year", "quarter", "change"),
    [
        (2026, 0, Decimal("-0.2")),
        (2026, 5, Decimal("-0.2")),
        (True, 3, Decimal("-0.2")),
        (2026, 3, Decimal("NaN")),
        (2026, 3, Decimal("Infinity")),
        (2026, 3, Decimal("100.01")),
        (2026, 3, Decimal("1E-100000000")),
        (2026, 3, Decimal("1E+100000000")),
        (2026, 3, -0.2),
    ],
)
def test_quarterly_gdp_rejects_malformed_actuals(year, quarter, change):
    with pytest.raises(ValueError):
        QuarterlyGdpRelease(year, quarter, change)


def test_gdp_actual_cannot_double_as_scheduled_calendar_event():
    with pytest.raises(ValueError, match="cannot be scheduled"):
        replace(_fr_gdp("-0.2"), scheduled_at_utc=NOW + timedelta(days=1))
