"""Journal append-only et projections de positions économiques, sans dépendance Qt ou IG."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from threading import RLock
from typing import Any

from trading_ig_assistant.utils.redaction import is_secret_key

from .capital import PARIS, ZERO, number, timestamp

D = Decimal
WINDOWS = (0, 20, 50, 100)
DIMENSIONS = ("strategy", "version", "market", "side", "setup", "horizon")
STAGES = {
    "observed": "Idée",
    "waiting": "Confirmation attendue",
    "triggered": "Déclenchement",
    "price": "Prix",
    "cost": "Frais",
    "ratio": "Ratio",
    "size": "Taille",
    "risk": "Protection",
    "incident": "Incident",
    "missing": "Données manquantes",
    "opened": "Ouverture",
}
REFUSALS = frozenset(STAGES) - {"observed", "waiting", "triggered", "opened"}
_SECRET = re.compile(r"(?i)\b(?:bearer\s+|sk-[\w-]{12,}|(?:password|cst|xst|api.key)\s*[:=])")


def _safe(value: Any) -> Any:
    if isinstance(value, dict):
        for k in value:
            if is_secret_key(k) or k.lower() in {"account_id", "xst", "credentials", "headers"}:
                raise ValueError("Champ sensible interdit dans le journal")
        return {k: _safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_safe(v) for v in value]
    if isinstance(value, str) and _SECRET.search(value):
        raise ValueError("Donnée sensible interdite dans le journal")
    if isinstance(value, datetime):
        return timestamp(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(number(value))
    if isinstance(value, float):
        raise ValueError("Utiliser Decimal pour la mesure")
    return value


@dataclass(frozen=True)
class Scope:
    environment: str
    account: str = field(repr=False)
    mode: str

    def __post_init__(self):
        if not all(x.strip() for x in (self.environment, self.account, self.mode)):
            raise ValueError("Compte, mode et environnement obligatoires")
        if not re.fullmatch(r"[a-f0-9]{64}", self.account):
            digest = hashlib.sha256(self.account.encode()).hexdigest()
            object.__setattr__(self, "account", digest)

    @property
    def key(self) -> tuple[str, str, str]:
        return self.environment, self.account, self.mode

    @property
    def label(self) -> str:
        return f"{self.environment} · •••{self.account[:6]} · {self.mode}"


@dataclass(frozen=True)
class Event:
    kind: str
    event_id: str
    at: datetime
    data: dict = field(repr=False)
    sequence: int = 0

    @property
    def day(self):
        return self.at.astimezone(PARIS).date()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS v2_health_events (
 seq INTEGER PRIMARY KEY,
 environment TEXT NOT NULL, account_hash TEXT NOT NULL, mode TEXT NOT NULL,
 kind TEXT NOT NULL, event_id TEXT NOT NULL, stamp TEXT NOT NULL, payload TEXT NOT NULL,
 UNIQUE(environment,account_hash,mode,kind,event_id)
);
CREATE INDEX IF NOT EXISTS v2_health_time
ON v2_health_events(environment,account_hash,mode,stamp,seq);
CREATE TRIGGER IF NOT EXISTS v2_health_immutable BEFORE UPDATE ON v2_health_events
BEGIN SELECT RAISE(ABORT,'Journal immuable'); END;
CREATE TRIGGER IF NOT EXISTS v2_health_no_delete BEFORE DELETE ON v2_health_events
BEGIN SELECT RAISE(ABORT,'Journal immuable'); END;
"""


class HealthJournal:
    """Base V2 uniquement. Aucune connexion au chargement du module."""

    def __init__(self, path: str | Path = ":memory:"):
        self._lock = RLock()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        try:
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            app = self._db.execute("PRAGMA application_id").fetchone()[0]
            empty = not self._db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            if not ((app, version) == (1414088754, 1) or (not app and not version and empty)):
                raise ValueError("Base de santé V2 dédiée requise")
            if empty:
                self._db.executescript(
                    "BEGIN IMMEDIATE;\n"
                    + _SCHEMA
                    + "\nPRAGMA application_id=1414088754; PRAGMA user_version=1; COMMIT;"
                )
            self._db.execute("SELECT seq FROM v2_health_events LIMIT 1")
        except Exception:
            self._db.close()
            raise

    def close(self):
        with self._lock:
            self._db.close()

    def scopes(self) -> tuple[Scope, ...]:
        with self._lock:
            rows = self._db.execute(
                "SELECT DISTINCT environment,account_hash,mode FROM v2_health_events "
                "ORDER BY environment,account_hash,mode"
            )
            return tuple(Scope(*row) for row in rows)

    def record(self, scope: Scope, kind: str, event_id: str, at: datetime, **data) -> bool:
        if not kind or not event_id:
            raise ValueError("Type et identifiant d'événement requis")
        _safe([kind, event_id, scope.environment, scope.mode])
        payload = json.dumps(_safe(data), sort_keys=True, ensure_ascii=False, allow_nan=False)
        stamp = timestamp(at)
        with self._lock, self._db:
            result = self._db.execute(
                "INSERT INTO v2_health_events VALUES (NULL,?,?,?,?,?,?,?) "
                "ON CONFLICT(environment,account_hash,mode,kind,event_id) DO NOTHING",
                (*scope.key, kind, event_id, stamp, payload),
            )
            if result.rowcount:
                return True
            (existing,) = self._db.execute(
                "SELECT payload FROM v2_health_events WHERE environment=? AND account_hash=? "
                "AND mode=? AND kind=? AND event_id=?",
                (*scope.key, kind, event_id),
            ).fetchone()
            if payload != existing:
                raise ValueError("Doublon contradictoire, correction explicite requise")
            return False

    def events(
        self,
        scope: Scope,
        *,
        until: datetime | None = None,
        kinds: tuple[str, ...] = (),
        raw: bool = False,
    ) -> tuple[Event, ...]:
        sql = (
            "SELECT kind,event_id,stamp,payload,seq FROM v2_health_events "
            "WHERE environment=? AND account_hash=? AND mode=?"
        )
        params = list(scope.key)
        if until:
            sql += " AND stamp<=?"
            params.append(timestamp(until))
        if kinds:
            values = (*kinds, "correction") if not raw else kinds
            sql += " AND kind IN (" + ",".join("?" for _ in values) + ")"
            params.extend(values)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY stamp,seq", params).fetchall()
        source = tuple(
            Event(k, i, datetime.fromisoformat(t), json.loads(p), s) for k, i, t, p, s in rows
        )
        if raw:
            return source
        corrected = {(e.kind, e.event_id): e for e in source if e.kind != "correction"}
        for update in source:
            if update.kind == "correction":
                key = (update.data["original_kind"], update.data["original_id"])
                if key in corrected:
                    before = corrected[key]
                    corrected[key] = replace(before, data=before.data | update.data["changes"])
        return tuple(corrected.values())

    def correct(
        self,
        scope: Scope,
        kind: str,
        original_id: str,
        event_id: str,
        at: datetime,
        reason: str,
        **changes,
    ) -> bool:
        if kind not in {"fill", "fee", "equity", "mark", "api"} or not reason.strip():
            raise ValueError("Correction non justifiée ou type immuable")
        if not any(e.event_id == original_id for e in self.events(scope, kinds=(kind,), until=at)):
            raise ValueError("Événement source absent à cette date")
        return self.record(
            scope,
            "correction",
            event_id,
            at,
            original_kind=kind,
            original_id=original_id,
            reason=reason,
            changes=changes,
        )

    def suspended(self, scope: Scope, strategy: str) -> bool:
        return strategy in strategy_locks(self.events(scope, kinds=("review",)))


def strategy_locks(events: Iterable[Event]) -> dict[str, str]:
    locks = {}
    for e in events:
        if e.kind == "review":
            key = e.data["strategy"]
            if e.data["state"] == "suspend":
                locks[key] = e.data["reason"]
            elif e.data["state"] == "resume" and e.data.get("human_review"):
                locks.pop(key, None)
    return locks


@dataclass
class Position:
    key: str
    meta: dict
    opened: datetime
    closed: datetime | None = None
    size: Decimal = ZERO
    average: Decimal = ZERO
    point: Decimal = ZERO
    gross: Decimal = ZERO
    risk: Decimal | None = ZERO
    volume: Decimal = ZERO
    fills: int = 0
    fees: dict[str, Decimal] = field(default_factory=dict)
    provisional: bool = False
    problems: set[str] = field(default_factory=set)
    marks: int = 0
    missing_marks: int = 0
    mfe: Decimal | None = None
    mae: Decimal | None = None
    latent: Decimal | None = None
    reported: list[Decimal | None] = field(default_factory=list)

    @property
    def net(self) -> Decimal | None:
        if self.problems or self.closed is None or self.provisional:
            return None
        return self.gross - sum(self.fees.values(), ZERO)

    @property
    def multiple(self):
        return self.net / self.risk if self.net is not None and self.risk else None

    @property
    def sign(self):
        return 1 if self.meta["side"] == "BUY" else -1

    def charge(self, data: dict):
        self.provisional |= data.get("final", True) is not True
        if data.get("fee") is None:
            self.problems.add("Frais inconnus")
        else:
            category = data.get("category", "Commission")
            self.fees[category] = self.fees.get(category, ZERO) + number(data["fee"])

    def fill(self, e: Event):
        d = e.data
        self.fills += 1
        if any(k in d and d[k] != self.meta.get(k) for k in ("epic", "side", "idea", *DIMENSIONS)):
            self.problems.add("Position ou idée contradictoire")
        if self.closed or type(d.get("opening")) is not bool:
            self.problems.add("Exécution non attribuable")
            return
        qty, price = number(d["quantity"]), number(d["price"])
        if qty <= 0 or price <= 0:
            raise ValueError("Exécution non positive")
        if d["opening"]:
            if self.meta.get("side") not in {"BUY", "SELL"}:
                self.problems.add("Sens inconnu")
            self.average = (self.average * self.size + qty * price) / (self.size + qty)
            self.size += qty
            risk = d.get("risk_eur")
            self.risk = (
                self.risk + number(risk)
                if self.risk is not None and risk is not None and number(risk) > 0
                else None
            )
        elif qty > self.size:
            self.problems.add("Clôture excédentaire, séparer le retournement")
            return
        else:
            self.reported.append(number(d["net"]) if d.get("net") is not None else None)
            self.size -= qty
            if self.size == 0:
                self.closed = e.at
        self.charge(d)
        point = d.get("point_value", self.meta.get("point_value"))
        if point is None or number(point) <= 0:
            self.problems.add("Valeur du point inconnue")
            return
        self.point = number(point)
        if d.get("fx") is None or number(d["fx"]) <= 0:
            self.problems.add("Change daté inconnu")
            return
        multiplier = qty * self.point * number(d["fx"])
        self.volume += price * multiplier
        if not d["opening"]:
            self.gross += (price - self.average) * multiplier * self.sign
        self.latent = None if self.size else ZERO

    def mark(self, d: dict):
        if not self.size or self.problems - {"Frais inconnus"}:
            return
        price = d.get("bid" if self.sign > 0 else "ask")
        if (
            price is None
            or d.get("fx") is None
            or number(d["fx"]) <= 0
            or number(price) <= 0
            or not d.get("fresh", True)
        ):
            self.missing_marks += 1
            self.latent = None
            return
        self.latent = (
            (number(price) - self.average) * self.sign * self.size * self.point * number(d["fx"])
        )
        value = self.latent + self.gross - sum(self.fees.values(), ZERO)
        self.mfe = value if self.mfe is None else max(self.mfe, value)
        self.mae = value if self.mae is None else min(self.mae, value)
        self.marks += 1


def reconcile(events: Iterable[Event]) -> tuple[Position, ...]:
    """Une attribution stable par cycle économique. Une sortie seule reste incomplète."""
    positions: dict[str, Position] = {}
    active: dict[str, dict[str, Position]] = defaultdict(dict)
    for e in events:
        d = e.data
        if e.kind == "mark":
            for p in active.get(d.get("epic"), {}).values():
                p.mark(d)
        elif e.kind in ("fill", "fee"):
            key = d.get("position") or e.event_id
            if key not in positions:
                positions[key] = Position(key, d, e.at)
                if e.kind != "fill" or d.get("opening") is not True or not d.get("position"):
                    positions[key].problems.add("Ouverture non rapprochée")
            p = positions[key]
            if e.kind == "fee":
                p.charge(d)
            else:
                p.fill(e)
                group = active[p.meta.get("epic")]
                if p.size:
                    group[key] = p
                else:
                    group.pop(key, None)
    for p in positions.values():
        if p.closed and p.reported and None not in p.reported:
            difference = p.gross - sum(p.fees.values(), ZERO) - sum(p.reported, ZERO)
            if "Frais inconnus" in p.problems:
                p.fees["Solde déduit du net attesté"] = difference
                p.problems.remove("Frais inconnus")
            elif difference:
                p.problems.add("Écart avec le net attesté")
    return tuple(positions.values())


@dataclass(frozen=True)
class Filter:
    window: int = 0
    strategy: str = ""
    version: str = ""
    market: str = ""
    side: str = ""
    setup: str = ""
    horizon: str = ""
    start: date | None = None
    end: date | None = None

    def matches(self, data: dict) -> bool:
        return all(
            not getattr(self, k) or str(data.get(k, "")) == getattr(self, k) for k in DIMENSIONS
        )

    def includes(self, day: date):
        return (not self.start or self.start <= day) and (not self.end or day <= self.end)


def select(positions: Iterable[Position], selection: Filter = Filter()) -> tuple[Position, ...]:
    if selection.window not in WINDOWS:
        raise ValueError("Fenêtre inconnue")
    closed = sorted(
        (
            p
            for p in positions
            if p.closed
            and selection.matches(p.meta)
            and selection.includes(p.closed.astimezone(PARIS).date())
        ),
        key=lambda p: p.closed,
    )
    return tuple(closed[-selection.window :])


@dataclass(frozen=True)
class Statistics:
    positions: tuple[Position, ...]
    sessions: int
    count: int
    wins: int
    losses: int
    net: Decimal | None
    gross: Decimal | None
    fees: dict[str, Decimal]
    expectancy: Decimal | None
    win_rate: Decimal | None
    profit_factor: Decimal | None
    average_win: Decimal | None
    average_loss: Decimal | None
    streak: int
    worst_streak: int
    r_sum: Decimal | None
    r_mean: Decimal | None
    unknown_risk: int
    mean_seconds: Decimal | None
    volumes: dict[str, Decimal]
    ideas: int
    fills: int

    @property
    def incomplete(self):
        return len(self.positions) - self.count

    @property
    def coverage(self):
        return D(self.count) / len(self.positions) if self.positions else None


def statistics(positions: Iterable[Position]) -> Statistics:
    rows = tuple(positions)
    valid = [p for p in rows if p.net is not None]
    n = len(valid)
    wins = [p.net for p in valid if p.net > 0]
    losses = [-p.net for p in valid if p.net < 0]
    net = sum(wins, ZERO) - sum(losses, ZERO) if n else None
    fees = defaultdict(Decimal)
    volumes = defaultdict(Decimal)
    streak = worst = 0
    multiples = []
    seconds = ZERO
    for p in rows:
        streak = streak + 1 if p.net is not None and p.net < 0 else 0
        worst = max(worst, streak)
        if p.net is None:
            continue
        if p.multiple is not None:
            multiples.append(p.multiple)
        for k, cost in p.fees.items():
            fees[k] += cost
        volumes[p.meta.get("product", p.meta.get("epic", "Indéterminé"))] += p.volume
        delta = p.closed - p.opened
        seconds += D(delta.days * 86400 + delta.seconds) + D(delta.microseconds) / 1000000
    return Statistics(
        rows,
        len({p.closed.astimezone(PARIS).date() for p in rows if p.closed}),
        n,
        len(wins),
        len(losses),
        net,
        sum((p.gross for p in valid), ZERO) if n else None,
        dict(fees),
        net / n if n else None,
        D(len(wins)) / n if n else None,
        sum(wins, ZERO) / sum(losses, ZERO) if losses else None,
        sum(wins, ZERO) / len(wins) if wins else None,
        sum(losses, ZERO) / len(losses) if losses else None,
        streak,
        worst,
        sum(multiples, ZERO) if multiples else None,
        sum(multiples, ZERO) / len(multiples) if multiples else None,
        sum(not p.risk for p in rows),
        seconds / n if n else None,
        dict(volumes),
        len({p.meta.get("idea") for p in rows if p.meta.get("idea")}),
        sum(p.fills for p in rows),
    )


@dataclass(frozen=True)
class CapitalCurve:
    points: tuple[Event, ...]
    units: tuple[Decimal, ...]
    drawdowns: tuple[Decimal, ...]
    equity: Decimal | None
    performance: Decimal | None
    average_equity: Decimal | None
    pnl: Decimal | None
    flows: Decimal
    residual: Decimal | None


def capital_curve(events: Iterable[Event], selection: Filter = Filter()) -> CapitalCurve:
    """Le sommet antérieur à la sélection reste actif. Base et flux fournis par le compte."""
    points, units, drawdowns = [], [], []
    peak = flows = weighted = elapsed = ZERO
    base = last = start = None
    base_dd = ZERO
    unknown = False
    for e in events:
        if e.kind != "equity" or e.data.get("equity") is None:
            continue
        if e.data.get("unit") is None:
            if selection.includes(e.day):
                last = number(e.data["equity"])
                unknown = True
            continue
        unit = number(e.data["unit"])
        equity = number(e.data["equity"])
        peak = max(peak, unit)
        if selection.start and e.day < selection.start:
            base = e
            base_dd = 1 - unit / peak if peak else ZERO
            continue
        if not selection.includes(e.day) or peak <= 0:
            continue
        if not points and base:
            start = number(base.data["unit"])
            points.append(base)
            units.append(start)
            drawdowns.append(base_dd)
            last = number(base.data["equity"])
        if points:
            flows += number(e.data.get("flow", 0))
            duration = e.at - points[-1].at
            seconds = (
                D(duration.days * 86400 + duration.seconds) + D(duration.microseconds) / 1000000
            )
            elapsed += seconds
            weighted += last * seconds
        else:
            start = unit
        points.append(e)
        units.append(unit)
        drawdowns.append(1 - unit / peak)
        last = equity
    if unknown:
        return CapitalCurve((), (), (), last, None, None, None, flows, None)
    pnl = last - number(points[0].data["equity"]) - flows if len(points) > 1 else None
    residual = None
    if pnl is not None:
        final = points[-1].data
        if all(final.get(k) is not None for k in ("realized", "latent_delta", "other_costs")):
            residual = pnl - number(final["realized"]) - number(final["latent_delta"])
            residual += number(final["other_costs"])
    return CapitalCurve(
        tuple(points),
        tuple(units),
        tuple(drawdowns),
        last,
        units[-1] / start - 1 if start and len(points) > 1 else None,
        weighted / elapsed if elapsed > 0 else None,
        pnl,
        flows,
        residual,
    )


@dataclass(frozen=True)
class Funnel:
    day: date
    market: str
    epic: str
    ideas: int
    counts: dict[str, int]
    rejected: int
    refusals: tuple[Event, ...]


def refusal_stage(reason: str) -> str:
    reason = reason.lower()
    for words, stage in (
        (("ratio",), "ratio"),
        (("frais", "coût"), "cost"),
        (("taille", "couverture"), "size"),
        (("absent", "inconnu", "périmé", "indisponible"), "missing"),
        (("prix", "distance", "géométrie", "borne", "ask", "bid"), "price"),
        (("incident", "erreur", "réseau"), "incident"),
    ):
        if any(word in reason for word in words):
            return stage
    return "risk"


def funnel(events: Iterable[Event], selection: Filter = Filter()) -> tuple[Funnel, ...]:
    grouped = defaultdict(list)
    for e in events:
        if e.kind == "decision" and selection.includes(e.day) and selection.matches(e.data):
            grouped[e.day, e.data.get("market", "—"), e.data.get("epic", "—")].append(e)
    result = []
    for key, rows in grouped.items():
        ideas = defaultdict(set)
        refused = {}
        for e in rows:
            idea = e.data.get("idea")
            if not idea:
                continue
            stage = e.data["stage"]
            ideas["observed"].add(idea)
            if stage == "triggered":
                ideas["triggered"].add(idea)
            # A rejected quote can reset the watch to waiting before it publishes its ticket.
            reasons = (e.data.get("ticket") or {}).get("reasons")
            if (
                stage in {"triggered", "observed"}
                and idea in ideas["triggered"]
                and reasons
                and idea not in ideas["opened"]
            ):
                stage = refusal_stage(reasons[0])
                e = replace(e, data=e.data | {"stage": stage})
            elif stage == "observed" and e.data.get("reasons"):
                ideas["waiting"].add(idea)
            if stage in REFUSALS:
                if idea in refused:
                    continue
                refused[idea] = e
            ideas[stage].add(idea)
        result.append(
            Funnel(
                *key,
                len(ideas["observed"]),
                {k: len(v) for k, v in ideas.items()},
                len(refused),
                tuple(refused.values()),
            )
        )
    return tuple(result)


def api_cost(events: Iterable[Event], selection: Filter = Filter()):
    """Une requête collective n'est imputée qu'une fois et seulement au consolidé."""
    rows = {
        e.data.get("request", e.event_id): e
        for e in events
        if e.kind == "api" and selection.includes(e.day) and selection.matches(e.data)
    }
    unknown = sum(e.data.get("amount_eur") is None for e in rows.values())
    cost = sum(
        (
            number(e.data["amount_eur"])
            for e in rows.values()
            if e.data.get("amount_eur") is not None
        ),
        ZERO,
    )
    return (
        cost if rows and not unknown else None,
        sum(bool(e.data.get("estimated")) for e in rows.values()),
        unknown,
    )
