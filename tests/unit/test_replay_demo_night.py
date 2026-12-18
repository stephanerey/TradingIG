"""Exercise the audit on isolated fixtures and an anonymised fixed-window report."""
import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from scripts import replay_demo_night as night

REPORT = (Path(__file__).resolve().parents[2] /
          "docs/codex/tasks/2026-12-18_cfd-nuit/rejeu.json")


def test_read_only_window_excludes_even_fractional_seconds_in_final_minute():
    with sqlite3.connect(":memory:") as db:
        with pytest.raises(ValueError, match="Read-only"):
            night.audit(db)
        db.execute(
            "CREATE TABLE journal_events(timestamp_utc,sequence,account_ref,instrument_id,"
            "event_type,payload_json)"
        )
        times = ["00:14:26.999999", "00:14:27", "00:14:27.000001", "00:37:59.999999",
                 "00:38:00", "00:38:00.000001"]
        db.executemany(
            "INSERT INTO journal_events VALUES (?, ?, 'scope', 'demo', 'bar', '{}')",
            [(f"2026-12-18T{time}Z", index) for index, time in enumerate(times)],
        )
        db.execute("PRAGMA query_only=ON")
        assert [x[0] for x in night._records(db, "bar")] == [
            datetime.fromisoformat(f"2026-12-18T{t}Z") for t in times[1:4]
        ]


def test_fx_control_neither_uses_rest_as_price_nor_looks_ahead():
    at = datetime.fromisoformat(night.START + "Z")
    details = {
        "instrument": {
            "epic": night.EUR_USD_EPIC, "name": "EUR/USD ", "onePipMeans": "0.0001 USD/EUR",
            "type": "CURRENCIES", "unit": "CONTRACTS", "expiry": "-", "valueOfOnePip": "10.00",
            "contractSize": "100000", "currencies": [{"code": "USD", "isDefault": False}],
        },
        "snapshot": {
            "decimalPlacesFactor": 5, "scalingFactor": 10000, "bid": 1.07242, "offer": 1.07255,
            "delayTime": 0, "marketStatus": "TRADEABLE",
        },
    }
    feed = {night.EUR_USD_EPIC: [(at, details)]}
    assert night._fx(feed, at - timedelta(microseconds=1)) is None
    price = night._fx(feed, at)
    assert (price.bid, price.offer) == night.FX
    assert price.bid != Decimal(str(details["snapshot"]["bid"]))
    details["instrument"]["epic"] = "CS.D.GBPUSD.CEF.IP"
    assert night._fx(feed, at) is None


def test_scope_and_controls_in_public_report():
    text = REPORT.read_text(encoding="utf-8-sig")
    assert not any(word in text for word in (
        "account_ref", "ig-account:", "account_id", "plan_id", "snapshot_id", "session",
        "signal_id", "authorization", "Bearer ",
    ))
    results = json.loads(text)
    assert results["eur_usd_price_minutes"] == 0 and results["eur_usd_rest_samples"] == 1
    markets = results["markets"]
    assert tuple(markets) == night.FAVOURITES
    assert sum(m["evaluations"] for m in markets.values()) == 90
    assert sum(m["directional"] for m in markets.values()) == 29
    assert all(not m["fx_rates_observed"] for m in markets.values())
    assert all(m["native_issue"] is None for m in markets.values())
    assert all(m["verified_point_value"] == "1.00" for m in markets.values())
    france, nasdaq, gold, oil = markets.values()
    assert france["recorded"] == france["hypothetical"] == {"watch": 2, "no_trade": 1}
    assert gold["distinct_minutes"] == 21 and gold["recorded"] == {"no_trade": 24}
    assert Counter(c["control_score"] for c in gold["comparisons"]) == {"63.24": 18, "72.06": 6}
    assert gold["type"] == "CURRENCIES" and oil["expiry"] == "JAN-27"
    assert oil["price_minutes"] == nasdaq["price_minutes"] == 22
    assert nasdaq["hypothetical"] == {"watch": 1} and oil["hypothetical"] == {"no_trade": 1}
    episodes = results["episodes"]
    assert len({(e["number"], e["episode"]) for e in episodes}) == len(episodes) == 8
    assert Counter(e["origin"] for e in episodes) == {"technical": 5, "ai": 3}
    assert all(e["epic"] == night.FAVOURITES[2] and e["side"] == "buy" for e in episodes)
    for event in episodes:
        assert not event["recorded_ticket"] and event["recorded"] == "CFD_UNVERIFIED"
        assert event["archived_inputs_only"] == "PORTFOLIO_UNKNOWN"
        assert event["hypothetical_no_fx"] == "CURRENCY_MISMATCH"
        assert event["hypothetical_no_estimates"] == "TRADING_COSTS_UNKNOWN"
        assert event["hypothetical_complete"] == "SIMULATION_READY"
        draft = event["hypothetical_ticket"]
        assert Decimal(draft["entry"]) == Decimal(event["ask"]) + Decimal("0.10")
        assert Decimal(draft["estimated_gain_eur"]) > 0


def test_extended_window_keeps_multiple_strategies_distinct_from_entry_minutes():
    text = REPORT.with_name("controle-0147.json").read_text(encoding="utf-8-sig")
    assert not any(word in text for word in (
        "account_ref", "ig-account:", "account_id", "plan_id", "snapshot_id", "session",
        "signal_id", "authorization", "Bearer ",
    ))
    results = json.loads(text)
    assert results["eur_usd_price_minutes"] == 0
    assert results["until_exclusive_utc"] == "2026-12-18T00:47:00Z"
    markets = results["markets"]
    assert sum(m["evaluations"] for m in markets.values()) == 192
    assert sum(m["directional"] for m in markets.values()) == 67
    assert all(not m["fx_rates_observed"] for m in markets.values())
    assert all(m["recorded"].get("candidate", 0) == 0 for m in markets.values())
    candidates = [(epic, r) for epic, market in markets.items() for r in market["comparisons"]
                  if r["control_recommendation"] == "candidate"]
    assert len(candidates) == 4
    assert all(epic == night.FAVOURITES[1] and r["control_score"] == "77.94"
               and r["side"] == "buy" and r["spread"] == "2.5" for epic, r in candidates)
    assert {(datetime.fromisoformat(r["at_utc"]).minute, r["strategy"]) for _, r in candidates} == {
        (minute, strategy) for minute in (39, 40) for strategy in ("pullback", "trend_follow")
    }
