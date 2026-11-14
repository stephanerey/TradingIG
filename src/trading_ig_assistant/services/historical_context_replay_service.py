"""Strict point-in-time macro guard for consultative replay comparisons."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from trading_ig_assistant.domain.historical_context import HistoricalMarketContextRecord
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.persistence.repositories import HistoricalMarketContextRepository


class ConsultativeDirection(StrEnum):
    BUY = "buy"
    SELL = "sell"
    WAIT = "wait"


@dataclass(frozen=True)
class ContextReplayComparison:
    instrument_id: str
    as_of_utc: datetime
    technical_only: ConsultativeDirection
    macro_guarded: ConsultativeDirection
    snapshot_id: str | None
    reason_codes: tuple[str, ...]


class HistoricalContextReplayService:
    """Compare a technical signal with only context actually available at that instant."""

    def __init__(self, repository: HistoricalMarketContextRepository) -> None:
        self._repository = repository

    def compare(
        self,
        *,
        instrument_id: str,
        as_of_utc: datetime,
        technical_direction: ConsultativeDirection,
    ) -> ContextReplayComparison:
        context = self._repository.latest_as_of(
            instrument_id=instrument_id,
            as_of_utc=as_of_utc,
        )
        guarded, reasons = _apply_guard(technical_direction, context)
        return ContextReplayComparison(
            instrument_id=instrument_id,
            as_of_utc=as_of_utc,
            technical_only=technical_direction,
            macro_guarded=guarded,
            snapshot_id=context.snapshot_id if context is not None else None,
            reason_codes=reasons,
        )


def _apply_guard(
    technical: ConsultativeDirection,
    context: HistoricalMarketContextRecord | None,
) -> tuple[ConsultativeDirection, tuple[str, ...]]:
    if technical is ConsultativeDirection.WAIT:
        return ConsultativeDirection.WAIT, ("TECHNICAL_WAIT",)
    if context is None:
        return ConsultativeDirection.WAIT, ("HISTORICAL_CONTEXT_UNAVAILABLE",)
    if context.event_risk in {EventRisk.HIGH, EventRisk.UNKNOWN}:
        return ConsultativeDirection.WAIT, (f"EVENT_RISK_{context.event_risk.value.upper()}",)
    if context.directional_bias is DirectionalBias.UNKNOWN:
        return ConsultativeDirection.WAIT, ("DIRECTIONAL_BIAS_UNKNOWN",)
    opposing = (
        technical is ConsultativeDirection.BUY
        and context.directional_bias is DirectionalBias.BEARISH
    ) or (
        technical is ConsultativeDirection.SELL
        and context.directional_bias is DirectionalBias.BULLISH
    )
    if opposing:
        return ConsultativeDirection.WAIT, ("MACRO_TECHNICAL_CONFLICT",)
    return technical, ("MACRO_GUARD_PASSED",)
