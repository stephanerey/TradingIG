"""Account-scoped, point-in-time audit of archived technical activations on 17 Dec 2026."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from decimal import Decimal as D

from scripts.replay_analysis_cases import archive, check, dt
from trading_ig_assistant.app.config import default_paper_database_path
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_plans import (
    MarketHorizon,
    MarketLevel,
    MarketQuote,
    MarketSnapshot,
)
from trading_ig_assistant.services.market_plan_journal import _local_scope, _read_plan
from trading_ig_assistant.services.market_plan_simulation import simulate_plan

START = "2026-12-16T23:00:00"
END = "2026-12-17T23:00:00"
# Comparator only. Never infer that an instrument was followed at a past instant.
EVENING = {
    "FRANCE_40": "IX.D.CAC.IMF.IP", "US_TECH_100": "IX.D.NASDAQ.IEN.IP",
    "US_CRUDE": "EN.D.CL.FWE3.IP", "SPOT_GOLD": "CS.D.CFEGOLD.CEF.IP",
    "GERMANY_40": None,
}


def activations(rows):
    """Count runs, not refreshes. Include the prior day's final state when crossing midnight."""
    active, ever = set(), set()
    for at, scope, market, raw in rows:
        record = json.loads(raw)
        p = record["plan"]
        if p.get("origin", "technical") != "technical":
            continue
        key = (scope, market, p["reference_epic"], p["plan_id"])
        if p["decision"] != "ACTIVE":
            active.discard(key)
            continue
        transition = "continued" if key in active else "return" if key in ever else "first"
        active.add(key)
        ever.add(key)
        if START <= at < END:
            yield key, transition, dt(at), p, record["snapshot"]


def _last_m1(db, owner, epic, at, basis):
    # A recorded ACTIVE plan already has its M1 trigger. Simulation verifies the
    # presence of closed history. No later candle is used to infer confirmation.
    row = db.execute(
        "SELECT timestamp_utc,open_value,high_value,low_value,close_value "
        "FROM market_candles WHERE account_ref=? AND environment='demo' AND source_epic=? "
        "AND price_basis=? AND resolution_seconds=60 AND quality='closed' AND correction_version=1 "
        "AND timestamp_utc<? AND ingested_at_utc<=? ORDER BY timestamp_utc DESC LIMIT 1",
        (owner, epic, basis, at.strftime("%Y-%m-%dT%H:%M:"),
         at.isoformat(timespec="microseconds").replace("+00:00", "Z")),
    ).fetchone()
    if row and 60 <= (at - dt(row[0])).total_seconds() <= 120:
        return (Candle(dt(row[0]), *map(D, row[1:])),)
    return ()


def _snapshot(plan, at, s, last):
    check(
        s["snapshot_id"] and s["snapshot_id"] == plan.snapshot_id
        and s["epic"] == plan.reference_epic and s["market"] == plan.market.value
        and s["price_basis"] == plan.price_basis.value
        and at == dt(s["as_of_utc"]) == plan.evaluated_at_utc,
        "Mismatched historical snapshot",
    )
    q = s["quote"]
    quote = MarketQuote(
        q["epic"], D(q["bid"]), D(q["ask"]), dt(q["observed_at_utc"]),
        dt(q["received_at_utc"]), q["source"], q["delayed"],
    )
    check(quote.received_at_utc <= at and quote.epic == plan.reference_epic, "Wrong quote")
    # Keep the levels, ATR and trigger actually recorded in this snapshot. No
    # regeneration using the current catalogue or bars observed after activation.
    levels = {}
    for item in s["levels"]:
        if item["timeframe"] != "M5":
            continue
        check(item["source_epic"] == plan.reference_epic
              and item["price_basis"] == plan.price_basis.value
              and dt(item["anchor_at_utc"]) <= at, "Wrong reference level")
        levels[item["role"]] = MarketLevel(
            item["level_id"], item["role"], "M5", D(item["price"]),
            dt(item["anchor_at_utc"]), item["source_epic"], plan.price_basis,
        )
    m5 = next(h for h in s["horizons"] if h["timeframe"] == "M5")
    horizons = (
        MarketHorizon("M1", 60, last, None, None, None, 0, 0, 14),
        MarketHorizon("M5", 300, (), levels.get("support"), levels.get("resistance"),
                      D(m5["atr"]) if m5["atr"] else None, m5["excluded_incomplete"],
                      m5["excluded_pre_gap"], 14),
    )
    return MarketSnapshot(
        plan.snapshot_id, plan.market, plan.reference_epic, at, plan.price_basis,
        quote, horizons, (), tuple(s["missing"]), EventRisk(s["event_risk"]),
        hold_until_utc=dt(s["hold_until_utc"]) if s["hold_until_utc"] else None,
        context_reason=s["context_reason"],
        last_hold_end_utc=dt(s["last_hold_end_utc"]) if s.get("last_hold_end_utc") else None,
        market_status=s["market_status"],
    )


def classify(plan, snapshot, at, *, contracts=(), portfolio=None):
    # The archived v1 snapshot contains reference data only. Empty contracts
    # mean "unrecorded", not evidence that the user wasn't following this EPIC.
    result = simulate_plan(plan, snapshot, contracts, portfolio=portfolio, as_of_utc=at)
    if result.ticket is not None:
        return "possible", result.reason
    if result.reason == "REFERENCE_NOT_FOLLOWED" and not contracts:
        return "insufficient_evidence", "FOLLOWED_CONTRACT_TERMS_NOT_ARCHIVED"
    if result.reason == "FRESH_REFERENCE_UNAVAILABLE" and not snapshot.horizon("M1").candles:
        return "insufficient_evidence", "LAST_CLOSED_M1_UNPROVEN"
    return "blocked", result.reason


def audit(db):
    accounts = {
        _local_scope(f"plans:demo:{account}"): account
        for (account,) in db.execute(
            "SELECT DISTINCT account_ref FROM market_candles "
            "WHERE environment='demo' AND ingested_at_utc<?", (END,),
        )
    }
    events = db.execute(
        "SELECT timestamp_utc,account_ref,instrument_id,payload_json FROM journal_events "
        "WHERE event_type='market_plan_revision' AND timestamp_utc<? "
        "ORDER BY timestamp_utc,sequence", (END,),
    )
    summary = defaultdict(Counter)
    plan_numbers, details = {}, []
    for key, transition, at, fields, s in activations(events):
        scope, market, epic, _ = key
        tally = summary[market]
        tally["active_revisions"] += 1
        first_today = key not in plan_numbers
        if first_today:
            plan_numbers[key] = len(plan_numbers) + 1
            tally["plans"] += 1
        tally[transition] += 1
        if transition == "continued" and not first_today:
            continue
        check(scope in accounts and fields["market"] == market, "Unbound plan owner or market")
        plan = _read_plan(dict(fields))
        last = _last_m1(db, accounts[scope], epic, at, plan.price_basis.value)
        snap = _snapshot(plan, at, s, last)
        status, reason = classify(plan, snap, at)
        if first_today:
            tally[status] += 1
            tally[reason] += 1
        details.append({
            "ordinal": plan_numbers[key], "transition": transition,
            "first_in_window": first_today, "at_utc": at, "market": market,
            "reference": epic, "evening_favourite_for_comparison_only": EVENING[market],
            "recorded_suggestion": plan.suggested_contract,
            "side": plan.side.value, "valid_until_utc": plan.entry_until_utc,
            "observed_utc": snap.quote.observed_at_utc, "received_utc": snap.quote.received_at_utc,
            "bid": snap.quote.bid, "ask": snap.quote.ask, "market_status": snap.market_status,
            "risk": snap.event_risk.value, "context": snap.context_reason,
            "m1_closed_at_source": bool(last),
            "m5_closed": next(h["closed_count"] for h in s["horizons"] if h["timeframe"] == "M5"),
            "assessment": status, "reason": reason,
        })
    totals = sum(summary.values(), Counter())
    return {
        "start_inclusive_utc": START, "end_exclusive_utc": END,
        "counts": {**totals, "possible": totals["possible"]}, "by_market": summary,
        "activation_history": details,
    }


def main():
    with archive(default_paper_database_path()) as db:
        report = audit(db)
    check(report["counts"]["plans"] == 56 and report["counts"]["active_revisions"] == 695,
          "The archive does not match the December control")
    print(json.dumps(report, ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    main()
