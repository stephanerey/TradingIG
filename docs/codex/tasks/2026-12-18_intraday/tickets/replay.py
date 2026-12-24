"""Audit indépendant des sorties de 23 tickets fictifs, sans accès à IG ni à l'IA."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from datetime import datetime
from decimal import Decimal as D
from io import StringIO
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from scripts.replay_analysis_cases import archive, check  # noqa: E402
from scripts.replay_price_minutes import _bar  # noqa: E402
from scripts.replay_timeframes import MINUTE, Minute, load  # noqa: E402
from trading_ig_assistant.app.config import default_paper_database_path  # noqa: E402
from trading_ig_assistant.domain.journal import JournalEvent  # noqa: E402
from trading_ig_assistant.services.price_minute_archive import (  # noqa: E402
    PRICE_EVENT,
    decode_demo_price,
)

SOURCE = HERE.parents[1] / "2026-12-18_reprise/rejeu/decisions.csv"
EXPORT = HERE / "sorties.csv"
START, END = "2026-12-18T07:40:00", "2026-12-18T14:57:00"
FR, US, GOLD = "IX.D.CAC.IMF.IP", "IX.D.NASDAQ.IEN.IP", "CS.D.CFEGOLD.CEF.IP"
PROFILES = ((1, 15), (2, 60), (4, 180))


def load_bars():
    """Conserve le contrat exact et sépare chaque reconnexion PRICE."""
    bars = {US: {}}
    with archive(default_paper_database_path()) as db:
        owners = db.execute(
            "SELECT DISTINCT account_ref FROM market_candles WHERE environment='demo' "
            "AND source_epic IN (?,?) AND timestamp_utc>=? AND timestamp_utc<?",
            (FR, GOLD, START, END),
        ).fetchall()
        check(len(owners) == 1, "Compte historique ambigu")
        owner = owners[0][0]
        for epic in (FR, GOLD):
            minutes, _ = load(db, owner, epic, START, END)
            bars[epic] = {t: ("CHART", m) for t, m in minutes.items()}
        for uid, stamp, cid, scope, payload in db.execute(
            "SELECT event_id,timestamp_utc,correlation_id,account_ref,payload_json "
            "FROM journal_events WHERE event_type=? AND instrument_id=? AND timestamp_utc>=? "
            "AND timestamp_utc<? ORDER BY sequence", (PRICE_EVENT, US, START, END),
        ):
            event = JournalEvent(uid, datetime.fromisoformat(stamp), PRICE_EVENT,
                                 cid, scope, US, json.loads(payload))
            p = decode_demo_price(event)
            check(p is not None and p.account_ref == owner, "Série PRICE incompatible")
            t = p.bid.timestamp
            check(t not in bars[US], "Minute PRICE ambiguë")
            bars[US][t] = (p.series, Minute(US, _bar(p.bid), _bar(p.ask), p.available))
    return bars


def exit_price(bar, sign, stop, target, first):
    hit_stop = bar.low <= stop if sign == 1 else bar.high >= stop
    hit_target = bar.high >= target if sign == 1 else bar.low <= target
    if first and (hit_stop or hit_target):
        return "PARTIAL", None
    if sign * (bar.open - stop) <= 0:
        return "STOP_GAP", bar.open
    if sign * (bar.open - target) >= 0:
        return "LIMIT_GAP", target
    if hit_stop and hit_target:
        return "AMBIGUOUS", None
    if hit_stop:
        return "STOP", stop
    if hit_target:
        return "LIMIT", target
    return "", None


def replay(row, bars, k, horizon):
    at = datetime.fromisoformat(row["at"])
    start = at.replace(second=0, microsecond=0)
    series, prev = bars[start - MINUTE]
    bid, ask = D(row["bid"]), D(row["ask"])
    entry = D(row["entry"])
    sign = {"buy": 1, "sell": -1}[row["side"]]
    check(prev.available <= at and prev.bid.close == bid and prev.ask.close == ask,
          "Paire de départ indisponible ou divergente")
    check(entry == (ask if sign == 1 else bid) and ask > bid, "Entrée incompatible")
    stop = entry + k * (D(row["stop"]) - entry)
    target = entry + k * (D(row["limit"]) - entry)
    risk = sign * (entry - stop)
    check(risk > 0 and sign * (target - entry) > 0, "Niveaux invalides")
    result = dict(
        at_utc=row["at"], epic=row["epic"], side=row["side"], multiplier=k,
        horizon_m1=horizon, bid=bid, ask=ask, entry=entry, stop=stop, target=target,
        spread_pct_stop=100 * (ask - bid) / risk, original_exit=row["exit"],
        reason="CENSORED", price=None, bars_m1=None, available_utc="", pnl_r=None,
    )
    for n in range(1, horizon + 1):
        pair = bars.get(start + (n - 1) * MINUTE)
        if not pair or pair[0] != series:
            break
        m = pair[1]
        bar = m.bid if sign == 1 else m.ask
        reason, price = exit_price(bar, sign, stop, target, n == 1)
        if not reason and n == horizon:
            reason, price = "DURATION", bar.close
        if reason:
            result.update(reason=reason, price=price, available_utc=m.available.isoformat())
            if price is not None:
                result.update(bars_m1=n, pnl_r=sign * (price - entry) / risk)
            break
    return result


def compare():
    with SOURCE.open(encoding="utf-8-sig", newline="") as file:
        tickets = [s for s in csv.DictReader(file) if s["confirmed"] == "1"]
    check(Counter(s["epic"] for s in tickets) == {US: 12, FR: 10, GOLD: 1},
          "Échantillon de départ modifié")
    tickets.sort(key=lambda s: datetime.fromisoformat(s["at"]))
    bars = load_bars()
    free_at = {}
    output = []
    for s in tickets:
        group = [replay(s, bars[s["epic"]], *profile) for profile in PROFILES]
        original = group[0]
        if s["exit"] == "CENSORED":
            check(s["at"].startswith("2026-12-18T08:27:") and original["reason"] == "LIMIT",
                  "Sortie prolongée inattendue")
        else:
            check(original["reason"] == s["exit"] and original["available_utc"] == s["outcome_at"],
                  "Écart avec la sortie de référence")
        common = all(r["pnl_r"] is not None for r in group)
        for r in group:
            key = r["multiplier"], r["epic"]
            at = datetime.fromisoformat(r["at_utc"])
            keep = common and at >= free_at.get(key, at)
            if keep:
                free_at[key] = datetime.fromisoformat(r["available_utc"])
            r.update(paired=int(common), sequential=int(keep))
            output.append(r)
    return output


def summary(rows):
    for mode in ("paired", "sequential"):
        for k, _ in PROFILES:
            keep = [r for r in rows if r[mode] and r["multiplier"] == k]
            lengths = [r["bars_m1"] for r in keep]
            pnls = [r["pnl_r"] for r in keep]
            spreads = [r["spread_pct_stop"] for r in keep]
            print(f"{mode} x{k}: n={len(keep)}, gains={sum(p > 0 for p in pnls)}, "
                  f"moyenne={mean(pnls):+.4f} R, spread/stop médian={median(spreads):.2f} %, "
                  f"M1={min(lengths)}/{median(lengths)}/{max(lengths)}, "
                  f">=30 M1={sum(n >= 30 for n in lengths) / len(keep):.1%}")


def main():
    if sys.argv[1:] not in ([], ["--check"]):
        raise SystemExit("Option acceptée : --check")
    rows = compare()
    buf = StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: f"{v:.8f}" if k in ("pnl_r", "spread_pct_stop") and v is not None
                         else v for k, v in r.items()})
    if "--check" in sys.argv:
        check(buf.getvalue() == EXPORT.read_text(encoding="utf-8"), "Export différent")
    else:
        EXPORT.write_text(buf.getvalue(), encoding="utf-8", newline="\n")
    summary(rows)


if __name__ == "__main__":
    main()
