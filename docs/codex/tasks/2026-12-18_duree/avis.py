"""Only timestamped, recorded material. Never turn old comments into orders."""

import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from comparateur import archive, default_paper_database_path, save


def evidence(rows, root, start, end):
    summaries, revisions, decisions, context = [], [], [], []
    dt = datetime.fromisoformat
    until = end.strftime("%Y-%m-%dT%H:%M:%S")
    with archive(default_paper_database_path()) as db:
        for at, kind, raw in db.execute(
            "SELECT timestamp_utc,event_type,payload_json FROM journal_events WHERE "
            "event_type IN ('market_plan_analysis','market_plan_revision','demo_decision_v1') "
            "AND timestamp_utc<? ORDER BY timestamp_utc,sequence",
            (until,),
        ):
            p = json.loads(raw)
            if kind == "market_plan_revision":
                x = p["plan"]
                if x["origin"] == "ai" and dt(x["expires_at_utc"]) >= start:
                    revisions.append(
                        dict(
                            epic=x["reference_epic"],
                            created=x["created_at_utc"],
                            received=at,
                            expires=x["expires_at_utc"],
                            side=x["side"],
                            decision=x["decision"],
                        )
                    )
            elif kind == "demo_decision_v1":
                if dt(at) >= start:
                    decisions.append((p.get("advice"), bool(p.get("changed_by_advice"))))
            elif p["status"] == "ready":
                for plan in p["result"]["plans"]:
                    snap = next(s for s in p["snapshots"] if s["market"] == plan["market"])
                    for x in plan["scenarios"]:
                        max_end = dt(at) + timedelta(minutes=x["horizon_minutes"])
                        if max_end < start:
                            continue
                        summaries.append(
                            dict(
                                epic=snap["epic"],
                                market=plan["market"],
                                response=at,
                                model=p["result"]["model"],
                                prompt=p["result"]["prompt_version"],
                                asof=snap["as_of_utc"],
                                decision=x["decision"],
                                bias=x["bias"],
                                minutes=x["horizon_minutes"],
                                response_plus_horizon=max_end.isoformat(),
                            )
                        )
        for a, b, model, version, bias in db.execute(
            "SELECT effective_at_utc,valid_until_utc,model_id,prompt_version,directional_bias "
            "FROM historical_market_contexts WHERE effective_at_utc<? ORDER BY effective_at_utc",
            (until,),
        ):
            if dt(b) >= start:
                context.append(
                    dict(effective=a, expires=b, model=model, version=version, bias=bias)
                )
    times = defaultdict(list)
    for r in revisions:
        times[r["epic"], r["created"]].append(r)
    comparison = []
    for row in rows:
        if row["profile"] != "A":
            continue
        seen = []
        for (epic, created), hist in times.items():
            if row["epic"] != epic or dt(created) > row["_at"]:
                continue
            available = [r for r in hist if dt(r["received"]) <= row["_at"]]
            if not available:
                continue
            last = available[-1]
            if row["_at"] < dt(last["expires"]) and last["decision"] != "DISCARDED":
                seen.append(last["decision"])
        possible = sum(
            x["epic"] == row["epic"]
            and dt(x["response"]) <= row["_at"] < dt(x["response_plus_horizon"])
            for x in summaries
        )
        comparison.append(
            dict(
                epic=row["epic"],
                entry=row["paris"],
                within_raw_horizon=possible,
                active_recorded_revisions=len(seen),
                views="|".join(seen),
            )
        )
    save(root / "gpt_reponses.csv", summaries, ["response", "epic", "minutes"])
    save(root / "gpt_plans.csv", revisions, ["epic", "created", "received", "expires"])
    save(root / "gpt_contexte.csv", context, ["effective", "expires"])
    save(root / "gpt_recoupement.csv", comparison, ["epic", "entry"])
    save(
        root / "gpt_decisions.csv",
        [dict(advice=k[0], changed=k[1], n=n) for k, n in Counter(decisions).items()],
        ["advice", "changed", "n"],
    )
