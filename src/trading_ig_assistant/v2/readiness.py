"""Même bilan pour le clic, le bandeau, le journal et la préparation du ticket."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.domain.market_navigation import resolve_ig_display_reference
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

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
    alternatives: tuple[str, ...] = ()

    @property
    def qualified(self):
        return not self.missing


@dataclass(frozen=True)
class Readiness:
    preference: str
    transition: tuple[datetime, str]
    theoretical: Decimal | None
    status: str
    usable: Decimal | None
    causes: tuple[str, ...]
    contracts: tuple[Instrument, ...]
    authorized: bool = False
    prospective: dict | None = None
    auto_blockers: tuple[str, ...] = ()
    armed: bool = False
    planned: tuple[str, ...] = ()
    capital: tuple[str, ...] = ()
    connected: bool = False

    @property
    def ready_contracts(self):
        if self.auto_blockers:
            return ()
        return tuple(item.epic for item in self.contracts if item.qualified)

    @property
    def can_activate(self):
        return bool(self.ready_contracts)

    @property
    def summary(self):
        n = len(self.ready_contracts)
        count = f"{n}/{len(self.contracts)} prêt" + ("s" if n > 1 else "")
        if not n:
            reason = self.auto_blockers[0] if self.auto_blockers else "Aucun contrat vérifié"
            if reason.startswith("Références absentes"):
                reason = "capital à vérifier"
            return f"Préparation incomplète · {count} · {reason}"
        if self.authorized and not self.armed:
            return f"{count} · mode manuel"
        if not self.armed:
            return f"{count} · confirmer Automatique DÉMO"
        return f"{count} · " + ("plan suivi" if self.planned else "attente de plan")

    def record(self):
        return dict(
            preference=self.preference,
            armed=self.armed,
            budget=self.status,
            usable=self.usable,
            eligible=self.ready_contracts,
            blockers=self.auto_blockers,
            capital=self.capital,
            contracts={i.epic: i.missing for i in self.contracts},
            plans=self.planned,
            reason=self.summary,
        )


def number(v):
    return "?" if v is None else format(v, "f").replace(".", ",")


def oil_choices(s, epic, rows, now):
    """Offer catalogue choices only. Never assign a reference price to the selected expiry."""
    choices = []
    for row in rows:
        if (
            row.epic == epic
            or row.status != "TRADEABLE"
            or not (contract := contract_of(row))
            or row.currency != contract.currency
            or row.metadata_source != "ig-rest-market-details"
            or not row.cfd_verified_at_utc
            or row.cfd_verified_at_utc > now
        ):
            continue
        ref = resolve_ig_display_reference(row.epic, s.config.product_market_bindings)
        if not ref or not ref.verified or ref.market != CanonicalUnderlyingId.US_CRUDE:
            continue
        price = s.runtime.read_manual_cfd_quote(
            s.identity[0], s.connection, row.epic, contract.currency
        )
        if not price or price.spread_at(now) is None:
            continue
        choices.append(
            f"{row.name} · {row.epic} · {contract.expiry} · {contract.currency} · "
            f"{number(price.bid)} / {number(price.offer)}"
        )
    return tuple(sorted(choices))


def instrument(s, epic, row, h, now, account, budget, profile, snap, rows=(), *, auto=True):
    """Report simultaneous obstacles, even if quote/FX failed before Terms creation."""
    label = getattr(row, "name", "") or epic
    c = contract_of(row)
    market = s.market.get(epic, "")
    expiry = getattr(row, "expiry", "") or ""
    missing, delayed = [], []
    alternatives = ()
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
    if auto and market and not s.config.trading_preferences.session_open(market, now):
        missing.append("Hors plage d’ouverture automatique · Paris")
    if c and expiry != s.expiries.get(epic):
        missing.append("Échéance différente du favori · vérifier le contrat exact")
    if c and getattr(row, "currency", None) != c.currency:
        missing.append("Devise du contrat différente du catalogue · vérifier la fiche IG")
    if snap and snap.alert and snap.alert not in missing:
        missing.append(snap.alert)
    quoted = snap and snap.price.fresh(now)
    if not snap and c and c.currency != account.currency and account.confirmed:
        # A missing FX feed must not be reported as a second missing CFD feed.
        quote = s.runtime.read_manual_cfd_quote(s.identity[0], s.connection, epic, c.currency)
        quoted = quote and quote.spread_at(now) is not None
    if not quoted:
        missing.append("Cotation exécutable à vérifier")
        delayed.append("Spread et distances au cours réel")
        if market == CanonicalUnderlyingId.US_CRUDE:
            missing.append(
                f"Pétrole · contrat {epic} {expiry} sans paire exécutable. "
                "Les cours de référence restent indicatifs."
            )
            alternatives = oil_choices(s, epic, rows, now)
            if not alternatives:
                delayed.append("Aucun autre contrat pétrole coté et vérifié dans ce catalogue")
    terms = snap.terms if snap else None
    if c and c.currency != account.currency and (not terms or not terms.fx):
        missing.append("Change à vérifier · " + c.currency + " / " + account.currency)
        delayed.append("Conversion, marge et risque en devise du compte")
    step = c.size_step or cfg.get("size_step") if c else None
    fixed = cfg.get("fixed_minimum")
    if not step and not fixed:
        missing.append("Pas ou minimum exact à justifier par la fiche IG · taille incalculable")
    if cfg.get("hypothetical"):
        missing.append("Minimum hypothétique · simulation uniquement, preuve requise")
    if fixed and cfg.get("fixed_profile") != profile.version:
        missing.append("Profil modifié · reconfirmer le minimum fixe dans Préparation")
    if c and c.max_size is not None and c.max_size < c.minimum_size:
        missing.append("Maximum inférieur au minimum · vérifier le contrat")
    if terms and terms.valid_until is not None and now >= terms.valid_until:
        missing.append("Hypothèses expirées · vérifier les frais et la couverture")
    limits = (
        "Minimum "
        + number(c.minimum_size)
        + (" · taille fixe uniquement" if fixed else " · pas " + number(step))
        + " · "
        + number(c.point_value)
        + " "
        + c.currency
        + "/pt"
        if c
        else "Inconnus"
    )
    if c and c.currency != account.currency and terms:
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
        missing.append("À confirmer dans Préparation · " + ", ".join(unknown))
        delayed.append(
            "Fiche IG datée pour distances et marge, barème des frais et "
            "hypothèse de glissement à confirmer dans Vérifier ici"
        )
    if snap and not terms:
        missing.append("Conditions du contrat absentes · relire la fiche IG")
    if terms and terms.min_size and snap.max_notional is not None:
        nominal = terms.min_size * terms.point_value * terms.fx * snap.price.ask
        if nominal > snap.max_notional:
            missing.append("Plafond nominal du compte inférieur au minimum · vérifier Risque")
    if terms and terms.margin_per_unit and terms.min_size and budget.ok:
        required = terms.margin_per_unit * terms.min_size
        if required > budget.margin_available:
            missing.append(
                f"Couverture du minimum {required:.2f} € · "
                f"disponible {budget.margin_available:.2f} €".replace(".", ",")
            )
    if terms and not missing:
        try:
            terms.checked("BUY", account, now)
        except ValueError as exc:
            missing.append("Contrat non qualifié · " + str(exc))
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
        epic,
        label,
        market,
        expiry,
        series,
        limits,
        costs,
        tuple(missing),
        tuple(delayed),
        alternatives,
    )


def report(s, guidance, now, histories, *, check=False):
    """Use a fresh broker snapshot when arming, never the projected simulation budget."""
    from .health import Scope

    a = s.account() if check else s.current_account
    b = s.risk.observe(a, now) if check else s.budget
    profile = s.risk.get_profile(a)
    ceiling = None
    if a.equity is not None and a.equity > 0:
        ceiling = a.equity * min(
            profile.max_trade_risk_fraction, a.existing_limits.per_trade_fraction
        )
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
    pref = s.preferences().mode.value
    d = s.desk
    auto = check or d.mode != Mode.MANUAL
    contracts = []
    for epic in s.followed:
        snap = s.preview(epic) if check else s.preparation.get(epic)
        contracts.append(
            instrument(
                s,
                epic,
                by_epic.get(epic),
                histories.get(epic),
                now,
                a,
                b,
                profile,
                snap,
                by_epic.values(),
                auto=auto,
            )
        )
    causes = list(b.reasons)
    if not b.ok and not causes:
        causes.append("Budget non disponible · vérifier les plafonds de Risque")
    if pref == "read_only" or (d.mode == Mode.AUTO and pref != "automatic"):
        causes.append("Paramètres → vérifier les autorisations du compte DÉMO")
    if not d.ready or not d.connected:
        causes.append(d.reason or "Attendre le rapprochement des positions et du carnet IG")
    if s.valuation_issue:
        causes.append(s.valuation_issue)
    if not s.valid or not a.confirmed or a.scope != d.scope or a.environment != "DEMO":
        causes.append("Identité ou valorisation DÉMO à rapprocher")
    blockers = list(causes)
    if pref != "automatic":
        blockers.append("Choisir Automatique dans les paramètres du compte DÉMO")
    if s.health.suspended(Scope(a.environment, a.account_id, Mode.AUTO.name), "intraday"):
        blockers.append("Stratégie suspendue · vérifier Santé")
        if d.mode == Mode.AUTO:
            causes.append(blockers[-1])
    if s.exits or any(not item.get("protected") for item in d.pending.values()):
        blockers.append("Exécution ou protection à rapprocher dans le carnet")
        causes.append(blockers[-1])
    if not any(item.qualified for item in contracts):
        blockers.append("Aucun contrat entièrement vérifié")
        causes.append(blockers[-1])
    if d.mode not in (Mode.AUTO, Mode.MANUAL):
        causes.append("Aucune autorisation de séance pour IG")
    authorized = not causes and b.ok
    if not authorized and capacity is not None:
        capacity = Decimal(0)
    refs = []
    for key, name, source in (
        ("day_start", "Début du jour", "relevé du jour à minuit Paris"),
        ("week_start", "Début de semaine", "relevé du lundi à minuit Paris"),
        ("peak", "Plus haut corrigé", "historique du compte corrigé des dépôts et retraits"),
    ):
        if getattr(a, key) is not None and a.environment == "DEMO":
            refs.append(name + " vérifié")
        else:
            state = "proposé" if key in guidance.get("references", {}) else "manquant"
            refs.append(f"{name} {state} · vérifier {source} puis confirmer dans Préparation")
    return Readiness(
        pref,
        d.transition,
        ceiling,
        status,
        capacity,
        tuple(dict.fromkeys(causes)),
        tuple(contracts),
        authorized,
        guidance.get("prospective"),
        tuple(dict.fromkeys(blockers)),
        d.mode == Mode.AUTO and s.valid,
        tuple(e for e, w in d.watches.items() if not w.ended and not w.suspended),
        tuple(refs),
        d.connected and a.confirmed,
    )
