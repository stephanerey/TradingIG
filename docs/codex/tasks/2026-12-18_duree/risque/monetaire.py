"""Faisabilité monétaire hors ligne. Archives en lecture seule, sans accès à un courtier."""
from __future__ import annotations

import csv
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import ROUND_FLOOR
from decimal import Decimal as D
from io import StringIO
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from scripts.replay_analysis_cases import archive, check  # noqa: E402
from trading_ig_assistant.app.config import default_paper_database_path  # noqa: E402
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS  # noqa: E402
from trading_ig_assistant.services.cfd_fx import CfdFxRate  # noqa: E402

FR, GOLD, OIL = "IX.D.CAC.IMF.IP", "CS.D.CFEGOLD.CEF.IP", "EN.D.CL.FWE3.IP"
START, END = "2026-12-08T00:00:00", "2026-12-18T14:57:00"
ZERO, ONE = D(0), D(1)
BUDGETS = (D(5), D(10), D(30))
EUR = CfdFxRate("EUR", "EUR", ONE, ONE, ZERO)
INCOMPATIBLE = "quantité minimale incompatible"
dt = datetime.fromisoformat


@dataclass(frozen=True)
class Terms:
    minimum: D
    step: D
    point: D
    rate: CfdFxRate
    fee_side: D
    slip: D
    maximum: D | None = None

    def unit_loss(self, distance):
        # Cours déjà exécutables. Aucune seconde déduction du spread.
        return self.rate.loss((distance + self.slip) * self.point + 2 * self.fee_side)

    def quantity(self, budget, distance):
        check(min(self.minimum, self.step, self.point, distance) > 0
              and min(budget, self.fee_side, self.slip) >= 0, "Paramètres de risque")
        unit = self.unit_loss(distance)
        limit = budget / unit
        if self.maximum is not None:
            limit = min(limit, self.maximum)
        if limit < self.minimum:
            return ZERO
        ticks = ((limit - self.minimum) / self.step).to_integral_value(rounding=ROUND_FLOOR)
        qty = self.minimum + ticks * self.step
        check(qty * unit <= budget, "Dépassement du budget")
        return qty

    def outcome(self, qty, movement, exit_rate):
        check(self.rate.contract_currency == exit_rate.contract_currency
              and self.rate.account_currency == exit_rate.account_currency, "Devise")
        net = qty * ((movement - self.slip) * self.point - 2 * self.fee_side)
        return exit_rate.gain(net) if net >= 0 else -exit_rate.loss(-net)


@dataclass(frozen=True)
class Book:
    """Instantané synthétique. Le disponible de marge tient déjà compte des réservations."""

    day_equity: D
    realized: D
    latent: D
    free_margin: D
    positions_and_pending: int
    max_positions: int
    same_underlying: int
    group_reserved: D
    group_cap: D
    margin_factor: D


def admit(book, terms, budget, distance, level):
    if book is None:
        return "portefeuille inconnu", ZERO
    net = book.realized + book.latent
    if net <= -D("0.03") * book.day_equity:
        return "perte journalière", ZERO
    if book.positions_and_pending >= book.max_positions:
        return "plafond de positions", ZERO
    if book.same_underlying:
        return "sous-jacent occupé", ZERO
    ceiling = D("0.01") * min(book.day_equity, book.day_equity + net, book.free_margin)
    # Le budget reste fixe. Une limite plus basse interdit ce scénario, sans le redimensionner.
    qty = terms.quantity(budget, distance)
    if not qty:
        return INCOMPATIBLE, ZERO
    reserved = terms.unit_loss(distance) * qty
    if reserved > ceiling:
        return "plafond par opération", ZERO
    if book.group_reserved + reserved > book.group_cap:
        return "exposition commune", ZERO
    if terms.rate.notional(qty * level * terms.point) * book.margin_factor > book.free_margin:
        return "marge insuffisante", ZERO
    return "admis fictivement", qty


def fixtures():
    terms = Terms(D("0.5"), D("0.25"), ONE, EUR, D("0.25"), ONE)
    base = Book(D(10000), ZERO, ZERO, D(5000), 0, 3, 0, ZERO, D(50), D("0.05"))
    cases = (
        ("arrondi", base, 10, "admis fictivement", "1.5"),
        ("minimum", base, 2, INCOMPATIBLE, "0"),
        ("plafond", base, 60, "plafond par opération", "0"),
        ("perte latente", replace(base, realized=D(-200), latent=D(-100)), 10,
         "perte journalière", "0"),
        ("ordre en attente inclus", replace(base, positions_and_pending=3), 10,
         "plafond de positions", "0"),
        ("double", replace(base, same_underlying=1), 10, "sous-jacent occupé", "0"),
        ("groupe", replace(base, group_reserved=D(42)), 10, "exposition commune", "0"),
        ("marge", replace(base, margin_factor=D("0.5")), 10, "marge insuffisante", "0"),
        ("absent", None, 10, "portefeuille inconnu", "0"),
    )
    for name, book, budget, expected, size in cases:
        state, qty = admit(book, terms, D(budget), D(5), D(8000))
        check((state, qty) == (expected, D(size)), name)
        yield dict(test=name, budget_eur=budget, qty=qty, result=state)
    fx = CfdFxRate("EUR", "USD", D("1.05"), D("1.06"), D("0.008"))
    dollar = replace(terms, point=D(2), rate=fx)
    qty = dollar.quantity(D(10), D(5))
    check(qty == D("0.75") and dollar.unit_loss(D(5)) * qty == D(9), "Change perte")
    gain = dollar.outcome(qty, D(10), fx)
    check(abs(gain - D("12.283018867924528")) < D("1e-14"), "Change gain")
    yield dict(test="change USD", budget_eur=10, qty=qty, result="perte 9,00 / gain 12,28 EUR")
    check(terms.outcome(D("1.5"), D("-7"), EUR) == D("-12.75"), "Saut défavorable")
    yield dict(test="saut de stop", budget_eur=10, qty=D("1.5"), result="perte 12,75 EUR")


def evidence(db):
    """Les champs financiers sont lus à la date de réception, jamais à celle de la sortie."""
    history = defaultdict(list)
    scopes = defaultdict(set)
    for stamp, ep, kind, owner, raw in db.execute(
        "SELECT timestamp_utc,instrument_id,event_type,account_ref,payload_json "
        "FROM journal_events WHERE timestamp_utc>=? AND timestamp_utc<? "
        "AND instrument_id IN (?,?,?) AND (event_type='ig.demo.cfd_catalogue.v1' "
        "OR (event_type='technical_analysis_evaluated' AND json_type(payload_json, "
        "'$.input_audit')='object')) ORDER BY timestamp_utc,sequence",
        (START, END, FR, GOLD, OIL),
    ):
        p = json.loads(raw)
        if kind == "technical_analysis_evaluated":
            if p.get("environment") != "demo":
                continue
            k, val = "audit", p["input_audit"]
        else:
            k, val = "contract", p["fields"]
            check(not p["excluded"] and val["instrument"]["epic"] == ep, "Fiche incompatible")
        scopes[ep, k].add(owner)
        history[ep, k].append((dt(stamp), val))
    check(all(len(x) == 1 for x in scopes.values()), "Périmètre ambigu")
    return history


def as_of(items, at):
    index = bisect_right(items, at, key=lambda x: x[0])
    if not index:
        return None, {}
    stamp, data = items[index - 1]
    check(stamp <= at, "Accès au futur")
    return stamp, data


def assess(row, history):
    at = dt(row["paris"]).astimezone(UTC)
    ep = row["epic"]
    t, product = as_of(history[ep, "contract"], at)
    ta, audit = as_of(history[ep, "audit"], at)
    source = "absent"
    currency = minimum = point = min_distance = precision = None
    if product:
        ins, rules = product["instrument"], product["dealingRules"]
        check(len(ins["currencies"]) == 1 and ins["unit"] == "CONTRACTS"
              and ins["onePipMeans"].split()[0] == "1"
              and rules["minDealSize"]["unit"] == "POINTS"
              and rules["minNormalStopOrLimitDistance"]["unit"] == "POINTS",
              "Unités non traitées")
        check(not rules.get("dealSizeIncrement") and not ins.get("marginFactor"),
              "Nouvelle preuve disponible, actualiser la lecture")
        source = "catalogue"
        currency = ins["currencies"][0]["code"]
        point = D(str(ins["valueOfOnePip"]))
        minimum = D(str(rules["minDealSize"]["value"]))
        min_distance = D(str(rules["minNormalStopOrLimitDistance"]["value"]))
        precision = int(product["snapshot"]["decimalPlacesFactor"])
        check(D(audit["point_value"]) == point and audit["series_epic"] == ep,
              "Contrat ou point divergent")
    elif ep == FR and at >= dt("2026-12-10T00:00:00+00:00"):
        # Pilote documenté avant l'essai, pas une nouvelle attestation du marché.
        source, currency, point, minimum = "pilote_08_12", "EUR", ONE, D("0.5")
    fee = audit.get("fee_per_unit_per_side")
    age = D(str((at - ta).total_seconds())) if ta else None
    fx = audit.get("fx_rate")
    if currency == "EUR":
        conversion = "EUR"
    elif fx:
        conversion = "périmé" if age > QUOTE_FRESHNESS_SECONDS else "horodatage FX à vérifier"
    else:
        conversion = "absent"
    risk = D(row["risk"])
    loss = minimum * point * risk if minimum else None
    unit_scenario = (risk + ONE) * point if point else None
    if unit_scenario and fee is not None:
        unit_scenario += 2 * D(fee)
    bound = minimum * unit_scenario if unit_scenario else None
    issues = ["budget", "pas", "marge", "portefeuille", "expositions", "permissions"]
    if not product:
        issues.append("fiche_horodatée")
    if fee is None:
        issues.append("commission")
    if conversion != "EUR":
        issues.append("change")
    if precision is not None and any(
        D(row[key]) != D(row[key]).quantize(ONE.scaleb(-precision)) for key in ("stop", "target")
    ):
        issues.append("niveaux_non_arrondis")
    info = dict(
        paris=row["paris"], epic=ep, profile=row["profile"], kept=row["kept"],
        reason=row["reason"], missing=row["missing"], net_R=row["net_R"],
        risk_points=risk, source=source, contract_utc=t, audit_utc=ta, age_audit_s=age,
        currency=currency, point=point, minimum=minimum, minimum_distance=min_distance,
        price_decimals=precision, fee_side=fee, fx=conversion, stop_min_native=loss,
        scenario_min_native=bound, scenario_min_EUR=bound if currency == "EUR" else None,
        notional_min_native=minimum * point * D(row["entry"]) if minimum else None,
        missing_proofs="|".join(issues),
        qty_verified=None, pnl_EUR_verified=None,
    )
    for b in BUDGETS:
        status = "inconnu"
        if bound is not None and currency == "EUR":
            status = INCOMPATIBLE if bound > b else "non prouvé"
        info[f"budget_{b}_EUR"] = status
    return info


def occupancy(rows, reverse):
    """Créneau global unique, ordre alphabétique puis ordre inverse à l'heure identique."""
    released = None
    blocked_by = ""
    for r in sorted(sorted(rows, key=lambda x: x["market"], reverse=reverse),
                    key=lambda x: dt(x["paris"])):
        at = dt(r["paris"])
        if released and released > at:
            yield r, blocked_by
        else:
            yield r, ""
            released = dt(r["blocked_until"])
            blocked_by = r["market"] + " " + r["paris"]


def positions(rows, variant):
    for profile in "ABCD":
        sub = [r for r in rows if r["profile"] == profile]
        for reverse in (False, True):
            for r, blocked in occupancy(sub, reverse):
                yield dict(panel=variant, profile=profile, paris=r["paris"], epic=r["epic"],
                           tie="inverse" if reverse else "alpha", blocked_by=blocked,
                           blocked_until=r["blocked_until"], accepted=not blocked,
                           result_R=r["net_R"] if not blocked else None)


def illustration(rows, variant):
    """Hypothèses mécaniques sur le seul pilote EUR, sans certificat de faisabilité."""
    for profile in "ABCD":
        pilot = [r for r in rows if r["profile"] == profile and r["epic"] == FR]
        for budget in BUDGETS:
            for fee in (ZERO, D("0.20")):
                terms = Terms(D("0.5"), D("0.5"), ONE, EUR, fee, ONE)
                release = None
                for r in sorted(pilot, key=lambda x: dt(x["paris"])):
                    at = dt(r["paris"])
                    amount = pnl = None
                    risk = D(r["risk"])
                    qty = terms.quantity(budget, risk)
                    if release and at < release:
                        reason = "occupé"
                    elif not qty:
                        reason = INCOMPATIBLE
                    else:
                        amount = qty * terms.unit_loss(risk)
                        release = dt(r["blocked_until"])
                        reason = "issue inconnue"
                        if r["price"]:
                            move = D(r["direction"]) * (D(r["price"]) - D(r["entry"]))
                            pnl = terms.outcome(qty, move, EUR)
                            reason = "calcul fictif"
                    yield dict(panel=variant, profile=profile, paris=r["paris"],
                               hypothetical_budget=budget, hypothetical_fee_side=fee,
                               decision=reason, hypothetical_qty=qty if amount else None,
                               hypothetical_loss_EUR=amount, hypothetical_pnl_EUR=pnl)


def aggregate(slots):
    groups = defaultdict(list)
    for r in slots:
        if r["accepted"]:
            groups[r["panel"], r["profile"], r["tie"]].append(r["result_R"])
    for (panel, profile, tie), results in groups.items():
        known = [D(x) for x in results if x]
        unknown = len(results) - len(known)
        total = sum(known)
        yield dict(panel=panel, profile=profile, tie=tie, known=len(known),
                   unknown=unknown, known_R=total, minus1_R=total - unknown,
                   minus2_R=total - 2 * unknown, plus1_R=total + unknown)


def stats(info, slots, sim):
    for profile in "ABCD":
        subset = [r for r in info if r["profile"] == profile]
        for ep in (FR, GOLD, OIL):
            group = [r for r in subset if r["epic"] == ep]
            if not group:
                continue
            bounds = [r["scenario_min_native"] for r in group
                      if r["scenario_min_native"] is not None]
            print(profile, ep, len(group), "bornes", len(bounds),
                  tuple(round(x, 4) for x in (min(bounds), median(bounds), max(bounds)))
                  if bounds else None,
                  [sum(r[f"budget_{b}_EUR"] == INCOMPATIBLE for r in group) for b in BUDGETS])
        for tie in ("alpha", "inverse"):
            ok = [r for r in slots if r["accepted"] and r["profile"] == profile
                  and r["tie"] == tie]
            known = [D(r["result_R"]) for r in ok if r["result_R"]]
            print(profile, tie, len(ok), len(ok) - len(known), sum(known))
        for b in BUDGETS:
            for f in (ZERO, D("0.20")):
                ok = [r for r in sim if r["profile"] == profile
                      and r["hypothetical_budget"] == b and r["hypothetical_fee_side"] == f
                      and r["hypothetical_qty"]]
                known = [r["hypothetical_pnl_EUR"] for r in ok
                         if r["hypothetical_pnl_EUR"] is not None]
                print("France simulée", profile, b, f, len(known), len(ok) - len(known),
                      round(sum(known), 2))


def export(name, data):
    text = StringIO()
    writer = csv.DictWriter(text, fieldnames=list(data[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
    path = HERE / name
    if "--check" in sys.argv:
        check(path.read_text(encoding="utf-8") == text.getvalue(), "Écart " + name)
    else:
        path.write_text(text.getvalue(), encoding="utf-8", newline="\n")


def main():
    if sys.argv[1:] not in ([], ["--check"]):
        raise SystemExit("Option acceptée : --check")
    tests = list(fixtures())
    with archive(default_paper_database_path()) as db:
        history = evidence(db)
    cases, capacities, scenarios = [], [], []
    for panel, file, n in (("strict", "causal/parcours.csv", 664), ("témoin", "parcours.csv", 884)):
        with (HERE.parent / "resultats" / file).open(encoding="utf-8-sig", newline="") as src:
            rows = list(csv.DictReader(src))
        check(len(rows) == len({(r["epic"], r["paris"], r["profile"]) for r in rows}) == n,
              "Nombre de trajectoires ou doublon")
        check(Counter(r["profile"] for r in rows) == {s: n // 4 for s in "ABCD"}, "Profils")
        for r in rows:
            at = dt(r["paris"])
            check(dt(START).replace(tzinfo=UTC) <= at < dt(END).replace(tzinfo=UTC),
                  "Hors période")
            check(at < dt(r["blocked_until"]), "Fin de réservation")
            if panel == "strict":
                check(at > max(dt(r[k]) for k in ("signal_ready", "wait_ready", "available_m15")),
                      "Anticipation")
        info = [dict(panel=panel, **assess(r, history)) for r in rows]
        slots = list(positions(rows, panel))
        sim = list(illustration(rows, panel))
        print(panel, "contrôle monétaire hors ligne")
        stats(info, slots, sim)
        cases.extend(info)
        capacities.extend(slots)
        scenarios.extend(sim)
    export("preuves.csv", cases)
    export("capacite.csv", capacities)
    export("bilan_capacite.csv", list(aggregate(capacities)))
    export("france_hypotheses.csv", scenarios)
    export("tests_synthetiques.csv", tests)


if __name__ == "__main__":
    main()
