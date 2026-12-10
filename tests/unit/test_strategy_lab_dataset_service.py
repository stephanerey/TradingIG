from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.market_data import Candle, CandleSource, ChartPriceBasis
from trading_ig_assistant.domain.market_history import MarketDataIssueKind
from trading_ig_assistant.persistence.repositories import (
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.strategy_lab_dataset_service import (
    DatasetQualificationReason,
    StrategyLabDatasetRequest,
    StrategyLabDatasetService,
    StrategyLabDatasetUnavailable,
)

BASE = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)


def _scope(*, account_ref: str = "ig-account:opaque") -> MarketCandleScope:
    return MarketCandleScope(
        environment="demo",
        account_ref=account_ref,
        source_epic="IX.D.SYNTHETIC.IFD.IP",
        price_basis=ChartPriceBasis.MID,
        resolution_seconds=60,
    )


def _candle(minute: int, close: str | None = None) -> Candle:
    value = Decimal(close or str(100 + minute))
    return Candle(
        timestamp=BASE + timedelta(minutes=minute),
        open=value,
        high=value + Decimal("1"),
        low=value - Decimal("1"),
        close=value,
        volume=Decimal("10"),
    )


def _repository(tmp_path) -> MarketCandleRepository:
    store = SQLiteStore(tmp_path / "strategy-lab.sqlite")
    store.initialize()
    return MarketCandleRepository(store)


def _request(**overrides) -> StrategyLabDatasetRequest:
    values = {
        "scope": _scope(),
        "starts_at_utc": BASE,
        "ends_at_utc": BASE + timedelta(minutes=6),
        "required_warmup_points": 3,
        "max_candles": 10,
        "batch_size": 2,
        "synthetic_data": True,
    }
    values.update(overrides)
    return StrategyLabDatasetRequest(**values)


def test_qualified_sqlite_dataset_is_paged_canonical_and_deterministic(tmp_path) -> None:
    repository = _repository(tmp_path)
    for minute in range(7):
        repository.append_closed(_scope(), _candle(minute))
    repository.append_closed(_scope(), _candle(2, "202"))
    repository.append_closed(_scope(account_ref="ig-account:other"), _candle(1, "999"))
    service = StrategyLabDatasetService(
        repository,
        now_provider=lambda: BASE + timedelta(hours=1),
    )

    first = service.qualify(_request())
    second = service.qualify(_request())

    assert first.batch_count == 3
    assert len(first.replay_dataset.candles) == 6
    assert first.replay_dataset.candles[2].close == Decimal("202")
    assert first.replay_dataset.candles[-1].timestamp_utc == BASE + timedelta(minutes=5)
    assert first.descriptor.sha256 == second.descriptor.sha256
    assert first.descriptor.dataset_version == second.descriptor.dataset_version
    assert first.synthetic_data is True
    assert "synthetic_data:true" in first.provenance


def test_selection_boundaries_participate_in_dataset_identity(tmp_path) -> None:
    repository = _repository(tmp_path)
    for minute in range(2):
        repository.append_closed(_scope(), _candle(minute))
    service = StrategyLabDatasetService(repository, now_provider=lambda: BASE)

    exact = service.qualify(
        _request(
            ends_at_utc=BASE + timedelta(minutes=2),
            required_warmup_points=0,
        )
    )
    wider = service.qualify(
        _request(
            starts_at_utc=BASE - timedelta(minutes=1),
            ends_at_utc=BASE + timedelta(minutes=2),
            required_warmup_points=0,
        )
    )

    assert exact.replay_dataset.candles == wider.replay_dataset.candles
    assert exact.descriptor.dataset_version != wider.descriptor.dataset_version


def test_continuity_gate_rejects_unknown_gap_but_accepts_attested_closure(tmp_path) -> None:
    repository = _repository(tmp_path)
    repository.append_closed(_scope(), _candle(0))
    repository.append_closed(_scope(), _candle(2))
    service = StrategyLabDatasetService(repository, now_provider=lambda: BASE + timedelta(hours=1))
    request = _request(
        ends_at_utc=BASE + timedelta(minutes=3),
        required_warmup_points=0,
    )

    with pytest.raises(StrategyLabDatasetUnavailable) as failure:
        service.qualify(request)
    assert failure.value.reason is DatasetQualificationReason.DATASET_GAP

    degraded = service.qualify(
        StrategyLabDatasetRequest(
            **{
                **request.__dict__,
                "require_continuity": False,
            }
        )
    )
    assert degraded.gap_events[0].issue_kind is MarketDataIssueKind.UNKNOWN_GAP

    def attest_closure(_, __):
        return MarketDataIssueKind.EXPECTED_CLOSURE, "ATTESTED_EXCHANGE_CLOSURE"

    qualified = service.qualify(request, classify_gap=attest_closure)
    assert qualified.gap_events[0].issue_kind is MarketDataIssueKind.EXPECTED_CLOSURE


@pytest.mark.parametrize(
    ("candle_count", "request_overrides", "reason"),
    (
        (0, {"required_warmup_points": 0}, DatasetQualificationReason.EMPTY_DATASET),
        (3, {"max_candles": 2}, DatasetQualificationReason.DATASET_LIMIT_EXCEEDED),
        (2, {"required_warmup_points": 3}, DatasetQualificationReason.INSUFFICIENT_WARMUP),
    ),
)
def test_dataset_qualification_refuses_empty_oversized_or_cold_selection(
    tmp_path,
    candle_count,
    request_overrides,
    reason,
) -> None:
    repository = _repository(tmp_path)
    for minute in range(candle_count):
        repository.append_closed(_scope(), _candle(minute))
    service = StrategyLabDatasetService(repository, now_provider=lambda: BASE)

    with pytest.raises(StrategyLabDatasetUnavailable) as failure:
        service.qualify(_request(**request_overrides))

    assert failure.value.reason is reason


def test_dataset_request_rejects_non_utc_or_unbounded_values() -> None:
    with pytest.raises(ValueError, match="UTC"):
        _request(starts_at_utc=BASE.replace(tzinfo=None))
    with pytest.raises(ValueError, match="end"):
        _request(ends_at_utc=BASE)
    with pytest.raises(ValueError, match="warmup"):
        _request(required_warmup_points=-1)
    with pytest.raises(ValueError, match="budget"):
        _request(max_candles=0)
    with pytest.raises(ValueError, match="batch size"):
        _request(batch_size=0)


def test_point_in_time_stream_uses_first_values_and_receipts_after_later_correction(
    tmp_path,
) -> None:
    repository = _repository(tmp_path)
    attempts = tuple(
        BASE + timedelta(minutes=minute + 1, milliseconds=60 + minute)
        for minute in range(3)
    )
    for minute, received in enumerate(attempts):
        repository.append_closed(_scope(), _candle(minute), ingested_at_utc=received)
    repository.append_closed(
        _scope(), _candle(1, "300"), ingested_at_utc=BASE + timedelta(hours=5)
    )
    repository.append_closed(
        _scope(account_ref="ig-account:another"),
        _candle(1, "800"),
        ingested_at_utc=attempts[1],
    )
    service = StrategyLabDatasetService(
        repository, now_provider=lambda: BASE + timedelta(hours=6)
    )
    end = BASE + timedelta(minutes=3)

    qualified = service.qualify(_request(point_in_time_stream=True, ends_at_utc=end))
    canonical = service.qualify(_request(ends_at_utc=end))

    assert qualified.batch_count == 2
    assert qualified.replay_dataset.available_at_utc == attempts
    assert qualified.replay_dataset.available_at_utc[-1] > end
    assert qualified.replay_dataset.candles[1].close == Decimal("101")
    assert qualified.replay_dataset.source == "LOCAL_SQLITE_FIRST_STREAM_RECEIPT"
    assert "receipt_policy:first_closed_stream" in qualified.provenance
    assert canonical.replay_dataset.candles[1].close == Decimal("300")
    assert canonical.replay_dataset.available_at_utc == ()


@pytest.mark.parametrize(
    ("first_receipt", "second_receipt"),
    (
        (timedelta(seconds=59), timedelta(minutes=2)),
        (timedelta(minutes=3), timedelta(minutes=3)),
        (timedelta(minutes=4), timedelta(minutes=3)),
        (timedelta(minutes=1), timedelta(hours=4)),
    ),
)
def test_point_in_time_stream_rejects_early_unordered_or_future_receipts(
    tmp_path, first_receipt, second_receipt
) -> None:
    repository = _repository(tmp_path)
    repository.append_closed(_scope(), _candle(0), ingested_at_utc=BASE + first_receipt)
    repository.append_closed(_scope(), _candle(1), ingested_at_utc=BASE + second_receipt)
    service = StrategyLabDatasetService(
        repository, now_provider=lambda: BASE + timedelta(hours=2)
    )

    with pytest.raises(StrategyLabDatasetUnavailable) as failure:
        service.qualify(
            _request(
                point_in_time_stream=True,
                ends_at_utc=BASE + timedelta(minutes=2),
                required_warmup_points=0,
            )
        )
    assert failure.value.reason is DatasetQualificationReason.INVALID_RECEIPT


@pytest.mark.parametrize("unsupported_minute", (0, 1, 2))
def test_point_in_time_stream_refuses_missing_edges_and_nonoriginal_interior(
    tmp_path, unsupported_minute
) -> None:
    repository = _repository(tmp_path)
    for minute in range(3):
        receipt = BASE + timedelta(minutes=minute + 1, milliseconds=50)
        if minute == unsupported_minute:
            repository.append_closed(
                _scope(), _candle(minute), source=CandleSource.REST, ingested_at_utc=receipt
            )
            repository.append_closed(
                _scope(), _candle(minute, "110"), ingested_at_utc=receipt
            )
        else:
            repository.append_closed(_scope(), _candle(minute), ingested_at_utc=receipt)
    service = StrategyLabDatasetService(
        repository, now_provider=lambda: BASE + timedelta(hours=2)
    )

    with pytest.raises(StrategyLabDatasetUnavailable) as failure:
        service.qualify(
            _request(
                point_in_time_stream=True,
                ends_at_utc=BASE + timedelta(minutes=3),
                required_warmup_points=0,
                require_continuity=False,
            )
        )
    assert failure.value.reason is DatasetQualificationReason.DATASET_GAP
    assert failure.value.first_gap_utc == (
        BASE + timedelta(minutes=unsupported_minute),
        BASE + timedelta(minutes=unsupported_minute + 1),
    )
