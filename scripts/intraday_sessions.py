"""Offline completeness report only. Never supplies input to signal or order decisions.

Optional UTF-8 CSV: epic,start,end,timezone,source. Each row attests one exact
contract's [start, end) trading interval. Both ISO timestamps include the UTC
offset for that IANA zone. Provide all segments of the trading day, including
early closes. This local calculation cannot independently certify the source.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, PARIS
from trading_ig_assistant.services.intraday_engine import MARKETS, START

_FIELDS = {"epic", "start", "end", "timezone", "source"}
_REVIEW = 20


def _instant(value: str, zone: ZoneInfo) -> datetime:
    local = datetime.fromisoformat(value)
    if local.utcoffset() is None or local.second or local.microsecond:
        raise ValueError
    utc = local.astimezone(UTC)
    # Reject nonexistent local times, bad offsets and wrong daylight-saving rules.
    if utc.astimezone(zone).utcoffset() != local.utcoffset() or utc.second:
        raise ValueError
    return utc


def _calendar(path: Path | None, end: datetime):
    ranges = defaultdict(list)
    if path is None:
        return ranges
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if (
            not reader.fieldnames
            or len(reader.fieldnames) != len(_FIELDS)
            or set(reader.fieldnames) != _FIELDS
        ):
            raise ValueError("Colonnes attendues · epic,start,end,timezone,source")
        for r in reader:
            try:
                if (
                    set(r) != _FIELDS
                    or not all(v and v.strip() for v in r.values())
                    or r["epic"] not in MARKETS
                ):
                    raise ValueError
                zone = ZoneInfo(r["timezone"])
                start, stop = (_instant(r[k], zone) for k in ("start", "end"))
                if start >= stop:
                    raise ValueError
            except (ValueError, ZoneInfoNotFoundError, OverflowError):
                raise ValueError(
                    f"Plage de cotation invalide à la ligne {reader.line_num}"
                ) from None
            while start < stop and start.astimezone(PARIS).date() <= end.astimezone(PARIS).date():
                day = start.astimezone(PARIS).date()
                midnight = datetime.combine(day + timedelta(days=1), time.min, tzinfo=PARIS)
                right = min(stop, midnight.astimezone(UTC))
                ranges[r["epic"], day].append((start, right))
                start = right
    for intervals in ranges.values():
        intervals.sort()
        if any(a[1] > b[0] for a, b in zip(intervals, intervals[1:], strict=False)):
            raise ValueError("Plages de cotation en chevauchement pour le même contrat")
    return ranges


def session_report(
    records: list[dict], calendar: Path | None, end: datetime
) -> tuple[list[dict], list[dict]]:
    """Report one row per observed or scheduled Paris date and exact EPIC.

    Receipt is counted by the minute's opening time, even at midnight. A
    release after the reporting cutoff is never credited to an earlier day.
    A complete day concerns data coverage only, regardless of signal count.
    """
    if end.utcoffset() is None:
        raise ValueError("Date de bilan sans fuseau")
    ranges = _calendar(calendar, end)
    minutes = defaultdict(dict)
    gaps = defaultdict(list)
    for r in records:
        if r["event"] not in ("minute", "gap") or r["epic"] not in MARKETS or r["utc"] > end:
            continue
        epic = r["epic"]
        if r["event"] == "gap":
            gaps[epic, r["utc"].astimezone(PARIS).date()].append(r)
            continue
        stamp = r["end"]
        if (
            stamp.second
            or stamp.microsecond
            or not stamp <= r["available"] < stamp + MINUTE
            or r["available"] > r["utc"]
        ):
            continue
        start = stamp - MINUTE
        day = minutes[epic, start.astimezone(PARIS).date()]
        # Duplicates are not independent evidence of continuous reception.
        day[start] = None if start in day else r

    details = []
    complete = {epic: set() for epic in MARKETS}
    for key in sorted(ranges.keys() | minutes.keys() | gaps.keys()):
        epic, day = key
        intervals = ranges[key]
        observed = minutes[key]
        expected = sum((b - a) // MINUTE for a, b in intervals)
        covered = [r for t, r in observed.items() if any(a <= t < b for a, b in intervals)]
        unique = [r for r in covered if r is not None]
        # The engine detects a break on receipt of the NEXT M1. If all
        # minutes of the new interval are present, an expected overnight
        # or midday closure must not make every following day incomplete.
        resumed = set()
        for a, _ in intervals:
            first = observed.get(a)
            prior = a - MINUTE
            previous = ranges.get((epic, prior.astimezone(PARIS).date()), ())
            if first and not any(left <= prior < right for left, right in previous):
                resumed.add(first["utc"])
        interrupted = [g for g in gaps[key] if any(a <= g["utc"] < b for a, b in intervals)]
        expected_breaks = sum(
            g.get("reason") == "Interruption de la série M1" and g["utc"] in resumed
            for g in interrupted
        )
        interruptions = len(interrupted) - expected_breaks
        monitored = unique if intervals else [r for r in observed.values() if r is not None]
        if not intervals:
            status = "Horaires non attestés"
        elif intervals[0][0] < START:
            status = "Hors essai prospectif"
        elif intervals[-1][1] > end:
            status = "Séance non achevée"
        elif interruptions or len(unique) != expected:
            status = "Réception incomplète ou interrompue"
        else:
            status = "Séance complète"
            complete[epic].add(day)
        details.append(
            dict(
                epic=epic,
                marche=MARKETS[epic],
                date_paris=day.isoformat(),
                minutes=len(observed),
                plages=len(intervals),
                attendues=expected if intervals else None,
                recues=len(unique) if intervals else None,
                manquantes=expected - len(covered) if intervals else None,
                doublons=len(covered) - len(unique),
                interruptions=interruptions,
                reprises_prevues=expected_breaks,
                m15_pretes=sum(r["m15"] >= 24 for r in monitored),
                minutes_IA=sum(bool(r["covered"]) for r in monitored),
                complete=int(day in complete[epic]),
                statut=status,
            )
        )
    complete["Total"] = set.intersection(*complete.values())
    summary = []
    for epic, days in complete.items():
        ready = len(days) >= _REVIEW
        summary.append(
            dict(
                epic=epic,
                complete=len(days),
                restantes=max(0, _REVIEW - len(days)),
                date_20e=sorted(days)[_REVIEW - 1].isoformat() if ready else None,
                point_etape="Bilan à examiner" if ready else "En attente",
            )
        )
    return details, summary
