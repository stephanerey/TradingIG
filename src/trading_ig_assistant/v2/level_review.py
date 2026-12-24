"""Avis de niveau purement descriptif, sans prix extrait du texte ni appel réseau."""

from __future__ import annotations

from decimal import Decimal

from .analysis import digest

OPERATIONS = ("NEXT_RESISTANCE", "NEXT_SUPPORT")


def resolve_request(session, code, evidence):
    """Premier obstacle strictement au-delà de la zone ou de la bougie citée.

    Seules les structures déjà calculées et incluses dans ce dossier font foi.
    Une zone non transmise ne peut devenir une preuve d'un plan par cette voie.
    """
    if code not in OPERATIONS:
        return {
            "status": "UNSPECIFIED",
            "reason": "Calcul non codé",
            "review": "Préciser NEXT_RESISTANCE ou NEXT_SUPPORT et citer une zone ou une bougie.",
        }
    unknown = {
        "status": "MISSING_ANCHOR",
        "reason": "Référence unique absente du dossier",
        "review": "Réexaminer avec une zone ou une bougie clôturée du contrat exact.",
    }
    if len(evidence) != 1:
        return unknown
    key = evidence[0]
    above = code == "NEXT_RESISTANCE"
    levels = session["levels"]
    zone = next((z for z in levels if z["id"] == key), None)
    if zone:
        anchor = zone["high" if above else "low"]
    else:
        candle = next(
            (v for group in session["bars"].values() for name, v in group if name == key), None
        )
        if candle is None:
            return unknown
        anchor = candle.split()[1 if above else 2]
    role, edge, sign = ("resistance", "low", 1) if above else ("support", "high", -1)
    first = min(
        (
            z
            for z in levels
            if z["role"] == role and sign * (Decimal(z[edge]) - Decimal(anchor)) > 0
        ),
        key=lambda z: (sign * Decimal(z[edge]), z["id"]),
        default=None,
    )
    name = "Résistance" if above else "Support"
    if first is None:
        return {
            "status": "NO_LEVEL",
            "anchor": anchor,
            "reason": f"Aucune zone de {name.lower()} attestée au-delà de {anchor}",
            "review": "Réexaminer après une nouvelle clôture M5 et une zone confirmée.",
        }
    return {
        "status": "FOUND",
        "anchor": anchor,
        "id": first["id"],
        "price": first[edge],
        "reason": f"{name} à {first[edge]} · {first['id']}",
        "review": "Vérifier cette zone au prochain dossier autorisé.",
    }


def level_reports(result):
    """Une demande par action validée, bornée au même dossier et à la même révision."""
    reports = {}
    for o in result.observations:
        if o.field != "action" or o.value != "REQUEST_LEVEL":
            continue
        row = next(r for r in result.packet["dossier"]["markets"] if r["market"] == o.market)
        h = row["session"]
        calc = next(
            (
                v
                for v in result.observations
                if v.revision == o.revision and v.field == "calculation"
            ),
            None,
        )
        code = calc.value if calc and calc.value in OPERATIONS else None
        refs = list(calc.evidence) if calc else []
        identity = {k: h[k] for k in ("epic", "expiry", "basis")}
        reports[o.market] = {
            **identity,
            "request_id": digest([o.market, identity, code, refs]),
            "operation": code,
            "evidence": refs,
            "as_of": o.as_of.isoformat(),
            "until": min(o.expires_at, calc.expires_at if calc else o.expires_at).isoformat(),
            "result": resolve_request(h, code, refs),
        }
    return reports
