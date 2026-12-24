"""Comparaison hors ligne des entrées. Aucun import de l'application graphique ou de ses ordres."""

from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path
from statistics import median, pstdev

OUT = Path(__file__).resolve().parent
ORIGINAL = OUT.parents[1] / "2026-12-18_intraday"
sys.path.insert(0, str(ORIGINAL))

import etude as e  # noqa: E402
from entrees_m5 import intraday  # noqa: E402

from trading_ig_assistant.services.historical_timeframe_comparison import observations  # noqa: E402

M = e.MINUTE
CELLS = {"A": (5, 90), "B": (5, 180), "C": (15, 90), "D": (15, 180)}
COHORTS = ("M1+M15", "M5+M15", "M5")
MODES = ("reference", "differe")
END = datetime.fromisoformat(e.END).replace(tzinfo=UTC)


def local(t):
    return t.astimezone(e.PARIS).isoformat()


def output(name, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r if k not in ("at", "until")))
    with (OUT / name).open("w", encoding="utf-8-sig", newline="") as dest:
        writer = csv.DictWriter(dest, fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: e.rounded(row.get(key)) for key in fields})


def candidates(bars, step, counts):
    five, fifteen = e.factors(bars, 5), e.factors(bars, 15)
    for t, obs in observations(bars, step).items():
        if not obs.signals or len({s.side for s in obs.signals}) != 1:
            continue
        signal = min(obs.signals, key=lambda s: e.STRATEGIES.index(s.strategy_id))
        sign = 1 if signal.side.value == "buy" else -1
        t15, t5 = t - (t.minute % 15) * M, t - (t.minute % 5) * M
        if t15 not in fifteen or t5 not in five or t not in bars:
            continue
        # Identical warm-up in all cohorts, even without the directional filter.
        if any(t15 + k * M not in bars for k in range(-24 * 15, (t - t15) // M)):
            continue
        atr15, trend, seen15 = fifteen[t15]
        atr5, _, seen5 = five[t5]
        if step == 5:
            e.check(obs.atr14 == atr5, "ATR M5 divergent")
        aligned = trend == sign
        if step == 1 and not aligned:
            continue
        cohorts = COHORTS[:1] if step == 1 else COHORTS[1:] if aligned else COHORTS[2:]
        ready = max(obs.available, seen5, seen15)
        e.check(t15 <= t5 <= t <= ready < t + M, "Chronologie du signal invalide")
        lo, hi = signal.entry_zone
        low, high = sorted((signal.invalidation, signal.target))
        wait = bars[t]
        if wait.bid.low <= low or wait.bid.high >= high:
            continue
        for mode in MODES:
            at = t + M
            if mode == "differe":
                at = wait.available.replace(second=0, microsecond=0) + M
                e.check(wait.available < at, "Bougie d'attente encore inconnue")
            if (
                at.astimezone(e.PARIS).hour >= 20
                or at >= signal.valid_until_utc
                or any(t + k * M not in bars for k in range(1, (at - t) // M + 1))
            ):
                continue
            bid, ask = bars[at].bid.open, bars[at].ask.open
            if not lo <= bid <= hi or not ask > bid:
                continue
            spread = ask - bid
            entry = ask if sign == 1 else bid
            if spread > atr5 / 2:
                continue
            center = (lo + hi) / 2 + (spread if sign == -1 else 0)
            levels = {
                k: (center - sign * D("1.5") * atr, center + sign * 3 * atr)
                for k, atr in ((5, atr5), (15, atr15))
            }
            if any(
                sign * (entry - sl) <= 0 or sign * (tp - entry) < sign * (entry - sl)
                for sl, tp in levels.values()
            ):
                continue
            for cohort in cohorts:
                counts[mode, cohort] += 1
                yield (
                    dict(
                        mode=mode,
                        cohort=cohort,
                        at=at,
                        entry_paris=local(at),
                        signal_close=local(t),
                        signal_data_ready=local(obs.available),
                        m15_close=local(t15),
                        m15_data_ready=local(seen15),
                        wait_data_ready=local(wait.available),
                        wait_available_before_open=wait.available < at,
                        strategy=signal.strategy_id,
                        direction=sign,
                        trend_m15=trend,
                        zone_low=lo,
                        zone_high=hi,
                        atr5=atr5,
                        atr15=atr15,
                        bid=bid,
                        ask=ask,
                        spread=spread,
                        entry=entry,
                    ),
                    levels,
                )


def trajectories(epic, bars, counts):
    last = max(bars)
    expected = list(intraday(bars, Counter()))
    actual = []
    results = []
    for step in (5, 1):
        for r, levels in candidates(bars, step, counts):
            at, sign, entry = r["at"], r["direction"], r["entry"]
            if r["cohort"] == "M5+M15" and r["mode"] == "reference":
                actual.append(
                    (
                        at,
                        sign,
                        entry,
                        r["spread"],
                        {"M5": levels[5], "M15": levels[15]},
                        r["strategy"],
                    )
                )
            for cell, (atr, horizon) in CELLS.items():
                sl, tp = levels[atr]
                status, price, mins, until = e.exit_path(bars, at, sign, sl, tp, horizon)
                if status == "gap":
                    if at + (mins + 1) * M >= END:
                        status = "archive"
                    elif at + mins * M > last:
                        status = "series_end"
                    else:
                        status = "interruption"
                if status == "time":
                    status = "duration" if mins == horizon else "cut21"
                risk = sign * (entry - sl)
                pnl = sign * (price - entry) if price is not None else None
                cost = D("0.20") * r["spread"]
                results.append(
                    dict(
                        **r,
                        market=e.MARKETS[epic],
                        cell=cell,
                        stop=sl,
                        target=tp,
                        risk=risk,
                        status=status,
                        minutes_seen=mins,
                        price=price,
                        until=until,
                        release_paris=local(until),
                        spread_R=r["spread"] / risk,
                        net_R=pnl / risk if pnl is not None else None,
                        stress_R=(pnl - cost) / (risk + cost) if pnl is not None else None,
                    )
                )
    e.check(actual == [r[:6] for r in expected], "Entrées M5 filtrées divergentes")
    return results


def mark(rows):
    busy = {}
    seen = set()
    for r in rows:
        key = (r["mode"], r["cohort"], r["cell"], r["market"])
        at = r["at"]
        e.check((key, at) not in seen, "Entrée dupliquée")
        seen.add((key, at))
        r["kept"] = key not in busy or at >= busy[key]
        if r["kept"]:
            busy[key] = r["until"]


def verify_original(rows):
    matches = {
        (r["market"], r["at"], r["cell"]): r
        for r in rows
        if r["cohort"] == "M5+M15" and r["mode"] == "reference" and r["cell"] in "AD"
    }
    with (ORIGINAL / "entrees_m5.csv").open(encoding="utf-8-sig") as src:
        for old in csv.DictReader(src):
            key = (
                old["market"],
                datetime.fromisoformat(old["paris"]),
                {"M5": "A", "M15": "D"}[old["profile"]],
            )
            r = matches.pop(key)
            e.check(str(r["kept"]) == old["kept"], "Chevauchement incohérent")
            e.check(str(r["minutes_seen"]) == old["minutes"], "Durée divergente")
            for name in ("entry", "spread", "stop", "target", "risk", "price", "net_R", "stress_R"):
                prior = D(old[name]) if old[name] else None
                e.check(prior == e.rounded(r[name]), f"Référence divergente pour {name}")
    e.check(not matches, "Références restantes")


def run():
    with e.archive(e.default_paper_database_path()) as db:
        groups = e.read_prices(db)
    rows = []
    counts = defaultdict(Counter)
    for (epic, _), bars in groups.items():
        rows.extend(trajectories(epic, bars, counts[epic]))
    rows.sort(key=lambda r: (r["at"], r["market"], r["mode"], r["cohort"], r["cell"]))
    mark(rows)
    verify_original(rows)
    output("trajectoires.csv", rows)
    output(
        "couverture.csv",
        [
            dict(
                mode=mode,
                cohort=cohort,
                market=e.MARKETS[epic],
                opportunities=counts[epic][mode, cohort],
            )
            for mode in MODES
            for cohort in COHORTS
            for epic in e.MARKETS
        ],
    )
    print(f"{len(rows)} trajectoires, référence originale vérifiée")
    return rows


def stats(rows):
    held = [r for r in rows if r["kept"]]
    known = [r for r in held if r["price"] is not None]
    unknown = len(held) - len(known)
    result = dict(
        admissible=len(rows),
        blocked=len(rows) - len(held),
        known=len(known),
        missing=unknown,
        interruptions=sum(r["status"] == "interruption" for r in held),
        series_end=sum(r["status"] == "series_end" for r in held),
        archive=sum(r["status"] == "archive" for r in held),
    )
    if not known:
        return result
    days = Counter()
    for r in known:
        days[r["entry_paris"][:10]] += r["net_R"]
    top, pnl_top = days.most_common(1)[0]
    pnl = [r["net_R"] for r in known]
    total = sum(pnl)
    minutes = [r["minutes_seen"] for r in known]
    stress = sum(r["stress_R"] for r in known)
    result.update(
        days=len(days),
        winners=sum(x > 0 for x in pnl),
        losers=sum(x < 0 for x in pnl),
        sum_R=total,
        avg_R=total / len(pnl),
        sd_R=pstdev(pnl),
        med_R=median(pnl),
        sum_stress_R=stress,
        avg_stress_R=stress / len(pnl),
        sum_missing_minus1=total - unknown,
        sum_missing_plus2=total + 2 * unknown,
        best_day=top,
        best_day_R=pnl_top,
        sum_ex_best_R=total - pnl_top,
        median_min=median(minutes),
        under15_pct=100 * D(sum(v < 15 for v in minutes)) / len(pnl),
        from30_pct=100 * D(sum(30 <= v <= 180 for v in minutes)) / len(pnl),
        minutes_known=sum(minutes),
        median_spread_R=median(r["spread_R"] for r in known),
    )
    if len({r["market"] for r in held}) == 1:
        pnl = peak = dd = D(0)
        run = longest = 0
        for row in held:
            if row["net_R"] is None:
                run = 0
                continue
            pnl += row["net_R"]
            peak = max(peak, pnl)
            dd = max(dd, peak - pnl)
            run = run + 1 if row["net_R"] < 0 else 0
            longest = max(longest, run)
        result.update(drawdown_closed_R=dd, consecutive_known_losses=longest)
    return result


def aggregate(rows):
    summary, detail, contrast = [], [], []
    for mode in MODES:
        for cell in CELLS:
            for cohort in COHORTS:
                subset = [
                    r for r in rows if (r["mode"], r["cell"], r["cohort"]) == (mode, cell, cohort)
                ]
                key = dict(mode=mode, cell=cell, cohort=cohort)
                summary.append({**key, **stats(subset)})
                by = defaultdict(list)
                for r in subset:
                    for col in ("market", "strategy", "direction", "status"):
                        by[col, r[col]].append(r)
                    day = r["entry_paris"][:10]
                    by["day", day].append(r)
                    by["period", "early" if day < "2026-12-17" else "later"].append(r)
                for (field, value), group in sorted(by.items()):
                    detail.append(dict(**key, field=field, value=value, **stats(group)))
            m1, aligned, unfiltered = summary[-3:]
            for name, first, second in (
                ("signal_M5_minus_M1", m1, aligned),
                ("filter_aligned_minus_unfiltered", unfiltered, aligned),
            ):
                contrast.append(
                    dict(
                        mode=mode,
                        cell=cell,
                        contrast=name,
                        **{
                            k: second[k] - first[k]
                            for k in (
                                "known",
                                "missing",
                                "sum_R",
                                "avg_R",
                                "sum_stress_R",
                                "avg_stress_R",
                                "median_min",
                                "minutes_known",
                            )
                            if k in first and k in second
                        },
                    )
                )
    output("synthese.csv", summary)
    output("detail.csv", detail)
    output("effets.csv", contrast)


if __name__ == "__main__":
    aggregate(run())
