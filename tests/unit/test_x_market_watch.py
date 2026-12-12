"""Offline fixtures for opt-in X Recent Search."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPSHandler, ProxyHandler
from urllib.response import addinfourl

import pytest

from trading_ig_assistant.adapters import x_market_watch
from trading_ig_assistant.adapters.x_market_watch import (
    X_WATCH_INTERVAL_SECONDS,
    X_WATCH_REQUEST_LIMIT,
    X_WATCH_SOURCE_ID,
    x_market_watch_source,
)
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_watch_service import MarketWatchService

NOW = datetime(2026, 12, 12, 14, 5, tzinfo=UTC)
TOKEN = "fixture-not-an-actual-token"
TRUMP = {"id": "25073877", "username": "realDonaldTrump", "protected": False, "parody": False}
MUSK = {"id": "44196397", "username": "elonmusk", "protected": False, "parody": False}


def post(post_id="103", author=TRUMP, **fields):
    return {
        "id": post_id,
        "conversation_id": post_id,
        "author_id": author["id"],
        "created_at": "2026-12-12T14:04:03.250Z",
        "text": "A public fixture\nwith a factual statement.",
        **fields,
    }


def page(*posts, includes=(TRUMP, MUSK), next_token=None):
    result = {"meta": {"result_count": len(posts)}}
    if next_token is not None:
        result["meta"]["next_token"] = next_token
    if posts:
        result.update(data=list(posts), includes={"users": list(includes)})
    return json.dumps(result).encode()


class Fetcher:
    def __init__(self, value):
        self.value = value
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append((url, headers, timeout, max_bytes))
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def test_exact_query_and_author_binding_use_only_canonical_direct_links():
    fetcher = Fetcher(page(post(), post("104", MUSK)))
    source = x_market_watch_source(TOKEN, fetcher=fetcher)
    assert source.source_id == X_WATCH_SOURCE_ID and source.kind == "discovery"
    assert source.uses_credits and source.interval_seconds == X_WATCH_INTERVAL_SECONDS
    assert not fetcher.calls

    result = source.poll(NOW)

    assert result.status == "available" and result.credits == 0
    assert [(row.author, row.source_url) for row in result.items] == [
        ("Donald Trump", "https://x.com/realDonaldTrump/status/103"),
        ("Elon Musk", "https://x.com/elonmusk/status/104"),
    ]
    assert {row.verification for row in result.items} == {"original_link"}
    assert all(not row.markets and row.observed_at_utc == NOW for row in result.items)
    assert result.items[0].published_at_utc == datetime(2026, 12, 12, 14, 4, 3, 250000, tzinfo=UTC)
    assert result.items[0].title == "A public fixture with a factual statement."

    ((url, headers, timeout, max_bytes),) = fetcher.calls
    assert (urlsplit(url).netloc, urlsplit(url).path) == ("api.x.com", "/2/tweets/search/recent")
    assert TOKEN not in url and TOKEN not in repr(source) and TOKEN not in repr(result)
    assert headers == {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json"}
    assert 0 < timeout <= 10 and 0 < max_bytes <= 256 * 1024
    assert parse_qs(urlsplit(url).query) == {
        "query": [
            "(from:realDonaldTrump OR from:elonmusk) -is:retweet -is:reply -is:quote -is:nullcast",
        ],
        "start_time": ["2026-12-12T13:49:30Z"],
        "end_time": ["2026-12-12T14:04:30Z"],
        "max_results": ["10"],
        "sort_order": ["recency"],
        "post.fields": ["id,text,created_at,conversation_id,withheld"],
        "expansions": ["author_id"],
        "user.fields": ["id,username,protected,parody"],
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"author_id": "600"},
        {"author_id": None},
        {"conversation_id": "123"},
        {"referenced_posts": [{"type": "quoted", "id": "883"}]},
        {"referenced_tweets": [{"type": "retweeted", "id": "883"}]},
        {"in_reply_to_user_id": "123"},
        {"withheld": {"scope": "post"}},
        {"created_at": "2026-12-12T14:04:03"},
        {"created_at": "2026-12-12T14:05:03Z"},
        {"created_at": "2026-12-12T13:48:00Z"},
        {"created_at": "2026-02-31T14:04:03Z"},
        {"text": "RT @thirdparty a repost"},
        {"text": f"{TOKEN} never belongs in a post title"},
    ],
)
def test_unqualified_posts_never_become_observations(fields):
    source = x_market_watch_source(TOKEN, fetcher=Fetcher(page(post(**fields))))

    result = source.poll(NOW)

    assert (result.items, result.status, result.detail) == ((), "partial", "x_page_incomplete")


@pytest.mark.parametrize(
    "includes",
    [
        (),
        (TRUMP | {"username": "parodyTrump"},),
        (TRUMP | {"protected": True},),
        (TRUMP | {"parody": True},),
        (TRUMP, TRUMP | {"username": "another-name"}),
        (TRUMP | {"id": "444444"},),
    ],
)
def test_id_and_username_must_match_one_public_author_expansion(includes):
    source = x_market_watch_source(TOKEN, fetcher=Fetcher(page(post(), includes=includes)))

    result = source.poll(NOW)

    assert result.status == "partial" and not result.items


def test_search_does_not_follow_pagination_and_does_not_claim_complete_coverage():
    fetcher = Fetcher(page(post(), next_token=TOKEN))

    result = x_market_watch_source(TOKEN, fetcher=fetcher).poll(NOW)

    assert len(fetcher.calls) == len(result.items) == 1
    assert result.status == "partial" and result.detail == "x_page_incomplete"
    assert TOKEN not in repr(result)


def test_paid_x_source_stays_idle_in_public_watch_and_deduplicates_receipts(tmp_path):
    fetcher = Fetcher(page(post()))
    source = x_market_watch_source(TOKEN, fetcher=fetcher)
    store = SQLiteStore(tmp_path / "x-watch.sqlite3")
    store.initialize()
    current_time = NOW
    service = MarketWatchService((source,), JournalEventRepository(store), now=lambda: current_time)

    service.collect(discovery_enabled=False, cancelled=lambda: False)
    assert not fetcher.calls
    service.collect(discovery_enabled=True, cancelled=lambda: False)
    current_time += timedelta(minutes=5)
    service.collect(discovery_enabled=True, cancelled=lambda: False)

    snapshot = service.snapshot(running=True, busy=False, discovery_enabled=True)
    assert len(snapshot.events) == 1 and len(fetcher.calls) == 2
    assert snapshot.events[0].source_url == "https://x.com/realDonaldTrump/status/103"


@pytest.mark.parametrize(
    "body",
    [
        b"{not json}",
        b"{}",
        b'{"meta":{"result_count":false}}',
        b'{"meta":{"result_count":1}}',
        b"x" * (256 * 1024 + 1),
    ],
)
def test_invalid_or_unbounded_payload_has_only_a_fixed_failure_code(body):
    result = x_market_watch_source(TOKEN, fetcher=Fetcher(body)).poll(NOW)

    assert (result.items, result.status, result.detail) == ((), "unavailable", "x_response_invalid")


def test_cadence_and_budget_count_every_attempt_even_on_failure():
    fetcher = Fetcher(OSError(f"may contain {TOKEN}"))
    source = x_market_watch_source(TOKEN, fetcher=fetcher)
    interval = timedelta(seconds=X_WATCH_INTERVAL_SECONDS)

    for index in range(X_WATCH_REQUEST_LIMIT):
        result = source.poll(NOW + index * interval)
        assert result.detail == "x_network_error" and TOKEN not in repr(result)
        if index + 1 < X_WATCH_REQUEST_LIMIT:
            assert source.poll(NOW + index * interval + timedelta(seconds=1)).detail == (
                "x_poll_too_soon"
            )
    assert source.poll(NOW + timedelta(days=1)).detail == "x_budget_exhausted"
    assert len(fetcher.calls) == X_WATCH_REQUEST_LIMIT


@pytest.mark.parametrize(
    ("code", "status", "detail"),
    [
        (401, "unavailable", "x_access_denied"),
        (402, "unavailable", "x_access_denied"),
        (403, "unavailable", "x_access_denied"),
        (429, "quota", "x_rate_limited"),
    ],
)
def test_remote_access_or_quota_error_does_not_poll_again(code, status, detail):
    fetcher = Fetcher(HTTPError(f"https://example.invalid/{TOKEN}", code, TOKEN, None, None))
    source = x_market_watch_source(TOKEN, fetcher=fetcher)

    first = source.poll(NOW)

    assert (first.status, first.detail) == (status, detail)
    assert source.poll(NOW + timedelta(minutes=5)) == first
    assert TOKEN not in repr(first) and len(fetcher.calls) == 1


@pytest.mark.parametrize("token", ["", " ", "Bearer example", "inject\r\nX-Fake: field"])
def test_missing_or_malformed_token_never_contacts_x(token):
    fetcher = Fetcher(page())
    result = x_market_watch_source(token, fetcher=fetcher).poll(NOW)

    assert result.status == "disabled" and result.detail == "x_token_missing"
    assert not fetcher.calls


def test_default_transport_never_forwards_bearer_on_redirect(monkeypatch, caplog):
    calls = []
    real_build_opener = x_market_watch.build_opener

    class OfflineHttps(HTTPSHandler):
        def https_open(self, request):
            calls.append(request.full_url)
            headers = Message()
            headers["Location"] = "https://different.example/"
            response = addinfourl(io.BytesIO(TOKEN.encode()), headers, request.full_url, 302)
            response.msg = "Found"
            return response

    monkeypatch.setattr(
        x_market_watch,
        "build_opener",
        lambda *handlers: real_build_opener(ProxyHandler({}), OfflineHttps(), *handlers),
    )

    outcome = x_market_watch_source(TOKEN).poll(NOW)

    assert len(calls) == 1 and urlsplit(calls[0]).hostname == "api.x.com"
    assert outcome.status == "unavailable" and outcome.detail == "x_request_failed"
    assert TOKEN not in repr(outcome) and TOKEN not in caplog.text
