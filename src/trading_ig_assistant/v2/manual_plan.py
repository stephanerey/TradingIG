"""Saisie locale, sans autorisation automatique, d'une surveillance conditionnelle."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from .analysis import Condition, Plan
from .ledger import digest


def prepare(market, epic, expiry, now, values):
    if not market or not epic or not expiry:
        raise ValueError("Identité du contrat à établir")
    side = values["side"]
    sign = 1 if side == "BUY" else -1
    entry, stop, target, threshold, invalid = (
        Decimal(values[k]) for k in ("entry", "stop", "target", "threshold", "invalid")
    )
    count, horizon = values["count"], values["minutes"]
    scenario = values["scenario"]
    if (
        side not in {"BUY", "SELL"}
        or scenario not in ("breakout", "retest", "touch")
        or not 1 <= count <= 12
        or not 30 <= horizon <= 240
        or any(not v.is_finite() or v <= 0 for v in (entry, stop, target, threshold, invalid))
        or not sign * stop < sign * entry < sign * target
        or sign * (threshold - invalid) <= 0
    ):
        raise ValueError("Revoir le sens, le seuil, les protections ou la durée")
    operator = ">" if sign > 0 else "<"
    close = Condition("CLOSE", "BID", operator, threshold, count)
    steps = (close,)
    if scenario == "touch":
        steps = (Condition("TOUCH", "BID", operator, threshold, timeframe="TICK"),)
    elif scenario == "retest":
        width = Decimal(values["width"])
        if not width.is_finite() or width <= 0 or width >= threshold:
            raise ValueError("Largeur du retest invalide")
        steps = (
            close,
            Condition(
                "ZONE",
                "BID",
                "BETWEEN",
                threshold - width,
                upper=threshold + width,
                timeframe="TICK",
            ),
            close,
        )
    if sum(c.count * 5 for c in steps if c.kind == "CLOSE") >= horizon:
        raise ValueError("Fenêtre trop courte pour les confirmations")
    until = now + timedelta(minutes=horizon)
    identity = digest(f"manuel|{market}|{side}|{threshold.normalize()}|{now.date()}")
    return Plan(
        identity,
        uuid4().hex,
        market,
        epic,
        side,
        entry,
        stop,
        target,
        steps,
        Condition("CLOSE", "BID", "<" if sign > 0 else ">", invalid),
        now,
        until,
        until,
        until,
        min(now + timedelta(minutes=30), until),
        horizon,
        True,
        "Saisie locale · confirmation manuelle obligatoire hors simulation",
        scenario,
        ("Saisie utilisateur",),
        "local",
        now,
        expiry,
    )
