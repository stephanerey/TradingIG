"""Paired M1 archive driver. Runs only local simulation and emits an anonymous summary."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

from scripts.replay_analysis_cases import archive
from trading_ig_assistant.app.config import default_paper_database_path
from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.services.historical_timeframe_comparison import (
    MINUTE,
    PARIS,
    Minute,
    compare,
)

PAIRS = """
    SELECT b.timestamp_utc, b.open_value, b.high_value, b.low_value, b.close_value,
           a.open_value, a.high_value, a.low_value, a.close_value,
           b.ingested_at_utc, a.ingested_at_utc
    FROM market_candles b JOIN market_candles a
      ON b.timestamp_utc=a.timestamp_utc AND b.source_epic=a.source_epic
     AND b.environment=a.environment AND b.account_ref=a.account_ref
     AND b.resolution_seconds=a.resolution_seconds
    WHERE b.environment='demo' AND b.account_ref=? AND b.source_epic=?
      AND b.resolution_seconds=60 AND b.price_basis='bid' AND a.price_basis='ask'
      AND b.quality='closed' AND a.quality='closed'
      AND b.correction_version=1 AND a.correction_version=1
      AND b.timestamp_utc>=? AND b.timestamp_utc<?
      AND b.ingested_at_utc<? AND a.ingested_at_utc<?
    ORDER BY b.timestamp_utc
"""


def load(db, account, epic, start, end):
    rows = db.execute(PAIRS, (account, epic, start, end, end, end))
    counts = Counter()
    minutes = {}
    seen = set()
    for row in rows:
        t = datetime.fromisoformat(row[0])
        if t in seen:
            raise ValueError("Ambiguous candle version")
        seen.add(t)
        counts["matched"] += 1
        available = max(t + MINUTE, *(datetime.fromisoformat(r) for r in row[9:11]))
        if available >= t + 2 * MINUTE:
            counts["late"] += 1
            continue
        if available >= datetime.fromisoformat(end).replace(tzinfo=UTC):
            counts["outside"] += 1
            continue
        try:
            minute = Minute(
                epic, AnalysisCandle(t, *map(Decimal, row[1:5])),
                AnalysisCandle(t, *map(Decimal, row[5:9])), available,
            )
        except (ValueError, ArithmeticError):
            counts["invalid"] += 1
            continue
        minutes[t] = minute
    for basis, count in db.execute(
        "SELECT price_basis,COUNT(*) FROM market_candles WHERE environment='demo' "
        "AND account_ref=? AND source_epic=? AND price_basis IN ('bid','ask') "
        "AND resolution_seconds=60 AND quality='closed' AND correction_version=1 "
        "AND timestamp_utc>=? AND timestamp_utc<? AND ingested_at_utc<? GROUP BY price_basis",
        (account, epic, start, end, end),
    ):
        counts[basis] = count
    counts["usable"] = len(minutes)
    counts["runs"] = sum(t - MINUTE not in minutes for t in minutes)
    return minutes, counts


def recorded(db, start, end):
    """The actual Scanner M1 decisions remain a distinct control, not simulated fills."""
    controls = {}
    for epic, verdict, n in db.execute(
        "SELECT instrument_id,json_extract(payload_json,'$.scanner.recommendation'),COUNT(*) "
        "FROM journal_events WHERE event_type='technical_analysis_evaluated' AND "
        "timestamp_utc>=? AND timestamp_utc<? AND json_extract(payload_json,'$.environment')='demo'"
        " AND json_extract(payload_json,'$.signal.side') IN ('buy','sell') GROUP BY 1,2",
        (start, end),
    ):
        controls.setdefault(epic, {})[verdict or "not_logged"] = n
    return controls


def utc(day):
    return datetime.combine(day, time(), tzinfo=PARIS).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def replay(path: Path, start_day: date, end_day: date):
    if start_day >= end_day:
        raise ValueError("Empty window")
    start, end = utc(start_day), utc(end_day)
    runs = []
    with archive(path) as db:
        control = recorded(db, start, end)
        owners = db.execute(
            "SELECT DISTINCT source_epic,account_ref FROM market_candles WHERE environment='demo' "
            "AND resolution_seconds=60 AND timestamp_utc>=? AND timestamp_utc<? "
            "AND ingested_at_utc<? ORDER BY 1,2", (start, end, end),
        ).fetchall()
        for epic, owner in owners:
            minutes, coverage = load(db, owner, epic, start, end)
            runs.append((epic, coverage, minutes))
    # Release the read transaction before the CPU-bound study.
    return {
        "from_utc": start, "until_exclusive_utc": end,
        "recorded_m1_by_epic": control,
        "no_paired_m1": sorted(set(control) - {epic for epic, _, data in runs if data}),
        "normalized_risk_only": [
            {"epic": epic, "coverage": coverage, "resolutions": compare(minutes)}
            for epic, coverage, minutes in runs
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-paris", type=date.fromisoformat, default=date(2026, 12, 8))
    parser.add_argument("--until-paris", type=date.fromisoformat, default=date(2026, 12, 18))
    args = parser.parse_args()
    result = replay(default_paper_database_path(), args.from_paris, args.until_paris)
    print(json.dumps(result, default=str, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
