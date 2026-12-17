"""Cited macro evidence for monitored CFDs with no attested market family."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from trading_ig_assistant.app.projections.scanner_assisted_news import (
    DEMO_ASSISTED_NEWS_PROVENANCE,
    global_demo_neutral_sources,
)
from trading_ig_assistant.app.projections.scanner_context import (
    current_scanner_assessment,
    scanner_watch_evidence,
)
from trading_ig_assistant.domain.ai_context import (
    AIAnalysisStatus,
    MarketContextSnapshot,
    is_ai_citation_eligible,
)
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.macro_context_service import MacroContextService
from trading_ig_assistant.services.market_news_analysis import MarketNewsAssessment
from trading_ig_assistant.services.market_watch_service import covered_calendar_markets
from trading_ig_assistant.services.scanner_component_service import ScannerWatchEvidence


@dataclass(frozen=True)
class ExactCfdContext:
    evidence: ScannerWatchEvidence
    marker: str
    sources: str
    last_hold_end: datetime | None


def exact_cfd_context(
    epic: str, watch: MarketWatchSnapshot | None, macro: MarketContextSnapshot | None,
    *, now: datetime,
    demo_assessments: Mapping[CanonicalUnderlyingId, MarketNewsAssessment] | None = None,
) -> ExactCfdContext | None:
    """Check all configured calendars and revalidate the same proof at execution time."""
    if watch is None or not watch.running or watch.error:
        return None
    intraday = {
        row.market: row for row in watch.sentiments if row.horizon is SentimentHorizon.INTRADAY
    }
    calendar = []
    hold_ends = []
    risk = EventRisk.LOW
    for market in covered_calendar_markets():
        row, _ = current_scanner_assessment(intraday.get(market), market, now)
        if row is None or row.contradictory:
            return None
        evidence = scanner_watch_evidence(row, now)
        if evidence is None or evidence.event_risk not in {EventRisk.LOW, EventRisk.MEDIUM}:
            return None
        if evidence.event_risk is EventRisk.MEDIUM:
            risk = EventRisk.MEDIUM
        calendar.extend(evidence.calendar_provenance)
        if row.last_hold_end_utc is not None:
            hold_ends.append(row.last_hold_end_utc)
    if not calendar:
        return None

    last_hold = max(hold_ends, default=None)
    scope = (epic, tuple(calendar), risk, last_hold)
    if (
        macro and macro.instrument_id in {epic, "GLOBAL-MARKET-CONTEXT"}
        and now < macro.valid_until_utc
    ):
        analysis = macro.ai_analysis
        state = MacroContextService().revalidate_state(macro.macro_state, now)
        if (
            macro.generated_at_utc > now or analysis.status is not AIAnalysisStatus.AVAILABLE
            or analysis.directional_bias not in (DirectionalBias.BULLISH, DirectionalBias.BEARISH)
            or analysis.event_risk not in (EventRisk.LOW, EventRisk.MEDIUM)
            or state.event_risk is EventRisk.HIGH
        ):
            return None
        cited = {
            signal.signal_id: signal for signal in state.signals
            if signal.signal_id in analysis.source_signal_ids
            and is_ai_citation_eligible(signal, macro.generated_at_utc)
            and is_ai_citation_eligible(signal, now)
        }
        if not cited or set(cited) != set(analysis.source_signal_ids):
            return None
        if EventRisk.MEDIUM in (analysis.event_risk, state.event_risk):
            risk = EventRisk.MEDIUM
        identity = (scope, macro.snapshot_id, macro.generated_at_utc, macro.valid_until_utc,
                    macro.instrument_id, analysis.directional_bias, risk, tuple(cited))
        marker = "scanner:macro:" + sha256(repr(identity).encode()).hexdigest()
        sources = ", ".join(sorted({signal.source for signal in cited.values()}))
        return ExactCfdContext(
            ScannerWatchEvidence(
                macro.generated_at_utc, None, "unknown", (marker, *macro.provenance), risk,
                tuple(calendar), directional_bias=analysis.directional_bias,
            ),
            marker, f"{macro.instrument_id} · {sources}", last_hold,
        )

    if demo_assessments is None:
        return None
    sources = global_demo_neutral_sources(watch, demo_assessments, now=now)
    if not sources:
        return None
    identity = ("demo-global-neutral-v1", scope, sources)
    marker = DEMO_ASSISTED_NEWS_PROVENANCE + sha256(repr(identity).encode()).hexdigest()
    return ExactCfdContext(
        ScannerWatchEvidence(
            min(row.as_of_utc for row in intraday.values()), 0, "medium", (marker, *sources),
            risk, tuple(calendar), neutral_coverage=True,
        ),
        marker, f"Veille mondiale DEMO neutre · {', '.join(sources)}", last_hold,
    )
