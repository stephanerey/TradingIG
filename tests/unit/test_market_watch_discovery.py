from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

from trading_ig_assistant.adapters.gdelt_news import (
    GdeltHttpResponse,
    GdeltNewsProvider,
)
from trading_ig_assistant.adapters.market_watch_discovery import market_watch_discovery_sources
from trading_ig_assistant.adapters.tavily_news import (
    TavilyHttpResponse,
    TavilyNewsConfig,
    TavilyNewsError,
    TavilyNewsProvider,
)
from trading_ig_assistant.domain.market_intelligence import ResearchQuotaState
from trading_ig_assistant.services.research_quota_service import (
    ResearchQuotaManager,
    ResearchQuotaPolicy,
)

NOW = datetime(2026, 12, 8, 16, tzinfo=UTC)
EARLIER = NOW.replace(hour=15)


class _MemoryQuotaStore:
    def __init__(self) -> None:
        self.state: ResearchQuotaState | None = None

    def load(self) -> ResearchQuotaState | None:
        return self.state

    def save(self, state: ResearchQuotaState) -> None:
        self.state = state


def _article(title: str, url: str, *, dated: bool = True) -> dict:
    article = {"title": title, "url": url, "content": "Transient text must not be stored"}
    if dated:
        article["published_date"] = EARLIER.isoformat()
    return article


def test_tavily_differentiates_original_links_from_press_and_unrelated_social_results() -> None:
    requests = []

    def transport(url, _headers, body, _timeout, _max_bytes):
        requests.append(json.loads(body))
        payload = {
            "results": [
                _article("A direct result", "https://truthsocial.com/@realDonaldTrump/posts/12?x=y"),
                _article(
                    "An alternate result",
                    "https://truthsocial.com/users/realdonaldtrump/statuses/12",
                    dated=False,
                ),
                _article("On X", "https://twitter.com/realDonaldTrump/status/34?s=20", dated=False),
                _article("Donald Trump on tariffs", "https://news.example/press"),
                _article("Donald Trump visits his golf club", "https://news.example/golf"),
                _article("President Trump statement", "https://x.com/Impostor/status/12"),
                _article("Donald Trump lookalike link", "https://user@x.com/realDonaldTrump/status/99"),
                _article("Elon Musk on X", "https://x.com/elonmusk/status/36"),
                _article("Completely unrelated news", "https://news.example/out"),
            ],
            "usage": {"credits": 1},
        }
        return TavilyHttpResponse(json.dumps(payload).encode(), url, "application/json")

    provider = TavilyNewsProvider(TavilyNewsConfig(api_key="placeholder"), transport=transport)
    quota = ResearchQuotaManager(_MemoryQuotaStore())
    trump, musk = market_watch_discovery_sources(
        tavily_provider_reader=lambda: provider, quota_manager=quota
    )

    result = trump.poll(NOW)

    assert trump.uses_credits and musk.uses_credits
    assert trump.interval_seconds == musk.interval_seconds == 3_600
    assert len(requests) == 1 and "realDonaldTrump" in requests[0]["query"]
    assert requests[0]["search_depth"] == "basic" and not requests[0]["include_raw_content"]
    assert result.status == "available" and result.credits == 1
    assert quota.inspect(now_utc=NOW).used_credits == 1
    by_url = {item.source_url: item for item in result.items}
    truth = by_url["https://truthsocial.com/@realDonaldTrump/posts/12"]
    twitter = by_url["https://x.com/realDonaldTrump/status/34"]
    press = by_url["https://news.example/press"]
    assert len(by_url) == 3
    assert truth.verification == "original_link" and truth.author == "Donald Trump"
    assert truth.published_at_utc is None and "publication_time:provider_estimate" in truth.tags
    assert twitter.verification == "original_link" and twitter.published_at_utc is None
    assert "publication_time:unknown" in twitter.tags
    assert press.verification == "unconfirmed" and press.author is None
    assert press.published_at_utc is None and "publication_time:provider_estimate" in press.tags
    assert "Transient text" not in repr(result)

    result = musk.poll(NOW)
    assert "elonmusk" in requests[-1]["query"]
    assert [(item.source_url, item.author) for item in result.items] == [
        ("https://x.com/elonmusk/status/36", "Elon Musk"),
    ]


def test_background_tavily_preserves_urgent_reserve_and_accounts_for_unknown_failures() -> None:
    calls = []

    def transport(*_args):
        calls.append(True)
        raise TavilyNewsError("sensitive response content", reason_code="TAVILY_NETWORK_ERROR")

    provider = TavilyNewsProvider(TavilyNewsConfig(api_key="placeholder"), transport=transport)
    quota = ResearchQuotaManager(
        _MemoryQuotaStore(), ResearchQuotaPolicy(planned_budget=1, hard_limit=2)
    )
    trump, musk = market_watch_discovery_sources(
        tavily_provider_reader=lambda: provider, quota_manager=quota
    )

    result = trump.poll(NOW)
    denied = musk.poll(NOW)

    assert result.status == "unavailable" and result.detail == "TAVILY_NETWORK_ERROR"
    assert result.credits == 1 and not result.items
    assert denied.status == "quota" and denied.detail == "TAVILY_PLANNED_BUDGET_REACHED"
    assert denied.credits == 0 and not denied.items
    assert len(calls) == 1 and quota.inspect(now_utc=NOW).remaining_credits == 1


def test_gdelt_discovery_uses_no_credits_and_does_not_invent_publication_time() -> None:
    calls = []

    def transport(url, *_args):
        calls.append(parse_qs(urlsplit(url).query))
        payload = {"articles": [{
            "title": "Trade restrictions reported",
            "url": "https://news.example/report",
            "seendate": "20261208T150000Z",
        }]}
        return GdeltHttpResponse(json.dumps(payload).encode(), url, "application/json")

    gdelt = GdeltNewsProvider(transport=transport)
    store = _MemoryQuotaStore()
    trump, _musk, geopolitics = market_watch_discovery_sources(
        tavily_provider_reader=lambda: None,
        quota_manager=ResearchQuotaManager(store),
        gdelt_provider_reader=lambda: gdelt,
    )

    disabled = trump.poll(NOW)
    result = geopolitics.poll(NOW)

    assert disabled.status == "disabled" and not store.state
    assert not geopolitics.uses_credits and geopolitics.interval_seconds == 1_800
    assert calls[0]["maxrecords"] == ["10"] and calls[0]["query"][0].startswith("(")
    assert result.credits == 0 and result.status == "available"
    assert len(result.items) == 1
    assert result.items[0].observed_at_utc == NOW
    assert result.items[0].published_at_utc is None
    assert "publication_time:unknown" in result.items[0].tags
    assert result.items[0].verification == "unconfirmed"
