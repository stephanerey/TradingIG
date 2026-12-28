"""Join the existing exact IG streams and the session study, without a trading port."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Event

from PyQt5 import QtCore

from trading_ig_assistant.app.projections.market_plan_inputs import watch_inputs
from trading_ig_assistant.app.session_book import Observation, Review, SessionBook, journal_path
from trading_ig_assistant.domain.market_navigation import resolve_ig_display_reference
from trading_ig_assistant.services.demo_calendar import material_calendar
from trading_ig_assistant.services.market_plan_advice import DEMO_ADVICE_MARKETS
from trading_ig_assistant.services.session_advice import SessionInput
from trading_ig_assistant.services.session_preparation import PARIS, next_review
from trading_ig_assistant.services.session_watch import MAX_AGE, Quote

_LOG = logging.getLogger(__name__)


def _load(path, account, epic, expiry, now, environment, *, supplement=None):
    from trading_ig_assistant.app.projections.session_archive import load_history

    return load_history(
        path, account, epic, expiry, now, environment=environment, supplement=supplement,
    )


def _calendar(snapshot, market, now):
    _, covered, events = watch_inputs(snapshot, market, now)
    future = [
        e
        for e in events
        if material_calendar(e)
        and (
            e.scheduled_at_utc >= now
            if e.scheduled_at_utc
            else e.scheduled_date and e.scheduled_date >= now.astimezone(PARIS).date()
        )
    ]
    if not future:
        return covered, "Aucune échéance majeure datée dans la veille reçue", False
    item = min(
        future,
        key=lambda e: (
            e.scheduled_at_utc.date() if e.scheduled_at_utc else e.scheduled_date,
            e.scheduled_at_utc is None,
            e.scheduled_at_utc,
        ),
    )
    when = item.scheduled_at_utc
    stamp = (
        when.astimezone(PARIS).strftime("%d/%m %H:%M")
        if when
        else f"{item.scheduled_date:%d/%m} · heure inconnue"
    )
    return (
        covered,
        f"Prévu le {stamp} · {item.title} · {item.source_url}",
        bool(when and when - now <= timedelta(minutes=30)),
    )


def _run(book, data):
    # Ordered by arrival. A burst within a GUI refresh cannot hide the first valid price.
    views, notices = {}, []
    for item in data:
        try:
            view = book.observe(item)
            views[item.history.epic] = view
            if view.notify:
                notices.append(view)
        except Exception as exc:
            _LOG.error("Session observation unavailable (%s)", type(exc).__name__)
            views[item.history.epic] = None
    return views, notices


class SessionFeed(QtCore.QObject):
    """Keep local archive reads and ordered writes independent from slow history GETs."""

    changed = QtCore.pyqtSignal()

    def __init__(self, owner, path, *, loader=_load):
        super().__init__(owner)
        self.owner, self.path, self.loader = owner, path, loader
        self.reader = None
        self._v2_monitoring = False
        self._scope = None
        self._loaded = {}
        self._pending = {}
        self._next_read = {}
        self._book = self._opening = self._writing = None
        self._reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-history")
        self._remote = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-ig-history")
        self._history = None
        self._fetching = {}
        self._supplements = {}
        self._attempts = {}
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-journal")
        self._queue = []
        self._last = None
        self._stopping = False
        self._targets = {}
        self._since = {}
        self._timer = QtCore.QTimer(self, interval=250)
        self._timer.timeout.connect(self.poll)
        self.views = {}
        self.issues = {}
        self.reviews = {}
        self.sent = {}
        self._last_pair = {}
        self.market_states = {}
        self.refusals = {}
        self.last_units = None
        self.wait_reason = ""

    def attach(self, reader):
        if not self.reader and self.path and not self._stopping:
            self.reader = reader
            self._timer.start()

    def attach_history(self, runtime):
        if self.path and not self._history and not self._stopping and self.loader is _load:
            from trading_ig_assistant.app.session_backfill import SessionBackfill

            self._history = SessionBackfill(runtime, self.path, self.owner._now)

    @property
    def v2_monitoring(self):
        return self._v2_monitoring

    @v2_monitoring.setter
    def v2_monitoring(self, enabled):
        if self._stopping or self._v2_monitoring == bool(enabled):
            return
        self.reset()
        self._v2_monitoring = bool(enabled)
        if self.path and (self._v2_monitoring or self.reader):
            self._timer.start()
        else:
            self._timer.stop()

    @property
    def active(self):
        return bool(self._scope and self._targets)

    @property
    def engaged(self):
        return bool(
            (self.v2_monitoring or self.reader and self.owner.enabled)
            and self.owner.followed and self.owner._session
        )

    @property
    def has_data(self):
        return self._scope == self.owner._session and any(
            h.bars for k, h in self._loaded.items() if k in self.owner.followed
        )

    def inputs(self, now):
        result = {}
        unavailable = {}
        if self._scope != self.owner._session or not self.active:
            return result
        for epic, (market, expiry) in self._targets.items():
            h = self._loaded.get(epic)
            if not h or h.expiry != expiry or not market:
                continue
            if not h.bars:
                if self.v2_monitoring and h.issues:
                    unavailable.setdefault(market.value, SessionInput(h, None, None, None, None))
                continue
            if market.value in result:
                # The shared schema has one hypothesis per underlying. No EPIC substitution.
                continue
            q = self.owner.quotes.get(epic) if self.owner._stream_live else None
            if q and (
                q.delayed
                or self.market_states.get(epic, "TRADEABLE") != "TRADEABLE"
                or not any(
                    r.epic == epic and r.status == "TRADEABLE" and r.expiry == expiry
                    for r in self.owner.catalogue
                )
            ):
                q = None
            result[market.value] = SessionInput(
                h,
                q.bid if q else None,
                q.ask if q else None,
                q.observed_at_utc if q else None,
                q.received_at_utc if q else None,
            )
        return unavailable | result

    def schedule(self, now):
        if not self.engaged:
            return now
        c = self.owner
        due, self.wait_reason = next_review(
            now,
            useful=bool(
                c._stream_live
                and self.has_data
                and not self._pending
                and any(
                    h.epic in c.quotes
                    and self.market_states.get(h.epic, "TRADEABLE") == "TRADEABLE"
                    and any(row.epic == h.epic and row.status == "TRADEABLE" for row in c.catalogue)
                    and c.quotes[h.epic].is_fresh_at(now)
                    and h.sessions
                    and h.sessions[-1].current
                    and h.sessions[-1].start
                    for h in self._loaded.values()
                )
            ),
            urgent=any(v.urgent for v in self.views.values())
            or bool(getattr(c, "_priority", None))
            or bool(c._new_leads(now))
            or c._research_reason.startswith("événement"),
            remaining=c._allowance.remaining if c._allowance else None,
            limit=c._preferences.ai_daily_limit,
            scheduled=bool(c._preferences.plan_priority),
        )
        if getattr(self,"v2_monitoring",False) and self._targets:
            opening = min(c._preferences.next_session(market.value, now)
                          for market,_ in self._targets.values())
            if opening > now:
                self.wait_reason = "Hors des plages automatiques des favoris"
                due = max(due, opening)
        # Distribute routine comparisons across the remaining local trading hours.
        # A near confirmation or a published change can use the reserved cycle sooner.
        if (
            not self.wait_reason
            and not c._preferences.plan_priority
            and c._last_request
            and c._last_request.date() == now.date()
            and c._allowance
            and c._research_reason == "cycle"
            and not getattr(c, "_priority", None)
            and not any(v.urgent for v in self.views.values())
        ):
            slots = max(1, c._allowance.remaining // 2)
            last = c._last_request.astimezone(PARIS)
            end = last.replace(hour=22, minute=0, second=0, microsecond=0)
            due = max(due, (last + (end - last) / slots).astimezone(now.tzinfo))
            if due > now:
                self.wait_reason = "Comparaisons réparties sur la séance"
        return due

    def accept(self, worker, applicable):
        if not self.active or worker.session != self._scope:
            return
        self.last_units = worker.sent
        self.sent.clear()
        self.sent.update({v.epic: v for v in worker.transmissions.values()})
        if not applicable or not worker.analysis or not worker.received:
            return
        a = worker.analysis
        self.reviews.clear()
        self.refusals.clear()
        for row in a.plans:
            if row.rejections and row.transmission:
                self.refusals[row.transmission.epic] = "Avis écarté · " + " · ".join(row.rejections)
            advice = row.session
            if (
                not advice
                or advice.epic not in self._targets
                or self._since[advice.epic] > worker.started_at
                or advice.expiry != self._targets[advice.epic][1]
            ):
                continue
            sources = tuple(
                f"{s.source_id} · {s.title} · {s.url}"
                for s in a.sources
                if s.source_id in advice.source_ids
            )
            self.reviews[advice.epic] = Review(
                advice,
                worker.received,
                row.narrative,
                row.market == a.priority_market,
                sources,
            )

    def _submit(self):
        if self._queue and self._book:
            self._writing = self._writer.submit(_run, self._book, tuple(self._queue))
            self._queue.clear()

    def reset(self):
        for epic in tuple(self._fetching):
            self._cancel_fetch(epic)
        self._attempts.clear()
        self._supplements.clear()
        self._submit()
        if self._book:
            self._writer.submit(self._book.interrupt, self.owner._now())
        self._book = self._opening = self._writing = self._scope = self._last = None
        for future in self._pending.values():
            future.cancel()
        self._queue.clear()
        for index in (
            self._loaded,
            self._targets,
            self._since,
            self._pending,
            self._next_read,
            self.views,
            self.issues,
            self.reviews,
            self.sent,
            self.refusals,
            self.market_states,
            self._last_pair,
        ):
            index.clear()
        self.wait_reason = ""
        self.last_units = None

    def close(self):
        if not self._stopping:
            self._stopping = True
            self._timer.stop()
            self.reset()
            self._reader.shutdown(wait=False, cancel_futures=True)
            self._remote.shutdown(wait=False, cancel_futures=True)
            self._writer.shutdown(wait=False)

    def _contracts(self, now):
        c = self.owner
        targets = {}
        by_epic = {row.epic: row for row in c.catalogue}
        for epic in c.followed:
            ref = resolve_ig_display_reference(epic, c.config.product_market_bindings)
            market = (
                ref.market
                if ref
                else next(
                    (
                        m
                        for m, e in c.references
                        if e == epic or m.value == DEMO_ADVICE_MARKETS.get(epic)
                    ),
                    None,
                )
            )
            row = by_epic.get(epic)
            if not row or not row.exact_identity or not row.expiry or not market:
                self.issues[epic] = "Contrat, marché ou échéance IG non vérifiés"
                continue
            targets[epic] = (market, row.expiry)
        removed = {k for k, v in self._targets.items() if v != targets.get(k)}
        if removed and self._book:
            self._submit()
            self._writer.submit(self._book.interrupt, now, removed)
        for k in removed:
            self._cancel_fetch(k)
            for index in (
                self.views,
                self._attempts,
                self._supplements,
                self._loaded,
                self._since,
                self.sent,
                self.reviews,
                self._pending,
                self._next_read,
                self._last_pair,
                self.market_states,
                self.refusals,
            ):
                index.pop(k, None)
        self._targets = targets
        for epic in targets:
            self._since.setdefault(epic, now)
        for epic in self.issues.keys() - set(c.followed):
            del self.issues[epic]

    def _archive(self, now):
        _, env, account = self._scope
        for epic, (_, expiry) in self._targets.items():
            future = self._pending.get(epic)
            if future:
                if not future.done():
                    continue
                del self._pending[epic]
                try:
                    h = future.result()
                    if (h.epic, h.expiry) != (epic, expiry):
                        raise ValueError("archive scope")
                    self._loaded[epic] = h
                    self.issues.pop(epic, None)
                    self._next_read[epic] = now.replace(second=0, microsecond=0) + timedelta(
                        minutes=1,
                        seconds=4,
                    )
                    if (
                        self._history and self.v2_monitoring and env == "demo"
                        and epic not in self._fetching and self._attempts.get(epic) != now.date()
                    ):
                        cancel = Event()
                        self._attempts[epic] = now.date()
                        self._fetching[epic] = (
                            self._remote.submit(self._history.fetch, self._scope, h, cancel),
                            cancel,
                        )
                except Exception as exc:
                    self.issues[epic] = "Lecture interrompue · " + type(exc).__name__
                    self._loaded.pop(epic, None)
                    self.views.pop(epic, None)
                    if self._book:
                        self._writer.submit(self._book.interrupt, now, {epic})
                    self._next_read[epic] = now + timedelta(seconds=30)
            if epic in self._fetching and self._fetching[epic][0].done():
                request, _ = self._fetching.pop(epic)
                try:
                    supplement = request.result()
                    if supplement:
                        self._supplements[epic] = supplement
                        self._next_read[epic] = now
                except Exception as exc:
                    _LOG.warning("Session history unavailable (%s)", type(exc).__name__)
                    if epic in self._loaded:
                        h = self._loaded[epic]
                        self._loaded[epic] = replace(
                            h, issues=(*h.issues, "Lecture historique IG interrompue"),
                        )
            if now >= self._next_read.get(epic, now):
                if epic not in self._loaded:
                    self.issues[epic] = "Lecture des cinq séances IG en cours"
                extra = {"supplement": self._supplements[epic]} if epic in self._supplements else {}
                self._pending[epic] = self._reader.submit(
                    self.loader,
                    self.path,
                    account,
                    epic,
                    expiry,
                    now,
                    env,
                    **extra,
                )

    def _cancel_fetch(self, epic):
        if epic in self._fetching:
            request, cancel = self._fetching.pop(epic)
            cancel.set()
            request.cancel()

    def _sample(self, epic, now, *, cut=False):
        c = self.owner
        market, expiry = self._targets[epic]
        row = next((r for r in c.catalogue if r.epic == epic), None)
        if not row or row.expiry != expiry or not row.exact_identity:
            return
        q = c.quotes.get(epic) if c._stream_live else None
        status = self.market_states.get(epic, row.status)
        tradeable = status == row.status == "TRADEABLE"
        live = bool(q and q.is_fresh_at(now) and tradeable and q.bid < q.ask)
        if live:
            self._last_pair[epic] = q.observed_at_utc
        interrupted = (
            cut
            or not c._stream_live
            or not tradeable
            or epic not in self._last_pair
            or now - self._last_pair[epic] > MAX_AGE
        )
        quote = (
            Quote(epic, q.bid, q.ask, q.received_at_utc, expiry, q.observed_at_utc)
            if live
            else None
        )
        evidence, holds, issue = self.reader(epic, market.value, now, self._scope)
        covered, calendar, near = self._agenda.get(epic, (False, "", False))
        if not live:
            label = row.status if status == "TRADEABLE" else status
            issue = "Cours simultanés récents attendus · " + (label or "état IG inconnu")
        self._queue.append(
            Observation(
                market.value,
                self._loaded[epic],
                quote,
                evidence,
                now,
                holds or (),
                calendar,
                self.reviews.get(epic),
                self.sent.get(epic),
                issue,
                bool(interrupted or holds is None),
                covered,
                near,
                self.refusals.get(epic, ""),
                is_barrier=row.product_type == "barrier",
                ko_level=row.ko_level if row.product_type == "barrier" else None,
            )
        )

    def quote(self, epic, now):
        if (
            self._scope == self.owner._session
            and self._book
            and epic in self._loaded
            and epic in self.owner.followed
            and self.owner.enabled
        ):
            try:
                self._sample(epic, now)
            except Exception as exc:
                self.issues[epic] = "Suivi interrompu · " + type(exc).__name__
                self._submit()
                self._writer.submit(self._book.interrupt, now, {epic})

    def poll(self):
        now = self.owner._now()
        try:
            self._poll(now)
        except Exception as exc:
            _LOG.error("Session monitoring interrupted (%s)", type(exc).__name__)
            self.reset()
            self.issues = dict.fromkeys(
                self.owner.followed, "Suivi interrompu · " + type(exc).__name__
            )
            self.changed.emit()

    def _poll(self, now):
        c = self.owner
        scope = c._session if self.v2_monitoring or (c.enabled and c.followed) else None
        if scope != self._scope:
            self.reset()
            self._scope = scope
            if scope and not self.v2_monitoring:
                self._agenda = {}
                self._opening = self._writer.submit(
                    SessionBook,
                    journal_path(self.path, scope[2] if scope[1] == "demo" else "live-" + scope[2]),
                    now,
                )
            self.changed.emit()
        if not scope:
            return
        timed = not self._last or now - self._last >= timedelta(seconds=1)
        if self._opening and self._opening.done():
            self._book, self._opening = self._opening.result(), None
        previous = dict(self.issues)
        self._contracts(now)
        self._archive(now)
        dirty = previous != self.issues
        if self.v2_monitoring:
            # The V2 Desk alone owns armed conditions. Keep the v5 journal read-compatible
            # without running an advisory SessionBook or delivering duplicate live alerts.
            if dirty or timed:
                self._last = now
                self.changed.emit()
            return
        if self._writing and self._writing.done():
            current, notices = self._writing.result()
            self._writing = None
            for epic, v in current.items():
                if epic not in self._targets:
                    continue
                if not v:
                    self.views.pop(epic, None)
                    self.issues[epic] = "Observation refusée · journal ou données à vérifier"
                elif v.data.history.expiry == self._targets[epic][1]:
                    self.views[epic] = v
                    self.issues.pop(epic, None)
            for view in notices:
                t = view.watch.thesis
                if t.epic in self._targets and t.expiry == self._targets[t.epic][1]:
                    c.alert.emit(
                        f"{t.epic} · {'Achat' if t.side == 'BUY' else 'Vente'} "
                        "· condition réalisée · simulation locale uniquement"
                    )
            dirty = True
        if self._book and timed:
            cut = bool(self._last and now - self._last > timedelta(seconds=30))
            for epic, (market, _) in self._targets.items():
                self._agenda[epic] = _calendar(c._watch, market, now)
                if epic in self._loaded:
                    self._sample(epic, now, cut=cut)
            self._last = now
        if not self._writing:
            self._submit()
        if dirty:
            self.changed.emit()
