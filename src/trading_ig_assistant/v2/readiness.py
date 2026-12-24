"""Projection sans autorité d'ordre. Lecture des seuls objets de la séance courante."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .analysis_packet import _h4
from .assumptions import current_contract
from .dealing import Mode
from .funding import contract_of


@dataclass(frozen=True)
class Instrument:
    epic: str
    label: str
    market: str
    expiry: str
    series: str
    limits: str
    costs: str
    missing: tuple[str, ...]
    delayed: tuple[str, ...]


@dataclass(frozen=True)
class Readiness:
    preference: str
    transition: tuple[datetime, str]
    theoretical: Decimal | None
    status: str
    usable: Decimal | None
    causes: tuple[str, ...]
    contracts: tuple[Instrument, ...]


def number(v):
    return "?" if v is None else format(v, "f").replace(".", ",")


def instrument(s, epic, row, h, guidance, now):
    """Report simultaneous obstacles, even if quote/FX failed before Terms creation."""
    label = getattr(row, "name", "") or epic
    c = contract_of(row)
    market = s.market.get(epic, "")
    expiry = getattr(row, "expiry", "") or ""
    missing, delayed = [], []
    if not c:
        missing.append("Identité, échéance et caractéristiques du CFD à vérifier chez IG")
        delayed.append("Minimum, pas, valeur du point, devise, distances et couverture")
    if not market:
        missing.append("Marché non associé · vérifier le favori et son échéance")
    if getattr(row, "status", None) != "TRADEABLE":
        missing.append("Marché " + (getattr(row, "status", "") or "non vérifié"))
    assigned = h and h.epic == epic and h.expiry == expiry
    frames = {5: 0, 15: 0, 60: 0, 240: 0}
    if assigned:
        hourly = []
        for bar in h.bars:
            if bar.minutes in frames and bar.end <= now and bar.ready <= now:
                frames[bar.minutes] += 1
                if bar.minutes == 60:
                    hourly.append(bar)
        frames[240] = len(_h4(hourly))
    absent = [
        name
        for name, count in zip(("M5", "M15", "H1", "H4"), frames.values(), strict=True)
        if not count
    ]
    series = "Séries reçues" if not absent else "En attente · " + ", ".join(absent)
    cfg = current_contract(s.settings.get(epic, {}), s.desk.scope, c, now) if c else {}
    snap = s.preparation.get(epic)
    if snap and snap.alert:
        missing.append("Protection événementielle · " + snap.alert)
    if not snap or not snap.price.fresh(now):
        missing.append("Cotation exécutable à vérifier")
        delayed.append("Spread et distances au cours réel")
    terms = snap.terms if snap else None
    if c and c.currency != s.current_account.currency and (not terms or not terms.fx):
        missing.append("Change à vérifier · " + c.currency + " / " + s.current_account.currency)
        delayed.append("Conversion, marge et risque en devise du compte")
    step = (c.size_step if c else None) or guidance.get(epic, (None, {}, {}))[1].get("size_step")
    if not step:
        missing.append("Pas de quantité à documenter · taille incalculable")
    limits = (
        "Minimum "
        + number(c.minimum_size)
        + " · pas "
        + number(step)
        + " · "
        + number(c.point_value)
        + " "
        + c.currency
        + "/pt"
        if c
        else "Inconnus"
    )
    if c and c.currency != s.current_account.currency and terms:
        limits += " · change " + number(terms.fx)
    if c and expiry != "-":
        limits = f"Échéance {expiry} · " + limits
    if c and snap and snap.price.fresh(now):
        limits += " · spread " + number(snap.price.ask - snap.price.bid)
    if not c:
        limits = "Taille, pas, valeur du point et devise non vérifiés"
    values = {}
    for key, name in (
        ("min_stop", "stop min."),
        ("min_limit", "limite min."),
        ("margin_per_unit", "marge"),
        ("slippage", "glissement"),
        ("commission_open", "commission entrée"),
        ("commission_close", "commission sortie"),
        ("financing", "financement"),
        ("conversion", "conversion"),
        ("other", "autres frais"),
    ):
        values[name] = getattr(terms, key, None) if terms else cfg.get(key)
    unknown = [name for name, value in values.items() if value is None]
    if unknown:
        missing.append("À confirmer dans Risque · " + ", ".join(unknown))
    if missing:
        delayed.append("Taille, couverture totale, perte, gain et ratio nets")
    costs = "   ·   ".join(
        f"{name} {number(value)} pt"
        if name in ("stop min.", "limite min.", "glissement")
        else f"{name} {value:.2f} €".replace(".", ",")
        for name, value in values.items()
        if value is not None
    )
    return Instrument(
        epic, label, market, expiry, series, limits, costs, tuple(missing), tuple(delayed)
    )


def report(s, guidance, now, histories):
    a, b = s.current_account, s.budget
    ceiling = None
    if a.equity is not None and a.equity > 0 and s.active_fraction is not None:
        ceiling = a.equity * min(s.active_fraction, a.existing_limits.per_trade_fraction)
    if b.ok:
        status, capacity = "Disponible", b.remaining
    elif any(x.startswith("Budget épuisé") for x in b.reasons):
        status, capacity = "Épuisé", Decimal(0)
    elif not b.trade:
        status, capacity = "Inconnu", None
    else:
        status, capacity = "Bloqué", Decimal(0)
    cat = s.runtime.read_catalogue()
    by_epic = {r.epic: r for r in cat.rows} if cat.generation_id == s.identity[0] else {}
    contracts = tuple(
        instrument(s, e, by_epic.get(e), histories.get(e), guidance, now) for e in s.followed
    )
    causes = list(b.reasons)
    pref = s.preferences().mode.value
    if pref == "read_only" or (s.desk.mode == Mode.AUTO and pref != "automatic"):
        causes.append("Paramètres → vérifier les autorisations du compte DÉMO")
        capacity = Decimal(0)
    if not s.desk.ready or not s.desk.connected:
        causes.append("Attendre le rapprochement des positions et du carnet IG")
        capacity = Decimal(0)
    if s.valuation_issue:
        causes.append(s.valuation_issue)
        capacity = Decimal(0)
    if s.desk.mode not in (Mode.AUTO, Mode.MANUAL) or not s.valid:
        causes.append("Aucune autorisation de séance pour IG")
        capacity = Decimal(0)
    if not contracts or all(c.missing for c in contracts):
        causes.append("Aucun contrat entièrement vérifié")
        if capacity is not None:
            capacity = Decimal(0)
    return Readiness(
        pref, s.desk.transition, ceiling, status, capacity, tuple(dict.fromkeys(causes)), contracts
    )
