"""Durable, append-only contracts for quantitative research experiments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from trading_ig_assistant.domain.replay import ReplayMode


class ResearchCandidateStatus(StrEnum):
    HYPOTHESIS = "hypothesis"
    CANDIDATE = "candidate"
    OOS_VALIDATED = "oos_validated"
    REJECTED = "rejected"


@dataclass(frozen=True)
class ResearchExperimentRecord:
    experiment_id: str
    created_at_utc: datetime
    dataset_id: str
    dataset_version: str
    dataset_sha256: str
    strategy_id: str
    strategy_version: str
    code_revision: str
    replay_mode: ReplayMode
    parameters_json: str
    execution_assumptions_json: str
    provenance: tuple[str, ...]

    def __post_init__(self) -> None:
        required = (
            self.experiment_id,
            self.dataset_id,
            self.dataset_version,
            self.strategy_id,
            self.strategy_version,
            self.code_revision,
            self.parameters_json,
            self.execution_assumptions_json,
        )
        if any(not value.strip() for value in required):
            raise ValueError("research experiment identity and provenance are required")
        _require_utc(self.created_at_utc, "research experiment creation")
        if len(self.dataset_sha256) != 64:
            raise ValueError("research experiment dataset digest must be SHA-256")


@dataclass(frozen=True)
class ResearchResultRecord:
    result_id: str
    experiment_id: str
    recorded_at_utc: datetime
    partition_label: str
    candidate_status: ResearchCandidateStatus
    trade_count: int
    net_pnl: Decimal
    expectancy_r: Decimal
    profit_factor: Decimal | None
    max_drawdown: Decimal
    average_mfe: Decimal | None
    average_mae: Decimal | None
    uncertainty_codes: tuple[str, ...]
    metrics_json: str

    def __post_init__(self) -> None:
        if not self.result_id.strip() or not self.experiment_id.strip():
            raise ValueError("research result identity is required")
        if not self.partition_label.strip() or not self.metrics_json.strip():
            raise ValueError("research result partition and metrics are required")
        _require_utc(self.recorded_at_utc, "research result recording")
        if self.trade_count < 0:
            raise ValueError("research result trade count must not be negative")
        if self.profit_factor is not None and self.profit_factor < 0:
            raise ValueError("research result profit factor must not be negative")
        if len(set(self.uncertainty_codes)) != len(self.uncertainty_codes):
            raise ValueError("research uncertainty codes must be unique")


def _require_utc(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError(f"{label} timestamp must use UTC")
