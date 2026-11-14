"""Market-data domain models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from hashlib import sha256
from typing import Any

QUOTE_FRESHNESS_SECONDS = 30


def opaque_ig_account_ref(account_id: str | None) -> str:
    """Return a stable non-secret reference suitable for persisted evidence."""

    normalized = (account_id or "").strip()
    if not normalized:
        return "ig-account:unknown"
    digest = sha256(normalized.encode("utf-8")).hexdigest()[:16]
    return f"ig-account:{digest}"


class ChartPriceBasis(StrEnum):
    BID = "bid"
    MID = "mid"
    ASK = "ask"


class CandleSource(StrEnum):
    REST = "REST"
    CACHE = "CACHE"
    STREAM = "STREAM"


@dataclass(frozen=True)
class QuoteIdentity:
    """Exact IG identity attached to one price observation.

    ``account_ref`` is deliberately opaque: callers must provide a stable hash or
    another non-secret reference, never the broker account identifier itself.
    """

    product_epic: str
    source_epic: str
    environment: str
    account_ref: str
    product_type: str
    currency: str
    price_scale: int
    rights: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.product_epic.strip() or not self.source_epic.strip():
            raise ValueError("Quote identity requires exact product and source EPICs")
        if self.environment.upper() not in {"DEMO", "LIVE"}:
            raise ValueError("Quote identity requires an explicit IG environment")
        if not self.account_ref.strip() or self.account_ref.endswith(":unknown"):
            raise ValueError("Quote identity requires an opaque IG account reference")
        if not self.product_type.strip():
            raise ValueError("Quote identity requires a product type")
        if len(self.currency.strip()) != 3:
            raise ValueError("Quote identity requires a three-letter currency")
        if self.price_scale < 0:
            raise ValueError("Quote price scale cannot be negative")
        if not self.rights:
            raise ValueError("Quote identity requires explicit data usage rights")


@dataclass(frozen=True)
class PriceEvidence:
    """Immutable proof that a simulation price came from the expected IG stream."""

    identity: QuoteIdentity
    bid: Decimal
    ask: Decimal
    mid: Decimal
    market_timestamp_utc: datetime | None
    received_at_utc: datetime
    source: str
    fresh_until_utc: datetime
    market_state: str
    delayed: bool
    provenance: tuple[str, ...]

    def __post_init__(self) -> None:
        for value in (self.market_timestamp_utc, self.received_at_utc, self.fresh_until_utc):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value)
            ):
                raise ValueError("Price-evidence timestamps must use UTC")
        if self.bid <= 0 or self.ask <= 0 or self.ask < self.bid:
            raise ValueError("Price evidence requires a valid positive bid/ask")
        if self.mid != (self.bid + self.ask) / Decimal("2"):
            raise ValueError("Price-evidence midpoint must be derived from bid/ask")
        if self.fresh_until_utc < self.received_at_utc:
            raise ValueError("Price-evidence freshness cannot precede receipt")
        if not self.source.strip() or not self.market_state.strip():
            raise ValueError("Price evidence requires source and market state")

    def is_usable_at(self, evaluated_at_utc: datetime) -> bool:
        if evaluated_at_utc.tzinfo is None or (
            evaluated_at_utc.utcoffset() != UTC.utcoffset(evaluated_at_utc)
        ):
            raise ValueError("Price-evidence evaluation timestamp must use UTC")
        return (
            self.source == "ig-lightstreamer"
            and not self.delayed
            and self.market_state.upper() == "TRADEABLE"
            and self.received_at_utc <= evaluated_at_utc <= self.fresh_until_utc
        )


@dataclass(frozen=True)
class Candle:
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None = None


@dataclass(frozen=True)
class PriceSeries:
    epic: str
    prices: list[dict[str, Any]]
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class Quote:
    epic: str
    bid: float | None = None
    offer: float | None = None
    net_change: float | None = None
    percent_change: float | None = None
    market_state: str | None = None
    timestamp_ms: int | None = None
    snapshot: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def delayed(self) -> bool | None:
        """Return the IG delay flag when explicitly supplied; absence remains unknown."""
        for key in ("DELAY", "MARKET_DELAY"):
            value = self.raw.get(key)
            if value is None or value == "":
                continue
            normalized = str(value).strip().lower()
            if normalized in {"1", "true"}:
                return True
            if normalized in {"0", "false"}:
                return False
            return None
        return None


@dataclass(frozen=True)
class AccountMetricsUpdate:
    """Partial account metrics delivered by IG Lightstreamer."""

    account_id: str
    funds: float | None = None
    available_cash: float | None = None
    available_to_deal: float | None = None
    profit_loss: float | None = None
    deposit: float | None = None
    equity: float | None = None
    margin: float | None = None
    equity_used: float | None = None
    snapshot: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class ChartCandleUpdate:
    epic: str
    interval: str
    timestamp_ms: int | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None
    tick_count: int | None = None
    end_of_candle: bool = False
    snapshot: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class ChartCandleSeries:
    selected_product_epic: str
    chart_source_epic: str
    resolution_seconds: int
    price_basis: ChartPriceBasis
    candles: tuple[Candle, ...] = ()
    sources: tuple[CandleSource, ...] = ()
