"""Offline audit of a bounded Scanner session, including anonymization and scope isolation."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from scripts.diagnose_scanner_session import diagnose, parse_utc
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_plan_journal import _local_scope

START = datetime(2026, 12, 17, 15, 27, 12, tzinfo=UTC)
END = START + timedelta(seconds=2)
EPIC = "IX.D.NASDAQ.IEN.IP"
ACCOUNT = opaque_ig_account_ref("sample-private")
SCANNER = "technical_analysis_evaluated"


def _journal(db):
    store = SQLiteStore(db)
    store.initialize()
    repo = JournalEventRepository(store)
    n = 0

    def append(kind, payload, *, at=START, epic=EPIC, scope=ACCOUNT, link="private_link"):
        nonlocal n
        n += 1
        repo.append(JournalEvent(f"private_{n}", at, kind, link, scope, epic, payload))

    return append


def _signal(ident, *, env="demo", rank=None, side="buy", fee=False):
    evidence = ["product_spread:2.5", "product_point_value:1"]
    if fee:
        evidence.extend(["round_trip_fee_sides:2", "conversion_fee_rate:0.008",
                         "conversion_bid_offer:1.04/1.05", "execution_cost_percent:12.9"])
    return {
        "environment": env, "product": {"currency": "USD"},
        "signal": {"side": side, "signal_id": f"private_{ident}",
                   "entry_zone": ["10", "15"], "target": "35" if side == "buy" else "-10"},
        "scanner": {
            "recommendation": "watch" if rank else "no_trade", "ranking_score": rank,
            "components": [
                {"name": "technical", "score": "100"},
                {"name": "context", "score": "50" if fee else None,
                 "reason_codes": ["NEWS_NEUTRAL"] if fee else []},
                {"name": "execution_cost", "score": "50" if fee else None,
                 "reason_codes": [] if fee else ["CFD_FX_PAIR_UNVERIFIED", "private_extra"],
                 "provenance": evidence},
            ],
            "reason_codes": ["PRIVATE_STRING:private_extra"],
        },
    }


def test_window_counts_and_redaction(tmp_path):
    db = tmp_path / "private.sqlite"
    append = _journal(db)
    append(SCANNER, _signal(1), at=START - timedelta(microseconds=1))
    append(SCANNER, _signal(2))
    append(SCANNER, _signal(3, rank="72.06", side="sell", fee=True),
           at=END - timedelta(microseconds=1))
    append(SCANNER, _signal(4, side="flat"))
    append(SCANNER, _signal(5), at=END)
    append(SCANNER, _signal(6, env="live"))
    append("technical_analysis_skipped", {"environment": "demo"}, epic="private.fixture")
    for i, decision in enumerate(("WAIT", "ACTIVE", "ACTIVE")):
        append("market_plan_revision",
               {"plan": {"reference_epic": EPIC, "decision": decision,
                         "plan_id": "private_logical_id"}},
               epic="US_TECH_100", scope=_local_scope(f"plans:demo:{ACCOUNT}"), link=f"r{i}")
    append("market_plan_revision", {"plan": {"reference_epic": EPIC, "decision": "ACTIVE"}},
           scope=_local_scope(f"plans:live:{ACCOUNT}"))
    append("market_plan_revision", {"plan": {"reference_epic": EPIC, "decision": "ACTIVE"}},
           scope="private_unmatched")
    for state in ("waiting", "ready", "sent"):
        append("trading_workspace_proposal", {"state": state}, link="TIGDprivate")
    append("trading_workspace_proposal", {"state": "blocked"}, link="TIGLprivate")
    append("ig_demo_started", {"action": "open", "origin": "scanner_workspace_demo_assisted_news"})
    append("ig_demo_confirmed", {"action": "open"})
    append("ig_live_started", {"action": "open"})
    before = db.read_bytes()
    report = diagnose(db, START, END, "demo", account_currency="EUR")
    assert before == db.read_bytes()
    assert "private" not in json.dumps(report).lower()
    assert ACCOUNT not in json.dumps(report)
    assert report["unattributed_plan_revisions"] == 1
    assert report["totals"]["skipped"] == 1
    row = report["by_epic"][EPIC]
    assert (row["ready"], row["directional"], row["buy"], row["sell"]) == (3, 2, 1, 1)
    assert row["distinct_signals"] == 2
    assert row["watch"] == row["no_trade"] == row["neutral"] == 1
    assert row["candidate"] == 0
    assert row["best_score"] == 72.06
    assert row["missing_cost"] == row["missing_context"] == 1
    assert row["cost_blockers"] == {"CFD_FX_PAIR_UNVERIFIED": 1}
    assert row["commission_unattested"] == row["fx_unattested"] == 1
    assert row["cost_percent_min"] == 12.9
    assert row["spread_percent_min"] == row["spread_percent_max"] == 12.5
    assert row["active_plan_revisions"] == 2
    assert row["distinct_active_plans"] == 1
    assert row["proposals"] == row["ready_proposals"] == 1
    assert row["ig_started"] == row["ig_confirmed"] == row["ig_scanner_started"] == 1
    assert row["ig_automatic_started"] is None


def test_fractional_utc_boundary_no_unjustified_fx_inference(tmp_path):
    db = tmp_path / "journal.sqlite"
    append = _journal(db)
    append(SCANNER, _signal(1))
    append(SCANNER, _signal(2), at=START + timedelta(microseconds=1))
    append(SCANNER, _signal(3), at=START + timedelta(microseconds=2))
    report = diagnose(db, START + timedelta(microseconds=1),
                      START + timedelta(microseconds=2), "demo")
    assert report["totals"]["ready"] == 1
    assert report["totals"]["fx_unattested"] is None
    assert report["totals"]["best_score"] is None


def test_explicit_utc_and_nonempty_window_no_file_creation(tmp_path):
    db = tmp_path / "absent.sqlite"
    for value in ("2026-12-17T15:27:12", "2026-12-17T15:27:12+01:00"):
        with pytest.raises(ValueError):
            parse_utc(value)
    assert parse_utc("2026-12-17T15:27:12Z") == START
    with pytest.raises(ValueError):
        diagnose(db, END, START, "demo")
    with pytest.raises(OSError):
        diagnose(db, START, END, "demo")
    assert not db.exists()


def test_zero_cost_score_is_known_and_not_a_missing_commission(tmp_path):
    db = tmp_path / "live.sqlite"
    append = _journal(db)
    for i, score in enumerate(("63.24", "72.06", "72.06")):
        row = _signal(i, env="live", rank=score, fee=True)
        row["scanner"]["components"][2]["score"] = "0"
        append(SCANNER, row)
    append("ig_live_started", {"action": "open", "origin": "manual_cfd"})
    append("ig_live_cancelled", {"action": "open"})
    append("trading_workspace_proposal", {"state": "blocked"}, link="TIGLprivate")
    aggregate = diagnose(db, START, END, "live", account_currency="USD")["totals"]
    assert aggregate["best_score"] == 72.06
    assert aggregate["evaluations_at_best_score"] == 2
    assert aggregate["cost_zero"] == 3
    assert aggregate["missing_cost"] == aggregate["commission_unattested"] == 0
    assert aggregate["ig_started"] == aggregate["ig_cancelled"] == 1
    assert aggregate["ig_scanner_started"] == aggregate["ig_confirmed"] == 0
    assert aggregate["blocked_proposals"] == 1
