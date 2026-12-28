"""Comparaison prospective appariée. Le simulateur ne possède aucun transport d'ordres."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from threading import RLock

from .capital import PARIS, ZERO, Account, Exposure, Profile, budget, number, periods, timestamp
from .health import (
    Event,
    Filter,
    HealthJournal,
    Scope,
    _safe,
    api_cost,
    capital_curve,
    reconcile,
    select,
    statistics,
)
from .health_review import Sampling, interval
from .risk import Terms, ticket

D = Decimal
_DEFAULT_PROFILE = Profile()
_DEFAULT_FILTER = Filter()
_DEFAULT_SAMPLING = Sampling()
TECH = "Témoin technique"
GPT = "Avec GPT"
VERSION = "cassure-1"
_ACTIONS = {"allow", "veto", "missing", "failure", "rejected", "waiting"}


def virtual(scope: Scope, arm: str) -> Scope:
    return Scope(f"VIRTUEL · {scope.environment}", scope.account, f"{scope.mode} / {arm}")


def _identity(data):
    return hashlib.sha256(json.dumps(_safe(data), sort_keys=True).encode()).hexdigest()


def _dt(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def _terms(data):
    if data is None:
        return None
    d = data.copy()
    for key in ["valid_until", "holding_until"]:
        d[key] = _dt(d[key])
    d["financing_events"] = tuple((_dt(t), number(v)) for t, v in d["financing_events"])
    return Terms(**d)


@dataclass(frozen=True)
class Candidate:
    idea: str
    market: str
    epic: str
    side: str
    stop: Decimal
    target: Decimal
    bound: Decimal
    at: datetime
    expires: datetime
    horizon: int
    veto: str = ""
    confidence: str = ""


@dataclass
class Holding:
    plan: Candidate
    quantity: Decimal
    entry: Decimal
    open_fee: Decimal
    at: datetime
    mark: Decimal
    terms: Terms
    future: Decimal

    @property
    def sign(self):
        return 1 if self.plan.side == "BUY" else -1

    def gross(self, price):
        return (
            (price - self.entry)
            * self.sign
            * self.quantity
            * self.terms.point_value
            * self.terms.fx
        )


class _StudyOutput:
    """Rebuild virtual state from immutable inputs without republishing old results."""

    def __init__(self):
        self.journal: HealthJournal | None = None

    def record(self, scope, kind, event_id, at, **data):
        if self.journal is not None:
            self.journal.record(scope, kind, event_id, at, **data)


class _Portfolio:
    def __init__(self, journal, scope, arm, initial, profile):
        self.scope = virtual(scope, arm)
        self.journal = journal
        self.arm = arm
        self.profile = profile
        self.initial = self.cash = self.day = self.week = self.peak = initial
        self.current_day = self.current_week = None
        self.losses = 0
        self.openings = Counter()
        self.locks = ()
        self.pending = {}
        self.used = set()
        self.holding: Holding | None = None

    @property
    def equity(self):
        return self.cash + (self.holding.gross(self.holding.mark) if self.holding else ZERO)

    def account(self, market):
        exposures = ()
        h = self.holding
        if h:
            exposures = (
                Exposure(
                    h.plan.market,
                    h.plan.side,
                    h.mark,
                    h.plan.stop,
                    h.quantity,
                    h.terms.point_value * h.terms.fx,
                    h.future,
                    key=h.plan.idea,
                ),
            )
        return Account(
            self.scope.mode,
            "SIMULATION",
            "EUR",
            self.equity,
            self.equity,
            self.day,
            self.week,
            self.peak,
            openings=sum(self.openings.values()),
            underlying_openings=self.openings[market],
            exposures=exposures,
        )

    def update(self, at, key, market):
        day, week = periods(at)
        if day != self.current_day:
            self.day = self.equity
            self.current_day = day
            self.openings.clear()
            self.locks = tuple(x for x in self.locks if x != "Jour")
        if week != self.current_week:
            self.week = self.equity
            self.current_week = week
            self.locks = tuple(x for x in self.locks if x != "Semaine")
        self.peak = max(self.equity, self.peak)
        limits = budget(
            self.account(market),
            self.profile,
            underlying=market,
            losses=self.losses,
            locks=self.locks,
        )
        self.locks = limits.locks
        self.journal.record(
            self.scope,
            "equity",
            key,
            at,
            equity=self.equity,
            unit=self.equity * 100 / self.initial,
            profile=asdict(self.profile),
            budget=asdict(limits),
            market=market,
            protected="Stop simulé" if self.holding else "Sans encours",
        )

    def meta(self, c):
        return dict(
            idea=c.idea,
            market=c.market,
            epic=c.epic,
            side=c.side,
            strategy=self.arm,
            version=VERSION,
            setup="Cassure" if self.arm == TECH else "Plan",
            horizon=str(c.horizon),
            confidence=c.confidence,
        )

    def decision(self, c, at, stage, reasons=(), **extra):
        self.journal.record(
            self.scope,
            "decision",
            f"{c.epic}/{c.idea}/{stage}",
            at,
            **self.meta(c),
            stage=stage,
            reasons=reasons,
            **extra,
        )

    def propose(self, c):
        if c.idea in self.used:
            return
        self.used.add(c.idea)
        self.pending[c.epic] = c
        self.decision(c, c.at, "triggered", veto=c.veto)

    def enter(self, c, at, bid, ask, terms, capacity):
        a = self.account(c.market)
        a = replace(a, additional_blocks=tuple("Suspension · " + s for s in self.locks))

        def evaluate(size=None):
            return ticket(
                a,
                terms,
                c.side,
                bid,
                ask,
                c.stop,
                c.target,
                c.bound,
                profile=self.profile,
                underlying=c.market,
                at=at,
                size=size,
            )

        priced = evaluate()
        full = priced.size
        # The lock covers reservation, observable fill and cancellation of any remainder.
        if priced.ok:
            self.journal.record(
                self.scope,
                "reservation",
                c.idea,
                at,
                **self.meta(c),
                quantity=full,
                risk=priced.risk,
                expires=c.expires,
            )
        if priced.ok and capacity is not None and number(capacity) < full:
            if number(capacity) < number(terms.min_size):
                self.decision(c, at, "incident", ["Non exécuté · liquidité insuffisante"])
                return
            step = number(terms.size_step)
            minimum = number(terms.min_size)
            priced = evaluate(minimum + ((number(capacity) - minimum) // step) * step)
        if not priced.ok:
            reason = priced.reasons[0].lower()
            stage = next(
                (
                    v
                    for k, v in (
                        ("ratio", "ratio"),
                        ("prix", "price"),
                        ("taille", "size"),
                        ("frais", "cost"),
                        ("inconnu", "missing"),
                    )
                    if k in reason
                ),
                "risk",
            )
            self.decision(c, at, stage, priced.reasons, ticket=asdict(priced))
            return
        t = terms.checked(c.side, a, at)
        q = priced.size
        opening = priced.commission_open
        future = priced.stop_cost - priced.spread_cost - opening
        h = Holding(c, q, priced.entry, opening, at, bid if c.side == "BUY" else ask, t, future)
        self.holding = h
        self.cash -= opening
        self.openings[c.market] += 1
        self.decision(c, at, "opened", ticket=asdict(priced))
        self.journal.record(
            self.scope,
            "fill",
            c.idea + "/in",
            at,
            **self.meta(c),
            opening=True,
            position=c.idea,
            price=priced.entry,
            quantity=q,
            requested=full,
            cancelled=full - q,
            decision_id=c.idea,
            fee=opening,
            point_value=t.point_value,
            fx=t.fx,
            risk_eur=priced.risk,
            product=t.product,
            veto=c.veto,
            delay_ms=int((at - c.at).total_seconds() * 1000),
        )

    def monitor(self, at, key, bid, ask, t):
        h = self.holding
        c = h.plan
        h.mark = bid if h.sign > 0 else ask
        h.terms = replace(h.terms, fx=number(t.fx))
        self.journal.record(self.scope, "mark", key, at, epic=c.epic, bid=bid, ask=ask, fx=t.fx)
        stop = (h.mark - c.stop) * h.sign <= 0
        target = (h.mark - c.target) * h.sign >= 0
        if not (stop or target or at >= h.at + timedelta(minutes=c.horizon)):
            return
        t = h.terms
        price = c.target if target else h.mark
        slippage = t.stop_slippage if stop and t.stop_slippage is not None else t.slippage
        categories = {
            "Commission": max(t.min_commission_close, t.commission_close * h.quantity),
            "Glissement": slippage * t.point_value * t.fx * h.quantity,
            "Financement": t.financing * h.quantity,
            "Change": t.conversion * h.quantity,
            "Autres": (t.other + (t.target_extra if target else t.stop_extra)) * h.quantity,
        }
        total = sum(categories.values(), ZERO)
        self.cash += h.gross(price) - total
        self.losses = self.losses + 1 if h.gross(price) - total - h.open_fee < 0 else 0
        self.journal.record(
            self.scope,
            "fill",
            c.idea + "/out",
            at,
            **self.meta(c),
            opening=False,
            position=c.idea,
            price=price,
            quantity=h.quantity,
            fx=t.fx,
            fee=categories.pop("Commission"),
            outcome="stop" if stop else "cible" if target else "durée",
            decision_id=c.idea,
            net_eur=h.gross(price) - h.open_fee - total,
        )
        for label, fee in categories.items():
            if fee:
                self.journal.record(
                    self.scope,
                    "fee",
                    c.idea + "/" + label,
                    at,
                    position=c.idea,
                    category=label,
                    fee=fee,
                )
        self.holding = None


class Experiment:
    """Deux états indépendants. Sauvegarde des seules entrées nécessaires à la reconstruction."""

    def __init__(
        self,
        journal: HealthJournal,
        scope: Scope,
        initial_eur,
        profile=_DEFAULT_PROFILE,
        *,
        latency_ms=0,
    ):
        self.journal, self.scope = journal, scope
        self.initial = number(initial_eur)
        if self.initial <= 0 or type(latency_ms) is not int or latency_ms < 0:
            raise ValueError("Capital ou délai virtuel invalide")
        self.profile = profile
        self.latency = timedelta(milliseconds=latency_ms)
        self._lock = RLock()
        # Old versions may describe the same refusal differently. Historical
        # projections belong to their original version. Only new observations
        # may generate new journal entries, with the usual strict duplicate check.
        self._output = _StudyOutput()
        self.tech = _Portfolio(self._output, scope, TECH, self.initial, profile)
        self.gpt = _Portfolio(self._output, scope, GPT, self.initial, profile)
        self.books = (self.tech, self.gpt)
        self.bars = defaultdict(lambda: deque(maxlen=6))
        self.opinions = {}
        self.forecasts = defaultdict(dict)
        self.latest = None
        self.config = _identity((self.initial, profile.version, latency_ms, VERSION))
        for e in journal.events(scope, kinds=("experiment",), raw=True):
            if e.data["config"] != self.config:
                raise ValueError("Paramètres modifiés · créer une expérience distincte")
            self._apply(e)
        self._output.journal = journal

    def _accept(self, at, kind, **data):
        timestamp(at)
        with self._lock:
            if self.latest and at < self.latest:
                return False
            data = _safe(dict(kind_name=kind, config=self.config, **data))
            key = _identity((at, data))
            if self.journal.record(self.scope, "experiment", key, at, **data):
                self._apply(Event("experiment", key, at, data))
                return True
            return False

    def bar(self, market, epic, resolution, closed_at, received_at, high, low, close):
        timestamp(closed_at)
        if (
            closed_at > received_at
            or resolution not in {"H4", "H1", "M15", "M5"}
            or not ZERO < number(low) <= number(close) <= number(high)
        ):
            raise ValueError("Clôture non disponible ou invalide")
        return self._accept(
            received_at,
            "bar",
            market=market,
            epic=epic,
            resolution=resolution,
            closed=closed_at,
            high=high,
            low=low,
            close=close,
        )

    def advice(
        self,
        market,
        epic,
        at,
        idea,
        action,
        expires,
        *,
        side="",
        stop=None,
        target=None,
        bound=None,
        confidence="",
        reference=None,
        horizon=120,
        **archive,
    ):
        timestamp(expires)
        if action not in _ACTIONS or not idea or horizon <= 0:
            raise ValueError("Avis sans identité, action ou horizon")
        if action == "allow" and (
            side not in {"SELL", "BUY"} or any(x is None for x in (stop, target, bound))
        ):
            raise ValueError("Un plan confirmé avec prix limite est requis")
        return self._accept(
            at,
            "advice",
            epic=epic,
            market=market,
            idea=idea,
            action=action,
            expires=expires,
            side=side,
            stop=stop,
            target=target,
            bound=bound,
            confidence=confidence,
            reference=reference,
            horizon=horizon,
            archive=archive,
        )

    def quote(self, market, epic, at, bid, ask, terms=None, *, tradable=True, capacity=None):
        day, _ = periods(at)
        with self._lock:
            if all(
                day == b.current_day
                and epic not in b.pending
                and (not b.holding or b.holding.plan.epic != epic)
                for b in self.books
            ) and not any(
                at >= f.at + timedelta(minutes=f.data["horizon"])
                for f in self.forecasts.get(epic, {}).values()
            ):
                return False
            return self._accept(
                at,
                "quote",
                market=market,
                epic=epic,
                bid=bid,
                ask=ask,
                terms=asdict(terms) if terms else None,
                tradable=tradable,
                capacity=capacity,
            )

    def _apply(self, e):
        d, epic, at = e.data, e.data["epic"], e.at
        self.latest = at
        if d["kind_name"] == "bar":
            self._bar(e)
        elif d["kind_name"] == "advice":
            self._output.record(self.gpt.scope, "analysis", e.event_id, at, **d)
            self.opinions[epic] = e
            if d["action"] in {"allow", "veto", "waiting"}:
                self.forecasts[epic].setdefault(d["idea"], e)
            if d["action"] == "allow" and d["idea"] in self.gpt.used:
                return
            self.gpt.pending.pop(epic, None)
            if d["action"] == "allow" and _dt(d["expires"]) > at:
                self.gpt.propose(
                    Candidate(
                        d["idea"],
                        d["market"],
                        epic,
                        d["side"],
                        number(d["stop"]),
                        number(d["target"]),
                        number(d["bound"]),
                        at,
                        _dt(d["expires"]),
                        d["horizon"],
                        confidence=d["confidence"],
                    )
                )
        else:
            self._quote(e)

    def _bar(self, e):
        d, epic, at = e.data, e.data["epic"], e.at
        frame = d["resolution"]
        series = self.bars[epic, frame]
        close_at = _dt(d["closed"])
        if series and series[-1][0] >= close_at:
            return
        price = number(d["close"])
        series.append((close_at, number(d["high"]), number(d["low"]), price))
        if (
            frame != "M5"
            or len(series) < 2
            or close_at - series[-2][0] != timedelta(minutes=5)
            or at - close_at >= timedelta(minutes=5)
        ):
            return
        h4, h1, zones = (
            [b for b in self.bars[epic, r] if b[0] < close_at] for r in ("H4", "H1", "M15")
        )
        if min(len(h4), len(h1)) < 2 or len(zones) < 4:
            return
        if any(
            close_at - rows[-1][0] > timedelta(minutes=n)
            for rows, n in ((h4, 240), (h1, 60), (zones, 15))
        ):
            return
        high = max(r[1] for r in zones[-4:])
        low = min(r[2] for r in zones[-4:])
        up = series[-2][-1] <= high < price
        down = series[-2][-1] >= low > price
        if not (up or down):
            return
        sign = 1 if up else -1
        if any((r[-1][-1] - r[-2][-1]) * sign <= 0 for r in (h4, h1)):
            return
        side = "BUY" if up else "SELL"
        stop = low if up else high
        target = price + 3 * (price - stop)
        if target <= 0:
            return
        veto = ""
        opinion = self.opinions.get(epic)
        if (
            opinion
            and opinion.data["action"] == "veto"
            and opinion.at <= close_at
            and _dt(opinion.data["expires"]) > at
            and opinion.data["side"] in ("", "BOTH", side)
        ):
            veto = opinion.data["idea"]
        self.tech.propose(
            Candidate(
                e.event_id,
                d["market"],
                epic,
                side,
                stop,
                target,
                target,
                at,
                close_at + timedelta(minutes=5),
                120,
                veto=veto,
            )
        )

    def _quote(self, e):
        d, epic, at, key = e.data, e.data["epic"], e.at, e.event_id
        bid, ask, t = number(d["bid"]), number(d["ask"]), _terms(d["terms"])
        usable = (
            d["tradable"] is True
            and ZERO < bid <= ask
            and t
            and t.epic == epic
            and t.fresh
            and t.market_open
            and t.fx is not None
            and number(t.fx) > 0
            and (not t.valid_until or at < t.valid_until)
        )
        for idea, opinion in tuple(self.forecasts.get(epic, {}).items()):
            o = opinion.data
            if at < opinion.at + timedelta(minutes=o["horizon"]):
                continue
            outcome = "données manquantes"
            if (
                usable
                and o["action"] in {"allow", "veto", "waiting"}
                and o["reference"] is not None
                and o["side"] in {"BUY", "SELL"}
                and at <= opinion.at + timedelta(minutes=o["horizon"] + 1)
            ):
                move = (bid - number(o["reference"])) * (1 if o["side"] == "BUY" else -1)
                outcome = "inchangé" if not move else "juste" if move > 0 else "contraire"
            self._output.record(
                self.gpt.scope,
                "direction",
                opinion.event_id,
                at,
                idea=o["idea"],
                confidence=o["confidence"],
                outcome=outcome,
            )
            del self.forecasts[epic][idea]
        for b in self.books:
            if b.current_day != periods(at)[0]:
                b.update(at, key + "/base", d["market"])
            if b.holding and b.holding.plan.epic == epic and usable:
                b.monitor(at, key, bid, ask, t)
            c = b.pending.get(epic)
            if c and at > c.at and at >= c.at + self.latency:
                del b.pending[epic]
                if at >= c.expires:
                    b.decision(c, at, "incident", ["Expiration sans exécution"])
                elif not usable:
                    b.decision(c, at, "missing", ["Marché ou données indisponibles"])
                else:
                    b.enter(c, at, bid, ask, t, d["capacity"])
            b.update(at, key, d["market"])


@dataclass(frozen=True)
class Comparison:
    sessions: tuple
    gpt: Decimal | None
    technical: Decimal | None
    difference: Decimal | None
    interval: tuple | None
    costs: Decimal | None
    after_api: Decimal | None
    estimated: int
    missed: Decimal
    avoided: Decimal
    vetoes: int
    unavailable: int
    differences: dict
    quality: dict
    metrics: dict


def _sessions(events, selection):
    result = {}
    last = None
    for e in events:
        if e.kind != "equity":
            continue
        value = number(e.data["equity"])
        if selection.includes(e.day):
            result.setdefault(e.day, ZERO)
            if last is not None:
                result[e.day] += value - last - number(e.data.get("flow", 0))
        last = value
    return result


def compare(
    journal: HealthJournal,
    scope: Scope,
    selection: Filter = _DEFAULT_FILTER,
    sampling: Sampling = _DEFAULT_SAMPLING,
) -> Comparison:
    """Compare les mêmes dates, y compris les jours observés sans position."""
    arms = {
        arm: journal.events(
            virtual(scope, arm),
            kinds=("analysis", "direction", "decision", "fill", "fee", "equity"),
        )
        for arm in (GPT, TECH)
    }
    dates = Filter(start=selection.start, end=selection.end)
    daily = {arm: _sessions(rows, dates) for arm, rows in arms.items()}
    common = tuple(sorted(daily[GPT].keys() & daily[TECH].keys()))
    delta = {d: daily[GPT][d] - daily[TECH][d] for d in common}
    gpt = sum((daily[GPT][d] for d in common), ZERO) if common else None
    tech = sum((daily[TECH][d] for d in common), ZERO) if common else None
    costs, estimated, _ = api_cost(journal.events(scope, kinds=("api",)), dates)
    diff = gpt - tech if common else None
    quality = Counter()
    advisory = {
        e.data["idea"]: e for e in arms[GPT] if e.kind == "analysis" and dates.includes(e.day)
    }
    for e in advisory.values():
        quality[e.data["action"]] += 1
    for e in arms[GPT]:
        if e.kind == "direction" and dates.includes(e.day):
            quality[f"{e.data['confidence'] or 'N/D'} · {e.data['outcome']}"] += 1
        if e.kind == "decision" and dates.includes(e.day):
            quality[e.data["stage"]] += 1
            if any("Expiration" in r for r in e.data.get("reasons", ())):
                quality["Expiré sans exécution"] += 1
        if e.kind == "fill" and dates.includes(e.day) and not e.data["opening"]:
            quality[e.data["outcome"]] += 1
    opportunities = [
        e
        for e in arms[TECH]
        if e.kind == "decision" and e.data["stage"] == "triggered" and dates.includes(e.day)
    ]
    covered = sum(
        any(
            o.at <= e.at < _dt(o.data["expires"])
            and o.data["epic"] == e.data["epic"]
            and o.data["action"] in {"allow", "veto", "waiting"}
            for o in advisory.values()
        )
        for e in opportunities
    )
    if opportunities:
        quality[f"Occasions techniques avec avis / {len(opportunities)}"] = covered
    vetoes = {}
    metrics = {}
    for arm, events in arms.items():
        rows = select(reconcile(events), dates)
        stats = statistics(rows)
        if arm == TECH:
            for p in rows:
                if (
                    p.net is not None
                    and p.meta.get("veto")
                    and p.closed.astimezone(PARIS).date() in common
                ):
                    vetoes.setdefault(p.meta["veto"], p.net)
        curve = capital_curve(events, dates)
        elapsed = sum((p.closed - p.opened for p in rows), timedelta())
        metrics[arm] = {
            "return": curve.performance,
            "drawdown": max(curve.drawdowns, default=None),
            "turnover": sum(stats.volumes.values(), ZERO) / curve.average_equity
            if curve.average_equity
            else None,
            "seconds": int(elapsed.total_seconds()),
            "positions": stats.count,
            "delay_ms": sum(p.meta["delay_ms"] for p in rows) // len(rows) if rows else None,
            "sessions": len(daily[arm]),
        }
    return Comparison(
        common,
        gpt,
        tech,
        diff,
        interval({d: [v] for d, v in delta.items()}, sampling),
        costs,
        diff - costs if diff is not None and costs is not None else None,
        estimated,
        sum((max(ZERO, v) for v in vetoes.values()), ZERO),
        sum((max(ZERO, -v) for v in vetoes.values()), ZERO),
        len(vetoes),
        len(daily[GPT].keys() ^ daily[TECH].keys()),
        delta,
        dict(quality),
        metrics,
    )
