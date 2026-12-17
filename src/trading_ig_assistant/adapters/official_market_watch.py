"""Read official headlines and publication calendars for the observation watch."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
from unicodedata import combining, normalize
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from trading_ig_assistant.adapters.eurostat_gdp import eurostat_fr_gdp_source
from trading_ig_assistant.adapters.official_rss_news import (
    FetchedDocument,
    OfficialRssNewsProvider,
    RssFeedConfig,
    RssFetcher,
    ecb_press_news_provider,
    federal_reserve_monetary_news_provider,
)
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_watch import (
    EIA_CALENDAR_REFERENCE,
    EIA_CALENDAR_SOURCE,
    EIA_EXCEPTION_TAG,
    EIA_REPORT_TITLE,
    EIA_STANDARD_TAG,
    EUROSTAT_CALENDAR_REFERENCE,
    EUROSTAT_STANDARD_RELEASE_TIME,
    EUROSTAT_STANDARD_RELEASES,
    EUROSTAT_STANDARD_TIME_TAG,
    FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED,
    WatchConsensus,
    WatchItem,
    WatchResult,
    WatchSource,
    WatchValue,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

BLS_CALENDAR_URL = "https://www.bls.gov/schedule/news_release/bls.ics"
BEA_CALENDAR_URL = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
BEA_NEWS_URL = "https://apps.bea.gov/rss/rss.xml"
CENSUS_INDICATORS_URL = "https://www.census.gov/economic-indicators/indicator.xml"
EUROSTAT_CALENDAR_URL = "https://ec.europa.eu/eurostat/o/calendars/eventsIcal?theme=0&category=2"
INSEE_CONJONCTURE_URL = "https://www.insee.fr/fr/flux/3"
_EUROSTAT_PORTLET = "estatsearchportlet_WAR_estatsearchportlet_INSTANCE_OaTpFrwlabNK"
EUROSTAT_EURO_INDICATORS_URL = (
    "https://ec.europa.eu/eurostat/web/main/news/euro-indicators"
    f"?p_p_id={_EUROSTAT_PORTLET}&p_p_lifecycle=2&p_p_state=normal&p_p_mode=view"
    "&p_p_resource_id=atom&p_p_cacheability=cacheLevelPage"
    f"&_{_EUROSTAT_PORTLET}_pageNumber=1&_{_EUROSTAT_PORTLET}_pageSize=11"
    f"&_{_EUROSTAT_PORTLET}_sort=lastUpdateDate&_{_EUROSTAT_PORTLET}_collection=CAT_PREREL"
)
BOE_NEWS_URL = "https://www.bankofengland.co.uk/rss/news"
BOJ_NEWS_URL = "https://www.boj.or.jp/en/rss/whatsnew.xml"
COUNCIL_NEWS_URL = "https://www.consilium.europa.eu/en/rss/pressreleases.ashx"
EIA_NEWS_URL = "https://www.eia.gov/rss/todayinenergy.xml"
WHITE_HOUSE_ACTIONS_URL = "https://www.whitehouse.gov/presidential-actions/feed/"
NBS_RELEASES_URL = "https://www.stats.gov.cn/english/PressRelease/"
_SPF_BASE = "https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/"
SPF_SURVEYS_URL = _SPF_BASE + "survey-of-professional-forecasters"
_SPF_PATH = re.compile(r"/surveys-and-data/real-time-data-research/spf-q([1-4])-(20\d{2})")
_NBS_PATH = re.compile(r"/english/PressRelease/\d{6}/t(\d{8})_\d+\.html")
_SPF_DATE = re.compile(r"\b(\d{1,2}) ([A-Z][a-z]{2}) ['’](\d{2})\b")
_ATOM = "{http://www.w3.org/2005/Atom}"
_EUROSTAT_INDICATORS = "eurostat-euro-indicators-atom"
_INSEE_CONJONCTURE = "insee-conjoncture-rss"
_BEA_NEWS = "bea-national-releases-rss"
_CENSUS_INDICATORS = "census-economic-indicators-rss"
_FED_HOST = "www.federalreserve.gov"
_FED_CALENDAR = f"https://{_FED_HOST}/newsevents"
_RSS_INTERVAL = 300
_PRIORITY_INTERVAL = 180
_CALENDAR_INTERVAL = 3_600
_TIMEOUT_SECONDS = 5.0
_MAX_DOCUMENT_BYTES = 500_000
_MAX_ITEMS = 50
_USER_AGENT = "TradingIG-context/0.1"
_EASTERN = "America/New_York"
_FOMC_STATEMENT = re.compile(r"/newsevents/pressreleases/monetary(\d{8})a\.htm")
_FOMC_DECISION = re.compile(
    r"\bthe (?:committee|federal open market committee) decided(?: today)? to "
    r"(raise|lower|maintain) (?:the )?target range for (?:the )?federal funds rate\b",
    re.IGNORECASE,
)
_FED_LOOKBACK = timedelta(days=7)
_FED_RETRY_DELAY = timedelta(minutes=15)
_BEA_RELEASE_PATH = re.compile(r"/news/\d{4}/[a-z0-9][a-z0-9-]*/?")
_BEA_GDP = re.compile(
    r"^(?:Gross Domestic Product|GDP)\b.*\b"
    r"(1st|2nd|3rd|4th|first|second|third|fourth) quarter (?:and year )?(\d{4})\b",
    re.IGNORECASE,
)
_BEA_NATIONAL_RELEASES = (
    "Personal Income and Outlays, ",
    "U.S. International Trade in Goods and Services, ",
    "U.S. International Transactions, ",
)
_BEA_REGIONAL = re.compile(r"\b(?:by (?:county|state|metropolitan area)|territories)\b", re.I)
_GDP_ANNUAL_RATE = re.compile(
    r"\AReal gross domestic product \(GDP\) (increased|decreased) at an annual rate of "
    r"(\d{1,2}(?:\.\d{1,3})?) percent in the "
    r"(first|second|third|fourth) quarter of (\d{4})\b",
    re.IGNORECASE,
)
_QUARTERS = {"1st": "first", "2nd": "second", "3rd": "third", "4th": "fourth"}
_QUARTER_NAMES = tuple(_QUARTERS.values())
_CENSUS_NATIONAL_SERIES = frozenset({
    "advance monthly sales for retail and food services",
    "manufacturers' shipments, inventories, and orders",
    "advance monthly manufacturers' shipments, inventories, and orders",
    "quarterly services survey",
})
_INDICATOR_TERMS = (
    (ContextCategory.GROWTH, ("gdp", "gross domestic product", "pib")),
    (
        ContextCategory.INFLATION,
        (
            "inflation",
            "consumer prices",
            "producer prices",
            "prix a la consommation",
            "prix de production",
            "ipch",
        ),
    ),
    (
        ContextCategory.EMPLOYMENT,
        ("employment", "unemployment", "chomage", "emploi salarie"),
    ),
    (
        ContextCategory.GROWTH,
        (
            "trade in goods",
            "retail trade",
            "industrial production",
            "services production",
            "production manufacturiere",
            "production industrielle",
            "production dans les services",
            "consommation des menages",
            "confiance des menages",
            "climat des affaires",
            "chiffre d affaires",
            "volume des ventes",
            "balance commerciale",
            "trade balance",
        ),
    ),
)
_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)


@dataclass(frozen=True)
class _Calendar:
    source_id: str
    name: str
    feed_url: str
    reference_url: str
    region: str = "us"
    date_only_zone: str | None = None


@dataclass(frozen=True)
class _ExtendedFeed:
    source_id: str
    name: str
    url: str
    category: ContextCategory
    tags: tuple[str, ...]
    use_update_time: bool = False
    upgrade_item_links: bool = False
    article_host: str | None = None
    interval_seconds: int = _RSS_INTERVAL


def official_market_watch_sources(*, fetcher: RssFetcher | None = None) -> tuple[WatchSource, ...]:
    fetch = fetcher or _fetch_document
    insee = OfficialRssNewsProvider(
        RssFeedConfig(
            provider_id=_INSEE_CONJONCTURE,
            feed_url=INSEE_CONJONCTURE_URL,
            source_name="Insee — Conjoncture",
            category=ContextCategory.OTHER,
            allowed_hosts=("www.insee.fr",),
            max_payload_bytes=_MAX_DOCUMENT_BYTES,
        ),
        fetcher=fetch,
    )
    boe = OfficialRssNewsProvider(
        RssFeedConfig(
            provider_id="boe-news-rss",
            feed_url=BOE_NEWS_URL,
            source_name="Bank of England",
            category=ContextCategory.CENTRAL_BANK,
            allowed_hosts=("www.bankofengland.co.uk",),
            max_payload_bytes=_MAX_DOCUMENT_BYTES,
        ),
        fetcher=fetch,
    )
    eia = OfficialRssNewsProvider(
        RssFeedConfig(
            provider_id="eia-today-in-energy",
            feed_url=EIA_NEWS_URL,
            source_name="U.S. Energy Information Administration",
            category=ContextCategory.ENERGY,
            allowed_hosts=("www.eia.gov",),
        ),
        fetcher=fetch,
    )
    white_house_actions = OfficialRssNewsProvider(
        RssFeedConfig(
            provider_id="white-house-presidential-actions",
            feed_url=WHITE_HOUSE_ACTIONS_URL,
            source_name="The White House — Presidential Actions",
            category=ContextCategory.OTHER,
            allowed_hosts=("www.whitehouse.gov",),
            max_payload_bytes=2_000_000,
        ),
        fetcher=fetch,
    )
    census = OfficialRssNewsProvider(
        RssFeedConfig(
            provider_id=_CENSUS_INDICATORS,
            feed_url=CENSUS_INDICATORS_URL,
            source_name="U.S. Census Bureau — Economic Indicators",
            category=ContextCategory.GROWTH,
            allowed_hosts=("www.census.gov",),
            max_payload_bytes=_MAX_DOCUMENT_BYTES,
        ),
        fetcher=fetch,
    )
    return (
        eurostat_fr_gdp_source(fetcher=fetch),
        _news_source(
            insee,
            "Insee — Conjoncture",
            tags=("france", "insee-conjoncture"),
            markets=(CanonicalUnderlyingId.FRANCE_40,),
            classify=_indicator_category,
            interval_seconds=_PRIORITY_INTERVAL,
        ),
        WatchSource(
            _EUROSTAT_INDICATORS,
            "Eurostat — Euro indicators news",
            "official",
            _PRIORITY_INTERVAL,
            lambda now: _poll_eurostat_indicators(fetch, now),
        ),
        _fed_monetary_source(fetch),
        _news_source(
            ecb_press_news_provider(fetcher=fetch), "European Central Bank",
            interval_seconds=_PRIORITY_INTERVAL,
        ),
        _news_source(boe, "Bank of England", tags=("europe", "uk")),
        _extended_source(
            _ExtendedFeed(
                "boj-news-rss",
                "Bank of Japan",
                BOJ_NEWS_URL,
                ContextCategory.CENTRAL_BANK,
                ("asia", "japan"),
                upgrade_item_links=True,
            ),
            fetch,
        ),
        _extended_source(
            _ExtendedFeed(
                "council-eu-press-rss",
                "Council of the European Union",
                COUNCIL_NEWS_URL,
                ContextCategory.GEOPOLITICAL,
                ("europe",),
                use_update_time=True,
            ),
            fetch,
        ),
        _news_source(
            eia, "U.S. Energy Information Administration", interval_seconds=_PRIORITY_INTERVAL
        ),
        _news_source(white_house_actions, "The White House — Presidential Actions", tags=("us",)),
        _extended_source(
            _ExtendedFeed(
                _BEA_NEWS,
                "U.S. Bureau of Economic Analysis — National Releases",
                BEA_NEWS_URL,
                ContextCategory.GROWTH,
                ("us", "national-macro-release", _BEA_NEWS),
                article_host="www.bea.gov",
                interval_seconds=_PRIORITY_INTERVAL,
            ),
            fetch,
            qualify=_qualify_bea_release,
        ),
        _news_source(
            census,
            "U.S. Census Bureau — Economic Indicators",
            tags=("us", "national-macro-release"),
            markets=(CanonicalUnderlyingId.US_TECH_100,),
            classify=_classify_census_release,
            interval_seconds=_PRIORITY_INTERVAL,
        ),
        WatchSource(
            "nbs-china-releases", "National Bureau of Statistics of China", "official",
            _RSS_INTERVAL, lambda now: _poll_nbs_releases(fetch, now),
        ),
        WatchSource(
            "philadelphia-fed-spf", "Philadelphia Fed — Survey of Professional Forecasters",
            "official", _CALENDAR_INTERVAL, lambda now: _poll_spf(fetch, now),
        ),
        WatchSource(
            EIA_CALENDAR_SOURCE, f"EIA — {EIA_REPORT_TITLE}", "calendar",
            _CALENDAR_INTERVAL, lambda now: _poll_eia_schedule(fetch, now),
        ),
        WatchSource(
            "fed-fomc-calendar",
            "Federal Reserve — FOMC",
            "calendar",
            _CALENDAR_INTERVAL,
            lambda now: _poll_fomc(fetch, now),
        ),
        _ics_source(
            _Calendar(
                "bls-release-calendar",
                "U.S. Bureau of Labor Statistics",
                BLS_CALENDAR_URL,
                "https://www.bls.gov/schedule/",
            ),
            fetch,
        ),
        _ics_source(
            _Calendar(
                "bea-release-calendar",
                "U.S. Bureau of Economic Analysis",
                BEA_CALENDAR_URL,
                "https://www.bea.gov/news/schedule",
            ),
            fetch,
        ),
        _ics_source(
            _Calendar(
                "eurostat-release-calendar",
                "Eurostat — Euro indicators",
                EUROSTAT_CALENDAR_URL,
                EUROSTAT_CALENDAR_REFERENCE,
                region="europe",
                date_only_zone="Europe/Luxembourg",
            ),
            fetch,
        ),
    )


def _news_source(
    provider: OfficialRssNewsProvider,
    name: str,
    *,
    tags: tuple[str, ...] = (),
    markets: tuple[CanonicalUnderlyingId, ...] = (),
    classify: Callable[[str], ContextCategory | None] | None = None,
    interval_seconds: int = _RSS_INTERVAL,
) -> WatchSource:
    def poll(now: datetime) -> WatchResult:
        rows = []
        items, rejected = provider.fetch_watch_news(as_of_utc=now)
        for item in items:
            category = classify(item.headline) if classify is not None else item.category
            if category is None:
                continue
            rows.append(
                WatchItem(
                    item_id=item.item_id,
                    title=item.headline,
                    source=item.source,
                    source_url=item.source_url,
                    category=category,
                    observed_at_utc=item.observed_at_utc,
                    published_at_utc=item.published_at_utc,
                    tags=(*item.tags, *tags),
                    markets=markets,
                )
            )
        return WatchResult(
            tuple(rows),
            status="partial" if rejected else "available",
            detail="invalid_feed_entries" if rejected else None,
        )

    return WatchSource(provider.provider_id, name, "official", interval_seconds, poll)


def _fed_monetary_source(fetch: RssFetcher) -> WatchSource:
    base = _news_source(
        federal_reserve_monetary_news_provider(fetcher=fetch), "Federal Reserve Board",
        interval_seconds=_PRIORITY_INTERVAL,
    )
    checked_item: str | None = None
    confirmed_action: str | None = None
    detail = "fed_statement_unconfirmed"
    retry_at: datetime | None = None

    def poll(now: datetime) -> WatchResult:
        nonlocal checked_item, confirmed_action, detail, retry_at
        result = base.poll(now)
        latest = next(
            ((item, url) for item in result.items if (url := _fed_statement_url(item, now))),
            None,
        )
        if latest is None:
            return result
        item, url = latest
        if item.item_id != checked_item or (retry_at is not None and now >= retry_at):
            checked_item = item.item_id
            detail = "fed_statement_unconfirmed"
            try:
                confirmed_action = _read_fed_decision(fetch, url)
            except OSError:
                confirmed_action = None
                detail = "fed_statement_unreachable"
            except ValueError:
                confirmed_action = None
            retry_at = now + _FED_RETRY_DELAY if confirmed_action is None else None
        if confirmed_action is None:
            return replace(result, status="partial", detail=detail)
        qualified = replace(item, tags=(*item.tags, f"fed-rate-action:{confirmed_action}"))
        return replace(
            result, items=tuple(qualified if row is item else row for row in result.items)
        )

    return replace(base, poll=poll)


def _fed_statement_url(item: WatchItem, now: datetime) -> str | None:
    published = item.published_at_utc
    if (
        not item.source_url or published is None or now - published > _FED_LOOKBACK
        or item.title.casefold() != "federal reserve issues fomc statement"
    ):
        return None
    url = urlsplit(item.source_url)
    match = _FOMC_STATEMENT.fullmatch(url.path)
    if (
        url.hostname != _FED_HOST or match is None
        or match[1] != published.astimezone(ZoneInfo(_EASTERN)).strftime("%Y%m%d")
    ):
        return None
    return urlunsplit(("https", _FED_HOST, url.path, "", ""))


def _read_fed_decision(fetch: RssFetcher, url: str) -> str | None:
    document = _fetch(fetch, url, {"text/html"})
    if urlsplit(document.final_url).path != urlsplit(url).path:
        raise ValueError("Federal Reserve response does not attest the requested statement")
    parser = _FedStatementParser()
    parser.feed(document.body.decode("utf-8-sig"))
    parser.close()
    return next(iter(parser.actions)) if len(parser.actions) == 1 else None


class _FedStatementParser(HTMLParser):
    """Keep only the explicit Committee action found inside a release paragraph."""

    def __init__(self) -> None:
        super().__init__()
        self.actions: set[str] = set()
        self._paragraph: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "p":
            self._paragraph = []

    def handle_data(self, data: str) -> None:
        if self._paragraph is not None:
            self._paragraph.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "p" and self._paragraph is not None:
            self.actions.update(
                match[1].casefold()
                for match in _FOMC_DECISION.finditer(" ".join("".join(self._paragraph).split()))
            )
            self._paragraph = None


def _poll_eurostat_indicators(fetch: RssFetcher, now: datetime) -> WatchResult:
    document = _fetch(fetch, EUROSTAT_EURO_INDICATORS_URL, {"application/atom+xml"})
    if b"<!DOCTYPE" in document.body.upper():
        raise ValueError("unexpected Eurostat Atom document type")
    feed = ElementTree.fromstring(document.body)
    if feed.tag != f"{_ATOM}feed":
        raise ValueError("Eurostat response does not contain an Atom feed")
    rows: dict[str, WatchItem] = {}
    rejected: ValueError | None = None
    for entry in feed.findall(f"{_ATOM}entry"):
        try:
            item = _eurostat_item(entry, now)
        except ValueError as exc:
            rejected = rejected or exc
            continue
        if item is not None:
            rows[item.item_id] = item
    return _feed_result(rows, now, rejected=rejected)


def _eurostat_item(entry: ElementTree.Element, now: datetime) -> WatchItem | None:
    title = _display_title(entry.findtext(f"{_ATOM}title", ""))
    category = _indicator_category(title)
    if category is None:
        return None
    link = next(
        (node.get("href", "") for node in entry.findall(f"{_ATOM}link")
         if node.get("rel", "alternate") == "alternate"),
        "",
    )
    _require_https_host(link, "ec.europa.eu")
    if not urlsplit(link).path.startswith("/eurostat/"):
        raise ValueError("expected an official Eurostat indicator link")
    updated = _atom_time(entry.findtext(f"{_ATOM}updated"))
    published = _atom_time(entry.findtext(f"{_ATOM}published"))
    _require_source_times(published, updated, now)
    return WatchItem(
        item_id=_stable_id(_EUROSTAT_INDICATORS, entry.findtext(f"{_ATOM}id") or link),
        title=title,
        source="Eurostat — Euro indicators news",
        source_url=link,
        category=category,
        observed_at_utc=now,
        published_at_utc=published,
        updated_at_utc=updated,
        tags=("europe", "eurostat-indicator"),
        markets=(CanonicalUnderlyingId.FRANCE_40, CanonicalUnderlyingId.GERMANY_40),
    )


def _atom_time(value: str | None) -> datetime | None:
    return _aware_utc(datetime.fromisoformat(value)) if value else None


def _indicator_category(title: str) -> ContextCategory | None:
    stripped = "".join(
        character for character in normalize("NFKD", title.casefold()) if not combining(character)
    )
    text = " " + re.sub(r"[^a-z0-9]+", " ", stripped).strip() + " "
    for category, terms in _INDICATOR_TERMS:
        if any(f" {term} " in text for term in terms):
            return category
    return None


def _extended_source(
    config: _ExtendedFeed,
    fetch: RssFetcher,
    *,
    qualify: Callable[[WatchItem, ElementTree.Element], WatchItem | None] | None = None,
) -> WatchSource:
    def poll(now: datetime) -> WatchResult:
        document = _fetch(fetch, config.url, {"application/rss+xml", "application/xml", "text/xml"})
        if b"<!DOCTYPE" in document.body.upper():
            raise ValueError("unexpected RSS document type")
        channel = ElementTree.fromstring(document.body).find("channel")
        if channel is None:
            raise ValueError("RSS channel missing")
        host = config.article_host or urlsplit(config.url).hostname
        rows: dict[str, WatchItem] = {}
        rejected: ValueError | None = None
        for node in channel.findall("item"):
            try:
                item = _extended_feed_item(node, config, host, now)
                qualified = qualify(item, node) if qualify is not None else item
            except ValueError as exc:
                rejected = rejected or exc
                continue
            if qualified is not None:
                rows[qualified.item_id] = qualified
        return _feed_result(rows, now, rejected=rejected)

    return WatchSource(config.source_id, config.name, "official", config.interval_seconds, poll)


def _qualify_bea_release(item: WatchItem, node: ElementTree.Element) -> WatchItem | None:
    if item.source_url is None:
        return None
    if _BEA_RELEASE_PATH.fullmatch(urlsplit(item.source_url).path) is None:
        return None
    if _BEA_REGIONAL.search(item.title):
        return None
    if period := _BEA_GDP.search(item.title):
        # A leading national estimate is distinct from the previous quarter cited later.
        summary = node.findtext("description", "")[:4000]
        plain = _display_title(unescape(re.sub(r"<[^>]*>", " ", summary)))
        match = _GDP_ANNUAL_RATE.match(plain)
        value = None
        quarter = period[1].casefold()
        if match is not None and (match[3].casefold(), match[4]) == (
            _QUARTERS.get(quarter, quarter), period[2]
        ):
            magnitude = Decimal(match[2])
            rate = magnitude if match[1].casefold() == "increased" else -magnitude
            value = WatchValue(
                "us_real_gdp_annualized_qoq_pct", rate, int(period[2]),
                _QUARTER_NAMES.index(match[3].casefold()) + 1,
                advance_estimate=bool(re.search(r"\badvance estimate\b", item.title, re.I)),
            )
        return replace(item, markets=(CanonicalUnderlyingId.US_TECH_100,), published_value=value)
    if not item.title.startswith(_BEA_NATIONAL_RELEASES):
        return None
    markets = (CanonicalUnderlyingId.US_TECH_100,)
    if item.title.startswith("Personal Income and Outlays, "):
        markets += (CanonicalUnderlyingId.SPOT_GOLD,)
    return replace(item, markets=markets)


def _classify_census_release(headline: str) -> ContextCategory | None:
    # The joint BEA/Census international trade release already has a dated BEA link.
    return ContextCategory.GROWTH if headline.casefold() in _CENSUS_NATIONAL_SERIES else None


def _poll_nbs_releases(fetch: RssFetcher, now: datetime) -> WatchResult:
    document = _fetch(fetch, NBS_RELEASES_URL, {"text/html"})
    page = _parse_public_page(document)
    items = []
    matched = False
    partial = False
    for link, label in page.links:
        source = urljoin(NBS_RELEASES_URL, link)
        parsed = urlsplit(source)
        match = _NBS_PATH.fullmatch(parsed.path)
        if match is None or parsed.hostname != "www.stats.gov.cn":
            continue
        _require_https_host(source, "www.stats.gov.cn")
        title = re.sub(r"^\d+\.\s*", "", label)
        category = _indicator_category(title)
        if category is None and re.search(r"\b(?:consumer|producer) price index\w*\b", title, re.I):
            category = ContextCategory.INFLATION
        if category is None and re.search(r"\b(?:retail sales|purchasing managers)\b", title, re.I):
            category = ContextCategory.GROWTH
        link_day = page.link_dates.get(link)
        if link_day is None or link_day.strftime("%Y%m%d") != match[1]:
            partial = True
            continue
        matched = True
        if category is None or not now.date() - timedelta(days=7) <= link_day <= now.date():
            continue
        # The listing gives a day, while the article clock can be missing or ambiguous.
        items.append(WatchItem(
            _stable_id("nbs-china-releases", parsed.path), title,
            "National Bureau of Statistics of China", source, category, now,
            tags=("asia", "china", "national-macro-release"), published_date=link_day,
            markets=(CanonicalUnderlyingId.FRANCE_40, CanonicalUnderlyingId.GERMANY_40),
        ))
    if not matched:
        raise ValueError("NBS listing does not expose its official release links")
    return WatchResult(
        tuple(items[:_MAX_ITEMS]), status="partial" if partial else "available",
        detail="invalid_feed_entries" if partial else None,
    )


def _poll_spf(fetch: RssFetcher, now: datetime) -> WatchResult:
    index = _parse_public_page(_fetch(fetch, SPF_SURVEYS_URL, {"text/html"}))
    versions = {}
    for href, _ in index.links:
        url = urlsplit(urljoin(_SPF_BASE, href))
        if (match := _SPF_PATH.fullmatch(url.path)) and url.hostname == "www.philadelphiafed.org":
            _require_https_host(url.geturl(), "www.philadelphiafed.org")
            versions[(int(match[2]), int(match[1]))] = urlunsplit(
                ("https", url.netloc, url.path, "", "")
            )
    if not versions:
        raise ValueError("SPF index does not expose a survey release")
    year, quarter = max(versions)
    url = versions[(year, quarter)]
    document = _fetch(fetch, url, {"text/html"})
    if urlsplit(document.final_url).path != urlsplit(url).path:
        raise ValueError("SPF response does not match the requested release")
    report = _parse_public_page(document)
    quarter_name = _QUARTER_NAMES[quarter - 1].title()
    heading = f"{quarter_name} Quarter {year} Survey of Professional Forecasters"
    start = report.segments.index(heading)
    text = " ".join(report.segments[start:start + 10])
    dates = {
        date(year, tuple(name[:3].title() for name in _MONTHS).index(match[2]) + 1, int(match[1]))
        for match in _SPF_DATE.finditer(text)
        if int(match[3]) == year % 100 and match[2].casefold() in {name[:3] for name in _MONTHS}
    }
    dates = {day for day in dates if (day.month - 1) // 3 + 1 == quarter and day <= now.date()}
    values = _spf_values(report, year, quarter)
    if len(dates) != 1 or len(values) != 1:
        raise ValueError("SPF survey date or new GDP median is ambiguous")
    day, rate = next(iter(dates)), next(iter(values))
    value = WatchValue("us_real_gdp_annualized_qoq_pct", rate, year, quarter)
    item = WatchItem(
        _stable_id("philadelphia-fed-spf", f"{year}:Q{quarter}"),
        f"Survey of Professional Forecasters — {year} Q{quarter}",
        "Federal Reserve Bank of Philadelphia", url, ContextCategory.GROWTH, now,
        published_date=day, markets=(CanonicalUnderlyingId.US_TECH_100,),
        consensus=WatchConsensus(value, url, day, now),
    )
    return WatchResult((item,))


def _spf_values(page: _PublicPageParser, year: int, quarter: int) -> set[Decimal]:
    values = set()
    for table in page.tables:
        if not any("Real GDP (%)" in row for row in table):
            continue
        if not any(row[:3] == ["", "Previous", "New"] or row[:2] == ["Previous", "New"]
                   for row in table):
            continue
        values.update(
            Decimal(row[2]) for row in table
            if len(row) == 7 and row[0] == f"{year}:Q{quarter}"
            and re.fullmatch(r"[+-]?\d{1,2}(?:\.\d{1,3})?", row[2])
        )
    return values


class _PublicPageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.link_dates: dict[str, date] = {}
        self.segments: list[str] = []
        self.tables: list[list[list[str]]] = []
        self._href: str | None = None
        self._closed_href: str | None = None
        self._label: list[str] = []
        self._cell: list[str] | None = None
        self._row: list[str] | None = None
        self._table: list[list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._closed_href = None
            self._label = []
        elif tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._label.append(data)
        if self._cell is not None:
            self._cell.append(data)
        if clean := _display_title(data):
            self.segments.append(clean)
            if self._closed_href is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", clean):
                try:
                    self.link_dates[self._closed_href] = date.fromisoformat(clean)
                except ValueError:
                    pass
                self._closed_href = None

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.links.append((self._href, _display_title("".join(self._label))))
            self._closed_href = self._href
            self._href = None
        elif tag in {"td", "th"} and self._row is not None and self._cell is not None:
            self._row.append(_display_title("".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._table is not None and self._row is not None:
            self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None


def _parse_public_page(document: FetchedDocument) -> _PublicPageParser:
    parser = _PublicPageParser()
    parser.feed(document.body.decode("utf-8-sig"))
    parser.close()
    return parser


def _extended_feed_item(
    node: ElementTree.Element, config: _ExtendedFeed, host: str | None, now: datetime
) -> WatchItem:
    link = node.findtext("link", "").strip()
    target = urlsplit(link)
    if config.upgrade_item_links and target.scheme == "http" and target.hostname == host:
        link = urlunsplit(target._replace(scheme="https"))
    _require_https_host(link, host)
    title = _display_title(node.findtext("title", ""))
    if not title:
        raise ValueError("official feed item has no title")
    value = node.findtext("pubDate")
    published = _aware_utc(parsedate_to_datetime(value)) if value else None
    updated = _atom_time(node.findtext(f"{_ATOM}updated")) if config.use_update_time else None
    _require_source_times(published, updated, now)
    return WatchItem(
        item_id=_stable_id(config.source_id, node.findtext("guid") or link),
        title=title,
        source=config.name,
        source_url=link,
        category=config.category,
        observed_at_utc=now,
        published_at_utc=published,
        updated_at_utc=updated,
        tags=config.tags,
    )


def _require_source_times(
    published: datetime | None, updated: datetime | None, now: datetime
) -> None:
    if (
        (published is None and updated is None)
        or (published is not None and published > now)
        or (
            updated is not None
            and (updated > now or (published is not None and updated < published))
        )
    ):
        raise ValueError("official feed item has invalid source timestamps")


def _feed_result(
    rows: dict[str, WatchItem], now: datetime, *, rejected: ValueError | None
) -> WatchResult:
    if rejected is not None and not rows:
        raise rejected
    ordered = sorted(
        rows.values(),
        key=lambda row: (row.published_at_utc or row.updated_at_utc or now, row.item_id),
        reverse=True,
    )
    return WatchResult(
        items=tuple(ordered[:_MAX_ITEMS]),
        status="partial" if rejected else "available",
        detail="invalid_feed_entries" if rejected else None,
    )


_EIA_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_EIA_COLUMNS = [
    "Data for the week ending", "Alternate release date", "Release day", "Release time", "Holiday",
]
_EIA_RULE = re.compile(
    r"The standard release time and day of the week will be at "
    r"(\d{1,2}:\d\d [ap]\.m\.) eastern time on ([A-Za-z]+) "
    r"with the following exceptions\. All times are eastern\.", re.I,
)


def _eia_day(value: str) -> date:
    match = re.fullmatch(r"([A-Za-z]+) (\d{1,2}), (20\d\d)", value)
    if not match:
        raise ValueError("Invalid EIA date")
    month, day, year = match.groups()
    return date(int(year), _MONTHS.index(month.lower()) + 1, int(day))


def _eia_time(value: str) -> time:
    match = re.fullmatch(r"(1[0-2]|0?[1-9]):([0-5]\d) ([ap])\.m\.", value.lower())
    if not match:
        raise ValueError("Invalid EIA Eastern time")
    hour, minute, half_day = match.groups()
    return time(int(hour) % 12 + (12 if half_day == "p" else 0), int(minute))


def _poll_eia_schedule(fetch: RssFetcher, now: datetime) -> WatchResult:
    """Expand only the published weekly recurrence, bounded by explicit exceptions."""
    document = _fetch(fetch, EIA_CALENDAR_REFERENCE, {"text/html"})
    page = _parse_public_page(document)
    rules = [m for text in page.segments if (m := _EIA_RULE.fullmatch(text))]
    tables = [table for table in page.tables if table and table[0] == _EIA_COLUMNS]
    if (
        document.final_url != EIA_CALENDAR_REFERENCE
        or f"{EIA_REPORT_TITLE} Schedule" not in page.segments
        or len(rules) != 1 or len(tables) != 1 or len(tables[0]) < 3
        or rules[0][2] != "Wednesday"
    ):
        raise ValueError("Unrecognized EIA weekly schedule")
    standard = _eia_time(rules[0][1])
    alternate: dict[date, datetime] = {}
    for row in tables[0][1:]:
        if len(row) != 5 or not row[4]:
            raise ValueError("Incomplete EIA holiday row")
        ending, released = _eia_day(row[0]), _eia_day(row[1])
        regular = ending + timedelta(days=5)  # Friday data, following Wednesday release.
        if (
            ending.weekday() != 4 or _EIA_WEEKDAYS[released.weekday()] != row[2]
            or not -2 <= (released - regular).days <= 4
            or alternate and regular <= next(reversed(alternate))
        ):
            raise ValueError("Ambiguous EIA holiday row")
        alternate[regular] = _eastern_datetime(datetime.combine(released, _eia_time(row[3])))

    first, last = next(iter(alternate)), next(reversed(alternate))
    today = now.astimezone(ZoneInfo(_EASTERN)).date()
    # Cover every supported horizon (up to 7 days) and the poll freshness margin.
    # An obsolete or clipped table can never attest a clear calendar.
    if not first <= today <= last - timedelta(days=10):
        raise ValueError("Uncovered EIA publication window")
    regular = today - timedelta(days=(today.weekday() - 2) % 7)
    events = []
    while regular <= min(last, today + timedelta(days=32)):
        scheduled = alternate.get(regular) or _eastern_datetime(datetime.combine(regular, standard))
        if _inside_calendar_window(scheduled, now):
            events.append(WatchItem(
                _stable_id(EIA_CALENDAR_SOURCE, regular.isoformat()), EIA_REPORT_TITLE, "EIA",
                EIA_CALENDAR_REFERENCE, ContextCategory.ENERGY, now, scheduled_at_utc=scheduled,
                tags=(EIA_EXCEPTION_TAG if regular in alternate else EIA_STANDARD_TAG,),
                markets=(CanonicalUnderlyingId.US_CRUDE,),
            ))
        regular += timedelta(weeks=1)
    if not events:
        raise ValueError("Missing EIA release")
    return WatchResult(_ordered_schedule(events, now))


def _ics_source(config: _Calendar, fetch: RssFetcher) -> WatchSource:
    def poll(now: datetime) -> WatchResult:
        document = _fetch(
            fetch, config.feed_url, {"text/calendar", "text/plain", "application/ics"}
        )
        events = _parse_ics(document.body.decode("utf-8-sig"))
        local_today = (
            now.astimezone(ZoneInfo(config.date_only_zone)).date()
            if config.date_only_zone
            else None
        )
        rows: dict[str, WatchItem] = {}
        for event in events:
            title = _display_title(re.sub(r"\\([,;\\])", r"\1", event.get("SUMMARY", "")))
            if event.get("STATUS", "").upper() == "CANCELLED":
                continue
            value = event.get("DTSTART", "")
            if not title or not value or not event.get("UID"):
                raise ValueError("calendar event has no title, schedule, or UID")
            scheduled = None
            scheduled_date = None
            if local_today is not None:
                if event.get("DTSTART_VALUE") != "DATE" or not re.fullmatch(r"\d{8}", value):
                    raise ValueError("calendar event does not use the expected date-only format")
                scheduled_date = datetime.strptime(value, "%Y%m%d").date()
                if (
                    not local_today - timedelta(days=1)
                    <= scheduled_date
                    <= local_today + timedelta(days=30)
                ):
                    continue
            else:
                scheduled = _ics_time(value, event.get("DTSTART_TZID"))
                if scheduled is None or not _inside_calendar_window(scheduled, now):
                    continue
            identity = event["UID"]
            tags = (config.region, "calendar")
            if scheduled_date is not None:
                # Eurostat regenerates iCalendar UIDs between requests.
                identity = f"{value}\0{event.get('X-THEME', '')}\0{title.casefold()}"
                if (
                    config.source_id == "eurostat-release-calendar"
                    and title.casefold() in EUROSTAT_STANDARD_RELEASES
                ):
                    scheduled = datetime.combine(
                        scheduled_date, EUROSTAT_STANDARD_RELEASE_TIME,
                        tzinfo=ZoneInfo("Europe/Luxembourg"),
                    ).astimezone(UTC)
                    scheduled_date = None
                    tags += (EUROSTAT_STANDARD_TIME_TAG,)
            item_id = _stable_id(config.source_id, identity)
            rows[item_id] = WatchItem(
                item_id=item_id,
                title=title,
                source=config.name,
                source_url=config.reference_url,
                category=_economic_category(title),
                observed_at_utc=now,
                scheduled_at_utc=scheduled,
                scheduled_date=scheduled_date,
                tags=tags,
            )
        return WatchResult(items=_ordered_schedule(rows.values(), now))

    return WatchSource(config.source_id, config.name, "calendar", _CALENDAR_INTERVAL, poll)


def _parse_ics(text: str) -> tuple[dict[str, str], ...]:
    lines = re.sub(r"\r?\n[ \t]", "", text).splitlines()
    if not lines or lines[0].strip() != "BEGIN:VCALENDAR" or lines[-1].strip() != "END:VCALENDAR":
        raise ValueError("calendar response is not a complete iCalendar document")
    events: list[dict[str, str]] = []
    fields: dict[str, str] | None = None
    for line in lines[1:-1]:
        properties, _, value = line.partition(":")
        if properties == "BEGIN" and value == "VEVENT":
            if fields is not None:
                raise ValueError("calendar has nested event records")
            fields = {}
        elif properties == "END" and value == "VEVENT":
            if fields is None:
                raise ValueError("calendar has an unmatched event boundary")
            events.append(fields)
            fields = None
        elif fields is not None:
            key, _, attributes = properties.partition(";")
            if key in {"SUMMARY", "UID", "STATUS", "DTSTART", "X-THEME"}:
                fields[key] = value
            if key == "DTSTART":
                for attribute in attributes.split(";"):
                    parameter, _, content = attribute.partition("=")
                    if parameter in {"TZID", "VALUE"}:
                        fields[f"DTSTART_{parameter}"] = content.strip('"')
    if fields is not None:
        raise ValueError("calendar contains an unfinished event")
    return tuple(events)


def _ics_time(value: str, tzid: str | None) -> datetime | None:
    if re.fullmatch(r"\d{8}", value):
        return None  # Date-only releases carry no attested scheduled time.
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    if tzid not in {None, _EASTERN, "US/Eastern"}:
        raise ValueError("unsupported timezone in the U.S. release calendar")
    return _eastern_datetime(datetime.strptime(value, "%Y%m%dT%H%M%S"))


def _poll_fomc(fetch: RssFetcher, now: datetime) -> WatchResult:
    eastern_now = now.astimezone(ZoneInfo(_EASTERN))
    current_month = eastern_now.date().replace(day=1)
    cursor = (eastern_now - timedelta(days=1)).date().replace(day=1)
    end = (now + timedelta(days=30)).astimezone(eastern_now.tzinfo).date()
    rows: dict[str, WatchItem] = {}
    covered_until = None
    while cursor <= end:
        month = _MONTHS[cursor.month - 1]
        url = f"{_FED_CALENDAR}/{cursor.year}-{month}.htm"
        try:
            document = _fetch(fetch, url, {"text/html"})
        except HTTPError as exc:
            if exc.code != 404 or cursor <= current_month:
                raise
            if covered_until is None:
                covered_until = _eastern_datetime(datetime.combine(cursor, time.min))
        else:
            parser = _FedCalendarParser()
            parser.feed(document.body.decode("utf-8-sig"))
            parser.close()
            if not parser.found_calendar:
                raise ValueError("Fed response contains no monthly calendar")
            for title, day, time_text in parser.events:
                normalized = re.sub(r"[.\s]", "", time_text.upper())
                if not re.fullmatch(r"\d{1,2}:\d{2}(AM|PM)", normalized):
                    raise ValueError("Fed event has no exact Eastern time")
                hour = datetime.strptime(normalized, "%I:%M%p").time()
                scheduled = _eastern_datetime(datetime.combine(cursor.replace(day=day), hour))
                if not _inside_calendar_window(scheduled, now):
                    continue
                item_id = _stable_id("fed-fomc-calendar", f"{title}\0{scheduled.isoformat()}")
                rows[item_id] = WatchItem(
                    item_id=item_id,
                    title=title,
                    source="Federal Reserve — FOMC",
                    source_url=url,
                    category=ContextCategory.CENTRAL_BANK,
                    observed_at_utc=now,
                    scheduled_at_utc=scheduled,
                    tags=("us", "calendar", "fomc"),
                )
        cursor = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
    items = _ordered_schedule(rows.values(), now)
    if covered_until is None:
        return WatchResult(items)
    return WatchResult(
        items=items,
        status="partial",
        detail=FED_CALENDAR_FUTURE_MONTH_UNPUBLISHED,
        calendar_covered_until_utc=covered_until,
    )


class _FedCalendarParser(HTMLParser):
    """Read the heading and first paragraph in each Fed calendar column."""

    def __init__(self) -> None:
        super().__init__()
        self.found_calendar = False
        self.events: list[tuple[str, int, str]] = []
        self._fomc = False
        self._column: str | None = None
        self._capture: str | None = None
        self._parts: list[str] = []
        self._fields: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = set((dict(attrs).get("class") or "").split())
        if "cal-nojs__rowTitle" in classes:
            self.found_calendar = True
        if tag == "h4":
            self._capture = "section"
            self._parts.clear()
        elif self._fomc and tag == "div":
            self._column = next(
                (
                    role
                    for css, role in (
                        ("col-xs-2", "time"),
                        ("col-xs-7", "title"),
                        ("col-xs-3", "day"),
                    )
                    if css in classes
                ),
                self._column,
            )
            if "col-xs-2" in classes:
                self._fields.clear()
        elif self._fomc and tag == "p" and self._column and self._column not in self._fields:
            self._capture = self._column
            self._parts.clear()

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        capture = self._capture
        if capture is None:
            return
        if tag == "h4" and capture == "section":
            self._fomc = _display_title("".join(self._parts)) == "FOMC Meetings"
            self._column = None
            self._fields.clear()
        elif tag == "p" and capture != "section":
            self._fields[capture] = _display_title("".join(self._parts))
            if capture == "day":
                title = self._fields.get("title")
                if title in {"FOMC Meeting", "FOMC Press Conference", "FOMC Minutes"}:
                    day = self._fields["day"]
                    if not re.fullmatch(r"\d{1,2}", day):
                        raise ValueError("Fed event has no exact calendar day")
                    self.events.append((title, int(day), self._fields.get("time", "")))
        else:
            return
        self._capture = None


def _economic_category(title: str) -> ContextCategory:
    normalized = title.lower()
    if any(
        term in normalized
        for term in ("consumer price", "producer price", "price index", "inflation")
    ):
        return ContextCategory.INFLATION
    if any(
        term in normalized for term in ("employment", "earnings", "labor", "labour", "job openings")
    ):
        return ContextCategory.EMPLOYMENT
    if any(
        term in normalized
        for term in (
            "domestic product",
            "personal income",
            "trade in goods",
            "productivity",
            "industrial production",
            "retail trade",
        )
    ):
        return ContextCategory.GROWTH
    return ContextCategory.OTHER


def _inside_calendar_window(scheduled: datetime, now: datetime) -> bool:
    return now - timedelta(days=1) <= scheduled <= now + timedelta(days=30)


def _ordered_schedule(items: Iterable[WatchItem], now: datetime) -> tuple[WatchItem, ...]:
    ordered = sorted(
        items,
        key=lambda row: (
            row.scheduled_date or (row.scheduled_at_utc or now).date(),
            row.scheduled_at_utc or now,
            row.item_id,
        ),
    )
    return tuple(ordered[:_MAX_ITEMS])


def _eastern_datetime(value: datetime) -> datetime:
    zone = ZoneInfo(_EASTERN)
    first = value.replace(tzinfo=zone, fold=0)
    if first.utcoffset() != value.replace(tzinfo=zone, fold=1).utcoffset():
        raise ValueError("calendar gives an ambiguous or nonexistent Eastern time")
    return first.astimezone(UTC)


def _aware_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("official source time has no timezone")
    return value.astimezone(UTC)


def _stable_id(source: str, identity: str) -> str:
    return sha256(f"{source}\0{identity}".encode()).hexdigest()


def _display_title(text: str) -> str:
    return " ".join(text.split())[:300]


def _fetch(fetch: RssFetcher, url: str, accepted_types: set[str]) -> FetchedDocument:
    result = fetch(url, _TIMEOUT_SECONDS, _MAX_DOCUMENT_BYTES, _USER_AGENT)
    _require_https_host(result.final_url, urlsplit(url).hostname)
    if result.content_type.partition(";")[0].strip().lower() not in accepted_types:
        raise ValueError("official document returned an unexpected content type")
    if not result.body or len(result.body) > _MAX_DOCUMENT_BYTES:
        raise ValueError("official document violates bounded payload size")
    return result


class _SameSourceRedirect(HTTPRedirectHandler):
    def __init__(self, host: str | None) -> None:
        super().__init__()
        self._host = host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _require_https_host(newurl, self._host)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_document(url: str, timeout: float, max_bytes: int, agent: str) -> FetchedDocument:
    host = urlsplit(url).hostname
    _require_https_host(url, host)
    opener = build_opener(_SameSourceRedirect(host))
    request = Request(url, headers={"User-Agent": agent})
    with opener.open(request, timeout=timeout) as response:
        body = response.read(max_bytes + 1)
        final_url = response.geturl()
        content_type = response.headers.get("Content-Type", "")
    if len(body) > max_bytes:
        raise ValueError("official response exceeds bounded payload size")
    return FetchedDocument(body, final_url, content_type)


def _require_https_host(url: str, host: str | None) -> None:
    parsed = urlsplit(url)
    if (
        not host
        or parsed.scheme != "https"
        or parsed.hostname != host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise ValueError("official source URL must stay on its HTTPS host")
