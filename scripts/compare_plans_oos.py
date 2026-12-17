"""Compare three matched offline simulation ledgers, without generating trades."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median

VARIANTS = ("technical", "calendar", "assisted")
COSTS = ("commission", "slippage", "financing", "analysis")
FIELDS = (
    "session", "variant", "protocol_sha256", "dataset_sha256", "currency",
    "decisions", "missing", "trades", "gross_bid_ask", *COSTS,
)


def _amount(value: str) -> Decimal:
    # Preserve sub-cent costs until the result is reported.
    if not re.fullmatch(r"-?[0-9]{1,12}(?:[.][0-9]{1,8})?", value):
        raise ValueError("Montant inconnu ou invalide")
    return Decimal(value)


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def _drawdown(nets: list[Decimal]) -> Decimal:
    balance = peak = loss = Decimal(0)
    for net in nets:
        balance += net
        peak = max(peak, balance)
        loss = max(loss, peak - balance)
    return loss


def compare(path: Path, frozen: date, sessions: list[date]) -> dict:
    """One portfolio row per method and predeclared date, including abstentions."""
    if not sessions or sessions != sorted(set(sessions)) or frozen >= sessions[0]:
        raise ValueError("Séances chronologiques distinctes obligatoires après le gel")
    days = {day.isoformat(): {} for day in sessions}
    datasets, grids = {}, {}
    totals = {variant: Counter() for variant in VARIANTS}
    protocols, currencies = set(), set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError("En-tête de registre invalide")
        for row in reader:
            if None in row or not all(row.values()):
                raise ValueError("Ligne incomplète ou colonne en trop")
            day, variant = row["session"], row["variant"]
            if day not in days or variant not in totals or variant in days[day]:
                raise ValueError("Séance ou variante hors protocole ou en double")
            if not all(re.fullmatch(r"[a-f0-9]{64}", row[k])
                       for k in ("protocol_sha256", "dataset_sha256")):
                raise ValueError("Empreinte invalide")
            if datasets.setdefault(day, row["dataset_sha256"]) != row["dataset_sha256"]:
                raise ValueError("Données différentes pour une même séance")
            if not re.fullmatch("[A-Z]{3}", row["currency"]):
                raise ValueError("Devise invalide")
            protocols.add(row["protocol_sha256"])
            currencies.add(row["currency"])
            fields = ("decisions", "missing", "trades")
            if not all(re.fullmatch("[0-9]{1,10}", row[k]) for k in fields):
                raise ValueError("Compteur invalide")
            decisions, missing, trades = (int(row[k]) for k in fields)
            if not decisions or trades + missing > decisions:
                raise ValueError("Décompte impossible")
            if grids.setdefault(day, decisions) != decisions:
                raise ValueError("Grilles de décision différentes pour une même séance")
            gross = _amount(row["gross_bid_ask"])
            costs = {k: _amount(row[k]) for k in COSTS}
            if any(costs[k] < 0 for k in ("commission", "slippage", "analysis")):
                raise ValueError("Frais négatifs")
            if not trades and (gross or any(costs[k] for k in COSTS if k != "analysis")):
                raise ValueError("Résultat de transaction sans transaction")
            days[day][variant] = gross - sum(costs.values())
            totals[variant].update(
                decisions=decisions, missing=missing, trades=trades, gross_bid_ask=gross, **costs,
            )
    if any(len(group) != len(VARIANTS) for group in days.values()):
        raise ValueError("Séance manquante ou incomplète")
    if len(currencies) != 1 or len(protocols) != 1:
        raise ValueError("Devise ou protocole non identique")
    if len(set(datasets.values())) != len(days):
        raise ValueError("Même jeu horodaté réutilisé sur plusieurs séances")

    summary = {}
    for variant, values in totals.items():
        nets = [day[variant] for day in days.values()]
        summary[variant] = {
            **{k: _money(v) if isinstance(v, Decimal) else v for k, v in values.items()},
            "net": _money(sum(nets)), "max_drawdown_session_close": _money(_drawdown(nets)),
        }
    differences = {}
    for left, right in (
        ("calendar", "technical"), ("assisted", "technical"), ("assisted", "calendar"),
    ):
        delta = [day[left] - day[right] for day in days.values()]
        differences[f"{left}_minus_{right}"] = {
            "net": _money(sum(delta)), "median_session": _money(median(delta)),
            "positive": sum(v > 0 for v in delta), "negative": sum(v < 0 for v in delta),
            "equal": delta.count(0),
        }
    return {
        "scope": "Simulation déclarée, sans validation financière",
        "frozen": frozen.isoformat(), "protocol_sha256": protocols.pop(),
        "currency": currencies.pop(), "summary": summary, "differences": differences,
        "sessions": {
            day: {"dataset_sha256": datasets[day], **{k: _money(group[k]) for k in VARIANTS}}
            for day, group in days.items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--frozen", type=date.fromisoformat, required=True)
    parser.add_argument("--sessions", nargs="+", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.ledger, args.frozen, args.sessions), ensure_ascii=False,
                         indent=2))
    except (OSError, UnicodeError, csv.Error) as exc:
        parser.exit(1, f"Registre refusé ({type(exc).__name__}).\n")
    except ValueError as exc:
        parser.exit(1, f"Registre refusé. {exc}.\n")
