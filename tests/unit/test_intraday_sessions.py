"""Synthetic times only. Nothing here declares real IG trading hours."""

import csv
from datetime import UTC, datetime, timedelta

import pytest

from scripts.intraday_sessions import session_report
from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, PARIS
from trading_ig_assistant.services.intraday_engine import MARKETS, START

BASE = datetime(2026, 12, 21, 9, tzinfo=UTC)
EPIC = next(iter(MARKETS))
SOURCE = "Fictitious source, private"


def _range(at=BASE, epic=EPIC, n=2):
    return [
        epic,
        at.astimezone(PARIS).isoformat(),
        (at + n * MINUTE).astimezone(PARIS).isoformat(),
        "Europe/Paris",
        SOURCE,
    ]


def _write(tmp_path, *rows):
    path = tmp_path / "calendar.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["epic", "start", "end", "timezone", "source"])
        writer.writerows(rows)
    return path


def _minute(at=BASE, epic=EPIC):
    end = at + MINUTE
    return dict(
        event="minute",
        epic=epic,
        end=end,
        available=end,
        utc=end,
        m15=24,
        covered=True,
        quota="READY",
    )


def test_no_calendar_does_not_infer_hours_from_the_available_data():
    rows, summary = session_report([_minute(), _minute(BASE + MINUTE)], None, BASE + 2 * MINUTE)
    assert rows[0]["minutes"] == 2 and rows[0]["attendues"] is None
    assert rows[0]["statut"] == "Horaires non attestés"
    assert all(r["complete"] == 0 and r["restantes"] == 20 for r in summary)


def test_segments_and_breaks_are_exact_partial_days_do_not_count(tmp_path):
    path = _write(tmp_path, _range(), _range(BASE + 5 * MINUTE, n=1))
    records = [_minute(BASE + i * MINUTE) for i in [0, 1, 3, 5]]
    records.append(dict(epic=EPIC, event="gap", utc=BASE + 4 * MINUTE))
    rows, _ = session_report(records, path, BASE + 2 * MINUTE)
    assert not rows[0]["complete"] and rows[0]["statut"] == "Séance non achevée"
    rows, _ = session_report(records, path, BASE + 6 * MINUTE)
    r = rows[0]
    assert r["complete"] and r["plages"] == 2
    assert r["minutes"] == 4 and r["recues"] == r["attendues"] == r["m15_pretes"] == 3
    assert SOURCE not in repr(rows)
    records.append(dict(epic=EPIC, event="gap", utc=BASE + MINUTE))
    rows, _ = session_report(records, path, BASE + 6 * MINUTE)
    assert not rows[0]["complete"] and rows[0]["interruptions"] == 1


def test_repeated_minutes_never_replace_missing_or_late_data(tmp_path):
    end = BASE + 2 * MINUTE
    path = _write(tmp_path, _range())
    final = _minute(BASE + MINUTE)
    records = [_minute(), _minute(), dict(final, utc=end + MINUTE, available=end + MINUTE)]
    rows, _ = session_report(records, path, end + MINUTE)
    assert rows[0]["doublons"] == rows[0]["manquantes"] == 1 and not rows[0]["complete"]
    records = [_minute(), dict(final, utc=end + timedelta(seconds=1))]
    rows, _ = session_report(records, path, end)
    assert rows[0]["manquantes"] == 1 and not rows[0]["complete"]


def test_utc_midnight_is_not_paris_midnight_and_pretrial_minutes_are_excluded(tmp_path):
    path = _write(tmp_path, _range(START - MINUTE))
    rows, summary = session_report([_minute(START - MINUTE), _minute(START)], path, START + MINUTE)
    assert [r["date_paris"] for r in rows] == ["2026-12-18", "2026-12-19"]
    assert [r["complete"] for r in rows] == [0, 1]
    assert summary[0]["complete"] == 1 and summary[-1]["complete"] == 0


def test_twentieth_common_day_requires_same_dates_for_all_exact_contracts(tmp_path):
    # Synthetic one-minute sessions exercise intersection, not trading hours.
    days = [BASE + timedelta(days=i) for i in range(22)]
    path = _write(tmp_path, *(_range(day, epic, 1) for day in days for epic in MARKETS))
    records = [
        _minute(day, epic) for day in days for epic in MARKETS if day != days[int(epic == EPIC)]
    ]
    _, result = session_report(records, path, days[20] + MINUTE)
    assert all(r["complete"] == 20 for r in result[:-1])
    assert result[-1]["complete"] == 19 and result[-1]["date_20e"] is None
    assert result[-1]["point_etape"] == "En attente"
    _, result = session_report(records, path, days[21] + MINUTE)
    assert result[-1] == dict(
        epic="Total",
        complete=20,
        restantes=0,
        date_20e=days[-1].date().isoformat(),
        point_etape="Bilan à examiner",
    )


@pytest.mark.parametrize(
    "index,value",
    [
        (0, "UNKNOWN"),
        (1, "2026-12-21T10:00:00"),
        (1, "2026-12-21T10:00:00+02:00"),
        (1, "2026-12-21T10:00:30+01:00"),
        (2, "2026-12-21T09:00:00+01:00"),
        (3, "Nonexistent/Timezone"),
        (4, " "),
    ],
)
def test_bad_hours_or_unattributed_source_are_rejected(tmp_path, index, value):
    row = _range()
    row[index] = value
    with pytest.raises(ValueError):
        session_report([], _write(tmp_path, row), BASE + 2 * MINUTE)


def test_overlapping_segments_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        session_report([], _write(tmp_path, _range(), _range(BASE + MINUTE)), BASE + 3 * MINUTE)


@pytest.mark.parametrize(
    "day,expected", [(datetime(2027, 3, 28), 23 * 60), (datetime(2027, 10, 31), 25 * 60)]
)
def test_dst_days_count_elapsed_minutes_instead_of_local_wall_times(tmp_path, day, expected):
    start = day.replace(tzinfo=PARIS).astimezone(UTC)
    end = (day + timedelta(days=1)).replace(tzinfo=PARIS).astimezone(UTC)
    rows, _ = session_report([], _write(tmp_path, _range(start, n=expected)), end)
    assert len(rows) == 1 and rows[0]["attendues"] == rows[0]["manquantes"] == expected


def test_expected_overnight_and_midday_gaps_do_not_erase_a_full_day(tmp_path):
    path = _write(tmp_path, _range(), _range(BASE + 5 * MINUTE))
    events = []
    for i in [0, 5]:
        at = BASE + i * MINUTE
        events.extend(
            [
                dict(epic=EPIC, event="gap", utc=at + MINUTE, reason="Interruption de la série M1"),
                _minute(at),
                _minute(at + MINUTE),
            ]
        )
    rows, _ = session_report(events, path, BASE + 7 * MINUTE)
    assert rows[0]["complete"] and rows[0]["reprises_prevues"] == 2
    events[0]["reason"] = "Reconnexion · série interrompue"
    rows, _ = session_report(events, path, BASE + 7 * MINUTE)
    assert not rows[0]["complete"] and rows[0]["interruptions"] == 1
