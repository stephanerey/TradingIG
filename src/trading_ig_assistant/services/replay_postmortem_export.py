"""Explicit, spreadsheet-safe CSV export for a bounded replay post-mortem."""

from __future__ import annotations

import csv
import re
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from trading_ig_assistant.services.replay_postmortem_service import ReplayPostmortem


def export_replay_postmortem(
    destination: Path, report: ReplayPostmortem, *, synthetic: bool
) -> None:
    columns = (
        "dataset_sha256",
        "market",
        "timeframe",
        "price_basis",
        "strategy",
        "rules",
        "synthetic",
        "partition",
        "signal_ref",
        "candle_closed_at_utc",
        "decision_at_utc",
        "signal_side",
        "data_state",
        "signal_reasons",
        "calendar_covered",
        "calendar_timing",
        "news_bias",
        "news_score",
        "variant",
        "status",
        "direction",
        "reasons",
        "attempted_open_at_utc",
        "open_exposure_count",
        "open_risk_amount",
        "opening_cap",
        "open_calendar_timing",
        "open_news_bias",
        "opened_at_utc",
        "closed_at_utc",
        "entry_price",
        "exit_price",
        "opening_fee",
        "closing_fee",
        "net_pnl",
        "entry_delay_seconds",
        "exit_reason",
        "uncertainty",
        "currency",
    )
    common = (
        report.dataset_sha256,
        report.market.value,
        report.timeframe,
        report.price_basis,
        report.strategy_id,
        report.rules_version,
        int(synthetic),
        "test" if report.test_partition is not None else "full",
    )
    with destination.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(columns)
        for row in report.rows:
            signal = (
                sha256(f"{report.dataset_sha256}:{row.signal_id}".encode()).hexdigest(),
                row.candle_closed_at_utc.isoformat(),
                row.decision_at_utc.isoformat(),
                row.signal_side.value,
                row.data_state.value,
                "|".join(row.signal_reason_codes),
                int(row.context.calendar_covered),
                row.context.timing,
                row.context.bias.value,
                row.context.score,
            )
            for outcome in row.outcomes:
                opening = outcome.opening_context
                outcome_values = (
                    outcome.variant.value,
                    outcome.status.value,
                    outcome.direction.value,
                    "|".join(outcome.reason_codes),
                    _iso_utc(outcome.attempted_open_at_utc),
                    outcome.open_exposure_count,
                    outcome.open_risk_amount,
                    outcome.opening_cap,
                    opening.timing if opening is not None else None,
                    opening.bias.value if opening is not None else None,
                )
                trade = outcome.trade
                result = (
                    (
                        trade.opened_at_utc.isoformat(),
                        trade.closed_at_utc.isoformat(),
                        trade.entry_price,
                        trade.exit_price,
                        trade.opening_fee,
                        trade.closing_fee,
                        trade.net_pnl,
                        replay_delay_seconds(trade.entry_delay),
                        trade.exit_reason.value,
                        "|".join(trade.uncertainty_codes),
                    )
                    if trade is not None
                    else (None,) * 10
                )
                writer.writerow(
                    _safe_csv_cell(value)
                    for value in (*common, *signal, *outcome_values, *result, report.currency)
                )


def _safe_csv_cell(value: str | int | Decimal | None) -> str | int | Decimal | None:
    if isinstance(value, str) and re.match(r"[\s\x00-\x1f\ufeff]*[=+@-]", value):
        return "'" + value
    return value


def _iso_utc(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def replay_delay_seconds(value: timedelta) -> Decimal:
    return Decimal(value // timedelta(microseconds=1)) / 1_000_000
