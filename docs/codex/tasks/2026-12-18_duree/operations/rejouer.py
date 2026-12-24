"""Rapprochement DÉMO du 18 décembre. Consultation locale, sans adaptateur IG."""

from __future__ import annotations

import csv
import json
import sys
from datetime import datetime
from decimal import Decimal as D
from io import StringIO
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from scripts.replay_analysis_cases import archive, check  # noqa: E402
from scripts.replay_timeframes import MINUTE, load  # noqa: E402
from trading_ig_assistant.app.config import default_paper_database_path  # noqa: E402
from trading_ig_assistant.services.indicator_service import _ema_series_values  # noqa: E402

DAY = "2026-12-18T"
END = DAY + "15:49:30Z"
GOLD, FR = "CS.D.CFEGOLD.CEF.IP", "IX.D.CAC.IMF.IP"
HORIZONS = (5, 15, 30, 60, 90, 180)

# Transcriptions anonymes antérieures, hors SQLite. Heures UTC, sens du ticket initial.
# Cf. or-stop-risque-18-decembre.md et positions-or-18-decembre.md.
# France 40 : seul le gain déclaré est connu. Ne pas reconstruire un fill à partir de ce gain.
CASES = (
    ("O1", GOLD, "sell", "09:24:07", "3651.74", "09:24:59", "3654.34", "-0.24"),
    ("O2", GOLD, "sell", "14:12:19", "3636.86", "14:15:59", "3639.94", "-0.29"),
    ("O3", GOLD, "buy", "14:19:08", "3642.28", "14:26:50", "3638.93", "-0.32"),
    ("F1", FR, "buy", "14:41:16", None, None, None, "3.30"),
)


def stamp(hms):
    return datetime.fromisoformat(DAY + hms + "Z")


def trend(bars, step):
    closes = [
        bar.close
        for j, bar in enumerate(bars, 1)
        if j >= step and (bar.timestamp_utc.minute + 1) % step == 0
    ]
    if len(closes) < 24:
        return "unknown", len(closes)
    f, s = _ema_series_values(closes, 9)[-1], _ema_series_values(closes, 21)
    side = "buy" if f > s[-1] > s[-4] else "sell" if f < s[-1] < s[-4] else "flat"
    return side, len(closes)


def ticket(db, epic, minute, side, bars):
    # Le Scanner et les ordres ont des espaces de pseudonymes distincts.
    rows = [
        (datetime.fromisoformat(at), kind, corr, owner, json.loads(raw))
        for at, kind, corr, owner, raw in db.execute(
            """SELECT timestamp_utc,event_type,correlation_id,account_ref,payload_json
        FROM journal_events WHERE instrument_id=? AND timestamp_utc>=? AND timestamp_utc<?
        AND event_type IN ('ig_demo_started','ig_demo_confirmed','trading_workspace_proposal',
                           'technical_analysis_evaluated','demo_decision_v1')
        ORDER BY sequence""",
            (
                epic,
                minute.strftime("%Y-%m-%dT%H:%M:"),
                (minute + MINUTE).strftime("%Y-%m-%dT%H:%M:"),
            ),
        )
    ]

    def one(kind, **required):
        [(at, corr, scope, p)] = [
            (at, corr, scope, p)
            for at, t, corr, scope, p in rows
            if t == kind and all(p.get(k) == v for k, v in required.items())
        ]
        return at, corr, scope, p

    prep, corr, scope, p = one("ig_demo_started", action="open", direction=side.upper())
    conf, link, acct, _ = one("ig_demo_confirmed", action="open", result="confirmed")
    check(corr and link == corr and acct == scope and prep <= conf, "Chaîne IG ambiguë")
    ready, link, acct, idea = one("trading_workspace_proposal", state="ready", signal=p["signal"])
    check(link == corr and acct == scope and ready <= prep, "Proposition non rapprochée")
    _, link, acct, _ = one("trading_workspace_proposal", state="sent", signal=p["signal"])
    check(link == corr and acct == scope, "Confirmation non rapprochée")
    [(at, tech)] = [
        (at, payload)
        for at, t, _, _, payload in rows
        if t == "technical_analysis_evaluated"
        and payload["environment"] == "demo"
        and payload["signal"]["signal_id"] == p["signal"]
    ]
    signal = tech["signal"]
    check(
        at <= ready
        and signal["strategy_id"] == idea["strategy"]
        and signal["side"] == side
        and datetime.fromisoformat(signal["generated_at_utc"]) == minute
        and signal["invalidation"] == idea["stop"]
        and signal["target"] == idea["limit"],
        "Incohérence signal et niveaux",
    )
    n = tech["closed_candle_window"]["used_closed_candles"]
    window = [bars[minute - i * MINUTE] for i in range(n, 0, -1)]
    check(max(b.available for b in window) <= at, "Bougie non disponible au signal")
    m5, n5 = trend([b.bid for b in window], 5)
    m15, n15 = trend([b.bid for b in window], 15)
    bias = "recalcule"
    if p.get("demo_revision"):
        decision, _, acct, dec = one("demo_decision_v1", side=side, strategy=idea["strategy"])
        check(
            acct == scope
            and dec["revision"] == p["demo_revision"]
            and at <= decision <= ready
            and dict(dec["trends"])[5] == m5
            and dict(dec["trends"])[15] == m15,
            "Biais ou décision non concordants",
        )
        bias = "journal_et_recalcul"
        reason = " / ".join([dec["reason"], *dec["confirmations"], dec["advice"]])
    else:
        check(
            idea["assisted_news_proof"] == p["assisted_news_proof"], "Preuve de veille divergente"
        )
        reason = idea["reason"]
    # Même hypothèse réinscrite de minute en minute, repérée par son signal initial.
    count, extension = db.execute(
        """SELECT COUNT(*), MAX(json_extract(payload_json,'$.episode_until'))
        FROM journal_events WHERE instrument_id=? AND account_ref=?
        AND event_type='trading_workspace_proposal' AND timestamp_utc>=? AND timestamp_utc<?
        AND json_extract(payload_json,'$.signal')=?
        AND json_extract(payload_json,'$.state')='sent'""",
        (epic, scope, minute.strftime("%Y-%m-%dT%H:%M:"), END, p["signal"]),
    ).fetchone()
    check(count >= 1, "Proposition envoyée introuvable")
    contract = p["cfd_contract"]
    check(D(contract["point_value"]) == 1 and p["account_currency"] == "EUR", "Devise ou point")
    [atr] = [
        i["value"] for i in tech["indicators"] if i["name"] == "atr" and i["required_points"] == 14
    ]
    features = dict(signal["features"])
    keys = (
        "fast_ema",
        "slow_ema",
        "slow_ema_slope",
        "extension_atr",
        "rsi",
        "distance_from_fast_atr",
        "support",
        "resistance",
        "breakout_distance_atr",
        "atr_percent",
    )
    return dict(
        epic=epic,
        sens=side,
        strategie=idea["strategy"],
        motif=reason,
        signal_m1_utc=minute,
        paire_recue_utc=window[-1].available,
        reception_utc=at,
        pret_utc=ready,
        preparation_utc=prep,
        confirmation_utc=conf,
        validite_initiale_utc=idea["valid_until"],
        lignes_sent=count,
        validite_prolongee_utc=extension,
        m1=n,
        m5=m5,
        n5=n5,
        m15=m15,
        n15=n15,
        preuve_biais=bias,
        atr14_m1=D(atr).quantize(D("0.000001")),
        bid_precedent=window[-2].bid.close,
        bid_m1=window[-1].bid.close,
        ask_m1=window[-1].ask.close,
        bid_preparation=p.get("entry_bid"),
        ask_preparation=p.get("entry_ask"),
        zone_basse=round(D(idea["entry_low"]), 6),
        zone_haute=round(D(idea["entry_high"]), 6),
        invalidation_bid=round(D(idea["stop"]), 6),
        cible_bid=round(D(idea["limit"]), 6),
        devise=contract["currency"],
        quantite=D(p["size"]),
        stop_pts=D(p["stop_distance"]),
        limite_pts=D(p["limit_distance"]),
        commission_eur=round(D(p["commission"]["round_trip_account"]), 2),
        perte_stop_eur=round(D(p["loss_at_stop_estimate"]), 2),
        risque_controle_eur=round(D(p["loss_estimate"]), 2),
        gain_vise_eur=round(D(p["net_target_gain_estimate"]), 2),
        **{k: round(D(features[k]), 6) if k in features else None for k in keys},
    )


def bounds(changes):
    return max([D(0), *changes]), -min([D(0), *changes])


def paths(db, bars, case):
    key, epic, side, hms, fill, out, price, pnl = case
    origin = stamp(hms)
    minute = origin.replace(second=0)
    t = ticket(db, epic, minute, side, bars)
    sign = 1 if side == "buy" else -1
    entry = D(fill or t["ask_preparation"])
    stop = entry - sign * t["stop_pts"]
    limit = entry + sign * t["limite_pts"]
    if fill:
        check(
            t["preparation_utc"].replace(microsecond=0) <= origin <= t["confirmation_utc"]
            and D(price) == stop,
            "Rapprochement IG divergent",
        )
    else:
        check(origin == t["confirmation_utc"].replace(microsecond=0), "Heure indicative")
    series = {}
    for k in range(max(HORIZONS)):
        ts = minute + k * MINUTE
        if ts not in bars:
            break
        m = bars[ts]
        series[k] = m.bid if sign > 0 else m.ask

    def changes(b):
        return [sign * (p - entry) for p in (b.high, b.low)]

    # Premier franchissement visible, sans attribution d'une cause au courtier.
    idx = next(
        k
        for k, b in series.items()
        if min(changes(b)) <= -t["stop_pts"] or max(changes(b)) >= t["limite_pts"]
    )
    adverse = min(changes(series[idx])) <= -t["stop_pts"]
    favorable = max(changes(series[idx])) >= t["limite_pts"]
    check(adverse != favorable and adverse == bool(out), "Franchissement divergent ou double")
    crossing = minute + idx * MINUTE
    if out:
        check(crossing == stamp(out).replace(second=0), "Minute de clôture divergente")
    # Bornes observables hors minutes partielles. Le dernier close de la première minute
    # n'est vécu que si l'opération est encore ouverte à la minute suivante.
    held = [sign * (D(price) - entry)] if price else []
    if idx:
        held.append(sign * (series[0].close - entry))
    for k in range(1, idx):
        held.extend(changes(series[k]))
    good, bad = bounds(held)
    upper_good, upper_bad = bounds([*held, *changes(series[0]), *changes(series[idx])])
    summary = dict(
        cas=key,
        **t,
        base_utc=origin,
        entree_ref=entry,
        preuve_entree="IG" if fill else "indicatif",
        stop=stop,
        limite=limit,
        sortie_ig_utc=stamp(out) if out else None,
        prix_sortie_ig=price,
        resultat_eur=pnl,
        preuve_resultat="IG_transcrit" if fill else "declare",
        touche_utc=crossing,
        touche="stop" if adverse else "limite",
        minimum_touche=series[idx].low,
        maximum_touche=series[idx].high,
        mfe_avant_pts=good,
        mae_avant_pts=bad,
        mfe_avant_max_pts=upper_good,
        mae_avant_max_pts=upper_bad,
        m1_disponibles_180=len(series),
    )
    horizons = []
    for h in HORIZONS:
        due = origin + h * MINUTE
        state = (
            "FIN_ARCHIVE"
            if due >= datetime.fromisoformat(END)
            else (
                "LACUNE"
                if len(series) < h
                else ("RETARD" if bars[minute + (h - 1) * MINUTE].available > due else "OK")
            )
        )
        row = dict(
            cas=key,
            minutes=h,
            echeance_utc=due,
            etat=state,
            phase=None,
            cloture_m1_utc=None,
            prix_sortie=None,
            mfe_pts=None,
            mae_pts=None,
            sortie_pts=None,
            resultat_devise=None,
            devise=t["devise"],
            mfe_apres_pts=None,
            mae_apres_pts=None,
        )
        if state == "OK":
            # Pas de haut/bas antérieur à l'entrée ni de bougie encore ouverte à l'échéance.
            path = [sign * (series[0].close - entry)]
            post = []
            for j in range(1, h):
                path.extend(changes(series[j]))
                if j > idx:
                    post.extend(changes(series[j]))
            value = series[h - 1].close
            delta = sign * (value - entry)
            row.update(
                phase=("apres" if out else "apres_touche") if h > idx else "avant",
                cloture_m1_utc=minute + h * MINUTE,
                prix_sortie=value,
                mfe_pts=bounds(path)[0],
                mae_pts=bounds(path)[1],
                sortie_pts=delta,
                resultat_devise=delta * t["quantite"],
            )
            if post:
                row.update(mfe_apres_pts=bounds(post)[0], mae_apres_pts=bounds(post)[1])
        horizons.append(row)
    return summary, horizons


def export(name, rows, verify):
    buf = StringIO()
    writer = csv.DictWriter(buf, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}
        )
    file = OUT / name
    if verify:
        check(file.read_text(encoding="utf-8") == buf.getvalue(), "Écart " + name)
    else:
        file.write_text(buf.getvalue(), encoding="utf-8", newline="\n")


def main():
    if sys.argv[1:] not in ([], ["--check"]):
        raise SystemExit("Option acceptée : --check")
    tickets = []
    horizons = []
    with archive(default_paper_database_path()) as db:
        [(owner,)] = db.execute(
            "SELECT DISTINCT account_ref FROM market_candles WHERE environment='demo' "
            "AND source_epic IN (?,?) AND timestamp_utc>=? AND timestamp_utc<?",
            (GOLD, FR, DAY, END),
        ).fetchall()
        prices = {epic: load(db, owner, epic, DAY + "00:00:00", END)[0] for epic in (GOLD, FR)}
        for case in CASES:
            row, rows = paths(db, prices[case[1]], case)
            tickets.append(row)
            horizons.extend(rows)
    check([r["lignes_sent"] for r in tickets] == [1, 5, 9, 26], "Occurrences inattendues")
    check(sum(r["etat"] == "OK" for r in horizons) == 20, "Couverture divergente")
    check(sum(D(r["resultat_eur"]) for r in tickets) == D("2.45"), "Bilan déclaré divergent")
    for name, rows in [("operations.csv", tickets), ("excursions.csv", horizons)]:
        export(name, rows, "--check" in sys.argv)
    print(
        len(tickets),
        "cas et",
        sum(r["etat"] == "OK" for r in horizons),
        "/",
        len(horizons),
        "horizons",
    )


if __name__ == "__main__":
    main()
