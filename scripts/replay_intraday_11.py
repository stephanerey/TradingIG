"""Reproduce the fixed 1.0 comparison, then measure the isolated 1.1 delta."""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "docs/codex/tasks/2026-12-18_duree"
HERE = ROOT / "docs/codex/tasks/2026-12-18_intraday_1_1"
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(FROZEN)]

from comparateur import HIST_END, MARKETS, PARIS, read  # noqa: E402

from trading_ig_assistant.services.intraday_engine import START, IntradayEngine, Quote  # noqa: E402


def replay(groups, start, end, *, legacy=False, m1=False):
    engine = IntradayEngine(historical=True, legacy=legacy, m1=m1, start=start)
    # The modelled M1 open at t is visible before a bar received exactly at t.
    events = []
    for (epic, series), bars in groups.items():
        for t, bar in bars.items():
            if t >= start and t < end:
                events.append((t, 0, epic, str(series), bar))
            if bar.available < end:
                events.append((bar.available, 1, epic, str(series), bar))
    for at, closed, epic, series, bar in sorted(events):
        if at < start:
            engine.minute(bar, series, warm=True)
            engine.records.clear()
            continue
        if closed:
            engine.minute(bar, series)
        else:
            engine.quote(Quote(epic, bar.bid.open, bar.ask.open, at, at, True))
    engine.advance(end)
    engine.finish_replay()
    return engine


def _rows(path):
    with path.open(encoding="utf-8-sig") as src:
        return list(csv.DictReader(src))


def verify_sources():
    import zipfile

    frozen = FROZEN / "TradingIG-Essai-Intraday-1.0.zip"
    if (
        hashlib.sha256(frozen.read_bytes()).hexdigest()
        != "5f24ddcf51770e889407a62aaaab975fc69d29b3ad8eb67607de47f91be4ad4b"
    ):
        raise ValueError("Archive 1.0 modifiée")
    with zipfile.ZipFile(frozen) as z:
        for name in z.namelist():
            if name != "LIRE-MOI.md" and z.read(name) != (ROOT / name).read_bytes():
                raise ValueError(f"Fichier gelé modifié · {name}")


def verify_witness(records):
    """Match the decisions, levels, paired prices and all known/unknown outcomes."""
    ref = FROZEN / "resultats/causal"
    paths = _rows(ref / "parcours.csv")
    cand = {(r["epic"], r["utc"], r["lane"]): r for r in records if r["event"] == "candidate"}
    exits = {(r["epic"], r["opened"], r["lane"]): r for r in records if r["event"] == "exit"}
    controls = []

    def check(key, ok):
        if not ok:
            raise ValueError(f"Divergence du rejeu · {key}")
        controls.append(dict(test=key, result="OK"))

    for lane in ["B", "D", "C", "M1"]:
        if lane == "M1":
            samples = [
                r
                for r in _rows(FROZEN / "signaux/trajectoires.csv")
                if r["mode"] == "differe" and r["cell"] == "D" and r["cohort"] == "M1+M15"
            ]
        else:
            samples = [r for r in paths if r["profile"] == lane]
        check(lane + " candidats", len(samples) == sum(k[2] == lane for k in cand))
        for x in samples:
            at = datetime.fromisoformat(x.get("paris") or x["entry_paris"]).astimezone(UTC)
            epic = next(e for e, m in MARKETS.items() if m == x["market"])
            key = epic, at, lane
            row = cand[key]
            if (row["action"] == "enter") != (x["kept"] == "True") or any(
                abs(row[f] - Decimal(x[f])) > Decimal("0.000001")
                for f in ("entry", "stop", "target")
            ):
                raise ValueError(f"Divergence d’entrée · {key}")
            if row["action"] == "enter":
                result = exits[key]
                if (
                    bool(x["net_R"]) != (result["net_R"] is not None)
                    or x["net_R"]
                    and abs(Decimal(x["net_R"]) - result["net_R"]) > Decimal("0.000001")
                ):
                    raise ValueError(f"Divergence de sortie · {key}")
        check(f"{lane} · {len(samples)} prix, niveaux, occupations et issues retenues", True)
    for lane, other, total, n, paired, n_pairs in [
        ("B", "D", "-6.320", 59, "1.845", 30),
        ("D", "B", "3.067", 35, "2.168", 30),
        ("syncB", "syncD", "1.886", 38, "4.886", 35),
        ("syncD", "syncB", "3.067", 35, "3.067", 35),
    ]:
        valid = {
            (e, t): r["net_R"]
            for (e, t, k), r in exits.items()
            if k == lane and r["net_R"] is not None
        }
        common = [
            v
            for (e, t), v in valid.items()
            if exits.get((e, t, other), {}).get("net_R") is not None
        ]
        check(
            f"{lane} · {n} issues et {n_pairs} paires",
            len(valid) == n
            and len(common) == n_pairs
            and abs(sum(valid.values()) - Decimal(total)) <= Decimal("0.002")
            and abs(sum(common) - Decimal(paired)) <= Decimal("0.002"),
        )
    return controls


def save(out, name, rows):
    rows = list(rows)
    columns = list(dict.fromkeys(k for r in rows for k in r)) or ["epic", "utc", "event"]
    out.mkdir(exist_ok=True, parents=True)
    with (out / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, columns)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    k: (
                        v.isoformat()
                        if isinstance(v, datetime)
                        else f"{v:.6f}"
                        if isinstance(v, Decimal)
                        else v
                    )
                    for k, v in row.items()
                }
            )


def summary(candidates, exits, lanes, market):
    for lane in lanes:
        cohort = [r for r in candidates if r["lane"] == lane]
        other = lanes[1] if lane == lanes[0] else lanes[0]
        orders = {(r["epic"], r["utc"]) for r in cohort if r["action"] == "enter"}
        peers = {
            (r["epic"], r["utc"])
            for r in candidates
            if r["lane"] == other and r["action"] == "enter"
        }
        outcomes = {k: exits.get((*k, lane), {}) for k in sorted(orders)}
        known = {k: r["net_R"] for k, r in outcomes.items() if r.get("net_R") is not None}
        both = {
            k: v for k, v in known.items() if exits.get((*k, other), {}).get("net_R") is not None
        }
        durations = [outcomes[k]["minutes"] for k in known]
        reasons = Counter(r["action"] for r in cohort)
        yield dict(
            marche=market,
            profil=lane,
            candidats=len(cohort),
            entrees=len(orders),
            issues_connues=len(known),
            inconnues=sum(bool(v) for v in outcomes.values()) - len(known),
            en_cours=sum(not v for v in outcomes.values()),
            net_R=sum(known.values()) if known else None,
            paires_completes=len(both),
            R_commun=sum(both.values()) if both else None,
            autres_connues=len(known) - len(both),
            R_reste=sum(v for k, v in known.items() if k not in both)
            if len(known) > len(both)
            else None,
            entree_differente=len(orders - peers),
            autre_issue_inconnue=sum(
                (*k, other) in exits and exits[*k, other].get("net_R") is None for k in orders
            ),
            occupe=reasons["occupied"],
            signal_anterieur=reasons["previous_signal"],
            duree_mediane_min=median(durations) if durations else None,
            min_30_a_180=sum(30 <= d <= 180 for d in durations),
            avant_30=sum(d < 30 for d in durations),
            preuves_manquantes=reasons["missing"],
            taille_refusee=reasons["minimum"],
            cout_refuse=reasons["cost"],
            refus_courtier=reasons["broker_refused"],
            jours_entrees=len({t.astimezone(PARIS).date() for _, t in orders}),
            pnl_eur=sum(r["net_eur"] for r in outcomes.values() if r.get("net_eur") is not None)
            if any(r.get("net_eur") is not None for r in outcomes.values())
            else None,
            sans_issue_eur=sum(bool(r) and r.get("net_eur") is None for r in outcomes.values())
            if lane.startswith("eur")
            else None,
        )


def verify_o3(groups, engine, out):
    from trading_ig_assistant.services.intraday_signal import build_m1_control

    o3 = next(r for r in _rows(FROZEN / "operations/operations.csv") if r["cas"] == "O3")
    t = datetime.fromisoformat(o3["signal_m1_utc"])
    bars = groups[o3["epic"], "chart"]
    before = bars[t - timedelta(minutes=2)].bid.close
    current = bars[t - timedelta(minutes=1)].bid.close
    previous = t - timedelta(minutes=4)
    quotes = [
        r
        for r in engine.records
        if r["event"] == "quote"
        and r["epic"] == o3["epic"]
        and r["step"] == 5
        and previous <= r["closed"] <= t
    ]
    ctrl, reason = build_m1_control({k: b for k, b in bars.items() if k <= t}, t)
    if not (
        before == Decimal("3641.71")
        and current == Decimal("3641.22")
        and current < before
        and o3["sens"] == "buy"
        and o3["m15"] == "sell"
        and ctrl is None
        and "contraire" in reason
        and len(quotes) == 1
        and quotes[0]["sign"] == -1
        and quotes[0]["closed"] == previous
        and "hors" in quotes[0]["reason"]
    ):
        raise ValueError("Écart sur le cas historique O3")
    save(
        out,
        "or_O3",
        [
            dict(
                cas="O3",
                cloture_utc=t,
                bid_precedent=before,
                bid=current,
                historique=o3["sens"],
                m15=o3["m15"],
                derniere_m5=previous,
                m5="sell",
                prix_reconstitue_utc=quotes[0]["utc"],
                bid_ouverture=quotes[0]["bid"],
                motif_m5=quotes[0]["reason"],
                temoin_m1_apres_attente=reason,
            )
        ],
    )


def inspect_coverage(engine, out):
    from scripts.replay_analysis_cases import archive
    from trading_ig_assistant.app.config import default_paper_database_path

    matches = _rows(FROZEN / "resultats/causal/gpt_recoupement.csv")
    active = {
        (x["epic"], datetime.fromisoformat(x["entry"])): int(x["active_recorded_revisions"])
        for x in matches
    }
    entries = {
        (x["epic"], x["utc"])
        for x in engine.records
        if x["event"] == "candidate" and x["lane"] == "D"
    }
    if entries != active.keys() or any(active.values()):
        raise ValueError("Vérifier la couverture historique avant comparaison")
    with archive(default_paper_database_path()) as db:
        end = HIST_END.strftime("%Y-%m-%dT%H:%M:%S")
        holds = db.execute(
            "SELECT COUNT(*) FROM journal_events WHERE event_type='demo_market_protection' "
            "AND timestamp_utc<? AND json_extract(payload_json,'$.start')<? "
            "AND json_extract(payload_json,'$.end')>='2026-12-08'",
            (end, end),
        ).fetchone()[0]
        if holds:
            raise ValueError("Revoir les protections historiques disponibles")
    save(
        out,
        "couverture_historique",
        [
            dict(
                epic=epic,
                entrees=sum(e == epic for e, t in entries),
                plans_actifs=sum(v for (e, t), v in active.items() if e == epic),
                suspensions_dans_periode=0,
            )
            for epic in MARKETS
        ],
    )


def export(engine, out, calendar=None):
    records = engine.records
    candidates = [r for r in records if r["event"] == "candidate"]
    exits = {(r["epic"], r["opened"], r["lane"]): r for r in records if r["event"] == "exit"}
    paths = []
    for r in candidates:
        money = r.get("money") or {}
        exit_row = exits.get((r["epic"], r["utc"], r["lane"]), {})
        paths.append(
            {
                **{k: v for k, v in r.items() if k not in ("money", "sources", "quota")},
                **{
                    k: money.get(k)
                    for k in (
                        "quantity",
                        "state",
                        "reason",
                        "loss_eur",
                        "gain_eur",
                        "cost_eur",
                        "spread_eur",
                        "extra_reserve_eur",
                        "reserved_eur",
                        "margin_eur",
                        "notional_eur",
                    )
                },
                **{
                    k: exit_row.get(k)
                    for k in ("status", "minutes", "net_R", "net_eur", "price", "released")
                },
            }
        )
    save(out, "theorie_R", (r for r in paths if not r["lane"].startswith("eur")))
    save(out, "faisabilite_EUR", (r for r in paths if r["lane"].startswith("eur")))
    save(out, "interruptions", (r for r in records if r["event"] in ("gap", "depth", "session")))
    save(out, "fenetres", (r for r in records if r["event"] == "window"))
    save(out, "decisions", (r for r in records if r["event"] in ("quote", "decision")))
    save(
        out,
        "clotures",
        (
            dict(
                epic=r["epic"],
                utc=r["utc"],
                end=r["end"],
                available=r["available"],
                m15=r["m15"],
                covered=r["covered"],
            )
            for r in records
            if r["event"] == "minute"
        ),
    )
    save(
        out,
        "signaux",
        (
            {**{k: v for k, v in r.items() if k != "setup"}, **(r["setup"] or {})}
            for r in records
            if r["event"] == "signal"
        ),
    )
    stats, coverage = {}, []
    from scripts.intraday_sessions import session_report

    sessions, review = session_report(records, calendar, engine.now)
    save(out, "bilan_20", review)
    complete = {r["epic"]: r["complete"] for r in review}
    for epic, market in [*MARKETS.items(), (None, "Total")]:
        sub = [r for r in records if not epic or r["epic"] == epic]
        c = [r for r in sub if r["event"] == "candidate"]
        for file, lanes in [
            ("independants", ("B", "D")),
            ("synchronises", ("syncB", "syncD")),
            ("assiste", ("D", "GPT")),
            ("monetaire", ("eurD", "eurB", "eurGPT")),
            ("temoins", ("C", "M1")),
        ]:
            if file == "temoins" and not engine.historical:
                continue
            stats.setdefault(file, []).extend(summary(c, exits, lanes, market))
        bars = [r for r in sub if r["event"] == "minute"]
        days = Counter((r["end"] - timedelta(minutes=1)).astimezone(PARIS).date() for r in bars)
        gpt = [r for r in c if r["lane"] == "GPT"]
        d = {(r["epic"], r["utc"]): r["action"] for r in c if r["lane"] == "D"}
        monetary = [r for r in c if r["lane"] == "eurD"]
        causes = Counter(r["action"] for r in monetary)
        coverage.append(
            dict(
                marche=market,
                minutes=len(bars),
                jours_observes=len(days),
                jours_attestes=complete[epic or "Total"],
                minutes_IA=None if engine.historical else sum(r["covered"] for r in bars),
                minutes_quota=None
                if engine.historical
                else sum("QUOTA" in r["quota"].upper() for r in bars),
                candidats=len(gpt),
                couverts=sum(r["covered"] for r in gpt),
                modifies=sum(r["changed"] for r in gpt),
                occupation_indirecte=sum(d[r["epic"], r["utc"]] != r["before"] for r in gpt),
                conclusion="apport IA non mesurable"
                if not any(r["covered"] for r in gpt)
                else "comparaison descriptive",
                fenetres90=sum(r.get("duration") == 90 for r in sub),
                fenetres180=sum(r.get("duration") == 180 for r in sub),
                ruptures=sum(r["event"] == "gap" for r in sub),
                entrees_euros=causes["enter"],
                manquant=causes["missing"],
                minimum=causes["minimum"],
                cout=causes["cost"],
                refus_courtier=causes["broker_refused"],
                autres_refus=sum(
                    n
                    for k, n in causes.items()
                    if k not in ("enter", "missing", "minimum", "cost", "broker_refused")
                ),
            )
        )
    for file, table in stats.items():
        save(out, file, table)
    save(out, "couverture", coverage)
    save(out, "seances", sessions)
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--phase", choices=["historique", "prospectif", "journal"], default="historique"
    )
    parser.add_argument("--journal", type=Path, help="Journal local 1.1 en lecture seule")
    parser.add_argument("--seances", type=Path, help="CSV local des plages attestées par EPIC")
    parser.add_argument("--sortie", type=Path, default=HERE)
    args = parser.parse_args()
    verify_sources()
    today = datetime.now(tz=PARIS).date()
    end = datetime.combine(today, time.min, tzinfo=PARIS).astimezone(UTC)
    out = args.sortie / args.phase
    if args.phase == "historique":
        groups = read(HIST_END)
        start = datetime(2026, 12, 8, tzinfo=UTC)
        legacy = replay(groups, start, HIST_END, legacy=True, m1=True)
        checks = verify_witness(legacy.records)
        verify_o3(groups, legacy, out)
        inspect_coverage(legacy, out)
        save(out, "controles", checks)
        export(legacy, out / "convention_1_0")
        new = replay(groups, start, HIST_END)
        # M1 remains a distinct, frozen offline control, never an input to M5.
        new.records.extend(r for r in legacy.records if r["lane"] == "M1")
        new.records.sort(key=lambda r: r["utc"])
        export(new, out / "convention_1_1")
        old = {
            (r["epic"], r["utc"], r["lane"]): r["action"]
            for r in legacy.records
            if r["event"] == "candidate"
        }
        delta = []
        for r in new.records:
            if r["event"] != "candidate":
                continue
            before = old.pop((r["epic"], r["utc"], r["lane"]))
            if before != r["action"]:
                delta.append(
                    dict(
                        epic=r["epic"],
                        utc=r["utc"],
                        profile=r["lane"],
                        signal=r["closed"],
                        avant=before,
                        apres=r["action"],
                    )
                )
        if old:
            raise ValueError("Candidats non rapprochés")
        save(out, "effet_reentree", delta)
        print(f"Référence vérifiée · {len(checks)} contrôles · O3 conforme · {len(delta)} écarts")
    elif args.phase == "prospectif":
        out = out / str(today - timedelta(days=1))
        if end <= START:
            from scripts.intraday_sessions import session_report

            save(out, "bilan_20", session_report([], args.seances, end)[1])
            save(
                out,
                "etat",
                [dict(seances=0, debut=START, statut="Aucune nouvelle journée achevée")],
            )
            print("Aucune nouvelle journée achevée")
            return
        engine = replay(read(end), START, end, m1=True)
        export(engine, out, args.seances)
        print("Rejeu M1 jusqu'à la dernière date parisienne achevée · séances à qualifier")
    else:
        import sqlite3
        from contextlib import closing

        from trading_ig_assistant.app.config import default_paper_database_path
        from trading_ig_assistant.app.intraday_journal import replay_events

        files = (
            [args.journal]
            if args.journal
            else list(default_paper_database_path().parent.glob("intraday-1.1-*.sqlite3"))
        )
        if len(files) != 1:
            parser.error("Indiquer --journal pour sélectionner un unique fichier Intraday 1.1")
        with closing(sqlite3.connect(files[0].resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            engine = replay_events(db)
        export(engine, out, args.seances)
        print("Journal réel rejoué · positions non terminées laissées ouvertes")


if __name__ == "__main__":
    main()
