"""Contrôles croisés sans réseau, y compris calculs sur préfixes des M15."""

from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime
from decimal import Decimal as D

from comparateur import CELLS, HERE, HIST_END, MINUTE, PARIS, read
from lancer import verify_files

from trading_ig_assistant.domain.analysis import AnalysisCandle, IndicatorInput
from trading_ig_assistant.services.indicator_service import _ema_series_values, atr

dt = datetime.fromisoformat


def data(file):
    with file.open(encoding="utf-8-sig") as src:
        return list(csv.DictReader(src))


def verify_prefix(bars, r):
    # Rebuild M15 backwards from only the already closed minutes available at decision.
    t = dt(r["close_m5"])
    last = dt(r["close_m15"])
    at = dt(r["paris"])
    assert last <= t < last + 15 * MINUTE and last.minute % 15 == 0
    assert dt(r["available_m15"]) <= dt(r["signal_ready"]) < at
    candles = []
    end = last
    while all(end - i * MINUTE in bars for i in range(1, 16)):
        bucket = [bars[end - i * MINUTE] for i in range(15, 0, -1)]
        assert all(m.available <= dt(r["signal_ready"]) for m in bucket)
        end -= 15 * MINUTE
        candles.append(
            AnalysisCandle(
                bucket[0].bid.timestamp_utc,
                bucket[0].bid.open,
                max(b.bid.high for b in bucket),
                min(b.bid.low for b in bucket),
                bucket[-1].bid.close,
            )
        )
    candles.reverse()
    assert len(candles) >= 24
    x = IndicatorInput(r["epic"], "M15", "test", "bid", tuple(candles))
    prices = [c.close for c in candles]
    vol = atr(x, 14).value
    fast, slow = _ema_series_values(prices, 9), _ema_series_values(prices, 21)
    assert abs(vol - D(r["atr15"])) <= D("0.000001")
    if r["direction"] == "1":
        assert fast[-1] > slow[-1] > slow[-4]
    else:
        assert fast[-1] < slow[-1] < slow[-4]


def verify(rows, strict, idx, cross, folder):
    busy = {}
    global_busy = {}
    seen = set()
    n = 0
    for row in rows:
        at = dt(row["paris"])
        cell = row["profile"]
        key = row["epic"], cell
        assert (key, at) not in seen
        seen.add((key, at))
        tf, cap = CELLS[cell]
        bars = idx[row["epic"], at]
        if cell == "A":
            verify_prefix(bars, row)
            n += 1
        assert dt(row["wait_ready"]) == bars[dt(row["close_m5"])].available
        assert (dt(row["wait_ready"]) < at) == strict
        if strict:
            assert (at - MINUTE) <= dt(row["wait_ready"])
        assert (key not in busy or at >= busy[key]) == (row["kept"] == "True")
        if row["kept"] == "True":
            busy[key] = dt(row["blocked_until"])
        if cell not in global_busy or at >= global_busy[cell]:
            global_busy[cell] = dt(row["blocked_until"])
        assert dt(row["observed_until"]) <= at.replace(hour=21, minute=0)
        assert int(row["minutes"]) <= int(row["available_min"]) <= cap
        assert at.astimezone(PARIS).hour < 20
        sign = int(row["direction"])
        assert D(row["entry"]) == (bars[at].ask if sign > 0 else bars[at].bid).open
        independent = cross[strict, row["market"], at, cell]
        for k in (
            "entry",
            "direction",
            "strategy",
            "stop",
            "target",
            "price",
            "kept",
            "net_R",
            "risk",
        ):
            assert independent[k] == row[k], k
        assert int(row["minutes"]) == int(independent["minutes_seen"])
        assert dt(row["blocked_until"]) == dt(independent["release_paris"])
        if row["net_R"]:
            assert abs(
                (D(row["price"]) - D(row["entry"])) / (D(row["entry"]) - D(row["stop"]))
                - D(row["net_R"])
            ) < D("0.000002")
        else:
            assert row["missing"] and not row["price"]
    assert n * 4 == len(rows) == len(seen)
    for pair in data(folder / "comparaisons.csv"):
        if pair["scope"] != "all":
            continue
        v, u = pair["delta"].split("-")
        results = {
            (r["market"], r["paris"], r["profile"]): D(r["net_R"]) for r in rows if r["net_R"]
        }
        delta = [
            p - results[m, t, u]
            for (m, t, c), p in results.items()
            if c == v and (m, t, u) in results
        ]
        assert int(pair["n"]) == len(delta)
        assert abs(sum(delta) / len(delta) - D(pair["mean_delta_R"])) < D("0.000002")
    for r in data(folder / "synthese.csv"):
        if r["mode"] == "global_one":
            continue
        used = [x for x in rows if x[r["mode"]] == "True" and x["profile"] == r["profile"]]
        values = [D(x["net_R"]) for x in used if x["net_R"]]
        assert len(values) == int(r["closed"])
        assert int(r["unknown"]) == len(used) - len(values)
        assert abs(sum(values) / len(values) - D(r["mean_R"])) < D("0.000002")
    print(n, "préfixes M15 et", len(rows), "sorties contrôlés, différé =", strict)


def main():
    if not __debug__:
        raise RuntimeError("Contrôles désactivés")
    verify_files()
    groups = read(HIST_END)
    idx = {(epic, t): bars for (epic, _), bars in groups.items() for t in bars}
    cross = {
        (r["mode"] == "differe", r["market"], dt(r["entry_paris"]), r["cell"]): r
        for r in data(HERE / "signaux/trajectoires.csv")
        if r["cohort"] == "M5+M15"
    }
    for mode in ("", "causal"):
        where = HERE / "resultats" / mode
        verify(data(where / "parcours.csv"), bool(mode), idx, cross, where)
    due = data(HERE / "resultats/echeances_D.csv")
    assert Counter(r["reason"] for r in due) == {"duration": 12, "cut_21": 6}
    assert len(cross) == 1548
    print("Référence et version différée conformes aux calculs indépendants.")


if __name__ == "__main__":
    main()
