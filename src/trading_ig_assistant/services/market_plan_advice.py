"""Local verification of a dated statement, separate from price scenarios and broker access."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit

from trading_ig_assistant.domain.market_advice import MarketAdvice, QualifiedAdvice
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import SENTIMENT_HORIZONS, SentimentHorizon
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_news_relevance import trusted_market_source
from trading_ig_assistant.services.market_plan_sources import primary_market_url

# The two verified variants with exact, paired PRICE archives. No display aliases.
# No prices, levels or signals are borrowed from the underlying.
DEMO_ADVICE_MARKETS = {
    **{epic: market.value for market, epic in INITIAL_IG_REFERENCE_EPICS},
    "IX.D.NASDAQ.IEN.IP": CanonicalUnderlyingId.US_TECH_100.value,
    "EN.D.CL.FWE3.IP": CanonicalUnderlyingId.US_CRUDE.value,
}
_EVIDENCE_LIFE = SENTIMENT_HORIZONS[SentimentHorizon.INTRADAY]
_INDEPENDENT = ("reuters.com", "apnews.com", "bloomberg.com", "ft.com")
_UNCERTAIN = re.compile(
    r"\?|\b(?:may|might|could|would|if|proposes?|considers?|expects?|plans?|forecasts?|"
    r"denies|denied|refutes|no|not|false|unlikely|possible|potential|risks?|"
    r"pourrait|prévoit|envisage|dément\w*|pas|aucun\w*|faux|fausse)\b", re.I,
)
_CHANGE = re.compile(
    r"\b(?:cuts?|hikes?|raises?|lowers?|reduces?|increas\w*|decreas\w*|rises?|falls?|"
    r"grows?|drops?|declin\w*|surges?|impose[ds]?|suspends?|bans?|halts?|disrupt\w*|"
    r"takes? effect|enters? into force|lift(?:ed|s)?|blocks?|relève\w*|baiss\w*|"
    r"hauss\w*|augment\w*|diminu\w*|recul\w*|rédui\w*|progress\w*|suspend\w*|"
    r"entre en vigueur|bloqu\w*)\b", re.I,
)


def _publisher(record: dict) -> str | None:
    url = record.get("url") or ""
    if not url.startswith("https://") or not trusted_market_source(
        record.get("title", ""), url, record.get("verification"),
    ):
        return None
    if primary_market_url(url):
        return "primary"
    host = urlsplit(url).hostname or ""
    return next((name for name in _INDEPENDENT if host == name or host.endswith("." + name)), None)


def _time(text: str | None) -> datetime | None:
    if text is None:
        return None
    try:
        stamp = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.utcoffset() == timedelta(0) else None


def _evidence(
    raw: MarketAdvice, records: list[dict], at: datetime,
) -> tuple[datetime, datetime] | None:
    # Only independently received watch content proves a fact. Model web citations
    # are useful for commentary, but a hostname alone never authenticates a claim.
    if not raw.fact or not _CHANGE.search(raw.fact) or not records:
        return None
    primary = False
    publishers, titles = set(), set()
    published, available = [], []
    for record in records:
        publisher = _publisher(record)
        title = record.get("title", "")
        if (
            not publisher or record.get("title_complete") is not True
            or record.get("scheduled_at_utc") or record.get("scheduled_date")
            or record.get("published_at_utc") is None
            or _UNCERTAIN.search(title)
            or raw.fact not in re.split(r"(?<=[.!])\s+", title) and raw.fact != title
        ):
            return None
        release = _time(record["published_at_utc"])
        receipt = _time(
            record.get("version_received_at_utc") or record.get("first_received_at_utc"),
        )
        if not release or not receipt or not at - _EVIDENCE_LIFE < release <= receipt <= at:
            return None
        published.append(release)
        available.append(receipt)
        primary |= publisher == "primary"
        # Identical syndicated headlines with a publisher suffix count only once.
        base = re.split(r"\s+[|–—-]\s+", title, maxsplit=1)[0]
        titles.add(" ".join(base.casefold().split()))
        publishers.add(publisher)
    if not primary and (len(publishers) < 2 or len(titles) < 2):
        return None
    if (
        raw.published_at_utc is not None and _time(raw.published_at_utc) not in published
        or raw.available_at_utc is not None and _time(raw.available_at_utc) not in available
    ):
        return None
    return min(published), max(available)


def qualify_advice(
    *, advice: MarketAdvice, market: str, epic: str, session: tuple[int, str, str],
    revision: int, model: str, prompt_version: str, dossier: dict, received_at_utc: datetime,
    lifetime: timedelta = timedelta(minutes=15),
) -> QualifiedAdvice:
    """Bind the explanation and its exact local proof. An unsuitable view becomes NO_EDGE."""
    generation, environment, account = session
    stamp = _time(dossier["as_of_utc"])
    if (
        not stamp or received_at_utc.utcoffset() != timedelta(0) or stamp > received_at_utc
        or not 1 <= advice.horizon_minutes <= 360
    ):
        raise ValueError("Invalid advice timeline")
    expiry = min(stamp + timedelta(minutes=advice.horizon_minutes), received_at_utc + lifetime)
    cached = _time(dossier.get("reused_research_at_utc"))
    if cached is not None:
        expiry = min(expiry, cached + lifetime)
    sent = next((row for row in dossier["markets"] if row["market"] == market), {})
    allowed = {event["source_id"] for event in sent.get("events", ())}
    records = [
        r for r in dossier.get("sources", ())
        if r["source_id"] in allowed and r["source_id"] in advice.source_ids
    ]
    signature = json.dumps(
        (session, epic, market, model, prompt_version, revision, records, asdict(advice),
         stamp.isoformat(), received_at_utc.isoformat()), sort_keys=True, ensure_ascii=False,
    )
    note = QualifiedAdvice(
        generation, environment, account, epic, market, "NO_EDGE", advice.reason,
        advice.review_when, advice.fact, advice.source_ids, revision,
        sha256(signature.encode()).hexdigest(), stamp, received_at_utc, expiry,
        model, prompt_version, "UNVERIFIED", advice.counter_case, advice.event_id,
        strength=advice.strength, bias=advice.bias, impact=advice.impact,
        horizon_minutes=advice.horizon_minutes,
    )
    if (
        environment != "demo" or not account or DEMO_ADVICE_MARKETS.get(epic) != market
        or "reused_research_at_utc" in dossier and (cached is None or cached > stamp)
        or not (sent.get("reference_epic") == epic or any(
            packet.get("epic") == epic for packet in sent.get("exact_history", ())
        ))
    ):
        return note
    if not note.current_at(received_at_utc):
        return replace(note, status="EXPIRED")
    if advice.event_status == "UNCONFIRMED":
        return replace(note, status="UNCONFIRMED")
    if advice.view == "NO_EDGE":
        return replace(note, status="NO_EDGE")
    if advice.strength not in {"MEDIUM", "HIGH"}:
        return replace(note, status="WEAK")
    if not advice.source_ids:
        return replace(note, status="UNCITED")
    if (
        advice.event_status != "CONFIRMED" or advice.impact not in {"MATERIAL", "CRITICAL"}
        or advice.view not in {"WAIT", "FAVOR_LONG", "FAVOR_SHORT"}
        or advice.view != "WAIT" and advice.view != "FAVOR_" + advice.bias
        or len(records) != len(advice.source_ids)
        or advice.event_id and advice.event_id not in advice.source_ids
    ):
        return note
    times = _evidence(advice, records, stamp)
    if not times:
        return note
    published, available = times
    expiry = min(expiry, published + _EVIDENCE_LIFE)
    if expiry <= received_at_utc:
        return replace(note, status="EXPIRED", expires_at_utc=expiry)
    # CRITICAL is the provider's label only. Local alerts have their own proof
    # and lifecycle. A model can never publish or cancel a suspension.
    return replace(
        note, status="QUALIFIED", view=advice.view, published_at_utc=published,
        available_at_utc=available, expires_at_utc=expiry,
    )
