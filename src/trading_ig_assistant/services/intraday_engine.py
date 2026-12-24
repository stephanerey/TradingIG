"""Intraday 1.1. Pure event reducer, no broker, network or order capability."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS

from .historical_timeframe_comparison import MINUTE, PARIS, Minute
from .intraday_signal import Setup, build_m1_control, build_setup, depth, qualify

if TYPE_CHECKING:
    from .demo_calendar import Protection
    from .intraday_context import Bias
    from .intraday_money import MoneyEvidence, MoneyResult

START = datetime(2026, 12, 19, tzinfo=PARIS).astimezone(UTC)
MARKETS = {
    "IX.D.CAC.IMF.IP": "FRANCE_40",
    "CS.D.CFEGOLD.CEF.IP": "SPOT_GOLD",
    "IX.D.NASDAQ.IEN.IP": "US_TECH_100",
    "EN.D.CL.FWE3.IP": "US_CRUDE",
}
ZERO = Decimal(0)
EARLIEST = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Quote:
    epic: str
    bid: Decimal
    ask: Decimal
    observed: datetime
    received: datetime
    reconstructed: bool = False


@dataclass(frozen=True)
class Context:
    epic: str
    at: datetime
    bias: Bias | None = None
    holds: tuple[Protection, ...] = ()
    quota: str = ""
    evidence: MoneyEvidence | None = None

    def covered(self, now):
        return bool(self.at <= now and self.bias and self.bias.valid(self.epic, now))


@dataclass
class Track:
    bars: dict[datetime, Minute] = field(default_factory=dict)
    series: str = ""
    pending: dict[int, Setup] = field(default_factory=dict)
    windows: dict[int, int] = field(default_factory=lambda: {90: 0, 180: 0})
    streak: int = 0
    m15: int = 0
    gaps: int = 0
    reason: str = "Attente des paires BID/ASK M1"
    sign: int = 0
    last: Quote | None = None
    ctx: Context | None = None
    coverage: int = 0
    minutes: int = 0
    changed: int = 0
    last_money: MoneyResult | None = None
    last_end: str = ""
    assisted: str = ""
    evaluated: datetime = EARLIEST


@dataclass
class Position:
    epic: str
    lane: str
    opened: datetime
    deadline: datetime
    sign: int
    entry: Decimal
    stop: Decimal
    target: Decimal
    money: MoneyResult | None = None
    missing: bool = False


def cutoff(t: datetime, cap: int) -> datetime:
    cut = t.astimezone(PARIS).replace(hour=21, minute=0, second=0, microsecond=0)
    return min(t + cap * MINUTE, cut.astimezone(UTC))


def _exit(p: Position, opening, low, high, current, due):
    """Only the currently received price or closed M1 range is knowable."""
    sign, sl, tp = p.sign, p.stop, p.target
    if sign * (opening - sl) <= 0:
        return "stop_gap", opening
    if sign * (opening - tp) >= 0:
        return "limit_gap", tp
    stopped = low <= sl if sign == 1 else high >= sl
    hit = high >= tp if sign == 1 else low <= tp
    if stopped:
        return ("double_stop" if hit else "stop"), sl
    if hit:
        return "limit", tp
    if due:
        return "time", current
    return "", None


class IntradayEngine:
    """One clock for all instruments. Parallel portfolios never share slots."""

    def __init__(self, *, historical=False, legacy=False, m1=False, start=START):
        if not historical and (legacy or m1):
            raise ValueError("Témoins uniquement en rejeu")
        self.historical, self.legacy, self.m1 = historical, legacy, m1
        self.start = start
        self.now = EARLIEST
        self.tracks = {e: Track() for e in MARKETS}
        self.opened: dict[tuple[str, str], Position] = {}
        self.released: dict[tuple[str, str], datetime] = {}
        self.lift: dict[tuple[str, int, str], datetime] = {}
        self.realized = defaultdict(Decimal)
        self.unknown = set()
        self.records: list[dict] = []

    def log(self, epic, event, lane="", **data):
        self.records.append(dict(utc=self.now, epic=epic, event=event, lane=lane, **data))

    def advance(self, now):
        if now.utcoffset() != UTC.utcoffset(now) or now < self.now:
            raise ValueError("Horloge UTC non monotone")
        self.now = now
        if not self.historical:
            for epic, tr in self.tracks.items():
                # At this point no valid minute can still arrive for the next slot.
                if tr.streak and tr.bars and now >= next(reversed(tr.bars)) + 3 * MINUTE:
                    self.interrupt(epic, "Interruption de la série M1")
        for key, p in tuple(self.opened.items()):
            if p.missing and now >= p.deadline:
                del self.opened[key]
                self.released[key] = p.deadline
            elif (
                not p.missing
                and not self.historical
                and (now - p.deadline).total_seconds() > QUOTE_FRESHNESS_SECONDS
            ):
                self._finish(p, "Échéance sans cours frais", None)

    def _finish(self, p, status, price):
        key = (p.epic, p.lane)
        track = self.tracks[p.epic]
        value = net = None
        movement = p.sign * (price - p.entry) if price is not None else None
        if movement is not None:
            net = movement / abs(p.entry - p.stop)
        if p.money:
            from .intraday_money import close_money

            if movement is not None:
                evidence = track.ctx.evidence if track.ctx else None
                value = close_money(p.money, movement, evidence, self.now)
            day = min(self.now, p.deadline).astimezone(PARIS).date()
            if value is None:
                self.unknown.add((p.lane, day))
            else:
                self.realized[p.lane, day] += value
        if price is None and self.now < p.deadline:
            p.missing = True
        else:
            del self.opened[key]
            self.released[key] = p.deadline if price is None else self.now
        minutes = (self.now - p.opened) // MINUTE if price is not None else None
        self.log(
            p.epic,
            "exit",
            p.lane,
            opened=p.opened,
            price=price,
            status=status,
            minutes=minutes,
            net_R=net,
            net_eur=value,
            released=p.deadline if price is None else self.now,
        )
        if p.lane == "D":
            track.last_end = f"{status} · {net:+.2f} R" if net is not None else "Issue inconnue"
            track.reason = "Sortie simulée · " + track.last_end

    def interrupt(self, epic, reason):
        tr = self.tracks[epic]
        tr.pending.clear()
        tr.bars.clear()
        tr.streak = tr.m15 = tr.sign = 0
        tr.gaps += 1
        tr.reason = reason
        self.log(epic, "gap", reason=reason)
        for p in tuple(self.opened.values()):
            if p.epic == epic and not p.missing:
                self._finish(p, reason, None)

    def context(self, ctx: Context):
        self.advance(max(self.now, ctx.at))
        tr = self.tracks[ctx.epic]
        tr.ctx = ctx
        for h in ctx.holds:
            if h.market != MARKETS[ctx.epic] or h.received > ctx.at:
                continue
            for sign in (1, -1):
                if ("buy" if sign == 1 else "sell") in h.sides and h.start <= ctx.at < h.end:
                    key = (ctx.epic, sign, "common")
                    self.lift[key] = max(self.lift.get(key, EARLIEST), h.end)
        self.log(
            ctx.epic,
            "context",
            quota=ctx.quota,
            covered=ctx.covered(ctx.at),
            bias=asdict(ctx.bias) if ctx.bias else None,
            protections=[asdict(x) for x in ctx.holds],
        )

    def minute(self, bar: Minute, series="chart", *, warm=False):
        if not warm:
            self.advance(max(self.now, bar.available))
        epic, t = bar.epic, bar.bid.timestamp_utc
        tr = self.tracks[epic]
        if tr.bars:
            last = next(reversed(tr.bars))
            if t <= last:
                return
            if t != last + MINUTE or series != tr.series:
                if warm:
                    tr.bars.clear()
                    tr.m15 = 0
                else:
                    self.interrupt(epic, "Interruption de la série M1")
        tr.series = series
        tr.bars[t] = bar
        end = t + MINUTE
        if len(tr.bars) == 1 or end.minute % 15 == 0:
            tr.m15 = depth(tr.bars, end)
        if warm:
            return
        if self.historical:
            for p in tuple(self.opened.values()):
                if p.epic != epic or p.missing or t < p.opened:
                    continue
                side = bar.bid if p.sign == 1 else bar.ask
                status, price = _exit(
                    p, side.open, side.low, side.high, side.close, end >= p.deadline
                )
                if status:
                    self._finish(p, status, price)
        if t < self.start:
            tr.reason = "Préparation · début le 19/12/2026 à 00 h Paris"
            return
        tr.minutes += 1
        covered = bool(tr.ctx and tr.ctx.covered(self.now))
        tr.coverage += int(covered)
        tr.streak += 1
        # Count observed M1 start windows AFTER 24 aligned M15, never look ahead.
        for n in tr.windows:
            a = end - n * MINUTE
            if (
                tr.streak >= n
                and a.astimezone(PARIS).hour < 20
                and cutoff(a, n) == end
                and a - (360 + a.minute % 15) * MINUTE in tr.bars
            ):
                tr.windows[n] += 1
                self.log(epic, "window", start=a, duration=n, end=end)
        self.log(
            epic,
            "minute",
            end=end,
            available=bar.available,
            m15=tr.m15,
            covered=covered,
            quota=tr.ctx.quota if tr.ctx else "",
        )
        if tr.m15 < 24:
            tr.reason = f"M15 {tr.m15}/24 · {24 - tr.m15} clôtures à recevoir"
        if t <= tr.evaluated:
            return
        tr.evaluated = t
        if t.minute % 5 == 0:
            setup, reason = build_setup(tr.bars, t)
            if setup and setup.ready < self.now:
                setup = replace(setup, ready=self.now)
            tr.sign = setup.sign if setup else 0
            tr.reason = reason or "Contrôles prêts · attendre le premier cours"
            self.log(
                epic, "signal", closed=t, reason=reason, setup=asdict(setup) if setup else None
            )
            if setup:
                tr.pending[5] = setup
        if self.m1 and tr.m15 >= 24:
            setup, _ = build_m1_control(tr.bars, t)
            if setup:
                tr.pending[1] = setup

    def quote(self, q: Quote):
        self.advance(max(self.now, q.received))
        tr = self.tracks[q.epic]
        if (
            q.reconstructed != self.historical
            or not q.bid.is_finite()
            or not q.ask.is_finite()
            or not 0 < q.bid < q.ask
            or not 0 <= (self.now - q.observed).total_seconds() <= QUOTE_FRESHNESS_SECONDS
            or (tr.last and q.observed < tr.last.observed)
        ):
            return
        previous = tr.last
        tr.last = q
        if not self.historical:
            for p in tuple(self.opened.values()):
                if (
                    p.epic == q.epic
                    and not p.missing
                    and q.received > p.opened
                    and q.observed >= p.opened
                ):
                    mark = q.bid if p.sign == 1 else q.ask
                    status, price = _exit(p, mark, mark, mark, mark, q.observed >= p.deadline)
                    if status:
                        self._finish(p, status, price)
        for step, setup in list(tr.pending.items()):
            if q.received <= setup.ready or q.observed < setup.ready:
                continue
            del tr.pending[step]
            levels, reason = qualify(setup, q.bid, q.ask, self.now)
            if self.historical and (
                self.now != setup.ready.replace(second=0, microsecond=0) + MINUTE
                or previous is None
                or previous.observed != self.now - MINUTE
            ):
                reason = "Première ouverture M1 absente"
            self.log(
                q.epic,
                "quote",
                closed=setup.closed,
                ready=setup.ready,
                step=step,
                bid=q.bid,
                ask=q.ask,
                observed=q.observed,
                received=q.received,
                basis="M1" if self.historical else "tick",
                reason=reason,
                sign=setup.sign,
                context_at=tr.ctx.at if tr.ctx else None,
            )
            if reason:
                if step == 5:
                    tr.reason = reason
                continue
            self._candidate(q, setup, levels)

    def _arbitrate(self, s, ctx):
        if ctx.quota == "Contrôles en attente":
            return "Protections non vérifiables", ""
        sign = "buy" if s.sign == 1 else "sell"
        key = (s.epic, s.sign, "common")
        delay = (s.epic, s.sign, "bias")
        for h in ctx.holds:
            if (
                h.market == MARKETS[s.epic]
                and sign in h.sides
                and h.received <= self.now
                and h.end <= self.now
            ):
                self.lift[key] = max(self.lift.get(key, EARLIEST), h.end)
            if (
                h.market == MARKETS[s.epic]
                and sign in h.sides
                and h.received <= self.now
                and h.start <= self.now < h.end
            ):
                self.lift[key] = max(self.lift.get(key, EARLIEST), h.end)
                side = "achat" if s.sign == 1 else "vente"
                return f"Suspension {side} · {h.title} · jusqu’au {h.end.isoformat()}", ""
        if s.closed <= self.lift.get(key, EARLIEST):
            return "Nouvelle clôture M5 après suspension requise", ""
        if ctx.covered(self.now) and ctx.bias.side == -s.sign:
            self.lift[delay] = ctx.bias.expires
            return "", "Opposition motivée jusqu’au " + ctx.bias.expires.isoformat()
        if s.closed <= self.lift.get(delay, EARLIEST):
            return "", "Nouvelle clôture M5 après report requise"
        return "", ""

    def _busy(self, epic, lane, signal):
        siblings = ("syncB", "syncD") if lane.startswith("sync") else (lane,)
        if any((epic, other) in self.opened for other in siblings):
            return "occupied"
        for other in siblings:
            key = epic, other
            if not self.legacy and lane != "M1" and signal <= self.released.get(key, EARLIEST):
                return "previous_signal"
        return ""

    def _floating(self, lane):
        from .intraday_money import close_money

        total = ZERO
        for p in self.opened.values():
            if p.lane != lane:
                continue
            tr = self.tracks[p.epic]
            last = tr.last
            if (
                p.missing
                or not last
                or not tr.ctx
                or (self.now - last.observed).total_seconds() > QUOTE_FRESHNESS_SECONDS
            ):
                return None
            price = last.bid if p.sign == 1 else last.ask
            value = close_money(p.money, p.sign * (price - p.entry), tr.ctx.evidence, self.now)
            if value is None:
                return None
            total += value
        return total

    def _candidate(self, q, s, levels):
        epic, at = q.epic, self.now
        tr = self.tracks[epic]
        ctx = tr.ctx or Context(epic, self.now)
        entry = q.ask if s.sign == 1 else q.bid
        lanes = ["D", "B", "syncD", "syncB", "GPT", "eurD", "eurB", "eurGPT"]
        if self.historical:
            lanes.append("C")
        if s.signal_minutes == 1:
            lanes = ["M1"]
        hold, opposition = self._arbitrate(s, ctx) if s.signal_minutes == 5 else ("", "")
        # Decide synchronised availability before either member is inserted.
        busy = {lane: self._busy(epic, lane, s.closed) for lane in lanes}
        day = at.astimezone(PARIS).date()
        covered = ctx.covered(at)
        for lane in lanes:
            assisted = lane.endswith("GPT")
            stop, target = levels["B" if lane.endswith("B") else "D"]
            reason = busy[lane] or hold
            money = None
            if not reason and lane.startswith("eur"):
                from .intraday_money import assess_money

                if (lane, day) in self.unknown:
                    reason = "Résultat du jour inconnu"
                else:
                    money = assess_money(
                        epic=epic,
                        side=s.sign,
                        entry=entry,
                        stop=stop,
                        target=target,
                        spread=q.ask - q.bid,
                        now=at,
                        evidence=ctx.evidence,
                        opened=tuple(p.money for p in self.opened.values() if p.lane == lane),
                        realized_eur=self.realized[lane, day],
                        floating_eur=self._floating(lane),
                    )
                    if money.accepted:
                        stop, target = money.stop, money.target
                    else:
                        reason = money.state
                if lane == "eurD":
                    tr.last_money = money
            before = reason or "enter"
            if assisted and not reason:
                reason = opposition
            action = reason or "enter"
            if lane == "D":
                tr.reason = {
                    "occupied": "Contrat déjà occupé",
                    "previous_signal": "Nouvelle M5 requise",
                    "enter": "Entrée D simulée",
                }.get(action, action)
            if lane == "GPT":
                tr.changed += int(before != action)
                tr.assisted = reason or ("Avis favorable" if covered else "Technique seule")
            cap = 90 if lane == "C" else 180
            deadline = cutoff(at, cap)
            self.log(
                epic,
                "candidate",
                lane,
                closed=s.closed,
                ready=s.ready,
                sign=s.sign,
                entry=entry,
                stop=stop,
                target=target,
                deadline=deadline,
                before=before,
                action=action,
                covered=covered,
                changed=action != before,
                advice_received=ctx.bias.received if ctx.bias else None,
                sources=ctx.bias.sources if ctx.bias else (),
                quota=ctx.quota,
                money=asdict(money) if money else None,
            )
            if not reason:
                self.opened[epic, lane] = Position(
                    epic, lane, at, deadline, s.sign, entry, stop, target, money
                )

    def finish_replay(self):
        for p in tuple(self.opened.values()):
            if not p.missing:
                self._finish(p, "Fin de série", None)
