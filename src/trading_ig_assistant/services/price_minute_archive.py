"""Descriptive DEMO minutes from paired PRICE ticks, isolated from IG CHART data."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import TYPE_CHECKING
from uuid import uuid4

from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import Candle

if TYPE_CHECKING:
    from trading_ig_assistant.persistence.repositories import JournalEventRepository
    from trading_ig_assistant.services.manual_demo_execution import DemoQuote

PRICE_EVENT = "demo_price_m1"
PRICE_EPICS = frozenset({"IX.D.NASDAQ.IEN.IP", "EN.D.CL.FWE3.IP"})
_SCOPE = "demo-price-m1:"
_ACCOUNT = re.compile(r"ig-account:[0-9a-f]{16}")
_MINUTE = timedelta(minutes=1)


def _identity(scope: str, epic: str, when: datetime) -> str:
    # First observation wins. Concurrent sessions cannot overwrite the same M1.
    key = f"{scope}|{epic}|{when.isoformat()}"
    return f"{PRICE_EVENT}:{sha256(key.encode()).hexdigest()}"


def _extend(bar: Candle, value: Decimal) -> Candle:
    return replace(bar, high=max(bar.high, value), low=min(bar.low, value), close=value)


def _ohlc(bar: Candle) -> list[str]:
    return [str(x) for x in (bar.open, bar.high, bar.low, bar.close)]


@dataclass(frozen=True)
class PriceMinute:
    """One local observation. It is neither a CHART candle nor a fillable quote."""

    account_ref: str
    epic: str
    currency: str
    expiry: str | None
    run: str
    bid: Candle
    ask: Candle
    first: datetime
    last: datetime
    ticks: int
    available: datetime

    @property
    def series(self) -> tuple[str, str, str, str | None, str]:
        return self.account_ref, self.epic, self.currency, self.expiry, self.run

    def _event(self) -> JournalEvent:
        scope = _SCOPE + self.account_ref
        start = self.bid.timestamp
        uid = _identity(scope, self.epic, start)
        return JournalEvent(
            uid, self.available, PRICE_EVENT, uid, scope, self.epic,
            payload={
                "schema": 1, "source": "PRICE", "environment": "demo", "seconds": 60,
                "start": start.isoformat(), "first": self.first.isoformat(),
                "last": self.last.isoformat(), "ticks": self.ticks, "run": self.run,
                "currency": self.currency, "expiry": self.expiry,
                "bid": _ohlc(self.bid), "ask": _ohlc(self.ask),
            },
        )


class DemoPriceMinutes:
    """One accumulator per exact EPIC. Call reset on stream or subscription breaks."""

    def __init__(self) -> None:
        self._active: dict[str, PriceMinute] = {}
        self._primed: set[str] = set()

    def reset(self, epic: str | None = None) -> None:
        if epic is None:
            self._active.clear()
            self._primed.clear()
        else:
            self._active.pop(epic, None)
            self._primed.discard(epic)

    def update(
        self, account_ref: str, epic: str, currency: str, expiry: str | None,
        pair: DemoQuote, *, now: datetime,
    ) -> JournalEvent | None:
        if (
            epic not in PRICE_EPICS or not _ACCOUNT.fullmatch(account_ref)
            or not re.fullmatch("[A-Z]{3}", currency) or pair.spread_at(now) is None
            or now.utcoffset() != timedelta(0)
        ):
            return None
        observed = pair.observed_at_utc.astimezone(UTC)
        minute = observed.replace(second=0, microsecond=0)
        active = self._active.get(epic)
        if active and active.series[:4] != (account_ref, epic, currency, expiry):
            self.reset(epic)
            active = None
        if active is not None:
            if observed < active.last:
                return None
            if minute == active.bid.timestamp:
                self._active[epic] = replace(
                    active, bid=_extend(active.bid, pair.bid), ask=_extend(active.ask, pair.offer),
                    last=observed, ticks=active.ticks + 1,
                )
                return None
        continuous = active is not None and minute == active.bid.timestamp + _MINUTE
        closed = None
        if continuous and active is not None:
            if epic in self._primed and now < minute + _MINUTE:
                closed = replace(active, available=now)._event()
            self._primed.add(epic)
            run = active.run
        else:
            # First bucket after connection or gap may have started mid-minute.
            self._primed.discard(epic)
            run = uuid4().hex
        self._active[epic] = PriceMinute(
            account_ref, epic, currency, expiry, run,
            Candle(minute, pair.bid, pair.bid, pair.bid, pair.bid),
            Candle(minute, pair.offer, pair.offer, pair.offer, pair.offer),
            observed, observed, 1, now,
        )
        return closed


def decode_demo_price(event: JournalEvent) -> PriceMinute | None:
    """Read only our schema, paired prices and causal availability. Fail closed."""
    p = event.payload
    epic = event.instrument_id
    account = event.account_ref.removeprefix(_SCOPE)
    if (
        event.event_type != PRICE_EVENT or epic not in PRICE_EPICS
        or not event.account_ref.startswith(_SCOPE) or not _ACCOUNT.fullmatch(account)
    ):
        return None
    try:
        start, first, last = (datetime.fromisoformat(p[k]) for k in ("start", "first", "last"))
        bid, ask = (tuple(map(Decimal, p[k])) for k in ("bid", "ask"))
        if (
            len(bid) != 4 or len(ask) != 4
            or not all(v.is_finite() and v > 0 for v in bid + ask)
            or any(b > a for b, a in zip(bid, ask, strict=True))
            or any(not (lo <= o <= hi and lo <= c <= hi) for o, hi, lo, c in (bid, ask))
            or start.second or start.microsecond
            or any(t.utcoffset() != timedelta(0) for t in (start, first, last))
            or not start <= first <= last < start + _MINUTE
            or not start + _MINUTE <= event.timestamp_utc < start + 2 * _MINUTE
            or not re.fullmatch("[a-f0-9]{32}", p["run"])
            or not re.fullmatch("[A-Z]{3}", p["currency"])
            or p["expiry"] is not None and not isinstance(p["expiry"], str)
            or type(p["ticks"]) is not int or p["ticks"] < 1
        ):
            return None
        row = PriceMinute(
            account, epic, p["currency"], p["expiry"], p["run"],
            Candle(start, *bid), Candle(start, *ask), first, last, p["ticks"], event.timestamp_utc,
        )
        return row if row._event() == event else None
    except (KeyError, TypeError, ArithmeticError, ValueError, OverflowError):
        return None


def load_demo_price_bids(
    repository: JournalEventRepository, account_ref: str, epic: str, *,
    as_of_utc: datetime, limit: int = 400,
) -> tuple[Candle, ...]:
    """Latest contiguous PRICE run in chronological order for descriptive DEMO plans."""
    if (
        epic not in PRICE_EPICS or not _ACCOUNT.fullmatch(account_ref)
        or as_of_utc.utcoffset() != timedelta(0) or limit <= 0
    ):
        return ()
    rows = repository.recent_events_for_instrument(
        account_ref=_SCOPE + account_ref, instrument_id=epic,
        event_types=(PRICE_EVENT,), limit=limit,
    )
    result: list[Candle] = []
    previous = None
    for event in rows:
        if event.timestamp_utc > as_of_utc:
            continue
        row = decode_demo_price(event)
        if (
            row is None or row.account_ref != account_ref or row.epic != epic
            or previous is not None and (
                row.series != previous.series
                or row.bid.timestamp + _MINUTE != previous.bid.timestamp
            )
        ):
            break
        result.append(row.bid)
        previous = row
    return tuple(reversed(result))
