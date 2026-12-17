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
