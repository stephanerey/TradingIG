"""Offline WPSR schedule, coverage and clock-boundary checks."""

from datetime import UTC, datetime, timedelta

import pytest

from trading_ig_assistant.adapters.official_market_watch import official_market_watch_sources
from trading_ig_assistant.adapters.official_rss_news import FetchedDocument
from trading_ig_assistant.app.projections.scanner_context import scanner_watch_evidence
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    EIA_CALENDAR_REFERENCE,
    EIA_CALENDAR_SOURCE,
    EIA_EXCEPTION_TAG,
    EIA_STANDARD_TAG,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_watch_service import MarketWatchService

_OIL = CanonicalUnderlyingId.US_CRUDE
_SCHEDULE = """
<h1>Weekly Petroleum Status Report Schedule</h1>
<p>The standard release time and day of the week will be at 10:30 a.m. eastern
time on Wednesday with the following exceptions. All times are eastern.</p>
<table><thead><tr><th>Data for the week ending</th><th>Alternate release date</th>
<th>Release day</th><th>Release time</th><th>Holiday</th></tr></thead>
<tbody>
<tr><th>May 22, 2026</th><td>May 28, 2026</td><td>Thursday</td><td>12:00 p.m.</td>
<td>Holiday A</td></tr>
<tr><th>November 6, 2026</th><td>November 12, 2026</td><td>Thursday</td><td>12:00 p.m.</td>
<td>Holiday B</td></tr>
<tr><th>January 15, 2027</th><td>January 21, 2027</td><td>Thursday</td><td>12:00 p.m.</td>
<td>Holiday C</td></tr>
</tbody></table>
"""


def source_for(body: str = _SCHEDULE, *, final_url: str = EIA_CALENDAR_REFERENCE):
    def fetch(url, *_args):
        assert url == EIA_CALENDAR_REFERENCE
        return FetchedDocument(body.encode("utf-8"), final_url, "text/html")

    return next(
        source for source in official_market_watch_sources(fetcher=fetch)
        if source.source_id == EIA_CALENDAR_SOURCE
    )


@pytest.mark.parametrize(("day", "expected", "tag"), (
    ("2026-07-14", "2026-07-15T14:30:00+00:00", EIA_STANDARD_TAG),
    ("2026-11-11", "2026-11-12T17:00:00+00:00", EIA_EXCEPTION_TAG),
    ("2026-12-22", "2026-12-23T15:30:00+00:00", EIA_STANDARD_TAG),
))
def test_release_is_unique_including_dst_and_holiday(day, expected, tag):
    now = datetime.fromisoformat(day).replace(tzinfo=UTC)
    result = source_for().poll(now)
    assert result.status == "available"
    (event,) = [
        item for item in result.items if now < item.scheduled_at_utc < now + timedelta(days=3)
    ]
    assert event.scheduled_at_utc == datetime.fromisoformat(expected)
    assert event.tags == (tag,) and event.markets == (_OIL,)
    assert event.published_at_utc is None and event.source_url == EIA_CALENDAR_REFERENCE


@pytest.mark.parametrize(("before", "after"), (
    ("eastern", "central"), ("12:00 p.m.", "TBD"),
    ("November 12, 2026", "November 13, 2026"),
    ("November 6, 2026", "November 5, 2026"),
    ("Release day", "Changed heading"), ("</table>", ""),
))
def test_unqualified_eia_schedule_is_rejected(before, after):
    with pytest.raises(ValueError):
        source_for(_SCHEDULE.replace(before, after)).poll(datetime(2026, 12, 17, tzinfo=UTC))


def test_source_and_both_chronological_edges_are_checked():
    with pytest.raises(ValueError):
        source_for(final_url="https://www.eia.gov/").poll(datetime(2026, 12, 17, tzinfo=UTC))
    for day in ("2026-04-15", "2027-01-19", "2028-07-01"):
        with pytest.raises(ValueError):
            source_for().poll(datetime.fromisoformat(day).replace(tzinfo=UTC))


def test_schedule_enters_and_leaves_hold_while_replay_respects_receipt_and_ttl(tmp_path):
    store = SQLiteStore(tmp_path / "calendar.sqlite")
    store.initialize()
    release = datetime(2026, 11, 12, 17, tzinfo=UTC)
    start = release - timedelta(minutes=31)
    clock = [start]
    service = MarketWatchService(
        (source_for(),), JournalEventRepository(store), now=lambda: clock[0],
    )
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    replay = service.prepare_replay_history(
        starts_at_utc=start - timedelta(seconds=1), ends_at_utc=release + timedelta(hours=2),
    )
    assert not replay.score(_OIL, start - timedelta(seconds=1)).calendar_covered
    for minutes, risk in (
        (-31, EventRisk.MEDIUM), (-30, EventRisk.HIGH), (14, EventRisk.HIGH),
        (15, EventRisk.LOW), (90, None),
    ):
        clock[0] = now = release + timedelta(minutes=minutes)
        snapshot = service.snapshot(running=True, busy=False, discovery_enabled=False)
        row = next(
            item for item in snapshot.sentiments
            if item.market is _OIL and item.horizon is SentimentHorizon.INTRADAY
        )
        assert row == replay.score(_OIL, now)
        evidence = scanner_watch_evidence(row, now)
        if risk is None:
            assert not row.calendar_covered and evidence is None
        else:
            assert row.calendar_covered and row.event_risk is evidence.event_risk is risk
        if minutes == 15:
            assert row.last_hold_end_utc == now
