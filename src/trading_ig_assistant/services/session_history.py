"""Descriptive IG bars and traceable zones, as observable at a UTC cutoff.

The grouping convention is the Paris day of the opening instant. An observed
day does not establish exchange hours. No missing candle is synthesized.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

_PARIS = ZoneInfo("Europe/Paris")
_MIN = timedelta(minutes=1)
_FRAMES = {60: "H1", 15: "M15", 5: "M5", 1: "M1"}
OHLC = tuple[Decimal, Decimal, Decimal, Decimal]


def _utc(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=_PARIS).astimezone(UTC)


def _valid(values: OHLC) -> bool:
    op, hi, lo, cl = values
    return all(x.is_finite() and x > 0 for x in values) and lo <= min(op, cl) <= max(op, cl) <= hi


@dataclass(frozen=True, slots=True)
class Bar:
    start: datetime
    ready: datetime
    minutes: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    source: str = "CHART"
    # Private continuity marker for PRICE. Never put run tokens in a packet.
    run: str = field(default="", repr=False)
    ask: OHLC | None = None
    ask_ready: datetime | None = None

    @property
    def id(self) -> str:
        return f"{_FRAMES[self.minutes]}@{self.start:%Y%m%dT%H%MZ}"

    @property
    def end(self) -> datetime:
        return self.start + self.minutes * _MIN

    @property
    def ohlc(self) -> OHLC:
        return self.open, self.high, self.low, self.close


@dataclass(frozen=True)
class TestClose:
    bar_id: str
    ready: datetime
    close: Decimal
    outcome: str


@dataclass(frozen=True)
class Level:
    id: str
    low: Decimal
    high: Decimal
    kind: str
    role: str = "resistance"
    minutes: int = 60
    observed_utc: datetime | None = None
    origin: tuple[str, ...] = ()
    tests: tuple[TestClose, ...] = ()


@dataclass(frozen=True)
class Closure:
    """Only explicit, dated evidence may explain a pause for this exact contract."""
    epic: str
    expiry: str
    start: datetime
    end: datetime
    received: datetime
    source: str


@dataclass(frozen=True)
class Gap:
    start: datetime
    end: datetime
    kind: str

    @property
    def minutes(self) -> int:
        return (self.end - self.start) // _MIN


@dataclass(frozen=True)
class Session:
    day: date
    start: datetime | None
    end: datetime | None
    counts: dict[str, int]
    missing_minutes: int
    closed_minutes: int
    current: bool
    ohlc: OHLC | None


def _counts(bars: Iterable[Bar]) -> dict[str, int]:
    counts = dict.fromkeys(_FRAMES.values(), 0)
    for bar in bars:
        counts[_FRAMES[bar.minutes]] += 1
    return counts


@dataclass(frozen=True)
class SessionHistory:
    epic: str
    expiry: str
    bars: tuple[Bar, ...] = ()
    levels: tuple[Level, ...] = ()
    sessions: tuple[Session, ...] = ()
    basis: str = "BID"
    gaps: tuple[Gap, ...] = ()
    issues: tuple[str, ...] = ()
    as_of_utc: datetime | None = None
    # Earlier closed native series warm up indicators only. They are never levels or triggers.
    warmup: tuple[Bar, ...] = field(default=(), repr=False)

    @property
    def counts(self) -> dict[str, int]:
        return _counts(self.bars)

    @property
    def partial(self) -> bool:
        return (
            len(self.sessions) < 6 or bool(self.issues)
            or any(g.kind == "unknown" for g in self.gaps)
            or any(s.start is None for s in self.sessions if not s.current)
        )

    def dossier(self, max_bytes: int = 64_000) -> dict:
        return _packet(self, max_bytes)


def _envelope(rows: list[Bar]) -> OHLC:
    return rows[0].open, max(r.high for r in rows), min(r.low for r in rows), rows[-1].close


def _consecutive(a: Bar, b: Bar) -> bool:
    return a.end == b.start and a.run == b.run and a.source.split("/")[0] == b.source.split("/")[0]


def aggregate(bars: Iterable[Bar], minutes: int) -> tuple[Bar, ...]:
    """Aggregate already-received closed bars of one size. Reject gaps and repeats."""
    if minutes not in _FRAMES:
        raise ValueError("Unité de séance inconnue")
    groups = defaultdict(list)
    for b in bars:
        groups[b.start.replace(minute=b.start.minute // minutes * minutes)].append(b)
    result = []
    for start, rows in sorted(groups.items()):
        first = rows[0]
        if (
            start != first.start or start.second or start.microsecond
            or first.minutes * len(rows) != minutes
            or any(b.minutes != first.minutes or b.ready < b.end for b in rows)
            or any(not _consecutive(a, b) for a, b in zip(rows, rows[1:], strict=False))
        ):
            continue
        via = {b.source for b in rows}
        source = first.source if len(via) == 1 else first.source.split("/")[0] + "/mixed"
        if "/" not in source:
            source += "/" + _FRAMES[first.minutes]
        result.append(Bar(start, max(b.ready for b in rows), minutes, *_envelope(rows),
                          source, first.run))
    return tuple(result)


def _frames(rows: Iterable[Bar], now: datetime, issues: set[str]):
    native = {n: {} for n in _FRAMES}
    supplemental = {n: {} for n in _FRAMES}
    chart_hours, chart_quarters = {}, {}
    for b in rows:
        t = b.start
        if (
            b.minutes not in native or t.utcoffset() != timedelta(0)
            or b.ready.utcoffset() != timedelta(0)
            or t.second or t.microsecond or t.minute % b.minutes
            or b.ready < b.end or not _valid(b.ohlc)
        ):
            issues.add("Bougie non conforme exclue")
            continue
        if b.ready > now:
            continue
        if b.ask is not None and (
            b.ask_ready is None or b.ask_ready.utcoffset() != timedelta(0)
            or not b.end <= b.ask_ready <= now or not _valid(b.ask)
            or any(x > y for x, y in zip(b.ohlc, b.ask, strict=True))
        ):
            b = replace(b, ask=None, ask_ready=None)
        frame = (supplemental if b.source == "REST" else native)[b.minutes]
        if b.minutes == 60 and b.source == "CHART/M1":
            frame = chart_hours
        elif b.minutes == 15 and b.source == "CHART/M1":
            frame = chart_quarters
        if t in frame:
            issues.add("Doublon exclu")
            frame[t] = None
        else:
            frame[t] = b
    # Prefer native observations, including after an earlier M1 interruption.
    frames = {}
    for n, child in ((1, None), (5, 1), (15, 5), (60, 15)):
        by_start = native[n]
        if child:
            for b in aggregate(frames[child], n):
                by_start.setdefault(b.start, b)
        # A late historical read cannot replace the actual live series, including
        # the M5 built from its five locally observed M1 closes.
        for t, b in supplemental[n].items():
            by_start.setdefault(t, b)
        if n == 15:
            for t, b in chart_quarters.items():
                by_start.setdefault(t, b)
            # A complete independent native M5 series is evidence for its own M15.
            # Do not mix it with the locally selected children across a gap.
            rest = (b for _, b in sorted(supplemental[5].items()) if b is not None)
            for b in aggregate(rest, 15):
                by_start.setdefault(b.start, b)
        if n == 60:
            # Aggregating the preferred child at each timestamp may have
            # mixed two sources even though one complete series exists.
            # Keep all existing H1 choices, including native REST, first.
            for t, b in chart_hours.items():
                by_start.setdefault(t, b)
            rest = (b for _, b in sorted(supplemental[5].items()) if b is not None)
            for b in aggregate(rest, 60):
                by_start.setdefault(b.start, b)
        frames[n] = [by_start[t] for t in sorted(by_start) if by_start[t] is not None]
    return frames


def _gaps(start, end, rows, closures):
    """Sweep minute coverage, preserving unknown stretches between observed days."""
    events = defaultdict(lambda: [0, 0])
    events[start]
    events[end]
    for b in rows:
        if b.minutes == 1:
            events[b.start][0] += 1
            events[b.end][0] -= 1
    for c in closures:
        left, right = max(start, c.start), min(end, c.end)
        if left < right:
            events[left][1] += 1
            events[right][1] -= 1
    prev = start
    active = closed = 0
    gaps = []
    for t, (bars, breaks) in sorted(events.items()):
        if t > prev and not active:
            kind = "closed" if closed else "unknown"
            if gaps and gaps[-1].end == prev and gaps[-1].kind == kind:
                gaps[-1] = Gap(gaps[-1].start, t, kind)
            else:
                gaps.append(Gap(prev, t, kind))
        active += bars
        closed += breaks
        prev = t
    return tuple(gaps)


def _session(day, rows, gaps, today):
    start, stop = _midnight(day), _midnight(day + timedelta(days=1))
    missing = closed = 0
    for gap in gaps:
        count = max(0, (min(stop, gap.end) - max(start, gap.start)) // _MIN)
        if gap.kind == "closed":
            closed += count
        else:
            missing += count
    first = min(rows, key=lambda b: (b.start, -b.minutes), default=None)
    last = max(rows, key=lambda b: (b.end, b.minutes), default=None)
    summary = None
    if first and last:
        summary = first.open, max(b.high for b in rows), min(b.low for b in rows), last.close
    return Session(day, first.start if first else None, last.end if last else None,
                   _counts(rows), missing, closed, day == today, summary)


def build_history(
    epic: str, expiry: str, bars: Iterable[Bar], now: datetime, *,
    closures: Iterable[Closure] = (), issues: Iterable[str] = (),
) -> SessionHistory:
    """Accept only exact-contract rows selected by the caller."""
    if now.utcoffset() != timedelta(0):
        raise ValueError("Coupure UTC requise")
    warnings = set(issues)
    frames = _frames(bars, now, warnings)
    if frames[1] and frames[1][-1].source == "PRICE":
        hour = now.replace(minute=0, second=0, microsecond=0)
        if frames[1][-1].end >= hour and (not frames[60] or frames[60][-1].end < hour):
            # At most 60 closes in the missing hour and 59 in the current one.
            recent = [b for b in frames[1][-120:] if hour - 60 * _MIN <= b.start < hour]
            detail = f"{len(recent)}/60 M1 PRICE"
            if len({b.run for b in recent}) > 1:
                detail += " · flux interrompu"
            following = (hour + 60 * _MIN).astimezone(_PARIS)
            warnings.add(
                f"H1 de {hour.astimezone(_PARIS):%H:%M} Paris absente · {detail} · "
                f"prochaine clôture possible à {following:%H:%M} Paris"
            )
    today = now.astimezone(_PARIS).date()
    groups = defaultdict(list)
    for frame in frames.values():
        for b in frame:
            groups[b.start.astimezone(_PARIS).date()].append(b)
    days = sorted(d for d in groups if d < today)[-5:] + [today]
    for day in days:
        groups[day].sort(key=lambda b: (b.end, b.minutes))
    selected = tuple(b for day in days for b in groups[day])
    attested = [
        c for c in closures
        if (c.epic, c.expiry) == (epic, expiry) and c.source.strip()
        and all(t.utcoffset() == timedelta(0) for t in (c.start, c.end, c.received))
        and not any(t.second or t.microsecond for t in (c.start, c.end))
        and c.received <= now and c.start < c.end
    ]
    cutoff = now.replace(second=0, microsecond=0)
    gaps = _gaps(_midnight(days[0]), cutoff, selected, attested)
    sessions = tuple(_session(d, groups[d], gaps, today) for d in days)
    levels = _levels(selected, days, groups)
    start = _midnight(days[0])
    warmup = tuple(
        b for minutes in (60, 15, 5)
        for b in [bar for bar in frames[minutes] if bar.end <= start][-200:]
    )
    return SessionHistory(epic, expiry, selected, levels, sessions, gaps=gaps,
                          issues=tuple(sorted(warnings)), as_of_utc=now, warmup=warmup)


def _new_level(kind, role, lo, hi, center, proof, observable=None):
    ready = max(b.ready for b in proof)
    return Level(
        f"{kind}:{center.id}", lo, hi, kind, role, center.minutes,
        max(ready, observable) if observable else ready, tuple(b.id for b in proof),
    )


def _structures(rows):
    """Two neighbours on each side for a strict pivot. Never bridge a gap."""
    for i, b in enumerate(rows):
        body_low, body_high = sorted((b.open, b.close))
        upper, lower = b.high - body_high, body_low - b.low
        if upper > max(body_high - body_low, lower):
            yield _new_level("upper_rejection", "resistance", body_high, b.high, b, [b])
        if lower > max(body_high - body_low, upper):
            yield _new_level("lower_rejection", "support", b.low, body_low, b, [b])
        if i < 2 or i + 2 >= len(rows):
            continue
        proof = rows[i - 2:i + 3]
        if not all(_consecutive(a, c) for a, c in zip(proof, proof[1:], strict=False)):
            continue
        others = proof[:2] + proof[3:]
        if all(r.high < b.high for r in others):
            yield _new_level("pivot_high", "resistance", body_high, b.high, b, proof)
        if all(r.low > b.low for r in others):
            yield _new_level("pivot_low", "support", b.low, body_low, b, proof)
        # Five bars contained in the first range, with a common price interval.
        a = proof[0]
        if (
            a.high > a.low and all(a.low <= r.low <= r.high <= a.high for r in proof)
            and max(r.low for r in proof) <= min(r.high for r in proof)
        ):
            yield _new_level("range_high", "resistance", max(r.high for r in proof[1:]),
                             a.high, a, proof)
            yield _new_level("range_low", "support", a.low,
                             min(r.low for r in proof[1:]), a, proof)


def _tests(level, rows):
    """One result per contact episode. A fully detached bar separates two tests."""
    resistance = level.role == "resistance"
    contacts = []
    touching = False
    broken = flip = None
    broken_ready = None
    prior = None
    for b in rows:
        # A late pivot cannot confer a test on a bar already in progress.
        if b.start < level.observed_utc:
            continue
        if prior and not _consecutive(prior, b):
            broken = None
        hit = b.low <= level.high and b.high >= level.low
        failed = b.close > level.high if resistance else b.close < level.low
        held = b.close < level.low if resistance else b.close > level.high
        if broken:
            broken_ready = max(broken_ready, b.ready)
        if broken and not touching and not flip and hit and failed and b.start >= broken.ready:
            role = "support" if resistance else "resistance"
            proof = [broken.id]
            if prior != broken:
                proof.append(prior.id)
            flip = Level(
                f"flip_{role}:{b.id}:{level.id}", level.low, level.high, f"flip_{role}", role,
                level.minutes, broken_ready, (*level.origin, *proof, b.id),
            )
        if held:
            broken = None
        elif failed and not broken:
            broken = b
            broken_ready = b.ready
        if hit:
            result = "failed" if failed else "held" if held else "inside"
            contact = TestClose(b.id, b.ready, b.close, result)
            if touching:
                contacts[-1] = contact
            else:
                contacts.append(contact)
        touching = hit
        prior = b
    return replace(level, tests=tuple(contacts)), flip


def _levels(bars, days, groups):
    catalogue = []
    # Previous observed day and trailing five observed days, excluding today.
    for count, name in ((1, "previous"), (5, "week")):
        if len(days) <= count:
            continue
        rows = [b for day in days[-count - 1:-1] for b in groups[day]]
        ready = max(_midnight(days[-2] + timedelta(days=1)), max(b.ready for b in rows))
        high = max(rows, key=lambda b: (b.high, b.minutes))
        low = min(rows, key=lambda b: (b.low, -b.minutes))
        catalogue += [
            _new_level(name + "_high", "resistance", high.high, high.high, high, [high], ready),
            _new_level(name + "_low", "support", low.low, low.low, low, [low], ready),
        ]
    by_frame = defaultdict(list)
    for b in bars:
        by_frame[b.minutes].append(b)
    flips = {}
    tested = []
    for n in (60, 15, 5):
        recent = defaultdict(list)
        for level in _structures(by_frame[n]):
            recent[level.kind].append(level)
        # Keep recent evidence on every timeframe rather than duplicating close neighbours.
        for samples in recent.values():
            catalogue.extend(samples[-2:])
    for level in catalogue:
        item, flip = _tests(level, by_frame[level.minutes])
        tested.append(item)
        if flip and (flip.role not in flips or flips[flip.role].observed_utc < flip.observed_utc):
            flips[flip.role] = flip
    for flip in flips.values():
        tested.append(_tests(flip, by_frame[flip.minutes])[0])
    return tuple(tested)


def check_requested_levels(
    history: SessionHistory, bar_ids: tuple[str, ...], received: datetime,
) -> tuple[Level, ...]:
    """Recompute structures centred on the cited candles, never parse a free-text price."""
    cited = set(bar_ids)
    frames = defaultdict(list)
    for bar in history.bars:
        if bar.ready <= received and bar.end <= received:
            frames[bar.minutes].append(bar)
    if not cited or not cited.issubset({b.id for rows in frames.values() for b in rows}):
        return ()
    result = []
    for rows in frames.values():
        if not any(b.id in cited for b in rows):
            continue
        for level in _structures(rows):
            if level.id.split(":", 1)[1] in cited:
                result.append(_tests(level, rows)[0])
    return tuple(result)


def _evidence(level, limit):
    return {
        "id": level.id, "kind": level.kind, "role": level.role,
        "low": str(level.low), "high": str(level.high), "minutes": level.minutes,
        "observed_utc": _utc(level.observed_utc) if level.observed_utc else None,
        "origin": list(level.origin), "test_count": len(level.tests),
        "tests": [[t.bar_id, str(t.close), t.outcome, _utc(t.ready)] for t in level.tests[-limit:]],
    }


def _row(b, compact):
    row = [b.id, *map(str, b.ohlc)]
    if compact:
        return row
    row += [b.source, _utc(b.ready)]
    if b.minutes == 1 and b.ask is not None and b.ask_ready is not None:
        row += [list(map(str, b.ask)), _utc(b.ask_ready)]
    return row


def _packet(history: SessionHistory, budget: int) -> dict:
    frames = {name: [] for name in _FRAMES.values()}
    for bar in history.bars:
        frames[_FRAMES[bar.minutes]].append(bar)
    data = {
        "epic": history.epic, "expiry": history.expiry, "basis": history.basis,
        "as_of_utc": _utc(history.as_of_utc) if history.as_of_utc else None,
        "timezone": "Europe/Paris", "session_rule": "5 previous observed dates + today",
        "provenance": sorted({b.source for b in history.bars}),
        "expiry_proof": (
            "CHART: undated EPIC. PRICE: archived expiry. REST: exact EPIC, "
            "dated bars limited to catalogue evidence. REST never confirms a trigger."
        ),
        "partial": history.partial, "issues": list(history.issues),
        "counts": history.counts, "gap_count": len(history.gaps),
        "unknown_M1_minutes": sum(g.minutes for g in history.gaps if g.kind == "unknown"),
        "closed_minutes": sum(g.minutes for g in history.gaps if g.kind == "closed"),
        "sessions": [{
            "day": s.day.isoformat(), "current": s.current,
            "from": _utc(s.start) if s.start else None, "to": _utc(s.end) if s.end else None,
            "ohlc": list(map(str, s.ohlc)) if s.ohlc else None,
            "counts": s.counts, "missing_M1": s.missing_minutes, "closed": s.closed_minutes,
        } for s in history.sessions],
        "test_columns": "last_contact_id,close,outcome,ready_utc",
        "level_count": len(history.levels),
    }
    # Interleave both roles around the most recent close. Preserve daily and
    # weekly extremes even if they are far from today's price.
    close = history.bars[-1].close if history.bars else Decimal(0)
    priority = sorted(history.levels, key=lambda x: (
        not x.kind.startswith(("previous_", "week_")), not x.kind.startswith("flip_"),
        min(abs(x.low - close), abs(x.high - close)),
    ))
    sides = [[x for x in priority if x.role == role] for role in ("resistance", "support")]
    ordered = [side[i] for i in range(max(map(len, sides))) for side in sides if i < len(side)]
    # Either keep every available H1 or retain explicit OHLC summaries per day.
    # A short H1 suffix must never masquerade as the full five-session series.
    variants = [
        (True, 48, 36, 8, 24, 4), (True, 24, 18, 4, 12, 2),
        (True, 8, 6, 1, 6, 1), (True, 3, 2, 1, 4, 1), (False, 24, 12, 3, 10, 2),
        (False, 8, 6, 1, 6, 1), (False, 2, 2, 0, 4, 1),
        (False, 0, 0, 0, 2, 1), (False, 0, 0, 0, 0, 1),
    ]
    for i, (full, m15, m5, m1, levels, tests) in enumerate(variants):
        keep = (len(frames["H1"]) if full else 0, m15, m5, m1)
        compact = i >= 2
        columns = "frame@UTC_start,O,H,L,C"
        if not compact:
            columns += ",source,ready_utc[,ASK_OHLC,ASK_ready_utc]"
        series = {
            k: [_row(b, compact) for b in v[-n:]] if n else []
            for (k, v), n in zip(frames.items(), keep, strict=True)
        }
        data.update(
            degraded=i > 0, resolution="H1" if full and frames["H1"] else "session_summaries",
            bar_columns=columns, bars=series, sent={k: len(v) for k, v in series.items()},
            levels=[_evidence(x, tests) for x in ordered[:levels]],
            gaps_utc=[[_utc(g.start), _utc(g.end), g.kind]
                      for g in history.gaps[-(8 if full else 2):]],
        )
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(raw.encode("utf-8")) <= budget:
            return data
    raise ValueError("Budget insuffisant pour les résumés des séances")

