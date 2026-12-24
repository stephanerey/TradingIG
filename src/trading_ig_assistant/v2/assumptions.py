"""Attestations de séance. Portée compte, contrat exact et provisions journalières.

Ce module ne remplit jamais une valeur manquante par un défaut. Le journal de
capital a priorité pour les transferts rapprochés et la progression du sommet.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from .capital import PARIS, number, periods, timestamp
from .funding import REFERENCES, matches


def cutoff(now, *, weekly=False, through=""):
    """Borne exclusive, y compris les journées de 23 h ou 25 h."""
    day = now.astimezone(PARIS).date()
    if through:
        try:
            last = date.fromisoformat(through)
            if last < day or last.isoformat() != through or last == date.max:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("Dernier jour de validité du pas incorrect · AAAA-MM-JJ") from None
    else:
        last = day + timedelta(days=6 - day.weekday()) if weekly else day
    return timestamp(datetime.combine(last + timedelta(days=1), time.min, PARIS))


def evidence(source, scope, now, valid_until):
    return dict(source=source, scope=scope, verified_at=timestamp(now), valid_until=valid_until)


def _reference(scope, name, now, source):
    end = None if name == "peak" else cutoff(now, weekly=name == "week_start")
    return evidence(source, scope, now, end)


def current_references(saved, now):
    """Expire day/week independently. A historical high has no midnight expiry."""
    day, week = periods(now)
    return {
        name: number(saved[name])
        for name in REFERENCES
        if saved.get(name) is not None
        and (name != "day_start" or saved.get("day") == day)
        and (name != "week_start" or saved.get("week") == week)
    }


def confirmed_references(scope, now, values, previous):
    """Do not overwrite a prior same-period anchor or lower a confirmed peak."""
    known = current_references(previous, now)
    data = {}
    proofs = {}
    for key in REFERENCES:
        amount = values.get(key, known.get(key))
        if amount is None or number(amount) <= 0:
            raise ValueError("Référence de capital à vérifier · " + key)
        amount = number(amount)
        if key in known and (amount < known[key] if key == "peak" else amount != known[key]):
            raise ValueError("Référence existante · rapprocher les flux avant modification")
        data[key] = amount
        old = previous.get("evidence", {}).get(key)
        proofs[key] = (
            old
            if old and amount == known.get(key)
            else _reference(scope, key, now, "Capital vérifié par l’utilisateur")
        )
    if data["peak"] < max(data["day_start"], data["week_start"]):
        raise ValueError("Plus haut inférieur aux références de capital")
    day, week = periods(now)
    return dict(data, evidence=proofs, day=day, week=week)


def refresh_references(settings, risk, account, now):
    """Project the already persisted account state after valuation, flow or restart."""
    previous = settings.get("", {})
    values = current_references(previous, now)
    proofs = {k: v for k, v in previous.get("evidence", {}).items() if k in values}
    with risk._lock:
        state = risk._state(account.scope)
    if (
        state.get("stamp")
        and state["stamp"] <= timestamp(now)
        and state.get("currency") == account.currency
    ):
        for key, amount in current_references(state, now).items():
            if values.get(key) != amount or key not in proofs:
                proofs[key] = _reference(
                    account.scope,
                    key,
                    datetime.fromisoformat(state["stamp"]),
                    "Journal de capital · valorisations et flux rapprochés",
                )
                values[key] = amount
    if values:
        day, week = periods(now)
        settings[""] = dict(values, evidence=proofs, day=day, week=week)
    else:
        settings.pop("", None)


def catalogue_facts(row, scope, generation):
    """Details receipt, never quote receipt. No new expiry duration is inferred."""
    c = row.cfd_terms
    received = getattr(row, "cfd_verified_at_utc", None)
    if not received or not c or row.metadata_source != "ig-rest-market-details":
        return {}
    values = {
        "point_value": c.point_value,
        "unit": c.unit,
        "minimum_size": c.minimum_size,
        "maximum_size": c.max_size,
        "size_step": c.size_step,
        "currency": c.currency,
        "distance": row.cfd_min_distance,
        "margin_percent": row.cfd_margin_percent,
        "price_precision": c.decimal_places,
    }
    return {
        "source": row.metadata_source,
        "scope": scope,
        "epic": c.epic,
        "expiry": c.expiry,
        "generation": generation,
        "verified_at": timestamp(received),
        "validity": "Échéance exacte, jusqu’à actualisation ou fin de connexion",
        "values": values,
    }


def _contract_key(contract):
    return dict(
        epic=contract.epic,
        expiry=contract.expiry,
        currency=contract.currency,
        unit=contract.unit,
        point_value=str(contract.point_value),
        contract_size=str(contract.contract_size),
        minimum_size=str(contract.minimum_size),
    )


def documented_step(saved, scope, contract, now):
    """A minimum, decimal precision or previous IG suggestion is never a step."""
    proof = saved.get("evidence", {}).get("size_step", {})
    if (
        proof.get("documented") is True
        and proof.get("scope") == scope
        and proof.get("contract") == _contract_key(contract)
        and proof.get("source")
        and proof.get("verified_at", "") <= timestamp(now) < proof.get("valid_until", "")
        and saved.get("size_step") is not None
        and number(saved["size_step"]) > 0
    ):
        return number(saved["size_step"]), proof
    return None, None


def _document(value):
    """A short public document reference only. Do not retain tokens or URLs."""
    label = " ".join(str(value or "").split())
    if (
        not re.fullmatch(r"[\w .,/()°'’–#-]{5,120}", label)
        or not any(c.isalpha() for c in label)
        or re.search(r"(?i)(?:api.?key|password|token|secret|bearer|sk-|[\w-]{25,})", label)
    ):
        raise ValueError("Indiquez la référence de la fiche du pas, sans lien ni identifiant privé")
    return label


def prepare_contract(scope, now, contract, actual, inputs, previous):
    day, week = periods(now)
    limit = cutoff(now)
    document = _contract_key(contract)
    proofs = {}
    for key in actual:
        if key in REFERENCES or key == "size_step":
            continue
        proofs[key] = evidence("Hypothèse vérifiée par l’utilisateur", scope, now, limit) | {
            "contract": document
        }
    if contract.size_step is not None:
        actual["size_step"] = number(contract.size_step)
        step = evidence("IG · dealSizeIncrement", scope, now, limit) | {"contract": document}
    else:
        saved, proof = documented_step(previous, scope, contract, now)
        if proof and actual.get("size_step", saved) == saved and not inputs.get("size_step_source"):
            actual["size_step"] = saved
            step = proof
        else:
            if "size_step" not in actual:
                raise ValueError("Taille incalculable · pas de quantité à documenter")
            source = _document(inputs.get("size_step_source"))
            until = cutoff(now, through=inputs.get("size_step_until", ""))
            step = evidence(source, scope, now, until) | {"contract": document, "documented": True}
    proofs["size_step"] = step
    return dict(
        {k: v for k, v in actual.items() if k not in REFERENCES},
        day=day,
        week=week,
        expiry=contract.expiry,
        evidence=proofs,
    )


def protection_settings(saved, position, expiry, now):
    """Existing protection can outlive entry assumptions. Never rebalance a size."""
    if matches(saved, periods(now)[0], expiry):
        return saved
    opened = position.get("opened")
    if not opened or not matches(saved, periods(datetime.fromisoformat(opened))[0], expiry):
        return {}
    return {k: saved[k] for k in ("breakeven", "trail") if k in saved}


def current_contract(saved, scope, contract, now):
    """Use only the current day's economic terms and independently attested increment."""
    data = {}
    if matches(saved, periods(now)[0], contract.expiry):
        data = {k: v for k, v in saved.items() if k not in ("evidence", "size_step")}
        for key, proof in saved.get("evidence", {}).items():
            if key == "size_step":
                continue
            if (
                proof.get("scope") != scope
                or proof.get("contract") != _contract_key(contract)
                or not proof["verified_at"] <= timestamp(now) < proof["valid_until"]
            ):
                return {}
    if not contract.size_step:
        step, _ = documented_step(saved, scope, contract, now)
        if step is not None:
            data["size_step"] = step
    return data


def restore(log, account, now):
    """Read old V2 entries without promoting an undocumented increment."""
    settings = {}
    scope = account.scope
    for row in log.rows(scope, ["hypothèses", "références"]):
        if row["stamp"] > timestamp(now):
            continue
        s = row["payload"]
        verified = datetime.fromisoformat(row["stamp"])
        proofs = s.get("evidence", {})
        data = {k: number(v) for k, v in s["values"].items()}
        if "" not in settings:
            refs = current_references(dict(data, day=s["day"], week=s["week"]), now)
            if refs:
                origin = {
                    k: proofs.get(k) or _reference(scope, k, verified, "Référence V2 confirmée")
                    for k in refs
                }
                settings[""] = dict(refs, evidence=origin, day=s["day"], week=s["week"])
        if row["stage"] != "hypothèses" or s["contract"] in settings:
            continue
        terms = {k: v for k, v in data.items() if k not in REFERENCES}
        if "size_step" not in proofs:
            terms.pop("size_step", None)
        settings[s["contract"]] = dict(
            terms,
            day=s["day"],
            week=s["week"],
            expiry=s.get("expiry", "-"),
            evidence={k: v for k, v in proofs.items() if k not in REFERENCES},
        )
    return settings
