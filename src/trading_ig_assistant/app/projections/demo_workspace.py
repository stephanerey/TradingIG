"""Immutable bridge from exact Scanner rows to a versioned DÉMO decision."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM
from trading_ig_assistant.domain.market_advice import QualifiedAdvice
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.services.demo_calendar import Protection
from trading_ig_assistant.services.demo_decision import (
    PROFILE,
    Assessment,
    Candidate,
    Evidence,
    evaluate,
)
from trading_ig_assistant.services.trading_workflow import TradingIdea


@dataclass(frozen=True)
class Review:
    assessment: Assessment
    evidence: Evidence
    idea: TradingIdea | None
    without_advice: str
    strength: Decimal | None


def assess_row(
    row: ScannerMarketRowVM, *, account_ref: str, generation: int, now: datetime,
    preferences: AccountTradingPreferences, advice: QualifiedAdvice | None,
    holds: tuple[Protection, ...], revision: str, material_at: datetime | None,
    lifted: tuple[tuple[str, datetime], ...], coverage: str, checks: str,
    advisory_status: str = "ABSENT",
) -> Review:
    frame = row.demo_frame
    assert frame is not None
    mode = {TradingMode.AUTOMATIC: "AUTO_DEMO", TradingMode.MANUAL: "MANUAL_DEMO",
            TradingMode.READ_ONLY: "READ_ONLY"}[preferences.mode]
    evidence = Evidence(
        account_ref, generation, row.underlying_id, row.reference_epic, mode,
        preferences.approved_strategies, frame, advice, holds, coverage, revision,
        material_at, lifted, advisory_status,
    )
    signals = tuple(Candidate(
        s.signal_id, s.strategy_id, s.side, s.generated_at_utc, s.valid_until_utc,
        (s.entry_low, s.entry_high, s.invalidation, s.target),
        s.data_state == "ready" and not s.quality_veto, s.cost_issue,
    ) for s in row.strategy_signals if (
        s.product_epic == row.reference_epic and "timeframe:M1" in s.provenance
        and "price_basis:bid" in s.provenance
    ))
    if now >= frame.closed + timedelta(minutes=1):
        checks = "STALE_M1"
    result = evaluate(evidence, signals, now=now, checks=checks)
    decision, signal = result.decision, result.signal
    without = decision.state
    if advice is not None or lifted:
        without = evaluate(
            replace(evidence, advice=None, lifted=()), signals, now=now, checks=checks,
        ).decision.state
    strength = next((
        s.technical_score for s in row.strategy_signals if signal and s.signal_id == signal.uid
    ), None)
    idea = None
    if signal and decision.eligible:
        idea = TradingIdea(
            signal.uid, frame.epic, row.name, signal.strategy, signal.side, signal.start,
            decision.valid_until or signal.expiry, *signal.geometry,
            strength, None, " · ".join((PROFILE.version, *decision.details)),
            "candidate", decision.reason, demo_revision=decision.revision,
            minimum_net_ratio=PROFILE.minimum_net_ratio,
        )
    return Review(result, evidence, idea, without, strength)
