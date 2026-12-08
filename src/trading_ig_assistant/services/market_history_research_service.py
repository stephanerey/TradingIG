"""Gap classification, dataset versioning and explicit research exports."""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_history import (
    MarketDataEvent,
    MarketDataIssueKind,
    MarketDatasetDescriptor,
)
from trading_ig_assistant.persistence.repositories import MarketCandleScope

GapClassifier = Callable[[datetime, datetime], tuple[MarketDataIssueKind, str]]


class DatasetExportUnavailable(RuntimeError):
    """Raised when an explicitly requested optional export backend is unavailable."""


def detect_market_data_gaps(
    scope: MarketCandleScope,
    candles: Sequence[Candle],
    *,
    observed_at_utc: datetime,
    classify_gap: GapClassifier | None = None,
) -> tuple[MarketDataEvent, ...]:
    """Return attested gaps; without a calendar they remain UNKNOWN, never invented."""

    _require_utc(observed_at_utc)
    ordered = sorted(candles, key=lambda candle: candle.timestamp)
    expected = timedelta(seconds=scope.resolution_seconds)
    classifier = classify_gap or _unknown_gap
    events: list[MarketDataEvent] = []
    for previous, current in zip(ordered, ordered[1:], strict=False):
        _require_utc(previous.timestamp)
        _require_utc(current.timestamp)
        first_missing = previous.timestamp + expected
        if current.timestamp <= first_missing:
            continue
        last_missing = current.timestamp - expected
        issue_kind, reason_code = classifier(first_missing, last_missing)
        identity = "|".join(
            (
                scope.environment,
                scope.account_ref,
                scope.source_epic,
                scope.price_basis.value,
                str(scope.resolution_seconds),
                first_missing.isoformat(),
                last_missing.isoformat(),
                issue_kind.value,
            )
        )
        events.append(
            MarketDataEvent(
                event_id=f"market-gap:{sha256(identity.encode()).hexdigest()}",
                observed_at_utc=observed_at_utc,
                environment=scope.environment,
                account_ref=scope.account_ref,
                source_epic=scope.source_epic,
                price_basis=scope.price_basis,
                resolution_seconds=scope.resolution_seconds,
                issue_kind=issue_kind,
                starts_at_utc=first_missing,
                ends_at_utc=last_missing,
                reason_code=reason_code,
                provenance=("local-candle-continuity-audit:v1",),
            )
        )
    return tuple(events)


def describe_market_dataset(
    scope: MarketCandleScope,
    candles: Sequence[Candle],
    *,
    created_at_utc: datetime,
    selected_starts_at_utc: datetime | None = None,
    selected_ends_at_utc: datetime | None = None,
) -> MarketDatasetDescriptor:
    if not candles:
        raise ValueError("Cannot describe an empty market dataset.")
    _require_utc(created_at_utc)
    if (selected_starts_at_utc is None) != (selected_ends_at_utc is None):
        raise ValueError("Dataset selection boundaries must be provided together.")
    if selected_starts_at_utc is not None and selected_ends_at_utc is not None:
        _require_utc(selected_starts_at_utc)
        _require_utc(selected_ends_at_utc)
        if selected_ends_at_utc <= selected_starts_at_utc:
            raise ValueError("Dataset selection end must follow its start.")
    ordered = tuple(sorted(candles, key=lambda candle: candle.timestamp))
    canonical = {
        "scope": {
            "environment": scope.environment,
            "account_ref": scope.account_ref,
            "source_epic": scope.source_epic,
            "price_basis": scope.price_basis.value,
            "resolution_seconds": scope.resolution_seconds,
        },
        "candles": [_canonical_candle(candle) for candle in ordered],
    }
    if selected_starts_at_utc is not None and selected_ends_at_utc is not None:
        canonical["selection"] = {
            "starts_at_utc": _utc_text(selected_starts_at_utc),
            "ends_at_utc": _utc_text(selected_ends_at_utc),
        }
    digest = sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    dataset_id = f"{scope.environment}:{scope.source_epic}:{scope.price_basis.value}"
    return MarketDatasetDescriptor(
        dataset_id=dataset_id,
        dataset_version=f"sha256:{digest[:16]}",
        sha256=digest,
        environment=scope.environment,
        account_ref=scope.account_ref,
        source_epic=scope.source_epic,
        price_basis=scope.price_basis,
        resolution_seconds=scope.resolution_seconds,
        starts_at_utc=ordered[0].timestamp,
        ends_at_utc=ordered[-1].timestamp,
        candle_count=len(ordered),
        created_at_utc=created_at_utc,
    )


def export_dataset_csv(
    destination: Path,
    descriptor: MarketDatasetDescriptor,
    candles: Sequence[Candle],
) -> Path:
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("Research dataset export refuses to overwrite an existing file.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=(
                "dataset_id",
                "dataset_version",
                "timestamp_utc",
                "open",
                "high",
                "low",
                "close",
                "volume",
            ),
        )
        writer.writeheader()
        for candle in sorted(candles, key=lambda item: item.timestamp):
            writer.writerow(
                {
                    "dataset_id": descriptor.dataset_id,
                    "dataset_version": descriptor.dataset_version,
                    **_canonical_candle(candle),
                }
            )
    return destination


def export_dataset_parquet(
    destination: Path,
    descriptor: MarketDatasetDescriptor,
    candles: Sequence[Candle],
) -> Path:
    """Export Parquet when the optional pyarrow research backend is installed."""

    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:  # pragma: no cover - depends on optional local backend
        raise DatasetExportUnavailable(
            "Parquet export requires the optional 'pyarrow' research dependency."
        ) from exc
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("Research dataset export refuses to overwrite an existing file.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = [
        {
            "dataset_id": descriptor.dataset_id,
            "dataset_version": descriptor.dataset_version,
            **_canonical_candle(candle),
        }
        for candle in sorted(candles, key=lambda item: item.timestamp)
    ]
    pq.write_table(pa.Table.from_pylist(rows), destination)
    return destination


def descriptor_metadata(descriptor: MarketDatasetDescriptor) -> dict[str, Any]:
    data = asdict(descriptor)
    data["price_basis"] = descriptor.price_basis.value
    for name in ("starts_at_utc", "ends_at_utc", "created_at_utc"):
        data[name] = _utc_text(data[name])
    return data


def _canonical_candle(candle: Candle) -> dict[str, str | None]:
    _require_utc(candle.timestamp)
    return {
        "timestamp_utc": _utc_text(candle.timestamp),
        "open": str(candle.open),
        "high": str(candle.high),
        "low": str(candle.low),
        "close": str(candle.close),
        "volume": str(candle.volume) if candle.volume is not None else None,
    }


def _unknown_gap(_: datetime, __: datetime) -> tuple[MarketDataIssueKind, str]:
    return MarketDataIssueKind.UNKNOWN_GAP, "NO_ATTESTED_SESSION_CALENDAR"


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Research dataset timestamps must use UTC.")


def _utc_text(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")
