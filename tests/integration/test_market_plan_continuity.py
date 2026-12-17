"""Controlled watch receipts, plan windows and recovery of aggregated M5 bars."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.app.projections.market_plan_inputs import material_news_ids, watch_inputs
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_plans import MarketPlanDecision
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    EUROSTAT_CALENDAR_REFERENCE,
    EUROSTAT_STANDARD_TIME_TAG,
    WatchItem,
    WatchResult,
    WatchSource,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
)
from trading_ig_assistant.services.market_watch_service import MarketWatchService

_MIN = timedelta(minutes=1)
_T = datetime(2026, 12, 17, 19, tzinfo=UTC)
_MARKET = Market.US_TECH_100


def _fomc(title="FOMC Meeting", offset=0):
    return WatchItem(
        title, title, "Federal Reserve", "https://www.federalreserve.gov/newsevents/calendar.htm",
        ContextCategory.CENTRAL_BANK, _T - timedelta(days=1), scheduled_at_utc=_T + offset * _MIN,
        tags=("us", "fomc"), markets=(_MARKET,),
    )


def _watch(tmp_path, *events, source_id="fed-fomc-calendar", anchor=_T):
    clock = [anchor - 10 * _MIN]
    store = SQLiteStore(tmp_path / "calendar.sqlite")
    store.initialize()
    source = WatchSource(source_id, "Fixture", "calendar", 3600, lambda _: WatchResult(events))
    watch = MarketWatchService((source,), JournalEventRepository(store), now=lambda: clock[0])
    watch.collect(discovery_enabled=False, cancelled=lambda: False)

    def at(offset):
        clock[0] = anchor + offset * _MIN
        # A restart must not drop an announcement once it leaves the upcoming agenda.
        reopened = MarketWatchService(
            (source,), JournalEventRepository(store), now=lambda: clock[0],
        )
        reopened.load()
        return reopened.snapshot(running=True, busy=False, discovery_enabled=False)

    return at


@pytest.mark.parametrize("offset", [-5, 0, 1, 10, 14, 15])
def test_fomc_guard_follows_scoring_even_without_visible_events(tmp_path, offset):
    watch = _watch(tmp_path, _fomc())(offset)
    now = _T + offset * _MIN
    scored = next(
        item for item in watch.sentiments
        if item.market is _MARKET and item.horizon is SentimentHorizon.INTRADAY
    )
    assert bool(watch.events) == (offset <= 0)
    # Exercise both current snapshots and the reduced snapshot used by the reproduction probe.
    for view in (watch, replace(watch, calendar_evidence=())):
        projected, _, _ = watch_inputs(view, _MARKET, now)
        assert projected == scored
        snapshot = build_market_snapshot(
            market=_MARKET, reference_epic="IX.D.NASDAQ.IFD.IP", as_of_utc=now,
            m1_candles=(), sentiment=projected,
        )
        plan, = build_market_plans(snapshot)
        if offset < 15:
            assert snapshot.event_risk is EventRisk.HIGH
            assert snapshot.hold_until_utc == _T + 15 * _MIN
            assert plan.decision is MarketPlanDecision.WAIT
            assert plan.next_review_at_utc == _T + 15 * _MIN
            assert material_news_ids(view, now)
        else:
            assert snapshot.event_risk is EventRisk.LOW
            assert snapshot.hold_until_utc is None
            assert snapshot.last_hold_end_utc == _T + 15 * _MIN
            assert plan.decision is MarketPlanDecision.UNAVAILABLE


def test_scheduled_instant_invalidates_pre_event_research_once(tmp_path):
    at = _watch(tmp_path, _fomc())
    before = material_news_ids(at(-1), _T - _MIN)
    due = material_news_ids(at(0), _T)
    assert len(before) == len(due) == 1 and due - before
    assert material_news_ids(at(-1), _T) == due
    for offset in (1, 10, 14, 15):
        elapsed = at(offset)
        assert not elapsed.events and elapsed.calendar_evidence
        elapsed = replace(elapsed, sentiments=())
        assert material_news_ids(elapsed, _T + offset * _MIN) == due


def test_overlapping_fomc_holds_extend_to_the_last_authoritative_boundary(tmp_path):
    at = _watch(tmp_path, _fomc(), _fomc("FOMC Press Conference", 20))
    for offset in (-5, 0, 1, 14, 15, 20, 21, 34, 35):
        watch = at(offset)
        reduced = replace(watch, calendar_evidence=())
        for view in (watch, reduced):
            projected, _, _ = watch_inputs(view, _MARKET, _T + offset * _MIN)
            if offset < 35:
                assert projected.timing == "hold"
                assert projected.hold_until_utc == _T + 35 * _MIN
            else:
                assert projected.timing == "clear"
                assert projected.last_hold_end_utc == _T + 35 * _MIN


def test_extra_plan_guard_does_not_vanish_after_cpi_leaves_agenda(tmp_path):
    cpi = replace(
        _fomc("Consumer Price Index"), source="BLS",
        source_url="https://www.bls.gov/schedule/", tags=("us",),
        category=ContextCategory.INFLATION,
    )
    at = _watch(tmp_path, cpi, source_id="bls-calendar")
    watch = at(10)
    assert not watch.events
    projected, _, _ = watch_inputs(watch, _MARKET, _T + 10 * _MIN)
    assert projected.hold_until_utc == _T + 15 * _MIN
    ended, _, _ = watch_inputs(at(15), _MARKET, _T + 15 * _MIN)
    assert ended.event_risk is EventRisk.UNKNOWN and ended.last_hold_end_utc == _T + 15 * _MIN


def test_informational_eurostat_titles_never_override_a_scored_hold(tmp_path):
    release = replace(
        _fomc("Job vacancy"), source="Eurostat", source_url=EUROSTAT_CALENDAR_REFERENCE,
        tags=(), category=ContextCategory.GROWTH, markets=(Market.FRANCE_40,),
        scheduled_date=_T.date(), scheduled_at_utc=None,
    )
    labour = replace(release, item_id="costs", title="Labour cost index")
    source = "eurostat-release-calendar"
    (tmp_path / "quiet").mkdir()
    simple = _watch(tmp_path / "quiet", release, labour, source_id=source)(1)
    report, _, events = watch_inputs(simple, Market.FRANCE_40, _T + _MIN)
    assert len(events) == 2 and report.event_risk is EventRisk.LOW
    assert report.next_event is None and not material_news_ids(simple, _T + _MIN)
    at = _T.replace(hour=10)
    hicp = replace(
        release, item_id="hicp", title="Inflation (HICP)", scheduled_date=None,
        scheduled_at_utc=at, tags=(EUROSTAT_STANDARD_TIME_TAG,),
    )
    around = _watch(tmp_path, hicp, labour, release, source_id=source, anchor=at)
    active, _, _ = watch_inputs(around(10), Market.FRANCE_40, at + 10 * _MIN)
    assert active.event_risk is EventRisk.HIGH and active.next_event.title == hicp.title
    assert active.hold_until_utc == at + 15 * _MIN
    finished, _, _ = watch_inputs(around(15), Market.FRANCE_40, at + 15 * _MIN)
    assert finished.event_risk is EventRisk.LOW
    assert finished.last_hold_end_utc == at + 15 * _MIN


def _bars(start, end):
    return tuple(
        Candle(_T + i * _MIN, Decimal(100), Decimal(101), Decimal(99), Decimal(100))
        for i in range(start, end)
    )


def _m5(bars, as_of):
    return build_market_snapshot(
        market=_MARKET, reference_epic="IX.D.NASDAQ.IFD.IP",
        as_of_utc=as_of, m1_candles=bars,
    ).horizon("M5")


@pytest.mark.parametrize("absent", [(-23,), (-25, -24, -23, -22, -21)])
def test_latest_useful_gap_and_recovery_with_continuous_minutes(absent):
    missing = {_T + i * _MIN for i in (*absent, -33)}
    bars = tuple(bar for bar in _bars(-150, 2) if bar.timestamp not in missing)
    partial = _m5(bars, _T + 2 * _MIN)
    assert partial.first_missing_m1_utc == _T + absent[0] * _MIN
    assert len(partial.candles) == 4 and partial.remaining_candles == 10
    assert partial.recovery_at_utc == _T + 50 * _MIN
    before = _m5(bars + _bars(2, 49), _T + 49 * _MIN)
    assert before.remaining_candles == 1 and before.recovery_at_utc == partial.recovery_at_utc
    ready = _m5(bars + _bars(2, 50), partial.recovery_at_utc)
    assert ready.atr is not None and ready.remaining_candles == 0
    assert ready.recovery_at_utc is None and ready.first_missing_m1_utc is None


def test_m5_warmup_and_missing_minutes_in_the_open_bucket_are_distinct():
    warmup = _m5(_bars(-20, 2), _T + 2 * _MIN)
    assert warmup.first_missing_m1_utc is None
    assert warmup.recovery_at_utc == _T + 50 * _MIN
    missing = _m5(_bars(-20, 1), _T + 2 * _MIN)
    assert missing.first_missing_m1_utc == _T + _MIN
    assert missing.recovery_at_utc == _T + 75 * _MIN
    assert _m5((), _T).first_missing_m1_utc is None
