"""Bounded qualification of local SQLite candles for Strategy Lab replay."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.market_history import (
    MarketDataEvent,
    MarketDataIssueKind,
    MarketDatasetDescriptor,
)
from trading_ig_assistant.domain.replay import ReplayDataset
from trading_ig_assistant.persistence.repositories import (
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.services.market_history_research_service import (
    GapClassifier,
    describe_market_dataset,
    detect_market_data_gaps,
)

MAX_STRATEGY_LAB_CANDLES = 100_000
MAX_STRATEGY_LAB_BATCH_SIZE = 5_000


class DatasetQualificationReason(StrEnum):
    EMPTY_DATASET = "EMPTY_DATASET"
    DATASET_LIMIT_EXCEEDED = "DATASET_LIMIT_EXCEEDED"
    INSUFFICIENT_WARMUP = "INSUFFICIENT_WARMUP"
    DATASET_GAP = "DATASET_GAP"


class StrategyLabDatasetUnavailable(ValueError):
    """Raised when an attested SQLite selection cannot support an experiment."""

    def __init__(self, reason: DatasetQualificationReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class StrategyLabDatasetRequest:
    scope: MarketCandleScope
    starts_at_utc: datetime
    ends_at_utc: datetime
    required_warmup_points: int
    require_continuity: bool = True
    max_candles: int = 50_000
    batch_size: int = 1_000
    synthetic_data: bool = False

    def __post_init__(self) -> None:
        _require_utc(self.starts_at_utc)
        _require_utc(self.ends_at_utc)
        if self.ends_at_utc <= self.starts_at_utc:
            raise ValueError("Strategy Lab dataset end must follow its start.")
        if self.required_warmup_points < 0:
            raise ValueError("Strategy Lab warmup must not be negative.")
        if not 0 < self.max_candles <= MAX_STRATEGY_LAB_CANDLES:
            raise ValueError("Strategy Lab candle budget is outside the supported bounds.")
        if not 0 < self.batch_size <= MAX_STRATEGY_LAB_BATCH_SIZE:
            raise ValueError("Strategy Lab batch size is outside the supported bounds.")


@dataclass(frozen=True)
class QualifiedStrategyLabDataset:
    descriptor: MarketDatasetDescriptor
    replay_dataset: ReplayDataset
    requested_starts_at_utc: datetime
    requested_ends_at_utc: datetime
    required_warmup_points: int
    gap_events: tuple[MarketDataEvent, ...]
    batch_count: int
    synthetic_data: bool
    provenance: tuple[str, ...]


class StrategyLabDatasetService:
    """Select and qualify one reproducible, memory-bounded SQLite dataset."""

    def __init__(
        self,
        repository: MarketCandleRepository,
        *,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._now_provider = now_provider or (lambda: datetime.now(UTC))

    def qualify(
        self,
        request: StrategyLabDatasetRequest,
        *,
        classify_gap: GapClassifier | None = None,
    ) -> QualifiedStrategyLabDataset:
        candles = []
        batch_count = 0
        for batch in self._repository.iter_range(
            request.scope,
            starts_at_utc=request.starts_at_utc,
            ends_at_utc=request.ends_at_utc,
            batch_size=request.batch_size,
            max_candles=request.max_candles + 1,
        ):
            batch_count += 1
            candles.extend(batch)
            if len(candles) > request.max_candles:
                raise StrategyLabDatasetUnavailable(
                    DatasetQualificationReason.DATASET_LIMIT_EXCEEDED,
                    "Strategy Lab dataset exceeds the declared candle budget.",
                )
        if not candles:
            raise StrategyLabDatasetUnavailable(
                DatasetQualificationReason.EMPTY_DATASET,
                "Strategy Lab dataset contains no attested closed candle.",
            )
        if len(candles) < request.required_warmup_points:
            raise StrategyLabDatasetUnavailable(
                DatasetQualificationReason.INSUFFICIENT_WARMUP,
                "Strategy Lab dataset does not satisfy the required warmup.",
            )

        observed_at_utc = self._now_provider()
        _require_utc(observed_at_utc)
        gap_events = detect_market_data_gaps(
            request.scope,
            candles,
            observed_at_utc=observed_at_utc,
            classify_gap=classify_gap,
        )
        degraded_gaps = tuple(
            event
            for event in gap_events
            if event.issue_kind is not MarketDataIssueKind.EXPECTED_CLOSURE
        )
        if request.require_continuity and degraded_gaps:
            raise StrategyLabDatasetUnavailable(
                DatasetQualificationReason.DATASET_GAP,
                "Strategy Lab dataset contains an unattested or degraded gap.",
            )

        descriptor = describe_market_dataset(
            request.scope,
            candles,
            created_at_utc=observed_at_utc,
            selected_starts_at_utc=request.starts_at_utc,
            selected_ends_at_utc=request.ends_at_utc,
        )
        replay_dataset = ReplayDataset(
            dataset_id=descriptor.dataset_id,
            dataset_version=descriptor.dataset_version,
            instrument_id=request.scope.source_epic,
            timeframe=f"{request.scope.resolution_seconds}s",
            source="LOCAL_SQLITE_CANONICAL",
            price_basis=request.scope.price_basis.value,
            resolution_seconds=request.scope.resolution_seconds,
            candles=tuple(
                AnalysisCandle(
                    timestamp_utc=candle.timestamp,
                    open=candle.open,
                    high=candle.high,
                    low=candle.low,
                    close=candle.close,
                    volume=candle.volume,
                    closed=True,
                )
                for candle in candles
            ),
        )
        provenance = (
            "strategy-lab-dataset:v1",
            "storage:local-sqlite",
            f"environment:{request.scope.environment}",
            f"account_ref:{request.scope.account_ref}",
            f"source_epic:{request.scope.source_epic}",
            f"price_basis:{request.scope.price_basis.value}",
            f"resolution_seconds:{request.scope.resolution_seconds}",
            f"selected_start:{request.starts_at_utc.isoformat()}",
            f"selected_end:{request.ends_at_utc.isoformat()}",
            f"synthetic_data:{str(request.synthetic_data).lower()}",
        )
        return QualifiedStrategyLabDataset(
            descriptor=descriptor,
            replay_dataset=replay_dataset,
            requested_starts_at_utc=request.starts_at_utc,
            requested_ends_at_utc=request.ends_at_utc,
            required_warmup_points=request.required_warmup_points,
            gap_events=gap_events,
            batch_count=batch_count,
            synthetic_data=request.synthetic_data,
            provenance=provenance,
        )


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Strategy Lab dataset timestamps must use UTC.")
