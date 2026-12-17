"""Portfolio limits evaluated against an attested broker account snapshot."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_CURRENCY,
    PILOT_EPIC,
    PILOT_EXPIRY,
    DemoPosition,
    DemoWorkingOrder,
    VerifiedCfdContract,
)
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    ExposureLimitKind,
)
from trading_ig_assistant.services.cfd_fx import CfdFxRate

# The attested France 40 CFD pilot is denominated at EUR 1 per point and contract.
_PILOT_POINT_VALUE = Decimal("1")


@dataclass(frozen=True)
class ExposureCheck:
    allowed: bool
    reason: str | None
    current_amount: Decimal | None
    current_count: int | None


@dataclass(frozen=True)
class ExposureValuation:
    contract: VerifiedCfdContract
    mark: Decimal
    fx_rate: CfdFxRate | None = None

    def amount(self, exposure: DemoPosition | DemoWorkingOrder, currency: str) -> Decimal | None:
        contract = self.contract
        if (
            exposure.epic != contract.epic or exposure.expiry != contract.expiry
            or exposure.instrument_type != contract.instrument_type
            or exposure.currency != contract.currency
            or not all(_positive(value) for value in (
                self.mark, exposure.size, exposure.level, contract.point_value,
            ))
            or isinstance(exposure, DemoPosition)
            and exposure.contract_size != contract.contract_size
        ):
            return None
        notional = exposure.size * contract.point_value * max(exposure.level, self.mark)
        if currency == contract.currency:
            return notional
        fx = self.fx_rate
        if not fx or fx.account_currency != currency or fx.contract_currency != contract.currency:
            return None
        return fx.notional(notional)


def pilot_notional(
    size: Decimal, level: Decimal, *, mark: Decimal | None = None,
) -> Decimal | None:
    """Value a France 40 pilot exposure at the greater of its level and attested mark."""
    if not _positive(size) or not _positive(level) or (mark is not None and not _positive(mark)):
        return None
    return size * _PILOT_POINT_VALUE * (level if mark is None else max(level, mark))


def check_opening_exposure(
    preferences: AccountTradingPreferences,
    *,
    currency: str,
    positions: Sequence[DemoPosition] | None,
    working_orders: Sequence[DemoWorkingOrder] | None,
    unresolved_count: int,
    new_exposure: Decimal | None,
    mark: Decimal | None = None,
    valuations: Mapping[str, ExposureValuation] | None = None,
) -> ExposureCheck:
    """Count pending openings with open positions and veto unresolved submissions."""
    if positions is None or working_orders is None:
        return ExposureCheck(False, "exposure_unavailable", None, None)

    current_count = len(positions) + len(working_orders)
    if unresolved_count:
        return ExposureCheck(False, "exposure_unresolved", None, current_count + unresolved_count)

    if preferences.limit_kind is ExposureLimitKind.POSITIONS:
        allowed = current_count < preferences.max_positions
        return ExposureCheck(allowed, None if allowed else "position_cap", None, current_count)

    if not _positive(new_exposure) or (valuations is None and currency != PILOT_CURRENCY):
        return ExposureCheck(False, "exposure_unavailable", None, current_count)

    current_amount = Decimal(0)
    for exposure in (*positions, *working_orders):
        if valuations is None:
            amount = _verified_notional(exposure, mark)
        else:
            valuation = valuations.get(exposure.epic)
            amount = valuation.amount(exposure, currency) if valuation is not None else None
        if amount is None:
            return ExposureCheck(False, "exposure_unavailable", None, current_count)
        current_amount += amount

    assert preferences.max_amount is not None and new_exposure is not None
    allowed = current_amount + new_exposure <= preferences.max_amount
    return ExposureCheck(
        allowed,
        None if allowed else "amount_cap",
        current_amount,
        current_count,
    )


def _verified_notional(
    exposure: DemoPosition | DemoWorkingOrder, mark: Decimal | None,
) -> Decimal | None:
    if (
        exposure.epic != PILOT_EPIC
        or exposure.expiry != PILOT_EXPIRY
        or exposure.currency != PILOT_CURRENCY
        or exposure.instrument_type != "INDICES"
        or isinstance(exposure, DemoPosition) and exposure.contract_size != _PILOT_POINT_VALUE
    ):
        return None
    return pilot_notional(exposure.size, exposure.level, mark=mark)


def _positive(value: Decimal | None) -> bool:
    return isinstance(value, Decimal) and value.is_finite() and value > 0
