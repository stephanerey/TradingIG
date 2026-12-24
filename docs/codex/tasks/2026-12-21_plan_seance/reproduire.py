"""Export the four synthetic branches to stdout without opening any real account or database."""

import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests" / "unit")]


def offline(name, args):
    if name in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise AssertionError(name)


sys.addaudithook(offline)

from test_session_path import EPIC, NOW, D, Quote, SessionBook, _closes, at, initial, proof, replace  # noqa: E402
from test_session_study import control, journal, study  # noqa: E402

ms = {}
with tempfile.TemporaryDirectory() as d:
    p = Path(d)
    case = initial.__wrapped__(p)
    for name, evidence in [
        ("complet", True),
        ("incomplet", False),
        ("invalidé", False),
        ("retour", True),
    ]:
        path = p / ("seance-v1-" + hashlib.sha256(name.encode()).hexdigest()[:20] + ".sqlite3")
        b = SessionBook(path, NOW)
        source = case if evidence else replace(case, evidence=None)
        v = b.observe(source)

        def row(v):
            w, t = v.watch, v.preview
            return dict(
                utc=v.data.at.isoformat(),
                état=w.state,
                clôtures=w.count,
                paire=[str(v.data.quote.bid), str(v.data.quote.ask)],
                raison=w.reason,
                nouvelle_alerte=v.notify,
                quantité=t.quantity,
                perte_eur=t.loss_eur,
                gain_eur=t.gain_eur,
            )

        rec = [row(v)]
        if name == "invalidé":
            rec.append(row(next(_closes(b, source, [(8311, 8296)]))))
        else:
            for last in _closes(b, source, [(8318, 8312), (8316, 8316), (8317, 8317)]):
                rec.append(row(last))
            ts = at(15, 1)
            q = Quote(
                EPIC,
                D(8317) if name != "retour" else D("8322.50"),
                D(8319) if name != "retour" else D("8324.50"),
                ts,
                "-",
            )
            last = b.observe(
                replace(last.data, at=ts, quote=q, evidence=proof(ts) if evidence else None)
            )
            rec.append(row(last))
        ms[name] = dict(étapes=rec, mesures=study(path)["mesures"][EPIC])
    p1 = journal(p)
    control(p)
    ms["exemple_témoins_synthétiques"] = study(p1)
body = json.dumps(
    {
        "nature": (
            "Parcours fictifs de recette en environnement isolé. "
            "Comparaison sur des journaux synthétiques distincts."
        ),
        **ms,
    },
    indent=2,
    ensure_ascii=False,
    default=str,
)

print(body)
