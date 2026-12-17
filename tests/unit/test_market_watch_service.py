from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from threading import Event

import pytest

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED,
    QuarterlyGdpRelease,
    WatchItem,
    WatchResult,
    WatchSource,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_watch_service import MarketWatchService

NOW = datetime(2026, 12, 8, 15, tzinfo=UTC)


def _journal(tmp_path) -> JournalEventRepository:
    store = SQLiteStore(tmp_path / "market-watch.sqlite")
    store.initialize()
    return JournalEventRepository(store)


def _snapshot(service: MarketWatchService, *, discovery: bool = False):
    return service.snapshot(running=True, busy=False, discovery_enabled=discovery)


def test_watch_keeps_observed_receipt_and_prefers_official_duplicate(tmp_path):
    journal = _journal(tmp_path)
    clock = [NOW]

    def discovery(now):
        return WatchResult(
            (
                WatchItem(
                    "search",
                    "Une annonce relayée",
                    "Découverte",
                    "https://example.test/announcement?utm_source=x",
                    ContextCategory.CENTRAL_BANK,
                    now,
                    verification="unconfirmed",
                ),
            ),
            credits=1,
        )

    def official(now):
        clock[0] += timedelta(seconds=2)
        return WatchResult(
            (
                WatchItem(
                    "release",
                    "Communiqué officiel",
                    "Federal Reserve",
                    "https://example.test/announcement",
                    ContextCategory.CENTRAL_BANK,
                    now,
                    published_at_utc=NOW - timedelta(minutes=5),
                ),
            )
        )

    service = MarketWatchService(
        (
            WatchSource("paid", "Recherche externe", "tavily", 3600, discovery, uses_credits=True),
            WatchSource("fed-feed", "Federal Reserve", "official", 300, official),
        ),
        journal,
        now=lambda: clock[0],
    )
    service.collect(discovery_enabled=True, cancelled=lambda: False)
    snapshot = _snapshot(service, discovery=True)
    assert len(snapshot.events) == 1
    event = snapshot.events[0]
    assert event.title == "Communiqué officiel"
    assert event.observed_at_utc == NOW
    assert event.evidence_received_at_utc == NOW + timedelta(seconds=2)
    assert event.published_at_utc == NOW - timedelta(minutes=5)
    assert event.source_url == "https://example.test/announcement"
    assert event.markets == (CanonicalUnderlyingId.US_TECH_100, CanonicalUnderlyingId.SPOT_GOLD)
    assert snapshot.sources[0].credits == 1
    assert snapshot.sources[1].last_success_at_utc == NOW + timedelta(seconds=2)
    assert not service.due(discovery_enabled=True)
    assert len(journal.list_events()) == 4


def test_watch_reports_old_public_sources_as_stale_while_paused(tmp_path):
    clock = [NOW]
    source = WatchSource("public", "Source", "official", 180, lambda _: WatchResult(()))
    service = MarketWatchService((source,), _journal(tmp_path), now=lambda: clock[0])
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    assert _snapshot(service).sources[0].status == "available"

    clock[0] += timedelta(seconds=361)
    snapshot = service.snapshot(running=False, busy=False, discovery_enabled=False)
    assert snapshot.sources[0].status == "stale"
    assert snapshot.sources[0].last_success_at_utc == NOW


def test_watch_source_reports_unique_useful_items_and_its_attested_delay_sample(tmp_path):
    journal = _journal(tmp_path)
    clock = [NOW]

    def item(identity, *, relevant=False, verification="official", delay=None):
        return WatchItem(
            identity, "Test headline", "News source", f"https://example.test/{identity}",
            ContextCategory.GROWTH, NOW,
            published_at_utc=NOW - timedelta(seconds=delay) if delay is not None else None,
            verification=verification,
            markets=(CanonicalUnderlyingId.US_TECH_100,) if relevant else (),
        )

    rows = (item("relevant", relevant=True, delay=1), item("other", delay=9), item("unknown"))
    variant = replace(rows[1], title="Slightly different title for the same publication")
    sources = (
        WatchSource(
            "official", "Official", "official", 180, lambda _: WatchResult((*rows, variant)),
        ),
        WatchSource("discovery", "Discovery", "discovery", 180, lambda _: WatchResult((
            item("search", relevant=True, verification="unconfirmed", delay=6),
        ))),
    )
    service = MarketWatchService(sources, journal, now=lambda: clock[0])
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    official, discovery = _snapshot(service).sources
    assert (official.useful_items, official.observed_items) == (1, 3)
    assert official.useful_markets == (CanonicalUnderlyingId.US_TECH_100,)
    assert official.publication_delay_samples == 2
    assert official.publication_delay_seconds == 5
    assert official.publication_delay_measured_at_utc == NOW
    assert (discovery.useful_items, discovery.observed_items) == (0, 1)
    assert discovery.publication_delay_seconds is None

    clock[0] += timedelta(seconds=181)
    restarted = MarketWatchService(sources, journal, now=lambda: clock[0])
    restarted.collect(discovery_enabled=False, cancelled=lambda: False)
    measured = _snapshot(restarted).sources[0]
    assert measured.publication_delay_seconds == 5
    assert measured.publication_delay_measured_at_utc == NOW


def test_watch_reloads_last_attempt_and_measures_gap_after_failure(tmp_path):
    journal = _journal(tmp_path)
    clock = [NOW]
    results = iter((WatchResult(()), WatchResult((), status="unavailable"), WatchResult(())))
    source = WatchSource("public", "Source", "official", 300, lambda _now: next(results))

    service = MarketWatchService((source,), journal, now=lambda: clock[0])
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    reopened = MarketWatchService((source,), journal, now=lambda: clock[0])
    reopened.load()
    assert not reopened.due(discovery_enabled=False)
    clock[0] += timedelta(minutes=12)
    reopened.collect(discovery_enabled=False, cancelled=lambda: False)
    failure = _snapshot(reopened).sources[0]
    assert failure.status == "unavailable"
    assert failure.last_success_at_utc == NOW
    assert failure.gap_seconds == 420
    clock[0] += timedelta(minutes=5)
    reopened.collect(discovery_enabled=False, cancelled=lambda: False)
    recovery = _snapshot(reopened).sources[0]
    assert recovery.status == "available"
    assert recovery.last_success_at_utc == clock[0]
    assert recovery.gap_seconds == 720


def test_watch_retains_calendar_revision_without_two_active_dates(tmp_path):
    journal = _journal(tmp_path)
    clock = [NOW]
    dates = iter((NOW + timedelta(days=1), NOW + timedelta(days=2)))

    def calendar(now):
        return WatchResult(
            (
                WatchItem(
                    "calendar-event",
                    "Décision",
                    "BCE",
                    "https://example.test/calendar",
                    ContextCategory.CENTRAL_BANK,
                    now,
                    scheduled_at_utc=next(dates),
                ),
            )
        )

    service = MarketWatchService(
        (WatchSource("ecb-calendar", "BCE", "calendar", 3600, calendar),),
        journal,
        now=lambda: clock[0],
    )
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    clock[0] += timedelta(hours=1)
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    (event,) = _snapshot(service).events
    assert event.scheduled_at_utc == NOW + timedelta(days=2)
    assert event.observed_at_utc == clock[0]
    assert len(journal.list_events()) == 4


def test_watch_restores_date_only_calendar_and_uses_its_local_day(tmp_path):
    journal = _journal(tmp_path)
    clock = [NOW]
    source = WatchSource(
        "eurostat-calendar",
        "Eurostat",
        "calendar",
        3600,
        lambda now: WatchResult(
            (
                WatchItem(
                    "date",
                    "Inflation",
                    "Eurostat",
                    "https://example.test/agenda",
                    ContextCategory.INFLATION,
                    now,
                    scheduled_date=date(2026, 12, 8),
                ),
            )
        ),
    )
    service = MarketWatchService((source,), journal, now=lambda: clock[0])
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    reopened = MarketWatchService((source,), journal, now=lambda: clock[0])
    reopened.load()
    (event,) = _snapshot(reopened).events
    assert event.scheduled_date == date(2026, 12, 8)
    assert event.scheduled_at_utc is None
    assert event.observed_at_utc == NOW

    clock[0] = datetime(2026, 12, 8, 23, tzinfo=UTC)
    assert _snapshot(reopened).events == ()


def test_watch_pause_finishes_current_receipt_without_starting_more_sources(tmp_path):
    journal = _journal(tmp_path)
    stopped = Event()
    calls = []

    def source(name):
        def poll(_now):
            calls.append(name)
            stopped.set()
            return WatchResult(())

        return poll

    service = MarketWatchService(
        (
            WatchSource(
                "paid", "Recherche externe", "tavily", 3600, source("paid"), uses_credits=True
            ),
            WatchSource("first", "Source 1", "official", 300, source("first")),
            WatchSource("second", "Source 2", "official", 300, source("second")),
        ),
        journal,
        now=lambda: NOW,
    )
    service.collect(discovery_enabled=False, cancelled=stopped.is_set)
    assert calls == ["first"]
    assert len(journal.list_events()) == 1
    assert [state.status for state in _snapshot(service).sources] == [
        "disabled",
        "available",
        "idle",
    ]


def test_replay_models_same_day_fomc_revisions_and_post_event_hold(tmp_path):
    journal = _journal(tmp_path)
    clock = [NOW]
    release = NOW + timedelta(minutes=20)
    dates = iter((release, release + timedelta(hours=1), release))

    def calendar(now):
        scheduled = next(dates)
        return WatchResult(
            (
                WatchItem(
                    f"calendar-occurrence-{scheduled.isoformat()}",
                    "FOMC Meeting",
                    "Federal Reserve",
                    "https://www.federalreserve.gov/newsevents/2026-december.htm",
                    ContextCategory.CENTRAL_BANK,
                    now,
                    scheduled_at_utc=scheduled,
                    tags=("us", "calendar", "fomc"),
                ),
            )
        )

    source = WatchSource("fed-fomc-calendar", "Federal Reserve", "calendar", 60, calendar)
    service = MarketWatchService((source,), journal, now=lambda: clock[0])
    for offset in (0, 5, 10):
        clock[0] = NOW + timedelta(minutes=offset)
        service.collect(discovery_enabled=False, cancelled=lambda: False)
    assert len(_snapshot(service).events) == 1
    assert len(journal.list_events()) == 6

    reopened = MarketWatchService((source,), journal, now=lambda: clock[0])
    history = reopened.prepare_replay_history(
        starts_at_utc=NOW - timedelta(minutes=1), ends_at_utc=release + timedelta(minutes=15)
    )
    gold = CanonicalUnderlyingId.SPOT_GOLD
    assert history.score(gold, NOW - timedelta(microseconds=1)).timing == "unknown"
    expected_hold_end = release + timedelta(minutes=15)
    assert history.score(gold, NOW).hold_until_utc == expected_hold_end
    middle = history.score(gold, NOW + timedelta(minutes=5))
    assert middle.timing == "upcoming"
    assert middle.next_event.scheduled_at_utc == release + timedelta(hours=1)
    assert history.score(gold, NOW + timedelta(minutes=10)).hold_until_utc == expected_hold_end

    clock[0] = release + timedelta(minutes=5)
    reopened.load()
    live = _snapshot(reopened)
    assert live.events == ()
    score = next(row for row in live.sentiments if row.market is gold)
    assert score.hold_until_utc == expected_hold_end
    assert score == history.score(gold, clock[0])
    assert history.score(gold, expected_hold_end).timing != "hold"


def test_fomc_partial_coverage_requires_a_fresh_bound_beyond_the_horizon(tmp_path):
    journal = _journal(tmp_path)
    coverage_end = datetime(2027, 1, 1, 5, tzinfo=UTC)
    boundary = coverage_end - timedelta(hours=6, minutes=30)
    clock = [boundary - timedelta(seconds=1)]
    partial = WatchResult(
        (), status="partial", detail=FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED,
        calendar_covered_until_utc=coverage_end,
    )
    source = WatchSource("fed-fomc-calendar", "Federal Reserve", "calendar", 60, lambda _: partial)
    service = MarketWatchService((source,), journal, now=lambda: clock[0])
    service.collect(discovery_enabled=False, cancelled=lambda: False)

    gold = CanonicalUnderlyingId.SPOT_GOLD
    score = _snapshot(service)
    assert score.sources[0].status == "partial"
    gold_by_horizon = {row.horizon: row for row in score.sentiments if row.market is gold}
    assert gold_by_horizon[SentimentHorizon.INTRADAY].calendar_covered
    assert gold_by_horizon[SentimentHorizon.INTRADAY].event_risk is EventRisk.LOW
    assert not gold_by_horizon[SentimentHorizon.DAY].calendar_covered

    reopened = MarketWatchService((source,), journal, now=lambda: clock[0])
    history = reopened.prepare_replay_history(
        starts_at_utc=clock[0] - timedelta(seconds=1), ends_at_utc=boundary,
    )
    assert not history.score(gold, clock[0] - timedelta(seconds=1)).calendar_covered
    assert history.score(gold, clock[0]).calendar_covered
    assert not history.score(gold, boundary).calendar_covered


@pytest.mark.parametrize(("detail", "bound"), [
    (FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED, None),
    ("other_partial_error", NOW + timedelta(days=14)),
])
def test_fomc_partial_coverage_requires_an_unpublished_month_bound(tmp_path, detail, bound):
    partial = WatchResult((), status="partial", detail=detail, calendar_covered_until_utc=bound)
    source = WatchSource("fed-fomc-calendar", "Federal Reserve", "calendar", 60, lambda _: partial)
    service = MarketWatchService((source,), _journal(tmp_path), now=lambda: NOW)
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    gold = CanonicalUnderlyingId.SPOT_GOLD
    score = next(row for row in _snapshot(service).sentiments if row.market is gold)
    assert not score.calendar_covered


def test_replay_uses_microsecond_receipt_and_does_not_skip_authoritative_revision(tmp_path):
    journal = _journal(tmp_path)
    published = NOW - timedelta(hours=1)
    received = NOW + timedelta(microseconds=1)
    clock = [received]
    confirmed = "Federal Reserve cuts target range for the federal funds rate"
    versions = iter((confirmed, "Federal Reserve issues FOMC statement", confirmed))

    def news(now):
        return WatchResult(
            (
                WatchItem(
                    "statement",
                    next(versions),
                    "Federal Reserve",
                    "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261208a.htm",
                    ContextCategory.CENTRAL_BANK,
                    now,
                    published_at_utc=published,
                ),
            )
        )

    source = WatchSource("fed-feed", "Federal Reserve", "official", 60, news)
    service = MarketWatchService((source,), journal, now=lambda: clock[0])
    for offset in (0, 1, 2):
        clock[0] = received + timedelta(minutes=offset)
        service.collect(discovery_enabled=False, cancelled=lambda: False)
    assert len(journal.list_events()) == 6
    replay = service.prepare_replay_history(starts_at_utc=NOW, ends_at_utc=clock[0])
    gold = CanonicalUnderlyingId.SPOT_GOLD
    assert replay.score(gold, NOW).score is None
    assert replay.score(gold, received).score == 29
    assert replay.score(gold, received + timedelta(minutes=1)).score is None
    restored = replay.score(gold, clock[0])
    assert restored.score == 29
    assert restored.evidence[0].item.observed_at_utc == clock[0]


def test_quarterly_gdp_survives_restart_and_point_in_time_revisions(tmp_path):
    journal = _journal(tmp_path)
    clock = [NOW]
    readings = iter(("-0.2", "0.1"))

    def quarterly_gdp(now):
        return WatchResult(
            (
                WatchItem(
                    "eurostat-fr-gdp:2026-Q3",
                    "PIB réel de la France",
                    "Eurostat",
                    "https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table?lang=fr",
                    ContextCategory.GROWTH,
                    now,
                    updated_at_utc=now - timedelta(hours=12),
                    markets=(CanonicalUnderlyingId.FRANCE_40,),
                    gdp_release=QuarterlyGdpRelease(2026, 3, Decimal(next(readings))),
                ),
            )
        )

    source = WatchSource("eurostat-fr-gdp", "Eurostat", "official", 3600, quarterly_gdp)
    recorder = MarketWatchService((source,), journal, now=lambda: clock[0])
    recorder.collect(discovery_enabled=False, cancelled=lambda: False)
    clock[0] += timedelta(days=2)
    recorder.collect(discovery_enabled=False, cancelled=lambda: False)

    reopened = MarketWatchService((source,), journal, now=lambda: clock[0])
    reopened.load()
    live = _snapshot(reopened)
    for result in live.sentiments:
        if result.market is CanonicalUnderlyingId.FRANCE_40:
            assert result.background is not None
            assert result.background.contribution == 5
            assert result.score is None
            assert result.evidence == ()
        else:
            assert result.background is None
    assert live.events == ()

    market = CanonicalUnderlyingId.FRANCE_40
    history = reopened.prepare_replay_history(
        starts_at_utc=NOW - timedelta(days=1), ends_at_utc=clock[0]
    )
    before = history.score(market, NOW - timedelta(microseconds=1))
    first = history.score(market, NOW)
    retained = history.score(market, NOW + timedelta(days=1, hours=12))
    after = history.score(market, clock[0])
    assert before.background is None
    assert first.background is not None
    assert first.background.contribution == -10
    assert first.background.item.published_at_utc is None
    assert retained.background == first.background
    assert after.background is not None
    assert after.background.contribution == 5
    assert after.score is None
