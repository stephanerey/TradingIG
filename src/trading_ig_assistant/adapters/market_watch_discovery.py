"""Bounded metadata discovery for the observation-only market watch."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256
from typing import TYPE_CHECKING
from urllib.parse import SplitResult, urlsplit

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_intelligence import (
    IntelligenceNewsRecord,
    IntelligenceProviderKind,
    IntelligenceProviderResult,
    NewsSearchRequest,
    PublicationTimeStatus,
    ResearchTrigger,
)
from trading_ig_assistant.domain.market_watch import WatchItem, WatchResult, WatchSource

if TYPE_CHECKING:
    from trading_ig_assistant.services.market_intelligence_runtime import QueryNewsProvider
    from trading_ig_assistant.services.research_quota_service import ResearchQuotaManager


ProviderReader = Callable[[], "QueryNewsProvider | None"]
_X_HOSTS = frozenset({"x.com", "www.x.com", "twitter.com", "www.twitter.com"})
_TRUTH_HOSTS = frozenset({"truthsocial.com", "www.truthsocial.com"})
_MARKET_TOPIC = re.compile(
    r"\b(?:tariffs?|sanctions?|oil|energy|exports?|trade|stocks?|tesla|markets?|"
    r"regulat\w+|interest rates?|federal reserve|futures)\b",
    re.IGNORECASE,
)
_SAFE_PROVIDER_REASONS = {
    IntelligenceProviderKind.TAVILY: frozenset({
        "TAVILY_HTTP_ERROR", "TAVILY_NETWORK_ERROR", "TAVILY_QUOTA_EXHAUSTED",
    }),
    IntelligenceProviderKind.GDELT: frozenset({
        "GDELT_HTTP_ERROR", "GDELT_NETWORK_ERROR", "GDELT_RATE_LIMITED",
    }),
}


@dataclass(frozen=True)
class _Subject:
    source_id: str
    name: str
    handle: str
    headline_match: re.Pattern[str]
    request: NewsSearchRequest
    truth_social: bool = False


_SUBJECTS = (
    _Subject(
        source_id="tavily-trump",
        name="Donald Trump",
        handle="realDonaldTrump",
        headline_match=re.compile(r"\b(?:Donald(?:\s+J\.?\s+|\s+)Trump|President Trump)\b", re.I),
        request=NewsSearchRequest(
            "Donald Trump realDonaldTrump latest Truth Social or X posts and named reporting "
            "on Trump statements about trade tariffs, sanctions, energy or financial markets",
            ContextCategory.GEOPOLITICAL,
        ),
        truth_social=True,
    ),
    _Subject(
        source_id="tavily-musk",
        name="Elon Musk",
        handle="elonmusk",
        headline_match=re.compile(r"\bElon\s+Musk\b", re.I),
        request=NewsSearchRequest(
            "Elon Musk elonmusk latest X posts and named reporting on Musk statements "
            "affecting stocks, Tesla, energy, regulation or financial markets",
            ContextCategory.OTHER,
        ),
    ),
)
_GDELT_REQUEST = NewsSearchRequest(
    '(sanctions OR tariffs OR "shipping disruption" OR "oil supply" OR "export controls")',
    ContextCategory.GEOPOLITICAL,
    recent_window=timedelta(hours=6),
)


def market_watch_discovery_sources(
    *,
    tavily_provider_reader: ProviderReader,
    quota_manager: ResearchQuotaManager,
    gdelt_provider_reader: ProviderReader | None = None,
) -> tuple[WatchSource, ...]:
    sources = tuple(
        WatchSource(
            source_id=subject.source_id,
            name=f"{subject.name} · Tavily",
            kind="tavily",
            interval_seconds=3_600,
            poll=partial(_poll_subject, subject, tavily_provider_reader, quota_manager),
            uses_credits=True,
        )
        for subject in _SUBJECTS
    )
    if gdelt_provider_reader is not None:
        sources += (WatchSource(
            source_id="gdelt-geopolitics",
            name="GDELT · Géopolitique",
            kind="discovery",
            interval_seconds=1_800,
            poll=partial(_poll_gdelt, gdelt_provider_reader),
        ),)
    return sources


def _poll_subject(
    subject: _Subject,
    provider_reader: ProviderReader,
    quota: ResearchQuotaManager,
    as_of_utc: datetime,
) -> WatchResult:
    provider = provider_reader()
    if provider is None:
        return WatchResult((), status="disabled", detail="TAVILY_PROVIDER_DISABLED")
    try:
        reservation = quota.reserve(trigger=ResearchTrigger.SCHEDULED, now_utc=as_of_utc)
    except (OSError, ValueError):
        return WatchResult((), status="unavailable", detail="TAVILY_QUOTA_STORE_UNAVAILABLE")
    if not reservation.allowed:
        return WatchResult((), status="quota", detail=reservation.reason_code)

    try:
        result = provider.search_news(subject.request, as_of_utc=as_of_utc)
    except Exception as exc:
        return _provider_failure(
            IntelligenceProviderKind.TAVILY, exc, credits=reservation.reserved_credits
        )
    if result.provider_kind is not IntelligenceProviderKind.TAVILY or result.usage is None:
        return WatchResult(
            (), credits=reservation.reserved_credits, status="unavailable",
            detail="TAVILY_USAGE_UNVERIFIED",
        )
    credits = result.usage.credits
    try:
        quota.reconcile(
            reserved_credits=reservation.reserved_credits,
            actual_credits=credits,
            now_utc=as_of_utc,
        )
    except (OSError, ValueError):
        return WatchResult(
            (), credits=credits, status="unavailable", detail="TAVILY_QUOTA_STORE_UNAVAILABLE"
        )
    return WatchResult(_watch_items(result, subject=subject), credits=credits)


def _poll_gdelt(provider_reader: ProviderReader, as_of_utc: datetime) -> WatchResult:
    provider = provider_reader()
    if provider is None:
        return WatchResult((), status="disabled", detail="GDELT_PROVIDER_DISABLED")
    try:
        result = provider.search_news(_GDELT_REQUEST, as_of_utc=as_of_utc)
    except Exception as exc:
        return _provider_failure(IntelligenceProviderKind.GDELT, exc)
    if result.provider_kind is not IntelligenceProviderKind.GDELT:
        return WatchResult((), status="unavailable", detail="GDELT_PROVIDER_ERROR")
    return WatchResult(_watch_items(result))


def _provider_failure(
    provider_kind: IntelligenceProviderKind, error: Exception, *, credits: int = 0
) -> WatchResult:
    reason = getattr(error, "reason_code", None)
    if not isinstance(reason, str) or reason not in _SAFE_PROVIDER_REASONS[provider_kind]:
        reason = f"{provider_kind.value.upper()}_PROVIDER_ERROR"
    return WatchResult(
        (),
        credits=credits,
        status="quota" if reason == "TAVILY_QUOTA_EXHAUSTED" else "unavailable",
        detail=reason,
    )


def _watch_items(
    result: IntelligenceProviderResult, *, subject: _Subject | None = None
) -> tuple[WatchItem, ...]:
    items: dict[str, WatchItem] = {}
    for record in result.records:
        item = _watch_item(record, subject)
        if item is not None:
            previous = items.get(item.item_id)
            if previous is None or (
                previous.published_at_utc is None
                and (
                    item.published_at_utc is not None
                    or "publication_time:unknown" in previous.tags
                )
            ):
                items[item.item_id] = item
    return tuple(items.values())


def _watch_item(record: IntelligenceNewsRecord, subject: _Subject | None) -> WatchItem | None:
    news = record.news
    link = _public_https_url(news.source_url)
    if link is None or link.hostname is None:
        return None
    host = link.hostname.lower()
    original = _original_post(link, subject) if subject is not None else None
    if subject is not None and original is None:
        if (
            host in (_X_HOSTS | _TRUTH_HOSTS)
            or not subject.headline_match.search(news.headline)
            or not _MARKET_TOPIC.search(news.headline)
        ):
            return None

    url = original or link._replace(fragment="").geturl()
    # GDELT DOC reports indexing time, not the publisher's date.
    publication_status = (
        PublicationTimeStatus.UNKNOWN
        if record.provider_kind is IntelligenceProviderKind.GDELT
        else record.publication_time_status
    )
    tags = (
        f"discovery:{record.provider_kind.value}",
        f"publication_time:{publication_status.value}",
    )
    if subject is not None:
        tags += (f"subject:{subject.handle.lower()}",)
    return WatchItem(
        item_id=sha256(url.encode("utf-8")).hexdigest(),
        title=news.headline,
        source=urlsplit(url).hostname or host,
        source_url=url,
        category=news.category,
        observed_at_utc=news.observed_at_utc,
        published_at_utc=(
            news.published_at_utc if publication_status is PublicationTimeStatus.REPORTED else None
        ),
        verification="original_link" if original else "unconfirmed",
        tags=tags,
        author=subject.name if original and subject is not None else None,
    )


def _public_https_url(value: str | None) -> SplitResult | None:
    if not value or len(value) > 2_048 or any(char.isspace() or ord(char) < 32 for char in value):
        return None
    try:
        url = urlsplit(value)
        if (
            url.scheme != "https" or url.hostname is None or url.port not in (443, None)
            or url.username is not None or url.password is not None
        ):
            return None
    except ValueError:
        return None
    return url


def _original_post(link: SplitResult, subject: _Subject) -> str | None:
    pattern = r"([0-9]{1,24})/?"
    path = link.path.lower()
    handle = subject.handle.lower()
    if link.hostname in _X_HOSTS:
        match = re.fullmatch(f"/{handle}/status/{pattern}", path)
        if match is not None:
            return f"https://x.com/{subject.handle}/status/{match[1]}"
    if subject.truth_social and link.hostname in _TRUTH_HOSTS:
        match = re.fullmatch(f"(?:/@{handle}/posts/|/users/{handle}/statuses/){pattern}", path)
        if match is not None:
            return f"https://truthsocial.com/@{subject.handle}/posts/{match[1]}"
    return None
