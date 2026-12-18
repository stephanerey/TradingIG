"""Read-only replay of public fields of the 18 Dec 2026 00:14 UTC DEMO catalogue."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_ig_verified_cfd import _account, _fixture

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoScopeError,
    cash_cfd_terms_from_market_details,
    demo_commodity_fee_kind,
    inspect_cfd_details,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.order_ticket import verified_terms
from trading_ig_assistant.app.qt_catalogue_controller import _merge_followed_details
from trading_ig_assistant.domain.instruments import MarketDetails

GOLD = "CS.D.CFEGOLD.CEF.IP"
IEN = "IX.D.NASDAQ.IEN.IP"
OIL = "EN.D.CL.FWE3.IP"
DEMO = IGEnvironment.DEMO
LIVE = IGEnvironment.LIVE

# No product names or credentials. All four were recorded in batch v2.
# The same fields were present in detail v3 for GOLD, IEN and OIL.
_FIELDS = {
    GOLD: ("CURRENCIES", "-", "USD", False, "1", 0.1, 1.0, 2, 3687.9, 3689.0),
    IEN: ("INDICES", "-", "USD", False, "1 Index Point", 0.2, 4.0, 1, 27178.7, 27181.2),
    OIL: ("COMMODITIES", "JAN-27", "EUR", True, "1 cent per barrel", 1.0, 6.0, 1, 8116.0, 8122.0),
    PILOT_EPIC: ("INDICES", "-", "EUR", True, "1 Index Point", 0.5, 8.0, 1, 8058.4, 8062.4),
}


def night_cfd_details(epic):
    kind, expiry, currency, default, meaning, minimum, stop, places, bid, ask = _FIELDS[epic]
    return {
        "instrument": {
            "epic": epic, "type": kind, "expiry": expiry, "unit": "CONTRACTS",
            "lotSize": 1.0, "contractSize": "1", "onePipMeans": meaning,
            "valueOfOnePip": "1.00", "stopsLimitsAllowed": True, "forceOpenAllowed": True,
            "currencies": [{"code": currency, "isDefault": default}],
        },
        "snapshot": {
            "bid": bid, "offer": ask, "decimalPlacesFactor": places, "scalingFactor": 1,
            "delayTime": 0, "marketStatus": "OFFLINE" if epic == PILOT_EPIC else "TRADEABLE",
            "updateTime": "00:14:34" if epic == OIL else "00:14:41",
        },
        "dealingRules": {
            "marketOrderPreference": "AVAILABLE_DEFAULT_OFF",
            "minDealSize": {"unit": "POINTS", "value": minimum},
            "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": stop},
            "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 75.0},
        },
    }


@pytest.mark.parametrize("environment", [DEMO, LIVE])
def test_exact_public_fields_in_catalogue_preserve_ig_type_and_currency(environment):
    now = datetime(2026, 12, 18, 0, 14, 43, tzinfo=UTC)
    account = SimpleNamespace(account_id="TEST", account_type="CFD", currency="EUR")
    job = SimpleNamespace(
        generation=1, received_at=now, summaries=(),
        connection=SimpleNamespace(
            adapter=None, environment=environment, current_account_id="TEST", accounts=(account,),
        ),
        details={epic: MarketDetails(epic, "", night_cfd_details(epic)) for epic in _FIELDS},
    )
    catalogue = _merge_followed_details(CatalogueVM(1, None, (), Availability.READY, now), job)
    assert len(catalogue.rows) == 4
    for row in catalogue.rows:
        kind, expiry, currency, _, _, minimum, *_ = _FIELDS[row.epic]
        assert row.instrument_type == kind
        assert row.status == ("OFFLINE" if row.epic == PILOT_EPIC else "TRADEABLE")
        terms = verified_terms(row)
        if environment is LIVE and row.epic != PILOT_EPIC:
            assert terms is None and row.cfd_issue
            continue
        assert terms and not row.cfd_issue and row.cfd_field is None
        assert terms == row.cfd_native.terms
        assert (terms.instrument_type, terms.currency, terms.expiry) == (kind, currency, expiry)
        assert terms.minimum_size == Decimal(str(minimum))
        assert terms.point_value == terms.scaling_factor == Decimal(1)
        if row.epic in (GOLD, IEN):
            assert not row.cfd_account.terms and row.cfd_account.detail == "not_offered"
        else:
            assert row.cfd_account.terms == terms
        assert demo_commodity_fee_kind(terms, environment) == {
            GOLD: "spot_gold", OIL: "oil_future",
        }.get(row.epic)
        assert demo_commodity_fee_kind(terms, LIVE) is None
        assert demo_commodity_fee_kind(replace(terms, point_value=Decimal(2)), DEMO) is None


@pytest.mark.parametrize("epic", [GOLD, IEN, OIL])
@pytest.mark.parametrize("manual", [False, True])
def test_exact_terms_and_preflight_reread_use_same_profile_without_sending(epic, manual):
    body = night_cfd_details(epic)
    changed = deepcopy(body)
    changed["snapshot"]["scalingFactor"] = 100
    expected = cash_cfd_terms_from_market_details(body, expected_epic=epic, environment=DEMO)
    assert expected
    assert cash_cfd_terms_from_market_details(body, expected_epic=epic) is None
    adapter, _, gateway = _fixture(_account(currency="EUR"), body, body, changed)
    scope = adapter.for_manual_cfd if manual else adapter.for_scanner_cfd
    scoped = scope(epic, currency=expected.currency, account_currency="EUR")
    assert scoped.cfd_contract == expected
    assert scoped.market(epic).epic == epic
    with pytest.raises(DemoScopeError):
        scoped.market(epic)
    assert [call[0] for call in gateway.calls] == ["GET"] * 4


@pytest.mark.parametrize("epic", [GOLD, IEN, OIL])
@pytest.mark.parametrize("field,value", [
    ("contractSize", "10"), ("lotSize", 2), ("valueOfOnePip", "2.00"),
    ("unit", "AMOUNT"), ("onePipMeans", "0.001"), ("expiry", "DEC-28"),
])
def test_changed_terms_never_gain_the_special_unit_or_usd_default(epic, field, value):
    body = night_cfd_details(epic)
    body["instrument"][field] = value
    assert inspect_cfd_details(body, expected_epic=epic, environment=DEMO).terms is None


@pytest.mark.parametrize("epic", [GOLD, IEN])
def test_no_currency_guess_on_mismatch_multiple_or_foreign_menus(epic):
    for currencies in (
        [{"code": "GBP", "isDefault": False}],
        [{"code": "USD", "isDefault": False}, {"code": "EUR", "isDefault": False}],
        [{"code": "USD", "isDefault": 0}],
    ):
        body = night_cfd_details(epic)
        body["instrument"]["currencies"] = currencies
        assert inspect_cfd_details(body, expected_epic=epic, environment=DEMO).terms is None
    other = "CS.D.TESTMETAL.CASH.IP" if epic == GOLD else "IX.D.NASDAQ.IFD.IP"
    body = night_cfd_details(epic)
    body["instrument"].update(epic=other, name="Spot Gold ($1)")
    assert inspect_cfd_details(body, expected_epic=other, environment=DEMO).terms is None
    assert inspect_cfd_details(body, expected_epic=epic, environment=DEMO).terms is None


@pytest.mark.parametrize("epic", [GOLD, IEN, OIL])
def test_profile_requires_consistent_explicit_per_currency_points(epic):
    body = night_cfd_details(epic)
    body["instrument"]["currencies"][0]["valueOfOnePip"] = 2
    result = inspect_cfd_details(body, expected_epic=epic, environment=DEMO)
    assert not result.terms
    assert result.field == "instrument.currencies[].valueOfOnePip"
    assert result.detail == "inconsistent"


def test_generic_unit_does_not_inherit_the_demo_commodity_tariff():
    body = night_cfd_details(GOLD)
    body["instrument"]["currencies"][0]["isDefault"] = True
    other = deepcopy(body)
    other["instrument"]["onePipMeans"] = "1 USD"
    generic = cash_cfd_terms_from_market_details(other, expected_epic=GOLD, environment=DEMO)
    assert generic and not demo_commodity_fee_kind(generic, DEMO)
    adapter, _, gateway = _fixture(_account(currency="EUR"), body, other)
    scoped = adapter.for_scanner_cfd(GOLD, currency="USD", account_currency="EUR")
    with pytest.raises(DemoScopeError):
        scoped.market(GOLD)
    assert [call[0] for call in gateway.calls] == ["GET"] * 3
