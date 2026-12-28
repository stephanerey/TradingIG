"""Fictions de recette. Aucun accès aux réglages, aux comptes ni au réseau."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.services.session_advice import SessionInput
from trading_ig_assistant.services.session_history import Bar, build_history
from trading_ig_assistant.v2.analysis_packet import VERSION, make_payload

FRANCE = "FRANCE_40"
NOW = datetime(2026, 12, 22, 9, tzinfo=UTC)
EPIC = "IX.D.FRANCE40.TEST.IP"


def inputs_for_case(*, sell=False, epic=EPIC, market=FRANCE, now=NOW):
    def bar(t, frame, o, h, low, c):
        values = (16638 - o, 16638 - low, 16638 - h, 16638 - c) if sell else (o, h, low, c)
        return Bar(t, t + timedelta(minutes=frame), frame, *map(Decimal, values), run="PRIVE")

    bars = [bar(now - timedelta(hours=i), 60, 8305, 8310, 8301, 8306) for i in range(130, 0, -1)]
    bars[0] = bar(bars[0].start, 60, 8380, 8380, 8290, 8298)
    bars[1] = bar(bars[1].start, 60, 8298, 8315, 8298, 8310)
    # La borne d'entrée est un prix observé, sans nouvelle résistance.
    bars[2] = bar(bars[2].start, 60, 8320, 8380, 8298, 8380)
    bars[-1] = bar(bars[-1].start, 60, 8304, 8315, 8302, 8305)
    bars.extend(
        bar(now - timedelta(minutes=i), 1, 8304, 8307, 8302, 8305) for i in range(120, 0, -1)
    )
    bars[-25] = bar(bars[-25].start, 1, 8304, 8315, 8302, 8305)
    history = build_history(epic, "-", bars, now)
    data = SessionInput(
        history, Decimal(8328 if sell else 8310), Decimal("8329.5" if sell else "8311.5"), now, now
    )
    row = {
        "market": market,
        "reference_epic": epic,
        "events": [],
        "contracts": [{"contract_id": epic, "type": "cfd", "expiry": "-"}],
    }
    return {"as_of_utc": now.isoformat(), "markets": [row], "sources": []}, {market: data}


def answer_for(packet, *, sell=False):
    dossier = packet["dossier"]
    now = datetime.fromisoformat(dossier["as_of_utc"])

    def at(minutes):
        return (now + timedelta(minutes=minutes)).isoformat()

    def condition(value, operator, count):
        return {
            "kind": "CLOSE",
            "side": "BID",
            "operator": operator,
            "threshold": str(value),
            "count": count,
            "upper": None,
            "timeframe": "M5",
            "event_id": None,
            "group": 0,
        }

    def row(item):
        h = item["session"]
        levels = h["levels"]
        level = next(
            z
            for z in levels
            if z["minutes"] == 15
            and z["kind"] == ("lower_rejection" if sell else "upper_rejection")
            and ("8315" in (z["high"], z["low"]) or "8323" in (z["high"], z["low"]))
        )
        bars = h["bars"]
        refs = [
            bars["H1"][0][0],
            bars["H1"][2][0],
            level["id"],
            level["origin"][0],
            bars["M5"][-1][0],
            bars["H4"][-1][0],
        ]
        idea = {
            "direction": "SELL" if sell else "BUY",
            "entry": "8318" if sell else "8320",
            "stop": "8348" if sell else "8290",
            "target": "8258" if sell else "8380",
            "invalidation": condition(8340 if sell else 8298, ">" if sell else "<", 1),
            "steps": [condition(8323 if sell else 8315, "<" if sell else ">", 2)],
            "valid_from": at(0),
            "expires_at": at(255),
            "thesis_until": at(300),
            "advice_until": at(255),
            "review_at": at(30),
            "horizon_minutes": 120,
            "reconfirm": True,
            "scenario": "breakout",
            "zone_id": level["id"],
            "evidence": refs,
            "rationale": "Mèche M15 et extrême H1. Attendre deux clôtures strictes.",
        }
        observations = [
            {
                "field": field,
                "value": value,
                "reason": "Rejet M15 à confirmer par clôtures M5.",
                "evidence": refs[-3:],
                "expires_at": at(255),
            }
            for field, value in (
                ("bias", "NEUTRAL"),
                ("action", "WATCH"),
                ("trend", "H4 et H1 en consolidation"),
                ("counter", "Un faux départ invaliderait la cassure."),
            )
        ]
        return {
            "market": item["market"],
            "epic": h["epic"],
            "expiry": h["expiry"],
            "observations": observations,
            "contracts": [],
            "plan": idea,
        }

    return {
        "version": packet["prompt_version"],
        "dossier_id": packet["dossier_id"],
        "horizon": "INTRADAY",
        "global": None,
        "priority_market": dossier["markets"][0]["market"],
        "summary": "Cas fictif · cassure conditionnelle.",
        "markets": [row(m) for m in dossier["markets"]],
    }


def selection_for(packet, *, sell=False, scenario="breakout"):
    """Réponse synthétique fermée. Le modèle ne fournit aucun prix."""
    assert packet["prompt_version"] == VERSION
    dossier = packet["dossier"]
    at = datetime.fromisoformat(dossier["as_of_utc"])
    until = (at + timedelta(minutes=120)).isoformat()

    def row(item):
        h = item["session"]
        direction = "SELL" if sell else "BUY"
        idea = next(
            i for i in h["ideas"] if i["direction"] == direction and i["scenario"] == scenario
        )
        refs = [h["bars"][k][-1][0] for k in ("H4", "H1", "M15")]
        points = [
            dict(
                field=k,
                value=value,
                reason="Contrôle sur cours synthétiques.",
                evidence=refs,
                expires_at=until,
            )
            for k, value in (
                ("bias", "NEUTRAL"),
                ("action", "WATCH"),
                ("trend", "Structure H1 et H4 fictive"),
                ("counter", "Le retour dans la zone pourrait invalider la cassure."),
            )
        ]
        return dict(
            market=item["market"],
            epic=h["epic"],
            expiry=h["expiry"],
            observations=points,
            contracts=[],
            manage=None,
            plan=dict(idea_id=idea["id"], rationale="Scénario fictif", evidence=refs.copy()),
        )

    return {
        "version": VERSION,
        "dossier_id": packet["dossier_id"],
        "horizon": "INTRADAY",
        "global": None,
        "summary": "Exercice synthétique",
        "priority_market": None,
        "markets": [row(item) for item in dossier["markets"]],
    }


def envelope(answer):
    return {
        "status": "completed",
        "output": [
            {
                "type": "message",
                "content": [
                    {"type": "output_text", "text": json.dumps(answer, ensure_ascii=False)},
                ],
            }
        ],
    }


def france_case(*, sell=False, epic=EPIC):
    dossier, inputs = inputs_for_case(sell=sell, epic=epic)
    payload = make_payload(
        {"model": "fixture", "store": False}, dossier, inputs, {}, None, NOW, selection_only=False
    )
    packet = json.loads(payload["input"])
    return packet, envelope(answer_for(packet, sell=sell)), NOW
