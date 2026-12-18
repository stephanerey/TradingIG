"""Dated read-only market commentary, kept separate from actionable hypotheses."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlansAnalysis,
    archived_market_commentary,
)
from trading_ig_assistant.domain.journal import JournalEvent

REPORT_LIFETIME = timedelta(minutes=15)
RELATED_FIELDS = ("rates", "dollar_index", "eur_usd")


@dataclass(frozen=True)
class MarketResearchReport:
    analysis: MarketPlansAnalysis
    received_at_utc: datetime
    status: str
    fact_limits: tuple[str, ...]

    @property
    def expires_at_utc(self) -> datetime:
        return self.received_at_utc + REPORT_LIFETIME

    def retired(self, status: str) -> MarketResearchReport:
        return replace(
            self, status=status, analysis=replace(self.analysis, priority_market=None),
        )


def historic_reports(
    events: tuple[JournalEvent, ...], now: datetime,
) -> tuple[MarketResearchReport | None, MarketResearchReport | None]:
    ready = late = None
    for event in events:
        if event.timestamp_utc > now:
            continue
        try:
            limits = event.payload.get("fact_limits", RELATED_FIELDS)
            message = archived_market_commentary(event.payload["result"])
            report = MarketResearchReport(
                message, event.timestamp_utc, "historical",
                tuple(code for code in RELATED_FIELDS if code in limits),
            )
            if event.payload["status"] == "late" and late is None:
                late = report.retired("late")
            if event.payload["status"] == "ready" and ready is None:
                ready = report.retired("expired") if now >= report.expires_at_utc else report
        except (AttributeError, TypeError, KeyError, ValueError):
            continue
        if ready and late:
            break
    return ready, late
