"""Read-only dashboard status for an explicitly prepared Scanner ticket."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True)
class ScannerTicketStatus:
    epic: str
    instrument: str
    side: str
    state: Literal["waiting", "blocked", "ready"]
    reason: str
    hold_until_utc: datetime | None
    valid_until_utc: datetime | None
    reevaluated: bool
