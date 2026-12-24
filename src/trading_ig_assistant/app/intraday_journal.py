"""Private Intraday 1.1 recording. The application database is only opened read-only."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import fields, is_dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.services.demo_calendar import Protection
from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, Minute
from trading_ig_assistant.services.intraday_context import Bias
from trading_ig_assistant.services.intraday_engine import MARKETS, Context, IntradayEngine, Quote
from trading_ig_assistant.services.intraday_money import MoneyEvidence
from trading_ig_assistant.services.price_minute_archive import (
    PRICE_EPICS,
    PRICE_EVENT,
    decode_demo_price,
)

_TYPES = {
    c.__name__: c
    for c in (
        Context,
        Quote,
        Bias,
        AnalysisCandle,
        Minute,
        MoneyEvidence,
        Protection,
    )
}


def _encode(obj):
    if isinstance(obj, datetime):
        return {"utc": obj.isoformat()}
    if isinstance(obj, Decimal):
        return {"decimal": str(obj)}
    if is_dataclass(obj) and type(obj).__name__ in _TYPES:
        return {"type": type(obj).__name__, "data": [getattr(obj, f.name) for f in fields(obj)]}
    raise TypeError(type(obj).__name__)


def _decode(obj):
    if "utc" in obj and len(obj) == 1:
        return datetime.fromisoformat(obj["utc"])
    if "decimal" in obj:
        return Decimal(obj["decimal"])
    if "type" in obj:
        return _TYPES[obj["type"]](*(tuple(v) if isinstance(v, list) else v for v in obj["data"]))
    return obj


def _dump(obj):
    return json.dumps(obj, default=_encode, ensure_ascii=False, separators=(",", ":"))


def price_bar(event, account):
    b = decode_demo_price(event)
    if not b or b.account_ref != account or b.epic not in PRICE_EPICS:
        raise ValueError("Série PRICE incompatible")

    def candle(c):
        return AnalysisCandle(c.timestamp, c.open, c.high, c.low, c.close)

    series = hashlib.sha256(repr(b.series).encode()).hexdigest()
    return Minute(b.epic, candle(b.bid), candle(b.ask), b.available), series


def history(path, account, epics, now):
    """Read the exact contiguous suffix, never merge streams, revisions or owners."""
    if not path or not path.is_file():
        return
    upper = (now + timedelta(seconds=1)).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%S")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for epic in epics:
            if epic not in MARKETS:
                continue
            rows = []
            if epic in PRICE_EPICS:
                source = db.execute(
                    "SELECT event_id,timestamp_utc,correlation_id,account_ref,"
                    "instrument_id,payload_json "
                    "FROM journal_events WHERE event_type=? AND account_ref=? AND instrument_id=? "
                    "AND timestamp_utc<? ORDER BY timestamp_utc DESC, sequence DESC",
                    (PRICE_EVENT, "demo-price-m1:" + account, epic, upper),
                )

                def pairs(source=source, epic=epic):
                    for uid, ts, cid, scope, instrument, raw in source:
                        event = JournalEvent(
                            uid,
                            datetime.fromisoformat(ts),
                            PRICE_EVENT,
                            cid,
                            scope,
                            instrument,
                            json.loads(raw),
                        )
                        if event.timestamp_utc <= now:
                            yield price_bar(event, account)
            else:
                source = db.execute(
                    """
                    SELECT b.timestamp_utc,b.open_value,b.high_value,b.low_value,b.close_value,
                           a.open_value,a.high_value,a.low_value,a.close_value,
                           b.ingested_at_utc,a.ingested_at_utc
                    FROM market_candles b JOIN market_candles a
                    ON b.timestamp_utc=a.timestamp_utc AND b.source_epic=a.source_epic
                     AND b.environment=a.environment AND b.account_ref=a.account_ref
                     AND b.resolution_seconds=a.resolution_seconds
                    WHERE b.environment='demo' AND b.account_ref=? AND b.source_epic=?
                     AND b.resolution_seconds=60 AND b.price_basis='bid' AND a.price_basis='ask'
                     AND b.quality='closed' AND a.quality='closed'
                     AND b.correction_version=1 AND a.correction_version=1
                     AND b.ingested_at_utc<? AND a.ingested_at_utc<?
                    ORDER BY b.timestamp_utc DESC
                    """,
                    (account, epic, upper, upper),
                )

                def pairs(source=source, epic=epic):
                    for row in source:
                        t = datetime.fromisoformat(row[0])
                        at = max(t + MINUTE, *map(datetime.fromisoformat, row[9:11]))
                        if at > now:
                            continue
                        yield (
                            Minute(
                                epic,
                                AnalysisCandle(t, *map(Decimal, row[1:5])),
                                AnalysisCandle(t, *map(Decimal, row[5:9])),
                                at,
                            ),
                            "chart",
                        )

            try:
                for bar, series in pairs():
                    if rows and (
                        rows[-1][1] != series
                        or rows[-1][0].bid.timestamp_utc != bar.bid.timestamp_utc + MINUTE
                    ):
                        if rows[-1][0].bid.timestamp_utc == bar.bid.timestamp_utc:
                            rows.pop()
                        break
                    rows.append((bar, series))
            except (ValueError, ArithmeticError):
                yield "invalid", epic
            yield from reversed(rows)


def run_event(engine, kind, value):
    if kind == "session":
        at, epics = value
        engine.advance(at)
        for e, tr in engine.tracks.items():
            if tr.bars or tr.pending or any(k[0] == e for k in engine.opened):
                engine.interrupt(e, "Reconnexion · série interrompue")
            tr.ctx = tr.last = tr.last_money = None
            tr.assisted = ""
            if e in epics:
                engine.log(e, "session")
    elif kind == "decision":
        epic, closed, at = value
        engine.advance(at)
        tr = engine.tracks[epic]
        setup = tr.pending[5]
        if setup.closed != closed or at < setup.ready:
            raise ValueError("Décision incohérente avec l’attente")
        tr.pending[5] = replace(setup, ready=at)
        engine.log(epic, "decision", closed=closed, available=setup.ready, ready=at)
    elif kind == "pulse":
        engine.advance(max(engine.now, value))
    elif kind == "depth":
        for epic in value:
            t = engine.tracks[epic]
            engine.log(epic, "depth", m15=t.m15, minutes=len(t.bars))
    elif kind == "warm":
        engine.minute(*value, warm=True)
    elif kind == "minute":
        engine.minute(*value)
    elif kind == "context":
        engine.context(value)
    elif kind == "quote":
        engine.quote(value)
    elif kind == "gap":
        engine.interrupt(*value)
    else:
        raise ValueError("Événement intraday inconnu")


def replay_events(db, end=None, *, restore=False):
    eng = IntradayEngine()
    for at, kind, raw in db.execute("SELECT at,kind,payload FROM inputs ORDER BY seq"):
        if end and datetime.fromisoformat(at) >= end:
            break
        eng.advance(datetime.fromisoformat(at))
        run_event(eng, kind, json.loads(raw, object_hook=_decode))
        if restore:
            eng.records.clear()
    return eng


class LocalJournal:
    """Atomic input and two distinct outputs. A restart can reproduce the state."""

    def __init__(self, path: Path | None, account: str):
        key = hashlib.sha256(account.encode()).hexdigest()[:20]
        self.path = path.with_name(f"intraday-1.1-{key}.sqlite3") if path else ":memory:"
        self.db = sqlite3.connect(self.path, timeout=2)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS inputs(seq INTEGER PRIMARY KEY,"
            "at TEXT,kind TEXT,payload TEXT)"
        )
        for table in ("theory", "money"):
            self.db.execute(
                f"CREATE TABLE IF NOT EXISTS {table}(seq INTEGER,utc TEXT,"
                "epic TEXT,event TEXT,lane TEXT,payload TEXT)"
            )
        self.engine = replay_events(self.db, restore=True)

    def push(self, kind, value):
        eng = self.engine
        had_open = bool(eng.opened)
        run_event(eng, kind, value)
        # Irrelevant ticks have no effect on a future decision, except for marking
        # an open monetary portfolio. Store ticks while any position is tracked.
        if kind == "quote" and not had_open and not eng.records and not eng.opened:
            return
        seq = self.db.execute(
            "INSERT INTO inputs(at,kind,payload) VALUES(?,?,?)",
            (eng.now.isoformat(), kind, _dump(value)),
        ).lastrowid
        for r in eng.records:
            table = "money" if r["lane"].startswith("eur") else "theory"
            self.db.execute(
                f"INSERT INTO {table} VALUES(?,?,?,?,?,?)",
                (seq, r["utc"].isoformat(), r["epic"], r["event"], r["lane"], _dump(r)),
            )
        eng.records.clear()

    def close(self):
        self.db.commit()
        self.db.close()
