from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.domain.ai_context import (
    AIAnalysisStatus,
    MarketAIAnalysis,
    MarketContextSnapshot,
)
from trading_ig_assistant.domain.macro_context import (
    DirectionalBias,
    EventRisk,
    MacroRibbonState,
    MarketRegime,
)
from trading_ig_assistant.persistence.repositories import HistoricalMarketContextRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.historical_context_recorder import HistoricalContextRecorder


def _snapshot(snapshot_id: str = "ctx-1") -> MarketContextSnapshot:
    now = datetime(2026, 11, 14, 8, tzinfo=UTC)
    macro = MacroRibbonState(
        schema_version=1,
        regime=MarketRegime.UNKNOWN,
        index_bias=DirectionalBias.BULLISH,
        gold_bias=DirectionalBias.UNKNOWN,
        event_risk=EventRisk.LOW,
        signals=(),
        generated_at_utc=now,
        reason_codes=("ASSESSED",),
        provenance=("source:official",),
    )
    analysis = MarketAIAnalysis(
        status=AIAnalysisStatus.AVAILABLE,
        model_id="test-model",
        prompt_version="macro-v1",
        market_scope="US_TECH_100",
        directional_bias=DirectionalBias.BULLISH,
        event_risk=EventRisk.LOW,
        confidence=Decimal("0.55"),
        summary="Attested test summary.",
        risk_flags=(),
        source_signal_ids=("official-1",),
        generated_at_utc=now,
        valid_until_utc=now + timedelta(minutes=10),
    )
    return MarketContextSnapshot(
        schema_version=1,
        snapshot_id=snapshot_id,
        instrument_id="US_TECH_100",
        macro_state=macro,
        ai_analysis=analysis,
        generated_at_utc=now,
        valid_until_utc=now + timedelta(minutes=10),
        reason_codes=("ASSESSED",),
        provenance=("source:official",),
    )


def test_records_context_idempotently_without_article_bodies(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "context.sqlite3")
    store.initialize()
    repository = HistoricalMarketContextRepository(store)
    recorder = HistoricalContextRecorder(repository)

    first = recorder.record(_snapshot())
    second = recorder.record(_snapshot())

    assert first == second
    assert repository.latest_as_of(
        instrument_id="US_TECH_100",
        as_of_utc=first.effective_at_utc + timedelta(minutes=1),
    ) == first
    assert "article-bodies:not-persisted" in first.provenance


def test_same_identity_cannot_be_reused_for_different_context(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "context.sqlite3")
    store.initialize()
    recorder = HistoricalContextRecorder(HistoricalMarketContextRepository(store))
    recorder.record(_snapshot())
    changed = _snapshot()
    changed = replace(changed, reason_codes=("DIFFERENT",))

    with pytest.raises(ValueError, match="different evidence"):
        recorder.record(changed)
