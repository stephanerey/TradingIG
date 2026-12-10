"""Bounded qualification of local SQLite candles for Strategy Lab replay."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import InvalidOperation
from enum import StrEnum

from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_history import (
    MarketDataEvent,
    MarketDataIssueKind,
    MarketDatasetDescriptor,
)
from trading_ig_assistant.domain.replay import ReplayDataset
from trading_ig_assistant.persistence.repositories import (
    MarketCandleRepository,
    MarketCandleScope,
    StreamCandleReceipt,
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
    INVALID_RECEIPT = "INVALID_RECEIPT"


class StrategyLabDatasetUnavailable(ValueError):
    """Raised when an attested SQLite selection cannot support an experiment."""

    def __init__(
        self,
        reason: DatasetQualificationReason,
        message: str,
        *,
        first_gap_utc: tuple[datetime, datetime] | None = None,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.first_gap_utc = first_gap_utc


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
    point_in_time_stream: bool = False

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
        checkpoint: Callable[[], None] | None = None,
    ) -> QualifiedStrategyLabDataset:
        candles, receipts, batch_count = self._read_selection(request, checkpoint)
        if not candles:
            raise StrategyLabDatasetUnavailable(
                DatasetQualificationReason.EMPTY_DATASET,
                "Strategy Lab dataset contains no attested closed candle.",
            )
        observed_at_utc = self._now_provider()
        _require_utc(observed_at_utc)
        if request.point_in_time_stream:
            _require_continuous_receipts(request, candles, receipts, observed_at_utc)
        if len(candles) < request.required_warmup_points:
            raise StrategyLabDatasetUnavailable(
                DatasetQualificationReason.INSUFFICIENT_WARMUP,
                "Strategy Lab dataset does not satisfy the required warmup.",
            )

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
            source=(
                "LOCAL_SQLITE_FIRST_STREAM_RECEIPT"
                if request.point_in_time_stream
                else "LOCAL_SQLITE_CANONICAL"
            ),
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
            available_at_utc=tuple(receipts),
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
            *(("receipt_policy:first_closed_stream",) if request.point_in_time_stream else ()),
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

    def _read_selection(
        self, request: StrategyLabDatasetRequest, checkpoint: Callable[[], None] | None
    ) -> tuple[list[Candle], list[datetime], int]:
        read_batches = (
            self._repository.iter_first_stream_receipts
            if request.point_in_time_stream
            else self._repository.iter_range
        )
        candles: list[Candle] = []
        receipts: list[datetime] = []
        batch_count = 0
        try:
            for batch in read_batches(
                request.scope,
                starts_at_utc=request.starts_at_utc,
                ends_at_utc=request.ends_at_utc,
                batch_size=request.batch_size,
                max_candles=request.max_candles + 1,
            ):
                if checkpoint is not None:
                    checkpoint()
                batch_count += 1
                for item in batch:
                    if isinstance(item, StreamCandleReceipt):
                        candles.append(item.candle)
                        receipts.append(item.received_at_utc)
                    else:
                        candles.append(item)
                if len(candles) > request.max_candles:
                    raise StrategyLabDatasetUnavailable(
                        DatasetQualificationReason.DATASET_LIMIT_EXCEEDED,
                        "Strategy Lab dataset exceeds the declared candle budget.",
                    )
        except StrategyLabDatasetUnavailable:
            raise
        except (ValueError, InvalidOperation) as error:
            if not request.point_in_time_stream:
                raise
            raise StrategyLabDatasetUnavailable(
                DatasetQualificationReason.INVALID_RECEIPT,
                "Strategy Lab encountered a malformed first stream candle or receipt.",
            ) from error
        return candles, receipts, batch_count


def _require_continuous_receipts(
    request: StrategyLabDatasetRequest,
    candles: list[Candle],
    receipts: list[datetime],
    as_of_utc: datetime,
) -> None:
    step = timedelta(seconds=request.scope.resolution_seconds)
    expected_at = request.starts_at_utc
    for candle in candles:
        if candle.timestamp != expected_at:
            _raise_receipt_gap(expected_at, candle.timestamp)
        expected_at += step
    if expected_at != request.ends_at_utc:
        _raise_receipt_gap(expected_at, request.ends_at_utc)

    previous_receipt = None
    for candle, receipt in zip(candles, receipts, strict=True):
        if (
            receipt.tzinfo is None
            or receipt.utcoffset() != UTC.utcoffset(receipt)
            or not candle.timestamp + step <= receipt <= as_of_utc
            or (previous_receipt is not None and receipt <= previous_receipt)
        ):
            raise StrategyLabDatasetUnavailable(
                DatasetQualificationReason.INVALID_RECEIPT,
                "Original stream candle receipts must follow closes in strict UTC order.",
            )
        previous_receipt = receipt


def _raise_receipt_gap(expected_at: datetime, actual_at: datetime) -> None:
    if expected_at < actual_at:
        raise StrategyLabDatasetUnavailable(
            DatasetQualificationReason.DATASET_GAP,
            "The requested interval is not fully covered by original closed stream candles.",
            first_gap_utc=(expected_at, actual_at),
        )
    raise StrategyLabDatasetUnavailable(
        DatasetQualificationReason.DATASET_GAP,
        "The original closed stream candles do not align with the requested interval.",
    )


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Strategy Lab dataset timestamps must use UTC.")
