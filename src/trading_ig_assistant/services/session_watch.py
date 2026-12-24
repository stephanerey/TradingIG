"""Suivi de séance prospectif. Aucune horloge implicite ni dépendance au courtier."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal as D
from typing import TYPE_CHECKING, Literal

from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .session_history import Bar

MAX_AGE = timedelta(seconds=QUOTE_FRESHNESS_SECONDS)


def utc(at: datetime | None) -> bool:
    return isinstance(at, datetime) and at.utcoffset() == timedelta(0)


def positive(value: D | None) -> bool:
    return isinstance(value, D) and value.is_finite() and value > 0


@dataclass(frozen=True)
class Thesis:
    """Prix d'entrée sur le côté exécutable, stop et limite sur le côté de sortie."""

    version: str
    epic: str
    side: Literal["BUY", "SELL"]
    basis: Literal["BID", "ASK"]
    zone_id: str
    low: D
    high: D
    trigger: D
    cap: D
    invalidation: D
    stop: D
    target: D
    created: datetime
    expires: datetime
    minutes: int = 5
    required: int = 2
    retest: bool = False
    allow_return: bool = True
    entry_minutes: int = 5
    hold_minutes: int | None = None
    rationale: str = ""
    origin: str = "local"
    review: datetime | None = None
    expiry: str = ""
    kind: Literal["breakout", "retest", "rebound"] = "breakout"

    def __post_init__(self):
        if (
            not all(
                isinstance(s, str) and s.strip() for s in (self.epic, self.zone_id, self.version)
            )
            or self.side not in ("BUY", "SELL")
            or self.basis not in ("BID", "ASK")
            or self.kind not in ("breakout", "retest", "rebound")
            or type(self.retest) is not bool
            or type(self.allow_return) is not bool
        ):
            raise ValueError("Identité, sens ou déclencheur du plan invalide")
        delays = (self.minutes, self.required, self.entry_minutes)
        if self.hold_minutes is not None:
            delays += (self.hold_minutes,)
        if (
            not utc(self.created)
            or not utc(self.expires)
            or self.expires <= self.created
            or self.review is not None
            and not (utc(self.review) and self.created < self.review <= self.expires)
            or any(type(n) is not int or n <= 0 for n in delays)
        ):
            raise ValueError("Chronologie UTC ou délai du plan invalide")
        prices = (self.stop, self.invalidation, self.trigger, self.cap, self.target)
        if (
            not all(positive(x) for x in (*prices, self.low, self.high))
            or not self.low <= self.trigger <= self.high
            or any(self.sign * (b - a) <= 0 for a, b in zip(prices[:-1], prices[1:], strict=True))
        ):
            raise ValueError("Géométrie du plan incohérente")

    @property
    def sign(self) -> int:
        return 1 if self.side == "BUY" else -1

    @property
    def operator(self) -> str:
        return ">" if self.side == "BUY" else "<"


@dataclass(frozen=True)
class Quote:
    epic: str
    bid: D
    ask: D
    at: datetime
    expiry: str = ""
    observed: datetime | None = None

    def fresh(self, plan: Thesis, now: datetime) -> bool:
        seen = self.observed if self.observed is not None else self.at
        return (
            self.epic == plan.epic
            and self.expiry == plan.expiry
            and positive(self.bid)
            and positive(self.ask)
            and self.bid < self.ask
            and utc(seen)
            and utc(self.at)
            and utc(now)
            and seen <= self.at <= now
            and now - seen <= MAX_AGE
        )


@dataclass(frozen=True)
class Context:
    """Avis déjà rattaché au contrat et aux sources par le validateur local."""

    action: Literal["absent", "neutral", "favor", "strengthen", "suspend", "expired"] = "absent"
    reason: str = ""
    source: str = ""
    until: datetime | None = None
    received: datetime | None = None

    def current(self, now: datetime) -> Context:
        if self.action in ("absent", "expired"):
            return self
        if self.action == "neutral" and self.until is None:
            return self
        if not (
            utc(self.received)
            and utc(self.until)
            and self.received <= now
            and self.received < self.until
            and self.reason.strip()
            and self.source.strip()
            and self.action in ("neutral", "favor", "strengthen", "suspend")
        ):
            return Context(reason="Veille non qualifiée · suivi technique seul")
        if now >= self.until:
            return replace(self, action="expired", reason="Veille expirée · suivi technique seul")
        return self


@dataclass(frozen=True)
class Watch:
    thesis: Thesis
    state: str = "watching"
    count: int = 0
    reason: str = "Sous surveillance dans TradingIG · en attente de clôtures"
    context: Context = Context()
    quote: Quote | None = None
    confirmed: datetime | None = None
    entry_until: datetime | None = None
    interrupted: datetime | None = None
    last_end: datetime | None = None
    restart: datetime | None = None
    alerted: datetime | None = None
    exit_at: datetime | None = None
    exit_price: D | None = None
    refused: Quote | None = None

    @property
    def required(self) -> int:
        return self.thesis.required + int(self.context.action == "strengthen")

    @property
    def terminal(self) -> bool:
        return self.state in ("invalid", "expired", "suspended", "missed", "closed")


def _reset(w: Watch, now: datetime, reason: str) -> Watch:
    return replace(
        w,
        state="watching",
        count=0,
        reason=reason,
        confirmed=None,
        entry_until=None,
        restart=now,
        last_end=None,
    )


def _interrupt(w: Watch, now: datetime) -> Watch:
    return replace(
        _reset(w, now, "Suivi interrompu · nouvelles clôtures requises"), interrupted=now
    )


def _bar(w: Watch, b: Bar, now: datetime) -> Watch:
    t = w.thesis
    if b.minutes != t.minutes or not utc(b.start) or not utc(b.ready):
        return w
    end = b.start + timedelta(minutes=t.minutes)
    if (
        not end <= b.ready <= now
        or end <= (w.restart or t.created)
        or w.last_end is not None
        and b.start < w.last_end
    ):
        return w
    if (
        not all(positive(v) for v in (b.open, b.low, b.high, b.close))
        or not b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high
    ):
        return _interrupt(w, now)
    if t.sign * (b.close - t.invalidation) < 0:
        return replace(w, state="invalid", count=0, reason="Structure invalidée en clôture")
    # La clôture peut invalider, mais les extrêmes d'une bougie commencée avant
    # la réception ne prouvent ni un retest ni un franchissement postérieur.
    if b.start < (w.restart or t.created):
        return w
    if w.last_end is not None and b.start != w.last_end:
        w = _interrupt(w, b.start)
    w = replace(w, last_end=end)
    if (
        t.side == "BUY"
        and t.basis == "BID"
        and b.high >= t.target
        or t.side == "SELL"
        and t.basis == "ASK"
        and b.low <= t.target
    ):
        return replace(w, state="missed", reason="Objectif déjà atteint avant l’entrée")
    beyond = t.sign * (b.close - t.trigger) > 0
    touched = b.low <= t.high and b.high >= t.low
    if w.state == "confirmed":
        if beyond:
            return w
        if not t.allow_return:
            return replace(w, state="missed", reason="Cassure non tenue · retour exclu")
        return _reset(w, end, "Cassure non tenue · confirmer à nouveau")
    if w.state == "retest":
        if not (touched and beyond):
            return w
    else:
        rebound = t.kind == "rebound" and w.count == 0
        count = w.count + 1 if beyond and (not rebound or touched) else 0
        w = replace(w, count=count, reason=f"Clôtures consécutives · {count}/{w.required}")
        if count < w.required:
            return w
        if t.retest or t.kind == "retest":
            return replace(w, state="retest", reason="Attendre le retest et une clôture favorable")
    # Une vieille clôture arrivée en lot ne rouvre jamais son délai d'entrée.
    deadline = min(t.expires, end + timedelta(minutes=t.entry_minutes))
    if now >= deadline:
        return _reset(w, end, "Confirmation trop tardive · nouvelles clôtures requises")
    return replace(
        w,
        state="confirmed",
        confirmed=now,
        entry_until=deadline,
        reason="Confirmé · attendre une nouvelle paire Vente/Achat",
    )


def _price(w: Watch, q: Quote, now: datetime) -> Watch:
    t = w.thesis
    seen = q.observed or q.at
    if seen < (w.interrupted or t.created):
        return w
    entry, exit_ = (q.ask, q.bid) if t.side == "BUY" else (q.bid, q.ask)
    if t.sign * (exit_ - t.target) >= 0:
        return replace(w, state="missed", reason="Objectif déjà atteint avant l’entrée")
    if w.state != "confirmed" or seen <= w.confirmed:
        return w
    basis = q.bid if t.basis == "BID" else q.ask
    if (
        t.sign * (entry - t.cap) > 0
        or t.sign * (basis - t.trigger) <= 0
        or t.sign * (exit_ - t.stop) <= 0
    ):
        reason = "Premier prix hors zone"
        if not t.allow_return:
            return replace(w, state="missed", reason=reason + " · retour exclu", refused=q)
        return replace(_reset(w, now, reason + " · retour et nouvelles clôtures requis"), refused=q)
    return replace(
        w,
        state="alert",
        quote=q,
        alerted=now,
        reason="Alerte locale · prix conforme, aucun ordre chez IG",
    )


def _exit(w: Watch, now: datetime, quote: Quote | None, interrupted: bool) -> Watch:
    t = w.thesis
    limit = w.alerted + timedelta(minutes=t.hold_minutes) if t.hold_minutes else None
    if interrupted or limit and now - limit > MAX_AGE:
        return replace(
            w,
            state="closed",
            exit_at=now,
            interrupted=now,
            reason="Suivi interrompu · issue de la simulation inconnue",
        )
    if quote is None or not quote.fresh(t, now) or (quote.observed or quote.at) <= w.alerted:
        return w
    price = quote.bid if t.side == "BUY" else quote.ask
    if t.sign * (price - t.stop) <= 0:
        reason = "Stop atteint"
    elif t.sign * (price - t.target) >= 0:
        reason, price = "Limite atteinte", t.target
    elif limit and (quote.observed or quote.at) >= limit:
        reason = "Durée de détention atteinte"
    else:
        return w
    return replace(w, state="closed", reason=reason, exit_at=now, exit_price=price)


def advance(
    watch: Watch,
    now: datetime,
    *,
    bars: Iterable[Bar] = (),
    basis: str = "BID",
    quote: Quote | None = None,
    context: Context | None = None,
    interruption: bool = False,
) -> Watch:
    """Appeler par ordre de réception, avec les clôtures du contrat exact dans l'ordre UTC."""
    w, t = watch, watch.thesis
    if not utc(now) or now < t.created:
        raise ValueError("Horloge UTC antérieure au plan")
    if w.terminal:
        return w
    if w.state == "alert":
        return _exit(w, now, quote, interruption)
    if now >= t.expires:
        return replace(w, state="expired", reason="Thèse expirée · nouvelle analyse requise")
    ctx = (context or w.context).current(now)
    if ctx.action == "suspend":
        w = _reset(w, now, "Entrée suspendue · " + ctx.reason + " · nouvelle analyse requise")
        return replace(w, state="suspended", context=ctx)
    if (ctx.action == "strengthen") != (w.context.action == "strengthen"):
        w = _reset(w, now, "Exigence modifiée · nouvelles clôtures requises")
    if ctx != w.context:
        w = replace(w, context=ctx)
    if interruption:
        return _interrupt(w, now)
    if basis == t.basis:
        for bar in bars:
            w = _bar(w, bar, now)
            if w.terminal:
                return w
    if w.entry_until is not None and now >= w.entry_until:
        if not t.allow_return:
            return replace(w, state="missed", reason="Délai d’entrée écoulé")
        w = _reset(w, now, "Délai d’entrée écoulé · nouvelles clôtures requises")
    if w.last_end and now - w.last_end > timedelta(minutes=t.minutes) + MAX_AGE:
        return _interrupt(w, now)
    if quote is not None and quote.fresh(t, now):
        w = _price(w, quote, now)
    return w
