"""Offline comparison of DEMO PRICE pairs only. Never substitutes or stitches IG CHART series."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

from scripts.replay_analysis_cases import archive
from scripts.replay_timeframes import utc
from trading_ig_assistant.app.config import default_paper_database_path
from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.services.historical_timeframe_comparison import Minute, compare
from trading_ig_assistant.services.price_minute_archive import (
    PRICE_EPICS,
    PRICE_EVENT,
    decode_demo_price,
)


def _bar(c: Candle) -> AnalysisCandle:
    return AnalysisCandle(c.timestamp, c.open, c.high, c.low, c.close)


def replay(path: Path, start_day: date, end_day: date) -> dict:
    if start_day >= end_day:
        raise ValueError("Empty window")
    start, end = utc(start_day), utc(end_day)
    earliest = datetime.fromisoformat(start).replace(tzinfo=UTC)
    latest = datetime.fromisoformat(end).replace(tzinfo=UTC)
    groups = {}
    seen = set()
    counts = Counter(recorded=0, paired_minutes=0, paired_ticks=0)
    with archive(path) as db:
        events = db.execute(
            "SELECT event_id,timestamp_utc,event_type,correlation_id,account_ref,instrument_id,"
            "payload_json FROM journal_events WHERE event_type=? "
            "AND timestamp_utc>=? AND timestamp_utc<? ORDER BY timestamp_utc,sequence",
            (PRICE_EVENT, start, end),
        )
        for uid, stamp, kind, cid, scope, epic, payload in events:
            counts["recorded"] += 1
            try:
                price = decode_demo_price(JournalEvent(
                    uid, datetime.fromisoformat(stamp), kind, cid, scope, epic, json.loads(payload),
                ))
            except (TypeError, ValueError):
                price = None
            if price is None:
                counts["invalid"] += 1
                continue
            t = price.bid.timestamp
            if not earliest <= t < price.available < latest:
                counts["outside"] += 1
                continue
            identity = (scope, epic, t)
            if identity in seen:
                raise ValueError("Ambiguous PRICE observation")
            seen.add(identity)
            # Never merge accounts, reconnections or contract changes, even for one EPIC.
            group = groups.setdefault(price.series, {})
            group[t] = Minute(epic, _bar(price.bid), _bar(price.ask), price.available)
            counts["paired_minutes"] += 1
            counts["paired_ticks"] += price.ticks
    return {
        "from_utc": start, "until_exclusive_utc": end, "source": "PRICE",
        "counts": counts,
        "missing_epics": sorted(PRICE_EPICS - {key[1] for key in groups}),
        "normalized_risk_only": [
            {
                "epic": key[1], "currency": key[2], "expiry": key[3],
                "from": min(series).isoformat(), "through": max(series).isoformat(),
                "minutes": len(series), "resolutions": compare(series),
            }
            for key, series in groups.items()
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-paris", type=date.fromisoformat, required=True)
    parser.add_argument("--until-paris", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    result = replay(default_paper_database_path(), args.from_paris, args.until_paris)
    print(json.dumps(result, default=str, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
