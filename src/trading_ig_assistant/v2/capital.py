"""V2. Mesures du capital et journal financier local, sans accès courtier."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import RLock
from zoneinfo import ZoneInfo

from trading_ig_assistant.domain.risk import RiskLimits
from trading_ig_assistant.utils.redaction import DEFAULT_SECRET_KEYS

D = Decimal
ZERO = D(0)
PARIS = ZoneInfo("Europe/Paris")

_METADATA = {
    "schema_version": 1,
    "scope": ["SIMULATION", "DEMO"],
    "enable_order_submission_on_import": False,
    "timezone": "Europe/Paris",
    "week_starts": "MONDAY",
    "trend": ["H4", "H1"],
    "setup": "M15",
    "trigger": "M5",
    "execution_only": ["M1", "TICK"],
    "closed_position_windows": [20, 50, 100, "ALL"],
}


def number(value: object) -> Decimal:
    """No implicit binary floats, booleans or unknown amounts."""
    if type(value) not in (int, str, Decimal):
        raise ValueError("Montant manquant ou non décimal")
    try:
        result = D(value)
    except ArithmeticError as exc:
        raise ValueError("Montant invalide") from exc
    if not result.is_finite():
        raise ValueError("Montant non fini")
    return result


def timestamp(at: datetime) -> str:
    if at.utcoffset() is None:
        raise ValueError("Horodatage sans fuseau")
    return at.astimezone(UTC).isoformat(timespec="microseconds")


def periods(at: datetime) -> tuple[str, str]:
    timestamp(at)
    day = at.astimezone(PARIS).date()
    return day.isoformat(), (day - timedelta(days=day.weekday())).isoformat()


def _unique(items: list[tuple]) -> dict:
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Clé répétée dans le profil")
    return obj


@dataclass(frozen=True)
class Profile:
    """Paramètres du profil expérimental, fractions sans conversion en pour cent."""

    profile_id: str = "intraday_v2_experimental_01"
    max_trade_risk_fraction: Decimal = D("0.005")
    max_open_and_reserved_risk_fraction: Decimal = D("0.015")
    max_daily_loss_fraction: Decimal = D("0.015")
    max_weekly_loss_fraction: Decimal = D("0.03")
    max_drawdown_fraction: Decimal = D("0.08")
    max_openings_daily: int = 4
    max_openings_per_underlying_daily: int = 2
    suspend_after_consecutive_losses: int = 3
    min_net_reward_to_risk: Decimal = D(2)
    max_target_cost_fraction_of_gross: Decimal = D("0.10")

    def __post_init__(self) -> None:
        if not isinstance(self.profile_id, str) or not re.fullmatch(
            r"[A-Za-z0-9._-]+", self.profile_id
        ):
            raise ValueError("Identifiant de profil invalide")
        for field in fields(self)[1:]:
            value = getattr(self, field.name)
            if type(field.default) is int:
                if type(value) is not int or value < 1:
                    raise ValueError(f"{field.name} doit être un entier positif")
            else:
                value = number(value)
                if field.name == "min_net_reward_to_risk":
                    valid = value > 0
                else:
                    valid = 0 <= value <= 1
                if not valid:
                    raise ValueError(f"{field.name} hors limites")
                object.__setattr__(self, field.name, value)

    @classmethod
    def from_json(cls, source: str) -> Profile:
        payload = json.loads(source, parse_float=D, object_pairs_hook=_unique)
        if not isinstance(payload, dict) or set(payload) != (
            set(_METADATA) | {f.name for f in fields(cls)}
        ):
            raise ValueError("Champs du profil incomplets ou inattendus")
        for key, expected in _METADATA.items():
            value = payload.pop(key)
            if type(value) is not type(expected) or value != expected:
                raise ValueError(f"Paramètre de profil incompatible : {key}")
        if any(isinstance(v, str) for k, v in payload.items() if k != "profile_id"):
            raise ValueError("Nombre JSON requis")
        return cls(**payload)

    def to_json(self) -> str:
        # Keep JSON numbers exact even for a fractional threshold chosen in settings.
        items = []
        for key, value in (_METADATA | asdict(self)).items():
            encoded = str(value) if isinstance(value, Decimal) else json.dumps(value)
            items.append(f"{json.dumps(key)}:{encoded}")
        return "{" + ",".join(items) + "}"

    @property
    def version(self) -> str:
        return hashlib.sha256(self.to_json().encode()).hexdigest()


@dataclass(frozen=True)
class Exposure:
    """Current liquidation versus prudent stop, all future fees in account currency."""

    underlying: str
    side: str
    liquidation: Decimal
    stop: Decimal
    size: Decimal
    converted_point: Decimal
    future_fees: Decimal
    protected: bool = True
    key: str = ""  # local reservation key when reconciling a known position

    def risk(self) -> Decimal:
        if self.side not in ("BUY", "SELL") or not self.underlying or self.protected is not True:
            raise ValueError("Exposition ou protection non confirmée")
        mark, stop, size, point, fees = map(
            number, (self.liquidation, self.stop, self.size, self.converted_point, self.future_fees)
        )
        if min(mark, stop, size, point) <= 0 or fees < 0:
            raise ValueError("Stop ou frais futurs invalides")
        distance = mark - stop if self.side == "BUY" else stop - mark
        return max(ZERO, distance) * size * point + fees


@dataclass(frozen=True)
class Account:
    """Attested snapshot, external aggregates EXCLUDE commitments in the local journal.

    All three reference amounts are NAV per unit of the reference period multiplied
    by the current number of units. Never infer them from available margin.
    """

    account_id: str
    environment: str
    currency: str
    equity: Decimal | None
    available: Decimal | None
    day_start: Decimal | None
    week_start: Decimal | None
    peak: Decimal | None
    open_risk: Decimal | None = ZERO
    reserved_risk: Decimal | None = ZERO
    openings: int = 0
    underlying_openings: int = 0
    confirmed: bool = True
    reconciled: bool = True
    exposures: tuple[Exposure, ...] = ()
    correlation_remaining: Decimal | None = None  # optional extra cap if applicable
    existing_limits: RiskLimits = RiskLimits()
    additional_blocks: tuple[str, ...] = ()
    active: int = 0  # additional external orders/positions, apart from exposures
    underlying_active: int = 0
    valid_until: datetime | None = None
    reference_day: str | None = None
    reference_week: str | None = None

    @property
    def scope(self) -> str:
        if not isinstance(self.account_id, str) or not self.account_id.strip():
            raise ValueError("Identité du compte absente")
        return self.environment + ":" + hashlib.sha256(self.account_id.encode()).hexdigest()


@dataclass(frozen=True)
class Budget:
    remaining: Decimal = ZERO
    trade: Decimal = ZERO
    portfolio: Decimal = ZERO
    day: Decimal = ZERO
    week: Decimal = ZERO
    peak: Decimal = ZERO
    open_risk: Decimal = ZERO
    reserved_risk: Decimal = ZERO
    margin_available: Decimal = ZERO
    day_loss: Decimal = ZERO
    week_loss: Decimal = ZERO
    drawdown: Decimal = ZERO
    openings: int = 0
    underlying_openings: int = 0
    losses: int = 0
    reasons: tuple[str, ...] = ()
    locks: tuple[str, ...] = ()
    cancel_native: tuple[str, ...] = ()
    external: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.reasons and self.remaining > 0


def budget(
    account: Account,
    profile: Profile = Profile(),
    *,
    underlying: str = "",
    losses: int = 0,
    locks: tuple[str, ...] = (),
) -> Budget:
    """Calculate all projected distances in money, before adding the new risk."""
    reasons = list(account.additional_blocks)
    if account.environment not in _METADATA["scope"]:
        reasons.append("Profil réservé à DÉMO et simulation")
    if account.confirmed is not True or account.reconciled is not True:
        reasons.append("Compte ou exposition non rapprochés")
    try:
        _ = account.scope
        if not isinstance(account.currency, str) or not re.fullmatch("[A-Z]{3}", account.currency):
            raise ValueError("Devise du compte inconnue")
        missing = [
            label
            for label, amount in (
                ("début de jour", account.day_start),
                ("début de semaine", account.week_start),
                ("sommet corrigé des flux", account.peak),
            )
            if amount is None
        ]
        if missing:
            raise ValueError("Références absentes · " + " · ".join(missing))
        equity, available, day, week, peak, opened, pending = map(
            number,
            (
                account.equity,
                account.available,
                account.day_start,
                account.week_start,
                account.peak,
                account.open_risk,
                account.reserved_risk,
            ),
        )
        if min(equity, day, week, peak) <= 0 or min(opened, pending) < 0:
            raise ValueError("Capitaux ou exposition invalides")
        if any(
            type(x) is not int or x < 0
            for x in (
                account.openings,
                account.underlying_openings,
                account.active,
                account.underlying_active,
                losses,
            )
        ):
            raise ValueError("Comptage des expositions invalide")
        active, same = account.active, account.underlying_active
        external = []
        for exposure in account.exposures:
            opened += exposure.risk()
            active += 1
            same += int(underlying == exposure.underlying)
            if not exposure.key:
                external.append(exposure.underlying)
        correlation = account.correlation_remaining
        if correlation is not None:
            correlation = number(correlation)
    except (ValueError, ArithmeticError) as exc:
        return Budget(reasons=(*reasons, str(exc), *locks), locks=locks)

    peak = max(peak, day, week, equity)
    limits = account.existing_limits
    trade = min(
        equity * profile.max_trade_risk_fraction, min(equity, day) * limits.per_trade_fraction
    )
    allocated = opened + pending
    portfolio = equity * profile.max_open_and_reserved_risk_fraction - allocated
    day_floor = day * (1 - min(profile.max_daily_loss_fraction, limits.daily_loss_fraction))
    week_floor = week * (1 - profile.max_weekly_loss_fraction)
    peak_floor = peak * (1 - profile.max_drawdown_fraction)
    distance = [equity - floor - allocated for floor in (day_floor, week_floor, peak_floor)]
    remaining = min(trade, portfolio, *distance)
    if correlation is not None:
        remaining = min(remaining, correlation)
    locks = list(locks)
    for reason, breached in (
        ("Jour", equity <= day_floor),
        ("Semaine", equity <= week_floor),
        ("Drawdown", equity <= peak_floor),
        ("Pertes consécutives", losses >= profile.suspend_after_consecutive_losses),
    ):
        if breached and reason not in locks:
            locks.append(reason)
    for name in locks:
        reasons.append(f"Suspension · {name}")
    for label, measured, cap in (
        ("Ouvertures du jour", account.openings, profile.max_openings_daily),
        (
            "Ouvertures du sous-jacent",
            account.underlying_openings,
            profile.max_openings_per_underlying_daily,
        ),
        ("Engagements simultanés", active, limits.max_open_global),
        ("Engagements du sous-jacent", same, limits.max_open_per_underlying),
    ):
        if measured >= cap:
            reasons.append(f"{label} · {measured}/{cap}")
    if remaining <= 0:
        causes = {
            "risque unitaire": trade,
            "risque cumulé": portfolio,
            "jour": distance[0],
            "semaine": distance[1],
            "drawdown": distance[2],
            "corrélation": correlation,
        }
        reasons.extend(
            f"Budget épuisé · {k} ({v})" for k, v in causes.items() if v is not None and v <= 0
        )
    return Budget(
        max(ZERO, remaining),
        trade,
        portfolio,
        *distance,
        opened,
        pending,
        available,
        day - equity,
        week - equity,
        (peak - equity) / peak,
        account.openings,
        account.underlying_openings,
        losses,
        tuple(reasons),
        tuple(locks),
        external=tuple(external),
    )


@dataclass(frozen=True)
class Capital:
    """Unitised equity. A signed flow is a transfer only, never trading P&L."""

    equity: Decimal
    initial: Decimal
    units: Decimal
    nav: Decimal
    high: Decimal
    flows: Decimal = ZERO

    @classmethod
    def start(cls, equity: Decimal) -> Capital:
        equity = number(equity)
        if equity <= 0:
            raise ValueError("Capital initial non positif")
        return cls(equity, equity, equity / 100, D(100), D(100))

    def mark(self, equity: Decimal) -> Capital:
        equity = number(equity)
        if equity <= 0:
            raise ValueError("Valorisation non positive")
        if equity == self.equity:
            return self
        nav = equity / self.units
        return replace(self, equity=equity, nav=nav, high=max(self.high, nav))

    def flow(self, amount: Decimal) -> Capital:
        amount = number(amount)
        if self.equity + amount <= 0:
            raise ValueError("Le flux épuise les capitaux")
        return replace(
            self,
            equity=self.equity + amount,
            units=self.units + amount / self.nav,
            flows=self.flows + amount,
        )

    @property
    def pnl(self) -> Decimal:
        return self.equity - self.initial - self.flows

    @property
    def drawdown(self) -> Decimal:
        return 1 - self.nav / self.high

    @property
    def performance(self) -> Decimal:
        return self.nav / 100 - 1


@dataclass
class ManualLink:
    """Only hashes of broker IDs. A pending amendment preserves the original reservation."""

    epic: str
    order_type: str
    stop: str
    limit: str
    request: str
    action: str
    order_hash: str = ""
    position_hash: str = ""
    executed_entry: str = ""
    cancelled: bool = False
    amendment: dict[str, str] | None = None


@dataclass
class Commitment:
    key: str
    scope: str
    idea: str
    underlying: str
    fingerprint: str
    side: str
    entry: Decimal
    size: Decimal
    risk: Decimal
    margin: Decimal
    native: bool
    created: str
    state: str = "RESERVED"
    filled: Decimal = ZERO
    closed: Decimal = ZERO
    first_fill: str = ""
    released: bool = False
    protected: bool = True
    net: Decimal | None = ZERO
    incident: str = ""
    manual: ManualLink | None = None

    @property
    def pending(self) -> Decimal:
        return ZERO if self.released else self.size - self.filled

    @property
    def live(self) -> Decimal:
        return self.filled - self.closed

    @classmethod
    def read(cls, raw: str) -> Commitment:
        obj = json.loads(raw)
        if obj.get("manual"):
            obj["manual"] = ManualLink(**obj["manual"])
        for key in ("entry", "size", "risk", "margin", "filled", "closed", "net"):
            if obj[key] is not None:
                obj[key] = number(obj[key])
        return cls(**obj)


_SCHEMA = (
    """CREATE TABLE protection_log(
        seq INTEGER PRIMARY KEY, scope TEXT NOT NULL, stamp TEXT NOT NULL,
        kind TEXT NOT NULL, ref TEXT NOT NULL, event TEXT NOT NULL, body TEXT NOT NULL
    )""",
    """CREATE UNIQUE INDEX protection_dedup ON protection_log(scope,ref,kind,event)
        WHERE event != ''""",
    "CREATE INDEX protection_history ON protection_log(scope,kind,seq)",
    """CREATE TRIGGER protection_immutable BEFORE UPDATE ON protection_log
        BEGIN SELECT RAISE(ABORT,'journal immuable'); END""",
    """CREATE TRIGGER protection_keep BEFORE DELETE ON protection_log
        BEGIN SELECT RAISE(ABORT,'journal immuable'); END""",
    """CREATE TABLE protection_orders(
        ref TEXT PRIMARY KEY, scope TEXT NOT NULL, idea TEXT NOT NULL,
        day TEXT NOT NULL, active INTEGER NOT NULL, body TEXT NOT NULL
    )""",
    "CREATE INDEX protection_active ON protection_orders(scope,active,day)",
    "CREATE INDEX protection_ideas ON protection_orders(scope,idea)",
    "CREATE TABLE protection_state(scope TEXT PRIMARY KEY, body TEXT NOT NULL)",
    """CREATE TABLE protection_results(
        scope TEXT NOT NULL, ref TEXT NOT NULL, stamp TEXT NOT NULL, amount TEXT,
        PRIMARY KEY(scope,ref)
    )""",
    "CREATE INDEX protection_run ON protection_results(scope,stamp)",
    "PRAGMA application_id = 1414088530",
    "PRAGMA user_version = 1",
)


def _encode(obj: object) -> str:
    encoded = json.dumps(obj, default=str, sort_keys=True, ensure_ascii=False)
    if re.search(
        r"\b(?:" + "|".join(map(re.escape, DEFAULT_SECRET_KEYS)) + r"|bearer)\b[\s\x22]*[:= ]",
        encoded,
        re.IGNORECASE,
    ):
        raise ValueError("Donnée sensible interdite dans le registre")
    return encoded


class Ledger:
    """SQLite projections and immutable financial audit. No database opened on import."""

    def __init__(self, path: str | Path, profile: Profile = Profile()) -> None:
        self.profile = profile
        self._lock = RLock()
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        try:
            with self._transaction() as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                app = db.execute("PRAGMA application_id").fetchone()[0]
                if (
                    not version
                    and not app
                    and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                ):
                    for command in _SCHEMA:
                        db.execute(command)
                elif version != 1 or app != 1414088530:
                    raise ValueError("Registre financier étranger ou version incompatible")
        except Exception:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            yield self._db

    def _log(
        self,
        scope: str,
        at: datetime,
        kind: str,
        body: object,
        ref: str = "",
        event: str = "",
    ) -> None:
        self._db.execute(
            "INSERT INTO protection_log(scope,stamp,kind,ref,event,body) VALUES(?,?,?,?,?,?)",
            (scope, timestamp(at), kind, ref, event, _encode(body)),
        )

    def _profile(self, scope: str) -> Profile:
        row = self._db.execute(
            "SELECT body FROM protection_log WHERE scope=? AND kind='PROFILE' "
            "ORDER BY seq DESC LIMIT 1",
            (scope,),
        ).fetchone()
        return Profile.from_json(json.loads(row[0])) if row else self.profile

    def get_profile(self, account: Account) -> Profile:
        with self._lock:
            return self._profile(account.scope)

    def save_profile(
        self,
        account: Account,
        profile: Profile,
        at: datetime,
        *,
        expected_version: str | None = None,
    ) -> None:
        if account.environment not in _METADATA["scope"] or account.confirmed is not True:
            raise ValueError("Profil hors périmètre ou compte non confirmé")
        with self._transaction():
            prior = self._profile(account.scope)
            if expected_version is not None and prior.version != expected_version:
                raise ValueError("Le profil actif a été modifié")
            self._ensure_profile(account.scope, at, prior)
            if prior != profile:
                self._observe(account, at, "", prior)
                self._log(account.scope, at, "PROFILE", profile.to_json())
            self._observe(account, at, "", profile)

    def _ensure_profile(self, scope: str, at: datetime, profile: Profile) -> None:
        if not self._db.execute(
            "SELECT 1 FROM protection_log WHERE scope=? AND kind='PROFILE'", (scope,)
        ).fetchone():
            self._log(scope, at, "PROFILE", profile.to_json())

    def reset_profile(self, account: Account, at: datetime) -> None:
        self.save_profile(account, Profile(), at)

    def profile_history(self, account: Account) -> tuple[Profile, ...]:
        with self._lock:
            return tuple(
                Profile.from_json(json.loads(row[0]))
                for row in self._db.execute(
                    "SELECT body FROM protection_log WHERE scope=? AND kind='PROFILE' ORDER BY seq",
                    (account.scope,),
                )
            )

    def _state(self, scope: str) -> dict:
        row = self._db.execute(
            "SELECT body FROM protection_state WHERE scope=?", (scope,)
        ).fetchone()
        return json.loads(row[0]) if row else {"locks": [], "cycle": ""}

    def _save_state(self, scope: str, state: dict) -> None:
        self._db.execute(
            "INSERT INTO protection_state VALUES(?,?) ON CONFLICT(scope) "
            "DO UPDATE SET body=excluded.body",
            (scope, _encode(state)),
        )

    def _order(self, key: str) -> Commitment | None:
        row = self._db.execute("SELECT body FROM protection_orders WHERE ref=?", (key,)).fetchone()
        return Commitment.read(row[0]) if row else None

    def commitment(self, key: str) -> Commitment | None:
        with self._lock:
            return self._order(key)

    def commitments(self, account: Account) -> tuple[Commitment, ...]:
        with self._lock:
            return tuple(
                Commitment.read(r[0])
                for r in self._db.execute(
                    "SELECT body FROM protection_orders WHERE scope=? AND active=1",
                    (account.scope,),
                )
            )

    def _record(
        self,
        order: Commitment,
        at: datetime,
        kind: str,
        event: str = "",
        details: dict | None = None,
    ) -> None:
        data = asdict(order)
        self._log(order.scope, at, kind, {"order": data, "details": details}, order.key, event)
        day = periods(datetime.fromisoformat(order.first_fill))[0] if order.first_fill else ""
        active = int(bool(order.live or order.pending or order.incident))
        self._db.execute(
            "INSERT INTO protection_orders VALUES(?,?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET "
            "day=excluded.day, active=excluded.active, body=excluded.body",
            (order.key, order.scope, order.idea, day, active, _encode(data)),
        )

    def _event(self, key: str, kind: str, event_id: str, details: dict) -> Commitment | None:
        order = self._order(key)
        if order is None or not event_id:
            raise ValueError("Identité de tentative ou événement inconnu")
        row = self._db.execute(
            "SELECT body FROM protection_log WHERE scope=? AND ref=? AND kind=? AND event=?",
            (order.scope, key, kind, event_id),
        ).fetchone()
        if row:
            previous = json.loads(row[0])["details"]
            if previous.keys() != details.keys() or any(
                (number(previous[k]) if previous[k] is not None else None) != value
                for k, value in details.items()
            ):
                raise ValueError("Événement contradictoire à rapprocher")
            return None
        return order

    def _losses(self, scope: str, state: dict, *, longest: bool = False) -> tuple[int, bool]:
        rows = self._db.execute(
            "SELECT amount FROM protection_results WHERE scope=? AND stamp>=? "
            "AND (stamp>? OR rowid>?) "
            "ORDER BY stamp DESC, rowid DESC",
            (scope, state["cycle"], state["cycle"], state.get("cycle_row", 0)),
        )
        count = maximum = 0
        for (amount,) in rows:
            if amount is None or D(amount) >= 0:
                if not longest:
                    break
                count = 0
            else:
                count += 1
                maximum = max(maximum, count)
        missing = self._db.execute(
            "SELECT 1 FROM protection_results WHERE scope=? AND amount IS NULL LIMIT 1", (scope,)
        ).fetchone()
        return maximum, bool(missing)

    def _result(
        self,
        scope: str,
        key: str,
        net: Decimal | None,
        at: datetime,
        *,
        correction: bool = False,
    ) -> None:
        value = None if net is None else str(number(net))
        row = self._db.execute(
            "SELECT amount FROM protection_results WHERE scope=? AND ref=?",
            (scope, key),
        ).fetchone()
        if row:
            if row[0] == value or (
                row[0] is not None and value is not None and number(row[0]) == number(value)
            ):
                return
            if not correction:
                raise ValueError("Résultat contradictoire sans correction")
            self._db.execute(
                "UPDATE protection_results SET amount=? WHERE scope=? AND ref=?",
                (value, scope, key),
            )
        else:
            self._db.execute(
                "INSERT INTO protection_results VALUES(?,?,?,?)", (scope, key, timestamp(at), value)
            )
        self._log(scope, at, "CORRECTION" if row else "RESULT", {"net": value}, key)
        state = self._state(scope)
        # A late correction can reveal a completed losing streak even after a later win.
        late = (
            row
            or self._db.execute(
                "SELECT 1 FROM protection_results WHERE scope=? AND stamp>? LIMIT 1",
                (scope, timestamp(at)),
            ).fetchone()
        )
        losses, _ = self._losses(scope, state, longest=bool(late))
        if losses >= self._profile(scope).suspend_after_consecutive_losses:
            if "Pertes consécutives" not in state["locks"]:
                state["locks"].append("Pertes consécutives")
                self._log(scope, at, "SUSPEND", {"reason": "Pertes consécutives", "losses": losses})
                self._save_state(scope, state)

    def result(
        self,
        account: Account,
        key: str,
        net: Decimal | None,
        at: datetime,
        *,
        correction: bool = False,
    ) -> None:
        """One fully reconciled external position, or an explicit late correction."""
        if account.confirmed is not True or account.environment not in _METADATA["scope"]:
            raise ValueError("Compte de résultat non confirmé")
        if not key:
            raise ValueError("Identifiant de position absent")
        with self._transaction():
            self._result(account.scope, key, net, at, correction=correction)

    def observe(self, account: Account, at: datetime, *, underlying: str = "") -> Budget:
        with self._transaction():
            return self._observe(account, at, underlying, self._profile(account.scope))

    def capital(self, account: Account) -> Capital | None:
        with self._lock:
            data = self._state(account.scope).get("capital")
            return Capital(**{k: number(v) for k, v in data.items()}) if data else None

    def flow(
        self,
        account: Account,
        event_id: str,
        amount: Decimal,
        at: datetime,
        *,
        correction_of: str = "",
    ) -> Budget:
        """Account is the post-transfer snapshot. Corrections replay the equity path.

        The contemporaneous pre-transfer equity is required for every correction.
        A correction replaces the original signed transfer amount, not the equity.
        """
        if not event_id:
            raise ValueError("Identifiant de transfert manquant")
        amount = number(amount)
        scope = account.scope
        with self._transaction() as db:
            prior = db.execute(
                "SELECT body FROM protection_log WHERE scope=? AND kind='TRANSFER' AND event=?",
                (scope, event_id),
            ).fetchone()
            if prior:
                if number(json.loads(prior[0])["amount"]) != amount:
                    raise ValueError("Transfert contradictoire à rapprocher")
                return self._observe(account, at, "", self._profile(scope))
            if self.capital(account) is None:
                raise ValueError("Valorisation initiale requise avant le flux")
            if account.confirmed is not True or account.environment not in _METADATA["scope"]:
                raise ValueError("Compte non confirmé pour le flux")
            state = self._state(scope)
            if state["stamp"] > timestamp(at):
                raise ValueError("Flux tardif à rapprocher")
            equity = number(account.equity)
            delayed = False
            if correction_of:
                chronology = []
                index = {}
                for kind, body, event in db.execute(
                    "SELECT kind,body,event FROM protection_log WHERE scope=? AND "
                    "kind IN ('VALUATION','TRANSFER') ORDER BY seq",
                    (scope,),
                ):
                    item = json.loads(body)
                    if kind == "TRANSFER":
                        if item["correction_of"]:
                            index[item["correction_of"]]["amount"] = item["amount"]
                            continue
                        if item.get("replaces_mark"):
                            chronology.pop()
                        index[event] = item
                    chronology.append(item)
                if correction_of not in index:
                    raise ValueError("Flux d'origine absent")
                index[correction_of]["amount"] = str(amount)
                capital = Capital.start(number(chronology[0]["equity"]))
                for point in chronology[1:]:
                    signed = number(point.get("amount", 0))
                    capital = capital.mark(number(point["equity"]) - signed).flow(signed)
                # Reconciled period references must be supplied again after a correction.
                if any(v is None for v in (account.day_start, account.week_start, account.peak)):
                    raise ValueError("Références corrigées nécessaires")
                for name in ("day_start", "week_start", "peak"):
                    state[name] = str(number(getattr(account, name)))
                capital = capital.mark(equity)
            else:
                latest = self.capital(account)
                # The stream may have posted the transfer before it was identified.
                if latest.equity == equity and state.get("before_mark"):
                    prior = state["before_mark"]
                    latest = Capital(**{k: number(v) for k, v in prior["capital"].items()})
                    if prior.get("peak"):
                        state["peak"] = prior["peak"]
                    delayed = True
                before = latest.mark(equity - amount)
                capital = before.flow(amount)
                for name in ("day_start", "week_start", "peak"):
                    if state.get(name):
                        state[name] = str(number(state[name]) * capital.equity / before.equity)
                account = replace(
                    account,
                    **{
                        name: number(state[name])
                        for name in ("day_start", "week_start", "peak")
                        if state.get(name)
                        and (
                            name == "peak"
                            or periods(at)[0 if name == "day_start" else 1]
                            == state["day" if name == "day_start" else "week"]
                        )
                    },
                )
            state["capital"] = asdict(capital)
            state.pop("before_mark", None)
            if not correction_of and state.get("peak"):
                account = replace(account, peak=None)
            self._log(
                scope,
                at,
                "TRANSFER",
                {
                    "amount": amount,
                    "equity": equity,
                    "correction_of": correction_of,
                    "replaces_mark": delayed,
                },
                event=event_id,
            )
            self._save_state(scope, state)
            return self._observe(account, at, "", self._profile(scope))

    def _observe(
        self,
        a: Account,
        at: datetime,
        underlying: str,
        profile: Profile,
        exclude: str = "",
    ) -> Budget:
        scope = a.scope
        day, week = periods(at)
        stamp = timestamp(at)
        state = self._state(scope)
        if a.environment not in _METADATA["scope"]:
            return Budget(reasons=("Profil réservé à DÉMO et simulation",))
        if state.get("currency", a.currency) != a.currency:
            return Budget(reasons=("Devise du compte modifiée · rapprochement requis",))
        if stamp < state.get("stamp", ""):
            return Budget(
                reasons=("Valorisation antérieure à la dernière observation",),
                locks=tuple(state["locks"]),
            )
        if a.valid_until and stamp >= timestamp(a.valid_until):
            return Budget(reasons=("Valorisation périmée",), locks=tuple(state["locks"]))
        if a.confirmed is not True:
            return Budget(reasons=("Compte non confirmé",), locks=tuple(state["locks"]))
        self._ensure_profile(scope, at, profile)
        blocks = list(a.additional_blocks)
        if a.reference_day and a.reference_day != day:
            blocks.append("Référence du jour périmée")
            a = replace(a, day_start=None)
        if a.reference_week and a.reference_week != week:
            blocks.append("Référence de semaine périmée")
            a = replace(a, week_start=None)
        prior_locks = tuple(state["locks"])
        for period, key, reason in ((day, "day", "Jour"), (week, "week", "Semaine")):
            if state.get(key) != period:
                if reason in state["locks"]:
                    # Expiration without a new attested boundary cannot unlock the account.
                    state[key + "_lock_pending"] = True
                state.pop(key + "_start", None)
                state.pop(key + "_start_raw", None)
                state[key] = period
        try:
            equity = number(a.equity)
            if equity <= 0:
                raise ValueError("Capitaux propres non positifs")
            previous = self.capital(a)
            capital = previous.mark(equity) if previous else Capital.start(equity)
            if previous != capital:
                if previous:
                    state["before_mark"] = {
                        "capital": asdict(previous),
                        "peak": state.get("peak"),
                    }
                self._log(scope, at, "VALUATION", asdict(capital))
            state["capital"] = asdict(capital)
            state.update(currency=a.currency, stamp=stamp)
            if a.peak is not None or state.get("peak"):
                proposed = number(a.peak) if a.peak is not None else ZERO
                if proposed == number(state.get("peak_raw", 0)):
                    proposed = ZERO
                elif proposed > 0:
                    state["peak_raw"] = str(proposed)
                state["peak"] = str(
                    max(
                        proposed,
                        number(state.get("peak", 0)),
                        equity,
                        capital.high * capital.units,
                    )
                )
            for label in ("day_start", "week_start"):
                provided = getattr(a, label)
                if provided is not None and number(provided) > 0:
                    if label in state and number(provided) not in (
                        number(state[label]),
                        number(state.get(label + "_raw", state[label])),
                    ):
                        blocks.append(f"Référence modifiée sans flux rapproché · {label}")
                    elif label not in state:
                        state[label] = str(number(provided))
                        state[label + "_raw"] = state[label]
            for key, reason in (("day", "Jour"), ("week", "Semaine")):
                if (
                    state.get(key + "_lock_pending")
                    and state.get(key + "_start")
                    and a.reconciled
                    and not blocks
                ):
                    if reason in state["locks"]:
                        state["locks"].remove(reason)
                    state.pop(key + "_lock_pending")
            a = replace(
                a,
                **{
                    name: number(state[name])
                    for name in ("day_start", "week_start", "peak")
                    if name in state
                },
            )
        except (ValueError, ArithmeticError) as exc:
            return Budget(
                reasons=(f"Valorisation indisponible · {exc}",), locks=tuple(state["locks"])
            )

        # A missing stop, margin or order does not suppress a proven equity breach.
        for key, label, cap in (
            (
                "day_start",
                "Jour",
                min(profile.max_daily_loss_fraction, a.existing_limits.daily_loss_fraction),
            ),
            ("week_start", "Semaine", profile.max_weekly_loss_fraction),
            ("peak", "Drawdown", profile.max_drawdown_fraction),
        ):
            if (
                state.get(key)
                and equity <= number(state[key]) * (1 - cap)
                and label not in state["locks"]
            ):
                state["locks"].append(label)
                if label == "Drawdown":
                    state["drawdown_limit"] = str(cap)
        try:
            opened, pending, available = map(number, (a.open_risk, a.reserved_risk, a.available))
            if min(opened, pending) < 0:
                raise ValueError("Engagement négatif")
        except ValueError:
            blocks.append("Couverture ou engagements non rapprochés")
            opened, pending, available = ZERO, ZERO, ZERO
        positions = {}
        external = []
        for exposure in a.exposures:
            if exposure.key:
                if exposure.key in positions:
                    blocks.append("Position répétée dans le rapprochement")
                positions[exposure.key] = exposure
            else:
                external.append(exposure)
        active, same = a.active, a.underlying_active
        count, by_market = a.openings, a.underlying_openings
        native = []
        rows = self._db.execute(
            "SELECT body, day FROM protection_orders WHERE scope=? "
            "AND (active=1 OR day=?) AND ref!=?",
            (scope, day, exclude),
        )
        for raw, filled_day in rows:
            order = Commitment.read(raw)
            match = order.underlying == underlying
            if filled_day == day or (not order.filled and order.pending):
                count += 1
                by_market += int(match)
            if order.incident:
                blocks.append(order.incident)
            if order.state in ("UNKNOWN", "SENT", "AMENDING"):
                blocks.append("Envoi à rapprocher")
            if order.pending or order.live:
                active += 1
                same += int(match)
            if order.pending:
                pending += order.risk * order.pending / order.size
                available -= order.margin * order.pending / order.size
                if order.native and order.state in ("PENDING", "CANCELLING"):
                    native.append(order.key)
            if order.live:
                if not order.protected:
                    blocks.append("Protection de position à confirmer")
                position = positions.pop(order.key, None)
                if position:
                    try:
                        if (
                            position.underlying != order.underlying
                            or number(position.size) != order.live
                            or position.side != order.side
                        ):
                            raise ValueError("Position incohérente avec les exécutions")
                        opened += position.risk()
                    except ValueError as exc:
                        blocks.append(str(exc))
                else:
                    opened += order.risk * order.live / order.size
                    if a.environment == "DEMO":
                        blocks.append("Valorisation au stop de la position absente")
        if positions:
            blocks.append("Position locale non rapprochée")
        losses, missing = self._losses(scope, state)
        if missing:
            blocks.append("Résultat net inconnu · rapprochement requis")
        snapshot = replace(
            a,
            available=available,
            open_risk=opened,
            reserved_risk=pending,
            active=active,
            underlying_active=same,
            openings=count,
            underlying_openings=by_market,
            exposures=tuple(external),
            additional_blocks=tuple(dict.fromkeys(blocks)),
        )
        result = budget(
            snapshot, profile, underlying=underlying, losses=losses, locks=tuple(state["locks"])
        )
        if result.locks != prior_locks:
            self._log(
                scope,
                at,
                "LOCKS",
                {
                    "before": prior_locks,
                    "after": result.locks,
                    "equity": equity,
                    "losses": losses,
                    "drawdown": result.drawdown,
                    "profile": profile.version,
                },
            )
        state["locks"] = list(result.locks)
        self._save_state(scope, state)
        return replace(result, cancel_native=tuple(native) if result.locks else ())

    def review(
        self,
        account: Account,
        at: datetime,
        *,
        reason: str,
        report: str,
        approved: bool,
    ) -> Budget:
        if reason not in ("Pertes consécutives", "Drawdown") or not report.strip():
            raise ValueError("Motif et compte rendu humain obligatoires")
        if type(approved) is not bool:
            raise ValueError("Décision humaine explicite requise")
        with self._transaction():
            scope = account.scope
            profile = self._profile(scope)
            current = self._observe(account, at, "", profile)
            if reason not in current.locks:
                raise ValueError("Suspension non constatée")
            state = self._state(scope)
            accepted = (
                approved
                and current.trade > 0
                and account.reconciled is True
                and not self._losses(scope, state)[1]
                and all(
                    c.protected
                    and not c.incident
                    and c.state not in ("UNKNOWN", "SENT", "AMENDING")
                    for c in self.commitments(account)
                )
                and (
                    reason != "Drawdown"
                    or current.drawdown
                    < min(profile.max_drawdown_fraction, number(state.get("drawdown_limit", 1)))
                )
            )
            self._log(
                scope,
                at,
                "REVIEW",
                {
                    "reason": reason,
                    "report": report,
                    "approved": approved,
                    "accepted": accepted,
                    "drawdown": current.drawdown,
                    "losses": current.losses,
                },
            )
            if not accepted:
                return current
            state["locks"].remove(reason)
            if reason == "Pertes consécutives":
                state["cycle"] = timestamp(at)
                state["cycle_row"] = self._db.execute(
                    "SELECT COALESCE(MAX(rowid),0) FROM protection_results WHERE scope=?",
                    (scope,),
                ).fetchone()[0]
            else:
                state.pop("drawdown_limit", None)
            self._save_state(scope, state)
            return self._observe(account, at, "", profile)
