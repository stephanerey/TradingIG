"""Run one isolated, fixed-window comparison, never a trading session."""

import argparse
import hashlib
import json
import sys
from datetime import UTC, date, datetime, time, timedelta

from avis import evidence
from comparateur import (
    EXT_END,
    FUTURE,
    HERE,
    HIST_END,
    PARIS,
    base,
    check,
    compute,
    read,
    save,
)
from mesures import export


def verify_files():
    manifest = json.loads((HERE / "version.json").read_text(encoding="utf-8"))
    for rel, expected in manifest["sha256"].items():
        file = base.ROOT / rel
        if not file.exists():
            raise FileNotFoundError(file)
        if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Code différent de la version figée : {rel}")


def run(phase, last):
    verify_files()
    check(sys.version.split()[0] == "3.12.8", "Rejeu de référence sous Python 3.12.8")
    if phase == "historique":
        start, end = datetime.fromisoformat(base.START).replace(tzinfo=UTC), HIST_END
        root = HERE / "resultats"
    elif phase == "prolongement":
        start, end = HIST_END, EXT_END
        root = HERE / "extension"
    else:
        start = FUTURE
        today = datetime.now(tz=PARIS).date()
        if last is None:
            last = today - timedelta(days=1)
        check(last < today, "La date de fin doit correspondre à une journée parisienne achevée")
        end = datetime.combine(last + timedelta(days=1), time.min, tzinfo=PARIS).astimezone(UTC)
        root = HERE / "prospectif" / str(last)
        if end <= start:
            save(
                root / "etat.csv",
                [
                    dict(
                        debut_paris=start.astimezone(PARIS),
                        derniere_date_complete=last,
                        statut="aucune séance nouvelle achevée",
                        n=0,
                    )
                ],
            )
            print("Aucune séance nouvelle achevée. Aucune observation fabriquée.")
            return
    groups = read(end)
    counts = []
    for (epic, _), bars in groups.items():
        valid = [t for t in bars if start <= t < end]
        if valid:
            counts.append(dict(epic=epic, minutes=len(valid), first=min(valid), last=max(valid)))
    save(root / "series.csv", counts, ["epic", "minutes", "first", "last"])
    # Freeze the earlier history. In a separate extension, use the additional observations
    # to resolve previously censored exits without introducing any new signal retroactively.
    if phase == "prolongement":
        import csv
        from decimal import Decimal

        from comparateur import CELLS, path

        idx = {(epic, t): bars for (epic, _), bars in groups.items() for t in bars}
        for sub in ("", "causal"):
            output = []
            with (HERE / "resultats" / sub / "parcours.csv").open(encoding="utf-8-sig") as file:
                for r in csv.DictReader(file):
                    if r["missing"] != "archive_end":
                        continue
                    at = datetime.fromisoformat(r["paris"]).astimezone(UTC)
                    c = r["profile"]
                    data = idx[r["epic"], at]
                    item = path(
                        data,
                        max(data),
                        at,
                        {CELLS[c][0]: (Decimal(r["stop"]), Decimal(r["target"]))},
                        dict(
                            direction=int(r["direction"]),
                            entry=Decimal(r["entry"]),
                            spread=Decimal(r["spread"]),
                        ),
                        c,
                        end,
                    )
                    output.append(
                        dict(
                            epic=r["epic"],
                            entry=r["paris"],
                            cell=c,
                            kept=r["kept"],
                            old_min=r["minutes"],
                            new_min=item["minutes"],
                            new_status=item["reason"],
                            missing=item["missing"],
                            result_R=item["net_R"],
                        )
                    )
            save(root / sub / "suivi.csv", output, ["epic", "entry", "cell"])
    variants = compute(groups, start, end, root, phase == "historique")
    for strict, rows in variants.items():
        dest = root / "causal" if strict else root
        export(rows, dest)
        evidence(rows, dest, start, end)
        if rows:
            print("Entrées", len(rows) // 4, "strict", strict)
        else:
            print("Aucune entrée disponible, strict", strict)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--phase", choices=["historique", "prolongement", "prospectif"], default="historique"
    )
    parser.add_argument(
        "--au", type=date.fromisoformat, help="Dernier jour prospectif inclus, Paris."
    )
    args = parser.parse_args()
    run(args.phase, args.au)
