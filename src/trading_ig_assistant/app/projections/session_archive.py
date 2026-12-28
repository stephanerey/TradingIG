"""Read a single IG environment without changing its schema, journal or preferences.

Both source tables are append-only. A read snapshot and the sequence number
of each table suffice to pick up late arrivals and immutable corrections.
The PRICE journal lacks an instrument index, so share its pass across the
account's two eligible EPICs. Nothing from this cache is written to disk.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from threading import RLock

from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.services.cfd_catalogue_evidence import CATALOGUE_EVIDENCE_EVENT
from trading_ig_assistant.services.price_minute_archive import (
    PRICE_EPICS,
    PRICE_EVENT,
    decode_demo_price,
)
from trading_ig_assistant.services.session_history import (
    Bar,
    Closure,
    SessionHistory,
    _valid,
    aggregate,
    build_history,
)

_LIMIT = 6 * 25 * 60  # six Paris dates, including a daylight saving transition
_LOCK = RLock()


@dataclass(frozen=True)
class Supplement:
    account_ref: str
    epic: str
    expiry: str
    bars: tuple[Bar, ...] = ()
    issues: tuple[str, ...] = ()


def expiry_since(path: Path, epic: str, expiry: str, now: datetime) -> datetime | None:
    """Earliest dated observation of the current contract following its last roll.

    The history endpoint can omit expiry. A recycled EPIC alone cannot identify
    older prices. Stop at any contradiction, including a missing expiry.
    """
    boundary = None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        # A partial scan can only shorten the provable range.
        rows = db.execute(
            "SELECT timestamp_utc,payload_json FROM journal_events "
            "WHERE sequence > (SELECT coalesce(max(sequence),0)-50000 FROM journal_events) "
            "AND event_type=? AND instrument_id=? AND account_ref='public:demo:catalogue' "
            "ORDER BY sequence DESC LIMIT 100", (CATALOGUE_EVIDENCE_EVENT, epic),
        )
        for ts, raw in rows:
            at = datetime.fromisoformat(ts)
            if at > now:
                continue
            event = json.loads(raw)
            fields = event["fields"]
            instrument = fields["instrument"]
            if (
                event.get("source") not in {"batch_v2", "detail_v3"}
                or fields.get("epic", epic) != epic or instrument.get("epic") != epic
                or instrument.get("expiry") != expiry
                or at.utcoffset() != timedelta(0) or boundary is not None and at > boundary
            ):
                break
            boundary = at
    return boundary


@dataclass
class _Tail:
    seq: int = 0
    as_of: datetime | None = None
    deferred: datetime | None = None
    rows: dict = field(default_factory=dict)
    issues: set[str] = field(default_factory=set)

    def advance(self, now, seq):
        if (
            self.as_of and now < self.as_of or seq < self.seq
            or self.deferred and self.deferred <= now
        ):
            self.rows.clear()
            self.issues.clear()
            self.seq = 0
            self.deferred = None
        self.as_of = now

    def future(self, at):
        if at <= self.as_of:
            return False
        if self.deferred is None or at < self.deferred:
            self.deferred = at
        return True


@lru_cache(maxsize=16)
def _tail(identity, account, scope):
    return _Tail()


def _prices(db, identity, account, epic, expiry, now, issues):
    state = _tail(identity, account, "PRICE")
    seq = db.execute("SELECT coalesce(max(sequence),0) FROM journal_events").fetchone()[0]
    state.advance(now, seq)
    if seq > state.seq:
        counts = dict.fromkeys(PRICE_EPICS, 0)
        scope = "demo-price-m1:" + account
        events = db.execute(
            "SELECT event_id,timestamp_utc,correlation_id,instrument_id,payload_json "
            "FROM journal_events WHERE sequence>? AND event_type=? AND account_ref=? "
            "ORDER BY sequence DESC", (state.seq, PRICE_EVENT, scope),
        )
        for uid, ts, cid, instrument, raw in events:
            if instrument not in PRICE_EPICS or counts[instrument] >= _LIMIT:
                continue
            try:
                at = datetime.fromisoformat(ts)
                if state.future(at):
                    continue
                event = JournalEvent(uid, at, PRICE_EVENT, cid, scope, instrument, json.loads(raw))
                price = decode_demo_price(event)
                if price is None or price.account_ref != account:
                    raise ValueError
            except (TypeError, ValueError, ArithmeticError, OverflowError):
                state.issues.add(instrument)
                continue
            counts[instrument] += 1
            b, a = price.bid, price.ask
            state.rows[instrument, b.timestamp] = (
                price.expiry, price.currency,
                Bar(b.timestamp, price.available, 1, b.open, b.high, b.low, b.close,
                    "PRICE", price.run, (a.open, a.high, a.low, a.close), price.available),
            )
        for instrument in PRICE_EPICS:
            keys = sorted(k for k in state.rows if k[0] == instrument)
            for k in keys[:-_LIMIT]:
                del state.rows[k]
        state.seq = seq
    if epic in state.issues:
        issues.add("Minute PRICE invalide exclue")
    result = []
    terms = None
    for key in sorted((k for k in state.rows if k[0] == epic), reverse=True):
        archived_expiry, currency, bar = state.rows[key]
        if archived_expiry != expiry or (terms and terms != currency):
            # A rollover separates two different products, even under the same EPIC.
            if not result:
                issues.add("Devise ou échéance PRICE différente de celle demandée")
            break
        terms = currency
        result.append(bar)
    return result


def _chart(db, identity, account, epic, now, issues, *, price_active, environment):
    state = _tail(identity, account, (environment, epic, price_active))
    seq = db.execute("SELECT coalesce(max(sequence),0) FROM market_candles").fetchone()[0]
    state.advance(now, seq)
    if seq > state.seq:
        for n in (1, 5, 15, 60):
            # Keep pre-session warmup for native technical resolutions, not tick execution.
            capacity = _LIMIT // n + (200 if n != 1 else 0)
            for side in ("bid", "ask"):
                if price_active and n == 1 and side == "ask":
                    continue
                series = state.rows.setdefault((side, n), {})
                table = "market_candles NOT INDEXED" if state.seq else "market_candles"
                source = db.execute(
                    "SELECT timestamp_utc,ingested_at_utc,correction_version,quality,"
                    f"open_value,high_value,low_value,close_value FROM {table} "
                    "WHERE sequence>? AND environment=? AND account_ref=? AND source_epic=? "
                    "AND price_basis=? AND resolution_seconds=? "
                    "ORDER BY timestamp_utc DESC,correction_version DESC",
                    (state.seq, environment, account, epic, side, n * 60),
                )
                for stamp, received, revision, quality, *ohlc in source:
                    try:
                        t = datetime.fromisoformat(stamp)
                        at = datetime.fromisoformat(received)
                        if state.future(at):
                            continue
                        if t in series and revision <= series[t][0]:
                            continue
                        if t.utcoffset() != timedelta(0) or at.utcoffset() != timedelta(0):
                            raise ValueError
                        series[t] = revision, None
                        if quality == "closed":
                            # As in intraday_journal, even an IG end-of-candle
                            # flag received early must wait until the bar ends.
                            ready = max(at, t + timedelta(minutes=n))
                            bar = Bar(t, ready, n, *map(Decimal, ohlc))
                            series[t] = revision, bar
                    except (ArithmeticError, ValueError, TypeError, OverflowError):
                        state.issues.add("Bougie CHART invalide exclue")
                    if not state.seq and len(series) >= capacity:
                        break
                for t in sorted(series)[:-capacity]:
                    del series[t]
        state.seq = seq
    issues.update(state.issues)
    rows = []
    for (side, n), series in state.rows.items():
        if side != "bid":
            continue
        if price_active and n == 1:
            # PRICE owns the minute and trigger series. A separate, complete
            # quarter or hour can restore context without patching any
            # PRICE gap with individual CHART minutes.
            minutes = tuple(
                bar for _, (_, bar) in sorted(series.items())
                if bar is not None and bar.ready <= now and _valid(bar.ohlc)
            )
            rows.extend(aggregate(minutes, 15))
            rows.extend(aggregate(minutes, 60))
            continue
        asks = state.rows["ask", n]
        for t, (_, bar) in series.items():
            if bar is None:
                continue
            if t in asks and (ask := asks[t][1]) is not None and ask.ready <= now:
                bar = replace(bar, ask=ask.ohlc, ask_ready=ask.ready)
            rows.append(bar)
    return rows


def load_history(
    path: Path, account_ref: str, epic: str, expiry: str, now: datetime, *,
    environment: str = "demo", closures: tuple[Closure, ...] = (),
    supplement: Supplement | None = None,
) -> SessionHistory:
    """Use only the requested EPIC. CHART has no archived expiry for dated futures."""
    issues = set()
    rows = []
    use_price = environment == "demo" and epic in PRICE_EPICS
    if now.utcoffset() != timedelta(0):
        raise ValueError("Coupure UTC requise")
    if environment not in {"demo", "live"}:
        issues.add("Environnement inconnu")
    elif not account_ref or account_ref.endswith(":unknown") or not epic or not expiry:
        issues.add("Compte, EPIC ou échéance non attesté")
    elif not path or not path.is_file():
        issues.add("Archive locale absente")
    elif expiry not in {"-", "DFB"} and not use_price:
        issues.add("Échéance datée absente des archives CHART")
    else:
        try:
            path = path.resolve()
            stat = path.stat()
            identity = (path, stat.st_dev, stat.st_ino)
            uri = path.as_uri() + "?mode=ro"
            with _LOCK, closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                if use_price:
                    rows.extend(_prices(db, identity, account_ref, epic, expiry, now, issues))
                # When the latest PRICE terms contradict the request, never
                # try to rescue it with CHART (which carries no expiry).
                if expiry in {"-", "DFB"} and (not use_price or rows or not issues):
                    rows.extend(_chart(db, identity, account_ref, epic, now, issues,
                                       price_active=bool(rows), environment=environment))
        except (OSError, sqlite3.Error):
            issues.add("Lecture des archives locales incomplète")
        if (
            environment == "demo" and supplement
            and (supplement.account_ref, supplement.epic, supplement.expiry)
            == (account_ref, epic, expiry)
        ):
            issues.update(supplement.issues)
            rows.extend(
                b for b in supplement.bars
                if b.source == "REST" and b.minutes in (5, 60) and b.ready <= now
            )
    if not rows:
        issues.add("Aucune bougie du contrat exact dans les archives")
    return build_history(epic, expiry, rows, now, closures=closures, issues=issues)

