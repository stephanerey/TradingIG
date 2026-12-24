"""Contrôle des résultats anonymisés, sans recalcul ni accès réseau."""

import csv
from collections import defaultdict
from datetime import datetime as dt
from decimal import Decimal as D

from comparateur import CELLS, OUT, M


def read(name):
    with (OUT / name).open(encoding="utf-8-sig") as src:
        return list(csv.DictReader(src))


def verify():
    rows = read("trajectoires.csv")
    busy = {}
    seen = set()
    cohorts = defaultdict(list)
    by_entry = defaultdict(set)
    tol = D("0.000004")
    for r in rows:
        mode, cohort, cell = r["mode"], r["cohort"], r["cell"]
        market = r["market"]
        when, at = dt.fromisoformat(r["signal_close"]), dt.fromisoformat(r["entry_paris"])
        assert when - when.minute % 15 * M == dt.fromisoformat(r["m15_close"])
        assert (
            max(dt.fromisoformat(r["m15_data_ready"]), dt.fromisoformat(r["signal_data_ready"]))
            < at
        )
        if mode == "differe":
            assert dt.fromisoformat(r["wait_data_ready"]) < at == when + 2 * M
        else:
            assert at == when + M
        step, cap = CELLS[cell]
        assert at.hour < 20 and int(r["minutes_seen"]) <= cap
        assert at + int(r["minutes_seen"]) * M <= at.replace(hour=21, minute=0)
        if cohort == "M5+M15":
            assert when.minute % 5 == 0
        sign = int(r["direction"])
        if cohort != "M5":
            assert sign == int(r["trend_m15"])
        entry = D(r["entry"])
        assert entry == D(r["ask"] if sign == 1 else r["bid"])
        atr = D(r[f"atr{step}"])
        center = (D(r["zone_low"]) + D(r["zone_high"])) / 2
        if sign == -1:
            center += D(r["spread"])
        assert abs(D(r["stop"]) - (center - sign * D("1.5") * atr)) < tol
        assert abs(D(r["target"]) - (center + sign * 3 * atr)) < tol
        if r["price"]:
            assert abs(D(r["net_R"]) - sign * (D(r["price"]) - entry) / D(r["risk"])) < tol
        else:
            assert not r["net_R"] and r["status"] in ("archive", "interruption", "series_end")
        key = (mode, cohort, cell, market)
        assert (key, at) not in seen
        seen.add((key, at))
        held = key not in busy or at >= busy[key]
        assert held == (r["kept"] == "True")
        if held:
            busy[key] = dt.fromisoformat(r["release_paris"])
        cohorts[mode, cell, cohort].append(r)
        by_entry[mode, cohort, market, at].add(cell)
    assert all(cells == set(CELLS) for cells in by_entry.values())
    for key, at in seen:
        mode, cohort, cell, market = key
        if cohort == "M5+M15":
            assert ((mode, "M5", cell, market), at) in seen
    stats = read("synthese.csv")
    assert len(stats) == len(cohorts) == 24
    for s in stats:
        all_rows = cohorts[s["mode"], s["cell"], s["cohort"]]
        held = [r for r in all_rows if r["kept"] == "True"]
        pnl = [D(r["net_R"]) for r in held if r["net_R"]]
        assert len(pnl) == int(s["known"])
        assert len(held) - len(pnl) == int(s["missing"])
        assert abs(sum(pnl) / len(pnl) - D(s["avg_R"])) < tol
    print(
        len(rows),
        "trajectoires,",
        len(by_entry),
        "entrées toutes cohortes confondues,",
        len(stats),
        "agrégats vérifiés",
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Les contrôles exigent Python sans option -O")
    verify()
