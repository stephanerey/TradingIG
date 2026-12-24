"""Immutable provider commentary and its independently scoped DEMO interpretation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class MarketAdvice:
    """Strictly parsed text from the provider. No broker fields or local authority."""

    bias: str
    view: str
    strength: str
    horizon_minutes: int
    event_status: str
    impact: str
    fact: str | None
    source_ids: tuple[str, ...]
    published_at_utc: str | None
    available_at_utc: str | None
    event_id: str | None
    reason: str
    counter_case: str
    review_when: str


@dataclass(frozen=True)
class QualifiedAdvice:
    """A local, scoped observation. Only QUALIFIED has a directional view."""

    generation: int
    environment: str
    account_ref: str
    epic: str
    market: str
    view: str
    reason: str
    review_when: str
    fact: str | None
    source_ids: tuple[str, ...]
    revision: int
    fingerprint: str
    as_of_utc: datetime
    received_at_utc: datetime
    expires_at_utc: datetime
    model: str
    prompt_version: str
    status: str
    counter_case: str = ""
    event_id: str | None = None
    published_at_utc: datetime | None = None
    available_at_utc: datetime | None = None
    strength: str = "UNKNOWN"
    bias: str = "UNKNOWN"
    impact: str = "UNKNOWN"
    horizon_minutes: int = 0

    def current_at(self, now: datetime) -> bool:
        return (
            self.environment == "demo"
            and all(value.utcoffset() == timedelta(0) for value in (
                now, self.as_of_utc, self.received_at_utc, self.expires_at_utc,
            ))
            and self.as_of_utc <= self.received_at_utc <= now < self.expires_at_utc
        )
