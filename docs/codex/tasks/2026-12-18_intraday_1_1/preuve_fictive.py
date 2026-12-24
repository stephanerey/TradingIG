"""Local-only fixture. The volatile recording and all account terms are synthetic."""

# ruff: noqa: E402
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests/unit")]
import csv

from test_intraday_monitor import BASE, EPIC, MINUTE, SEC, D, evidence, paired

from trading_ig_assistant.app.intraday_journal import LocalJournal, replay_events
from trading_ig_assistant.services.intraday_context import Bias
from trading_ig_assistant.services.intraday_engine import Context, Quote

with tempfile.TemporaryDirectory() as work:
    with closing(LocalJournal(Path(work) / "test.sqlite3", "test")) as journal:
        journal.push("session", (BASE - 360 * MINUTE, [EPIC]))
        for i in range(-360, 0):
            journal.push("minute", (paired(i), "chart"))
        t = BASE + MINUTE + SEC
        bias = Bias(
            EPIC,
            -1,
            BASE,
            t,
            BASE + 15 * MINUTE,
            15,
            ("source-fictive",),
            "Annonce de test",
            "Démenti",
            "QUALIFIED",
        )
        journal.push("context", Context(EPIC, t, bias, evidence=evidence(t)))
        journal.push("minute", (paired(0), "chart"))
        journal.push("decision", (EPIC, BASE, t + SEC / 2))
        for at, bid in [(t + SEC / 4, 99), (t + SEC, 100), (t + 4 * SEC, 104)]:
            journal.push("quote", Quote(EPIC, D(bid), D(bid) + D(".1"), at, at))
        assert not journal.engine.opened
        assert sum(r.get("changed", False) for r in replay_events(journal.db).records) == 2
        fn = journal.path
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(ROOT / "scripts/replay_intraday_11.py"),
            "--phase",
            "journal",
            "--journal",
            str(fn),
            "--sortie",
            work,
        ],
        check=True,
    )
    out = Path(work) / "journal"
    for name in ["theorie_R", "faisabilite_EUR", "couverture", "decisions", "signaux"]:
        rows = list(csv.DictReader((out / (name + ".csv")).open(encoding="utf-8-sig")))
        print(name, len(rows))
        if name == "faisabilite_EUR":
            x = next(r for r in rows if r["lane"] == "eurD")
            assert x["net_eur"] == "9.894000"
            print(
                {
                    k: x[k]
                    for k in [
                        "stop",
                        "target",
                        "entry",
                        "quantity",
                        "net_eur",
                        "cost_eur",
                        "reserved_eur",
                        "loss_eur",
                        "gain_eur",
                    ]
                }
            )
        if name == "couverture":
            assert rows[-1]["modifies"] == "1"
        if name in ["theorie_R", "faisabilite_EUR", "couverture", "decisions"]:
            (Path(__file__).resolve().parent / ("fictif_" + name + ".csv")).write_bytes(
                (out / (name + ".csv")).read_bytes()
            )
