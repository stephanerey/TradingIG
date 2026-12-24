"""Shared scheduled-event protection. Only exact, locally recognised events get a gate."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.services.market_sentiment_service import (
    FED_HOLD_AFTER,
    FED_HOLD_BEFORE,
    _calendar_timing,
)

_MATERIAL = re.compile(
    r"fomc meeting|fomc press conference|fomc rate decision|flash estimate inflation euro area|"
    r"monetary policy decision|interest rate decision|"
    r"employment situation|nonfarm payroll|consumer price index|inflation \(hicp\)|"
    r"gross domestic product.*advance estimate|weekly petroleum status report|"
    r"opec.*(?:meeting|decision)",
    re.IGNORECASE,
)


def is_informational(item: WatchItem) -> bool:
    try:
        host = urlsplit(item.source_url or "").hostname
    except ValueError:
        return False
    return (
        host == "www.bea.gov"
        and re.fullmatch(
            r"U\.?S\.? International Transactions and Investment Position"
            r"(?:,? (?:[1-4](?:st|nd|rd|th)|First|Second|Third|Fourth) Quarter \d{4})?",
            " ".join(item.title.split()), re.IGNORECASE,
        ) is not None
    )


@dataclass(frozen=True)
class Protection:
    key: str
    market: str
    start: datetime
    end: datetime
    title: str
    received: datetime
    published: datetime | None = None
    kind: str = "SCHEDULED"
    sides: tuple[str, ...] = ("buy", "sell")


def material_calendar(item: WatchItem) -> bool:
    if item.verification != "official" or not item.source_url or is_informational(item):
        return False
    at = item.scheduled_at_utc
    if not at and not item.scheduled_date:
        return False
    if _MATERIAL.search(item.title):
        return True
    # Probe the existing classifier at the scheduled instant, independently of
    # neighbouring events. Include EIA and documented Eurostat release times.
    return bool(at and _calendar_timing(
        (item,), at, FED_HOLD_BEFORE, calendar_covered=True,
    ).timing == "hold")


def scheduled(item: WatchItem, now: datetime) -> tuple[Protection, ...]:
    at = item.scheduled_at_utc
    received = item.evidence_received_at_utc or item.observed_at_utc
    if (
        at is None or received > now or item.observed_at_utc > now
        or not (item.source_url or "").startswith("https://") or not material_calendar(item)
    ):
        return ()
    return tuple(
        Protection(item.item_id, market.value, max(received, at - FED_HOLD_BEFORE),
                   at + FED_HOLD_AFTER, item.title, received, item.published_at_utc)
        for market in item.markets if received < at + FED_HOLD_AFTER
    )
