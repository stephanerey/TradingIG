from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_news_analysis import MarketNewsAnalysisRequest
from trading_ig_assistant.services.market_news_automation import (
    AutomaticMarketNewsBudget,
    AutoNewsReservation,
)

_NOW = datetime(2026, 12, 12, 10, tzinfo=UTC)
_FRANCE = CanonicalUnderlyingId.FRANCE_40


def _request():
    item = WatchItem(
        "official-news", "Publication", "Public statistics",
        "https://example.test/news", ContextCategory.GROWTH, _NOW - timedelta(minutes=5),
        published_at_utc=_NOW - timedelta(minutes=10), markets=(_FRANCE,),
    )
    return MarketNewsAnalysisRequest(
        _FRANCE, SentimentHorizon.INTRADAY, (item,), _NOW, _NOW + timedelta(hours=1),
        "test-model", 600, "fr",
    )


def test_automatic_news_quota_survives_reload(tmp_path):
    store = SQLiteStore(tmp_path / "news-budget.sqlite")
    store.initialize()
    request = _request()
    budget = AutomaticMarketNewsBudget(JournalEventRepository(store))

    def reserve(value, *, at=_NOW, maximum=2):
        return budget.reserve(value, max_requests_per_day=maximum, now_utc=at)

    assert reserve(request) is AutoNewsReservation.RESERVED
    budget = AutomaticMarketNewsBudget(JournalEventRepository(store))
    after_cooldown = _NOW + timedelta(minutes=5)
    assert reserve(request, at=after_cooldown) is AutoNewsReservation.ALREADY_REVIEWED
    changed = replace(request, items=(replace(request.items[0], title="New release"),))
    assert reserve(changed) is AutoNewsReservation.DEFERRED
    assert reserve(changed, at=after_cooldown) is AutoNewsReservation.RESERVED
    assert reserve(request, at=_NOW + timedelta(minutes=30)) is (
        AutoNewsReservation.DEFERRED
    )


def test_concurrent_process_reservations_cannot_claim_the_same_slot(tmp_path):
    store = SQLiteStore(tmp_path / "concurrent-budget.sqlite")
    store.initialize()
    request = _request()

    def reserve(_index):
        budget = AutomaticMarketNewsBudget(JournalEventRepository(store))
        return budget.reserve(request, max_requests_per_day=1, now_utc=_NOW)

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(reserve, range(4)))
    assert results.count(AutoNewsReservation.RESERVED) == 1
    assert results.count(AutoNewsReservation.DEFERRED) == 3


def test_phased_budget_only_counts_sent_requests_even_after_reopening(tmp_path):
    store = SQLiteStore(tmp_path / "phases.sqlite")
    store.initialize()

    def ledger():
        return AutomaticMarketNewsBudget(JournalEventRepository(store))

    options = dict(max_requests_per_day=2, now_utc=_NOW)
    assert ledger().status(max_requests_per_day=0, now_utc=_NOW).reason == "disabled"
    assert ledger().status(
        max_requests_per_day=1, now_utc=_NOW, request_count=2,
    ).reason == "insufficient_limit"
    cancelled = ledger().claim_analysis("plan", request_count=2, **options)
    assert ledger().status(**options).remaining == 0
    assert ledger().claim_news(_request(), **options).reason == "daily_limit"
    cancelled.release()
    cancelled.release()
    assert ledger().status(**options).reason == "ready"
    assert ledger().status(**options).remaining == 2

    timeout = ledger().claim_analysis("plan", request_count=2, **options)
    assert timeout.status is AutoNewsReservation.RESERVED
    timeout.mark_sent()
    timeout.release()
    status = ledger().status(**options)
    assert status.remaining == 1 and status.reason == "cooldown"
    assert status.next_utc == _NOW + timedelta(minutes=5)
    options["now_utc"] = status.next_utc
    assert ledger().claim_analysis("plan", **options).reason == "duplicate"
    assert ledger().claim_analysis("new", request_count=2, **options).reason == "daily_limit"
    assert ledger().reserve(_request(), **options) is AutoNewsReservation.RESERVED
    assert ledger().status(**options).remaining == 0


def test_last_slot_shared_by_plans_and_watch_cannot_be_overdrawn(tmp_path):
    store = SQLiteStore(tmp_path / "race.sqlite")
    store.initialize()
    budget = AutomaticMarketNewsBudget(JournalEventRepository(store))
    assert budget.reserve_analysis(
        "prior", max_requests_per_day=2, now_utc=_NOW - timedelta(minutes=5),
    ) is AutoNewsReservation.RESERVED

    def claim(index):
        current = AutomaticMarketNewsBudget(JournalEventRepository(store))
        options = dict(max_requests_per_day=2, now_utc=_NOW)
        if index % 2:
            return current.claim_analysis("group", request_count=2, **options)
        return current.claim_news(_request(), **options)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(claim, range(6)))
    assert all(lease.reason == "daily_limit" for lease in results[1::2])
    assert sum(lease.status is AutoNewsReservation.RESERVED for lease in results) == 1
    assert budget.status(max_requests_per_day=2, now_utc=_NOW).remaining == 0


def test_automatic_cooldown_crosses_utc_midnight_but_the_daily_count_resets(tmp_path):
    store = SQLiteStore(tmp_path / "midnight.sqlite")
    store.initialize()
    budget = AutomaticMarketNewsBudget(JournalEventRepository(store))
    before = _NOW.replace(hour=23, minute=59, second=30)
    budget.reserve_analysis("last", max_requests_per_day=1, now_utc=before)
    after = before + timedelta(seconds=30)
    status = budget.status(max_requests_per_day=1, now_utc=after)
    assert status.remaining == 1 and status.reason == "cooldown"
    assert status.next_utc == before + timedelta(minutes=5)


def test_four_priority_cycles_are_distributed_and_shared_with_only_two_headlines(tmp_path):
    store = SQLiteStore(tmp_path / "slots.sqlite")
    store.initialize()
    hours = (11, 13, 16, 20)

    def ledger():
        return AutomaticMarketNewsBudget(JournalEventRepository(store), priority_hours_utc=hours)

    def news(index):
        request = _request()
        fresh = replace(request, items=(replace(request.items[0], title=f"Release {index}"),))
        return ledger().claim_news(
            fresh, max_requests_per_day=10, now_utc=_NOW + timedelta(minutes=index * 5),
        )

    for i in range(2):
        lease = news(i)
        assert lease.status is AutoNewsReservation.RESERVED
        lease.mark_sent()
        lease.release()
    assert news(2).reason == "reserved_for_plans"
    options = dict(max_requests_per_day=10, request_count=2)
    assert ledger().status(now_utc=_NOW, **options).next_utc == _NOW.replace(hour=11)
    for index, hour in enumerate(hours):
        at = _NOW.replace(hour=hour)
        # A non-dispatch releases every unit and its slot. Concurrent callers still
        # cannot start two copies with different fingerprints in this window.
        cancelled = ledger().claim_analysis("cancel", now_utc=at, **options)
        assert cancelled.status is AutoNewsReservation.RESERVED
        cancelled.release()
        with ThreadPoolExecutor(max_workers=4) as pool:
            contenders = list(pool.map(
                lambda n, when=at: ledger().claim_analysis(
                    f"race-{when.hour}-{n}", now_utc=when, **options,
                ),
                range(4),
            ))
        reserved = [lease for lease in contenders if lease.status is AutoNewsReservation.RESERVED]
        assert len(reserved) == 1
        reserved[0].mark_sent(2)
        reserved[0].release()
        later = ledger().status(now_utc=at + timedelta(minutes=10), **options)
        assert later.remaining == 8 - (index + 1) * 2
        if index < 3:
            assert later.reason == "scheduled" and later.next_utc.hour == hours[index + 1]
    tomorrow = _NOW + timedelta(days=1)
    reset = ledger().status(now_utc=tomorrow, **options)
    assert reset.remaining == 10 and reset.next_utc == tomorrow.replace(hour=11)


def test_partial_cycle_never_restarts_in_same_slot_and_does_not_spend_unused_phase(tmp_path):
    store = SQLiteStore(tmp_path / "partial.sqlite")
    store.initialize()
    budget = AutomaticMarketNewsBudget(JournalEventRepository(store), priority_hours_utc=(10, 14))
    options = dict(max_requests_per_day=5, now_utc=_NOW)
    assert budget.claim_news(_request(), **options).reason == "priority_slot"
    lease = budget.claim_analysis("slow", request_count=2, **options)
    lease.mark_sent()
    lease.release()
    status = budget.status(**options, request_count=2)
    assert status.remaining == 4 and status.next_utc == _NOW.replace(hour=14)
    options["now_utc"] = _NOW + timedelta(minutes=5)
    assert budget.claim_analysis("slow", request_count=2, **options).reason == "duplicate"
    assert budget.claim_analysis("new", request_count=2, **options).reason == "scheduled"
    assert budget.claim_news(_request(), **options).status is AutoNewsReservation.RESERVED


def test_no_schedule_protects_first_comparison_only_if_automatic_plans_enabled(tmp_path):
    store = SQLiteStore(tmp_path / "unscheduled.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    options = dict(max_requests_per_day=2, now_utc=_NOW)
    priority = AutomaticMarketNewsBudget(journal, priority_hours_utc=())
    assert priority.claim_news(_request(), **options).reason == "reserved_for_plans"
    assert priority.status(**options, request_count=2).reason == "ready"
    assert AutomaticMarketNewsBudget(journal).reserve(_request(), **options) == "reserved"
