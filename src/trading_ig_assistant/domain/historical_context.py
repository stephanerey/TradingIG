"""Point-in-time market context references safe for historical replay."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk


@dataclass(frozen=True)
class HistoricalMarketContextRecord:
    snapshot_id: str
    instrument_id: str
    effective_at_utc: datetime
    valid_until_utc: datetime
    model_id: str
    prompt_version: str
    directional_bias: DirectionalBias
    event_risk: EventRisk
    confidence: Decimal | None
    source_signal_ids: tuple[str, ...]
    reason_codes: tuple[str, ...]
    provenance: tuple[str, ...]

    def __post_init__(self) -> None:
        required = (self.snapshot_id, self.instrument_id, self.model_id, self.prompt_version)
        if any(not value.strip() for value in required):
            raise ValueError("historical context identity is required")
        _require_utc(self.effective_at_utc, "context availability")
        _require_utc(self.valid_until_utc, "context validity")
        if self.valid_until_utc <= self.effective_at_utc:
            raise ValueError("historical context validity must follow availability")
        if self.confidence is not None and not Decimal("0") <= self.confidence <= Decimal("1"):
            raise ValueError("historical context confidence must be between zero and one")


def _require_utc(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError(f"{label} timestamp must use UTC")
