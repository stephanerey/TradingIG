import json
from datetime import UTC, datetime, timedelta

from scripts.audit_scanner_journal import audit
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore


def test_audit_measures_selection_and_reports_only_aggregate_evidence(tmp_path):
    db = tmp_path / "journal.sqlite"
    store = SQLiteStore(db)
    store.initialize()
    journal = JournalEventRepository(store)
    start = datetime(2026, 12, 16, 10, tzinfo=UTC)
    account = "private_account_fixture"
    epic = "IX.D.CAC.IMF.IP"
    for row_id, minute, strategy, recommendation, score, veto in (
        ("a", 0, "pullback", "watch", "65", False),
        ("b", 0, "trend_follow", "candidate", "82", False),
        ("c", 1, "trend_follow", "no_trade", None, True),
        ("d", 7, "trend_follow", "watch", "70", False),
    ):
        now = start + timedelta(minutes=minute)
        journal.append(JournalEvent(
            f"event_private_{row_id}", now, "technical_analysis_evaluated", "private_batch",
            account, epic, payload={
                "environment": "demo",
                "schema_version": 2,
                "signal": {
                    "strategy_version": "test-v1", "strategy_id": strategy, "side": "buy",
                    "signal_id": f"private_signal_{row_id}", "generated_at_utc": now.isoformat(),
                    "valid_until_utc": (now + timedelta(minutes=5)).isoformat(),
                    "data_state": "ready",
                },
                "scanner": {
                    "recommendation": recommendation, "ranking_score": score,
                    "components": [{"name": "context", "score": score, "veto": veto}],
                    "reason_codes": ["MISSING_CONTEXT", "TEST_CODE:private_details"]
                    if veto else [],
                },
            },
        ))
    before = db.read_bytes()
    report = audit(db, tmp_path / "missing_config.json", start + timedelta(hours=1), 2)
    assert db.read_bytes() == before
    totals = report["totals"]
    assert (totals["evaluations"], totals["episodes"], totals["directional"]) == (4, 2, 4)
    assert (totals["watch"], totals["candidate"], totals["watch_not_selected"]) == (2, 1, 1)
    assert (totals["component_veto"], totals["score_absent"], totals["candidate_not_selected"]) == (
        1, 1, 0,
    )
    assert totals["first_stop"] == {"missing_context": 1, "watch_only": 2}
    assert totals["motifs"] == {"MISSING_CONTEXT": 1, "TEST_CODE": 1}
    assert report["coverage_paris"]["2026-12-15"] is None
    assert report["broker"]["scanner"]["confirmations"] == 0
    assert "private" not in json.dumps(report)
