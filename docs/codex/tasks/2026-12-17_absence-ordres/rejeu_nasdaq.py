"""Rejouer les scores du 17 décembre avec les conditions fictives du test EUR/USD."""
import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path

from trading_ig_assistant.adapters.ig_manual_demo import qualify_cfd_details
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.analysis import (
    DataState,
    ScoreComponent,
    ScoreComponentName,
    SignalSide,
    StrategySignal,
)
from trading_ig_assistant.domain.products import AssetClass
from trading_ig_assistant.services.cfd_commission import resolve_cash_cfd_fee
from trading_ig_assistant.services.cfd_fx import IG_FR_STANDARD_CONVERSION_RATE, CfdFxRate
from trading_ig_assistant.services.scanner_component_service import ScannerComponentService
from trading_ig_assistant.services.setup_scoring_service import SetupScoringService

EPIC = "IX.D.NASDAQ.IEN.IP"
JOURNAL = Path.home() / ".trading_ig_assistant" / "data" / "trading_ig_assistant.sqlite"
START = "2026-12-17T15:27:12"
END = "2026-12-17T19:45:00"


def replay():
    # The IG payload and EUR/USD levels below are synthetic. Only the recorded
    # levels, scores, weights, vetoes and product spread come from the session.
    body = {
        "instrument": {
            "epic": EPIC, "type": "INDICES", "unit": "CONTRACTS", "expiry": "-",
            "lotSize": 1, "contractSize": "1", "onePipMeans": "1.00", "valueOfOnePip": "1",
            "currencies": [{"code": "USD", "isDefault": True}],
            "forceOpenAllowed": True, "stopsLimitsAllowed": True,
        },
        "snapshot": {
            "scalingFactor": 1, "decimalPlacesFactor": 4,
            "delayTime": 0, "marketStatus": "TRADEABLE",
        },
        "dealingRules": {
            "marketOrderPreference": "AVAILABLE_DEFAULT_OFF",
            "minDealSize": {"value": 0.5, "unit": "POINTS"},
            "minNormalStopOrLimitDistance": {"value": 4, "unit": "POINTS"},
            "maxStopOrLimitDistance": {"value": 75, "unit": "PERCENTAGE"},
        },
    }
    contract, issue = qualify_cfd_details(body, expected_epic=EPIC)
    assert contract and not issue
    rate = CfdFxRate("EUR", "USD", D("1.034"), D("1.035"), IG_FR_STANDARD_CONVERSION_RATE)
    scoring = SetupScoringService()
    engine = ScannerComponentService()
    actual, replayed, scores = Counter(), Counter(), Counter()
    minutes = set()
    with closing(sqlite3.connect(JOURNAL.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute(
            "SELECT payload_json FROM journal_events WHERE instrument_id=? "
            "AND event_type='technical_analysis_evaluated' AND timestamp_utc>=? "
            "AND timestamp_utc<?", (EPIC, START, END),
        )
        for (raw,) in rows:
            p = json.loads(raw)
            data = p["signal"]
            if p["environment"] != "demo" or data["side"] == "flat":
                continue
            signal = StrategySignal(
                signal_id=data["signal_id"], strategy_id=data["strategy_id"],
                strategy_version=data["strategy_version"], instrument_id=EPIC,
                side=SignalSide(data["side"]), data_state=DataState(data["data_state"]),
                generated_at_utc=datetime.fromisoformat(data["generated_at_utc"]),
                valid_until_utc=datetime.fromisoformat(data["valid_until_utc"]),
                reason_codes=tuple(data["reason_codes"]), provenance=tuple(data["provenance"]),
                features=tuple(map(tuple, data["features"])),
                entry_zone=tuple(map(D, data["entry_zone"])), target=D(data["target"]),
                invalidation=D(data["invalidation"]),
            )
            components = {
                c["name"]: ScoreComponent(
                    ScoreComponentName(c["name"]), D(c["score"]) if c["score"] else None,
                    D(c["weight"]), tuple(c["reason_codes"]), tuple(c["provenance"]), c["veto"],
                ) for c in p["scanner"]["components"]
            }
            baseline = scoring.score(signal, components.values())
            assert baseline.recommendation == p["scanner"]["recommendation"]
            actual[baseline.recommendation.value] += 1
            previous = components["execution_cost"]
            evidence = dict(s.split(":", 1) for s in previous.provenance if ":" in s)
            assert previous.score is None and not previous.veto
            assert evidence["execution_price_scale"] == "verified"
            assert D(evidence["product_point_value"]) == contract.point_value
            assert p["product"]["currency"] == contract.currency
            fee = resolve_cash_cfd_fee(
                None, environment=IGEnvironment.DEMO, account_currency="EUR",
                contract_currency=contract.currency, asset_class=AssetClass.INDICES,
                expiry=contract.expiry, exact_followed_contract=True,
                size=contract.minimum_size, point_value=contract.point_value,
                prices=signal.entry_zone, fx_rate=rate,
            )
            assert fee is not None
            cost = engine._signal_execution_cost(
                signal, product_spread=D(evidence["product_spread"]),
                fee_per_unit_per_side=fee.per_unit_per_side, fee_source=fee.source,
                product_point_value=contract.point_value, fx_rate=rate, price_scale_verified=True,
            )
            components["execution_cost"] = replace(cost, weight=previous.weight)
            result = scoring.score(signal, components.values())
            replayed[result.recommendation.value] += 1
            scores[str(result.ranking_score)] += 1
            if result.recommendation == "candidate":
                minutes.add(signal.generated_at_utc.replace(second=0, microsecond=0))
    return {
        "epic": EPIC, "start_utc": START + "Z", "end_exclusive_utc": END + "Z",
        "scope": "Score seulement. Fiche CFD et change fictifs. Aucun envoi.",
        "journal": actual, "simulation": replayed, "simulated_scores": scores,
        "distinct_candidate_minutes": len(minutes),
    }


if __name__ == "__main__":
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
