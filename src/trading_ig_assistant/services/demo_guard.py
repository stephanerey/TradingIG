"""Immediate DEMO protections. The collection worker and last cancellable check share a lock."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from threading import RLock
from urllib.parse import urlsplit
from uuid import uuid4

from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.services.demo_calendar import Protection, scheduled
from trading_ig_assistant.services.demo_decision import PROFILE, Frame
from trading_ig_assistant.services.market_news_relevance import trusted_market_source
from trading_ig_assistant.services.market_plan_sources import primary_market_url

_SCOPE = "market-watch:demo-guard-v1"
_EVENT = "demo_market_protection"
_PRESS = ("reuters.com", "apnews.com", "bloomberg.com", "ft.com")
# Match a realised action and a specific channel. No generic geopolitical keyword veto.
_SHOCKS = {
    "halt": (r"trading (?:is |has been )?(?:halted|suspended)|suspends? trading"
             r"|suspension des cotations"),
    "oil": r"(?:halts?|suspends?|stops?) (?:all )?(?:oil|crude) (?:exports?|deliveries)"
           r"|(?:oil|crude) (?:exports?|deliveries) (?:halted|suspended)"
           r"|(?:closes?|blocks?) (?:the )?strait of hormuz",
    "rates": r"emergency (?:interest )?rate (?:cut|hike|increase)|"
             r"(?:cuts?|raises?) (?:the )?rates? (?:in|at) (?:an )?emergency",
    "ban": r"(?:imposes?|orders?) (?:an? )?(?:immediate |full )?(?:embargo|export ban)",
}
_RETRACT = re.compile(r"\b(?:retracts?|retraction|denies|démenti?|withdraws?|resumes?)\b", re.I)
_SPECULATIVE = re.compile(
    r"\b(?:could|may|would|if|plans? to|expected|proposes?|considers?|might|"
    r"not|never|avoids?|simulation|exercise|possible|pourrait)\b|\?", re.I,
)


def _publisher(item: WatchItem) -> str:
    url = item.source_url or ""
    try:
        parsed = urlsplit(url)
        if not url.startswith("https://") or not trusted_market_source(
            item.title, url, item.verification,
        ):
            return ""
    except ValueError:
        return ""
    if parsed.username or parsed.password:
        return ""
    host = parsed.hostname or ""
    if primary_market_url(url):
        return host
    return next((p for p in _PRESS if host == p or host.endswith("." + p)), "")


def _subject(title: str) -> str:
    """Distinguish two venues, countries or commodities even on the same channel."""
    text = re.split(r"\s+[|–—-]\s+", title.casefold(), maxsplit=1)[0]
    return " ".join(re.findall(r"\w+", _RETRACT.sub("", text)))


class DemoGuard:
    """Only public information is persisted. An unavailable source cannot clear a hold."""

    def __init__(self, journal: JournalEventRepository):
        self.lock = RLock()
        self._journal = journal
        self._protections: dict[str, Protection] = {}
        self._material: dict[str, datetime] = {}
        self._seen: dict[tuple, datetime] = {}
        self._reports: dict[tuple, tuple[datetime, str, str]] = {}
        self._pending: dict[str, datetime] = {}
        self._loaded = False

    def load(self, now: datetime) -> None:
        with self.lock:
            if self._loaded:
                return
            restored = set()
            for event in self._journal.latest_account_events(_SCOPE, _EVENT, limit=1024):
                data = event.payload
                def stamp(name, payload=data):
                    return datetime.fromisoformat(payload[name])
                if event.timestamp_utc <= now and event.correlation_id not in restored:
                    restored.add(event.correlation_id)
                    p = Protection(
                        event.correlation_id, event.instrument_id or "", stamp("start"),
                        stamp("end"), data["title"], stamp("received"),
                        stamp("published") if data.get("published") else None, data["kind"],
                        tuple(data["sides"]),
                    )
                    if p.kind == "CRITICAL" or p.end > now - timedelta(hours=6):
                        self._protections.setdefault(p.key, p)
                        if p.kind != "SCHEDULED":
                            self._material.setdefault(p.market, event.timestamp_utc)
            self._loaded = True

    def _record(self, p: Protection, now: datetime, reason: str) -> None:
        self._protections[p.key] = p
        # A future calendar entry revises the schedule and hence the ticket.
        # It is not a new factual release and cannot invalidate a current opposition.
        if p.kind != "SCHEDULED":
            self._material[p.market] = now
        self._journal.append(JournalEvent(
            "guard:" + uuid4().hex, now, _EVENT, p.key, _SCOPE, p.market, {
                "kind": p.kind, "sides": list(p.sides), "title": p.title[:300],
                "start": p.start.isoformat(), "end": p.end.isoformat(),
                "received": p.received.isoformat(), "reason": reason,
                "published": p.published.isoformat() if p.published else None,
                "reaction_ms": int((now - p.received).total_seconds() * 1000),
                "publication_lag_ms": (
                    int((p.received - p.published).total_seconds() * 1000) if p.published else None
                ),
            },
        ))

    def receive(self, items: tuple[WatchItem, ...], now: datetime) -> None:
        """Called synchronously on the collection worker, before the next feed or Qt update."""
        with self.lock:
            self.load(now)
            self._seen = {k: v for k, v in self._seen.items() if v > now - timedelta(hours=6)}
            self._protections = {k: p for k, p in self._protections.items()
                                 if p.kind == "CRITICAL" or p.end > now - timedelta(hours=6)}
            for item in items:
                stamp = item.evidence_received_at_utc or item.observed_at_utc
                if stamp > now or item.observed_at_utc > now:
                    continue
                key = (item.item_id, item.source_url, item.verification, item.markets,
                       item.published_at_utc, item.scheduled_at_utc, item.title)
                if key in self._seen:
                    continue
                self._seen[key] = now
                if item.scheduled_at_utc:
                    for protection in scheduled(item, now):
                        uid = "scheduled:" + protection.market + ":" + protection.key
                        existing = self._protections.get(uid)
                        if existing is None or existing.end != protection.end:
                            self._record(replace(protection, key=uid), now, "CALENDAR_WINDOW")
                    continue
                self._breaking(item, now, stamp)

    def _breaking(self, item: WatchItem, now: datetime, stamp: datetime) -> None:
        when = item.published_at_utc
        if not when or not now - PROFILE.review_interval <= when <= stamp <= now:
            return
        publisher = _publisher(item)
        title = " ".join(item.title.casefold().split())
        retract = _RETRACT.search(title)
        subject = _subject(title)
        uncertain = not publisher or _SPECULATIVE.search(title)
        for market in item.markets:
            for channel, pattern in _SHOCKS.items():
                if not re.search(pattern, title):
                    continue
                if channel == "oil" and market.value != "US_CRUDE":
                    continue
                # A rumour can prompt follow-up research. It has no trading authority.
                if uncertain:
                    self._pending[market.value] = stamp + PROFILE.review_interval
                    continue
                uid = f"critical:{market.value}:{channel}"
                previous = self._protections.get(uid)
                if previous and previous.published and when <= previous.published:
                    continue
                if retract:
                    if (publisher not in _PRESS and previous and previous.kind == "CRITICAL"
                            and previous.key == uid and previous.received < stamp
                            and previous.title.startswith(publisher + " · ")
                            and _subject(previous.title.split(" · ", 1)[1]) == subject):
                        self._record(replace(previous, end=stamp, kind="RETRACTED",
                                             published=when, received=stamp), now, "DENIAL")
                    continue
                if publisher in _PRESS:
                    # Reject syndication and require matching subject + action.
                    signature = " ".join(sorted(set(re.findall(
                        r"\w+", re.sub(pattern, " ", subject),
                    )) - {"on", "the", "all", "at", "in", "is", "has", "been"}))
                    if channel == "rates":
                        signature += " cut" if "cut" in title else " hike"
                    key = (uid, item.category, signature)
                    self._reports = {
                        k: report for k, report in self._reports.items()
                        if report[0] >= now - PROFILE.review_interval
                    }
                    prior = self._reports.get(key)
                    self._pending[market.value] = stamp + PROFILE.review_interval
                    if not signature or any(name.split(".")[0] in title for name in _PRESS):
                        continue
                    self._reports[key] = (stamp, publisher, subject)
                    if (not prior or prior[0] > stamp or prior[1] == publisher
                            or prior[2] == subject):
                        continue
                self._pending.pop(market.value, None)
                self._record(Protection(
                    uid, market.value, now, now + PROFILE.review_interval,
                    publisher + " · " + item.title[:240], stamp, when, "CRITICAL",
                ), now, "REVIEW_AFTER_FIVE_MINUTES")

    def review(self, market: str, now: datetime, frame: Frame, spread) -> None:
        """Called by the workflow worker. Expiration alone cannot lift a shock."""
        with self.lock:
            for p in tuple(self._protections.values()):
                if p.market != market or p.kind != "CRITICAL" or now < p.end:
                    continue
                stable = (
                    frame.continuous and now - timedelta(minutes=1) <= frame.closed <= now
                    and frame.atr is not None and frame.atr > 0 and spread is not None
                    and 0 <= spread <= frame.atr * PROFILE.max_spread_atr
                    and frame.last_range <= frame.atr * PROFILE.max_range_atr
                )
                if stable:
                    self._record(replace(p, kind="LIFTED", end=now), now, "STABLE_MARKET")
                else:
                    self._record(replace(p, end=now + PROFILE.review_interval), now,
                                 "QUOTE_SPREAD_OR_RANGE_UNVERIFIED")

    def coverage(self, market: str, now: datetime, fallback: str) -> str:
        with self.lock:
            if self._pending.get(market, now) > now:
                return f"Fait à vérifier · {fallback.lower()}"
            if any(p.market == market and p.kind == "SCHEDULED" and p.start > now
                   for p in self._protections.values()):
                return f"Événement planifié · {fallback.lower()}"
            return fallback

    def context(self, market: str, now: datetime):
        with self.lock:
            holds = tuple(
                replace(p, end=now + timedelta(seconds=1))
                if p.kind == "CRITICAL" and p.end <= now else p
                for p in self._protections.values() if p.market == market
            )
            at = self._material.get(market)
            key = sha256(repr((holds, at)).encode()).hexdigest()
            return holds, at, key
