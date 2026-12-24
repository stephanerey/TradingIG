"""Contrôles du replay et vérification indépendante des trajectoires exportées."""

import csv
from datetime import datetime
from decimal import Decimal as D

from etude import (
    HORIZONS,
    MARKETS,
    MINUTE,
    OUT,
    PARIS,
    Minute,
    archive,
    check,
    default_paper_database_path,
    exit_path,
    factors,
    read_prices,
)

from trading_ig_assistant.domain.analysis import AnalysisCandle, IndicatorInput
from trading_ig_assistant.services.indicator_service import atr


def fake(t, bid, ask):
    return Minute("X", AnalysisCandle(t, *map(D, bid)), AnalysisCandle(t, *map(D, ask)), t + MINUTE)


def fixtures():
    t = datetime.fromisoformat("2026-12-10T09:00:00+00:00")
    row = fake(t, (100, 103, 99, 102), (101, 104, 100, 103))
    assert exit_path({t: row}, t, 1, 98, 104, 1)[:2] == ("time", 102)
    assert exit_path({t: row}, t, -1, 104, 98, 1)[:2] == ("stop", 104)
    assert exit_path({t: row}, t, 1, 99, 103, 2)[:2] == ("double_stop", 99)
    assert exit_path({t: row}, t, -1, 110, 100, 2)[:2] == ("limit", 100)
    assert exit_path({t: row}, t, 1, 96, 109, 3)[:2] == ("gap", None)
    assert exit_path({t: row}, t, 1, 101, 109, 3)[:2] == ("stop_gap", 100)
    check_t = t.replace(hour=19, minute=59)
    closing = fake(check_t, (100, 102, 100, 101), (101, 103, 101, 102))
    assert exit_path({check_t: closing}, check_t, 1, 96, 109, 180)[:3] == ("time", 101, 1)
    bars = {
        t + k * MINUTE: fake(
            t + k * MINUTE, (100, 102 + k % 5, 97, 101), (101, 103 + k % 5, 98, 102)
        )
        for k in range(391)
    }
    for step in (5, 15):
        ref = factors(bars, step)
        assert min(ref) == t + step * 14 * MINUTE
        at = t + step * 24 * MINUTE
        assert factors({k: v for k, v in bars.items() if k < at}, step)[at] == ref[at]
        candles = tuple(
            AnalysisCandle(t + step * k * MINUTE, *map(D, [100, 106, 97, 101])) for k in range(24)
        )
        assert ref[at][0] == atr(IndicatorInput("X", f"M{step}", "test", "bid", candles), 14).value
        assert at not in factors({k: v for k, v in bars.items() if k != at - 3 * MINUTE}, step)


def verify(groups, file, summary):
    table = {MARKETS[epic]: {} for epic in MARKETS}
    for (epic, _), data in groups.items():
        for t in data:
            assert t not in table[MARKETS[epic]]
            table[MARKETS[epic]][t] = data
    with (OUT / file).open(encoding="utf-8-sig") as src:
        rows = list(csv.DictReader(src))
    seen = set()
    busy = {}
    missing = {(r["market"], r["paris"]) for r in rows if r["status"] == "gap"}
    for r in rows:
        at = datetime.fromisoformat(r["paris"])
        key = r["market"], r["profile"]
        assert (key, at) not in seen
        seen.add((key, at))
        check((r["paired"] == "True") == ((key[0], r["paris"]) not in missing), "Wrong pairing")
        kept = key not in busy or at >= busy[key]
        check((r["kept"] == "True") == kept, "Overlapping trades")
        data = table[key[0]][at]
        long = r["direction"] == "1"
        entry, sl, tp = map(D, (r["entry"], r["stop"], r["target"]))
        assert entry == (data[at].ask.open if long else data[at].bid.open)
        assert sl < entry < tp if long else tp < entry < sl
        cut = min(at + HORIZONS[key[1]] * MINUTE, at.astimezone(PARIS).replace(hour=21, minute=0))
        when = at
        price = None
        while when < cut:
            if when not in data:
                assert r["status"] == "gap" and not r["net_R"]
                break
            c = data[when].bid if long else data[when].ask
            if c.open >= tp if long else c.open <= tp:
                price = tp
            elif c.low <= sl if long else c.high >= sl:
                price = min(sl, c.open) if long else max(sl, c.open)
            elif c.high >= tp if long else c.low <= tp:
                price = tp
            elif when + MINUTE == cut:
                price = c.close
            if price is not None:
                break
            when += MINUTE
        if kept:
            busy[key] = cut if price is None else data[when].available
        if price is not None:
            err = D("0.000002")
            assert abs(D(r["price"]) - price) < err
            assert int(r["minutes"]) == (when - at) // MINUTE + 1
            assert abs(D(r["net_R"]) - (price - entry) / (entry - sl)) < err
            assert abs(D(r["spread_R"]) - D(r["spread"]) / abs(entry - sl)) < err
    with (OUT / summary).open(encoding="utf-8-sig") as src:
        for record in csv.DictReader(src):
            selected = [
                r
                for r in rows
                if r[record["mode"]] == "True"
                and r["profile"] == record["profile"]
                and record["period"] in ("all", r["part"])
                and record["market"] in ("all", r["market"])
            ]
            closed = [D(r["net_R"]) for r in selected if r["net_R"]]
            assert len(closed) == int(record["N"])
            assert len(selected) - len(closed) == int(record["gaps"])
            if closed:
                assert abs(sum(closed) / len(closed) - D(record["avg_R"])) < D("0.000002")
    print(file, len(rows), "trajectoires et agrégations vérifiées")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    fixtures()
    with archive(default_paper_database_path()) as db:
        data = read_prices(db)
    verify(data, "sorties.csv", "comparaison.csv")
    verify(data, "entrees_m5.csv", "comparaison_entrees_m5.csv")
