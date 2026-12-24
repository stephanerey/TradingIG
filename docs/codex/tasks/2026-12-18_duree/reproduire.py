"""Rejouer les témoins publiés dans un répertoire temporaire, sans écraser un CSV source."""

import csv
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

OUT = Path(__file__).resolve().parent
BASE = OUT.parent / "2026-12-18_intraday"
ROOT = OUT.parents[3]


def main():
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        for script in ("etude.py", "entrees_m5.py", "verifier.py"):
            code = (BASE / script).read_text(encoding="utf-8")
            code = code.replace("ROOT = OUT.parents[3]", "ROOT = Path(" + repr(str(ROOT)) + ")")
            (target / script).write_text(code, encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(target / script)], cwd=ROOT, check=True)
        for ref in sorted(BASE.glob("*.csv")):

            def digest(p):
                return hashlib.sha256(p.read_bytes()).hexdigest()

            rows.append([ref.name, digest(ref), digest(target / ref.name)])
        subprocess.run(
            [sys.executable, "-B", str(BASE / "tickets/replay.py"), "--check"], cwd=ROOT, check=True
        )
    (OUT / "resultats").mkdir(exist_ok=True)
    with (OUT / "resultats/temoins.csv").open("w", encoding="utf-8", newline="") as file:
        w = csv.writer(file)
        w.writerow(["fichier", "original_sha256", "rejeu_sha256"])
        w.writerows(rows)
    if len(rows) != 6 or any(a != b for _, a, b in rows):
        raise ValueError("Écart avec les fichiers publiés")
    print("Six témoins identiques et 69 parcours des anciens tickets vérifiés.")


if __name__ == "__main__":
    main()
