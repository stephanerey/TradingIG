"""Prospective local study. This worker accepts immutable observations only."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from trading_ig_assistant.app.session_journal import SessionJournal
from trading_ig_assistant.services.demo_calendar import Protection
from trading_ig_assistant.services.intraday_money import MoneyEvidence
from trading_ig_assistant.services.session_history import SessionHistory, check_requested_levels
from trading_ig_assistant.services.session_preparation import Preparation, prepare, version
from trading_ig_assistant.services.session_ticket import Ticket, ticket
from trading_ig_assistant.services.session_watch import Context, Quote, Thesis, Watch, advance

if TYPE_CHECKING:
    from trading_ig_assistant.services.session_advice import SessionAdvice, SessionTransmission


@dataclass(frozen=True)
class Review:
    advice: SessionAdvice
    received: datetime
    text: str
    priority: bool
    sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class Observation:
    market: str
    history: SessionHistory
    quote: Quote | None
    evidence: MoneyEvidence | None
    at: datetime
    protections: tuple[Protection, ...] = ()
    calendar: str = ""
    review: Review | None = None
    sent: SessionTransmission | None = None
    issue: str = ""
    interrupted: bool = False
    coverage: bool = False
    event_close: bool = False
    refusal: str = ""
    is_barrier: bool = False
    ko_level: Decimal | None = None


@dataclass(frozen=True)
class SessionView:
    data: Observation
    preparation: Preparation
    watch: Watch | None
    preview: Ticket | None
    notify: bool = False
    message: str = ""

    @property
    def urgent(self):
        return self.data.event_close or bool(
            self.watch
            and not self.watch.terminal
            and (self.watch.count or self.watch.state == "retest")
        )


def context_for(data: Observation, side: str) -> Context:
    # A scheduled window is a precaution. A critical event requires actual publication.
    now = data.at
    for p in sorted(data.protections, key=lambda x: x.kind != "CRITICAL"):
        if (
            p.market == data.market
            and side.lower() in p.sides
            and p.received <= now
            and p.start <= now < p.end
        ):
            if p.kind == "CRITICAL" and p.published and p.published <= p.received:
                return Context(
                    "suspend", "Fait majeur publié · " + p.title, p.key, p.end, p.received
                )
            if p.kind == "SCHEDULED":
                return Context(
                    "suspend", "Fenêtre préventive · " + p.title, p.key, p.end, p.received
                )
    if data.review:
        r, a = data.review, data.review.advice
        if (
            (a.epic, a.expiry) == (data.history.epic, data.history.expiry)
            and r.received <= now
            and (not a.idea or a.idea.side == side or a.action == "suspend")
        ):
            return Context(a.action, a.reason, a.source, a.until, r.received).current(now)
    return Context(
        reason=(
            "Veille sans direction qualifiée"
            if data.coverage
            else "Veille absente ou périmée · technique seule"
        )
    )


def advised_plan(data: Observation) -> Thesis | None:
    r = data.review
    h = data.history
    if not r or r.received > data.at:
        return None
    a = r.advice
    if (
        a.decision != "WATCH"
        or not a.idea
        or a.review <= data.at
        or (a.epic, a.expiry) != (h.epic, h.expiry)
        or a.idea.expires <= data.at
    ):
        return None
    z = next((z for z in h.levels if z.id == a.idea.zone_id), None)
    if (
        not z
        or not z.observed_utc
        or z.observed_utc > r.received
        or (z.low, z.high) != (a.idea.low, a.idea.high)
        or h.basis != a.idea.basis
    ):
        return None
    # A reduced packet may have omitted a nearer local obstacle.
    sign = 1 if a.idea.side == "BUY" else -1
    for other in h.levels:
        if other.role != ("resistance" if sign == 1 else "support"):
            continue
        obstacle = other.low if sign == 1 else other.high
        if sign * a.idea.trigger < sign * obstacle < sign * a.idea.target:
            return None
    return Thesis(
        version(h.epic, h.expiry, z.id + ":gpt", a.idea.side, r.received),
        h.epic,
        created=r.received,
        expiry=h.expiry,
        origin="GPT",
        review=a.review,
        **asdict(a.idea),
    )


def journal_path(path: Path, account: str) -> Path:
    key = hashlib.sha256(account.encode()).hexdigest()[:20]
    return path.with_name(f"seance-v1-{key}.sqlite3")


class SessionBook:
    def __init__(self, path: Path, now: datetime):
        self.path = path
        self.journal = SessionJournal(path)
        self.watches = self.journal.restore(now)
        self.views = {}
        self.measured = {}
        self.last_pulse = {}
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS session_measures("
                "utc TEXT,epic TEXT,version TEXT,event TEXT,detail TEXT)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS by_measure ON session_measures(utc)")
        self.record(now, "", "", "start", {})

    def record(self, at, epic, key, event, details):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute(
                "INSERT INTO session_measures VALUES(?,?,?,?,?)",
                (at.isoformat(), epic, key, event, json.dumps(details, default=str)),
            )

    def interrupt(self, now: datetime, epics=None):
        for epic, w in self.watches.items():
            if not w.terminal and (epics is None or epic in epics):
                paused = advance(w, now, interruption=True)
                self.journal.save(paused, now)
                self.watches[epic] = paused
        self.record(now, "", "", "interrupt", {"epics": sorted(epics or self.watches)})

    def observe(self, data: Observation) -> SessionView:
        h, now = data.history, data.at
        epic = h.epic
        minute = now.replace(second=0, microsecond=0)
        if data.quote and not data.interrupted and self.last_pulse.get(epic) != minute:
            self.record(now, epic, "", "pulse", {"expiry": h.expiry})
            self.last_pulse[epic] = minute
        prior = self.views.get(epic)
        if data.interrupted and not (prior and prior.data.interrupted):
            self.record(now, "", "", "interrupt", {"epics": [epic]})
        fresh_history = not prior or h is not prior.data.history
        if fresh_history:
            sessions = sum(not s.current and bool(s.start) for s in h.sessions)
            coverage = (sessions, h.partial, h.counts, now.date())
            if coverage != self.measured.get(epic):
                self.record(
                    now,
                    epic,
                    "",
                    "coverage",
                    dict(previous=sessions, partial=h.partial, counts=h.counts, expiry=h.expiry),
                )
                self.measured[epic] = coverage
        prev = self.watches.get(epic)
        if prev and prev.thesis.expiry != h.expiry:
            self.interrupt(now, {epic})
            self.watches.pop(epic)
            prev = None
        w = prev
        prep = prior.preparation if prior else Preparation(None, "")
        if fresh_history or (not w and data.quote and (not prior or not prior.data.quote)):
            prep = prepare(h, data.quote, now, getattr(data.evidence, "price_step", None))
        candidate = None
        note = ""
        r = data.review
        new_review = bool(
            r and (not prior or r.received != getattr(prior.data.review, "received", None))
        )
        if new_review:
            if r.advice.decision == "REQUEST_LEVEL":
                found = check_requested_levels(h, r.advice.bar_ids, r.received)
                if found:
                    note = (
                        "Recalcul IG à réception · "
                        + " · ".join(f"{z.id} {z.low}–{z.high}" for z in found)
                        + " · à examiner lors d’une nouvelle analyse"
                    )
                else:
                    note = "Recalcul IG · aucune zone vérifiée sur les bougies citées"
            try:
                candidate = advised_plan(data)
            except (TypeError, ValueError, ArithmeticError):
                note = "Proposition GPT écartée · géométrie ou délai invalide"
            if r.advice.idea and not candidate and not note:
                note = "Niveau GPT absent, expiré ou non vérifié · aucun déclenchement GPT"
        elif not w or w.terminal:
            candidate = prep.plan
        if not candidate and not w:
            candidate = prep.plan
        if (
            not data.interrupted
            and candidate
            and (not w or w.state != "alert")
            and (candidate.origin == "GPT" or data.quote)
        ):
            # Never re-enter an old structure, including after a restart or an exit.
            fresh = (
                not w
                or candidate.version != w.thesis.version
                and (
                    w.state != "suspended"
                    or candidate.origin == "GPT"
                    and candidate.created >= (w.context.until or now)
                )
            )
            if fresh and w and candidate.origin == "GPT":
                # A rephrased review cannot silently move an active threshold or reopen an exit.
                zone = next((z for z in h.levels if z.id == candidate.zone_id), None)
                if w.terminal and w.state != "suspended":
                    fresh = bool(
                        zone
                        and zone.observed_utc > (w.exit_at or w.thesis.created)
                        and zone.id != w.thesis.zone_id
                    )
                elif not w.terminal and w.thesis.origin == "GPT":
                    fresh = (candidate.side, candidate.zone_id, candidate.kind) != (
                        w.thesis.side,
                        w.thesis.zone_id,
                        w.thesis.kind,
                    )
            if fresh and w and w.terminal and candidate.origin == "local":
                z = next((z for z in h.levels if z.id == candidate.zone_id), None)
                fresh = bool(z and z.observed_utc > (w.exit_at or w.thesis.expires))
            if fresh and not self.journal.has_version(epic, candidate.version):
                if w and not w.terminal:
                    self.journal.save(
                        replace(w, state="expired", reason="Remplacé par un avis de séance daté"),
                        now,
                    )
                w = Watch(candidate)
                self.journal.save(w, now, ticket(w, now, quote=data.quote, evidence=data.evidence))
                before = data.quote and candidate.sign * (candidate.trigger - data.quote.bid) > 0
                self.record(
                    now,
                    epic,
                    candidate.version,
                    "plan",
                    dict(
                        before=bool(before),
                        origin=candidate.origin,
                        expiry=h.expiry,
                        side=candidate.side,
                    ),
                )
        if not w and (
            not prior
            or prior.preparation.reason != prep.reason
            or prior.data.issue != data.issue
            or prior.data.refusal != data.refusal
        ):
            self.record(
                now,
                epic,
                "",
                "abstain",
                dict(reason=prep.reason, issue=data.issue, refusal=data.refusal),
            )
        notify = False
        preview = None
        if w:
            ctx = context_for(data, w.thesis.side)
            if not r and not data.coverage and w.context.current(now).action == "strengthen":
                ctx = w.context
            resuming = bool(prior and prior.data.interrupted and not data.interrupted)
            bars = h.bars if fresh_history and not data.interrupted and not resuming else ()
            w = advance(
                w,
                now,
                bars=bars,
                basis=h.basis,
                quote=None if data.interrupted else data.quote,
                context=ctx,
                interruption=resuming
                or data.interrupted
                and not (prior and prior.data.interrupted),
            )
            if w.alerted and prev and prev.alerted and w.thesis == prev.thesis:
                preview = (
                    prior.preview
                    if prior and prior.watch and prior.watch.alerted
                    else (self.journal.frozen_ticket(w))
                )
            else:
                preview = ticket(w, now, quote=data.quote, evidence=data.evidence)
            if w != prev:
                notify = self.journal.save(w, now, preview)
                self.watches[epic] = w
                if notify:
                    self.record(
                        now,
                        epic,
                        w.thesis.version,
                        "alert",
                        dict(
                            monetary=bool(
                                preview
                                and preview.confirmed
                                and preview.quantity is not None
                                and not preview.missing
                            ),
                            missing=preview.missing if preview else ["ticket"],
                        ),
                    )
                if w.exit_at and (not prev or not prev.exit_at):
                    self.record(
                        now,
                        epic,
                        w.thesis.version,
                        "exit",
                        dict(exit=w.exit_price, reason=w.reason),
                    )
        if new_review:
            changed = bool(
                w
                and (
                    candidate
                    and candidate == w.thesis
                    and (
                        not prep.plan
                        or candidate.zone_id != prep.plan.zone_id
                        or candidate.side != prep.plan.side
                        or (candidate.stop, candidate.cap, candidate.target)
                        != (prep.plan.stop, prep.plan.cap, prep.plan.target)
                    )
                    or w.context.action in {"suspend", "strengthen"}
                    and (not prev or prev.context.action != w.context.action)
                    and w.context.source == r.advice.source
                )
            )
            self.record(
                now,
                epic,
                w.thesis.version if w else "",
                "review",
                dict(
                    changed=changed,
                    decision=r.advice.decision,
                    received=r.received,
                    reason=r.advice.reason,
                    action=r.advice.action,
                    note=note,
                ),
            )
        elif prior and prior.data.review is r:
            note = prior.message
        view = SessionView(data, prep, w, preview, notify, note)
        self.views[epic] = view
        return view
