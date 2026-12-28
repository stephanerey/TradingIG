"""Moteur financier commun V2. Aucune commande réseau ou autorisation de mode."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from decimal import ROUND_CEILING, Decimal, localcontext

from .capital import (
    ZERO,
    Account,
    Budget,
    Capital,
    Commitment,
    Exposure,
    Ledger,
    ManualLink,
    Profile,
    budget,
    number,
    timestamp,
)

_DEFAULT = Profile()

__all__ = [
    "Account",
    "Budget",
    "Exposure",
    "Profile",
    "Terms",
    "Ticket",
    "budget",
    "ticket",
    "Capital",
    "RiskBook",
    "ExitPolicy",
    "Management",
    "manage_position",
]


@dataclass(frozen=True)
class Terms:
    """Verified CFD inputs. Costs are amounts per unit in account currency.

    Slippage is round-trip points. Explicit zero means non-applicable or verified
    zero. None for a mandatory amount means unknown and prevents trading.
    """

    epic: str
    point_value: Decimal
    fx: Decimal
    min_size: Decimal
    size_step: Decimal | None
    price_step: Decimal
    min_stop: Decimal
    min_limit: Decimal
    margin_per_unit: Decimal
    slippage: Decimal
    commission_open: Decimal
    commission_close: Decimal
    financing: Decimal
    conversion: Decimal
    other: Decimal
    min_commission_open: Decimal = ZERO
    min_commission_close: Decimal = ZERO
    stop_extra: Decimal = ZERO
    target_extra: Decimal = ZERO
    max_size: Decimal | None = None
    stop_slippage: Decimal | None = None  # None shares the target assumption
    product: str = "CFD"
    version: str = "1"
    level_basis: str = "LIQUIDATION"
    market_open: bool = True
    fresh: bool = True
    valid_until: datetime | None = None
    guaranteed: bool = False
    account_currency: str = ""
    financing_events: tuple[tuple[datetime, Decimal], ...] = ()
    holding_until: datetime | None = None
    # A singleton, never a lattice inferred from minDealSize.
    fixed_minimum: Decimal | None = None
    hypothetical: bool = False
    fixed_profile: str = ""

    def checked(self, side: str, account: Account, at: datetime | None) -> Terms:
        if not self.epic or not self.version or self.product != "CFD":
            raise ValueError("Contrat inconnu ou valorisation spécifique requise")
        if self.account_currency and self.account_currency != account.currency:
            raise ValueError("Change incompatible avec la devise du compte")
        if self.level_basis not in ("LIQUIDATION", "BID" if side == "BUY" else "ASK"):
            raise ValueError("Base de prix incompatible avec la liquidation du CFD")
        if self.market_open is not True:
            raise ValueError("Contrat hors ligne")
        if self.fresh is not True:
            raise ValueError("Cotation ou change périmé")
        for expiry in (self.valid_until, account.valid_until):
            if expiry and (not at or timestamp(at) >= timestamp(expiry)):
                raise ValueError("Données du compte, du contrat ou change périmés")
        fixed = self.fixed_minimum is not None
        if self.hypothetical and (not fixed or account.environment != "SIMULATION"):
            raise ValueError("Minimum hypothétique · simulation uniquement, preuve requise")
        if fixed and (
            self.size_step is not None or number(self.fixed_minimum) != number(self.min_size)
        ):
            raise ValueError("Minimum fixe différent du minimum attesté ou pas contradictoire")
        unknown = []
        values = {}
        for f in fields(self):
            if not f.type.startswith("Decimal"):
                continue
            value = getattr(self, f.name)
            if value is None and f.name in {"max_size", "stop_slippage", "fixed_minimum"}:
                continue
            if fixed and f.name == "size_step":
                continue
            if value is None:
                unknown.append(f.name)
                continue
            try:
                value = number(value)
            except ValueError as exc:
                raise ValueError(f"Donnée inconnue · {f.name}") from exc
            if (
                value < 0
                or value == 0
                and f.name
                in {"fx", "point_value", "min_size", "size_step", "price_step", "margin_per_unit"}
            ):
                raise ValueError(f"Valeur invalide · {f.name}")
            values[f.name] = value
        if unknown:
            raise ValueError("Donnée inconnue · " + " · ".join(unknown))
        if self.financing_events:
            if (
                at is None
                or self.holding_until is None
                or timestamp(self.holding_until) <= timestamp(at)
            ):
                raise ValueError("Durée ou échéance du financement inconnue")
            for due, fee in self.financing_events:
                if timestamp(at) < timestamp(due) <= timestamp(self.holding_until):
                    if number(fee) < 0:
                        raise ValueError("Financement invalide")
                    values["financing"] += number(fee)
        return replace(self, **values)


@dataclass(frozen=True)
class Ticket:
    reasons: tuple[str, ...]
    budget: Decimal
    entry: Decimal | None = None
    size: Decimal = ZERO
    max_entry: Decimal | None = None
    gross: Decimal | None = None
    net: Decimal | None = None
    risk: Decimal | None = None
    ratio: Decimal | None = None
    cost: Decimal | None = None
    stop_cost: Decimal | None = None
    cost_fraction: Decimal | None = None
    break_even: Decimal | None = None
    spread: Decimal | None = None
    spread_cost: Decimal | None = None
    slippage_cost: Decimal | None = None
    stop_slippage_cost: Decimal | None = None
    commission_open: Decimal | None = None
    commission_close: Decimal | None = None
    financing: Decimal | None = None
    conversion: Decimal | None = None
    other: Decimal | None = None
    target_extra: Decimal | None = None
    stop_extra: Decimal | None = None
    margin: Decimal | None = None
    minimum_risk: Decimal | None = None
    adverse_risk: Decimal | None = None
    profile_version: str = ""
    currency: str = ""
    epic: str = ""
    as_of: datetime | None = None
    guaranteed: bool = False
    terms_version: str = ""

    @property
    def ok(self) -> bool:
        return not self.reasons and self.size > 0 and self.risk is not None

    def refused(self, *reasons: str) -> Ticket:
        return replace(self, reasons=(*self.reasons, *reasons))


def _fmt(value: Decimal) -> str:
    return format(value.normalize(), "f")


def ticket(
    account: Account,
    terms: Terms,
    side: str,
    bid: Decimal,
    ask: Decimal,
    stop: Decimal,
    target: Decimal,
    bound: Decimal,
    *,
    profile: Profile = _DEFAULT,
    size: Decimal | None = None,
    at: datetime | None = None,
    underlying: str = "",
) -> Ticket:
    """Pure preview. A preview never reserves capacity or authorizes an order."""
    return _ticket(
        account,
        profile,
        budget(account, profile, underlying=underlying),
        terms,
        side,
        bid,
        ask,
        stop,
        target,
        bound,
        size,
        at,
    )


def _ticket(
    account: Account,
    profile: Profile,
    limits: Budget,
    terms: Terms,
    side: str,
    bid: Decimal,
    ask: Decimal,
    stop: Decimal,
    target: Decimal,
    bound: Decimal,
    size: Decimal | None,
    at: datetime | None,
) -> Ticket:
    base = Ticket(
        limits.reasons,
        limits.remaining,
        profile_version=profile.version,
        currency=account.currency,
        epic=terms.epic,
        as_of=at,
        guaranteed=terms.guaranteed,
        terms_version=terms.version,
    )
    try:
        if side not in ("BUY", "SELL"):
            return base.refused("Sens inconnu")
        with localcontext() as context:
            context.prec = 80
            bid, ask, stop, target, bound = map(number, (bid, ask, stop, target, bound))
            if min(bid, ask, stop, target, bound) <= 0 or ask < bid:
                return base.refused("Prix invalides ou inversés")
            t = terms.checked(side, account, at)
            if t.fixed_minimum is not None and t.fixed_profile != profile.version:
                return base.refused("Profil modifié · confirmer le minimum fixe dans Préparation")
            tick = t.price_step
            sign = 1 if side == "BUY" else -1
            entry = ask if sign == 1 else bid
            span = sign * (target - stop)
            spread = ask - bid
            base = replace(base, entry=entry, spread=spread)
            if span < t.min_stop + t.min_limit or span <= 0:
                return base.refused(
                    f"Géométrie impossible · {_fmt(span)} points pour minima "
                    f"{_fmt(t.min_stop)} + {_fmt(t.min_limit)}"
                )
            if any(price % tick for price in (bid, ask, stop, target)):
                return base.refused(f"Prix hors pas · {_fmt(tick)}")
            if t.fixed_minimum is not None:
                if size is not None and number(size) != t.min_size:
                    return base.refused(f"Quantité fixe · minimum uniquement {t.min_size}")
                size = t.min_size
            elif size is not None:
                size = number(size)
                if size < t.min_size or (size - t.min_size) % t.size_step:
                    return base.refused(
                        f"Taille hors pas · minimum {t.min_size}, pas {t.size_step}"
                    )
            return _price(base, limits, t, profile, sign, entry, spread, stop, target, bound, size)
    except (ValueError, ArithmeticError) as exc:
        return base.refused(f"Calcul indisponible · {exc}")


def _price(
    base: Ticket,
    limits: Budget,
    t: Terms,
    p: Profile,
    sign: int,
    entry: Decimal,
    spread: Decimal,
    stop: Decimal,
    target: Decimal,
    bound: Decimal,
    requested: Decimal | None,
) -> Ticket:
    """Search the tradable lattice in integer ticks and size steps.

    Distance increases from stop toward target for both sides. At a fixed spread
    and holding period, loss grows with distance and size, while per-unit fees
    cannot increase with size. Hence the largest affordable size determines
    feasibility, also for minimum commissions.
    """
    tick, minimum, step = t.price_step, t.min_size, t.size_step
    span = sign * (target - stop)
    distance = sign * (entry - stop)
    point = t.point_value * t.fx
    stop_slip = t.slippage if t.stop_slippage is None else t.stop_slippage
    extras = t.financing + t.conversion + t.other
    profit_fees = extras + t.target_extra + t.slippage * point
    loss_fees = extras + t.stop_extra + stop_slip * point
    capacity = max(ZERO, limits.margin_available) / t.margin_per_unit
    if t.max_size is not None:
        capacity = min(capacity, t.max_size)
    if step is None:
        # The fixed size is priced by the requested-quantity path below.
        steps = 0 if capacity >= minimum else -1
    else:
        steps = int((capacity - minimum) // step) if capacity >= minimum else -1

    def loss(q: Decimal, d: Decimal) -> Decimal:
        return (
            q * (d * point + loss_fees)
            + max(t.min_commission_open, q * t.commission_open)
            + max(t.min_commission_close, q * t.commission_close)
        )

    def affordable(d: Decimal) -> Decimal:
        if steps < 0 or d <= 0:
            return ZERO
        if requested is not None:
            if requested <= capacity and loss(requested, d) <= limits.remaining:
                return requested
            return ZERO
        low, high = -1, steps + 1
        while high - low > 1:
            mid = (low + high) // 2
            q = minimum + step * mid
            if loss(q, d) <= limits.remaining:
                low = mid
            else:
                high = mid
        return minimum + low * step if low >= 0 else ZERO

    def eligible(d: Decimal) -> bool:
        q = affordable(d)
        if q <= 0:
            return False
        risk = loss(q, d)
        gross = (span - d + spread) * point * q
        net = span * point * q - risk + (loss_fees - profit_fees) * q
        return (
            net > 0
            and risk > 0
            and gross > 0
            and net >= risk * p.min_net_reward_to_risk
            and gross - net <= gross * p.max_target_cost_fraction_of_gross
        )

    min_distance = spread + max(t.min_stop, tick)
    limit_distance = max(t.min_limit, tick)
    lo = int((min_distance / tick).to_integral_value(rounding=ROUND_CEILING)) - 1
    hi = int(min(sign * (bound - stop), span - limit_distance) // tick) + 1
    first = lo + 1
    while hi - lo > 1:
        mid = (hi + lo) // 2
        if eligible(mid * tick):
            lo = mid
        else:
            hi = mid
    acceptable = stop + sign * lo * tick if lo >= first else None

    reasons = list(base.reasons)
    if distance < min_distance or span - distance < limit_distance:
        reasons.append(
            f"Distances IG · stop {_fmt(distance - spread)}/{t.min_stop}, "
            f"limite {_fmt(span - distance)}/{t.min_limit}"
        )
    if sign * (entry - bound) > 0:
        reasons.append(f"Prix hors plan · {_fmt(entry)} pour borne {_fmt(bound)}")
    q = affordable(distance)
    min_risk = loss(minimum, distance)
    if q <= 0:
        candidate = requested if requested is not None else minimum
        if t.max_size is not None and candidate > t.max_size:
            reasons.append(f"Taille au-delà du maximum · {candidate}/{t.max_size}")
        if limits.trade and candidate * t.margin_per_unit > limits.margin_available:
            reasons.append(
                f"Couverture insuffisante · {candidate * t.margin_per_unit} "
                f"pour {limits.margin_available} disponibles"
            )
        if not limits.ok:
            # A missing baseline or an exhausted cap says nothing about the minimum.
            return replace(base, reasons=tuple(reasons), minimum_risk=min_risk)
        if min_risk > limits.remaining:
            reasons.append(
                f"Minimum trop risqué · perte {_fmt(min_risk)}, "
                f"budget {_fmt(limits.remaining)} {base.currency}"
            )
        elif requested is not None and loss(requested, distance) > limits.remaining:
            reasons.append(f"Risque {loss(requested, distance)} > budget {limits.remaining}")
        if not reasons:
            reasons.append("Aucune taille admissible")
        return replace(base, reasons=tuple(reasons), minimum_risk=min_risk, max_entry=acceptable)

    k = q * point
    gross = (span - distance + spread) * k
    open_fee = max(t.min_commission_open, q * t.commission_open)
    close_fee = max(t.min_commission_close, q * t.commission_close)
    net = (span - distance) * k - q * profit_fees - open_fee - close_fee
    risk = loss(q, distance)
    cost = gross - net
    if min(gross, net, risk) <= 0:
        reasons.append(f"Brut, net ou risque non positif · {gross}, {net}, {risk}")
    else:
        if net < risk * p.min_net_reward_to_risk:
            label = "ASK maximal" if sign == 1 else "BID minimal"
            detail = f"{_fmt(net)}/{_fmt(risk)} < {p.min_net_reward_to_risk}"
            if acceptable is not None:
                detail = f"{label} admissible {_fmt(acceptable)} avec ces hypothèses · {detail}"
            reasons.append(f"Ratio net insuffisant · {detail}")
        if cost > gross * p.max_target_cost_fraction_of_gross:
            reasons.append(
                f"Frais excessifs · {_fmt(cost)}/{_fmt(gross)} > "
                f"{_fmt(100 * p.max_target_cost_fraction_of_gross)} %"
            )
    return replace(
        base,
        reasons=tuple(reasons),
        size=q,
        max_entry=acceptable,
        gross=gross,
        net=net,
        risk=risk,
        ratio=net / risk if risk > 0 else None,
        cost=cost,
        stop_cost=risk - (distance - spread) * k,
        cost_fraction=cost / gross if gross > 0 else None,
        break_even=risk / (net + risk) if net > 0 and risk > 0 else None,
        spread_cost=spread * k,
        slippage_cost=t.slippage * k,
        stop_slippage_cost=stop_slip * k,
        commission_open=open_fee,
        commission_close=close_fee,
        financing=t.financing * q,
        conversion=t.conversion * q,
        other=t.other * q,
        target_extra=t.target_extra * q,
        stop_extra=t.stop_extra * q,
        margin=q * t.margin_per_unit,
        minimum_risk=min_risk,
        adverse_risk=risk + stop_slip * k,
    )


def _fingerprint(*facts: object) -> str:
    return hashlib.sha256(json.dumps(facts, default=str, sort_keys=True).encode()).hexdigest()


class RiskBook(Ledger):
    """Single financial owner for both manual and automated DEMO, isolated simulation."""

    def abandon_quote(self, key: str, at: datetime, cause: str) -> bool:
        """Only an unclaimed reservation can be tied to a new quote, once."""
        with self._transaction():
            order = self._order(key)
            if (
                not order or order.state != "RESERVED" or order.native or order.manual
                or order.filled or order.released or order.incident
                or cause not in ("PRICE", "FX", "PRICE_FX")
            ):
                return False
            order.released = True
            order.state = "REPRICE"
            self._record(order, at, "REPRICE", details={"cause": cause})
            return True

    def quote(
        self,
        account: Account,
        terms: Terms,
        side: str,
        bid: Decimal,
        ask: Decimal,
        stop: Decimal,
        target: Decimal,
        bound: Decimal,
        *,
        underlying: str,
        at: datetime,
        size: Decimal | None = None,
    ) -> Ticket:
        with self._transaction():
            profile = self._profile(account.scope)
            limits = self._observe(account, at, underlying, profile)
            return _ticket(
                account,
                profile,
                limits,
                terms,
                side,
                bid,
                ask,
                stop,
                target,
                bound,
                size,
                at,
            )

    def reserve(
        self,
        key: str,
        idea: str,
        account: Account,
        terms: Terms,
        side: str,
        bid: Decimal,
        ask: Decimal,
        stop: Decimal,
        target: Decimal,
        bound: Decimal,
        *,
        underlying: str,
        at: datetime,
        size: Decimal | None = None,
        native: bool = False,
        revision: str = "",
        retry_reason: str = "",
        retry_of: str = "",
        manual: ManualLink | None = None,
    ) -> Ticket:
        with self._transaction() as db:
            scope = account.scope
            profile = self._profile(scope)
            limits = self._observe(account, at, underlying, profile)
            result = _ticket(
                account,
                profile,
                limits,
                terms,
                side,
                bid,
                ask,
                stop,
                target,
                bound,
                size,
                at,
            )
            if not all(isinstance(s, str) and s.strip() for s in (idea, key, underlying)):
                return result.refused("Identité, idée ou sous-jacent absent")
            if self._order(key):
                return result.refused("Tentative déjà enregistrée")
            previous = db.execute(
                "SELECT body FROM protection_orders WHERE scope=? AND idea=?", (scope, idea)
            ).fetchall()
            if retry_of:
                # Atomic link to a single, definitively abandoned attempt.
                # No free-text explanation can substitute for the recorded proof.
                old = self._order(retry_of)
                proof = db.execute(
                    "SELECT body FROM protection_log WHERE scope=? AND ref=? AND kind='RESERVE'",
                    (scope, retry_of),
                ).fetchone()
                if (
                    len(previous) != 1 or not revision or not proof or not old
                    or old.state != "REPRICE" or not old.released or native or manual
                    or (old.scope, old.idea, old.underlying, old.side)
                    != (scope, idea, underlying, side)
                    or json.loads(proof[0])["details"]["revision"] != revision
                ):
                    return result.refused("Reprise sans preuve ou déjà consommée")
                retry_reason = "Cotation réévaluée avant émission"
            for (raw,) in previous:
                old = Commitment.read(raw)
                if (
                    old.filled or old.pending or old.incident or not retry_reason.strip()
                    or (old.state == "REPRICE" and old.key != retry_of)
                ):
                    return result.refused("Idée déjà engagée ou réémission non justifiée")
            if not result.ok:
                self._log(scope, at, "REFUSAL", asdict(result), key)
                return result
            fingerprint = _fingerprint(
                profile.version,
                scope,
                revision,
                underlying,
                asdict(terms),
                side,
                stop,
                target,
                bound,
                result.size,
                bid,
                ask,
            )
            order = Commitment(
                key,
                scope,
                idea,
                underlying,
                fingerprint,
                side,
                result.entry,
                result.size,
                result.risk,
                result.margin,
                native,
                timestamp(at),
                manual=manual,
            )
            self._record(
                order,
                at,
                "RESERVE",
                details={
                    "revision": revision,
                    "ticket": asdict(result),
                    "retry_reason": retry_reason,
                    "retry_of": retry_of,
                },
            )
            return result

    def recheck(
        self,
        key: str,
        account: Account,
        terms: Terms,
        side: str,
        bid: Decimal,
        ask: Decimal,
        stop: Decimal,
        target: Decimal,
        bound: Decimal,
        *,
        underlying: str,
        at: datetime,
        size: Decimal | None = None,
        revision: str = "",
    ) -> Ticket:
        """One-shot claim. A crash after this commit is an unknown broker outcome."""
        with self._transaction():
            scope = account.scope
            profile = self._profile(scope)
            order = self._order(key)
            if not order or order.scope != scope or order.state != "RESERVED":
                return Ticket(("Réservation absente, périmée ou déjà transmise",), ZERO)
            limits = self._observe(account, at, underlying, profile, exclude=key)
            size = order.size if size is None else size
            result = _ticket(
                account,
                profile,
                limits,
                terms,
                side,
                bid,
                ask,
                stop,
                target,
                bound,
                size,
                at,
            )
            fingerprint = _fingerprint(
                profile.version,
                scope,
                revision,
                underlying,
                asdict(terms),
                side,
                stop,
                target,
                bound,
                result.size,
                bid,
                ask,
            )
            if fingerprint != order.fingerprint or result.risk != order.risk:
                result = result.refused("Autorisation périmée · contrat, prix, change ou révision")
            if result.ok:
                order.state = "SENT"
            else:
                order.released = True
                order.state = "ABORTED"
            self._record(order, at, order.state, details=asdict(result))
            return result

    def _transition(self, key: str, at: datetime, state: str) -> None:
        with self._transaction():
            order = self._order(key)
            if not order or (not order.pending and not (order.live and state == "UNKNOWN")):
                raise ValueError("Ordre non engagé")
            if state == order.state:
                return
            if state in ("PENDING", "CANCELLING") and not order.native:
                raise ValueError("Ordre natif requis")
            if state == "CANCELLING" and order.state != "PENDING":
                raise ValueError("Ordre natif à rapprocher avant annulation")
            if order.state == "RESERVED" and state != "UNKNOWN":
                raise ValueError("Réservation non transmise")
            order.state = state
            self._record(order, at, state)

    def uncertain(self, key: str, at: datetime) -> None:
        self._transition(key, at, "UNKNOWN")

    def pending(self, key: str, at: datetime) -> None:
        self._transition(key, at, "PENDING")

    def cancel_requested(self, key: str, at: datetime) -> None:
        self._transition(key, at, "CANCELLING")

    def release(self, key: str, at: datetime, *, confirmed: bool = True) -> bool:
        """Release only a definitively unfilled remainder. Never close an open fill."""
        with self._transaction():
            order = self._order(key)
            if not order or not order.pending or confirmed is not True:
                return False
            order.released = True
            order.state = "OPEN" if order.live else "CLOSED" if order.filled else "RELEASED"
            self._record(order, at, "RELEASE")
            if order.filled and not order.live:
                self._result(order.scope, order.key, order.net, at)
            return True

    def fill(
        self,
        key: str,
        event_id: str,
        quantity: Decimal,
        at: datetime,
        *,
        protected: bool = True,
        price: Decimal | None = None,
        execution_risk: Decimal | None = None,
    ) -> bool:
        quantity = number(quantity)
        price = number(price) if price is not None else None
        details = {"quantity": quantity, "price": price}
        if execution_risk is not None:
            details["execution_risk"] = number(execution_risk)
        with self._transaction():
            order = self._event(key, "FILL", event_id, details)
            if order is None:
                return False
            if quantity <= 0 or order.filled + quantity > order.size:
                raise ValueError("Quantité exécutée incohérente")
            if price is not None and (
                (price - order.entry) * (1 if order.side == "BUY" else -1) > 0
            ):
                order.incident = "Exécution défavorable · rapprochement des protections requis"
            if order.released or order.state == "RESERVED":
                order.incident = "Exécution inattendue · rapprochement requis"
            if execution_risk is not None:
                if price is None or quantity != order.size or execution_risk < 0:
                    raise ValueError("Risque d’exécution incohérent")
                order.entry, order.risk = price, execution_risk
            order.protected = order.protected and protected is True
            order.first_fill = order.first_fill or timestamp(at)
            order.filled += quantity
            if not order.pending:
                order.state = "OPEN"
            elif order.state != "CANCELLING":
                order.state = "PENDING" if order.native else "UNKNOWN"
            self._record(order, at, "FILL", event_id, details)
            return True

    def protect(self, key: str, at: datetime, *, confirmed: bool = True) -> None:
        with self._transaction():
            order = self._order(key)
            if not order or not order.live:
                raise ValueError("Position à rapprocher")
            order.protected = confirmed is True
            if order.protected:
                order.incident = ""
                if not order.pending:
                    order.state = "OPEN"
            self._record(order, at, "PROTECTION")

    def close_position(
        self,
        key: str,
        event_id: str,
        quantity: Decimal,
        net: Decimal | None,
        at: datetime,
    ) -> bool:
        """Incremental reconciled net, including all fees. Unknown amounts stay unknown."""
        quantity = number(quantity)
        net = number(net) if net is not None else None
        details = {"quantity": quantity, "net": net}
        with self._transaction():
            order = self._event(key, "CLOSE", event_id, details)
            if order is None:
                return False
            if quantity <= 0 or quantity > order.live:
                raise ValueError("Quantité clôturée incohérente")
            order.closed += quantity
            order.net = order.net + net if order.net is not None and net is not None else None
            if not order.live and not order.pending:
                order.state = "CLOSED"
                order.incident = ""
                self._result(order.scope, key, order.net, at)
            self._record(order, at, "CLOSE", event_id, details)
            return True


@dataclass(frozen=True)
class ExitPolicy:
    end: datetime | None = None
    review_at: datetime | None = None
    breakeven_after: Decimal | None = None
    trail: Decimal | None = None
    min_stop: Decimal = ZERO
    price_step: Decimal | None = None


@dataclass(frozen=True)
class Management:
    action: str
    reason: str
    stop: Decimal | None = None


def manage_position(
    side: str,
    entry: Decimal,
    stop: Decimal | None,
    target: Decimal | None,
    bid: Decimal,
    ask: Decimal,
    at: datetime,
    *,
    policy: ExitPolicy = ExitPolicy(),
    external: bool = False,
    invalidated: bool = False,
    reviewed: bool = False,
    fresh: bool = True,
) -> Management:
    """Proposal only. Broker confirms protection and exit separately, even in suspension."""
    if external:
        return Management("ALERT", "Position externe · gestion manuelle")
    if side not in ("BUY", "SELL"):
        return Management("ALERT", "Sens inconnu")
    try:
        if policy.end is not None and timestamp(at) >= timestamp(policy.end):
            return Management("CLOSE", "Fin de séance")
        if invalidated:
            return Management("CLOSE", "Scénario invalidé")
        if stop is None or target is None:
            return Management("ALERT", "Protections manquantes")
        if fresh is not True:
            return Management("ALERT", "Cotation périmée")
        entry, stop, target, bid, ask = map(number, (entry, stop, target, bid, ask))
        if min(entry, stop, target, bid, ask) <= 0 or bid > ask:
            raise ValueError("Prix invalides")
        mark, sign = (bid, 1) if side == "BUY" else (ask, -1)
        if (mark - stop) * sign <= 0 or (mark - target) * sign >= 0:
            return Management("ALERT", "Stop ou cible atteint · vérifier l'exécution chez IG")
        if policy.review_at and not reviewed and timestamp(at) >= timestamp(policy.review_at):
            return Management("REVIEW", "Réexamen du scénario requis")
        candidate = sign * stop
        if policy.breakeven_after is not None:
            threshold = number(policy.breakeven_after)
            if threshold < 0:
                raise ValueError("Seuil de sécurisation négatif")
            if sign * (mark - entry) >= threshold:
                candidate = max(candidate, sign * entry)
        if policy.trail is not None:
            if number(policy.trail) <= 0:
                raise ValueError("Distance de suivi invalide")
            candidate = max(candidate, sign * mark - number(policy.trail))
        if candidate > sign * stop:
            step = number(policy.price_step)
            if step <= 0 or number(policy.min_stop) < 0:
                raise ValueError("Pas ou distance de protection invalide")
            candidate = (candidate / step).to_integral_value(rounding="ROUND_FLOOR") * step
            if candidate > sign * stop and sign * mark - candidate >= max(
                step, number(policy.min_stop)
            ):
                return Management(
                    "TIGHTEN", "Resserrer le stop après confirmation", candidate * sign
                )
        return Management("HOLD", "Surveillance des protections", stop)
    except (ArithmeticError, ValueError) as exc:
        return Management("ALERT", f"Gestion interrompue · {exc}")
