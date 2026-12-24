"""Résultats descriptifs. Les entrées simultanées restent séparées par EPIC."""

from __future__ import annotations

from collections import defaultdict
from statistics import median, pstdev

from comparateur import CELLS, MINUTE, D, check, save

ZERO = D(0)
REASONS = ("stop", "stop_gap", "limit", "duration", "cut_21", "special_close", "unknown")
PAIRS = ("AB", "CD", "AC", "BD")


def ratio(a, b):
    return D(a) / D(b) if b else None


def group_by(rows, key):
    groups = defaultdict(list)
    for r in rows:
        groups[r[key]].append(r)
    return groups


def clock(rows, reserved):
    # Union of wall-clock intervals, not a sum across markets.
    previous = None
    minutes = 0.0
    for r in sorted(rows, key=lambda a: a["_at"]):
        end = r["_end"] if reserved else r["_at"] + r["minutes"] * MINUTE
        minutes += max(0, (end - max(previous or r["_at"], r["_at"])) / MINUTE)
        previous = max(previous or end, end)
    return round(minutes, 4)


def metrics(rows):
    seq = sorted(rows, key=lambda r: (r["_end"], r["market"]))
    closed = [r for r in seq if r["net_R"] is not None]
    n = len(closed)
    missing = len(seq) - n
    values = [r["net_R"] for r in closed]
    daily = defaultdict(lambda: ZERO)
    peak = dd = pnl = ZERO
    chain = worst = 0
    for r in seq:
        v = r["net_R"]
        if v is None:
            chain = 0
            continue
        pnl += v
        daily[r["paris"][:10]] += v
        peak = max(peak, pnl)
        dd = max(dd, peak - pnl)
        chain = chain + 1 if v < 0 else 0
        worst = max(worst, chain)
    best = max(daily, key=daily.get) if n else ""
    dropped = [r["net_R"] for r in closed if r["paris"][:10] != best]
    wins = sum(v > 0 for v in values)
    losses = sum(v < 0 for v in values)
    durations = [r["minutes"] for r in closed]
    known = dict(
        n=len(seq),
        closed=n,
        unknown=missing,
        wins=wins,
        losses=losses,
        even=n - wins - losses,
        days=len(daily),
        total_R=pnl if n else None,
        mean_R=ratio(pnl, n),
        median_R=median(values) if n else None,
        gross_wins_R=sum((v for v in values if v > 0), ZERO) if n else None,
        gross_losses_R=sum((v for v in values if v < 0), ZERO) if n else None,
        std_R=pstdev(values) if n else None,
        worst_R=min(values, default=None),
        best_R=max(values, default=None),
        peak_drawdown_R=dd if n else None,
        max_losses_in_row=worst if n else None,
        median_min=median(durations) if n else None,
        pct_lt15=ratio(100 * sum(v < 15 for v in durations), n),
        pct_30_180=ratio(100 * sum(30 <= v <= 180 for v in durations), n),
        minutes_closed=sum(durations),
        minutes_observed=sum(r["minutes"] for r in seq),
        wall_clock_observed_min=clock(seq, False),
        wall_clock_reserved_min=clock(seq, True),
        available_min=sum(r["available_min"] for r in seq),
        too_late=sum(not r["full_180"] for r in seq),
        median_spread_R=median([r["spread_R"] for r in closed]) if n else None,
        mean_stress_R=ratio(sum((r["stress_R"] for r in closed), ZERO), n),
        total_stress_R=sum((r["stress_R"] for r in closed), ZERO) if n else None,
        best_day=best,
        best_day_R=daily.get(best),
        net_ex_best_R=sum(dropped) if dropped else None,
        mean_ex_best_R=ratio(sum(dropped), len(dropped)),
        conservative_missing_total_R=pnl - missing if seq else None,
        zero_missing_mean_R=ratio(pnl, len(seq)),
        stop_missing_mean_R=ratio(pnl - missing, len(seq)),
        target_missing_mean_R=ratio(
            pnl + sum(abs(r["target"] - r["entry"]) / r["risk"] for r in seq if r["price"] is None),
            len(seq),
        ),
    )
    return known


def split(rows):
    out = []
    for mode in ("kept", "paired", "global_one"):
        for cell in CELLS:
            selected = [r for r in rows if r[mode] and r["profile"] == cell]
            out.append(
                dict(mode=mode, profile=cell, dimension="all", value="all", **metrics(selected))
            )
            for key in (
                "day",
                "market",
                "direction",
                "strategy",
                "reason",
                "full_180",
                "missing",
                "period",
            ):
                groups = group_by(selected, key)
                if key == "reason":
                    for reason in REASONS:
                        groups.setdefault(reason, [])
                for item, subset in sorted(groups.items()):
                    if key == "missing" and not item:
                        continue
                    out.append(
                        dict(mode=mode, profile=cell, dimension=key, value=item, **metrics(subset))
                    )
    return out


def differences(rows, dest):
    by_id = defaultdict(dict)
    for r in rows:
        by_id[r["epic"], r["paris"]][r["profile"]] = r
    diffs = []
    for (epic, stamp), g in by_id.items():
        check(set(g) == set(CELLS), "Jeu de variantes incomplet")
        for u, v in PAIRS:
            a, b = g[u], g[v]
            check(a["entry"] == b["entry"] and a["direction"] == b["direction"], "Non appariable")
            if u + v in ("AB", "CD"):
                check((a["stop"], a["target"]) == (b["stop"], b["target"]), "Niveaux différents")
            ok = a["net_R"] is not None and b["net_R"] is not None
            extension = (
                u + v in ("AB", "CD") and a["reason"] == "duration" and b["available_min"] > 90
            )
            diffs.append(
                dict(
                    epic=epic,
                    paris=stamp,
                    delta=v + "-" + u,
                    both_known=ok,
                    common_four=a["paired"],
                    full_180=a["full_180"],
                    extendable=extension,
                    both_kept=a["kept"] and b["kept"],
                    long_kept=b["kept"],
                    initial=a["reason"],
                    final=b["reason"],
                    initial_R=a["net_R"],
                    final_R=b["net_R"],
                    change_R=b["net_R"] - a["net_R"] if ok else None,
                    extra_min=b["minutes"] - a["minutes"] if ok else None,
                )
            )
    save(dest / "ecarts.csv", diffs)
    result = []
    for pair, group in group_by(diffs, "delta").items():
        for key in (
            "all",
            "common_four",
            "both_kept",
            "extendable",
            "extendable_full",
            "extendable_late",
            "extendable_kept",
        ):
            if key.startswith("extendable") and pair not in ("B-A", "D-C"):
                continue
            subset = [
                r
                for r in group
                if key == "all"
                or r.get(key)
                or (
                    r["extendable"]
                    and (
                        (key == "extendable_full" and r["full_180"])
                        or (key == "extendable_late" and not r["full_180"])
                        or (key == "extendable_kept" and r["long_kept"])
                    )
                )
            ]
            both = [r for r in subset if r["both_known"]]
            changes = [r["change_R"] for r in both]
            n = len(changes)
            result.append(
                dict(
                    delta=pair,
                    scope=key,
                    n=n,
                    unknown=len(subset) - n,
                    mean_initial_R=ratio(sum(r["initial_R"] for r in both), n),
                    mean_final_R=ratio(sum(r["final_R"] for r in both), n),
                    mean_delta_R=ratio(sum(changes), n),
                    total_delta_R=sum(changes) if n else None,
                    median_delta_R=median(changes) if n else None,
                    better=sum(v > 0 for v in changes),
                    worse=sum(v < 0 for v in changes),
                    unchanged=sum(v == 0 for v in changes),
                    extra_min=sum(r["extra_min"] for r in both),
                )
            )
    save(dest / "comparaisons.csv", result)


def blocked(rows, dest):
    index = {(r["epic"], r["profile"], r["paris"]): r for r in rows}
    missed = []
    for r in rows:
        if r["kept"] or r["profile"] not in "BD":
            continue
        v = r["profile"]
        u = {"B": "A", "D": "C"}[v]
        x = index[r["epic"], v, r["blocked_by"]]
        short = index[r["epic"], u, r["blocked_by"]]
        candidate = index[r["epic"], u, r["paris"]]
        after = r["_at"] >= short["_end"]
        cause = "same_window"
        if after and short["reason"] == "duration":
            cause = "extension" if x["price"] is not None else "extension_unknown"
        elif after and short["price"] is None:
            cause = "unknown_reservation"
        missed.append(
            dict(
                epic=r["epic"],
                blocked=r["paris"],
                cell=v,
                held_since=x["paris"],
                short_exit=short["blocked_until"],
                long_exit=x["blocked_until"],
                cause=cause,
                kept_in_short_run=candidate["kept"],
                long_hypothetical_R=r["net_R"],
                short_run_R=candidate["net_R"] if candidate["kept"] else None,
            )
        )
    save(dest / "empechees.csv", missed, ["epic", "blocked", "cell", "cause"])


def export(rows, dest):
    busy = {}
    for r in rows:
        r["day"] = r["paris"][:10]
        r["period"] = "avant17" if r["day"] < "2026-12-17" else "depuis17"
        key = r["profile"]
        r["global_one"] = key not in busy or r["_at"] >= busy[key]
        if r["global_one"]:
            busy[key] = r["_end"]
    stat = split(rows)
    save(dest / "statistiques.csv", stat)
    save(dest / "synthese.csv", [r for r in stat if r["dimension"] == "all"])
    save(
        dest / "echeances_D.csv",
        [r for r in rows if r["profile"] == "D" and r["kept"] and r["status"] == "time"],
        ["paris", "reason", "minutes"],
    )
    save(
        dest / "inconnues.csv",
        [r for r in rows if r["kept"] and r["missing"]],
        ["paris", "profile", "minutes", "missing"],
    )
    differences(rows, dest)
    blocked(rows, dest)
