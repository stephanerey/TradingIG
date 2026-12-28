"""Offline observations for the five-session window. All prices are fictitious."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.app.projections.session_archive import load_history
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.price_minute_archive import PriceMinute
from trading_ig_assistant.services.session_history import Bar, Closure, aggregate, build_history

FR = "IX.D.CAC.IMF.IP"
TECH = "IX.D.NASDAQ.IEN.IP"
OIL = "EN.D.CL.FWE3.IP"
OWNER = "ig-account:" + "a" * 16
OTHER = "ig-account:" + "b" * 16
T = datetime(2026, 12, 21, 9, tzinfo=UTC)
M = timedelta(minutes=1)
H = 60 * M
DAY = 24 * H
MS = timedelta(milliseconds=1)


def _bar(t, n=1, values=(100, 103, 99, 101), **kwargs):
    return Bar(t, t + n * M, n, *map(D, values), **kwargs)


def test_disjoint_intervals_native_frames_and_partial_m1():
    bars = [_bar(T + i * M) for i in range(120) if i != 63]
    h = build_history(FR, "-", bars, T + 2 * H)
    assert h.counts == {"H1": 1, "M15": 7, "M5": 23, "M1": 119}
    assert (h.gaps[-1].start, h.gaps[-1].end) == (T + 63 * M, T + 64 * M)
    native = _bar(T + H, 60, (100, 105, 99, 102))
    h = build_history(FR, "-", [*bars, native], T + 2 * H)
    assert native in h.bars and h.counts["H1"] == 2 and h.partial
    assert h.sessions[0].ohlc == (D(100), D(105), D(99), D(102))
    assert not aggregate([*bars[:4], replace(bars[4], run="new")], 5)
    assert not aggregate([*bars[:4], bars[3]], 5)
    # Duplicate, future and malformed evidence cannot complete a group.
    for bad in ([bars[1]], [replace(bars[4], ready=T + 7 * M)], [replace(bars[4], high=D("NaN"))]):
        trial = build_history(FR, "-", [*bars[:4], *bad], T + 5 * M)
        assert not trial.counts["M5"]


def test_pivot_causality_separate_tests_and_retest_as_support():
    values = [
        (100, 103, 98, 102), (101, 105, 100, 103), (104, 110, 103, 105),
        (102, 104, 101, 103), (101, 103, 100, 101),
    ]
    rows = [_bar(T + i * H, 60, v) for i, v in enumerate(values)]
    rows[-1] = replace(rows[-1], ready=rows[-1].end + MS)
    before = build_history(FR, "-", rows, T + 5 * H)
    assert "pivot_high" not in {z.kind for z in before.levels}
    ready = build_history(FR, "-", rows, T + 5 * H + MS)
    level = next(z for z in ready.levels if z.kind == "pivot_high")
    assert (level.low, level.high) == (105, 110)
    assert level.observed_utc == T + 5 * H + MS and level.origin[-1] == rows[-1].id
    assert "upper_rejection" in {z.kind for z in ready.levels}
    # The first contact after the pivot lasts five adjacent bars.
    for v in [(101, 102, 99, 100)] + [(103, 106, 102, 104)] * 5 + [
        (103, 104, 102, 104), (104, 113, 103, 112), (112, 115, 111, 114),
        (114, 115, 109, 112),
    ]:
        rows.append(_bar(rows[-1].end, 60, v))
    now = rows[-1].end
    h = build_history(FR, "-", rows, now)
    pivot = next(z for z in h.levels if z.id == level.id)
    assert [t.outcome for t in pivot.tests] == ["held", "failed", "failed"]
    assert any(z.kind == "range_low" for z in h.levels)
    flip = next(z for z in h.levels if z.kind == "flip_support")
    assert flip.role == "support" and flip.observed_utc == now
    assert flip.origin[-3:] == tuple(b.id for b in rows[-3:])
    rows[-2] = replace(rows[-2], ready=now + H)
    partial = build_history(FR, "-", rows, now)
    assert not any(z.id == flip.id for z in partial.levels)
    complete = build_history(FR, "-", rows, now + H)
    late = next(z for z in complete.levels if z.id == flip.id)
    assert late.observed_utc == now + H
    assert not any(z.kind == "pivot_high" for z in build_history(FR, "-", rows[:3] + rows[4:5],
                                                                 now).levels)


def test_paris_dst_and_documented_short_day_only_if_already_received():
    # 29 March 2026 in Paris lasts 23 hours, then the summer offset is +02.
    day = datetime(2026, 3, 28, 23, tzinfo=UTC)
    rows = [_bar(day + i * M) for i in range(30)]
    now = day + 23 * H
    closure = Closure(FR, "-", day + 30 * M, now, now, "synthetic-hours")
    for invalid in [replace(closure, epic=TECH), replace(closure, expiry="APR-26"),
                    replace(closure, received=now + MS), replace(closure, source="")]:
        h = build_history(FR, "-", rows, now, closures=[invalid])
        assert h.sessions[0].missing_minutes == 23 * 60 - 30
        assert h.gaps[0].kind == "unknown"
    h = build_history(FR, "-", rows, now, closures=[closure])
    assert [s.day.day for s in h.sessions] == [29, 30]
    assert h.sessions[0].missing_minutes == 0
    assert h.sessions[0].closed_minutes == 23 * 60 - 30
    assert h.gaps[0].kind == "closed" and h.sessions[-1].current
    assert not h.sessions[-1].ohlc and h.partial


def test_five_observed_dates_plus_today_and_utf8_budget():
    rows = [
        _bar(T - d * DAY + i * H, 60, (101, 103 + d, 99, 102), run="private-run")
        for d in (10, 7, 6, 5, 4, 3, 0) for i in range(8)
    ]
    rows += [_bar(T + 8 * H + i * M) for i in range(90)]
    h = build_history(FR, "-", rows, T + 10 * H, issues=("Période écourtée",))
    assert [s.day.day for s in h.sessions] == [14, 15, 16, 17, 18, 21]
    assert {z.kind: z.high for z in h.levels if z.kind in {"previous_high", "week_high"}} == {
        "previous_high": 106, "week_high": 110,
    }
    for budget in (64_000, 6100, 3600):
        data = h.dossier(max_bytes=budget)
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        assert "private-run" not in raw and len(raw.encode()) <= budget
        packet = json.loads(raw)
        assert len(packet["sessions"]) == 6 and all(s["ohlc"] for s in packet["sessions"])
        assert packet["sent"] == {frame: len(v) for frame, v in packet["bars"].items()}
        if budget == 64_000:
            assert packet["sent"]["H1"] == h.counts["H1"] == 49
            assert packet["levels"][0]["origin"] and packet["levels"][0]["observed_utc"]
        else:
            assert packet["degraded"] and packet["sent"]["H1"] in (0, h.counts["H1"])
            if budget == 3600:
                assert packet["resolution"] == "session_summaries" and packet["sent"]["H1"] == 0
    with pytest.raises(ValueError):
        h.dossier(128)


@pytest.fixture()
def archive(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    store = SQLiteStore(path)
    store.initialize()
    return path, MarketCandleRepository(store), JournalEventRepository(store)


def test_archive_exact_scopes_incremental_corrections_and_ask_cutoff(archive):
    path, chart, _ = archive
    scope = MarketCandleScope("demo", OWNER, FR, ChartPriceBasis.BID)
    for s, price, delay in [
        (scope, 100, MS), (replace(scope, environment="live"), 200, MS),
        (replace(scope, account_ref=OTHER), 300, MS), (replace(scope, source_epic=TECH), 400, MS),
        (replace(scope, price_basis=ChartPriceBasis.ASK), 104, MS * 3),
        (replace(scope, resolution_seconds=3600), 102, H),
    ]:
        assert chart.append_closed(s, Candle(T, *([D(price)] * 4)), ingested_at_utc=T + M + delay)
    cutoff = T + M + MS
    h = load_history(path, OWNER, FR, "-", cutoff)
    assert len(h.bars) == 1 and h.bars[0].close == 100 and not h.bars[0].ask
    live = load_history(path, OWNER, FR, "-", cutoff, environment="live")
    assert live.bars[0].close == 200 and not live.bars[0].ask
    assert not load_history(path, OWNER, FR, "MAR-27", cutoff).bars
    assert chart.append_closed(scope, Candle(T, *([D(103)] * 4)), ingested_at_utc=cutoff + MS)
    h = load_history(path, OWNER, FR, "-", cutoff + 2 * MS)
    assert h.bars[0].close == 103 and h.bars[0].ask[-1] == 104
    assert load_history(path, OWNER, FR, "-", cutoff + 2 * H).counts["H1"] == 1
    assert load_history(path, OWNER, FR, "-", cutoff).bars[0].close == 100
    missing = path.with_name("absent.sqlite")
    assert load_history(missing, OWNER, FR, "-", cutoff).issues and not missing.exists()


def _price(i, epic=OIL, expiry="JAN-27", run="7"):
    t = T + i * M
    return PriceMinute(
        OWNER, epic, "USD", expiry, run * 32,
        Candle(t, *([D(100)] * 4)), Candle(t, *([D(101)] * 4)),
        t, t + 50 * MS, 3, t + M + MS,
    )._event()


def test_price_exact_expiry_no_run_stitching_or_private_metadata(archive):
    path, _, journal = archive
    for i in range(5):
        journal.append(_price(i, run="7" if i < 2 else "8"))
    journal.append(_price(5, TECH, "-"))
    h = load_history(path, OWNER, OIL, "JAN-27", T + 5 * M)
    assert h.counts["M1"] == 4
    h = load_history(path, OWNER, OIL, "JAN-27", T + 6 * M)
    assert h.counts["M1"] == 5 and not h.counts["M5"]
    assert h.bars[-1].ask[-1] == 101
    wire = json.dumps(h.dossier())
    assert OWNER not in wire and "8" * 32 not in wire and "demo-price" not in wire
    assert not load_history(path, OWNER, OIL, "FEB-27", T + 6 * M).bars
    assert not load_history(path, OWNER, OIL, "JAN-27", T + 6 * M, environment="live").bars
    assert load_history(path, OWNER, TECH, "-", T + 6 * M + MS).counts["M1"] == 1
    journal.append(_price(6, expiry="FEB-27"))
    assert load_history(path, OWNER, OIL, "FEB-27", T + 8 * M).counts["M1"] == 1
    assert not load_history(path, OWNER, OIL, "JAN-27", T + 8 * M).bars


def test_early_closed_flag_waits_for_the_actual_end_and_excludes_partial(archive):
    path, chart, _ = archive
    scope = MarketCandleScope("demo", OWNER, FR, ChartPriceBasis.BID)
    for i in range(5):
        t = T + i * M
        assert chart.append_closed(
            scope, Candle(t, *([D(100)] * 4)), ingested_at_utc=t + M - 150 * MS,
        )
    assert chart.append_closed(
        scope, Candle(T + 5 * M, *([D(100)] * 4)), quality="partial", ingested_at_utc=T + 6 * M,
    )
    before = load_history(path, OWNER, FR, "-", T + 5 * M - MS)
    assert before.counts["M1"] == 4 and not before.counts["M5"]
    on_time = load_history(path, OWNER, FR, "-", T + 5 * M)
    assert on_time.counts["M5"] == 1 and on_time.bars[-1].ready == T + 5 * M
    assert load_history(path, OWNER, FR, "-", T + 6 * M).counts["M1"] == 5


def test_tech_restart_exact_hour_recovers_without_repairing_price_triggers(archive):
    path, chart, journal = archive
    scope = MarketCandleScope("demo", OWNER, TECH, ChartPriceBasis.BID)
    for i in range(60):
        t = T + i * M
        missing_price = i in (11, 12, 27)
        if not missing_price:
            journal.append(_price(i, TECH, "-", run="7" if i < 27 else "8"))
        row = Candle(t, *([D(100 + i if missing_price else 100)] * 4))
        if i == 26:
            for foreign in (replace(scope, account_ref=OTHER), replace(scope, source_epic=FR),
                            replace(scope, environment="live")):
                assert chart.append_closed(foreign, row, ingested_at_utc=t + M)
        received = T + H + 5 * M if i == 26 else t + M
        assert chart.append_closed(scope, row, ingested_at_utc=received)
    # Together both feeds cover every minute, but neither covers the full hour.
    before = load_history(path, OWNER, TECH, "-", T + H + 4 * M)
    assert before.counts == {"M1": 57, "M5": 10, "M15": 3, "H1": 0}
    assert any("57/60 M1 PRICE" in x and "flux interrompu" in x for x in before.issues)
    after = load_history(path, OWNER, TECH, "-", T + H + 5 * M)
    assert after.counts == {**before.counts, "M15": 4, "H1": 1}
    assert [b for b in after.bars if b.minutes < 15] == [
        b for b in before.bars if b.minutes < 15
    ]
    repaired = next(b for b in after.bars if b.minutes == 15 and b.start == T + 15 * M)
    assert repaired.source == "CHART/M1" and repaired.ready == T + H + 5 * M
    hour = next(b for b in after.bars if b.minutes == 60)
    assert hour.source == "CHART/M1" and hour.ohlc == (100, 127, 100, 100)
    assert hour.ready == T + H + 5 * M and not after.issues
    assert not load_history(path, OWNER, TECH, "-", T + H + 4 * M).counts["H1"]
    # A directly observed H1 always wins, even after the fallback was used.
    assert chart.append_closed(replace(scope, resolution_seconds=3600),
                               Candle(T, *([D(888)] * 4)), ingested_at_utc=T + H + 6 * M)
    native = load_history(path, OWNER, TECH, "-", T + H + 6 * M)
    assert native.counts["H1"] == 1 and native.bars[-1].close == 888


def test_complete_rest_hour_when_price_interrupted_keeps_live_m5():
    price = [_bar(T + i * M, source="PRICE") for i in range(60) if i != 26]
    rest = [_bar(T + i * 5 * M, 5, (101, 105, 99, 102), source="REST") for i in range(12)]
    for minutes in (rest[:-1], [*rest[:-1], replace(rest[-1], ready=T + H + MS)]):
        assert not build_history(TECH, "-", [*price, *minutes], T + H).counts["H1"]
    full = build_history(TECH, "-", [*price, *rest], T + H)
    assert sum(b.minutes == 5 and b.source == "PRICE/M1" for b in full.bars) == 11
    assert full.counts["H1"] == 1 and full.bars[-1].source == "REST/M5"
    assert full.bars[-1].close == 102


def test_native_chart_cannot_disguise_a_known_price_rollover(archive):
    path, chart, journal = archive
    scope = MarketCandleScope("demo", OWNER, TECH, ChartPriceBasis.BID)
    assert chart.append_closed(scope, Candle(T, *([D(50)] * 4)), ingested_at_utc=T + M)
    assert load_history(path, OWNER, TECH, "-", T + M).counts["M1"] == 1
    journal.append(_price(0, TECH, "-"))
    assert load_history(path, OWNER, TECH, "-", T + 2 * M).bars[0].source == "PRICE"
    journal.append(_price(1, TECH, "FEB-27"))
    assert not load_history(path, OWNER, TECH, "-", T + 3 * M).bars

