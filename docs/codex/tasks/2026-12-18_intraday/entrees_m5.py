"""Exploration complémentaire M5 alignée avec la tendance M15, en lecture seule."""

from collections import Counter
from decimal import Decimal as D

from etude import (
    MARKETS,
    MINUTE,
    PARIS,
    STRATEGIES,
    archive,
    check,
    default_paper_database_path,
    factors,
    mark,
    read_prices,
    save,
    study,
    summaries,
)

from trading_ig_assistant.services.historical_timeframe_comparison import observations


def intraday(bars, counts):
    m5, m15 = factors(bars, 5), factors(bars, 15)
    for t, obs in observations(bars, 5).items():
        if not obs.signals:
            continue
        counts["directional"] += 1
        if len({s.side for s in obs.signals}) > 1:
            continue
        higher = m15.get(t - (t.minute % 15) * MINUTE)
        if higher is None or not higher[1]:
            continue
        signal = min(obs.signals, key=lambda s: STRATEGIES.index(s.strategy_id))
        sign = 1 if signal.side.value == "buy" else -1
        if higher[1] != sign:
            continue
        counts["aligned"] += 1
        at = t + MINUTE
        if (
            at.astimezone(PARIS).hour >= 20
            or at >= signal.valid_until_utc
            or at <= max(obs.available, higher[2])
            or t not in bars
            or at not in bars
        ):
            continue
        lo, hi = signal.entry_zone
        bid, ask = bars[at].bid.open, bars[at].ask.open
        if not lo <= bid <= hi or not ask > bid:
            continue
        spread = ask - bid
        entry = ask if sign == 1 else bid
        if spread > obs.atr14 / 2:
            continue
        low, high = sorted((signal.invalidation, signal.target))
        if bars[t].bid.low <= low or bars[t].bid.high >= high:
            continue
        center = (lo + hi) / 2 + (spread if sign == -1 else 0)
        levels = {
            k: (center - sign * D("1.5") * atr, center + sign * 3 * atr)
            for k, atr in (("M5", obs.atr14), ("M15", higher[0]))
        }
        if any(
            sign * (entry - sl) <= 0 or sign * (tp - entry) < sign * (entry - sl)
            for sl, tp in levels.values()
        ):
            continue
        counts["episodes"] += 1
        yield at, sign, entry, spread, levels, signal.strategy_id, m5[t][1], higher[1]


def main():
    with archive(default_paper_database_path()) as db:
        groups = read_prices(db)
    counts = {epic: Counter(directional=0, aligned=0, episodes=0) for epic in MARKETS}
    rows = []
    for (epic, _), bars in groups.items():
        rows.extend(study(epic, bars, intraday(bars, counts[epic])))
    rows.sort(key=lambda r: (r["at"], r["market"], r["profile"]))
    check(
        len(rows) == len({(r["at"], r["profile"], r["market"]) for r in rows}), "Overlapping series"
    )
    mark(rows)
    summary = list(summaries(rows))
    save("entrees_m5.csv", rows)
    save("comparaison_entrees_m5.csv", summary)
    save("couverture_entrees_m5.csv", [dict(market=MARKETS[k], **v) for k, v in counts.items()])
    for k, v in counts.items():
        print(MARKETS[k], v)
    for r in summary:
        if r["market"] == "all" and r["period"] == "all":
            print(r)


if __name__ == "__main__":
    main()
