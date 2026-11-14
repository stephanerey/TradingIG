"""Persist point-in-time AI context without retaining article bodies."""

from __future__ import annotations

from trading_ig_assistant.domain.ai_context import MarketContextSnapshot
from trading_ig_assistant.domain.historical_context import HistoricalMarketContextRecord
from trading_ig_assistant.persistence.repositories import HistoricalMarketContextRepository


class HistoricalContextRecorder:
    """Create an idempotent replay-safe record from an attested context snapshot."""

    def __init__(self, repository: HistoricalMarketContextRepository) -> None:
        self._repository = repository

    def record(self, snapshot: MarketContextSnapshot) -> HistoricalMarketContextRecord:
        analysis = snapshot.ai_analysis
        record = HistoricalMarketContextRecord(
            snapshot_id=snapshot.snapshot_id,
            instrument_id=snapshot.instrument_id,
            effective_at_utc=snapshot.generated_at_utc,
            valid_until_utc=snapshot.valid_until_utc,
            model_id=analysis.model_id,
            prompt_version=analysis.prompt_version,
            directional_bias=analysis.directional_bias,
            event_risk=analysis.event_risk,
            confidence=analysis.confidence,
            source_signal_ids=analysis.source_signal_ids,
            reason_codes=snapshot.reason_codes,
            provenance=tuple(
                dict.fromkeys(
                    (
                        *snapshot.provenance,
                        "historical-context:point-in-time",
                        "article-bodies:not-persisted",
                    )
                )
            ),
        )
        existing = self._repository.get(record.snapshot_id)
        if existing is None:
            self._repository.append(record)
            return record
        if existing != record:
            raise ValueError("Historical context identity already refers to different evidence")
        return existing
