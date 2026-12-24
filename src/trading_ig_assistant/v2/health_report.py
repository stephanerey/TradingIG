"""Projection de lecture commune à l'écran Qt et au rapport reproductible."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime

from .benchmark import GPT, TECH, Comparison, compare, virtual
from .capital import PARIS, number
from .health import (
    DIMENSIONS,
    CapitalCurve,
    Filter,
    HealthJournal,
    Scope,
    Statistics,
    api_cost,
    capital_curve,
    funnel,
    reconcile,
    select,
    statistics,
)
from .health_review import Status, assess, interval, protocols
from .health_validation import execution_differences


@dataclass(frozen=True)
class Report:
    scope: Scope
    updated: datetime | None
    choices: dict
    stats: Statistics
    status: Status
    bounds: tuple | None
    account: CapitalCurve
    limits: dict
    open_count: int
    unmatched: int
    costs: tuple
    groups: dict
    funnel: tuple
    comparison: Comparison
    peers: dict
    available: int
    selection: Filter
    matches: tuple


def report(journal: HealthJournal, scope: Scope, selection: Filter) -> Report:
    events = journal.events(
        scope,
        kinds=(
            "fill",
            "mark",
            "fee",
            "decision",
            "equity",
            "limits",
            "review",
            "protocol",
            "api",
            "analysis",
        ),
    )
    positions = reconcile(events)
    choices = {
        k: sorted(
            {str(e.data[k]) for e in events if e.kind in {"decision", "fill"} and e.data.get(k)}
        )
        for k in DIMENSIONS
    }
    if selection.window and not selection.version and len(choices["version"]) > 1:
        selection = replace(
            selection,
            version=next(
                str(e.data["version"])
                for e in reversed(events)
                if e.kind in {"decision", "fill"} and e.data.get("version")
            ),
        )
    selected = select(positions, selection)
    stats = statistics(selected)
    if selection.window and len(selected) == selection.window:
        selection = replace(selection, start=selected[0].closed.astimezone(PARIS).date())
    limits = next((e.data for e in reversed(events) if e.data.get("budget")), {})
    locks = tuple(limits.get("budget", {}).get("locks", ()))
    relevant = [
        p
        for p in protocols(events)
        if (
            (not selection.strategy or p.strategy == selection.strategy)
            and (not selection.version or p.version == selection.version)
        )
    ]
    updated = events[-1].at.astimezone(PARIS) if events else None
    today = (updated or datetime.now(PARIS)).date()
    status = assess(
        events,
        relevant[0] if len(relevant) == 1 else None,
        today,
        financial=locks,
        strategy=selection.strategy,
    )
    groups = defaultdict(list)
    by_day = defaultdict(list)
    for p in selected:
        groups[tuple(p.meta.get(k, "—") for k in ("market", "strategy", "version"))].append(p)
        if p.net is not None:
            by_day[p.closed.astimezone(PARIS).date()].append(p.net)
    origin = scope
    if scope.environment.startswith("VIRTUEL · "):
        origin = Scope(
            scope.environment.removeprefix("VIRTUEL · "),
            scope.account,
            scope.mode.rsplit(" / ", 1)[0],
        )
    peers = {
        arm: capital_curve(journal.events(virtual(origin, arm), kinds=("equity",)), selection)
        for arm in (GPT, TECH)
    }
    comparison = compare(journal, origin, selection)
    matches = ()
    if origin.environment == "DEMO" and origin.mode in {"AUTO", "MANUAL"}:
        # The operational scope and its prospective GPT branch share the decision ID.
        def fills(source):
            return (
                e
                for e in journal.events(source, kinds=("fill",))
                if selection.includes(e.day)
                and (not selection.market or selection.market == e.data.get("market"))
                and (not selection.side or selection.side == e.data.get("side"))
            )

        matches = tuple(execution_differences(fills(virtual(origin, GPT)), fills(origin)))
    return Report(
        scope,
        updated,
        choices,
        stats,
        status,
        interval(by_day),
        capital_curve(events, selection),
        limits,
        sum(bool(p.size) for p in positions),
        sum(bool(p.problems or p.provisional) for p in positions),
        (
            api_cost(journal.events(origin, kinds=("api",)), selection)
            if scope == virtual(origin, GPT)
            else api_cost(events, selection)
        ),
        {k: statistics(v) for k, v in groups.items()},
        funnel(events, selection),
        comparison,
        peers,
        sum(e.kind == "analysis" for e in events),
        selection,
        matches,
    )


def fmt(value, unit=""):
    if value is None:
        return "—"
    return f"{number(value):,.2f}".replace(",", " ").replace(".", ",") + unit


def eur(value):
    return fmt(value, " €")


def pct(value):
    return fmt(None if value is None else number(value) * 100, " %")


def limits_rows(snapshot: dict):
    """Valeurs courantes et réservations du compte entier, indépendantes du filtre."""
    b, p = snapshot.get("budget", {}), snapshot.get("profile", {})
    if not b or not p or snapshot.get("equity") is None:
        return ()
    equity = number(snapshot["equity"])
    opened = number(b["open_risk"])
    reserved = number(b["reserved_risk"])
    locked = opened + reserved
    current = snapshot.get("ticket") or {}
    rows = []
    trade = number(b["trade"])
    rows.append(("Position", eur(current.get("risk")), "—", eur(trade), eur(b["remaining"])))
    rows.append(
        (
            "Encours",
            eur(opened),
            eur(reserved),
            eur(equity * number(p["max_open_and_reserved_risk_fraction"])),
            eur(b["portfolio"]),
        )
    )
    for title, key, value in (
        ("Jour", "day", eur(b["day_loss"])),
        ("Semaine", "week", eur(b["week_loss"])),
        ("Recul", "peak", pct(b["drawdown"])),
    ):
        remaining = number(b[key])
        cap = (
            pct(p["max_drawdown_fraction"])
            if key == "peak"
            else eur(remaining + locked + number(b[key + "_loss"]))
        )
        rows.append((title, value, eur(locked), cap, eur(remaining)))
    for title, key, limit in (
        ("Entrées", "openings", "max_openings_daily"),
        ("Sous-jacent", "underlying_openings", "max_openings_per_underlying_daily"),
        ("Pertes de suite", "losses", "suspend_after_consecutive_losses"),
    ):
        total = int(b[key])
        maximum = int(p[limit])
        rows.append(
            (
                title,
                str(total),
                "Inclus" if key != "losses" else "—",
                str(maximum),
                str(maximum - total),
            )
        )
    rows.append(
        ("Ratio net", fmt(current.get("ratio")), "—", "≥ " + fmt(p["min_net_reward_to_risk"]), "—")
    )
    rows.append(
        (
            "Frais / brut",
            pct(current.get("cost_fraction")),
            "—",
            "≤ " + pct(p["max_target_cost_fraction_of_gross"]),
            "—",
        )
    )
    return tuple(rows)


def lines(r: Report):
    s, c = r.stats, r.comparison
    factor = fmt(s.profit_factor) if s.losses or not s.count else "aucune perte observée"
    drawdown = max(r.account.drawdowns, default=None)
    api, estimated, unknown = r.costs
    after = s.net - api if s.net is not None and api is not None else None
    return (
        f"{r.scope.label} · {r.status.title} · {r.status.reason}",
        f"{s.count}/{len(s.positions)} résultats rapprochés · {s.sessions} séances de clôture · "
        f"{r.open_count} en cours · {r.unmatched} dossiers incomplets",
        f"Brut {eur(s.gross)} · net {eur(s.net)} · espérance {eur(s.expectancy)} · "
        f"réussite {pct(s.win_rate)} · profit factor {factor}",
        f"Compte {eur(r.account.equity)} · rendement {pct(r.account.performance)} · "
        f"recul maximal {pct(drawdown)} · flux externes {eur(r.account.flows)}",
        f"API {eur(api)} · {estimated} estimés, {unknown} inconnus · après API {eur(after)}",
        f"Comparaison virtuelle · {len(c.sessions)} séances appariées · "
        f"avec GPT {eur(c.gpt)} · technique seule {eur(c.technical)} · écart {eur(c.difference)}",
        f"Veto admissibles {c.vetoes} · gains manqués {eur(c.missed)} · "
        f"pertes évitées {eur(c.avoided)} · estimations hors résultat",
        "Sans avis archivé à temps, aucune preuve sur l’effet de GPT. "
        "Un écart observé ne démontre ni causalité ni rentabilité future.",
    )
