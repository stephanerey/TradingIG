"""A session hypothesis is a local observation, never a scanner or broker instruction."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from trading_ig_assistant.domain.market_advice import MarketAdvice
from trading_ig_assistant.domain.market_plans import MarketQuote, require_plan_utc
from trading_ig_assistant.domain.market_sentiment import SENTIMENT_HORIZONS, SentimentHorizon
from trading_ig_assistant.services.market_plan_advice import _evidence

if TYPE_CHECKING:
    from trading_ig_assistant.services.session_history import SessionHistory

_PUBLIC_REF = re.compile(r"[A-Za-z0-9._:+-]{1,120}")
_PRICE = re.compile(r"[0-9]{1,20}(?:[.][0-9]{1,18})?")


@dataclass(frozen=True)
class SessionInput:
    history: SessionHistory
    bid: Decimal | None
    ask: Decimal | None
    observed_utc: datetime | None
    received_utc: datetime | None

    def quote(self, now: datetime) -> dict | None:
        if self.bid is None or self.ask is None or not self.observed_utc or not self.received_utc:
            return None
        quote = MarketQuote(
            self.history.epic, self.bid, self.ask, self.observed_utc, self.received_utc, "PRICE",
        )
        if quote.received_at_utc > now:
            return None
        return {
            "bid": str(quote.bid), "ask": str(quote.ask),
            "observed_utc": quote.observed_at_utc.isoformat(),
            "received_utc": quote.received_at_utc.isoformat(),
            "fresh": quote.bid < quote.ask and quote.is_fresh_at(now),
        }


@dataclass(frozen=True)
class SessionTransmission:
    epic: str
    expiry: str
    request_bytes: int
    dossier_bytes: int
    sent: dict[str, int]
    degraded: bool
    level_ids: tuple[str, ...]
    digest: str
    sessions: int
    partial: bool
    bar_ids: tuple[str, ...]


@dataclass(frozen=True)
class SessionIdea:
    side: str
    basis: str
    zone_id: str
    low: Decimal
    high: Decimal
    trigger: Decimal
    cap: Decimal
    invalidation: Decimal
    stop: Decimal
    target: Decimal
    expires: datetime
    minutes: int
    required: int
    retest: bool
    allow_return: bool
    entry_minutes: int
    hold_minutes: int | None
    rationale: str
    kind: str


@dataclass(frozen=True)
class SessionAdvice:
    epic: str
    expiry: str
    bias: str
    decision: str
    idea: SessionIdea | None
    action: str
    reason: str
    source: str
    until: datetime | None
    counter_case: str
    event: str
    event_utc: datetime | None
    before: str
    after: str
    conclusion: str
    missing: str
    review: datetime
    bar_ids: tuple[str, ...]
    level_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    fact: str
    published_utc: datetime | None
    received_utc: datetime | None
    reaction: str
    hypothesis: str
    calculation: str


def utc(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    require_plan_utc(result)
    return result


def _price(value: str) -> Decimal:
    if not _PRICE.fullmatch(value) or Decimal(value) <= 0:
        raise ValueError("SESSION_PRICE")
    return Decimal(value)


def validate_history(history: SessionHistory, now: datetime) -> None:
    bars = {bar.id: bar for bar in history.bars}
    if (
        not _PUBLIC_REF.fullmatch(history.epic) or not _PUBLIC_REF.fullmatch(history.expiry)
        or history.basis not in ("BID", "ASK")
        or len(bars) != len(history.bars)
        or len({level.id for level in history.levels}) != len(history.levels)
    ):
        raise ValueError("SESSION_IDENTITY")
    cutoff = history.as_of_utc or now
    require_plan_utc(cutoff)
    if cutoff > now:
        raise ValueError("SESSION_FUTURE_HISTORY")
    for bar in (*history.warmup, *history.bars):
        require_plan_utc(bar.ready, bar.end)
        if not bar.end <= bar.ready <= cutoff:
            raise ValueError("SESSION_UNCLOSED_BAR")
    for level in history.levels:
        if not level.observed_utc or not level.origin or set(level.origin) - bars.keys():
            raise ValueError("SESSION_UNPROVEN_LEVEL")
        require_plan_utc(level.observed_utc)
        if level.observed_utc > cutoff or any(
            bars[key].ready > level.observed_utc for key in level.origin
        ):
            raise ValueError("SESSION_FUTURE_LEVEL")
        prices = {price for key in level.origin for price in bars[key].ohlc}
        if level.low > level.high or not {level.low, level.high} <= prices:
            raise ValueError("SESSION_UNPROVEN_LEVEL")
        for test in level.tests:
            bar = bars.get(test.bar_id)
            if (not bar or bar.ready != test.ready or bar.close != test.close
                    or bar.start < level.observed_utc):
                raise ValueError("SESSION_UNPROVEN_TEST")


def _idea(
    row: dict, session: dict, levels: dict, bars: dict, review: datetime,
) -> SessionIdea:
    # Validate only the proofs visible in this exact request, never the full local archive.
    quote = session["quote"]
    if not quote or not quote["fresh"] or not bars or row["basis"] != session["basis"]:
        raise ValueError("SESSION_FRESHNESS_OR_BASIS")
    zone = levels.get(row["zone_id"])
    if not zone:
        raise ValueError("SESSION_UNKNOWN_ZONE")
    long = row["side"] == "BUY"
    role = "resistance" if long != (row["kind"] == "rebound") else "support"
    if (
        zone["role"] != role or row["operator"] != (">" if long else "<")
        or row["kind"] == "retest" and not row["retest"]
        or row["kind"] == "rebound" and row["retest"]
    ):
        raise ValueError("SESSION_DIRECTION")
    low, high = _price(zone["low"]), _price(zone["high"])
    trigger, cap, invalidation, stop, target = (
        _price(row[k]) for k in ("trigger", "cap", "invalidation", "stop", "target")
    )
    prices = {_price(item[k]) for item in levels.values() for k in ("low", "high")}
    prices.update(_price(x) for bar in bars.values() for x in bar[1:5])
    if not {cap, invalidation, stop, target} <= prices:
        raise ValueError("SESSION_UNPROVEN_PRICE")
    if (
        low > high or trigger != (high if long else low)
        or not (stop < invalidation < trigger < cap < target if long
                else stop > invalidation > trigger > cap > target)
    ):
        raise ValueError("SESSION_GEOMETRY")
    # Do not let a distant price replace a nearer known obstacle on the same side.
    sign = 1 if long else -1
    for level in session["levels"]:
        if level["role"] == ("resistance" if long else "support"):
            obstacle = _price(level["low" if long else "high"])
            if sign * trigger < sign * obstacle < sign * target:
                raise ValueError("SESSION_OBSTACLE")
    current = _price(quote[row["basis"].lower()])
    exit_price = _price(quote["bid" if long else "ask"])
    if sign * current <= sign * invalidation or sign * exit_price >= sign * target:
        raise ValueError("SESSION_INVALIDATED")
    if row["kind"] == "breakout" and not row["retest"] and sign * current > sign * trigger:
        raise ValueError("SESSION_ALREADY_BROKEN")
    expires = utc(row["expires_utc"])
    if expires < review:
        raise ValueError("SESSION_EXPIRED")
    return SessionIdea(
        row["side"], row["basis"], row["zone_id"], low, high, trigger, cap, invalidation,
        stop, target, expires, row["minutes"], row["required"], row["retest"],
        row["allow_return"], row["entry_minutes"], row["hold_minutes"], row["rationale"],
        row["kind"],
    )


def _references(ids: list[str], catalogue: dict) -> dict:
    if len(set(ids)) != len(ids) or set(ids) - catalogue.keys():
        raise ValueError("SESSION_REFERENCE")
    return {key: catalogue[key] for key in ids}


def _context(
    row: dict, sources: dict, as_of: datetime, cached: datetime | None,
) -> tuple[str, datetime | None, str, datetime | None, datetime | None]:
    """Only independent local evidence can change a decision. A web lead cannot suspend."""
    action = row["action"]
    if row["fact_id"] is None:
        if action != "neutral":
            raise ValueError("SESSION_SOURCE_REQUIRED")
        if not sources:
            return "absent", None, "", None, None
        until = (cached or as_of) + timedelta(minutes=row["context_minutes"])
        return "neutral", until, "", None, None
    fact = sources.get(row["fact_id"])
    if not fact or fact.get("scheduled_at_utc") or fact.get("scheduled_date"):
        raise ValueError("SESSION_NOT_PUBLISHED")
    published = utc(fact["published_at_utc"])
    received = utc(fact.get("version_received_at_utc") or fact["first_received_at_utc"])
    if not published <= received <= as_of:
        raise ValueError("SESSION_FACT_DATE")
    until = min(
        (cached or as_of) + timedelta(minutes=row["context_minutes"]),
        published + SENTIMENT_HORIZONS[SentimentHorizon.INTRADAY],
    )
    if action != "neutral":
        # Reuse the established publication and corroboration checks. This inert record
        # only supplies the headline and timestamps, never a scanner preference.
        proof = MarketAdvice(
            "UNKNOWN", "NO_EDGE", "UNKNOWN", row["context_minutes"], "NONE", "UNKNOWN",
            fact["title"], (row["fact_id"],), published.isoformat(), received.isoformat(),
            row["fact_id"], row["reason"], row["counter_case"], row["before"],
        )
        matches = [r for r in sources.values() if r is fact or (
            r.get("published_at_utc") and fact["title"] in r["title"]
        )]
        evidence = _evidence(proof, matches, as_of)
        if not evidence or fact.get("material") is not True:
            raise ValueError("SESSION_UNVERIFIED_CONTEXT")
        until = min(until, evidence[0] + SENTIMENT_HORIZONS[SentimentHorizon.INTRADAY])
        if until <= as_of:
            raise ValueError("SESSION_EXPIRED_CONTEXT")
    return action, until, fact["title"], published, received


def session_advice(
    row: dict, market: dict, *, source_records: Mapping[str, dict], web: Mapping[str, dict],
    as_of: datetime, cached: datetime | None,
) -> SessionAdvice:
    """Bind the schema-checked response to an exact contract and its dated references."""
    session = market["session"]
    if row["epic"] != session["epic"] or row["expiry"] != session["expiry"]:
        raise ValueError("SESSION_IDENTITY")
    review = utc(row["review_utc"])
    if review <= as_of or cached and cached > as_of:
        raise ValueError("SESSION_EXPIRED")
    levels = _references(row["level_ids"], {z["id"]: z for z in session["levels"]})
    bars = _references(row["bar_ids"], {
        bar[0]: bar for group in session["bars"].values() for bar in group
    })
    decision = row["decision"]
    if (decision == "WATCH") != (row["idea"] is not None):
        raise ValueError("SESSION_DECISION")
    if (decision == "REQUEST_LEVEL") != bool(row["calculation"]) or (
        decision == "REQUEST_LEVEL" and not bars
    ):
        raise ValueError("SESSION_CALCULATION")
    idea = _idea(row["idea"], session, levels, bars, review) if row["idea"] else None
    if not idea and row["action"] in ("favor", "strengthen"):
        raise ValueError("SESSION_DIRECTION")
    if idea and as_of + timedelta(minutes=idea.required * idea.minutes) > idea.expires:
        raise ValueError("SESSION_WINDOW")
    local = {item["source_id"]: source_records[item["source_id"]] for item in market["events"]}
    cited = _references(row["source_ids"], {**web, **local})
    if row["fact_id"] is not None and row["fact_id"] not in local:
        raise ValueError("SESSION_NOT_PUBLISHED")
    action, until, fact, published, received = _context(row, cited, as_of, cached)
    event = ""
    event_utc = None
    source_ids = list(cited)
    if row["event_id"] is not None:
        planned = local.get(row["event_id"])
        if not planned or not planned.get("scheduled_at_utc"):
            raise ValueError("SESSION_CALENDAR")
        event_utc = utc(planned["scheduled_at_utc"])
        receipt = planned.get("version_received_at_utc") or planned["first_received_at_utc"]
        if not utc(receipt) <= as_of < event_utc:
            raise ValueError("SESSION_CALENDAR")
        event = planned["title"]
        if row["event_id"] not in source_ids:
            source_ids.append(row["event_id"])
    # The next announcement is listed in the review. It is not evidence for a suspension.
    source = ", ".join(
        f"{urlsplit(record['url']).hostname} ({key})"
        for key, record in cited.items()
        if not (record.get("scheduled_at_utc") or record.get("scheduled_date"))
    )
    return SessionAdvice(
        session["epic"], session["expiry"], row["bias"], decision, idea, action,
        row["reason"], source, until, row["counter_case"], event, event_utc, row["before"],
        row["after"], row["conclusion"], row["missing"] or "", review,
        tuple(bars), tuple(levels), tuple(source_ids), fact, published, received, row["reaction"],
        row["hypothesis"], row["calculation"] or "",
    )
