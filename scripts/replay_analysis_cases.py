"""Two dated checks for the local Scanner. Offline, read-only, no account configuration."""
from __future__ import annotations

import json
import runpy
import sqlite3
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

from trading_ig_assistant.app.config import default_paper_database_path
from trading_ig_assistant.domain.analysis import AnalysisCandle, IndicatorInput
from trading_ig_assistant.services.scanner_preview_service import (
    default_scanner_strategy_profile,
    evaluate_technical_strategies,
)

FRANCE = "IX.D.CAC.IMF.IP"
IEN = "IX.D.NASDAQ.IEN.IP"
FIXTURE = Path(__file__).resolve().parents[1] / (
    "docs/codex/tasks/2026-12-17_absence-ordres/rejeu_nasdaq.py"
)
MINUTE = timedelta(minutes=1)
dt = datetime.fromisoformat


@contextmanager
def archive(path: Path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA query_only").fetchone()[0] != 1:
            raise RuntimeError("Read-only connection required")
        db.execute("BEGIN")
        yield db


def scanner_rows(db, epic, start, end):
    scopes = set()
    for timestamp, account, raw in db.execute(
        "SELECT timestamp_utc, account_ref, payload_json FROM journal_events "
        "WHERE event_type='technical_analysis_evaluated' AND instrument_id=? "
        "AND timestamp_utc>=? AND timestamp_utc<? ORDER BY timestamp_utc, sequence",
        (epic, start, end),
    ):
        p = json.loads(raw)
        if p["environment"] != "demo":
            continue
        scopes.add(account)
        if len(scopes) > 1 or p["signal"]["instrument_id"] != epic:
            raise ValueError("Ambiguous historical scope")
        yield dt(timestamp), p


def check(condition, message):
    if not condition:
        raise ValueError(message)


def _closed_input(db, at, n):
    # The scanner and the candle archive use different pseudonym namespaces.
    # Require a single series, then verify the exact indicator and level values.
    data = db.execute(
        "SELECT account_ref, timestamp_utc, open_value, high_value, low_value, close_value, "
        "ingested_at_utc FROM market_candles WHERE source_epic=? AND environment='demo' "
        "AND price_basis='bid' AND quality='closed' AND correction_version=1 "
        "AND resolution_seconds=60 AND timestamp_utc>=? AND timestamp_utc<? "
        "AND ingested_at_utc<=? ORDER BY timestamp_utc",
        (
            FRANCE, (at.replace(second=0, microsecond=0) - MINUTE * n).strftime("%Y-%m-%dT%H:%M:"),
            at.replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:"),
            at.isoformat(timespec="microseconds").replace("+00:00", "Z"),
        ),
    ).fetchall()
    check(len(data) == n and len({r[0] for r in data}) == 1, "Missing or ambiguous BID series")
    bars = tuple(AnalysisCandle(dt(r[1]), *map(D, r[2:6])) for r in data)
    check(all(
        bar.timestamp_utc + MINUTE * (n - i) == at.replace(second=0, microsecond=0)
        and dt(data[i][-1]) <= at
        for i, bar in enumerate(bars)
    ), "Gap or late candle")
    return IndicatorInput(FRANCE, "M1", "archive", "bid", bars), dt(data[-1][-1])


def france(db):
    result = []
    for at, row in scanner_rows(db, FRANCE, "2026-12-17T21:52:", "2026-12-17T21:54:"):
        bars, received = _closed_input(db, at, row["closed_candle_window"]["used_closed_candles"])
        actual = row["signal"]
        signals = evaluate_technical_strategies(bars, default_scanner_strategy_profile())
        signal = next(s for s in signals if s.strategy_id == actual["strategy_id"])
        check(
            signal.side.value == actual["side"]
            and signal.generated_at_utc == dt(actual["generated_at_utc"])
            and signal.reason_codes == tuple(actual["reason_codes"]),
            "Technical signal differs from archive",
        )
        historical = row["scanner"]
        components = {c["name"]: c for c in historical["components"]}
        evidence = dict(s.split(":", 1) for s in components["execution_cost"]["provenance"]
                        if ":" in s)
        spread = D(evidence["product_spread"])
        details = {
            "bar_open_utc": bars.candles[-1].timestamp_utc,
            "bar_close_utc": bars.candles[-1].timestamp_utc + MINUTE,
            "bar_received_utc": received, "quote_tick_utc": None,
            "signal_utc": signal.generated_at_utc, "evaluation_utc": at,
            "bid_close": bars.candles[-1].close, "spread": spread,
            "strategy": signal.strategy_id, "side": signal.side.value,
            "reason": signal.reason_codes[0], "recorded": historical["recommendation"],
            "score": historical["ranking_score"],
        }
        result.append(details)
        if signal.side.value == "flat":
            check(signal.entry_zone is None, "Unexpected flat entry")
            continue
        check(signal.side.value == "sell"
              and signal.entry_zone == tuple(map(D, actual["entry_zone"]))
              and signal.invalidation == D(actual["invalidation"])
              and signal.target == D(actual["target"]), "Inconsistent geometry")
        atr = D(dict(signal.features)["atr"])
        entry = signal.entry_zone[0]
        gross = entry - signal.target
        fee = D(evidence["round_trip_fee_points"])
        net = gross - spread - fee
        weighted = sum(D(c["score"]) * D(c["weight"]) for c in components.values())
        score = (weighted / sum(D(c["weight"]) for c in components.values())).quantize(D(".01"))
        check(
            score == D(historical["ranking_score"]) == D("72.06")
            and atr == D("1.000857921909844290650837399")
            and bars.candles[-1].close == D("8067.60") and spread == 4
            and round(gross, 6) == D("1.901630") and round(net, 6) == D("-2.098370"),
            "Historical control mismatch",
        )
        details.update(
            atr=atr, bid_zone=signal.entry_zone, entry_bid=entry, target_bid=signal.target,
            exit_ask_at_constant_spread=signal.target + spread, stop_bid=signal.invalidation,
            gross_points=gross, commission_points=fee, slippage=None,
            target_net_before_slippage=net, eligibility="NON_POSITIVE_TARGET",
        )
    check(Counter((s["evaluation_utc"].strftime("%H:%M:%S"), s["side"]) for s in result) == {
        ("21:52:03", "sell"): 2, ("21:52:03", "flat"): 1, ("21:53:04", "flat"): 3,
    }, "Missing France 40 comparison")
    return result


def nasdaq(db):
    counts, missing = Counter(), Counter()
    for _, row in scanner_rows(db, IEN, "2026-12-17T15:27:12", "2026-12-17T19:45:00"):
        if row["signal"]["side"] == "flat":
            continue
        product = row["product"]
        costs = next(c for c in row["scanner"]["components"] if c["name"] == "execution_cost")
        counts[row["scanner"]["recommendation"]] += 1
        for name in ("instrument_type", "expiry", "currency"):
            missing[name] += product.get(name) is None
        missing["execution_cost"] += costs["score"] is None
        check(product["epic"] == IEN and product["currency"] == "USD", "Wrong contract")
    check(counts == {"no_trade": 262} and missing["execution_cost"] == 262, "Wrong IEN window")
    return {
        "epic": IEN, "recorded": counts, "missing_in_archive": missing,
        "product_currency": "USD", "historical_fx_status": "UNPROVEN",
        "first_unproven_field": "instrument.type" if missing["instrument_type"] else None,
    }


def main():
    with archive(default_paper_database_path()) as db:
        recorded = {"france_m1": france(db), "ien": nasdaq(db)}
    # The original fixture opens its own mode=ro/query_only connection.
    hypothetical = runpy.run_path(str(FIXTURE))["replay"]()
    check(hypothetical["journal"] == recorded["ien"]["recorded"]
          and hypothetical["simulation"] == {"candidate": 102, "watch": 160},
          "Fixture differs from reference")
    print(json.dumps({"observed": recorded, "hypothetical_only": hypothetical},
                     ensure_ascii=False, default=str, indent=2))


if __name__ == "__main__":
    main()
