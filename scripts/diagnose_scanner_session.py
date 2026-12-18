"""Diagnostic agrégé du Scanner dans le journal SQLite local, sans accès IG."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

_EVALUATED = "technical_analysis_evaluated"
_SKIPPED = "technical_analysis_skipped"
_PLAN = "market_plan_revision"
_PROPOSAL = "trading_workspace_proposal"
_ORIGINS = {"scanner_workspace", "scanner_workspace_demo_assisted_news"}
_EPIC = re.compile(r"[A-Z]{2}[.][A-Z](?:[.][A-Z0-9_+-]{1,32}){2,5}")
_COST_CODES = frozenset({
    "CFD_IDENTITY_UNVERIFIED", "CFD_CURRENCY_UNVERIFIED", "CFD_PRICE_UNIT_UNVERIFIED",
    "CFD_PRODUCT_UNSUPPORTED", "CFD_DETAILS_INVALID", "CFD_TERMS_UNVERIFIED",
    "CFD_POINT_VALUE_MISSING", "CFD_FX_PAIR_UNVERIFIED", "CFD_FX_QUOTE_MISSING",
    "CFD_FX_NOT_REQUESTED", "CFD_FX_PAIR_NOT_FOUND", "CFD_FX_QUOTE_STALE",
    "CFD_FX_INCOMPATIBLE", "CFD_FX_RATE_ONLY", "CFD_REFERENCE_NOT_FOLLOWED",
    "CFD_COMMISSION_DATED",
    "CFD_COMMISSION_CURRENCIES", "CFD_SPREAD_MISSING", "CFD_COMMISSION_UNVERIFIED",
})
_COUNTS = """
    ready skipped flat directional buy sell watch candidate no_trade unranked neutral
    technical_100 missing_context missing_cost cost_zero missing_market_risk component_veto
    commission_unattested point_value_unattested fx_unattested
    plan_revisions active_plan_revisions
    ig_started ig_scanner_started ig_open_started ig_confirmed ig_cancelled ig_rejected
""".split()
_DISTINCT = ("distinct_signals", "distinct_active_plans", "proposals", "ready_proposals",
             "blocked_proposals", "waiting_proposals")


def parse_utc(text: str) -> datetime:
    instant = datetime.fromisoformat(text)
    if instant.utcoffset() != timedelta(0):
        raise ValueError("UTC explicite obligatoire.")
    return instant


def _plan_scopes(conn: sqlite3.Connection) -> dict[str, str]:
    # MarketPlanJournal persists only a one-way scope. Match it using pseudonyms
    # already present in the broker journal, never by assuming a single account.
    refs = conn.execute(
        "SELECT DISTINCT account_ref FROM journal_events WHERE account_ref LIKE 'ig-account:%'"
    )
    result = {}
    for (opaque,) in refs:
        if not re.fullmatch(r"ig-account:[a-f0-9]{16}", opaque):
            continue
        for env in ("demo", "live"):
            material = json.dumps([f"plans:{env}:{opaque}"]).encode()
            result["market-plans:" + sha256(material).hexdigest()] = env
    return result


def _decimal(value) -> Decimal | None:
    if value is None:
        return None
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Mesure non finie.")
    return number


class _Stats:
    def __init__(self) -> None:
        self.counts = Counter(dict.fromkeys(_COUNTS, 0))
        self.distinct = defaultdict(set)
        self.best = None
        self.best_hits = 0
        self.bounds = {}
        self.cost_codes = Counter()

    def _range(self, name: str, value: Decimal) -> None:
        low, high = self.bounds.get(name, (value, value))
        self.bounds[name] = min(low, value), max(high, value)

    def signal(self, payload: dict, key: tuple, currency: str | None) -> None:
        counts = self.counts
        counts["ready"] += 1
        signal = payload["signal"]
        side = signal["side"]
        if side == "flat":
            counts["flat"] += 1
            return
        if side not in ("buy", "sell"):
            raise ValueError("Sens du signal inconnu.")
        counts[side] += 1
        counts["directional"] += 1
        self.distinct["distinct_signals"].add((*key, signal["signal_id"]))
        scanner = payload.get("scanner") or {}
        recommendation = scanner.get("recommendation")
        if recommendation in ("candidate", "watch", "no_trade"):
            counts[recommendation] += 1
        score = _decimal(scanner.get("ranking_score"))
        if score is None:
            counts["unranked"] += 1
        elif self.best is None or score > self.best:
            self.best = score
            self.best_hits = 1
        elif score == self.best:
            self.best_hits += 1

        comps = {item["name"]: item for item in scanner.get("components", ())}
        counts["component_veto"] += any(item.get("veto") for item in comps.values())
        counts["technical_100"] += _decimal(comps.get("technical", {}).get("score")) == 100
        context = comps.get("context", {})
        counts["missing_context"] += context.get("score") is None
        counts["neutral"] += "NEWS_NEUTRAL" in context.get("reason_codes", ())
        counts["missing_market_risk"] += comps.get("market_risk", {}).get("score") is None
        cost = comps.get("execution_cost", {})
        counts["missing_cost"] += cost.get("score") is None
        self.cost_codes.update(_COST_CODES.intersection(cost.get("reason_codes", ())))
        counts["cost_zero"] += _decimal(cost.get("score")) == 0
        evidence = {}
        for item in cost.get("provenance", ()):
            label, _, value = item.partition(":")
            evidence[label] = value
        counts["commission_unattested"] += evidence.get("round_trip_fee_sides") != "2"
        counts["point_value_unattested"] += "product_point_value" not in evidence
        native = payload.get("product", {}).get("currency")
        if currency and native and native != currency and "conversion_bid_offer" not in evidence:
            counts["fx_unattested"] += 1
        ratio = _decimal(evidence.get("execution_cost_percent"))
        if ratio is not None:
            self._range("cost_percent", ratio)
        # Compare spread alone with the conservative entry used by ScannerComponentService.
        # This is not a replacement commission, conversion rate or candidate score.
        spread = _decimal(evidence.get("product_spread"))
        target = _decimal(signal.get("target"))
        zone = signal.get("entry_zone")
        if spread is not None and target is not None and zone:
            gain = target - Decimal(zone[1]) if side == "buy" else Decimal(zone[0]) - target
            if gain > 0:
                self._range("spread_percent", spread / gain * 100)

    def add(self, kind, payload, account, epic, link, currency):
        key = (account, epic, link)
        if kind == _EVALUATED:
            self.signal(payload, (account, epic), currency)
        elif kind == _SKIPPED:
            self.counts["skipped"] += 1
        elif kind == _PLAN:
            self.counts["plan_revisions"] += 1
            if payload["plan"]["decision"] == "ACTIVE":
                self.counts["active_plan_revisions"] += 1
                plan = payload["plan"]
                self.distinct["distinct_active_plans"].add(
                    (account, epic, plan.get("origin"), plan["plan_id"])
                )
        elif kind == _PROPOSAL:
            self.distinct["proposals"].add(key)
            state = payload["state"]
            if state in ("ready", "waiting", "blocked"):
                self.distinct[f"{state}_proposals"].add(key)
        else:
            outcome = kind.split("_", 2)[2]
            self.counts[f"ig_{outcome}"] += 1
            if outcome == "started":
                self.counts["ig_scanner_started"] += payload.get("origin") in _ORIGINS
                self.counts["ig_open_started"] += payload.get("action") == "open"

    def report(self, currency: str | None) -> dict:
        result = dict(self.counts)
        result["cost_blockers"] = dict(sorted(self.cost_codes.items()))
        result["best_score"] = float(self.best) if self.best is not None else None
        result["evaluations_at_best_score"] = self.best_hits
        result.update({name: len(self.distinct[name]) for name in _DISTINCT})
        for metric in ("cost_percent", "spread_percent"):
            for label, value in zip(("min", "max"), self.bounds.get(metric, (None, None)),
                                    strict=True):
                result[f"{metric}_{label}"] = float(round(value, 2)) if value is not None else None
        result["ig_automatic_started"] = None
        if currency is None:
            result["fx_unattested"] = None
        return result


def diagnose(db: Path, start: datetime, end: datetime, environment: str,
             *, account_currency: str | None = None) -> dict:
    if (
        start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0) or end <= start
        or environment not in ("demo", "live")
        or account_currency is not None and not re.fullmatch("[A-Z]{3}", account_currency)
    ):
        raise ValueError("Périmètre du diagnostic invalide.")
    totals = _Stats()
    markets = defaultdict(_Stats)
    unresolved = 0
    proposal_marker = "TIGD" if environment == "demo" else "TIGL"
    events = (_EVALUATED, _SKIPPED, _PLAN, _PROPOSAL, *(
        f"ig_{environment}_{suffix}" for suffix in ("started", "confirmed", "rejected", "cancelled")
    ))
    with closing(sqlite3.connect(db.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        scopes = _plan_scopes(conn)
        # The writer omits fractional seconds when zero. A lexical comparison
        # of .123456Z with Z is unsafe, so refine the second bounds in Python.
        records = conn.execute(
            "SELECT timestamp_utc, event_type, account_ref, instrument_id, correlation_id, "
            "payload_json FROM journal_events WHERE timestamp_utc >= ? AND timestamp_utc < ? "
            "AND event_type IN (?, ?, ?, ?, ?, ?, ?, ?)",
            (start.strftime("%Y-%m-%dT%H:%M:%S"),
             (end + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"), *events),
        )
        for stamp, kind, account, epic, link, data in records:
            if not start <= parse_utc(stamp) < end:
                continue
            payload = json.loads(data)
            if kind in (_EVALUATED, _SKIPPED) and payload["environment"] != environment:
                continue
            if kind == _PROPOSAL and not link.startswith(proposal_marker):
                continue
            if kind == _PLAN:
                if account not in scopes:
                    unresolved += 1
                    continue
                if scopes[account] != environment:
                    continue
                epic = payload["plan"]["reference_epic"]
            public_epic = epic if _EPIC.fullmatch(epic or "") else "other"
            for stats in (totals, markets[public_epic]):
                stats.add(kind, payload, account, epic, link, account_currency)
    return {
        "start_utc": start.isoformat(), "end_exclusive_utc": end.isoformat(),
        "environment": environment, "assumed_account_currency": account_currency,
        "unattributed_plan_revisions": unresolved,
        "totals": totals.report(account_currency),
        "by_epic": {epic: stat.report(account_currency) for epic, stat in sorted(markets.items())},
        "notes": [
            "Les signaux directionnels comptent les évaluations par stratégie, hors signaux plats.",
            "Un plan consultatif est compté une fois si au moins une révision est ACTIVE.",
            "Les plans sans environnement prouvé sont exclus. Les états peuvent se recouper.",
            "Les preuves de coût et de change concernent les signaux directionnels du journal.",
            "Le pourcentage de spread seul exclut les commissions et la conversion.",
            "Une tentative IG journalisée peut être annulée avant envoi. Les confirmations "
            "sont comptées à leur propre date.",
            "L’origine Scanner ne prouve pas le mode automatique.",
        ],
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, default=(
        Path.home() / ".trading_ig_assistant" / "data" / "trading_ig_assistant.sqlite"
    ))
    cli.add_argument("--start", required=True, type=parse_utc, help="Début UTC inclus, suffixe Z")
    cli.add_argument("--end", required=True, type=parse_utc, help="Fin UTC exclue, suffixe Z")
    cli.add_argument("--environment", required=True, choices=("demo", "live"))
    cli.add_argument("--account-currency", help="Devise commune attestée des comptes, ex. EUR")
    args = cli.parse_args()
    try:
        report = diagnose(args.db, args.start, args.end, args.environment,
                          account_currency=args.account_currency)
        print(json.dumps(report, allow_nan=False, indent=2))
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError,
            ArithmeticError, AttributeError) as error:
        cli.exit(1, f"Diagnostic impossible en lecture seule ({type(error).__name__}).\n")


if __name__ == "__main__":
    main()
