"""Protocoles figés et rééchantillonnage conjoint des marchés par blocs de séances."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from random import Random

from .capital import PARIS, ZERO, number
from .health import (
    Event,
    Filter,
    HealthJournal,
    Scope,
    reconcile,
    select,
    statistics,
    strategy_locks,
)

D = Decimal
LABELS = {
    "red": "Stratégie suspendue",
    "orange": "Dégradation détectée",
    "green": "Performance positive suffisamment documentée",
    "yellow": "Échantillon insuffisant",
}


@dataclass(frozen=True)
class Sampling:
    seed: int = 102
    block: int = 3
    draws: int = 2000
    alpha: Decimal = D("0.05")
    comparisons: int = 1

    def __post_init__(self):
        if min(self.block, self.draws, self.comparisons) < 1 or not ZERO < number(self.alpha) < 1:
            raise ValueError("Paramètres de rééchantillonnage invalides")


def interval(by_day: dict[date, list[Decimal]], sampling: Sampling = Sampling()):
    """Bootstrap circulaire, moyenne pondérée par effectif, quantiles de Bonferroni."""
    pairs = [(sum(values, ZERO), len(values)) for _, values in sorted(by_day.items())]
    n = len(pairs)
    if n < max(2, 2 * sampling.block):
        return None
    tail = int(sampling.draws * sampling.alpha / (2 * sampling.comparisons))
    if tail < 1:
        return None
    rng = Random(sampling.seed)
    estimates = []
    for _ in range(sampling.draws):
        total = ZERO
        size = 0
        for offset in range(0, n, sampling.block):
            first = rng.randrange(n)
            for i in range(min(sampling.block, n - offset)):
                amount, count = pairs[(first + i) % n]
                total += amount
                size += count
        if not size:
            return None
        estimates.append(total / size)
    estimates.sort()
    return estimates[tail - 1], estimates[-tail]


@dataclass(frozen=True)
class Protocol:
    protocol_id: str
    strategy: str
    version: str
    start: date
    reference: Decimal
    tolerance: Decimal
    minimum_positions: int
    minimum_sessions: int
    reviews: tuple[date, ...]
    sampling: Sampling
    validation: str = ""  # reference to an independent validation, never inferred

    def __post_init__(self):
        if (
            not self.protocol_id
            or not self.strategy
            or not self.version
            or not self.reviews
            or min(self.minimum_positions, self.minimum_sessions) < 1
            or number(self.tolerance) <= 0
            or tuple(sorted(set(self.reviews))) != self.reviews
            or self.reviews[0] < self.start
        ):
            raise ValueError("Protocole incomplet")
        number(self.reference)


@dataclass(frozen=True)
class Status:
    color: str
    reason: str
    bounds: tuple[Decimal, Decimal] | None = None
    performance: str = ""
    next_review: date | None = None

    @property
    def title(self):
        return LABELS[self.color]


def assess(
    events: tuple[Event, ...],
    protocol: Protocol | None,
    today: date,
    *,
    financial: tuple[str, ...] = (),
    strategy: str = "",
) -> Status:
    p = protocol
    selection = (
        Filter(strategy=p.strategy, version=p.version, start=p.start, end=today)
        if p
        else Filter(strategy=strategy, end=today)
    )
    rows = select(reconcile(events), selection)
    stats = statistics(rows)
    groups = defaultdict(list)
    for position in rows:
        if position.net is not None:
            groups[position.closed.astimezone(PARIS).date()].append(position.net)
    sample = (
        replace(p.sampling, comparisons=p.sampling.comparisons * len(p.reviews))
        if p
        else Sampling()
    )
    bounds = interval(groups, sample)
    next_date = next((d for d in p.reviews if d > today), None) if p else None
    state = "yellow"
    reason = "Expérimental · protocole hors échantillon non validé"
    if p:
        delta = stats.expectancy - p.reference if stats.count else None
        enough = (
            stats.count >= p.minimum_positions
            and stats.sessions >= p.minimum_sessions
            and not stats.incomplete
            and bounds is not None
        )
        if (
            p.validation
            and enough
            and today in p.reviews
            and bounds[1] - p.reference < -p.tolerance
        ):
            state = "red"
            reason = (
                f"Automate {p.strategy} · borne haute de l’écart "
                f"{bounds[1] - p.reference:.2f} € < −{p.tolerance} € · revue requise"
            )
        elif delta is not None and delta < -p.tolerance:
            state = "orange"
            reason = f"Écart d’espérance {delta:.2f} € < −{p.tolerance} € depuis le {p.start}"
        elif not enough:
            reason = (
                f"{stats.count}/{p.minimum_positions} résultats · "
                f"{stats.sessions}/{p.minimum_sessions} séances · "
                f"{stats.incomplete} incomplets · intervalle ajusté requis"
            )
        elif p.validation and today in p.reviews and stats.losses and bounds[0] > ZERO:
            state = "green"
            reason = f"Borne basse ajustée {bounds[0]:.2f} € hors échantillon"
        elif p.validation:
            reason = "Borne positive, pertes observées et revue programmée requises"
    recent = statistics(rows[-20:])
    if (
        len(rows) >= 20
        and recent.count == 20
        and recent.net < ZERO
        and state in {"green", "yellow"}
    ):
        state = "orange"
        reason = f"Espérance récente {recent.expectancy:.2f} € sur 20 positions · alerte seule"
    locks = strategy_locks(events)
    key = p.strategy if p else strategy
    blockers = [*financial, *(v for k, v in locks.items() if not key or key == k)]
    if blockers:
        return Status(
            "red", " · ".join(blockers), bounds, LABELS[state] + " · " + reason, next_date
        )
    return Status(state, reason, bounds, next_review=next_date)


def freeze(journal: HealthJournal, scope: Scope, at: datetime, protocol: Protocol):
    if at.astimezone(PARIS).date() >= protocol.start:
        raise ValueError("Le protocole doit précéder les observations")
    if any(
        (e.data["strategy"], e.data["version"]) == (protocol.strategy, protocol.version)
        for e in journal.events(scope, kinds=("protocol",))
    ):
        raise ValueError("Protocole déjà figé pour cette version")
    journal.record(scope, "protocol", protocol.protocol_id, at, **asdict(protocol))


def protocols(events: tuple[Event, ...]):
    result = []
    for e in events:
        if e.kind != "protocol":
            continue
        d = e.data
        sample = Sampling(**(d["sampling"] | {"alpha": number(d["sampling"]["alpha"])}))
        result.append(
            Protocol(
                d["protocol_id"],
                d["strategy"],
                d["version"],
                date.fromisoformat(d["start"]),
                number(d["reference"]),
                number(d["tolerance"]),
                d["minimum_positions"],
                d["minimum_sessions"],
                tuple(map(date.fromisoformat, d["reviews"])),
                sample,
                d["validation"],
            )
        )
    return tuple(result)


def review(journal: HealthJournal, scope: Scope, at: datetime):
    day = at.astimezone(PARIS).date()
    definitions = protocols(journal.events(scope, until=at, kinds=("protocol",)))
    if not any(day in p.reviews for p in definitions):
        return
    events = journal.events(scope, until=at, kinds=("fill", "fee", "review"))
    for p in definitions:
        if day not in p.reviews:
            continue
        key = f"{p.protocol_id}/{day}"
        if any(e.kind == "review" and e.event_id == key for e in events):
            continue
        status = assess(tuple(e for e in events if e.kind != "review"), p, day)
        journal.record(
            scope,
            "review",
            key,
            at,
            strategy=p.strategy,
            version=p.version,
            state="suspend" if status.color == "red" else status.color,
            reason=status.reason,
            bounds=status.bounds,
        )


def resume(
    journal: HealthJournal,
    scope: Scope,
    at: datetime,
    strategy: str,
    human_review: str,
    *,
    approved: bool,
):
    if (
        approved is not True
        or not human_review.strip()
        or not journal.suspended(scope, strategy)
        or scope.environment == "LIVE"
    ):
        raise ValueError("Revue explicite de la suspension expérimentale requise")
    journal.record(
        scope,
        "review",
        f"{strategy}/{at.isoformat()}",
        at,
        strategy=strategy,
        state="resume",
        human_review=human_review,
    )
