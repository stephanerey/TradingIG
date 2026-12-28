"""Décisions archivées, sans appel externe et sans exporter les dossiers privés."""

import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from trading_ig_assistant.v2.structures import POLICY, propose, utc  # noqa: E402


def report(path):
    counts, decisions, free, reasons = Counter(), Counter(), Counter(), Counter()
    attempts, occurrences = Counter(), Counter()
    identities = set()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for (body,) in db.execute(
            """SELECT payload_json FROM journal_events WHERE event_type='market_indicators_v2'
            AND timestamp_utc >= '2026-12-23T19:55:09' AND timestamp_utc < '2026-12-24T08:00:00'
            ORDER BY timestamp_utc"""
        ):
            cycle = json.loads(body)
            votes = {
                o["market"]: o["value"] for o in cycle["observations"] if o["field"] == "action"
            }
            for row in cycle["packet"]["dossier"]["markets"]:
                market = row["market"]
                counts[market] += 1
                vote = votes.get(market, "absent")
                decisions[vote] += 1
                # Seulement les niveaux réellement joints alors. Ne pas restaurer des
                # données apparues après la coupure, ni rejouer le modèle.
                as_of = utc(cycle["packet"]["dossier"]["as_of_utc"])
                ideas = propose(row["session"], as_of)
                attempts[market] += bool(ideas)
                occurrences[market] += len(ideas)
                identities.update(i["id"] for i in ideas)
                if blocker := row["session"]["plan_blocker"]:
                    reasons[market, blocker.split(" du ")[0]] += 1
                else:
                    free[vote] += 1
    return dict(
        marches=counts,
        comparaison_locale_sans_ia=dict(
            regle=POLICY,
            perimetre="Niveaux joints à l’époque, 16 au plus. Aucune autorisation.",
            dossiers_avec_geometrie=attempts,
            occurrences=occurrences,
            identifiants_distincts=len(identities),
        ),
        decisions=decisions,
        sans_blocage=free,
        bloques=sum(reasons.values()),
        motifs={" · ".join(k): v for k, v in reasons.items()},
    )


if __name__ == "__main__":
    from trading_ig_assistant.app.config import default_paper_database_path

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else default_paper_database_path()
    print(json.dumps(report(path), indent=2, ensure_ascii=False))
