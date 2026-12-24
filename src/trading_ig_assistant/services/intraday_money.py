"""Local CFD feasibility on frozen observations. No I/O, orders or shared portfolio."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import ROUND_FLOOR
from decimal import Decimal as D

from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS
from trading_ig_assistant.domain.risk import RiskLimits
from trading_ig_assistant.services.cfd_fx import CfdFxRate

ZERO, ONE = D(0), D(1)
LIMITS = RiskLimits()
MAX_AGE = timedelta(seconds=QUOTE_FRESHNESS_SECONDS)


@dataclass(frozen=True)
class MoneyEvidence:
    """Evidence available at receipt. None never means zero or an inferred trading term."""

    epic: str = ""
    received_at: datetime | None = None
    underlying: str = ""
    currency: str = ""
    point_value: D | None = None
    minimum_size: D | None = None
    size_step: D | None = None
    maximum_size: D | None = None
    price_step: D | None = None
    min_distance: D | None = None
    max_distance: D | None = None
    min_unit: str = "POINTS"
    max_unit: str = "POINTS"
    fee_per_side: D | None = None
    slippage_points: D | None = None
    extra_spread_reserve: bool = False
    fx_observed_at: datetime | None = None
    fx_received_at: datetime | None = None
    fx_bid: D | None = None
    fx_offer: D | None = None
    fx_fee_rate: D | None = None
    # Explicit, current budget only. The percentage ceiling is not a sizing target.
    budget_eur: D | None = None
    margin_fraction: D | None = None
    account_at: datetime | None = None
    day_equity_eur: D | None = None
    equity_eur: D | None = None
    available_eur: D | None = None
    day_net_eur: D | None = None  # realized + floating, no double count
    max_positions: int | None = None
    max_notional_eur: D | None = None
    # Verified snapshot of existing positions, orders and pending reservations.
    occupied: tuple[str, ...] | None = None  # underlying per exposure
    occupied_notional_eur: D | None = None
    broker_refused: bool = False  # explicit, matched rejection only, never inferred
    contract_at: datetime | None = None


@dataclass(frozen=True)
class MoneyResult:
    epic: str
    stop: D
    target: D
    accepted: bool = False
    state: str = "missing"
    reason: str = ""
    underlying: str = ""
    quantity: D | None = None
    cost_eur: D | None = None
    loss_eur: D | None = None
    gain_eur: D | None = None
    reserved_eur: D | None = None
    margin_eur: D | None = None
    notional_eur: D | None = None
    spread_eur: D | None = None
    extra_reserve_eur: D | None = None
    currency: str = ""
    point_value: D | None = None
    opened_at: datetime | None = None
    budget_eur: D | None = None


def _positive(v):
    return isinstance(v, D) and v.is_finite() and v > 0


def _nonnegative(v):
    return isinstance(v, D) and v.is_finite() and v >= 0


def _utc(at):
    return isinstance(at, datetime) and at.utcoffset() == timedelta(0)


def _fresh(at, now):
    return _utc(at) and _utc(now) and timedelta(0) <= now - at <= MAX_AGE


def _rate(e, now):
    if e.currency == "EUR":
        return CfdFxRate("EUR", "EUR", ONE, ONE, ZERO)
    if not (_fresh(e.fx_observed_at, now) and _fresh(e.fx_received_at, now)
            and e.fx_observed_at <= e.fx_received_at <= e.received_at
            and _positive(e.fx_bid) and _positive(e.fx_offer) and _nonnegative(e.fx_fee_rate)):
        return None
    try:
        return CfdFxRate("EUR", e.currency, e.fx_bid, e.fx_offer, e.fx_fee_rate)
    except ValueError:
        return None


def _gaps(e, now, rate):
    for value, label in (
        (e.minimum_size, "minimum"), (e.size_step, "pas de quantité"),
        (e.point_value, "valeur du point"), (e.price_step, "précision"),
        (e.max_distance, "distance maximale"), (e.budget_eur, "budget en euros"),
        (e.margin_fraction, "marge"),
    ):
        if not _positive(value):
            yield label
    if not _nonnegative(e.min_distance):
        yield "distance minimale"
    if not _nonnegative(e.fee_per_side):
        yield "commission"
    if not _nonnegative(e.slippage_points):
        yield "glissement"
    if rate is None:
        yield "change périmé ou absent"
    if not e.underlying or not _utc(e.contract_at) or e.contract_at > e.received_at:
        yield "contrat"
    if not (
        _fresh(e.account_at, now) and e.account_at <= e.received_at
        and _positive(e.day_equity_eur) and _positive(e.equity_eur)
        and _nonnegative(e.available_eur)
        and isinstance(e.day_net_eur, D) and e.day_net_eur.is_finite()
    ):
        yield "portefeuille"
    if (not isinstance(e.occupied, tuple) or not all(e.occupied)
            or not _nonnegative(e.occupied_notional_eur)):
        yield "expositions"
    if e.max_positions is None and e.max_notional_eur is None:
        yield "plafond"


def assess_money(
    *, epic: str, side: int, entry: D, stop: D, target: D, spread: D, now: datetime,
    evidence: MoneyEvidence | None = None, opened: tuple[MoneyResult, ...] = (),
    realized_eur: D = ZERO, floating_eur: D | None = None,
) -> MoneyResult:
    """Evaluate one path's current portfolio. Caller retains only accepted reservations."""
    r = MoneyResult(epic, stop, target)
    e = evidence
    if not e or not epic or e.epic != epic or not _fresh(e.received_at, now):
        return replace(r, reason="Preuves monétaires absentes ou périmées")
    if e.broker_refused:
        return replace(r, state="broker_refused", reason="Refus du courtier attesté")
    if (type(side) is not int or side not in (-1, 1)
            or not all(_positive(v) for v in (entry, stop, target, spread))
            or side * (entry - stop) <= 0 or side * (target - entry) <= 0):
        return replace(r, state="levels", reason="Sens ou niveaux incohérents")
    rate = _rate(e, now)
    gaps = tuple(_gaps(e, now, rate))
    if gaps:
        return replace(r, reason="À vérifier · " + ", ".join(gaps))
    if (e.margin_fraction > ONE or e.min_unit not in {"POINTS", "PERCENTAGE"}
            or e.max_unit not in {"POINTS", "PERCENTAGE"}
            or e.max_positions is not None
            and (type(e.max_positions) is not int or e.max_positions < 1)
            or e.max_notional_eur is not None and not _positive(e.max_notional_eur)
            or e.maximum_size is not None
            and (not _positive(e.maximum_size) or e.maximum_size < e.minimum_size)):
        return replace(r, reason="Conditions du contrat ou du compte incohérentes")
    r = replace(r, underlying=e.underlying, point_value=e.point_value, currency=e.currency)
    ask = entry if side == 1 else entry + spread
    bid = ask - spread
    lower = e.min_distance * (ask / 100 if e.min_unit == "PERCENTAGE" else ONE)
    upper = e.max_distance * (bid / 100 if e.max_unit == "PERCENTAGE" else ONE)
    # The money lane alone truncates both distances toward the quoted entry.
    if bid <= 0 or any(v % e.price_step for v in (bid, ask)):
        return replace(r, state="levels", reason="Cotation hors précision du contrat")
    risk = ((side * (entry - stop)) // e.price_step) * e.price_step
    reward = ((side * (target - entry)) // e.price_step) * e.price_step
    r = replace(r, stop=entry - side * risk, target=entry + side * reward)
    if (risk <= spread or reward <= 0 or not lower <= risk <= upper
            or not lower <= reward <= upper):
        return replace(r, state="levels", reason="Distances ou précision non conformes")
    if not isinstance(realized_eur, D) or not realized_eur.is_finite():
        return replace(r, reason="Résultat journalier inconnu")
    active = tuple(p for p in opened if p.accepted)
    if any(not _utc(p.opened_at) or p.opened_at > now or not p.underlying
           or not all(_positive(v) for v in (p.notional_eur, p.margin_eur, p.reserved_eur))
           for p in active):
        return replace(r, reason="Réservation antérieure non vérifiable")
    if any(p.epic == epic for p in active) or e.underlying in e.occupied or any(
        p.underlying == e.underlying for p in active
    ):
        return replace(r, state="occupied", reason="Contrat ou sous-jacent déjà occupé")
    if e.max_positions is not None and len(active) + len(e.occupied) >= e.max_positions:
        return replace(r, state="capacity", reason="Plafond de positions atteint")
    if active and (not isinstance(floating_eur, D) or not floating_eur.is_finite()):
        return replace(r, reason="Gains et pertes latents simulés inconnus")
    simulation = realized_eur + (floating_eur if active else ZERO)
    if e.day_net_eur + simulation <= -e.day_equity_eur * LIMITS.daily_loss_fraction:
        return replace(r, state="daily", reason="Plafond de perte journalière atteint")
    free = e.available_eur + simulation - sum((p.margin_eur for p in active), ZERO)
    basis = min(e.day_equity_eur, e.equity_eur + simulation, free)
    if basis <= 0:
        return replace(r, state="margin", reason="Marge disponible épuisée")
    budget = min(e.budget_eur, basis * LIMITS.per_trade_fraction)
    r = replace(r, budget_eur=budget)
    cash = e.point_value
    fees = rate.loss(2 * e.fee_per_side)
    reserve = rate.loss(cash * (e.slippage_points + (spread if e.extra_spread_reserve else ZERO)))
    loss = rate.loss(cash * risk) + fees
    unit_risk = loss + reserve
    limit = budget / unit_risk
    if e.maximum_size is not None:
        limit = min(limit, e.maximum_size)
    if limit < e.minimum_size:
        return replace(r, state="minimum", reason="Quantité minimale incompatible")
    steps = ((limit - e.minimum_size) / e.size_step).to_integral_value(rounding=ROUND_FLOOR)
    qty = e.minimum_size + steps * e.size_step
    if qty * unit_risk > budget:
        return replace(r, state="budget", reason="Arrondi hors budget")
    notional = rate.notional(qty * cash * entry)
    margin = notional * e.margin_fraction
    gain = (rate.gain(cash * reward) - fees) * qty
    r = replace(r, quantity=qty, cost_eur=fees * qty, loss_eur=loss * qty,
                gain_eur=gain, reserved_eur=unit_risk * qty, margin_eur=margin,
                notional_eur=notional, spread_eur=rate.loss(cash * spread) * qty,
                extra_reserve_eur=reserve * qty)
    if gain <= 0:
        return replace(r, state="cost", reason="Gain absorbé par les frais")
    if margin > free:
        return replace(r, state="margin", reason="Marge disponible insuffisante")
    exposure = e.occupied_notional_eur + sum((p.notional_eur for p in active), ZERO)
    if e.max_notional_eur is not None and exposure + notional > e.max_notional_eur:
        return replace(r, state="capacity", reason="Plafond d’exposition dépassé")
    return replace(r, accepted=True, state="simulated", reason="Admissible en simulation",
                   opened_at=now)


def close_money(
    result: MoneyResult, movement: D, evidence: MoneyEvidence | None, now: datetime,
) -> D | None:
    """Price a signed executable move, charging frozen commissions once, never reserves."""
    if (not result.accepted or not _utc(result.opened_at) or not _utc(now)
            or result.opened_at > now or not isinstance(movement, D) or not movement.is_finite()
            or not _positive(result.quantity) or not _positive(result.point_value)
            or not _nonnegative(result.cost_eur)):
        return None
    gross = movement * result.quantity * result.point_value
    if result.currency == "EUR":
        return gross - result.cost_eur
    if (not evidence or not _fresh(evidence.received_at, now) or evidence.epic != result.epic
            or evidence.currency != result.currency):
        return None
    rate = _rate(evidence, now)
    if rate is None:
        return None
    return (rate.gain(gross) if gross >= 0 else -rate.loss(-gross)) - result.cost_eur
