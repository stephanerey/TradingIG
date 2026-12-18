"""Public catalogue fields and synthetic PRICE levels. No network or broker adapter."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.cfd_fx_quote import (
    EUR_USD_EPIC,
    EurUsdScale,
    eur_usd_scale,
    fx_pair,
    fx_scale,
)
from trading_ig_assistant.domain.instruments import MarketDetails
from trading_ig_assistant.services.manual_demo_execution import DemoQuote

NOW = datetime(2026, 12, 17, tzinfo=UTC)


def _details(
    epic="CS.D.EURGBP.CFD.IP", name="EUR/GBP", pip="0.0001 GBP per EUR",
    factor=10000, bid="0.84651", ask="0.84662",
):
    return MarketDetails(epic, name, {
        "instrument": {
            "epic": epic, "name": name, "type": "CURRENCIES", "expiry": "-", "onePipMeans": pip,
        },
        "snapshot": {
            "bid": str(D(bid) * factor), "offer": str(D(ask) * factor),
            "scalingFactor": factor, "delayTime": 0, "marketStatus": "TRADEABLE",
        },
    })


@pytest.mark.parametrize(("epic", "name", "pip", "factor", "bid", "ask", "expected"), [
    (EUR_USD_EPIC, "EUR/USD", "0.0001 USD per EUR", 10000, "1.034", "1.035", ("EUR", "USD")),
    ("CS.D.GBPUSD.CFD.IP", "GBP/USD", "0.00010 US$/GBP", 1, "1.21", "1.22", ("GBP", "USD")),
    ("CS.D.EURGBP.CFD.IP", "EUR / GBP", "0.0001 £", 10000, "0.845", "0.846", ("EUR", "GBP")),
    ("CS.D.USDCAD.MINI.IP", "USD/CAD (Mini)", "0.0001 CAD", 1, "1.31", "1.32", ("USD", "CAD")),
    ("CS.D.USDJPY.CFD.IP", "USD/JPY", "0.01 JPY/USD", 100, "150.21", "150.23", ("USD", "JPY")),
    ("CS.D.EURJPY.CEF.IP", "EUR/JPY", "0.010 ¥", 1, "162.21", "162.23", ("EUR", "JPY")),
    ("CS.D.AUDCHF.CFD.IP", "AUDCHF", "0.0001", 10000, "0.57", "0.58", ("AUD", "CHF")),
])
def test_exact_pair_attested_in_order_without_changing_bid_ask_or_times(
    epic, name, pip, factor, bid, ask, expected,
):
    assert fx_pair(epic) == expected
    details = _details(epic, name, pip, factor, bid, ask)
    scale = fx_scale(details)
    assert (scale.base, scale.counter) == expected
    assert scale.factor == factor
    price = DemoQuote(D(bid) * factor, D(ask) * factor, NOW, NOW)
    assert scale.normalized(price) == DemoQuote(D(bid), D(ask), NOW, NOW)
    if epic == EUR_USD_EPIC:
        assert eur_usd_scale(details) == EurUsdScale(D(factor), 4)
    else:
        assert eur_usd_scale(details) is None


@pytest.mark.parametrize("epic", [
    "IX.D.EURGBP.CFD.IP", "CS.D.EURGBP.CFD.IP.extra", "CS.D.EUREUR.CFD.IP",
    "CS.D.EURGBP.IP", "CS.D.EURGBP..IP", "CS.D.EURGBP1.CFD.IP", "", None,
])
def test_non_pair_or_inexact_epic_is_not_a_candidate(epic):
    assert fx_pair(epic) is None


@pytest.mark.parametrize("change", [
    {"name": "GBP/EUR"}, {"name": "EUR/USD"}, {"name": "EUR/GBP Weekend"},
    {"name": "EUR/GBP Barrier"}, {"instrumentName": "EUR/JPY"},
    {"epic": "CS.D.EURGBP.MINI.IP"}, {"type": "INDICES"}, {"expiry": "DEC-28"},
    {"onePipMeans": "0.01 GBP"}, {"onePipMeans": "0.0001 EUR per GBP"},
    {"onePipMeans": "0.0001 GBP per USD"}, {"onePipMeans": "0.0001 $"},
    {"onePipMeans": "0.0001 GBP times two"}, {"onePipMeans": None},
])
def test_candidate_alone_is_never_proof_of_identity_units_or_direction(change):
    details = _details()
    details.raw["instrument"].update(change)
    assert fx_scale(details) is None


def test_all_available_epic_and_name_fields_must_agree():
    details = _details()
    assert fx_scale(replace(details, instrument_name="GBP/EUR")) is None
    assert fx_scale(replace(details, epic="CS.D.EURGBP.MINI.IP")) is None
    details.raw["epic"] = "CS.D.EURGBP.MINI.IP"
    assert fx_scale(details) is None


@pytest.mark.parametrize("change", [
    {"bid": "NaN"}, {"offer": "Infinity"}, {"offer": "0"}, {"bid": None}, {"offer": "123"},
    {"delayTime": True}, {"delayTime": "0"}, {"delayTime": None}, {"delayTime": 1},
    {"marketStatus": "SUSPENDED"}, {"marketStatus": "CLOSED"}, {"marketStatus": None},
    {"scalingFactor": 100}, {"scalingFactor": 1}, {"scalingFactor": "Infinity"},
])
def test_unqualified_rest_price_or_scale_never_provides_evidence(change):
    details = _details()
    details.raw["snapshot"].update(change)
    assert fx_scale(details) is None


@pytest.mark.parametrize(("bid", "offer"), [
    ("0.84", "0.85"), ("NaN", "8466"), ("8465", "Infinity"), ("8465", "8464"), ("0", "8466"),
])
def test_wrong_feed_units_or_invalid_live_price_are_rejected(bid, offer):
    scale = fx_scale(_details())
    assert scale.normalized(DemoQuote(D(bid), D(offer), NOW, NOW)) is None


def test_wrong_yen_pip_or_factor_cannot_move_price_two_decimal_places():
    details = _details("CS.D.USDJPY.CFD.IP", "USD/JPY", "0.01 JPY", 100, "151", "152")
    assert fx_scale(details).normalized(DemoQuote(D(151), D(152), NOW, NOW)) is None
    details.raw["snapshot"]["scalingFactor"] = 1
    assert fx_scale(details) is None
    details.raw["snapshot"]["scalingFactor"] = 100
    details.raw["instrument"]["onePipMeans"] = "0.0001 JPY"
    assert fx_scale(details) is None


def _night_eur_usd():
    """Public v3 fields observed 2026-12-18 at 00:14 UTC, kept at their original types."""
    return MarketDetails(EUR_USD_EPIC, "EUR/USD ", {
        "instrument": {
            "epic": EUR_USD_EPIC, "name": "EUR/USD ", "expiry": "-", "type": "CURRENCIES",
            "unit": "CONTRACTS", "contractSize": "100000", "lotSize": 10.0,
            "onePipMeans": "0.0001 USD/EUR", "valueOfOnePip": "10.00",
            "currencies": [{"code": "USD", "isDefault": False}],
        },
        "snapshot": {
            "bid": 1.07242, "offer": 1.07255, "decimalPlacesFactor": 5, "scalingFactor": 10000,
            "marketStatus": "TRADEABLE", "delayTime": 0,
        },
    })


def test_demo_public_eur_usd_pip_multiplier_does_not_scale_currency_quotes_twice():
    details = _night_eur_usd()
    assert fx_scale(details) is None
    assert fx_scale(details, environment=IGEnvironment.LIVE) is None
    scale = eur_usd_scale(details, environment=IGEnvironment.DEMO)
    assert scale.factor == 1
    fresh = DemoQuote(D("1.07244"), D("1.07259"), NOW, NOW)
    assert scale.normalized(fresh) == fresh
    for prices in (("10724.4", "10725.9"), ("1.07244", "10725.9"), ("1.072443", "1.07259")):
        assert scale.normalized(DemoQuote(*map(D, prices), NOW, NOW)) is None


@pytest.mark.parametrize("section,change", [
    ("instrument", {"onePipMeans": "0.0001"}),
    ("instrument", {"onePipMeans": "0.0001 EUR/USD"}),
    ("instrument", {"unit": "SHARES"}),
    ("instrument", {"currencies": [{"code": "EUR"}]}),
    ("instrument", {"contractSize": "10000"}),
    ("instrument", {"valueOfOnePip": "1.00"}),
    ("snapshot", {"scalingFactor": 100}),
    ("snapshot", {"decimalPlacesFactor": 4}),
    ("snapshot", {"decimalPlacesFactor": None}),
    ("snapshot", {"offer": 10725.5}),
    ("snapshot", {"bid": 1.072421}),
    ("snapshot", {"delayTime": 1}),
    ("snapshot", {"marketStatus": "EDITS_ONLY"}),
])
def test_unproven_decimal_fx_convention_is_not_used_even_in_demo(section, change):
    details = _night_eur_usd()
    details.raw[section].update(change)
    assert fx_scale(details, environment=IGEnvironment.DEMO) is None
