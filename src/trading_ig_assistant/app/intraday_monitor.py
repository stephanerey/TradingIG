"""Passive adapter. Only frozen observations cross into the local study worker."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from queue import Full, Queue
from threading import Thread
from time import monotonic

from trading_ig_assistant.services.intraday_context import adapt
from trading_ig_assistant.services.intraday_engine import MARKETS, START, Context, Quote
from trading_ig_assistant.services.price_minute_archive import PRICE_EPICS

from .intraday_journal import LocalJournal, history, price_bar

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class IntradayRow:
    epic: str
    side: str
    reason: str
    next_step: str
    price: str
    advice: str
    money: str
    duration: str
    detail: str


def _num(v):
    return "—" if v is None else f"{v:.2f}".replace(".", ",")


def _label(text):
    return {
        "occupied": "Contrat déjà occupé",
        "previous_signal": "Nouvelle clôture M5 requise",
        "limit": "Limite",
        "limit_gap": "Limite franchie",
        "time": "Échéance",
        "double_stop": "Double contact · stop prioritaire",
        "stop": "Stop",
        "stop_gap": "Stop franchi",
    }.get(text, text)


def _row(engine, epic):
    tr, at = engine.tracks[epic], engine.now
    pos = engine.opened.get((epic, "D"))
    side = {1: "Achat", -1: "Vente", 0: "Observation"}[pos.sign if pos else tr.sign]
    q, ctx = tr.last, tr.ctx
    price = (
        f"BID {_num(q.bid)} / ASK {_num(q.ask)} · {q.received:%H:%M:%S} UTC"
        if q
        else "Paire BID/ASK attendue"
    )
    advice = ctx.bias.label(epic, at) if ctx and ctx.bias else "Sans avis · technique seule"
    if ctx and ctx.quota:
        if "QUOTA" in ctx.quota.upper():
            advice += " · quota épuisé"
        elif ctx.quota not in ("ABSENT", "READY"):
            advice += " · " + ctx.quota
    reason = tr.reason
    next_step = "Prochaine clôture M5 puis minute d’attente"
    if at < START:
        reason, next_step = "Préparation de l’historique", "Début le 19/12/2026 à 00 h Paris"
    elif tr.m15 < 24:
        next_step = f"Recevoir {24 - tr.m15} clôtures M15 consécutives"
    elif tr.pending:
        next_step = "Recontrôler le premier BID/ASK après la décision"
    detail = [
        f"M15 complètes · {tr.m15}/24 · {tr.gaps} interruption(s)",
        f"Fenêtres observées · 90 min {tr.windows[90]} · 180 min {tr.windows[180]}",
        f"Couverture IA · {tr.coverage}/{tr.minutes} min · {tr.changed} décision(s) modifiée(s)",
    ]
    if not tr.coverage:
        detail.append("apport IA non mesurable")
    if tr.assisted:
        detail.append("D assisté · " + _label(tr.assisted))
    if ctx and ctx.bias and ctx.covered(at):
        detail.extend(
            [
                ctx.bias.fact,
                "Invalidation · " + ctx.bias.invalidation,
                "Sources · " + ", ".join(ctx.bias.sources),
            ]
        )
    duration = "Plafond 180 min · coupure à 21 h Paris"
    if pos:
        reason = "D simulé en cours" if not pos.missing else "D · issue inconnue, place réservée"
        duration = f"{(at - pos.opened).seconds // 60} min · échéance {pos.deadline:%H:%M:%S} UTC"
        next_step = "Stop, limite ou échéance" if not pos.missing else "Nouvelle M5 après échéance"
    for lane, name in (("D", "D"), ("B", "B"), ("GPT", "D assisté")):
        p = engine.opened.get((epic, lane))
        if p:
            detail.append(
                f"{name} · {'Achat' if p.sign == 1 else 'Vente'} {_num(p.entry)}"
                f" · stop {_num(p.stop)} · limite {_num(p.target)}"
                + (" · issue inconnue" if p.missing else "")
            )
    if tr.last_end:
        cause, _, result = tr.last_end.partition(" · ")
        formatted = _label(cause) + (" · " + result.replace(".", ",") if result else "")
        reason = reason.replace(tr.last_end, formatted)
        detail.append("Dernière sortie D · " + formatted)
    m = tr.last_money
    money = m.reason if m else "À contrôler au signal"
    if m:
        if m.accepted:
            money = "Dernier ticket D simulé · quantité " + str(m.quantity).replace(".", ",")
        detail.append(
            f"D · dernier candidat contrôlé en € · stop {_num(m.stop)} · limite {_num(m.target)}"
        )
        detail.append(
            f"Commission {_num(m.cost_eur)} € · spread inclus {_num(m.spread_eur)} €"
            f" · perte {_num(m.loss_eur)} €"
            f" · gain {_num(m.gain_eur)} € · réserve {_num(m.reserved_eur)} €"
        )
    detail.append("Cours observés uniquement · aucune exécution confirmée")
    return IntradayRow(
        epic, side, reason, next_step, price, advice, money, duration, "\n".join(detail)
    )


class IntradayMonitor:
    """One writer, immutable snapshot. The GUI thread never reads the archive or waits for I/O."""

    def __init__(self, db_path, *, clock=lambda: datetime.now(UTC)):
        self._clock = clock
        self._path = db_path
        self._queue = Queue(maxsize=8192)
        self._session = 0
        self._account = None
        self._epics = ()
        self._published = (0, ())
        self._fault = None
        self._closed = False
        self._worker = Thread(target=self._run, name="Intraday-1.1", daemon=True)
        self._worker.start()

    def snapshot(self):
        session, rows = self._published
        if self._fault == self._session:
            return tuple(
                IntradayRow(
                    e,
                    "Observation",
                    "Suivi local interrompu",
                    "Reconnecter le flux après contrôle du journal",
                    "—",
                    "—",
                    "—",
                    "—",
                    "Données incomplètes · simulation suspendue",
                )
                for e in self._epics
            )
        return rows if session == self._session else ()

    def _send(self, kind, value):
        if self._closed or self._fault == self._session:
            return
        try:
            self._queue.put_nowait((self._session, kind, value))
        except Full:
            self._fault = self._session
            _LOG.error("Intraday · file saturée, observation interrompue")

    def scope(self, account_ref, epics, now):
        self._session += 1
        self._account = account_ref
        self._epics = tuple(dict.fromkeys(e for e in epics if e in MARKETS)) if account_ref else ()
        self._send("scope", (account_ref, self._epics, now))

    def minute(self, bar):
        if bar.epic in self._epics and bar.epic not in PRICE_EPICS:
            self._send("minute", (bar, "chart"))

    def price(self, event):
        if event.instrument_id in self._epics and event.instrument_id in PRICE_EPICS:
            self._send("price", event)

    def quote(self, epic, quote):
        if epic in self._epics:
            self._send(
                "quote",
                Quote(epic, quote.bid, quote.offer, quote.observed_at_utc, quote.received_at_utc),
            )

    def pulse(self, now):
        if self._epics:
            self._send("pulse", now)

    def controls_unavailable(self, epic, now):
        if epic in self._epics:
            self._send("context", Context(epic, now, quota="Contrôles en attente"))

    def gap(self, epic, reason):
        if epic in self._epics:
            self._send("gap", (epic, reason))

    def context(self, epic, advice, holds, quota, money, now):
        if epic in self._epics:
            self._send(
                "context",
                Context(
                    epic, now, adapt(advice, self._account, epic), tuple(holds), quota or "", money
                ),
            )

    def close(self):
        if not self._closed:
            self._closed = True
            try:
                self._queue.put((0, "end", None), timeout=1)
            except Full:
                _LOG.error("Intraday · fermeture différée, observations incomplètes")
                return
            self._worker.join(timeout=2)

    def _run(self):
        journal = None
        epics = ()
        active = None
        last_commit = 0.0
        owner = None
        while True:
            if self._closed and self._queue.empty():
                if journal:
                    journal.close()
                return
            session, kind, value = self._queue.get()
            try:
                if kind == "end":
                    if journal:
                        journal.close()
                    return
                if kind == "scope":
                    old = epics
                    account, epics, at = value
                    if journal and (owner != account or not epics):
                        journal.push("session", (max(journal.engine.now, at), ()))
                        journal.close()
                        journal = None
                    if not account or not epics:
                        continue
                    active = session
                    if journal:
                        journal.push("pulse", at)
                        for epic in set(old) - set(epics):
                            journal.push("gap", (epic, "Retrait des favoris"))
                            journal.push("context", Context(epic, journal.engine.now))
                        to_load = tuple(e for e in epics if e not in old)
                    else:
                        owner = account
                        journal = LocalJournal(self._path, account)
                        journal.push("session", (at, epics))
                        to_load = epics
                    for bar, series in history(self._path, account, to_load, at):
                        if bar == "invalid":
                            journal.push("gap", (series, "Historique incomplet ou tardif"))
                        else:
                            journal.push("warm", (bar, series))
                    journal.push("depth", epics)
                elif session == active and journal:
                    if kind == "price":
                        value = price_bar(value, account)
                        kind = "minute"
                    if kind == "minute":
                        bar = value[0]
                        track = journal.engine.tracks[bar.epic]
                        previous = track.evaluated
                    journal.push(kind, value)
                    if kind == "minute" and track.evaluated > previous:
                        setup = track.pending.get(5)
                        if setup and setup.closed == bar.bid.timestamp_utc:
                            # A queued tick received during calculation must not fill it.
                            at = max(setup.ready, self._clock())
                            journal.push("decision", (bar.epic, setup.closed, at))
                else:
                    continue
                if kind != "quote" or self._queue.empty() or monotonic() - last_commit >= 0.4:
                    journal.db.commit()
                    last_commit = monotonic()
                    self._published = session, tuple(_row(journal.engine, e) for e in epics)
            except Exception as exc:
                _LOG.error("Intraday · suivi local interrompu (%s)", type(exc).__name__)
                self._fault = session
                active = None
                if journal:
                    journal.db.rollback()
                    journal.db.close()
                    journal = None
                if kind == "end":
                    return
            finally:
                self._queue.task_done()
