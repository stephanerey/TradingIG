"""Étude figée, hors ligne, des sorties à risque normalisé. Lancer depuis la racine."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path
from statistics import median

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from scripts.replay_analysis_cases import archive, check, scanner_rows  # noqa: E402
from scripts.replay_price_minutes import _bar  # noqa: E402
from scripts.replay_timeframes import load  # noqa: E402
from trading_ig_assistant.app.config import default_paper_database_path  # noqa: E402
from trading_ig_assistant.domain.journal import JournalEvent  # noqa: E402
from trading_ig_assistant.services.demo_decision import STRATEGIES  # noqa: E402
from trading_ig_assistant.services.historical_timeframe_comparison import (  # noqa: E402
    MINUTE,
    PARIS,
    Minute,
)
from trading_ig_assistant.services.indicator_service import _ema_series_values  # noqa: E402
from trading_ig_assistant.services.price_minute_archive import (  # noqa: E402
    PRICE_EPICS,
    PRICE_EVENT,
    decode_demo_price,
)

START = "2026-12-08T00:00:00"
END = "2026-12-18T14:57:00"
MARKETS = {
    "IX.D.CAC.IMF.IP": "France 40",
    "CS.D.CFEGOLD.CEF.IP": "Or Spot",
    "IX.D.NASDAQ.IEN.IP": "US Tech 100",
    "EN.D.CL.FWE3.IP": "Pétrole US",
}
HORIZONS = {"M1": 15, "M5": 90, "M15": 180, "M15-court": 180}
ZERO = D(0)


def read_prices(db):
    owners = db.execute(
        "SELECT DISTINCT account_ref FROM market_candles WHERE environment='demo' "
        "AND timestamp_utc>=? AND timestamp_utc<? AND source_epic IN (?,?)",
        (START, END, *list(MARKETS)[:2]),
    ).fetchall()
    check(len(owners) == 1, "Ambiguous scope")
    owner = owners[0][0]
    groups = {}
    seen = set()
    for epic in MARKETS.keys() - PRICE_EPICS:
        groups[epic, "chart"] = load(db, owner, epic, START, END)[0]
    for uid, stamp, cid, scope, epic, raw in db.execute(
        "SELECT event_id,timestamp_utc,correlation_id,account_ref,instrument_id,payload_json "
        "FROM journal_events WHERE event_type=? AND timestamp_utc>=? AND timestamp_utc<? "
        "ORDER BY sequence",
        (PRICE_EVENT, START, END),
    ):
        bar = decode_demo_price(
            JournalEvent(
                uid,
                datetime.fromisoformat(stamp),
                PRICE_EVENT,
                cid,
                scope,
                epic,
                json.loads(raw),
            )
        )
        check(bar is not None and bar.account_ref == owner, "Unverified PRICE pair")
        t = bar.bid.timestamp
        check((epic, t) not in seen, "Duplicate PRICE")
        seen.add((epic, t))
        groups.setdefault((epic, bar.series), {})[t] = Minute(
            epic,
            _bar(bar.bid),
            _bar(bar.ask),
            bar.available,
        )
    return groups


def read_signals(db, epic):
    """Keep the first observed value of a signal, only within its own minute."""
    by_time = defaultdict(dict)
    for seen, payload in scanner_rows(db, epic, START, END):
        sig = payload["signal"]
        if (
            sig["side"] not in ("buy", "sell")
            or sig["data_state"] != "ready"
            or payload["closed_candle_window"]["timeframe"] != "M1"
            or "price_basis:bid" not in sig["provenance"]
            or sig["strategy_id"] not in STRATEGIES
        ):
            continue
        quality = next(c for c in payload["scanner"]["components"] if c["name"] == "data_quality")
        t = datetime.fromisoformat(sig["generated_at_utc"])
        if quality["veto"] or not t <= seen < t + MINUTE:
            continue
        by_time[t].setdefault(sig["signal_id"], (seen, sig))
    return by_time


def factors(bars, step):
    """Complete BID buckets only. Reset Wilder and EMA histories across every gap."""
    values, closes, tr = {}, [], []
    previous_end = None
    vol = ZERO
    for t in sorted(bars):
        if t.minute % step:
            continue
        bucket = [bars[t + k * MINUTE] for k in range(step) if t + k * MINUTE in bars]
        if len(bucket) != step:
            continue
        if t != previous_end:
            closes, tr = [], []
        hi = max(b.bid.high for b in bucket)
        lo = min(b.bid.low for b in bucket)
        prev = closes[-1] if closes else lo
        tr.append(max(hi - lo, abs(hi - prev), abs(lo - prev)))
        closes.append(bucket[-1].bid.close)
        previous_end = t + step * MINUTE
        if len(tr) < 14:
            continue
        vol = sum(tr) / 14 if len(tr) == 14 else (13 * vol + tr[-1]) / 14
        direction = 0
        if len(closes) >= 24:
            fast = _ema_series_values(closes, 9)[-1]
            slow = _ema_series_values(closes, 21)
            if fast > slow[-1] > slow[-4]:
                direction = 1
            if fast < slow[-1] < slow[-4]:
                direction = -1
        values[previous_end] = (vol, direction, max(b.available for b in bucket))
    return values


def setups(epic, bars, events, counts):
    five, fifteen = factors(bars, 5), factors(bars, 15)
    until = None
    for t in sorted(events):
        if t - MINUTE not in bars:
            continue
        counts["directional_minutes"] += 1
        if until is not None and t < until:
            continue
        rows = list(events[t].values())
        if len({s["side"] for _, s in rows}) > 1:
            continue
        sign = 1 if rows[0][1]["side"] == "buy" else -1
        entry_at = t + MINUTE
        if entry_at.astimezone(PARIS).hour >= 20:
            continue
        f5, f15 = five.get(t - t.minute % 5 * MINUTE), fifteen.get(t - t.minute % 15 * MINUTE)
        if not f5 or not f15:
            continue
        # The last complete bucket must belong to this uninterrupted series.
        if any(t - k * MINUTE not in bars for k in range(1, t.minute % 15 + 1)):
            continue
        ready = max(max(s[0] for s in rows), bars[t - MINUTE].available, f5[2], f15[2])
        if ready >= entry_at:
            continue
        counts["history_ready"] += 1
        prior = {(s["strategy_id"], s["side"]) for _, s in events.get(t - MINUTE, {}).values()}
        multi = len({s["strategy_id"] for _, s in rows}) >= 2

        def confirmations(sig, past=prior, aligned=f5[1] == sign, diverse=multi):
            return sum(((sig["strategy_id"], sig["side"]) in past, aligned, diverse))

        signal = min(
            (s for _, s in rows),
            key=lambda s: (
                -confirmations(s),
                STRATEGIES.index(s["strategy_id"]),
                s["signal_id"],
            ),
        )
        if not confirmations(signal):
            continue
        if entry_at >= datetime.fromisoformat(signal["valid_until_utc"]):
            continue
        if entry_at not in bars or t not in bars:
            continue
        first = bars[entry_at]
        bid, ask = first.bid.open, first.ask.open
        low, high = map(D, signal["entry_zone"])
        if not low <= bid <= high or ask <= bid:
            continue
        counts["in_zone"] += 1
        spread = ask - bid
        entry = ask if sign == 1 else bid
        shift = ZERO if sign == 1 else spread
        stop, target = D(signal["invalidation"]), D(signal["target"])
        center = (high + low) / 2
        atr = D(dict(signal["features"])["atr"])
        # All profiles see the same confirmed M1 and the same executable side.
        base_risk = sign * (entry - stop - shift)
        base_gain = sign * (target + shift - entry)
        if base_risk <= 0 or base_gain < base_risk:
            counts["ratio_rejected"] += 1
            continue
        if spread > atr / 2:
            counts["spread_rejected"] += 1
            continue
        if bars[t - MINUTE].bid.high - bars[t - MINUTE].bid.low > 2 * atr:
            counts["range_rejected"] += 1
            continue
        if bars[t].bid.low <= min(stop, target) or bars[t].bid.high >= max(stop, target):
            counts["prior_touch"] += 1
            continue
        levels = {"M1": (stop + shift, target + shift)}
        for name, vol, reward in (
            ("M5", f5[0], D(3)),
            ("M15", f15[0], D(3)),
            ("M15-court", f15[0], D("2.25")),
        ):
            levels[name] = (
                center - sign * D("1.5") * vol + shift,
                center + sign * reward * vol + shift,
            )
        if any(sign * (entry - sl) <= 0 or sign * (tp - entry) <= 0 for sl, tp in levels.values()):
            continue
        until = datetime.fromisoformat(signal["valid_until_utc"])
        counts["episodes"] += 1
        yield entry_at, sign, entry, spread, levels, signal["strategy_id"], f5[1], f15[1]


def exit_path(bars, at, sign, sl, tp, cap):
    """Exact side and adverse gaps. The first minute opens at the modelled fill."""
    cut = at.astimezone(PARIS).replace(hour=21, minute=0, second=0, microsecond=0)
    duration = min(cap, (cut - at) // MINUTE)
    check(duration > 0, "Session closed")
    for k in range(duration):
        t = at + k * MINUTE
        if t not in bars:
            return "gap", None, k, at + duration * MINUTE
        side = bars[t].bid if sign == 1 else bars[t].ask
        stopped = side.low <= sl if sign == 1 else side.high >= sl
        hit = side.high >= tp if sign == 1 else side.low <= tp
        if sign * (side.open - sl) <= 0:
            reason, price = "stop_gap", side.open
        elif sign * (side.open - tp) >= 0:
            reason, price = "limit_gap", tp
        elif stopped:
            reason, price = "double_stop" if hit else "stop", sl
        elif hit:
            reason, price = "limit", tp
        elif k + 1 == duration:
            reason, price = "time", side.close
        else:
            continue
        return reason, price, k + 1, bars[t].available
    raise AssertionError("Exit missing")


def study(epic, bars, candidates):
    rows = []
    for at, sign, entry, spread, levels, strategy, m5, m15 in candidates:
        for name, (sl, tp) in levels.items():
            status, price, mins, end = exit_path(bars, at, sign, sl, tp, HORIZONS[name])
            risk = sign * (entry - sl)
            pnl = sign * (price - entry) if price is not None else None
            stress = D("0.20") * spread
            rows.append(
                dict(
                    market=MARKETS[epic],
                    paris=at.astimezone(PARIS).isoformat(timespec="minutes"),
                    part="early" if at.astimezone(PARIS).day < 17 else "later",
                    strategy=strategy,
                    direction=sign,
                    aligned_m5=m5 == sign,
                    aligned_m15=m15 == sign,
                    profile=name,
                    entry=entry,
                    spread=spread,
                    stop=sl,
                    target=tp,
                    risk=risk,
                    status=status,
                    minutes=mins,
                    price=price,
                    spread_R=spread / risk,
                    net_R=pnl / risk if pnl is not None else None,
                    stress_R=(pnl - stress) / (risk + stress) if pnl is not None else None,
                    at=at,
                    until=end,
                )
            )
    return rows


def mark(rows):
    # Filter overlaps in time order before testing for known outcomes.
    busy = {}
    missing = {(r["market"], r["at"]) for r in rows if r["price"] is None}
    for r in rows:
        key = (r["market"], r["profile"])
        r["kept"] = key not in busy or r["at"] >= busy[key]
        if r["kept"]:
            busy[key] = r["until"]
        r["paired"] = (r["market"], r["at"]) not in missing


def rounded(value):
    return round(value, 6) if isinstance(value, D) else value


def stats(rows):
    closed = [r for r in rows if r["price"] is not None]
    result = {"N": len(closed), "gaps": len(rows) - len(closed)}
    if closed:
        total = sum(r["net_R"] for r in closed)
        stressed = sum(r["stress_R"] for r in closed)
        result.update(
            days=len({r["paris"][:10] for r in closed}),
            winners=sum(r["net_R"] > 0 for r in closed),
            doubles=sum(r["status"] == "double_stop" for r in closed),
            med_min=median(r["minutes"] for r in closed),
            over30=sum(r["minutes"] > 30 for r in closed),
            med_spread_R=median(r["spread_R"] for r in closed),
            avg_R=total / len(closed),
            sum_R=total,
            avg_stress_R=stressed / len(closed),
            sum_stress_R=stressed,
        )
        if all(r["kept"] for r in rows) and len({r["market"] for r in rows}) == 1:
            pnl = peak = dd = ZERO
            for r in closed:
                pnl += r["net_R"]
                peak = max(pnl, peak)
                dd = max(dd, peak - pnl)
            result["drawdown_closed_R"] = dd
    return {k: rounded(v) for k, v in result.items()}


def summaries(rows):
    for mode in ("paired", "kept"):
        for market in ("all", *MARKETS.values()):
            for period in ("all", "early", "later"):
                for profile in HORIZONS:
                    selected = [
                        r
                        for r in rows
                        if r[mode]
                        and r["profile"] == profile
                        and market in ("all", r["market"])
                        and period in ("all", r["part"])
                    ]
                    if selected:
                        yield dict(
                            mode=mode,
                            market=market,
                            period=period,
                            profile=profile,
                            **stats(selected),
                        )


def save(file, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r if k not in ("at", "until")))
    with (OUT / file).open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: rounded(row.get(k)) for k in fields})


def main():
    with archive(default_paper_database_path()) as db:
        groups = read_prices(db)
        signals = {epic: read_signals(db, epic) for epic in MARKETS}
    rows = []
    counts = {
        epic: Counter(episodes=0, ratio_rejected=0, spread_rejected=0, range_rejected=0)
        for epic in MARKETS
    }
    for (epic, _), bars in groups.items():
        counts[epic]["paired_bars"] += len(bars)
        candidates = setups(epic, bars, signals[epic], counts[epic])
        rows.extend(study(epic, bars, candidates))
    rows.sort(key=lambda r: (r["at"], r["market"], r["profile"]))
    mark(rows)
    check(
        len(rows) == len({(r["at"], r["profile"], r["market"]) for r in rows}), "Overlapping series"
    )
    summary = list(summaries(rows))
    coverage = [dict(market=MARKETS[key], **v) for key, v in counts.items()]
    save("couverture.csv", coverage)
    save("sorties.csv", rows)
    save("comparaison.csv", summary)
    for record in coverage:
        print(record)
    for record in summary:
        if record["market"] == "all" and record["period"] == "all":
            print(record)


if __name__ == "__main__":
    main()
