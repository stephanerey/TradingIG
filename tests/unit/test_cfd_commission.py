from decimal import Decimal

import pytest

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.products import AssetClass
from trading_ig_assistant.services.cfd_commission import (
    IG_FR_CFD_FEE_SOURCE_URL,
    resolve_cash_cfd_fee,
)


def _resolve(configured=None, **changes):
    facts = {
        "environment": IGEnvironment.DEMO,
        "account_currency": "EUR",
        "contract_currency": "EUR",
        "asset_class": AssetClass.INDICES,
        "expiry": "-",
        "exact_followed_contract": True,
        "size": Decimal("0.5"),
        "point_value": Decimal(1),
        "prices": (Decimal("8230.1"), Decimal("8232.6"), Decimal("8227.04")),
    }
    return resolve_cash_cfd_fee(configured, **(facts | changes))


@pytest.mark.parametrize("asset_class", (AssetClass.INDICES, AssetClass.COMMODITIES))
def test_published_fee_uses_the_minimum_of_qualified_levels(asset_class):
    fee = _resolve(asset_class=asset_class, prices=(Decimal(600), Decimal(601)))
    assert fee.per_unit_per_side == Decimal(0)
    assert fee.source_url == IG_FR_CFD_FEE_SOURCE_URL
    assert fee.round_trip_for(Decimal("0.5")) == 0
    assert _resolve(asset_class=asset_class, prices=(Decimal("599.99"), Decimal(601))) is None


@pytest.mark.parametrize(("field", "value"), [
    ("environment", IGEnvironment.LIVE),
    ("account_currency", "GBP"),
    ("contract_currency", "USD"),
    ("asset_class", AssetClass.SHARES),
    ("expiry", "JUN-27"),
    ("standard_stop", False),
    ("exact_followed_contract", False),
    ("size", None),
    ("point_value", None),
    ("prices", ()),
])
def test_fee_stays_unknown_outside_the_published_scope(field, value):
    assert _resolve(**{field: value}) is None


@pytest.mark.parametrize("commission", (Decimal(0), Decimal("0.20")))
def test_configured_fee_takes_precedence(commission):
    fee = _resolve(commission)
    assert fee.per_unit_per_side == commission and fee.source_url is None
    assert fee.round_trip_for(Decimal("0.5")) == commission
