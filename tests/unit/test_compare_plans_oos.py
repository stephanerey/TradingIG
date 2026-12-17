"""Matched-session ledger mechanics on synthetic portfolios only."""

import csv
from datetime import date

import pytest

from scripts.compare_plans_oos import FIELDS, VARIANTS, compare

FROZEN = date(2026, 12, 31)
SESSIONS = [date(2027, 1, 4), date(2027, 1, 5)]


def _rows():
    rows = []
    for index, day in enumerate(SESSIONS):
        for variant in VARIANTS:
            rows.append(dict(
                session=day.isoformat(), variant=variant, protocol_sha256="b" * 64,
                dataset_sha256=str(index) * 64, currency="EUR", decisions=2, missing=0, trades=1,
                gross_bid_ask="10.02" if not index else "-3", commission="1",
                slippage="0.5", financing="-0.50", analysis="0",
            ))
    rows[2].update(
        trades=0, missing=2, gross_bid_ask=0, commission=0, slippage=0, financing=0,
        analysis="0.006",
    )
    rows[5].update(analysis="0.006")
    return rows


def _write(tmp_path, rows):
    path = tmp_path / "synthetic.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_paired_results_include_consultation_cost_even_when_abstaining(tmp_path):
    entries = _rows()
    result = compare(_write(tmp_path, entries), FROZEN, SESSIONS)
    assert result == compare(_write(tmp_path, reversed(entries)), FROZEN, SESSIONS)
    tech = result["summary"]["technical"]
    assert tech["net"] == "5.02"
    assert tech["max_drawdown_session_close"] == "4.00"
    assisted = result["summary"]["assisted"]
    assert assisted["net"] == "-4.01" and assisted["analysis"] == "0.01"
    assert assisted["missing"] == 2 and assisted["trades"] == 1
    assert result["differences"]["assisted_minus_calendar"] == {
        "net": "-9.03", "median_session": "-4.52", "positive": 0, "negative": 2, "equal": 0,
    }


@pytest.mark.parametrize("change", [
    {"currency": "USD"}, {"dataset_sha256": "e" * 64}, {"protocol_sha256": "f" * 64},
    {"variant": "calendar"}, {"variant": "calendar_and_news"}, {"analysis": ""},
    {"slippage": "NaN"}, {"commission": "-1"}, {"financing": "?"}, {"trades": "0"},
    {"decisions": 3}, {"missing": 2}, {"session": "2027-01-06"},
])
def test_unqualified_evidence_is_rejected(tmp_path, change):
    rows = _rows()
    rows[0].update(change)
    with pytest.raises(ValueError):
        compare(_write(tmp_path, rows), FROZEN, SESSIONS)


def test_missing_session_or_variant_and_training_overlap_are_rejected(tmp_path):
    for rows in (_rows()[:-1], _rows()[:3]):
        with pytest.raises(ValueError):
            compare(_write(tmp_path, rows), FROZEN, SESSIONS)
    with pytest.raises(ValueError):
        compare(_write(tmp_path, _rows()), SESSIONS[0], SESSIONS)
