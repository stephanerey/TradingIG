"""Bilan prospectif local. Compare des minutes de réception communes par EPIC, sans rejeu."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

MINUTE = timedelta(minutes=1)


def _instant(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("Décalage UTC requis")
    return instant.astimezone(UTC)


def _minute(t: datetime) -> datetime:
    return t.replace(second=0, microsecond=0)


def _decode(data):
    if data.keys() == {"decimal"}:
        return Decimal(data["decimal"])
    if data.keys() == {"utc"}:
        return _instant(data["utc"])
    return data


def _read(path: Path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return closing(db)


def _summary(rows):
    counts = Counter(event for _, _, event, _ in rows)
    snapshots = [(at, detail) for at, _, event, detail in rows if event == "coverage"]
    return {
        "révisions_couverture": len(snapshots),
        "révisions_cinq_séances_sans_lacune_signalée": sum(
            detail["previous"] >= 5 and not detail["partial"] for _, detail in snapshots
        ),
        "dernière_couverture": {
            "utc": snapshots[-1][0].isoformat(),
            **{k: snapshots[-1][1][k] for k in ("previous", "partial", "counts", "expiry")},
        }
        if snapshots
        else None,
        "plans": counts["plan"],
        "avant_franchissement": sum(
            d["before"] is True for _, _, event, d in rows if event == "plan"
        ),
        "avis_GPT": counts["review"],
        "décisions_modifiées_GPT": sum(
            d["changed"] is True for _, _, event, d in rows if event == "review"
        ),
        "déclenchements": counts["alert"],
        "tickets_chiffrés": sum(
            d["monetary"] is True for _, _, event, d in rows if event == "alert"
        ),
    }


def _outcomes(common, entries, exits, priced):
    """Censure les sorties inconnues, hors fenêtre et les positions traversant une coupure."""
    starts = {key: at for key, at in entries.items() if _minute(at) in common}
    returns = []
    for key, at in starts.items():
        if key not in exits:
            continue
        end, result = exits[key]
        if result is None or end < at:
            continue
        first = _minute(at)
        if all(first + i * MINUTE in common for i in range((end - first) // MINUTE + 1)):
            returns.append(result)
    return {
        "entrées": len(starts),
        "sorties_comparables": len(returns),
        "censurées_ou_ouvertes": len(starts) - len(returns),
        "somme_R": str(sum(returns)) if returns else None,
        "tickets_chiffrés": priced,
    }


def _compare(epic, rows, blocked, session, witness, start, end):
    pulses = [(at, data["expiry"]) for at, _, kind, data in rows if kind == "pulse"]
    # Intraday 1.1 n'archive que l'EPIC. Ne jamais agréger deux échéances de séance.
    if not pulses or len({expiry for _, expiry in pulses}) != 1:
        return None
    local = Counter(_minute(at) for at, _ in pulses)
    # Une reprise de série peut être détectée par le moteur de clôtures lui-même.
    # Le marqueur reste dans les états suivants, seule la minute de coupure est écartée.
    bounds = (epic, start.isoformat(), end.isoformat())
    for (body,) in session.execute(
        "SELECT body FROM session_events WHERE epic=? AND at>=? AND at<?", bounds
    ):
        interruption = json.loads(body).get("interrupted")
        if interruption:
            blocked.add(_minute(_instant(interruption["utc"])))
    minutes, controls = Counter(), []
    query = """
        SELECT utc, event, lane, payload FROM theory
        WHERE epic=? AND utc>=? AND utc<? AND
        (event IN ('minute','gap') OR (event IN ('candidate','exit') AND lane IN ('B','D')))
        ORDER BY seq
    """
    for stamp, event, lane, raw in witness.execute(query, bounds):
        at = _instant(stamp)
        if event == "minute":
            minutes[_minute(at)] += 1
        elif event == "gap":
            blocked.add(_minute(at))
        else:
            controls.append((at, event, lane, json.loads(raw, object_hook=_decode)))
    common = {m for m, n in local.items() if n == 1 and minutes[m] == 1} - blocked
    if not common:
        return None
    report = {
        "échéance_séance": pulses[0][1],
        "minutes_communes": len(common),
        "plages_distinctes": sum(m - MINUTE not in common for m in common),
        "première_minute_utc": min(common).isoformat(),
        "dernière_minute_utc": max(common).isoformat(),
    }
    starts, exits, priced = {}, {}, Counter()
    for at, version, event, data in rows:
        if event == "alert":
            starts[version] = at
            if _minute(at) in common and data["monetary"]:
                priced["séance"] += 1
        elif event == "exit" and data["exit"] is not None and version in starts:
            pair = session.execute(
                "SELECT plan,ticket FROM session_versions JOIN session_alerts "
                "USING(epic,version) WHERE epic=? AND version=?",
                (epic, version),
            ).fetchone()
            if pair:
                plan, ticket = (json.loads(item, object_hook=_decode) for item in pair)
                sign = {"BUY": 1, "SELL": -1}[plan["side"]]
                movement = sign * (Decimal(data["exit"]) - ticket["entry"])
                exits[version] = (at, movement / ticket["stop_points"])
    report["séance"] = _outcomes(common, starts, exits, priced["séance"])
    for stamp, lane, raw in witness.execute(
        "SELECT utc,lane,payload FROM money WHERE epic=? AND utc>=? AND utc<? "
        "AND event='candidate' AND lane IN ('eurB','eurD')",
        bounds,
    ):
        if _minute(_instant(stamp)) in common and json.loads(raw)["action"] == "enter":
            priced[lane] += 1
    for lane in ("B", "D"):
        starts, exits = {}, {}
        for at, event, variant, data in controls:
            if variant != lane:
                continue
            if event == "candidate" and data["action"] == "enter":
                starts[at] = at
            elif event == "exit":
                exits[data["opened"]] = (at, data["net_R"])
        report[lane] = _outcomes(common, starts, exits, priced["eur" + lane])
    return report


def study(path: Path, start: datetime | None = None, end: datetime | None = None) -> dict:
    """Fenêtre UTC semi-ouverte. Ne pas agréger plusieurs comptes ou variantes."""
    match = re.fullmatch(r"seance-v1-([a-f0-9]{20})\.sqlite3", path.name)
    if not match:
        raise ValueError("Nom du journal de séance incompatible")
    witness = path.with_name(f"intraday-1.1-{match[1]}.sqlite3")
    start = _instant(start.isoformat()) if start else datetime.min.replace(tzinfo=UTC)
    end = _instant(end.isoformat()) if end else datetime.max.replace(tzinfo=UTC)
    if start >= end:
        raise ValueError("Fenêtre UTC vide ou inversée")
    events, blocked = defaultdict(list), defaultdict(set)
    comparisons = {}
    with _read(path) as session:
        for stamp, epic, version, event, raw in session.execute(
            "SELECT utc,epic,version,event,detail FROM session_measures "
            "WHERE utc>=? AND utc<? ORDER BY utc,rowid",
            (start.isoformat(), end.isoformat()),
        ):
            at, detail = _instant(stamp), json.loads(raw)
            if event == "interrupt":
                for key in detail["epics"]:
                    blocked[key].add(_minute(at))
            elif event == "start":
                blocked[""].add(_minute(at))
            elif epic:
                events[epic].append((at, version, event, detail))
        if witness.is_file() and events:
            with _read(witness) as control:
                for epic, rows in events.items():
                    result = _compare(
                        epic, rows, blocked[epic] | blocked[""], session, control, start, end
                    )
                    if result:
                        comparisons[epic] = result
    return {
        "mesures": {k: _summary(v) for k, v in events.items()},
        "comparaison": comparisons,
        "statut": (
            "Minutes de réception communes par EPIC · R théoriques après spread, hors frais"
            if comparisons
            else "Aucune fenêtre commune attestée avec les témoins B et D"
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", type=Path, help="Fichier seance-v1-*.sqlite3")
    parser.add_argument("--debut", type=_instant, help="Instant ISO inclus, avec décalage UTC")
    parser.add_argument("--fin", type=_instant, help="Instant ISO exclu, avec décalage UTC")
    args = parser.parse_args()
    path = args.journal
    if not path:
        from trading_ig_assistant.app.config import default_paper_database_path

        files = list(default_paper_database_path().parent.glob("seance-v1-*.sqlite3"))
        if not files:
            print("Aucun journal prospectif de séance disponible.")
            return
        if len(files) != 1:
            parser.error(
                "Plusieurs journaux disponibles. Sélectionner un seul fichier avec --journal."
            )
        path = files[0]
    try:
        result = study(path, args.debut, args.fin)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
        parser.error(f"Fenêtre ou journal invalide · {type(exc).__name__}")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
