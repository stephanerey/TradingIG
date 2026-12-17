"""Presentation-only geometry of existing manual CFD and Barrière tickets.

The controller and ManualDemoExecution remain the only IG validation authority.
Gross amounts use the selected contract. Execution rechecks the broker terms and costs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_CURRENCY,
    PILOT_EPIC,
    PILOT_EXPIRY,
    PILOT_SIZE,
    VerifiedCfdContract,
)
from trading_ig_assistant.app.projections.catalogue import ProductRowVM
from trading_ig_assistant.domain.market_plans import MarketQuote
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.services.manual_demo_execution import (
    PILOT_EUROS_PER_POINT,
    SLIPPAGE_POINTS,
    DemoQuote,
    ManualDemoError,
    _on_scale,
    _parse_input,
    preview_pilot_cfd_amount,
)
from trading_ig_assistant.services.portfolio_exposure import pilot_notional


def pilot_contract(row: ProductRowVM | None) -> bool:
    """Never infer a manual order path from a reference, a product name or a KO."""
    if row is None:
        return False
    terms = row.cfd_terms
    return (
        row.product_type == ProductType.CASH_OR_DFB
        and row.epic == PILOT_EPIC and row.expiry in (None, "", PILOT_EXPIRY)
        and row.currency in (None, PILOT_CURRENCY)
        and row.point_value in (None, PILOT_EUROS_PER_POINT)
        and row.min_size in (None, PILOT_SIZE)
        and (row.max_size is None or row.max_size >= PILOT_SIZE)
        and (terms is None or (
            terms.epic == row.epic and terms.currency == PILOT_CURRENCY
            and terms.expiry == PILOT_EXPIRY and terms.minimum_size == PILOT_SIZE
            and terms.point_value == PILOT_EUROS_PER_POINT
        ))
    )


def verified_terms(row: ProductRowVM | None) -> VerifiedCfdContract | None:
    """Bind the displayed identity and amounts to one set of broker terms."""
    if row is None or row.product_type != ProductType.CASH_OR_DFB or not row.exact_identity:
        return None
    terms = row.cfd_terms
    if (
        terms and terms.epic == row.epic and terms.expiry == row.expiry
        and terms.currency and terms.point_value > 0 and terms.minimum_size > 0
        and row.currency in (None, terms.currency)
        and row.point_value in (None, terms.point_value)
        and row.min_size in (None, terms.minimum_size)
        and (row.max_size is None or row.max_size >= terms.minimum_size)
    ):
        return terms
    return None


def manual_contract(row: ProductRowVM | None) -> bool:
    return verified_terms(row) is not None or pilot_contract(row)


def can_estimate(row: ProductRowVM | None) -> bool:
    return manual_contract(row)


def indicative_quote(
    row: ProductRowVM | None, pilot: DemoQuote | None, observed: MarketQuote | None,
) -> DemoQuote | None:
    if pilot_contract(row):
        return pilot
    if (
        row is None or observed is None or observed.delayed or observed.epic != row.epic
        or not can_estimate(row)
    ):
        return None
    return DemoQuote(
        observed.bid, observed.ask, observed.observed_at_utc, observed.received_at_utc,
    )


def _input(value: str, scale: int | None = None) -> Decimal | None:
    try:
        number = _parse_input(value)
    except ManualDemoError:
        return None
    return number if scale is None or _on_scale(number, scale) else None


@dataclass(frozen=True)
class OrderPreview:
    size: Decimal | None
    stop: Decimal | None
    limit: Decimal | None
    entry: Decimal | None
    stop_level: Decimal | None
    limit_level: Decimal | None
    gross_loss: Decimal | None
    gross_gain: Decimal | None
    reward_risk: Decimal | None
    notional: Decimal | None
    spread_points: Decimal | None
    spread_cost: Decimal | None
    slippage_reserve: Decimal | None
    reason: str | None


def preview_order(
    row: ProductRowVM, quote: DemoQuote | None, now: datetime, *,
    direction: str | None, size: str, stop: str, limit: str,
    order_type: str | None = None, level: str = "",
) -> OrderPreview:
    """Reproduce gross contract distances. Spread is already reflected in execution prices."""
    pilot = pilot_contract(row) and verified_terms(row) is None
    if not can_estimate(row):
        raise ValueError("Unsupported manual instrument")
    terms = row.cfd_terms
    scale = terms.decimal_places if terms is not None else None
    point_value = PILOT_EUROS_PER_POINT if pilot else terms.point_value
    spread = quote.spread_at(now) if quote is not None else None
    quantity = _input(size)
    valid_size = quantity is not None and (
        quantity == PILOT_SIZE if pilot else (
            terms.accepts_size(quantity, manual=True)
            and (row.max_size is None or quantity <= row.max_size)
        )
    )
    sign = {"BUY": 1, "SELL": -1}.get(direction)
    stop_points, limit_points = _input(stop, scale), _input(limit, scale)
    market = None
    if sign and quote is not None and spread is not None:
        market = quote.offer if sign == 1 else quote.bid
    entry = market if order_type is None else _input(level, scale)
    stop_level = entry - sign * stop_points if sign and entry and stop_points else None
    limit_level = entry + sign * limit_points if sign and entry and limit_points else None
    def gross(distance: Decimal | None) -> Decimal | None:
        if not valid_size or distance is None:
            return None
        if pilot:
            return preview_pilot_cfd_amount(size, format(distance, "f"))
        # Same native contract units as ManualDemoExecution._amount, before any charges.
        return quantity * distance * point_value

    loss = gross(stop_points)
    gain = gross(limit_points)
    reason = None
    if not sign:
        reason = "direction"
    elif not valid_size:
        reason = "size"
    elif not stop_points or (stop_level is not None and stop_level <= 0):
        reason = "stop"
    elif (limit.strip() and not limit_points) or (limit_level is not None and limit_level <= 0):
        reason = "limit"
    elif order_type is not None and (not entry or order_type not in {"LIMIT", "STOP"}):
        reason = "level"
    elif market is None or spread is None:
        reason = "quote"
    elif order_type is not None:
        above = (sign == 1) == (order_type == "STOP")
        if (above and entry <= market) or (not above and entry >= market):
            reason = "above" if above else "below"
    if stop_level is not None and stop_level <= 0:
        stop_level = loss = None
    if limit_level is not None and limit_level <= 0:
        limit_level = gain = None
    return OrderPreview(
        quantity, stop_points, limit_points, entry, stop_level, limit_level, loss, gain,
        gain / loss if loss and gain else None,
        pilot_notional(PILOT_SIZE, entry)
        if pilot and valid_size and entry is not None else gross(entry),
        spread,
        spread * quantity * point_value if valid_size and spread is not None else None,
        gross(SLIPPAGE_POINTS), reason,
    )

