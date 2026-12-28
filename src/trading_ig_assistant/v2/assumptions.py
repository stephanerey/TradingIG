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
    source = values.get("capital_source")
    if source:
        source = _document(source)
    elif "capital_source" in values and any(
        key not in known or key in values and number(values[key]) != known[key]
        for key in REFERENCES
    ):
        raise ValueError("Source requise · indiquer les relevés des capitaux confirmés")
    else:
        source = "Capital vérifié par l’utilisateur"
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
            old if old and amount == known.get(key) else _reference(scope, key, now, source)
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


def form_identity(contract):
    """Bind the on-screen quantity to its complete current economic identity."""
    return tuple(_contract_key(contract).items()) + (
        ("instrument_type", contract.instrument_type),
        ("size_step", str(contract.size_step)),
        ("maximum", str(contract.max_size)),
        ("precision", str(contract.decimal_places)),
        ("lot_size", str(contract.lot_size)),
        ("scale", str(contract.scaling_factor)),
    )


def _current_proof(proof, scope, identity, now):
    """A missing source or malformed interval cannot attest an economic input."""
    if (
        not isinstance(proof, dict)
        or proof.get("scope") != scope
        or proof.get("contract") != identity
        or not isinstance(proof.get("source"), str)
        or not proof["source"].strip()
    ):
        return False
    try:
        start = datetime.fromisoformat(proof.get("verified_at"))
        end = datetime.fromisoformat(proof.get("valid_until"))
        return start <= now < end
    except (TypeError, ValueError):
        return False


def documented_step(saved, scope, contract, now):
    """A minimum, decimal precision or previous IG suggestion is never a step."""
    proof = saved.get("evidence", {}).get("size_step", {})
    if (
        saved.get("fixed_minimum") is None
        and _current_proof(proof, scope, _contract_key(contract), now)
        and proof.get("documented") is True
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
        raise ValueError("Indiquez la fiche ou le relevé vérifié, sans lien ni identifiant privé")
    return label


def documented_minimum(saved, scope, contract, now):
    """Only an attestation of this exact singleton can qualify the DEMO contract."""
    proof = saved.get("evidence", {}).get("fixed_minimum", {})
    if (
        contract.size_step is None
        and saved.get("size_step") is None
        and _current_proof(proof, scope, _contract_key(contract), now)
        and proof.get("identity") == dict(form_identity(contract))
        and proof.get("profile_version")
        and type(proof.get("documented")) is bool
        and saved.get("fixed_minimum") is not None
        and number(saved["fixed_minimum"]) == number(contract.minimum_size) > 0
    ):
        return number(saved["fixed_minimum"]), proof
    return None, None


def _fixed_proof(scope, now, contract, inputs, previous, profile_version):
    minimum = number(contract.minimum_size)
    if not (
        profile_version
        and contract.accepts_size(minimum, manual=True)
        and contract.accepts_size(minimum, manual=False)
    ):
        raise ValueError("Minimum fixe incompatible avec le contrat ou le profil")
    if minimum <= 0 or number(inputs.get("minimum_confirmed")) != minimum:
        raise ValueError("Minimum modifié · vérifier de nouveau la fiche exacte")
    source = inputs.get("size_step_source", "")
    hypothetical = inputs.get("hypothetical") is True
    _, prior = documented_minimum(previous, scope, contract, now)
    if (
        prior
        and not source
        and not inputs.get("size_step_until")
        and prior["documented"] == (not hypothetical)
    ):
        # A fresh user confirmation can bind a new risk profile, not extend the document.
        return prior | {"profile_version": profile_version}
    if hypothetical:
        source = "Minimum hypothétique · simulation uniquement"
        until = cutoff(now)
    else:
        source = _document(source)
        until = cutoff(now, through=inputs.get("size_step_until", ""))
    return evidence(source, scope, now, until) | {
        "documented": not hypothetical,
        "contract": _contract_key(contract),
        "identity": dict(form_identity(contract)),
        "profile_version": profile_version,
    }


def prepare_contract(scope, now, contract, actual, inputs, previous, *, profile_version=""):
    day, week = periods(now)
    limit = cutoff(now)
    document = _contract_key(contract)
    proofs = {}
    distances_until = cutoff(now, through=inputs.get("distance_until", ""))
    for key in actual:
        if key in REFERENCES or key == "size_step":
            continue
        through = distances_until if key in ("min_stop", "min_limit") else limit
        proofs[key] = evidence("Hypothèse vérifiée par l’utilisateur", scope, now, through) | {
            "contract": document
        }
    if inputs.get("minimum_only") is True:
        if contract.size_step is not None:
            raise ValueError("Pas publié entre-temps · vérifier la nouvelle fiche")
        if "size_step" in actual or inputs.get("size_step") is not None:
            raise ValueError("Choisissez entre pas de quantité et minimum fixe")
        proofs["fixed_minimum"] = _fixed_proof(
            scope, now, contract, inputs, previous, profile_version
        )
        actual["fixed_minimum"] = number(contract.minimum_size)
    elif contract.size_step is not None:
        actual["size_step"] = number(contract.size_step)
        proofs["size_step"] = evidence("IG · dealSizeIncrement", scope, now, limit) | {
            "contract": document
        }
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
    today = matches(saved, periods(now)[0], contract.expiry)
    identity = _contract_key(contract)
    if saved.get("fixed_minimum") is not None and (
        contract.size_step is not None or saved.get("size_step") is not None
    ):
        # A newly published step or conflicting size rules require a fresh review.
        return {}
    # Read values through their own evidence. A legacy amount can remain in the
    # journal for review without being eligible for a new ticket, even if zero.
    for key, proof in saved.get("evidence", {}).items():
        if key in ("size_step", "fixed_minimum") or saved.get(key) is None:
            continue
        if not today and key not in ("min_stop", "min_limit"):
            continue
        if _current_proof(proof, scope, identity, now):
            data[key] = number(saved[key])
    if today and data:
        data.update({k: saved[k] for k in ("day", "week", "expiry") if k in saved})
    if not contract.size_step:
        step, _ = documented_step(saved, scope, contract, now)
        if step is not None:
            data["size_step"] = step
        else:
            single, proof = documented_minimum(saved, scope, contract, now)
            if proof:
                data["fixed_minimum"] = single
                data["hypothetical"] = proof["documented"] is not True
                data["fixed_profile"] = proof["profile_version"]
    return data


def previous_costs(saved, scope, contract, now):
    """Previous daily provisions for the form only, never for a new ticket."""
    if not saved.get("day") or saved["day"] >= periods(now)[0]:
        return {}
    # Reuse the per-value checks at the end of the original Paris trading day.
    last = datetime.combine(date.fromisoformat(saved["day"]), time.max, PARIS)
    previous = current_contract(saved, scope, contract, last)
    return {
        key: previous[key]
        for key in (
            "commission_open",
            "commission_close",
            "slippage",
            "other",
            "financing",
            "conversion",
        )
        if key in previous
    }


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
        if "fixed_minimum" not in proofs:
            terms.pop("fixed_minimum", None)
        settings[s["contract"]] = dict(
            terms,
            day=s["day"],
            week=s["week"],
            expiry=s.get("expiry", "-"),
            evidence={k: v for k, v in proofs.items() if k not in REFERENCES},
        )
    return settings
