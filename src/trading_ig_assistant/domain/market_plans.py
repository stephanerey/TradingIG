"""Immutable observations and advisory plans, separate from trade tickets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType


class MarketPlanDecision(StrEnum):
    ACTIVE = "ACTIVE"
    CONDITIONAL = "CONDITIONAL"
    WAIT = "WAIT"
    REJECT_AT_PRICE = "REJECT_AT_PRICE"
    DISCARDED = "DISCARDED"
    UNAVAILABLE = "UNAVAILABLE"


class ContractAssessmentStatus(StrEnum):
    COMPARABLE = "COMPARABLE"
    REJECT_AT_PRICE = "REJECT_AT_PRICE"
    INCOMPATIBLE = "INCOMPATIBLE"
    UNAVAILABLE = "UNAVAILABLE"


class MarketPlanScenario(StrEnum):
    BREAKOUT_RETEST = "BREAKOUT_RETEST"
    STRUCTURE_REBOUND = "STRUCTURE_REBOUND"
    OBSERVATION = "OBSERVATION"


class MarketTriggerOperator(StrEnum):
    RETEST_M1 = "RETEST_M1"
    AT_OR_ABOVE = "AT_OR_ABOVE"
    AT_OR_BELOW = "AT_OR_BELOW"
    ENTER_ZONE = "ENTER_ZONE"
    CLOSE_AT_OR_ABOVE = "CLOSE_AT_OR_ABOVE"
    CLOSE_AT_OR_BELOW = "CLOSE_AT_OR_BELOW"


@dataclass(frozen=True)
class MarketQuote:
    epic: str
    bid: Decimal
    ask: Decimal
    observed_at_utc: datetime
    received_at_utc: datetime
    source: str
    delayed: bool = False

    def __post_init__(self) -> None:
        require_plan_utc(self.observed_at_utc, self.received_at_utc)
        if (
            not self.epic.strip() or not self.source.strip()
            or not self.bid.is_finite() or not self.ask.is_finite()
            or not 0 < self.bid <= self.ask or self.observed_at_utc > self.received_at_utc
        ):
            raise ValueError("a market quote requires coherent simultaneous bid and ask")

    @property
    def spread(self) -> Decimal:
        return self.ask - self.bid

    def price(self, basis: ChartPriceBasis) -> Decimal:
        if basis is ChartPriceBasis.BID:
            return self.bid
        if basis is ChartPriceBasis.ASK:
            return self.ask
        return (self.bid + self.ask) / Decimal(2)

    def is_fresh_at(self, as_of_utc: datetime) -> bool:
        return (
            not self.delayed and self.received_at_utc <= as_of_utc
            and as_of_utc - self.observed_at_utc <= timedelta(seconds=QUOTE_FRESHNESS_SECONDS)
        )


@dataclass(frozen=True)
class MarketLevel:
    level_id: str
    role: str
    timeframe: str
    price: Decimal
    anchor_at_utc: datetime
    source_epic: str
    price_basis: ChartPriceBasis


@dataclass(frozen=True)
class MarketHorizon:
    timeframe: str
    interval_seconds: int
    candles: tuple[Candle, ...]
    support: MarketLevel | None
    resistance: MarketLevel | None
    atr: Decimal | None
    excluded_incomplete: int
    excluded_pre_gap: int
    required_candles: int
    bias: DirectionalBias = DirectionalBias.UNKNOWN
    first_missing_m1_utc: datetime | None = None
    recovery_at_utc: datetime | None = None

    @property
    def remaining_candles(self) -> int:
        return max(0, self.required_candles - len(self.candles))


@dataclass(frozen=True)
class MarketSnapshot:
    snapshot_id: str
    market: CanonicalUnderlyingId
    reference_epic: str
    as_of_utc: datetime
    price_basis: ChartPriceBasis
    quote: MarketQuote | None
    horizons: tuple[MarketHorizon, ...]
    sources: tuple[str, ...]
    missing: tuple[str, ...] = ()
    event_risk: EventRisk = EventRisk.UNKNOWN
    next_event: WatchItem | None = None
    hold_until_utc: datetime | None = None
    context_reason: str = "WATCH_UNAVAILABLE"
    last_hold_end_utc: datetime | None = None
    market_status: str | None = None

    def horizon(self, timeframe: str) -> MarketHorizon:
        return next(item for item in self.horizons if item.timeframe == timeframe)

    @property
    def levels(self) -> tuple[MarketLevel, ...]:
        return tuple(level for horizon in self.horizons
                     for level in (horizon.support, horizon.resistance) if level is not None)


@dataclass(frozen=True)
class MarketEconomics:
    """Point geometry with explicit assumptions about exits and trading costs."""

    entry: Decimal
    stop_exit: Decimal
    target_exit: Decimal
    risk_points: Decimal
    reward_points: Decimal
    reward_risk: Decimal | None
    economic_limit: Decimal
    quoted_spread: Decimal
    additional_cost_points: Decimal
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class MarketPlan:
    plan_id: str
    market: CanonicalUnderlyingId
    reference_epic: str
    side: SignalSide
    scenario: MarketPlanScenario
    price_basis: ChartPriceBasis
    created_at_utc: datetime
    expires_at_utc: datetime
    zone_low: Decimal | None = None
    zone_high: Decimal | None = None
    invalidation: Decimal | None = None
    target: Decimal | None = None
    trigger: Decimal | None = None
    decision: MarketPlanDecision = MarketPlanDecision.CONDITIONAL
    reason: str = "AWAIT_TRIGGER"
    review_when: tuple[str, ...] = ()
    counter_case: str = ""
    revision: int = 0
    evaluated_at_utc: datetime | None = None
    snapshot_id: str = ""
    economics: MarketEconomics | None = None
    source_ids: tuple[str, ...] = ()
    trigger_confirmed: bool = False
    next_review_at_utc: datetime | None = None
    trigger_operator: MarketTriggerOperator = MarketTriggerOperator.RETEST_M1
    origin: str = "technical"
    suggested_contract: str | None = None
    activation_count: int = 0
    activation_suspended: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger_operator", MarketTriggerOperator(self.trigger_operator))
        require_plan_utc(self.created_at_utc, self.expires_at_utc)
        if type(self.activation_suspended) is not bool:
            raise ValueError("invalid activation continuity")
        if type(self.activation_count) is not int or self.activation_count < 0:
            raise ValueError("invalid activation count")
        if not self.plan_id.strip() or not self.reference_epic.strip():
            raise ValueError("market plan requires an identity and reference instrument")
        if self.expires_at_utc <= self.created_at_utc:
            raise ValueError("market plan expires after creation")
        if self.evaluated_at_utc is not None:
            require_plan_utc(self.evaluated_at_utc)
            if self.evaluated_at_utc < self.created_at_utc:
                raise ValueError("market plan cannot be evaluated before its creation")
        if self.next_review_at_utc is not None:
            require_plan_utc(self.next_review_at_utc)
        if self.side is SignalSide.FLAT:
            return
        levels = (self.zone_low, self.zone_high, self.invalidation, self.target)
        if any(value is None or not value.is_finite() for value in levels):
            raise ValueError("directional market plans require complete finite levels")
        low, high, stop, target = levels
        if not (
            stop < low <= high < target if self.side is SignalSide.BUY
            else target < low <= high < stop
        ):
            raise ValueError("market plan levels must be consistent with their direction")
        if self.trigger is not None and (
            not self.trigger.is_finite()
            or self.trigger_operator is MarketTriggerOperator.ENTER_ZONE
            and not low <= self.trigger <= high
        ):
            raise ValueError("market plan trigger must be finite and use its stated price scope")

    @property
    def entry_until_utc(self) -> datetime:
        """The thesis can outlast the unchanged local entry window."""
        return min(self.expires_at_utc, self.created_at_utc + timedelta(minutes=15))

    @property
    def alert_armed(self) -> bool:
        return self.decision is MarketPlanDecision.CONDITIONAL and self.trigger is not None


@dataclass(frozen=True)
class ContractTerms:
    """Observable terms and estimated costs for the broker's exact product."""

    epic: str
    product_type: ProductType
    quote: MarketQuote | None = None
    direction: ProductDirection = ProductDirection.UNKNOWN
    currency: str | None = None
    minimum_size: Decimal | None = None
    point_value: Decimal | None = None
    commission_per_unit_per_side: Decimal | None = None
    slippage_points_per_side: Decimal | None = None
    financing_cost: Decimal | None = None
    account_accessible: bool | None = None
    tradeable: bool | None = None
    price_scale_verified: bool = False
    source_market: CanonicalUnderlyingId | None = None
    knock_out: Decimal | None = None
    strike: Decimal | None = None
    expiry: str | None = None
    conversion_rate: Decimal | None = None
    conversion_currency: str | None = None
    commission_source: str | None = None
    fee_minimum_notional: Decimal | None = None
    followed: bool = False
    verified_cfd: bool = False
    qualification_issue: str | None = None
    missing_field: str | None = None
    native_issue: str | None = None
    account_issue: str | None = None
    instrument_type: str | None = None
    eur_usd: MarketQuote | None = None


@dataclass(frozen=True)
class ContractAssessment:
    plan_id: str
    terms: ContractTerms
    status: ContractAssessmentStatus
    operation: SignalSide | None
    reasons: tuple[str, ...]
    economics: MarketEconomics | None = None
    stop_risk: Decimal | None = None
    target_gain: Decimal | None = None
    premium_at_risk: Decimal | None = None
    currency: str | None = None
    risk_gap: bool = False
    quoted_spread_amount: Decimal | None = None
    additional_cost_amount: Decimal | None = None

    @property
    def epic(self) -> str:
        return self.terms.epic


def require_plan_utc(*values: datetime) -> None:
    if any(value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value) for value in values):
        raise ValueError("market decision timestamps must be UTC")
