"""Optional, bounded observations from X API v2 Recent Search."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_watch import WatchItem, WatchResult, WatchSource

X_WATCH_SOURCE_ID = "x-recent-posts"
X_WATCH_INTERVAL_SECONDS = 300
X_WATCH_REQUEST_LIMIT = 12
_RECENT_SEARCH_URL = "https://api.x.com/2/tweets/search/recent"
_PAGE_SIZE = 10
_LOOKBACK = timedelta(minutes=15)
_INDEXING_DELAY = timedelta(seconds=30)
_MAX_RESPONSE_BYTES = 256 * 1024
_TIMEOUT_SECONDS = 8.0
_POST_ID = re.compile(r"[1-9][0-9]{0,18}")
_POST_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")
_BEARER = re.compile(r"[A-Za-z0-9._~+/%=-]{1,4096}")

XFetcher = Callable[[str, Mapping[str, str], float, int], bytes]


@dataclass(frozen=True)
class _Author:
    handle: str
    name: str
    category: ContextCategory


_AUTHORS = {
    "25073877": _Author("realDonaldTrump", "Donald Trump", ContextCategory.GEOPOLITICAL),
    "44196397": _Author("elonmusk", "Elon Musk", ContextCategory.OTHER),
}
_QUERY = "(from:realDonaldTrump OR from:elonmusk) -is:retweet -is:reply -is:quote -is:nullcast"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


def _fetch_recent_page(
    url: str, headers: Mapping[str, str], timeout: float, maximum_bytes: int
) -> bytes:
    request = Request(url, headers=dict(headers), method="GET")
    opener = build_opener(_NoRedirect())
    with opener.open(request, timeout=timeout) as response:
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("unexpected X API response")
        return response.read(maximum_bytes + 1)


def x_market_watch_source(
    bearer_token: str, *, fetcher: XFetcher = _fetch_recent_page
) -> WatchSource:
    """Use at most one page per poll and 12 outbound attempts per source instance."""
    token = bearer_token.strip()
    lock = Lock()
    used = 0
    last_attempt: datetime | None = None
    blocked: WatchResult | None = None

    def poll(now: datetime) -> WatchResult:
        nonlocal used, last_attempt, blocked
        if _BEARER.fullmatch(token) is None:
            return WatchResult((), status="disabled", detail="x_token_missing")
        if now.tzinfo is None or now.utcoffset() != timedelta():
            return WatchResult((), status="unavailable", detail="x_clock_invalid")

        with lock:
            if blocked is not None:
                return blocked
            if used >= X_WATCH_REQUEST_LIMIT:
                return WatchResult((), status="quota", detail="x_budget_exhausted")
            if last_attempt is not None and now - last_attempt < timedelta(
                seconds=X_WATCH_INTERVAL_SECONDS
            ):
                return WatchResult((), status="quota", detail="x_poll_too_soon")
            used += 1
            last_attempt = now

        end = now.replace(microsecond=0) - _INDEXING_DELAY
        start = end - _LOOKBACK
        request_url = _recent_search_url(start, end)
        try:
            body = fetcher(
                request_url,
                {"Authorization": f"Bearer {token}", "Accept": "application/json"},
                _TIMEOUT_SECONDS,
                _MAX_RESPONSE_BYTES,
            )
        except HTTPError as exc:
            exc.close()
            result = _http_failure(exc.code)
            if exc.code in (401, 402, 403, 429):
                with lock:
                    blocked = result
            return result
        except OSError:
            return WatchResult((), status="unavailable", detail="x_network_error")
        except Exception:
            return WatchResult((), status="unavailable", detail="x_request_failed")
        try:
            if not isinstance(body, bytes) or len(body) > _MAX_RESPONSE_BYTES:
                raise ValueError("invalid X API payload")
            return _read_page(json.loads(body), start, end, now, token)
        except (ValueError, RecursionError):
            return WatchResult((), status="unavailable", detail="x_response_invalid")

    return WatchSource(
        X_WATCH_SOURCE_ID,
        "X · Trump et Musk",
        "discovery",
        X_WATCH_INTERVAL_SECONDS,
        poll,
        uses_credits=True,
    )


def _recent_search_url(start: datetime, end: datetime) -> str:
    # The current endpoint OpenAPI uses post.fields; author_id is supplied by its expansion.
    query = urlencode(
        {
            "query": _QUERY,
            "start_time": start.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "end_time": end.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "max_results": _PAGE_SIZE,
            "sort_order": "recency",
            "post.fields": "id,text,created_at,conversation_id,withheld",
            "expansions": "author_id",
            "user.fields": "id,username,protected,parody",
        }
    )
    return f"{_RECENT_SEARCH_URL}?{query}"


def _http_failure(status: int) -> WatchResult:
    if status == 429:
        return WatchResult((), status="quota", detail="x_rate_limited")
    if status in (401, 402, 403):
        return WatchResult((), status="unavailable", detail="x_access_denied")
    return WatchResult((), status="unavailable", detail="x_request_failed")


def _read_page(
    body: object, start: datetime, end: datetime, now: datetime, token: str
) -> WatchResult:
    if not isinstance(body, dict) or not isinstance(meta := body.get("meta"), dict):
        raise ValueError("missing X search metadata")
    count = meta.get("result_count")
    rows = body.get("data", [])
    if (
        type(count) is not int
        or not isinstance(rows, list)
        or count != len(rows)
        or count > _PAGE_SIZE
    ):
        raise ValueError("inconsistent X search page")

    authors = _verified_authors(body.get("includes"))
    items = {}
    for row in rows:
        if (
            isinstance(row, dict)
            and isinstance(raw_text := row.get("text"), str)
            and token in raw_text
        ):
            continue
        if item := _read_post(row, authors, start, end, now):
            items[item.item_id] = item
    if meta.get("next_token") or body.get("errors") or len(items) != count:
        return WatchResult(tuple(items.values()), status="partial", detail="x_page_incomplete")
    return WatchResult(tuple(items.values()))


def _verified_authors(includes: object) -> dict[str, _Author]:
    if not isinstance(includes, dict) or not isinstance(users := includes.get("users"), list):
        return {}
    attestations: dict[str, _Author] = {}
    seen: set[str] = set()
    for row in users:
        if not isinstance(row, dict) or not isinstance(author_id := row.get("id"), str):
            continue
        author = _AUTHORS.get(author_id)
        if author is None:
            continue
        if author_id in seen:
            # Multiple expansions for one ID cannot establish an unambiguous username.
            attestations.pop(author_id, None)
            continue
        seen.add(author_id)
        handle = row.get("username")
        if (
            isinstance(handle, str)
            and handle.lower() == author.handle.lower()
            and (row.get("protected") is None or row.get("protected") is False)
            and (row.get("parody") is None or row.get("parody") is False)
        ):
            attestations[author_id] = author
    return attestations


def _read_post(
    row: object, authors: dict[str, _Author], start: datetime, end: datetime, now: datetime
) -> WatchItem | None:
    if not isinstance(row, dict) or not isinstance(author_id := row.get("author_id"), str):
        return None
    author, post_id = authors.get(author_id), row.get("id")
    if (
        author is None
        or not isinstance(post_id, str)
        or _POST_ID.fullmatch(post_id) is None
        or row.get("conversation_id") != post_id
        or row.get("in_reply_to_user_id") is not None
        or row.get("referenced_posts")
        or row.get("referenced_tweets")
        or row.get("withheld")
    ):
        return None
    raw_time, raw_text = row.get("created_at"), row.get("text")
    if (
        not isinstance(raw_time, str)
        or _POST_TIME.fullmatch(raw_time) is None
        or not isinstance(raw_text, str)
    ):
        return None
    try:
        published = datetime.fromisoformat(raw_time)
    except ValueError:
        return None
    title = " ".join(raw_text.split())
    if not start <= published < end or not title or title.upper().startswith("RT @"):
        return None
    if len(title) > 250:
        title = f"{title[:249].rstrip()}…"
    url = f"https://x.com/{author.handle}/status/{post_id}"
    return WatchItem(
        item_id=sha256(url.encode()).hexdigest(),
        title=title,
        source="x.com",
        source_url=url,
        category=author.category,
        observed_at_utc=now,
        published_at_utc=published,
        verification="original_link",
        author=author.name,
        tags=(
            "discovery:x_api_v2",
            "publication_time:reported",
            f"subject:{author.handle.lower()}",
        ),
    )
