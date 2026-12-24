"""Audit des délais et témoin des décisions observées. Aucune donnée de compte exportée."""

import csv
import json
from collections import Counter
from datetime import datetime

from comparateur import HERE, HIST_END, archive, default_paper_database_path, save

dt = datetime.fromisoformat


def main():
    bound = HIST_END.strftime("%Y-%m-%dT%H:%M:%S")
    with archive(default_paper_database_path()) as db:
        events = list(
            db.execute(
                "SELECT timestamp_utc,instrument_id,event_type,payload_json FROM journal_events "
                "WHERE timestamp_utc>=? AND timestamp_utc<? AND event_type IN "
                "('demo_decision_v1','ig_demo_started','ig_demo_confirmed','ig_demo_cancelled',"
                "'demo_price_m1') ORDER BY timestamp_utc,sequence",
                ("2026-12-18T00:00:00", bound),
            )
        )
        gaps = list(
            db.execute(
                "SELECT source_epic,reason_code,count(*) FROM market_data_events "
                "WHERE environment='demo' AND observed_at_utc<? GROUP BY 1,2",
                (bound,),
            )
        )
    stamps = {}
    records = []
    for stamp, epic, kind, payload in events:
        p = json.loads(payload)
        if kind == "demo_price_m1":
            stamps[epic, dt(p["start"])] = dt(p["first"])
        elif stamp >= "2026-12-18T14:06":
            records.append(
                dict(
                    utc=stamp,
                    epic=epic,
                    kind=kind,
                    state=p.get("status", p.get("action")),
                    side=p.get("side", p.get("direction")),
                    strategy=p.get("strategy"),
                    advice=p.get("advice"),
                    changed=p.get("changed_by_advice"),
                )
            )
    where = HERE / "resultats"
    save(where / "moteur_observe.csv", records)
    save(where / "incidents.csv", [dict(epic=epic, code=code, n=n) for epic, code, n in gaps])
    for m in ("", "causal"):
        folder = where / m
        out = []
        for r in csv.DictReader(
            (folder / "parcours.csv").read_text(encoding="utf-8-sig").splitlines()
        ):
            if r["profile"] != "A":
                continue
            at = dt(r["paris"])
            first = stamps.get((r["epic"], at))
            ready = dt(r["signal_ready"])
            out.append(
                dict(
                    epic=r["epic"],
                    close_m5=r["close_m5"],
                    close_m15=r["close_m15"],
                    available_m15=r["available_m15"],
                    signal_ready=r["signal_ready"],
                    wait_ready=r["wait_ready"],
                    modeled_open=r["paris"],
                    signal_delay_s=r["signal_delay_s"],
                    open_after_signal_s=r["open_after_signal_s"],
                    open_after_wait_s=r["open_after_wait_s"],
                    first_tick_utc=first.isoformat() if first else None,
                    tick_after_signal_s=(first - ready).total_seconds() if first else None,
                    source="PRICE" if first else "CHART",
                )
            )
        save(folder / "delais.csv", out)
    print(Counter(r["kind"] for r in records))


if __name__ == "__main__":
    main()
