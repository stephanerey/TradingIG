"""Rank market-related facts independently of their potential direction."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from trading_ig_assistant.domain.context_sources import ContextCategory as Category
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.services.market_intelligence_service import normalize_headline

_EU_INDICES = {Market.FRANCE_40, Market.GERMANY_40}
_ECONOMY = {Category.GROWTH, Category.EMPLOYMENT, Category.INFLATION, Category.RATES}
_MACRO_TITLE = re.compile(
    r"\b(?:gdp|pib|inflation|unemploy\w*|emploi|chomage|prix|production|conjoncture|"
    r"trade|commerce|retail|pouvoir d achat|employment|consumer confidence|"
    r"consumer prices|deficit|public debt|balance des paiements|investissement)\b"
)
_ECB_POLICY = re.compile(
    r"\b(?:monetary policy (?:decisions?|statement)|interest rates?|"
    r"policy rates?|deposit facility rate|financial (?:conditions|stability))\b"
)
_EU_MATERIAL = re.compile(
    r"\b(?:tariffs?|customs dut(?:y|ies)|energy supply|natural gas|oil imports?|"
    r"bank capital|single market barriers|export controls?|trade agreements?)\b"
)
_US_TRADE = re.compile(
    r"\b(?:tariffs?|customs dut(?:y|ies)|export controls?|trade agreements?|"
    r"semiconductors?|advanced computing|artificial intelligence infrastructure)\b"
)
_ENERGY_POLICY = re.compile(
    r"\b(?:crude oil|oil imports?|oil exports?|petroleum|energy supply|natural gas|"
    r"shipping disruption)\b"
)
_GENERIC_GOLD = {Category.CENTRAL_BANK, Category.INFLATION, Category.RATES, Category.FX}
_GENERAL_US_TECH = {
    Category.GROWTH,
    Category.EMPLOYMENT,
    Category.INFLATION,
    Category.RATES,
    Category.CENTRAL_BANK,
}


_SOCIAL = (
    "x.com", "twitter.com", "truthsocial.com", "facebook.com", "fb.com", "instagram.com",
    "tiktok.com", "reddit.com", "threads.net", "t.co",
)
_RUMOR = re.compile(r"\b(?:rumou?rs?|rumou?red|reportedly|unconfirmed|rumeurs?|non confirme\w*)\b")
_POLICY_CHANGE = re.compile(
    r"\b(?:cuts?|raises?|raised|hikes?|hiked|reduce[ds]?|lowers?|lowered|increase[ds]?|"
    r"holds?|held|maintain\w*|unchanged|tighten\w*|easing|reduc\w*|releve\w*|baisse\w*)\b"
)
_POLICY_SUBJECT = re.compile(
    r"\b(?:rates?|yields?|monetary policy|asset purchases?|bond purchases?|"
    r"quantitative (?:easing|tightening)|taux|politique monetaire)\b"
)


def trusted_market_source(title: str, url: str | None, verification: str) -> bool:
    """Only independent, attributed evidence may stand for a rumour or a social post."""
    return bool(verification == "official" and url and independent_reference(title, url))


def independent_reference(title: str, url: str) -> bool:
    """A social platform or a headline reporting hearsay cannot corroborate a claim."""
    if _RUMOR.search(normalize_headline(title)):
        return False
    host = (urlsplit(url).hostname or "").rstrip(".")
    return bool(host) and not any(host == site or host.endswith("." + site) for site in _SOCIAL)


def monetary_policy_change(item: WatchItem) -> bool:
    if any(tag in {"fed-rate-action:raise", "fed-rate-action:lower", "fed-rate-action:maintain"}
           for tag in item.tags):
        return True
    title = normalize_headline(item.title)
    return bool(_POLICY_SUBJECT.search(title) and _POLICY_CHANGE.search(title))


def official_policy_markets(source_id: str, headline: str) -> tuple[Market, ...]:
    title = normalize_headline(headline)
    if source_id == "council-eu-press-rss":
        indices = (Market.FRANCE_40, Market.GERMANY_40) if _EU_MATERIAL.search(title) else ()
    elif source_id == "white-house-presidential-actions":
        indices = (Market.US_TECH_100,) if _US_TRADE.search(title) else ()
    else:
        return ()
    return (*indices, Market.US_CRUDE) if _ENERGY_POLICY.search(title) else indices


def market_news_relevance_rank(market: Market, item: WatchItem) -> int:
    if (
        market not in item.markets
        or item.gdp_release is not None
        or item.scheduled_at_utc is not None
        or item.scheduled_date is not None
        or item.source_url is None
    ):
        return 0

    url = urlsplit(item.source_url)
    title = normalize_headline(item.title)
    if "national-macro-release" in item.tags:
        if url.hostname == "www.stats.gov.cn" and url.path.startswith("/english/PressRelease/"):
            return 1 if market in _EU_INDICES else 0
        if url.hostname == "www.bea.gov" and url.path.startswith("/news/"):
            return 1 if market in {Market.US_TECH_100, Market.SPOT_GOLD} else 0
        return 1 if url.hostname == "www.census.gov" and market is Market.US_TECH_100 else 0
    if (
        url.hostname == "www.whitehouse.gov"
        and url.path.startswith("/presidential-actions/")
        and market in official_policy_markets("white-house-presidential-actions", item.title)
    ):
        return 2
    if market in _EU_INDICES:
        host = url.hostname
        if host == "www.insee.fr" and url.path.startswith("/fr/statistiques/"):
            direct = item.category in _ECONOMY or bool(_MACRO_TITLE.search(title))
            return 3 if market is Market.FRANCE_40 and direct else 0
        if host == "ec.europa.eu":
            return (
                2
                if (
                    "/products-euro-indicators/w/" in url.path
                    or (url.path == "/eurostat/product" and "eurostat-indicator" in item.tags)
                )
                else 0
            )
        if host == "www.ecb.europa.eu" and url.path.startswith("/press/"):
            return 2 if _ECB_POLICY.search(title) else 0
        if host == "www.consilium.europa.eu":
            return 1 if _EU_MATERIAL.search(title) else 0
        return 0

    if market is Market.US_CRUDE:
        return (
            2 if item.category is Category.ENERGY
            or (url.hostname == "www.consilium.europa.eu" and _ENERGY_POLICY.search(title))
            else 0
        )
    if (
        item.category is Category.CENTRAL_BANK and not monetary_policy_change(item)
        and not _POLICY_SUBJECT.search(title) and "fomc" not in title
    ):
        return 0
    if market is Market.SPOT_GOLD:
        return 2 if item.category in _GENERIC_GOLD else 0
    return 2 if item.category in _GENERAL_US_TECH else 0
