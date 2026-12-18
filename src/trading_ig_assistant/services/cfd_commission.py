"""Resolve explicit and published commission estimates for exact cash CFDs."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from trading_ig_assistant.adapters.ig_manual_demo import (
    VerifiedCfdContract,
    demo_commodity_fee_kind,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.products import AssetClass
from trading_ig_assistant.services.cfd_fx import CfdFxRate

IG_FR_CFD_FEE_SOURCE_URL = "https://www.ig.com/fr/frais-et-commissions"
_EXACT_FEE_SOURCES = {
    "spot_gold": "ig_fr_spot_gold_cfd_fee_per_unit_per_side",
    "oil_future": "ig_fr_light_crude_future_cfd_fee_per_unit_per_side",
}
_IG_FR_CFD_MINIMUM_NOTIONAL_EUR = Decimal(300)
_PUBLISHED_FEE_SOURCES = {
    AssetClass.INDICES: "ig_fr_cash_index_cfd_fee_per_unit_per_side",
    AssetClass.COMMODITIES: "ig_fr_cash_commodity_cfd_fee_per_unit_per_side",
}


@dataclass(frozen=True)
class CashCfdFee:
    per_unit_per_side: Decimal
    source: str
    source_url: str | None = None

    @property
    def minimum_notional(self) -> Decimal | None:
        if self.source in (*_PUBLISHED_FEE_SOURCES.values(), *_EXACT_FEE_SOURCES.values()):
            return _IG_FR_CFD_MINIMUM_NOTIONAL_EUR
        return None

    def round_trip_for(self, size: Decimal) -> Decimal:
        return self.per_unit_per_side * size * 2


def resolve_cash_cfd_fee(
    configured: Decimal | None, *, environment: IGEnvironment,
    account_currency: str | None, contract_currency: str | None,
    asset_class: AssetClass, expiry: str | None, exact_followed_contract: bool,
    size: Decimal | None, point_value: Decimal | None, prices: tuple[Decimal, ...],
    standard_stop: bool = True, fx_rate: CfdFxRate | None = None,
    contract: VerifiedCfdContract | None = None,
) -> CashCfdFee | None:
    """Use published zero commission only where IG France's conditions are attested."""
    if configured is not None:
        if not isinstance(configured, Decimal) or not configured.is_finite() or configured < 0:
            raise ValueError("a configured CFD commission must be finite and nonnegative")
        return CashCfdFee(configured, "manual_fee_per_unit_per_side")
    # Cash gold can be labelled CURRENCIES and the euro oil mini is a dated
    # future. Both use the French spread schedule only for verified DEMO terms.
    kind = demo_commodity_fee_kind(contract, environment)
    if contract is not None and (
        contract.currency != contract_currency or contract.expiry != expiry
        or contract.point_value != point_value
        or contract.instrument_type == "CURRENCIES" and kind != "spot_gold"
    ):
        return None
    source = _EXACT_FEE_SOURCES[kind] if kind else _PUBLISHED_FEE_SOURCES.get(asset_class)
    if (
        environment is not IGEnvironment.DEMO or not exact_followed_contract or not standard_stop
        or account_currency != "EUR" or (expiry not in {"-", "DFB"} and kind != "oil_future")
        or source is None or not prices or not all(_positive(value) for value in (
            size, point_value, *prices,
        ))
    ):
        return None
    assert size is not None and point_value is not None
    notional = min(prices) * size * point_value
    if contract_currency != account_currency:
        if (
            fx_rate is None or fx_rate.account_currency != account_currency
            or fx_rate.contract_currency != contract_currency
        ):
            return None
        notional = fx_rate.minimum_notional(notional)
    if notional < _IG_FR_CFD_MINIMUM_NOTIONAL_EUR:
        return None
    return CashCfdFee(Decimal(0), source, IG_FR_CFD_FEE_SOURCE_URL)


def _positive(value: Decimal | None) -> bool:
    return isinstance(value, Decimal) and value.is_finite() and value > 0
