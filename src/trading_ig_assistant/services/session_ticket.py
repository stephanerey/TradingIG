"""Estimation CFD indépendante, sans intention exécutable ni accès au compte."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal as D

from .intraday_money import MoneyEvidence, assess_money
from .session_watch import MAX_AGE, Quote, Watch, positive, utc


@dataclass(frozen=True)
class Ticket:
    confirmed: bool
    entry: D
    spread: D | None
    stop_points: D
    target_points: D
    quantity: D | None = None
    loss_eur: D | None = None
    gain_eur: D | None = None
    margin_eur: D | None = None
    fees_eur: D | None = None
    slippage_eur: D | None = None
    budget_eur: D | None = None
    missing: tuple[str, ...] = ()
    reason: str = ""

    @property
    def priced(self) -> bool:
        return self.quantity is not None


def _nonnegative(v) -> bool:
    return isinstance(v, D) and v.is_finite() and v >= 0


def _gaps(e: MoneyEvidence, now: datetime):
    """Expose all absent inputs grouped by supplier. assess_money remains authoritative."""

    def fresh(at):
        return utc(now) and utc(at) and at <= now and now - at <= MAX_AGE

    def known(at):
        return utc(at) and utc(e.received_at) and at <= e.received_at

    sources = {
        "Fiche du contrat IG": (
            ("horodatage du contrat", known(e.contract_at)),
            ("sous-jacent", e.underlying),
            ("devise", e.currency),
            ("valeur du point", positive(e.point_value)),
            ("pas de prix", positive(e.price_step)),
            ("minimum", positive(e.minimum_size)),
            ("pas de quantité", positive(e.size_step)),
            ("distance minimale", _nonnegative(e.min_distance)),
            ("distance maximale", positive(e.max_distance)),
            ("taux de marge", positive(e.margin_fraction)),
        ),
        "Barème CFD IG": (("commission", _nonnegative(e.fee_per_side)),),
        "Paramètres de risque": (
            ("budget de risque", positive(e.budget_eur)),
            ("glissement total", _nonnegative(e.slippage_points)),
            ("plafond d’exposition", e.max_positions is not None or e.max_notional_eur is not None),
        ),
        "Compte IG": (
            ("réception des justificatifs", fresh(e.received_at)),
            ("horodatage du solde", fresh(e.account_at) and known(e.account_at)),
            ("capital actuel", positive(e.equity_eur)),
            ("disponible", _nonnegative(e.available_eur)),
            ("capital de début de journée", positive(e.day_equity_eur)),
            ("résultat journalier", isinstance(e.day_net_eur, D) and e.day_net_eur.is_finite()),
        ),
        "Positions, ordres et réservations": (
            ("expositions", isinstance(e.occupied, tuple) and all(e.occupied)),
            ("notionnel engagé", _nonnegative(e.occupied_notional_eur)),
        ),
    }
    if e.currency and e.currency != "EUR":
        sources["Change IG"] = (
            ("Vente", positive(e.fx_bid)),
            ("Achat", positive(e.fx_offer)),
            ("commission de conversion", _nonnegative(e.fx_fee_rate)),
            ("observation", fresh(e.fx_observed_at)),
            ("réception", fresh(e.fx_received_at) and known(e.fx_received_at)),
        )
    for source, inputs in sources.items():
        labels = [label for label, valid in inputs if not valid]
        if labels:
            yield f"{source} · {', '.join(labels)}"


def ticket(
    watch: Watch,
    now: datetime,
    *,
    quote: Quote | None = None,
    evidence: MoneyEvidence | None = None,
) -> Ticket:
    """Aperçu au pire prix autorisé, puis calcul unique avec les preuves de l'alerte."""
    t, frozen = watch.thesis, watch.quote
    q = frozen or quote
    entry = (frozen.ask if t.side == "BUY" else frozen.bid) if frozen else t.cap
    spread = q.ask - q.bid if q and q.fresh(t, now) else None
    gaps = []
    if spread is None:
        gaps.append("Flux PRICE IG · paire Vente/Achat fraîche du contrat exact")
    if evidence is not None and evidence.epic != t.epic:
        gaps.append("Catalogue IG · EPIC différent")
        evidence = None
    gaps.extend(_gaps(evidence or MoneyEvidence(), now))
    base = Ticket(
        frozen is not None,
        entry,
        spread,
        t.sign * (entry - t.stop),
        t.sign * (t.target - entry),
        missing=tuple(gaps),
    )
    if (
        not utc(now)
        or watch.terminal
        or not t.created <= now < t.expires
        or frozen
        and (
            watch.alerted != now
            or watch.state != "alert"
            or watch.confirmed is None
            or watch.entry_until is None
            or not watch.confirmed < (frozen.observed or frozen.at) <= now < watch.entry_until
            or t.sign * (entry - t.cap) > 0
        )
    ):
        return replace(base, reason="Hors validité · aucune simulation rétroactive")
    if evidence is not None and evidence.broker_refused:
        return replace(base, reason="Refus du courtier attesté")
    if gaps:
        return replace(base, reason="Simulation en euros indisponible · justificatifs incomplets")
    result = assess_money(
        epic=t.epic,
        side=t.sign,
        entry=entry,
        stop=t.stop,
        target=t.target,
        spread=spread,
        now=now,
        evidence=evidence,
    )
    if not result.accepted:
        return replace(base, reason=result.reason)
    if (result.stop, result.target) != (t.stop, t.target):
        return replace(base, reason="Stop ou limite hors pas du contrat · niveaux conservés")
    # Une éventuelle provision de spread du contrôleur réduit la capacité, jamais le P&L.
    slip = result.extra_reserve_eur - (result.spread_eur if evidence.extra_spread_reserve else 0)
    if result.gain_eur <= slip:
        return replace(base, reason="Gain absorbé par le glissement et les commissions")
    return replace(
        base,
        quantity=result.quantity,
        loss_eur=result.loss_eur + slip,
        gain_eur=result.gain_eur - slip,
        fees_eur=result.cost_eur,
        slippage_eur=slip,
        margin_eur=result.margin_eur,
        budget_eur=result.budget_eur,
        reason="Simulation locale au prix observé" if frozen else "Estimation au prix admissible",
    )
