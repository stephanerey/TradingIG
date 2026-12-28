"""Select timely, attributable research leads without allocating by watchlist order."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import urlsplit

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_sentiment import SENTIMENT_HORIZONS, SentimentHorizon
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.services.market_intelligence_service import normalize_headline
from trading_ig_assistant.services.market_news_relevance import (
    market_news_relevance_rank,
    monetary_policy_change,
    trusted_market_source,
)
from trading_ig_assistant.services.market_sentiment_service import FED_HOLD_AFTER, FED_HOLD_BEFORE

_INTRADAY = SENTIMENT_HORIZONS[SentimentHorizon.INTRADAY]
_PER_MARKET = 8
_MAX_LEADS = 12
_PRIMARY = (
    "ec.europa.eu", "ecb.europa.eu", "insee.fr", "destatis.de", "federalreserve.gov",
    "bea.gov", "eia.gov", "opec.org", "bls.gov", "whitehouse.gov", "census.gov",
    "treasury.gov", "consilium.europa.eu", "boj.or.jp", "bankofengland.co.uk",
)
# Topics describe possible channels of transmission, never directions or trading scores.
_TOPICS = {
    "geopolitics": r"sanctions?|ceasefire|cessez le feu|embargo|hormuz|ormuz|blockade",
    "trade": r"tariffs?|tarifs? douaniers?|customs dut(?:y|ies)|export controls?",
    "policy": r"fomc|monetary policy|interest rates?|funds rate|policy rates?|deposit facility",
    "inflation": r"inflation|hicp|cpi|consumer price\w*|pce|prix a la consommation",
    "jobs": r"payrolls?|employment|unemployment|chomage|emploi",
    "demand": r"personal (?:income|consumption)|consumer (?:spending|confidence)|retail sales",
    "growth": (r"gdp|pib|gross domestic product|manufacturing|production (?:industrielle|"
               r"manufacturiere)|industrial production|pmi"),
    "energy": r"opec\w*|crude|petrole|petroleum|oil|wti|brent|natural gas",
    "tech": r"semiconductors?|chips?|nasdaq|nvidia|tesla|alphabet|microsoft|apple",
    "gold": r"gold|or spot|bullion",
    "yield_fx": r"yields?|treasur(?:y|ies)|real rates?|dollar|dxy|rendements?",
}
_CHANNELS = {topic: re.compile(r"\b(?:" + words + r")\b") for topic, words in _TOPICS.items()}
_MARKET_TOPICS = {
    Market.US_CRUDE: {"geopolitics", "energy", "trade", "yield_fx"},
    Market.SPOT_GOLD: {"geopolitics", "policy", "inflation", "jobs", "gold", "yield_fx", "trade"},
    Market.US_TECH_100: {"policy", "inflation", "jobs", "trade", "tech", "growth", "yield_fx",
                         "geopolitics", "demand"},
    Market.FRANCE_40: {"policy", "inflation", "jobs", "trade", "growth", "energy", "yield_fx",
                       "geopolitics", "demand"},
    Market.GERMANY_40: {"policy", "inflation", "jobs", "trade", "growth", "energy", "yield_fx",
                        "geopolitics", "demand"},
}
_ACTION = re.compile(
    r"\b(?:cuts?|hikes?|raises?|rises?|falls?|imposes?|suspends?|approves?|deliveries|"
    r"earnings|profits?|revenues?|sales|recalls?|regulat\w*|restrictions?|ban|outage)\b"
)


def _topic(title: str) -> str:
    return next((key for key, pattern in _CHANNELS.items() if pattern.search(title)), "")


_VERIFY_TOPICS = (
    (r"hormuz|ormuz|blockade|blocus", "geopolitics", "Ormuz, blocus et transport maritime"),
    (r"sanctions?|embargo", "geopolitics", "Sanctions et embargos"),
    (r"ceasefire|cessez le feu", "geopolitics", "Cessez-le-feu"),
    (r"tariffs?|tarifs? douaniers?|export controls?", "trade", "Droits de douane et exportations"),
    (r"oil supply|oil exports?|opec\w*|livraisons? de petrole", "energy", "Offre de pétrole"),
    (r"interest rates?|funds rate|policy rates?|surprise rate", "policy", "Décision de taux"),
    (r"semiconductors?|chips?|nvidia|tesla|apple", "tech", "Technologie et semi-conducteurs"),
)


def verification_leads(items: tuple[WatchItem, ...], now: datetime) -> dict[str, dict]:
    """An unconfirmed story suggests a topic only, never a source or a direction."""
    result = {}
    for item in items:
        received = item.evidence_received_at_utc or item.observed_at_utc
        if (
            not item.markets or not item.source_url or item.scheduled_at_utc or item.scheduled_date
            or received > now or now - received >= FED_HOLD_BEFORE
            or item.published_at_utc and item.published_at_utc <= now - _INTRADAY
            or trusted_market_source(item.title, item.source_url, item.verification)
        ):
            continue
        normalized = normalize_headline(item.title)
        for pattern, topic, label in _VERIFY_TOPICS:
            if not re.search(r"\b(?:" + pattern + r")\b", normalized):
                continue
            if topic == "tech" and not _ACTION.search(normalized):
                continue
            markets = sorted(m.value for m in item.markets if topic in _MARKET_TOPICS[m])
            if not markets:
                continue
            # Reposts and platform changes for the same story spend no extra budget.
            # Only these fixed labels are exported, never a social handle, link or post.
            key = sha256(normalized.encode("utf-8")).hexdigest()
            result[key] = {
                "verification": "UNCONFIRMED", "topic": label, "markets": markets,
                "received_at_utc": received.isoformat(),
            }
            break
    return result


def primary_market_url(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    return any(host == name or host.endswith("." + name) for name in _PRIMARY)


def select_market_sources(
    market: Market, items: tuple[WatchItem, ...], now: datetime, *, stats=None,
) -> tuple[WatchItem, ...]:
    """Screen the entire eligible feed before the existing eight-source packet cap."""
    ranked = {}
    rejected = {}
    seen_ids = set()
    dated = set()

    def reject(key):
        rejected[item.item_id] = key

    for item in items:
        seen_ids.add(item.item_id)
        if (item.published_at_utc or item.published_date
                or item.scheduled_at_utc or item.scheduled_date):
            dated.add(item.item_id)
        if (
            market not in item.markets or item.observed_at_utc > now
            or (item.evidence_received_at_utc and item.evidence_received_at_utc > now)
            or not trusted_market_source(item.title, item.source_url, item.verification)
        ):
            reject("source_ou_reception")
            continue
        title = normalize_headline(item.title)
        topic = _topic(title)
        rank = market_news_relevance_rank(market, item)
        if not rank and topic not in _MARKET_TOPICS[market]:
            reject("pertinence")
            continue
        if topic == "tech" and not _ACTION.search(title):
            reject("sans_action")
            continue
        if (
            item.category is ContextCategory.CENTRAL_BANK and not monetary_policy_change(item)
            and not item.scheduled_at_utc and not item.scheduled_date and "fomc" not in title
        ):
            reject("banque_sans_decision")
            continue
        if item.scheduled_at_utc is not None:
            distance = item.scheduled_at_utc - now
            if not -FED_HOLD_AFTER < distance <= _INTRADAY:
                reject("hors_fenetre")
                continue
            age = abs(distance.total_seconds())
            imminent = -FED_HOLD_AFTER < distance <= FED_HOLD_BEFORE
        elif item.scheduled_date is not None:
            if item.scheduled_date != now.date():
                reject("autre_jour")
                continue
            age, imminent = _INTRADAY.total_seconds(), False
        else:
            published = item.published_at_utc or item.updated_at_utc
            if published is None:
                if item.published_date != now.date():
                    reject("date_absente_ou_hors_jour")
                    continue
                age = _INTRADAY.total_seconds()
            elif now - _INTRADAY < published <= now:
                age = (now - published).total_seconds()
            else:
                reject("publication_hors_fenetre")
                continue
            imminent = False
        key = (not imminent, not primary_market_url(item.source_url), -rank, age,
               title, item.item_id)
        ranked[item.item_id] = (key, topic, title, item)
    for accepted in ranked:
        rejected.pop(accepted, None)
    selected = []
    topics = set()
    seen = set()
    extras = []
    for _, topic, title, item in sorted(ranked.values(), key=lambda row: row[0]):
        event = (title, item.scheduled_at_utc or item.scheduled_date)
        if event in seen:
            reject("doublon")
            continue
        seen.add(event)
        (extras if topic in topics else selected).append(item)
        topics.add(topic)
    result = tuple((selected + extras)[:_PER_MARKET])
    if stats is not None:
        from collections import Counter

        motifs = dict(Counter(rejected.values()))
        if len(seen) > len(result):
            motifs["plafond_dossier"] = len(seen) - len(result)
        stats.update(lus=len(seen_ids), dates=len(dated), pertinents=len(ranked),
                     joints=len(result), exclus=len(seen_ids)-len(result), motifs=motifs)
    return result


def research_leads(dossier: Mapping[str, object]) -> list[dict[str, object]]:
    """One common lead, then a dedicated lead per market, then topic diversity."""
    links: dict[str, set[str]] = defaultdict(set)
    for row in dossier.get("markets", []):
        for event in row.get("events", []):
            if isinstance(event, dict) and isinstance(event.get("source_id"), str):
                links[event["source_id"]].add(row["market"])
    candidates = []
    affected = defaultdict(set)
    for record in dossier.get("sources", []):
        markets = sorted(links.get(record["source_id"], ()))
        if not markets or not trusted_market_source(
            record["title"], record["url"], record.get("verification"),
        ):
            continue
        title = normalize_headline(record["title"])
        topic = _topic(title)
        # Repeated calendars identify releases by title and timestamp, not URL.
        scheduled = record.get("scheduled_at_utc") or record.get("scheduled_date")
        event = (title, scheduled)
        affected[event].update(markets)
        lead = {"title": record["title"], "url": record["url"]}
        freshness = 0
        if scheduled:
            lead["scheduled"] = scheduled
        else:
            for field in ("published_at_utc", "published_date", "updated_at_utc"):
                if value := record.get(field):
                    lead[field] = value
                    moment = datetime.fromisoformat(value)
                    freshness = -moment.replace(tzinfo=UTC).timestamp()
                    break
        key = (not record.get("material"), not primary_market_url(record["url"]), freshness,
               scheduled or "", title, record["source_id"])
        candidates.append((key, event, topic, lead))
    candidates.sort(key=lambda row: row[0])
    selected = []
    topics = set()
    seen = set()

    def take(match, limit):
        for _, event, topic, lead in candidates:
            if len(selected) >= limit:
                return
            markets = sorted(affected[event])
            if event in seen or not match(markets, topic):
                continue
            selected.append({**lead, "markets": markets})
            seen.add(event)
            topics.add(topic)

    take(lambda markets, _: len(markets) > 1, 1)
    for market in sorted({m for group in links.values() for m in group}):
        take(lambda markets, _, m=market: markets == [m], len(selected) + 1)
    take(lambda _, topic: topic not in topics, _MAX_LEADS)
    take(lambda _, topic: topic != "tech", _MAX_LEADS)
    return selected
