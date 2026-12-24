"""Découpage, disponibilité et sensibilités du rejeu local. Pas de service externe."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from .capital import PARIS, number, timestamp
from .health import Event, _safe
from .risk import Terms

D = Decimal


@dataclass(frozen=True)
class Fact:
    key: str
    kind: str
    at: datetime
    received: datetime
    value: object
    confirmed: datetime | None = None
    archived: datetime | None = None

    @property
    def available(self):
        for t in (self.at, self.received, self.confirmed, self.archived):
            if t:
                timestamp(t)
        if self.kind == "calendar":
            return self.received
        if self.kind == "level" and self.confirmed is None:
            return None
        if self.kind == "advice" and self.archived is None:
            return None
        return max(t for t in (self.at, self.received, self.confirmed, self.archived) if t)


def known(facts: Iterable[Fact], at: datetime):
    """Calendrier connu, clôtures reçues et dernière révision disponible à la décision."""
    timestamp(at)
    latest = {}
    for f in facts:
        key = (f.kind, f.key)
        when = f.available
        if when and when <= at:
            prior = latest.get(key)
            if not prior or when > prior.available:
                latest[key] = f
            elif when == prior.available and f != prior:
                raise ValueError("Versions simultanées contradictoires")
    return latest


@dataclass(frozen=True)
class Sample:
    key: str
    decision: datetime
    resolved: datetime
    outcome: Decimal
    inputs: tuple[Fact, ...] = ()
    synthetic: bool = False

    def __post_init__(self):
        timestamp(self.decision)
        timestamp(self.resolved)
        number(self.outcome)
        if self.resolved <= self.decision or any(
            not f.available or f.available > self.decision for f in self.inputs
        ):
            raise ValueError("Chronologie invalide ou donnée future")

    @property
    def day(self):
        return self.decision.astimezone(PARIS).date()


@dataclass(frozen=True)
class Fold:
    train: tuple[Sample, ...]
    validation: tuple[Sample, ...]
    purged: tuple[str, ...]
    start: date
    boundary: date
    end: date


def walk_forward(
    samples: Iterable[Sample],
    *,
    start: date,
    train_days: int,
    validate_days: int,
    step_days: int,
    holdout: date,
    end: date,
):
    """Fenêtres civiles [début, fin[. La dernière période n'entre dans aucun réglage."""
    source = sorted(samples, key=lambda r: r.decision)
    if (
        min(train_days, validate_days, step_days) <= 0
        or not start < holdout < end
        or len({r.synthetic for r in source}) != 1
        or len({r.key for r in source}) != len(source)
    ):
        raise ValueError("Périodes, identifiants ou provenances invalides")
    folds = []
    left = start
    while left + timedelta(days=train_days + validate_days) <= holdout:
        limit = left + timedelta(days=train_days)
        right = limit + timedelta(days=validate_days)
        learn, check, purged = [], [], []
        for row in source:
            if left <= row.day < right:
                cutoff = limit if row.day < limit else right
                if row.resolved.astimezone(PARIS).date() >= cutoff:
                    purged.append(row.key)
                else:
                    (learn if row.day < limit else check).append(row)
        folds.append(Fold(tuple(learn), tuple(check), tuple(purged), left, limit, right))
        left += timedelta(days=step_days)
    if not folds:
        raise ValueError("Historique insuffisant pour une fenêtre")
    reserved = tuple(
        r for r in source if holdout <= r.day < end and r.resolved.astimezone(PARIS).date() < end
    )
    return tuple(folds), reserved


def trials(
    folds: tuple[Fold, ...], *, version: str, candidates: dict[str, Callable], evaluate: Callable
):
    """Conserve les échecs et les paramètres sérialisés avant évaluation."""
    for fold in folds:
        for name, fit in candidates.items():
            settings = None
            try:
                if not fold.train or not fold.validation:
                    raise ValueError("Fenêtre incomplète")
                settings = json.dumps(_safe(fit(fold.train)), sort_keys=True, allow_nan=False)
                result = evaluate(json.loads(settings), fold.validation)
                error = ""
            except (ArithmeticError, ValueError, TypeError) as exc:
                result, error = None, type(exc).__name__
            yield dict(
                version=version,
                method=name,
                start=fold.start.isoformat(),
                boundary=fold.boundary.isoformat(),
                end=fold.end.isoformat(),
                settings=settings,
                result=result,
                error=error,
                purged=fold.purged,
            )


@dataclass(frozen=True)
class PriceRange:
    start: datetime
    end: datetime
    low: Decimal
    high: Decimal
    received: datetime

    def __post_init__(self):
        for at in (self.start, self.end, self.received):
            timestamp(at)
        if not self.start < self.end <= self.received or not 0 < number(self.low) <= number(
            self.high
        ):
            raise ValueError("Bougie non clôturée ou incohérente")


def resolve(
    side: str, stop: Decimal, target: Decimal, bar: PriceRange, finer: tuple[PriceRange, ...] = ()
):
    """Résolution conservatrice, jamais de priorité implicite à la cible."""
    if side not in {"BUY", "SELL"} or (target - stop) * (1 if side == "BUY" else -1) <= 0:
        raise ValueError("Géométrie invalide")

    def touched(b):
        loss = b.low <= stop if side == "BUY" else b.high >= stop
        gain = b.high >= target if side == "BUY" else b.low <= target
        if loss and gain:
            return "ambigu", stop, target
        if loss:
            return "stop", stop, None
        if gain:
            return "cible", target, None
        return "en cours", None, None

    result = touched(bar)
    if result[0] == "ambigu":
        cursor = bar.start
        for b in sorted(finer, key=lambda r: r.start):
            if (
                b.start != cursor
                or b.end > bar.end
                or b.received > bar.received
                or b.low < bar.low
                or b.high > bar.high
            ):
                break
            earlier = touched(b)
            if earlier[0] != "en cours":
                return earlier
            cursor = b.end
    return result


def stressed(terms: Terms, factor: Decimal) -> Terms:
    """Scénario de coûts majorés, le spread observé reste dans BID/ASK."""
    k = number(factor)
    if k < 1:
        raise ValueError("Le scénario doit conserver ou majorer les coûts")
    fields = (
        "slippage",
        "commission_open",
        "commission_close",
        "financing",
        "conversion",
        "other",
        "min_commission_open",
        "min_commission_close",
        "stop_extra",
        "target_extra",
        "stop_slippage",
    )
    return replace(
        terms,
        **{f: number(getattr(terms, f)) * k for f in fields if getattr(terms, f) is not None},
        financing_events=tuple((d, number(v) * k) for d, v in terms.financing_events),
    )


def execution_differences(simulated: Iterable[Event], demo: Iterable[Event]):
    """Repères exacts fournis par la chaîne de décision, sans appariement au plus proche."""

    def grouped(rows):
        result = {}
        for e in rows:
            if e.kind == "fill" and e.data.get("decision_id"):
                key = (e.data["decision_id"], e.data["epic"], e.data["side"], e.data["opening"])
                result.setdefault(key, []).append(e)
        return result

    expected, actual = grouped(simulated), grouped(demo)
    for k in sorted(expected.keys() | actual.keys()):
        left, right = expected.get(k, []), actual.get(k, [])
        report = {
            "key": hashlib.sha256(str(k).encode()).hexdigest(),
            "fills": (len(left), len(right)),
            "epic": k[1],
            "side": k[2],
            "opening": k[3],
            "simulated_at": left[0].at if left else None,
            "actual_at": right[0].at if right else None,
        }
        if left and right:

            def mean(rows):
                q = sum(number(e.data["quantity"]) for e in rows)
                price = sum(number(e.data["price"]) * number(e.data["quantity"]) for e in rows)
                return q, price / q

            q, p = mean(left)
            r, a = mean(right)
            pnl = None

            def net(e):
                return e.data.get("net_eur", e.data.get("net"))

            if all(net(e) is not None for e in left + right):
                pnl = sum(number(net(e)) for e in right) - sum(number(net(e)) for e in left)
            report.update(price=a - p, quantity=r - q, delay=right[0].at - left[0].at, net_eur=pnl)
        else:
            report["reason"] = "Remplissage absent ou non rapproché"
        yield report
