"""Summarize the local Scanner funnel without modifying SQLite or exporting private IDs."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from operator import attrgetter
from pathlib import Path
from zoneinfo import ZoneInfo

from trading_ig_assistant.app.config import (
    default_config_path,
    default_paper_database_path,
    load_config,
)
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.services.manual_demo_execution import (
    DEMO_ASSISTED_SCANNER_ORIGIN,
    SCANNER_WORKSPACE_ORIGIN,
)
from trading_ig_assistant.services.technical_research_journal import technical_research_account_ref

PARIS = ZoneInfo("Europe/Paris")
EVALUATED = ("technical_analysis_evaluated", "technical_analysis_skipped")
RECOMMENDATION_ORDER = {"candidate": 0, "watch": 1, "no_trade": 2}
PROPOSAL_EVENT = "trading_workspace_proposal"
SCANNER_ORIGINS = {SCANNER_WORKSPACE_ORIGIN, DEMO_ASSISTED_SCANNER_ORIGIN}
CORE_COUNTS = (
    "evaluations", "ready", "directional", "episodes", "score_absent", "all_scores_absent",
    "ranking_not_logged",
    "component_veto", "watch", "candidate", "no_trade", "selected", "watch_not_selected",
    "candidate_not_selected", "proposals_linked", "tickets_attested", "attempts_started",
    "confirmations",
)
COUNTER_SECTIONS = ("first_stop", "motifs", "unknown_components", "veto_components")


def parse_instant(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("An explicit time zone is required.")
    return instant.astimezone(UTC)


def utc_text(instant: datetime) -> str:
    return instant.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def reason_code(value: str) -> str:
    code = value.partition(":")[0].upper()
    return code if re.fullmatch(r"[A-Z_]{1,70}", code) else "UNSTRUCTURED_REASON"


@dataclass(frozen=True)
class Evaluation:
    evaluated: datetime
    scope: tuple[str, str]
    market: str
    epic: str
    schema: int | None
    version: str
    strategy: str
    side: str
    signal_id: str
    generated: datetime
    valid_until: datetime
    state: str
    recommendation: str | None
    rank: Decimal | None
    missing: tuple[str, ...]
    veto: tuple[str, ...]
    motives: frozenset[str]

    @property
    def day(self) -> str:
        return self.evaluated.astimezone(PARIS).date().isoformat()

    @property
    def breakdown(self) -> tuple:
        return (self.day, self.scope[0], self.schema, self.version, self.market, self.epic,
                self.strategy, self.side)

    @property
    def directional(self) -> bool:
        return self.side in {"buy", "sell"}


def read_evaluation(row: sqlite3.Row, markets: dict[str, str]) -> Evaluation:
    payload = json.loads(row["payload_json"])
    signal = payload["signal"]
    scanner = payload.get("scanner") or {}
    components = scanner.get("components", ())
    motives = (*signal.get("reason_codes", ()), *scanner.get("reason_codes", ()))
    return Evaluation(
        parse_instant(row["timestamp_utc"]), (payload["environment"], row["account_ref"]),
        markets.get(row["instrument_id"], "unmapped"), row["instrument_id"],
        payload.get("schema_version"), signal["strategy_version"], signal["strategy_id"],
        signal["side"], signal["signal_id"], parse_instant(signal["generated_at_utc"]),
        parse_instant(signal["valid_until_utc"]), signal["data_state"],
        scanner.get("recommendation"),
        Decimal(scanner["ranking_score"]) if scanner.get("ranking_score") is not None else None,
        tuple(c["name"] for c in components if c["score"] is None),
        tuple(c["name"] for c in components if c["veto"]),
        frozenset(reason_code(code) for code in motives),
    )


def first_stop(evaluation: Evaluation) -> str | None:
    if evaluation.state != "ready":
        return "data_not_ready"
    if not evaluation.directional:
        return "flat"
    if evaluation.recommendation is None:
        return "ranking_not_logged"
    if evaluation.missing:
        return f"missing_{evaluation.missing[0]}"
    if evaluation.veto:
        return "component_veto"
    return {
        "no_trade": "below_watch_threshold" if "BELOW_WATCH_THRESHOLD" in evaluation.motives
        else "other_no_trade",
        "watch": "watch_only",
        "candidate": None,
    }.get(evaluation.recommendation, "unknown_recommendation")


def choice_key(evaluation: Evaluation) -> tuple[int, Decimal, bool, str]:
    directional_no_trade = (
        evaluation.recommendation == "no_trade" and evaluation.state == "ready"
        and evaluation.directional
        and evaluation.generated <= evaluation.evaluated < evaluation.valid_until
    )
    return (
        RECOMMENDATION_ORDER[evaluation.recommendation],
        -(evaluation.rank if evaluation.rank is not None else Decimal(-1)),
        not directional_no_trade, evaluation.signal_id,
    )


def episode_starts(evaluations: list[Evaluation], *, by_strategy: bool) -> set[int]:
    """Merge overlapping validity windows in the same scope, session, EPIC and direction."""
    last_end = {}
    starts = set()
    for row in sorted(evaluations, key=attrgetter("generated", "evaluated", "epic", "strategy")):
        if not (row.directional and row.state == "ready"):
            continue
        key = (row.scope, row.day, row.version, row.epic, row.side,
               row.strategy if by_strategy else None)
        if key not in last_end or last_end[key] <= row.generated:
            starts.add(id(row))
        last_end[key] = max(last_end.get(key, row.valid_until), row.valid_until)
    return starts


def tally_evaluations(evaluations: list[Evaluation]) -> tuple[dict, dict, dict]:
    result = Counter(dict.fromkeys(CORE_COUNTS, 0))
    breakdown = defaultdict(Counter)
    batches = defaultdict(list)
    combined_episodes = episode_starts(evaluations, by_strategy=False)
    strategy_episodes = episode_starts(evaluations, by_strategy=True)
    for row in evaluations:
        breakdown[row.breakdown]["evaluations"] += 1
        result["evaluations"] += 1
        for field, measured in (
            ("ready", row.state == "ready"), ("directional", row.directional),
            ("score_absent", row.directional and row.recommendation is not None
             and row.rank is None),
            ("all_scores_absent", row.recommendation is not None and row.rank is None),
            ("ranking_not_logged", row.directional and row.recommendation is None),
            ("component_veto", row.directional and bool(row.veto)),
            ("watch", row.recommendation == "watch"),
            ("candidate", row.recommendation == "candidate"),
            ("no_trade", row.directional and row.recommendation == "no_trade"),
        ):
            breakdown[row.breakdown][field] += measured
            result[field] += measured
        result["episodes"] += id(row) in combined_episodes
        breakdown[row.breakdown]["episodes"] += id(row) in strategy_episodes
        stop = first_stop(row)
        if row.directional:
            counters = (
                ("first_stop", (stop,) if stop is not None else ()), ("motifs", row.motives),
                ("unknown_components", row.missing), ("veto_components", row.veto),
            )
            for section, codes in counters:
                for code in codes:
                    result[(section, code)] += 1
                    breakdown[row.breakdown][(section, code)] += 1
        if row.market != "unmapped" and row.recommendation in RECOMMENDATION_ORDER:
            batches[(row.scope, row.evaluated, row.market)].append(row)
    selection = Counter(dict.fromkeys(("scored_batches", "batches_with_competitors",
                                       "batches_with_competing_epics", "watch_behind_other_epic",
                                       "candidate_behind_other_epic"), 0))
    selection["scored_batches"] = len(batches)
    for choices in batches.values():
        winner = min(choices, key=choice_key)
        selection["batches_with_competitors"] += len(choices) > 1
        selection["batches_with_competing_epics"] += len({choice.epic for choice in choices}) > 1
        result["selected"] += 1
        breakdown[winner.breakdown]["selected"] += 1
        for row in choices:
            if row is not winner and row.recommendation in {"watch", "candidate"}:
                field = f"{row.recommendation}_not_selected"
                result[field] += 1
                breakdown[row.breakdown][field] += 1
                selection[f"{row.recommendation}_behind_other_epic"] += row.epic != winner.epic
    return result, breakdown, selection


def read_broker_funnel(
    events: list[sqlite3.Row], evaluations: list[Evaluation], account_scopes: dict,
    totals: Counter, breakdown: dict,
) -> dict:
    """Link only an exact local account scope, origin, instrument and signal ID."""
    by_signal = {(row.scope, row.epic, row.signal_id): row for row in evaluations}
    starts = {}
    proposals_seen = set()
    ready_seen = set()
    output = Counter(proposals=0, linked_proposals=0, tickets_attested=0, attempts_started=0,
                     confirmations=0, cancelled_before_send=0, rejected=0, attempts_unresolved=0,
                     attempts_confirmed_or_rejected=0)
    operations = Counter()
    for event in events:
        kind = event["event_type"]
        payload = json.loads(event["payload_json"])
        correlation = event["correlation_id"]
        account = event["account_ref"]
        epic = event["instrument_id"]
        timestamp = parse_instant(event["timestamp_utc"])
        if kind == PROPOSAL_EVENT:
            environment = {"TIGL": "live", "TIGD": "demo"}.get(correlation[:4], "unknown")
            scope = account_scopes.get((environment, account))
            row = by_signal.get((scope, epic, payload.get("signal")))
            if row is not None and row.evaluated > timestamp:
                row = None
            key = (environment, account, correlation)
            if key not in proposals_seen:
                proposals_seen.add(key)
                output["proposals"] += 1
                if row is not None:
                    output["linked_proposals"] += 1
                    breakdown[row.breakdown]["proposals_linked"] += 1
                    totals["proposals_linked"] += 1
            if payload.get("state") == "ready" and key not in ready_seen:
                ready_seen.add(key)
                output["tickets_attested"] += 1
                if row is not None:
                    breakdown[row.breakdown]["tickets_attested"] += 1
                    totals["tickets_attested"] += 1
            continue
        _, environment, outcome = kind.split("_", 2)
        key = (environment, account, correlation)
        if outcome == "started":
            scanner = payload.get("origin") in SCANNER_ORIGINS
            scope = account_scopes.get((environment, account))
            row = by_signal.get((scope, epic, payload.get("signal"))) if scanner else None
            if row is not None and not row.evaluated <= timestamp < row.valid_until:
                row = None
            starts[key] = (
                "scanner" if scanner else "origin_unmarked", row, epic,
                payload.get("action") or "unknown", (payload.get("direction") or "unknown").lower(),
            )
        if key not in starts:
            operations[(environment, epic, "unknown", "unknown", "unmatched", outcome)] += 1
            continue
        origin, row, product, action, side = starts[key]
        operations[(environment, product, action, side, origin, outcome)] += 1
        if origin != "scanner":
            continue
        field = {"started": "attempts_started", "confirmed": "confirmations",
                 "cancelled": "cancelled_before_send", "rejected": "rejected"}.get(outcome)
        if field is not None:
            output[field] += 1
        if row is not None and field in {"attempts_started", "confirmations"}:
            breakdown[row.breakdown][field] += 1
            totals[field] += 1
        if outcome == "started" and key not in ready_seen:
            output["tickets_attested"] += 1
            ready_seen.add(key)
            if row is not None:
                breakdown[row.breakdown]["tickets_attested"] += 1
                totals["tickets_attested"] += 1
    output["attempts_confirmed_or_rejected"] = output["confirmations"] + output["rejected"]
    output["attempts_unresolved"] = max(
        0, output["attempts_started"] - output["attempts_confirmed_or_rejected"]
        - output["cancelled_before_send"],
    )
    return {"scanner": dict(output), "by_operation": [
        dict(zip(("environment", "epic", "action", "side", "origin", "outcome", "count"),
                 (*key, count), strict=True)) for key, count in sorted(operations.items())
    ]}


def public_counts(counts: Counter) -> dict:
    return {**{field: counts[field] for field in CORE_COUNTS}, **{
        section: {key[1]: value for key, value in counts.items()
                  if isinstance(key, tuple) and key[0] == section}
        for section in COUNTER_SECTIONS
    }}


def audit(db: Path, config_path: Path, end: datetime, days: int) -> dict:
    markets = {epic: market.value for market, epic in INITIAL_IG_REFERENCE_EPICS}
    scopes = {}
    if config_path.is_file():
        config = load_config(config_path)
        markets.update({binding.product_epic: binding.canonical_underlying_id.value
                        for binding in config.product_market_bindings})
        for environment, profile in config.connection_profiles.items():
            account_id = profile.selected_account_id
            if account_id:
                scopes[(environment.value, opaque_ig_account_ref(account_id))] = (
                    environment.value, technical_research_account_ref(environment, account_id),
                )
    start = end - timedelta(days=days)
    # Keep one read snapshot even while the application continues to append events.
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        limits = (utc_text(start), utc_text(end))
        evaluations = [read_evaluation(row, markets) for row in connection.execute(
            "SELECT * FROM journal_events WHERE event_type IN (?, ?) AND timestamp_utc >= ? "
            "AND timestamp_utc < ? ORDER BY timestamp_utc, sequence", (*EVALUATED, *limits),
        )]
        events = list(connection.execute(
            "SELECT * FROM journal_events WHERE (event_type = ? OR event_type LIKE 'ig_demo_%' "
            "OR event_type LIKE 'ig_live_%') AND timestamp_utc >= ? AND timestamp_utc < ? "
            "ORDER BY timestamp_utc, sequence", (PROPOSAL_EVENT, *limits),
        ))
        stored_technical = connection.execute(
            "SELECT COUNT(*) AS evaluations, COUNT(DISTINCT config_fingerprint) AS profile_count "
            "FROM strategy_evaluations WHERE evaluated_at_utc >= ? AND evaluated_at_utc < ?",
            limits,
        ).fetchone()
        simulation_counts = connection.execute(
            "SELECT (SELECT COUNT(*) FROM trade_proposals WHERE created_at_utc >= ? "
            "AND created_at_utc < ?) "
            "AS proposals, (SELECT COUNT(*) FROM proposal_transitions WHERE occurred_at_utc >= ? "
            "AND occurred_at_utc < ?) AS transitions, (SELECT COUNT(*) FROM proposal_correlations "
            "WHERE occurred_at_utc >= ? AND occurred_at_utc < ?) AS correlations", limits * 3,
        ).fetchone()
        data_availability = dict(connection.execute(
            "SELECT event_type, COUNT(*) FROM journal_events WHERE event_type IN "
            "('technical_analysis_failed', 'technical_analysis_unavailable', "
            "'technical_analysis_recovered') "
            "AND timestamp_utc >= ? AND timestamp_utc < ? GROUP BY event_type", limits,
        ))
    totals, breakdown, selection = tally_evaluations(evaluations)
    broker = read_broker_funnel(events, evaluations, scopes, totals, breakdown)
    dates = defaultdict(list)
    for row in evaluations:
        dates[row.day].append(row)
    first_local_day = start.astimezone(PARIS).date()
    last_local_day = (end - timedelta(microseconds=1)).astimezone(PARIS).date()
    coverage = {(first_local_day + timedelta(days=offset)).isoformat(): None
                for offset in range((last_local_day - first_local_day).days + 1)}
    for day, rows in dates.items():
        coverage[day] = {"evaluations": len(rows), "first_utc": utc_text(rows[0].evaluated),
                         "last_utc": utc_text(rows[-1].evaluated)}
    keys = ("session_paris", "environment", "journal_schema", "strategy_version", "market",
            "epic", "strategy", "side")
    return {
        "requested_utc": {"first": utc_text(start), "end_exclusive": utc_text(end)},
        "coverage_paris": coverage,
        "scopes_resolved_by_local_config": sum(row.scope in scopes.values() for row in evaluations),
        "strategy_table": dict(stored_technical), "availability_events": data_availability,
        "totals": public_counts(totals), "selection_reconstructed": dict(selection),
        "broker": broker, "simulation": dict(simulation_counts),
        "by_session_market_epic_strategy_side": [
            {**dict(zip(keys, row_key, strict=True)), **public_counts(counts)}
            for row_key, counts in sorted(breakdown.items())
        ],
        "unobserved": ["actual_display_selection", "unpersisted_proposals_and_tickets",
                       "request_transmission_without_terminal_evidence", "boot_version_per_session",
                       "contemporaneous_executable_quotes", "historical_gpt_decisions"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=default_paper_database_path())
    parser.add_argument("--config", type=Path, default=default_config_path())
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--end", type=parse_instant, default=datetime.now(UTC))
    parser.add_argument("--summary", action="store_true", help="Omit the detailed breakdown.")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive.")
    try:
        report = audit(args.db, args.config, args.end, args.days)
    except (OSError, sqlite3.Error, KeyError, ValueError, TypeError) as error:
        parser.exit(
            1, f"Unable to interpret the local read-only evidence ({type(error).__name__}).\n",
        )
    if args.summary:
        report.pop("by_session_market_epic_strategy_side")
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
