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
