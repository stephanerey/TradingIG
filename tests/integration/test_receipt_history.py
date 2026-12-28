"""Relecture locale des seules projections nécessaires au 23 décembre, sans accès IG."""

from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path

from trading_ig_assistant.v2.benchmark import Experiment, _terms
from trading_ig_assistant.v2.health import HealthJournal, Scope
from trading_ig_assistant.v2.level_review import resolve_request

SOURCE = Path(__file__).parents[1] / "fixtures" / "v2_receipt_anonymous.json"
EPIC = "IX.D.NASDAQ.IEN.IP"
date = datetime.fromisoformat


def proof(name, values):
    if folder := os.getenv("TRADINGIG_RECETTE_PROOF"):
        (Path(folder) / name).write_text(
            json.dumps(values, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
        )


def test_triggers_as_recorded_not_hypothetical_executions():
    """Rejoue détection et dimensionnement à partir des entrées horodatées du témoin."""
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    results = []
    paired = [d for d in data["decisions"] if d["stage"] == "missing"]
    catalogue = [r for r in data["catalogue"] if r["fields"]["instrument"]["epic"] == EPIC]
    assert len(catalogue) == 2
    assert {c["source"] for c in catalogue} == {"batch_v2", "detail_v3"}
    for cat in catalogue:
        rules = cat["fields"]["dealingRules"]
        assert rules["minDealSize"]["value"] == 0.2
        assert "dealSizeIncrement" not in rules
    # Une cotation reçue à l'instant de détection ne peut jamais servir à l'exécution.
    journal = HealthJournal()
    try:
        witness = Experiment(
            journal, Scope("DEMO", "fixture", "OBSERVE"), D(data["virtual_capital"])
        )
        for bar in sorted(data["bars"] + data["quotes"], key=lambda x: date(x["at"])):
            if "terms" in bar:
                witness.quote(
                    "US_TECH_100",
                    EPIC,
                    date(bar["at"]),
                    D(bar["bid"]),
                    D(bar["ask"]),
                    _terms(bar["terms"]),
                    tradable=bar["tradable"],
                    capacity=bar["capacity"],
                )
                continue
            at, closed = date(bar["at"]), date(bar["closed"])
            before = len(witness.tech.used)
            witness.bar(
                "US_TECH_100",
                EPIC,
                bar["resolution"],
                closed,
                at,
                D(bar["high"]),
                D(bar["low"]),
                D(bar["close"]),
            )
            if len(witness.tech.used) == before:
                continue
            c = witness.tech.pending[EPIC]
            zones = [b for b in witness.bars[EPIC, "M15"] if b[0] < closed][-4:]
            assert len(zones) == 4 and c.side == "BUY"
            high = max(b[1] for b in zones)
            assert c.stop == min(b[2] for b in zones) and high < D(bar["close"])
            advice = max((x for x in data["advice"] if date(x["at"]) <= at), key=lambda x: x["at"])
            known = max(
                (x for x in data["reviews"] if date(x["finish"]) <= at), key=lambda x: x["finish"]
            )
            decision = paired[len(results)]
            assert date(known["finish"]) <= date(advice["at"]) <= at <= date(decision["at"])
            assert "size_step" in decision["reasons"][0] and decision["size"] == "0"
            results.append(
                {
                    "trigger_utc": bar["at"],
                    "m5_close_utc": bar["closed"],
                    "close_bid": bar["close"],
                    "m15_ends_utc": [b[0].isoformat() for b in zones],
                    "resistance": high,
                    "stop_technique": c.stop,
                    "cible_technique": c.target,
                    "fin_synthese_utc": known["finish"],
                    "acceptation_utc": advice["at"],
                    "expiration_utc_exclue": advice["expires"],
                    "age_secondes": (at - date(advice["at"])).total_seconds(),
                    "avis": "WAIT" if at < date(advice["expires"]) else "WAIT expiré",
                    "calcul_original_utc": decision["at"],
                    "rejet_original": decision["reasons"],
                    "taille_executable": None,
                    "gain_net": None,
                    "perte_nette": None,
                    "ratio": None,
                    "issue": "indéterminée",
                }
            )
        missing = [
            e
            for e in journal.events(witness.tech.scope, kinds=("decision",))
            if e.data["stage"] == "missing"
        ]
        assert len(missing) == len(results) == 3 and not witness.tech.holding
        for rejected, result in zip(missing, results, strict=True):
            assert rejected.at == date(result["calcul_original_utc"]) > date(result["trigger_utc"])
            # Le premier blocage historique est préservé. Le nouveau moteur
            # énumère en plus toutes les autres inconnues du même instant.
            original, = result["rejet_original"]
            reason, = rejected.data["reasons"]
            assert reason.startswith(original + " · ")
            assert D(rejected.data["ticket"]["size"]) == 0
            quote = next(q for q in data["quotes"] if date(q["at"]) == rejected.at)
            terms = quote["terms"]
            result.update(
                bid=quote["bid"],
                ask=quote["ask"],
                spread=D(quote["ask"]) - D(quote["bid"]),
                fx=terms["fx"],
                minimum=terms["min_size"],
                pas=terms["size_step"],
                valeur_point=terms["point_value"],
                pas_prix=terms["price_step"],
                autres_absences=[
                    k
                    for k in (
                        "commission_open",
                        "commission_close",
                        "financing",
                        "conversion",
                        "slippage",
                        "other",
                        "margin_per_unit",
                        "min_stop",
                        "min_limit",
                    )
                    if terms[k] is None
                ],
            )
            assert set(reason.removeprefix(original + " · ").split(" · ")) == set(
                result["autres_absences"]
            )
        assert not journal.events(witness.tech.scope, kinds=("reservation",))
    finally:
        journal.close()
    assert [r["trigger_utc"] for r in results] == [
        d["at"] for d in data["decisions"] if d["stage"] == "triggered"
    ]
    assert [r["avis"] for r in results] == ["WAIT expiré", "WAIT", "WAIT expiré"]
    assert len({r["resistance"] for r in results}) == 3
    proof("nasdaq.json", results)


def test_dossiers_at_the_time_of_the_request():
    rows = json.loads(SOURCE.read_text(encoding="utf-8"))["reviews"]
    assert len(rows) == 8
    errors = Counter()
    for row in rows:
        errors.update(e.split(" · ")[-1] for e in row["validations"])
        assert len(row["markets"]) == 4
        for m in row["markets"]:
            assert m["empty_plan"]
            if m["market"] == "US_CRUDE":
                assert not any(m["sent"].values()) and not m["has_session_quote"]
                assert m["has_contract_prices"] and m["action"]["evidence"] == [m["epic"]]
                assert "US_CRUDE · action · source inconnue" in row["validations"]
            else:
                assert m["sent"]["H4"] > 0 and m["sent"]["H1"] > 0
                assert (m["sent"]["M5"], m["sent"]["M15"]) == (36, 48)
    assert sum(errors.values()) == 116
    proof("erreurs.json", errors)
    anchors = ("week_high:H1@20261222T0800Z",)
    result = []
    for row in rows[3:5]:
        f = next(m for m in row["markets"] if m["market"] == "FRANCE_40")
        assert all(date(x["observed_utc"]) <= date(row["dossier"]) for x in f["levels"])
        # L'opérateur est choisi pour ce rejeu explicatif, jamais extrait du texte libre.
        replay = resolve_request(f, "NEXT_RESISTANCE", anchors)
        result.append(
            dict(
                at=row["dossier"],
                response=row["finish"],
                action=f["action"],
                quote=f["quote"],
                previous=f["previous_fields"],
                reconstitution_locale=replay,
                bars=f["last_candles"],
            )
        )
    assert result[0]["action"]["value"] == "REQUEST_LEVEL"
    assert result[0]["reconstitution_locale"]["status"] == "NO_LEVEL"
    assert result[1]["action"]["value"] == "WAIT"
    assert result[1]["reconstitution_locale"]["price"] == "8330.3"
    assert D(result[1]["quote"]["ask"]) > D("8330.3")
    proof("france40.json", result)
