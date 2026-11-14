"""Attested local market-history and dataset metadata."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from trading_ig_assistant.domain.market_data import ChartPriceBasis


class MarketDataIssueKind(StrEnum):
    MISSING_CANDLE = "missing_candle"
    EXPECTED_CLOSURE = "expected_closure"
    PROVIDER_INTERRUPTION = "provider_interruption"
    RIGHTS_UNAVAILABLE = "rights_unavailable"
    UNKNOWN_GAP = "unknown_gap"


class ProviderHealthState(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class MarketDataEvent:
    """Immutable explanation of a gap or provider-state observation."""

    event_id: str
    observed_at_utc: datetime
    environment: str
    account_ref: str
    source_epic: str
    price_basis: ChartPriceBasis
    resolution_seconds: int
    issue_kind: MarketDataIssueKind
    starts_at_utc: datetime
    ends_at_utc: datetime
    reason_code: str
    provenance: tuple[str, ...]
    provider_state: ProviderHealthState | None = None

    def __post_init__(self) -> None:
        for value in (self.observed_at_utc, self.starts_at_utc, self.ends_at_utc):
            _require_utc(value)
        if self.environment not in {"demo", "live"}:
            raise ValueError("Market-data events require an explicit environment.")
        if not all((self.event_id.strip(), self.account_ref.strip(), self.source_epic.strip())):
            raise ValueError("Market-data events require stable identities.")
        if self.resolution_seconds <= 0 or self.ends_at_utc < self.starts_at_utc:
            raise ValueError("Market-data event interval is invalid.")
        if not self.reason_code.strip() or not self.provenance:
            raise ValueError("Market-data events require a reason and provenance.")


@dataclass(frozen=True)
class MarketDatasetDescriptor:
    dataset_id: str
    dataset_version: str
    sha256: str
    environment: str
    account_ref: str
    source_epic: str
    price_basis: ChartPriceBasis
    resolution_seconds: int
    starts_at_utc: datetime
    ends_at_utc: datetime
    candle_count: int
    created_at_utc: datetime

    def __post_init__(self) -> None:
        for value in (self.starts_at_utc, self.ends_at_utc, self.created_at_utc):
            _require_utc(value)
        if len(self.sha256) != 64:
            raise ValueError("Dataset descriptor requires a SHA-256 fingerprint.")
        if self.candle_count <= 0 or self.resolution_seconds <= 0:
            raise ValueError("Dataset descriptor requires non-empty candle data.")


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Market-history timestamps must use UTC.")
