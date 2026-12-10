"""Read-only GUI contracts for R10 data quality and research observability."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from trading_ig_assistant.persistence.repositories import MarketCandleScope


class DataQualityStatus(StrEnum):
    READY = "ready"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class MarketSeriesHealthVM:
    instrument_id: str
    source_epic: str
    timeframe: str
    candle_count: int
    first_candle_at_utc: datetime | None
    last_candle_at_utc: datetime | None
    freshness_seconds: int | None
    gap_count: int
    status: DataQualityStatus
    reason_codes: tuple[str, ...]
    dataset_version: str | None = None
    scope: MarketCandleScope | None = None

    def __post_init__(self) -> None:
        if not self.instrument_id.strip() or not self.source_epic.strip():
            raise ValueError("market series identity is required")
        if not self.timeframe.strip() or self.candle_count < 0 or self.gap_count < 0:
            raise ValueError("market series health values are invalid")
        if self.freshness_seconds is not None and self.freshness_seconds < 0:
            raise ValueError("market series freshness cannot be negative")
        _require_optional_utc(self.first_candle_at_utc)
        _require_optional_utc(self.last_candle_at_utc)


@dataclass(frozen=True)
class ResearchExperimentVM:
    experiment_id: str
    strategy_id: str
    dataset_version: str
    replay_mode: str
    partition_label: str
    candidate_status: str
    trade_count: int
    expectancy_r: Decimal
    profit_factor: Decimal | None
    max_drawdown: Decimal
    uncertainty_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        required = (
            self.experiment_id,
            self.strategy_id,
            self.dataset_version,
            self.replay_mode,
            self.partition_label,
            self.candidate_status,
        )
        if any(not value.strip() for value in required) or self.trade_count < 0:
            raise ValueError("research experiment projection is invalid")


def _require_optional_utc(value: datetime | None) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value)):
        raise ValueError("research diagnostics timestamps must use UTC")
