"""Comparateur intraday v1.0, local et en lecture seule. Pas de connexion au courtier."""

from __future__ import annotations

import csv
import sys
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "2026-12-18_intraday"
sys.path.insert(0, str(BASE))

import etude as base  # noqa: E402
from etude import (  # noqa: E402
    MARKETS,
    MINUTE,
    PARIS,
    STRATEGIES,
    archive,
    check,
    default_paper_database_path,
    exit_path,
    factors,
)

from trading_ig_assistant.services.historical_timeframe_comparison import observations  # noqa: E402

HIST_END = datetime(2026, 12, 18, 14, 57, tzinfo=UTC)
EXT_END = datetime(2026, 12, 18, 15, 38, tzinfo=UTC)
FUTURE = datetime(2026, 12, 19, tzinfo=PARIS).astimezone(UTC)
CELLS = {"A": (5, 90), "B": (5, 180), "C": (15, 90), "D": (15, 180)}
WEIGHTS = ("1.5", "3")
DAY_END = 21
NO_ENTRY = 20


def local(t):
    return t.astimezone(PARIS).isoformat()


def save(path, records, header=()):
    rows = list(records)
    fields = list(dict.fromkeys([*header, *(k for r in rows for k in r if k[0] != "_")]))
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        w = csv.DictWriter(out, fields)
        w.writeheader()
        for row in rows:
            w.writerow({k: base.rounded(row.get(k)) for k in fields})


def read(end):
    # This process has no active runtime. Only change the end of the read-only importer.
    prev = base.END
    base.END = end.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        with archive(default_paper_database_path()) as db:
            return base.read_prices(db)
    finally:
        base.END = prev


def generate(bars):
    """Same M5 observations as published. Rebuild the closed M15 based solely on its prefix."""
    m5, m15 = factors(bars, 5), factors(bars, 15)
    for t, obs in observations(bars, 5).items():
        if not obs.signals or len({s.side for s in obs.signals}) != 1:
            continue
        aligned = t - (t.minute % 15) * MINUTE
        higher = m15.get(aligned)
        if higher is None or not higher[1] or t not in bars:
            continue
        signal = min(obs.signals, key=lambda s: STRATEGIES.index(s.strategy_id))
        sign = 1 if signal.side.value == "buy" else -1
        if higher[1] != sign:
            continue
        check(aligned <= t and aligned + 15 * MINUTE > t, "Alignement M15")
        check(higher[2] <= obs.available or aligned == t, "Date de réception M15 incohérente")
        check(m5[t][0] == obs.atr14, "ATR M5")
        ready = max(obs.available, higher[2])
        wait = bars[t]
        low, high = sorted((signal.invalidation, signal.target))
        if wait.bid.low <= low or wait.bid.high >= high:
            continue
        for strict in (False, True):
            at = t + MINUTE
            if strict:
                at = max(ready, wait.available).replace(second=0, microsecond=0) + MINUTE
            if (
                at.astimezone(PARIS).hour >= NO_ENTRY
                or at >= signal.valid_until_utc
                or at <= ready
                or at not in bars
                or any(t + k * MINUTE not in bars for k in range((at - t) // MINUTE))
            ):
                continue
            if strict:
                check(wait.available < at, "Précontrôle non disponible")
            lo, hi = signal.entry_zone
            bid, ask = bars[at].bid.open, bars[at].ask.open
            spread = ask - bid
            if not lo <= bid <= hi or not 0 < spread <= obs.atr14 / 2:
                continue
            entry = ask if sign == 1 else bid
            mid = (lo + hi) / 2 + (spread if sign == -1 else 0)
            levels = {
                n: (mid - sign * D(WEIGHTS[0]) * vol, mid + sign * D(WEIGHTS[1]) * vol)
                for n, vol in ((5, obs.atr14), (15, higher[0]))
            }
            if any(
                sign * (entry - sl) <= 0 or sign * (tp - entry) < sign * (entry - sl)
                for sl, tp in levels.values()
            ):
                continue
            yield (
                strict,
                at,
                levels,
                dict(
                    market=MARKETS[bars[at].epic],
                    paris=at.astimezone(PARIS).isoformat(timespec="minutes"),
                    part="early" if at.astimezone(PARIS).day < 17 else "later",
                    strategy=signal.strategy_id,
                    direction=sign,
                    aligned_m5=m5[t][1] == sign,
                    aligned_m15=True,
                    entry=entry,
                    spread=spread,
                    close_m5=local(t),
                    close_m15=local(aligned),
                    available_m15=local(higher[2]),
                    signal_ready=local(ready),
                    wait_ready=local(wait.available),
                    signal_delay_s=(ready - t).total_seconds(),
                    open_after_signal_s=(at - ready).total_seconds(),
                    open_after_wait_s=(at - wait.available).total_seconds(),
                    zone_low=lo,
                    zone_high=hi,
                    bid=bid,
                    ask=ask,
                    atr5=obs.atr14,
                    atr15=higher[0],
                    epic=bars[at].epic,
                    _at=at,
                    _ready=ready,
                ),
            )


def path(bars, last, at, levels, s, cell, archive_end):
    tf, cap = CELLS[cell]
    sl, tp = levels[tf]
    sign, entry = s["direction"], s["entry"]
    status, price, mins, release = exit_path(bars, at, sign, sl, tp, cap)
    cut = at.astimezone(PARIS).replace(hour=DAY_END, minute=0, second=0, microsecond=0)
    available = min(cap, (cut - at) // MINUTE)
    why = ""
    reason = {
        "time": "cut_21" if available < cap else "duration",
        "limit_gap": "limit",
        "double_stop": "stop",
        "gap": "unknown",
    }.get(status, status)
    if status == "gap":
        missing = at + mins * MINUTE
        if missing + MINUTE >= archive_end:
            why = "archive_end"
        elif missing <= last:
            why = "feed_gap"
        else:
            why = "series_end_unattested"
    risk = sign * (entry - sl)
    pnl = sign * (price - entry) if price is not None else None
    friction = D("0.20") * s["spread"]
    return dict(
        s,
        profile=cell,
        stop=sl,
        target=tp,
        risk=risk,
        status=status,
        minutes=mins,
        price=price,
        spread_R=s["spread"] / risk,
        net_R=pnl / risk if pnl is not None else None,
        stress_R=(pnl - friction) / (risk + friction) if pnl is not None else None,
        blocked_until=local(release),
        reason=reason,
        missing=why,
        atr_tf=tf,
        cap_min=cap,
        available_min=available,
        full_180=at + 180 * MINUTE <= cut,
        observed_until=local(at + mins * MINUTE),
        _end=release,
    )


def mark(rows):
    rows.sort(key=lambda r: (r["_at"], r["market"], r["profile"]))
    missing = {(r["market"], r["_at"]) for r in rows if r["price"] is None}
    busy = {}
    unique = set()
    for r in rows:
        key = (r["market"], r["profile"])
        check((*key, r["_at"]) not in unique, "Entrée en double")
        unique.add((*key, r["_at"]))
        prev = busy.get(key)
        r["kept"] = prev is None or r["_at"] >= prev["_end"]
        r["blocked_by"] = "" if r["kept"] else prev["paris"]
        if r["kept"]:
            busy[key] = r
        r["paired"] = (r["market"], r["_at"]) not in missing
    return rows


def reproduce(rows):
    ref = {
        (r["market"], r["paris"], r["profile"]): r
        for r in csv.DictReader(
            (BASE / "entrees_m5.csv").read_text(encoding="utf-8-sig").splitlines()
        )
    }
    check(len(ref) * 2 == len(rows) == 884, "Historique différent")
    for row in rows:
        if row["profile"] not in "AD":
            continue
        b = ref[row["market"], row["paris"], "M5" if row["profile"] == "A" else "M15"]
        for k in b:
            if k == "profile":
                continue
            value = base.rounded(row[k])
            check(("" if value is None else str(value)) == b[k], f"Différence témoin {k}")


def compute(groups, start, end, root, baseline=False):
    variants = {False: [], True: []}
    for bars in groups.values():
        if not bars or max(bars) < start:
            continue
        last = max(bars)
        for strict, at, levels, s in generate(bars):
            if start <= at < end:
                variants[strict].extend(path(bars, last, at, levels, s, c, end) for c in CELLS)
    for strict, rows in variants.items():
        dest = root / "causal" if strict else root
        mark(rows)
        if not strict and baseline:
            reproduce(rows)
        print(dest.name, len(rows), Counter((r["profile"], r["reason"]) for r in rows if r["kept"]))
        save(dest / "parcours.csv", rows)
    return variants


if __name__ == "__main__":
    compute(
        read(HIST_END),
        datetime.fromisoformat(base.START).replace(tzinfo=UTC),
        HIST_END,
        HERE / "resultats",
        True,
    )
