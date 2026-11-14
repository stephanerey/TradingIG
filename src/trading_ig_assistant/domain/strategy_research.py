"""Immutable strategy-evaluation evidence used by research and replay."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum


class StrategyEvaluationStatus(StrEnum):
    READY = "ready"
    NOT_READY = "not_ready"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class StrategyEvaluationRecord:
    evaluation_id: str
    evaluated_at_utc: datetime
    environment: str
    account_ref: str
    source_epic: str
    resolution_seconds: int
    strategy_id: str
    strategy_version: str
    config_fingerprint: str
    status: StrategyEvaluationStatus
    signal_id: str | None
    side: str | None
    data_state: str
    valid_until_utc: datetime | None
    reason_codes: tuple[str, ...]
    indicator_fingerprint: str
    provenance: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_utc(self.evaluated_at_utc)
        if self.valid_until_utc is not None:
            _require_utc(self.valid_until_utc)
        if self.environment not in {"demo", "live"}:
            raise ValueError("Strategy evaluation requires an explicit environment.")
        required = (
            self.evaluation_id,
            self.account_ref,
            self.source_epic,
            self.strategy_id,
            self.strategy_version,
            self.config_fingerprint,
            self.data_state,
            self.indicator_fingerprint,
        )
        if not all(value.strip() for value in required):
            raise ValueError("Strategy evaluation identity is incomplete.")
        if self.resolution_seconds <= 0 or not self.provenance:
            raise ValueError("Strategy evaluation requires timeframe and provenance.")


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Strategy-evaluation timestamps must use UTC.")
