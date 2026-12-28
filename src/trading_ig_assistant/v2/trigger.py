"""Automate d'une révision. Aucune écoute réseau ou lecture d'horloge ici."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .analysis import Condition, Plan

PERIODS = {"M5": 5, "M15": 15, "H1": 60, "H4": 240}


@dataclass(frozen=True, slots=True)
class Event:
    epic: str
    at: datetime
    received: datetime
    bid: Decimal | None = None
    ask: Decimal | None = None
    frame: str = "TICK"
    published: str = ""
    reviewed: bool = False
    tradeable: bool = True

    def valid(self, now):
        if any(t.utcoffset() is None for t in (self.at, self.received, now)):
            return False
        if not self.at <= self.received <= now:
            return False
        if self.frame == "EVENT":
            return bool(self.published)
        if self.frame not in PERIODS and self.frame != "TICK":
            return False
        if self.frame in PERIODS and (
            self.at.second
            or self.at.microsecond
            or int(self.at.timestamp()) % (60 * PERIODS[self.frame])
        ):
            return False
        if any(p is not None and (not p.is_finite() or p <= 0) for p in (self.bid, self.ask)):
            return False
        return self.bid is not None and (
            self.bid <= self.ask if self.ask is not None else self.frame != "TICK"
        )

    def fresh(self, now):
        return (
            self.frame == "TICK"
            and self.valid(now)
            and self.tradeable
            and now - self.at <= timedelta(seconds=5)
        )


def test_price(condition: Condition, event: Event) -> bool | None:
    if condition.kind == "EVENT":
        if event.frame != "EVENT":
            return None
        return event.reviewed and event.published == condition.event_id
    if condition.kind == "CLOSE":
        if event.frame not in PERIODS or condition.timeframe != event.frame:
            return None
    elif condition.kind not in {"TOUCH", "ZONE", "NOW"} or event.frame != "TICK":
        return None
    if condition.kind == "NOW":
        return True
    p = {"BID": event.bid, "ASK": event.ask}.get(condition.side)
    if p is None:
        return None
    t = condition.threshold
    match condition.operator:
        case ">":
            return p > t
        case "<":
            return p < t
        case ">=":
            return p >= t
        case "<=":
            return p <= t
        case "BETWEEN":
            return condition.upper is not None and t <= p <= condition.upper
    return False


def condition_text(c: Condition):
    if c.kind == "EVENT":
        return f"Publication vérifiée et réexamen · {c.event_id}"
    if c.kind == "NOW":
        return "Contrôle sur le prochain prix"
    prefix = f"{c.count} clôture(s) {c.timeframe}" if c.kind == "CLOSE" else "Passage"
    value = (
        f"entre {c.threshold} et {c.upper}"
        if c.operator == "BETWEEN"
        else (f"{c.operator} {c.threshold}")
    )
    return f"{prefix} {c.side} {value}"


@dataclass
class Watch:
    plan: Plan
    armed: datetime
    index: int = 0
    counts: dict[int, int] = field(default_factory=dict)
    previous: dict[int, datetime] = field(default_factory=dict)
    latest: dict[str, datetime] = field(default_factory=dict)
    completed: datetime | None = None
    last_step: datetime | None = None
    state: str = "En attente"
    reason: str = "Attendre la confirmation"
    ended: bool = False
    suspended: bool = False
    m5: bool = False

    @property
    def progress(self):
        return " · ".join(
            f"{condition_text(c)}  {self.counts.get(i, 0)}/{c.count}"
            for i, c in enumerate(self.plan.steps)
        )

    def stop(self, reason):
        self.ended = True
        self.reason = reason
        self.state = "Terminé"

    def reset(self, at, reason, *, suspend=False):
        if not self.ended:
            self.armed = at
            self.index = 0
            self.latest.clear()
            self.previous.clear()
            self.counts.clear()
            self.completed = self.last_step = None
            self.m5 = False
            self.reason = reason
            self.suspended = suspend
            self.state = "Suspendu" if suspend else "En attente"

    def check_time(self, at):
        p = self.plan
        if self.ended:
            return False
        if at >= min(p.expires_at, p.advice_until, p.thesis_until):
            self.stop("Échéance atteinte · nouvel avis requis")
            return False
        return not self.suspended and at >= p.valid_from

    def advance(self, event: Event, now: datetime) -> bool:
        p = self.plan
        if (
            not self.check_time(now)
            or event.epic != p.epic
            or not event.valid(now)
            or event.at <= max(self.armed, p.valid_from)
            or event.at <= self.latest.get(event.frame, self.armed)
        ):
            return False
        self.latest[event.frame] = event.at
        if not event.tradeable:
            self.reset(now, "Contrat hors ligne · confirmation à renouveler")
            return False
        if event.frame == "TICK" and not event.fresh(now):
            self.reason = "Cotation périmée"
            return False
        if test_price(p.invalidation, event):
            self.stop("Plan invalidé · " + condition_text(p.invalidation))
            return False
        exit_price = event.bid if p.direction == "BUY" else event.ask
        if exit_price is not None and (
            exit_price >= p.target if p.direction == "BUY" else exit_price <= p.target
        ):
            self.stop("Objectif déjà atteint avant entrée")
            return False
        if event.frame == "M5" and now - event.at >= timedelta(minutes=5):
            self.reset(now, "Clôture M5 tardive · nouvelles confirmations requises")
            return False
        if self.completed:
            if event.frame != "TICK" or event.at <= self.completed:
                return False
            if p.scenario_id and p.reconfirm:
                # Ne pas poursuivre une cassure déjà réintégrée à la première cotation.
                side = event.bid if p.steps[-1].side == "BID" else event.ask
                if (
                    side <= p.steps[-1].threshold
                    if p.direction == "BUY"
                    else side >= p.steps[-1].threshold
                ):
                    self.reset(now, "Seuil réintégré · nouvelles clôtures requises")
                    return False
            if event.ask > p.entry if p.direction == "BUY" else event.bid < p.entry:
                self.reason = f"Prix hors plan · borne {p.entry}"
                if p.reconfirm:
                    self.reset(now, self.reason + " · nouvelle confirmation requise")
                return False
            self.state = "Contrôle du ticket"
            self.reason = "Confirmation obtenue"
            return True
        if self.last_step and event.at <= self.last_step:
            return False
        if self.index >= len(p.steps):
            return False
        group = p.steps[self.index].group
        end = self.index + 1
        while group and end < len(p.steps) and p.steps[end].group == group:
            end += 1
        # Conditions simultanées : la preuve doit appartenir au même événement.
        changed = False
        for i in range(self.index, end):
            c = p.steps[i]
            match = test_price(c, event)
            if match is None:
                continue
            changed = True
            if (
                c.kind == "CLOSE"
                and self.previous.get(i)
                and (event.at - self.previous[i] != timedelta(minutes=PERIODS[c.timeframe]))
            ):
                self.counts[i] = 0
            self.previous[i] = event.at
            self.counts[i] = min(c.count, self.counts.get(i, 0) + 1) if match else 0
        if not changed:
            return False
        if not all(
            self.previous.get(i) == event.at and self.counts[i] == p.steps[i].count
            for i in range(self.index, end)
        ):
            self.reason = "Confirmation incomplète · " + condition_text(p.steps[self.index])
            return False
        self.m5 |= event.frame == "M5"
        self.last_step = event.at
        self.index = end
        if end < len(p.steps):
            self.reason = "Étape suivante · " + condition_text(p.steps[end])
            return False
        if p.steps[-1].kind == "TOUCH":
            self.state = "Alerte"
            self.reason = "Contact observé · aucune confirmation M5 ni transmission"
            return False
        self.completed = event.received
        self.reason = "Attendre une cotation fraîche postérieure"
        self.state = "Confirmé"
        return False
