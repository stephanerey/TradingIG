"""Idées M15 publiques, créées avant confirmation, sans données du compte.

Le catalogue local conserve les obstacles hors des zones détaillées du dossier.
Le contrôle financier calcule séparément la limite économique au prix exécutable.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from trading_ig_assistant.services.session_advice import utc

from .analysis import Rejection, digest, plan_blocker

POLICY = "structure-m15:1"
FAMILIES = ("breakout", "retest", "rebound")
DURATION = 120
D = Decimal


def catalogue(session):
    """Réunir les zones détaillées et les obstacles compacts, connus à la date du dossier."""
    cutoff = utc(session["as_of_utc"]) if session.get("as_of_utc") else None
    levels = {
        z["id"]: z
        for z in session["levels"]
        if z.get("observed_utc") and (cutoff is None or utc(z["observed_utc"]) <= cutoff)
    }
    for key, role, lo, hi, observed, minutes in session.get("other_levels", ()):
        if key not in levels and observed and (cutoff is None or utc(observed) <= cutoff):
            levels[key] = dict(
                id=key, role=role, low=lo, high=hi, observed_utc=observed, minutes=minutes
            )
    return levels


def _nearest(levels, threshold, sign, *, protective=False):
    role = "resistance" if sign > 0 else "support"
    edge = "high" if (sign > 0) == protective else "low"
    options = [
        (sign * D(z[edge]), z["id"], D(z[edge]))
        for z in levels.values()
        if z["role"] == role
        and sign * D(z[edge]) > sign * threshold
        # Une mèche M5 ne suffit pas à définir le risque structurel du plan M15.
        and (not protective or z["minutes"] >= 60 or z["id"].startswith(("previous_", "week_")))
    ]
    if options:
        _, key, value = min(options)
        return key, value
    return None


def geometry(h, levels, zone, scenario):
    """Géométrie indépendante des frais, du ratio et de la confirmation courante."""
    if scenario not in FAMILIES or zone["minutes"] != 15:
        return None
    buy = (zone["role"] == "resistance") != (scenario == "rebound")
    sign = 1 if buy else -1
    lo, hi = D(zone["low"]), D(zone["high"])
    trigger, other = (hi, lo) if buy else (lo, hi)
    if lo >= hi:
        return None  # Une simple ligne n'a pas d'épaisseur de retour attestée.
    obstacle = _nearest(levels, trigger, sign)
    thesis = _nearest(levels, other, -sign, protective=True)
    guard = thesis and _nearest(levels, thesis[1], -sign, protective=True)
    if not (obstacle and thesis and guard):
        return None
    # Une demi-largeur de zone après le seuil, sans rechercher un ratio donné.
    entry = trigger + sign * (hi - lo) / 2
    distance = sign * (obstacle[1] - trigger)
    if entry <= 0 or distance <= sign * (entry - trigger):
        return None
    origin = [h["epic"], h["expiry"], h["basis"], zone["id"], scenario]
    return {
        "id": digest([POLICY, *origin]),
        "direction": "BUY" if buy else "SELL",
        "scenario": scenario,
        "zone_id": zone["id"],
        "threshold": str(trigger),
        "confirmation_m5": {
            "breakout": "CLOSE × 2",
            "retest": "CLOSE → ZONE → CLOSE",
            "rebound": "ZONE → CLOSE",
        }[scenario],
        "entry": str(entry),
        "invalidation": str(thesis[1]),
        "stop": str(guard[1]),
        "target": str(obstacle[1]),
        "potential": str(distance),
        "sources": [thesis[0], guard[0], obstacle[0]],
        "horizon_minutes": DURATION,
    }


def propose(h, as_of, families=FAMILIES, priority=()):
    """Une idée par sens et famille au maximum, sans en imposer aucune."""
    if plan_blocker(h, as_of):
        return []
    levels = catalogue(h)
    current = D(h["quote"][h["basis"].lower()])
    close = D(h["bars"]["M5"][-1][1].split()[-1])
    ideas = {}
    zones = sorted(
        levels.values(),
        key=lambda z: (z["id"] in priority, utc(z["observed_utc"]), z["id"]),
        reverse=True,
    )
    for zone in zones:
        if zone["minutes"] != 15:
            continue
        for scenario in families:
            candidate = geometry(h, levels, zone, scenario)
            if not candidate:
                continue
            sign = 1 if candidate["direction"] == "BUY" else -1
            invalid = sign * D(candidate["invalidation"])
            threshold = sign * D(candidate["threshold"])
            if min(sign * current, sign * close) <= invalid:
                continue
            if scenario != "rebound" and max(sign * current, sign * close) > threshold:
                continue
            if scenario == "rebound" and sign * current < threshold:
                continue
            if sign * current >= sign * D(candidate["target"]):
                continue
            ideas.setdefault((scenario, sign), candidate)
    return list(ideas.values())


def unpack(h, selected, observations, as_of):
    """Recalculer la géométrie locale. Aucun prix fourni par le modèle."""
    if blocker := plan_blocker(h, as_of):
        raise Rejection(blocker)
    levels = catalogue(h)
    found = [i for i in h["ideas"] if i["id"] == selected["idea_id"]]
    if len(found) != 1 or h.get("policy") != POLICY:
        raise Rejection("identifiant de scénario absent ou ambigu")
    idea = found[0]
    scenario = idea["scenario"]
    zone = levels[idea["zone_id"]]
    if geometry(h, levels, zone, scenario) != idea:
        raise Rejection("dérivation du scénario incohérente")
    required = ("action", "bias", "trend", "counter")
    if any(field not in observations for field in required):
        raise Rejection("thèse, contre-hypothèse, biais ou action manquant")
    buy = idea["direction"] == "BUY"
    if observations["bias"].value == ("SHORT" if buy else "LONG"):
        raise Rejection("biais contraire au scénario")
    op, inverse = (">", "<") if buy else ("<", ">")

    def step(kind, operator, value, count=1, upper=None):
        return dict(
            kind=kind,
            side=h["basis"],
            operator=operator,
            threshold=value,
            upper=upper,
            count=count,
            timeframe="TICK" if kind == "ZONE" else "M5",
            event_id=None,
            group=0,
        )

    close = step("CLOSE", op, idea["threshold"])
    zone_step = step("ZONE", "BETWEEN", zone["low"], upper=zone["high"])
    conditions = {
        "breakout": [dict(close, count=2)],
        "retest": [close, zone_step, close],
        "rebound": [zone_step, close],
    }
    thesis = as_of + timedelta(minutes=idea["horizon_minutes"])
    until = min(thesis, *(observations[field].expires_at for field in required))
    evidence = list(dict.fromkeys([*selected["evidence"], zone["id"], *idea["sources"]]))
    return dict(
        direction=idea["direction"],
        entry=idea["entry"],
        stop=idea["stop"],
        target=idea["target"],
        zone_id=zone["id"],
        steps=conditions[scenario],
        invalidation=step("CLOSE", inverse, idea["invalidation"]),
        valid_from=as_of.isoformat(),
        expires_at=until.isoformat(),
        advice_until=until.isoformat(),
        thesis_until=thesis.isoformat(),
        review_at=min(as_of + timedelta(minutes=30), until).isoformat(),
        horizon_minutes=idea["horizon_minutes"],
        reconfirm=True,
        rationale=selected["rationale"],
        scenario=scenario,
        evidence=evidence,
    )


def unchanged(plan, row, as_of):
    """KEEP ne doit ni remettre à zéro une M5 arrivée entre-temps, ni proroger un avis."""
    h = row["session"]
    if plan_blocker(h, as_of) or (h["epic"], h["expiry"], h["basis"]) != (
        plan.epic,
        plan.expiry,
        plan.invalidation.side,
    ):
        return False
    levels = catalogue(h)
    zone = levels.get(plan.zone_id)
    if not zone or plan.scenario not in row["previous"].get("families", FAMILIES):
        return False
    candidate = geometry(h, levels, zone, plan.scenario)
    if not candidate or plan.scenario_id != candidate["id"]:
        return False
    return (
        plan.direction == candidate["direction"]
        and plan.entry == D(candidate["entry"])
        and plan.stop == D(candidate["stop"])
        and plan.target == D(candidate["target"])
        and plan.invalidation.threshold == D(candidate["invalidation"])
        and plan.steps[-1].threshold == D(candidate["threshold"])
        and all(key in plan.evidence for key in candidate["sources"])
        and all(
            step.kind != "ZONE"
            or (step.threshold == D(zone["low"]) and step.upper == D(zone["high"]))
            for step in plan.steps
        )
    )
