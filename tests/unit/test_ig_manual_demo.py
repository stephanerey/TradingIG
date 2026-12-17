"""Exercise the exact manual IG wire contracts entirely offline."""

from __future__ import annotations

import io
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.message import Message
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPSHandler, ProxyHandler
from urllib.response import addinfourl

import pytest

from trading_ig_assistant.adapters import ig_rest
from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoDayLedger,
    DemoPreflightError,
    DemoProtocolError,
    DemoScopeError,
    IGManualDemoAdapter,
    IGManualLiveAdapter,
    cash_cfd_terms_from_market_details,
)
from trading_ig_assistant.adapters.ig_rest import (
    IG_DEMO_BASE_URL,
    IG_LIVE_BASE_URL,
    HttpResponse,
    IGRestAdapter,
    IGSession,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import (
    DemoQuote,
    ManualDemoExecution,
    ManualDemoNotSentError,
)

ACCOUNT = "TEST-DEMO-CFD"
DEAL = "TEST-PRIVATE-DEAL"
REFERENCE = "TEST-PRIVATE-REFERENCE"
NOW = datetime(2026, 12, 8, 11, 0, 0, 125000, tzinfo=UTC)
START = datetime(2026, 12, 7, 23, tzinfo=UTC)


class FakeHttp:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def request(self, method, url, *, headers, json_body, timeout):
        self.calls.append((method, url, headers, json_body))
        result = next(self.responses)
        return result if isinstance(result, HttpResponse) else HttpResponse(200, {}, result)


def _rest(http, *, environment=IGEnvironment.DEMO, adapter_class=IGRestAdapter):
    instance = adapter_class(environment, http_client=http)
    instance._session = IGSession("synthetic-cst", "synthetic-token", ACCOUNT)
    return instance


def _adapter(*responses):
    http = FakeHttp(*responses)
    return IGManualDemoAdapter(_rest(http), ACCOUNT), http


def _server_session(account=ACCOUNT, currency="EUR"):
    return {"accountId": account, "currency": currency}


def _position_body(direction="BUY", **changes):
    return {
        "market": {
            "epic": PILOT_EPIC,
            "instrumentType": "INDICES",
            "marketStatus": "TRADEABLE",
            "expiry": "-",
        },
        "position": {
            "dealId": DEAL,
            "dealReference": REFERENCE,
            "direction": direction,
            "currency": "EUR",
            "contractSize": 1,
            "level": 8170,
            "size": 0.5,
            "controlledRisk": False,
            "stopLevel": 8160 if direction == "BUY" else 8180,
            "limitLevel": 8190 if direction == "BUY" else 8150,
            "trailingStep": None,
            "trailingStopDistance": None,
            **changes,
        },
    }


def _market_body():
    return {
        "instrument": {
            "epic": PILOT_EPIC,
            "expiry": "-",
            "type": "INDICES",
            "currencies": [{"code": "EUR"}],
            "lotSize": 1,
            "contractSize": "1",
            "valueOfOnePip": "1",
            "onePipMeans": "1 Index Point",
            "forceOpenAllowed": True,
            "stopsLimitsAllowed": True,
        },
        "snapshot": {
            "bid": 8170,
            "offer": 8171,
            "delayTime": 0,
            "updateTime": "11:00:00",
            "marketStatus": "TRADEABLE",
            "scalingFactor": 1,
            "decimalPlacesFactor": 1,
        },
        "dealingRules": {
            "marketOrderPreference": "AVAILABLE_DEFAULT_OFF",
            "minDealSize": {"unit": "POINTS", "value": 0.5},
            "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": 4},
            "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 75},
        },
    }


def test_read_only_cash_terms_use_native_broker_metadata_before_catalogue_enrichment():
    body = _market_body()
    body["instrument"].update(
        unit="CONTRACTS",
        type="SHARES",
        currencies=[{"code": "EUR", "isDefault": False}, {"code": "USD", "isDefault": True}],
    )
    terms = cash_cfd_terms_from_market_details(body, expected_epic=PILOT_EPIC)
    assert terms is not None and (terms.currency, terms.instrument_type) == ("USD", "SHARES")
    assert cash_cfd_terms_from_market_details(body, expected_epic="IX.D.DIFFERENT.IP") is None
    body["instrument"]["currencies"][0]["isDefault"] = True
    assert cash_cfd_terms_from_market_details(body, expected_epic=PILOT_EPIC) is None


def test_read_only_cash_terms_accept_prequalified_pilot_unit_only_if_terms_match():
    body = _market_body()
    terms = cash_cfd_terms_from_market_details(body, expected_epic=PILOT_EPIC)
    assert terms is not None and terms.currency == "EUR" and terms.point_value == Decimal(1)
    assert terms.minimum_size == Decimal("0.5")
    body["instrument"]["valueOfOnePip"] = "2"
    assert cash_cfd_terms_from_market_details(body, expected_epic=PILOT_EPIC) is None
    body["instrument"]["valueOfOnePip"] = "1"
    generic_epic = "IX.D.ANOTHER.IP"
    body["instrument"]["epic"] = generic_epic
    assert cash_cfd_terms_from_market_details(body, expected_epic=generic_epic) is None


def _open(adapter, **overrides):
    values = {
        "epic": PILOT_EPIC,
        "expiry": "-",
        "currency": "EUR",
        "direction": OrderDirection.BUY,
        "size": Decimal("0.5"),
        "stop_distance": Decimal("6.25"),
        "deal_reference": REFERENCE,
    }
    return adapter.open_position(**(values | overrides))


@pytest.mark.parametrize("direction", list(OrderDirection))
def test_open_uses_exact_demo_v2_payload_and_attested_account(direction):
    adapter, http = _adapter(_server_session(), {"dealReference": REFERENCE})

    assert _open(adapter, direction=direction) == REFERENCE
    assert [(method, url, headers["VERSION"]) for method, url, headers, _ in http.calls] == [
        ("GET", f"{IG_DEMO_BASE_URL}/session", "1"),
        ("POST", f"{IG_DEMO_BASE_URL}/positions/otc", "2"),
    ]
    assert all(call[2]["X-SECURITY-TOKEN"] == "synthetic-token" for call in http.calls)
    assert http.calls[-1][-1] == {
        "currencyCode": "EUR",
        "dealReference": REFERENCE,
        "direction": direction.value,
        "epic": PILOT_EPIC,
        "expiry": "-",
        "forceOpen": True,
        "guaranteedStop": False,
        "orderType": "MARKET",
        "size": 0.5,
        "stopDistance": 6.25,
        "timeInForce": "FILL_OR_KILL",
        "trailingStop": False,
    }


@pytest.mark.parametrize("direction", list(OrderDirection))
def test_open_attaches_take_profit_as_limit_distance_to_market_order(direction):
    adapter, http = _adapter(_server_session(), {"dealReference": REFERENCE})

    assert _open(adapter, direction=direction, limit_distance=Decimal("12.75")) == REFERENCE

    _, _, _, body = http.calls[-1]
    assert body["limitDistance"] == 12.75
    assert body["direction"] == direction.value
    assert body["stopDistance"] == 6.25
    assert body["forceOpen"] is True
    assert body["orderType"] == "MARKET"
    assert "limitLevel" not in body
    assert "level" not in body


def test_rejects_live_unexpected_endpoint_and_account_without_http():
    class UnexpectedEndpoint(IGRestAdapter):
        @property
        def base_url(self):
            return IG_LIVE_BASE_URL

    http = FakeHttp()
    for rest, account in (
        (_rest(http, environment=IGEnvironment.LIVE), ACCOUNT),
        (_rest(http, environment="demo"), ACCOUNT),
        (_rest(http, adapter_class=UnexpectedEndpoint), ACCOUNT),
        (_rest(http), "OTHER-ACCOUNT"),
        (IGRestAdapter(http_client=http), ACCOUNT),
    ):
        with pytest.raises(DemoScopeError):
            IGManualDemoAdapter(rest, account)
    assert http.calls == []


def test_rejects_replaced_session_for_same_account():
    http = FakeHttp()
    rest = _rest(http)
    adapter = IGManualDemoAdapter(rest, ACCOUNT)
    rest._session = IGSession("other-cst", "other-token", ACCOUNT)

    with pytest.raises(DemoScopeError):
        adapter.positions()

    assert http.calls == []


@pytest.mark.parametrize("session", [_server_session("OTHER"), _server_session(currency="USD"), {}])
def test_server_scope_mismatch_prevents_write(session):
    adapter, http = _adapter(session)

    with pytest.raises(DemoPreflightError):
        _open(adapter)

    assert [call[:2] for call in http.calls] == [("GET", f"{IG_DEMO_BASE_URL}/session")]


def test_pre_send_guard_runs_after_attestation_without_mutating_when_it_raises():
    adapter, http = _adapter(_server_session())
    failure = RuntimeError("risk checks changed")

    def reject():
        assert [call[:2] for call in http.calls] == [("GET", f"{IG_DEMO_BASE_URL}/session")]
        raise failure

    with pytest.raises(RuntimeError) as error:
        _open(adapter, before_send=reject)

    assert error.value is failure
    assert len(http.calls) == 1


def test_transport_distinguishes_preflight_and_post_submission_errors():
    unavailable = HttpResponse(503, {}, {})
    adapter, http = _adapter(unavailable, _server_session(), unavailable)

    with pytest.raises(DemoPreflightError):
        _open(adapter)
    with pytest.raises(DemoProtocolError):
        _open(adapter)
    assert [call[0] for call in http.calls] == ["GET", "GET", "POST"]


@pytest.mark.parametrize(
    "changes",
    [
        {"epic": "IX.D.WRONG.IFD.IP"},
        {"expiry": "DFB"},
        {"currency": "GBP"},
        {"size": Decimal("0.0000000000001")},
        {"size": Decimal("1")},
        {"size": Decimal("NaN")},
        {"stop_distance": Decimal("1.234567890123456789")},
        {"stop_distance": Decimal(0)},
        {"limit_distance": Decimal("NaN")},
        {"limit_distance": Decimal("0")},
        {"limit_distance": Decimal("-6")},
        {"limit_distance": Decimal("1.234567890123456789")},
    ],
)
def test_open_rejects_out_of_scope_or_inexact_values_without_http(changes):
    adapter, http = _adapter()

    with pytest.raises(DemoScopeError):
        _open(adapter, **changes)

    assert http.calls == []


def test_open_ack_must_match_caller_reference_without_retry():
    adapter, http = _adapter(_server_session(), {"dealReference": "OTHER-DEAL-REF"})

    with pytest.raises(DemoProtocolError, match="acknowledgement") as error:
        _open(adapter)

    assert len(http.calls) == 2
    assert "OTHER-DEAL-REF" not in str(error.value)


@pytest.mark.parametrize("side, expected_close", [("BUY", "SELL"), ("SELL", "BUY")])
def test_tighten_preserves_limit_and_close_targets_the_same_position(side, expected_close):
    adapter, http = _adapter(
        {"positions": [_position_body(side)]},
        _server_session(),
        {"dealReference": "AMEND"},
        _server_session(),
        {"dealReference": "CLOSE"},
    )
    (position,) = adapter.positions()

    assert DEAL not in repr(position)
    assert REFERENCE not in repr(position)
    assert adapter.tighten_stop(position, Decimal(8171)) == "AMEND"
    assert adapter.close_position(position) == "CLOSE"

    method, url, headers, body = http.calls[2]
    assert (method, url, headers["VERSION"]) == (
        "PUT",
        f"{IG_DEMO_BASE_URL}/positions/otc/{DEAL}",
        "2",
    )
    assert body == {
        "guaranteedStop": False,
        "stopLevel": 8171.0,
        "trailingStop": False,
        "limitLevel": float(position.limit_level),
    }
    method, url, headers, body = http.calls[4]
    assert (method, url, headers["VERSION"], headers["_method"]) == (
        "POST",
        f"{IG_DEMO_BASE_URL}/positions/otc",
        "1",
        "DELETE",
    )
    assert body == {
        "dealId": DEAL,
        "direction": expected_close,
        "orderType": "MARKET",
        "size": 0.5,
        "timeInForce": "FILL_OR_KILL",
    }


def test_tighten_rejects_unsupported_or_loosened_protection():
    adapter, http = _adapter({"positions": [_position_body()]})
    (position,) = adapter.positions()

    for unsupported in (
        replace(position, trailing=True),
        replace(position, controlled_risk=True),
        replace(position, stop_level=None),
        position,
    ):
        with pytest.raises(DemoScopeError):
            adapter.tighten_stop(unsupported, Decimal(8155 if unsupported is position else 8171))

    assert len(http.calls) == 1


def test_stop_and_close_reject_size_outside_the_pilot_without_http():
    adapter, http = _adapter({"positions": [_position_body(size=1)]})
    (position,) = adapter.positions()

    with pytest.raises(DemoScopeError):
        adapter.tighten_stop(position, Decimal(8171))
    with pytest.raises(DemoScopeError):
        adapter.close_position(position)

    assert len(http.calls) == 1


def test_account_and_market_rules_are_typed():
    adapter, http = _adapter(
        {
            "accounts": [
                {
                    "accountId": ACCOUNT,
                    "accountName": "Test",
                    "accountType": "CFD",
                    "currency": "EUR",
                    "preferred": True,
                    "status": "ENABLED",
                    "balance": {"balance": 1000, "available": 990},
                }
            ]
        },
        _market_body(),
    )
    (account,) = adapter.accounts()
    market = adapter.market(PILOT_EPIC)

    assert account.currency == "EUR" and account.available == 990
    assert account.raw == {"status": "ENABLED"}
    assert market.min_size == Decimal("0.5") and market.min_stop.value == 4
    assert market.max_stop.unit == "PERCENTAGE" and market.market_order_allowed
    assert market.scaling_factor == 1 and market.decimal_places == 1
    assert http.calls[1][2]["VERSION"] == "3"


@pytest.mark.parametrize(
    "key", ["minDealSize", "minNormalStopOrLimitDistance", "maxStopOrLimitDistance"]
)
def test_missing_market_rules_are_rejected(key):
    market = _market_body()
    del market["dealingRules"][key]
    adapter, _ = _adapter(market)

    with pytest.raises(DemoProtocolError):
        adapter.market(PILOT_EPIC)


def test_confirms_exact_reference_and_exposes_position_readback_without_raw_repr():
    confirmation = {
        "dealReference": REFERENCE,
        "dealId": "CLOSE-REF",
        "dealStatus": "ACCEPTED",
        "status": "CLOSED",
        "direction": "SELL",
        "epic": PILOT_EPIC,
        "size": 0.5,
        "level": 8170,
        "stopLevel": None,
        "affectedDeals": [{"dealId": DEAL, "status": "FULLY_CLOSED"}],
    }
    adapter, http = _adapter(
        confirmation, {"positions": []}, confirmation | {"dealReference": None}
    )

    result = adapter.confirmation(REFERENCE)
    assert result.affected_deals == ((DEAL, "FULLY_CLOSED"),)
    assert result.limit_level is None
    assert adapter.positions() == ()
    assert all(value not in repr(result) for value in (DEAL, REFERENCE, "CLOSE-REF"))
    assert http.calls[0][1] == f"{IG_DEMO_BASE_URL}/confirms/{REFERENCE}"
    with pytest.raises(DemoProtocolError, match="reference"):
        adapter.confirmation(REFERENCE)


def test_confirmation_preserves_exact_take_profit_level_and_rejects_invalid_level():
    confirmation = {
        "dealReference": REFERENCE,
        "dealId": DEAL,
        "dealStatus": "ACCEPTED",
        "status": "OPEN",
        "level": Decimal("8171.25"),
        "stopLevel": Decimal("8165"),
        "limitLevel": Decimal("8184.00"),
        "affectedDeals": [{"dealId": DEAL, "status": "OPENED"}],
    }
    adapter, _ = _adapter(confirmation, confirmation | {"limitLevel": 0})

    result = adapter.confirmation(REFERENCE)
    assert result.limit_level == Decimal("8184.00")
    assert result.stop_level == Decimal("8165")
    with pytest.raises(DemoProtocolError, match="non-positive"):
        adapter.confirmation(REFERENCE)


def test_confirmation_preserves_unknown_effect_reason_for_reconciliation():
    adapter, _ = _adapter(
        {
            "dealReference": REFERENCE,
            "dealStatus": "REJECTED",
            "reason": "UNKNOWN",
        }
    )

    assert adapter.confirmation(REFERENCE).reason == "UNKNOWN"


@pytest.mark.parametrize(
    "body",
    [
        {"positions": []},
        {"workingOrders": None},
        {"workingOrders": [], "working-orders": []},
        {"workingOrders": [{}]},
        {"workingOrders": [{"workingOrderData": {}}]},
        {"workingOrders": [{"workingOrderData": {"dealId": ""}}]},
        {
            "workingOrders": [
                {"workingOrderData": {"dealId": DEAL}},
                {"workingOrderData": {"dealId": DEAL}},
            ]
        },
    ],
)
def test_malformed_working_orders_do_not_attest_exposure(body):
    adapter, _ = _adapter(body)

    with pytest.raises(DemoProtocolError):
        adapter.has_working_orders()


@pytest.mark.parametrize("key", ["workingOrders", "working-orders"])
def test_working_orders_exact_read_endpoint(key):
    adapter, http = _adapter({key: []}, {key: [{"workingOrderData": {"dealId": DEAL}}]})

    assert not adapter.has_working_orders()
    assert adapter.has_working_orders()
    assert http.calls[0][1] == f"{IG_DEMO_BASE_URL}/workingorders"
    assert http.calls[0][2]["VERSION"] == "2"


def _working_order(*, expiration: str | None = None):
    return {
        "workingOrderData": {
            "dealId": DEAL,
            "direction": "BUY",
            "epic": PILOT_EPIC,
            "orderSize": "0.5",
            "currencyCode": "EUR",
            "orderLevel": "7560.2",
            "orderType": "LIMIT",
            "stopDistance": "20",
            "limitDistance": "40",
            "timeInForce": "GOOD_TILL_CANCELLED" if expiration is None else "GOOD_TILL_DATE",
            "goodTillDateISO": expiration,
            "guaranteedStop": False,
            "dma": False,
        },
        "marketData": {"epic": PILOT_EPIC, "instrumentType": "INDICES", "expiry": "-"},
    }


def _new_working_order(**overrides):
    fields = {
        "epic": PILOT_EPIC,
        "direction": OrderDirection.BUY,
        "size": Decimal("0.5"),
        "order_type": "LIMIT",
        "level": Decimal("7560.2"),
        "stop_distance": Decimal("20"),
        "deal_reference": REFERENCE,
    }
    return fields | overrides


@pytest.mark.parametrize("expiration", [None, "2026-12-10T12:45", "2026-12-10T13:45:00+01:00"])
def test_working_orders_read_exact_epic_types_risks_and_expiration(expiration):
    adapter, _ = _adapter({"workingOrders": [_working_order(expiration=expiration)]})

    (order,) = adapter.working_orders()
    assert order.deal_id == DEAL and DEAL not in repr(order)
    assert order.epic == PILOT_EPIC and order.instrument_type == "INDICES" and order.expiry == "-"
    assert order.direction is OrderDirection.BUY and order.order_type == "LIMIT"
    assert order.currency == "EUR" and order.size == Decimal("0.5")
    assert order.level == Decimal("7560.2")
    assert (order.stop_distance, order.limit_distance) == (Decimal("20"), Decimal("40"))
    assert order.guaranteed_stop is False and order.dma is False
    expected_date = datetime(2026, 12, 10, 12, 45, tzinfo=UTC) if expiration else None
    assert order.good_till_date_utc == expected_date


@pytest.mark.parametrize(
    "fields",
    [
        {"epic": "NOT.THE.SAME"},
        {"orderType": "MARKET"},
        {"timeInForce": "GOOD_TILL_DATE"},
        {"goodTillDateISO": "2026-12-10T12:45"},
        {"orderLevel": "NaN"},
        {"guaranteedStop": None},
    ],
)
def test_malformed_working_order_counts_for_exposure_and_fails_detailed_read(fields):
    row = _working_order()
    row["workingOrderData"].update(fields)
    adapter, _ = _adapter({"workingOrders": [row]}, {"workingOrders": [row]})

    assert adapter.has_working_orders()
    with pytest.raises(DemoProtocolError):
        adapter.working_orders()


@pytest.mark.parametrize(
    ("body_fields", "time_in_force", "wire_date"),
    [
        ({}, "GOOD_TILL_CANCELLED", None),
        (
            {
                "direction": OrderDirection.SELL,
                "order_type": "STOP",
                "limit_distance": Decimal("40"),
                "good_till_date_utc": datetime(2026, 12, 10, 12, 45, tzinfo=UTC),
            },
            "GOOD_TILL_DATE",
            "2026/12/10 12:45:00",
        ),
    ],
)
def test_create_native_working_order_attests_demo_session_and_sends_exact_payload(
    body_fields, time_in_force, wire_date
):
    adapter, http = _adapter(
        {"accountId": ACCOUNT, "currency": "EUR"}, {"dealReference": REFERENCE},
    )
    before_send = []
    kwargs = _new_working_order(**body_fields)

    assert adapter.create_working_order(
        **kwargs, before_send=lambda: before_send.append(len(http.calls))
    ) == REFERENCE
    assert before_send == [1]
    method, url, headers, body = http.calls[-1]
    assert (method, url, headers["VERSION"]) == (
        "POST", f"{IG_DEMO_BASE_URL}/workingorders/otc", "2",
    )
    assert body == ({
        "epic": PILOT_EPIC,
        "expiry": "-",
        "currencyCode": "EUR",
        "type": kwargs["order_type"],
        "direction": kwargs["direction"].value,
        "size": 0.5,
        "level": 7560.2,
        "guaranteedStop": False,
        "forceOpen": True,
        "stopDistance": 20,
        "timeInForce": time_in_force,
        "dealReference": REFERENCE,
    } | ({"goodTillDate": wire_date, "limitDistance": 40} if wire_date else {}))


def test_update_and_delete_native_working_order_use_v2_and_preserve_expiry():
    adapter, http = _adapter(
        {"workingOrders": [_working_order(expiration="2026-12-10T12:45")]},
        {"accountId": ACCOUNT, "currency": "EUR"}, {"dealReference": REFERENCE},
        {"accountId": ACCOUNT, "currency": "EUR"}, {"dealReference": REFERENCE},
    )
    (order,) = adapter.working_orders()

    reference = adapter.update_working_order(
        order, level=Decimal("7559.1"), stop_distance=Decimal("10"), limit_distance=Decimal("45"),
    )
    assert reference == REFERENCE
    assert adapter.cancel_working_order(order) == REFERENCE
    action_path = f"{IG_DEMO_BASE_URL}/workingorders/otc/{DEAL}"
    assert http.calls[2][:3] == (
        "PUT", action_path,
        {
            "Accept": "application/json; charset=UTF-8",
            "VERSION": "2",
            "CST": "synthetic-cst",
            "X-SECURITY-TOKEN": "synthetic-token",
        },
    )
    assert http.calls[2][3] == {
        "goodTillDate": "2026/12/10 12:45:00",
        "guaranteedStop": False,
        "level": 7559.1,
        "stopDistance": 10,
        "limitDistance": 45,
        "timeInForce": "GOOD_TILL_DATE",
        "type": "LIMIT",
    }
    assert http.calls[4] == ("DELETE", action_path, http.calls[2][2], None)


def test_enabled_live_scope_attests_and_uses_only_exact_pilot_routes():
    attestation = _server_session()
    ack = {"dealReference": REFERENCE}
    http = FakeHttp(
        {"positions": [_position_body()]}, {"workingOrders": [_working_order()]},
        *[response for _ in range(7) for response in (attestation, ack)],
    )
    active = True
    rest = _rest(http, environment=IGEnvironment.LIVE)
    adapter = IGManualLiveAdapter(rest, ACCOUNT, authorize=lambda: active)
    (position,) = adapter.positions()
    (working_order,) = adapter.working_orders()
    calls_at_guard = []

    def guard():
        calls_at_guard.append(len(http.calls))

    _open(adapter, before_send=guard)
    adapter.tighten_stop(position, Decimal("8165"), before_send=guard)
    adapter.close_position(position, before_send=guard)
    for order_type in ("STOP", "LIMIT"):
        adapter.create_working_order(**_new_working_order(order_type=order_type), before_send=guard)
    adapter.update_working_order(
        working_order, level=Decimal("7559.1"), stop_distance=Decimal("10"),
        limit_distance=Decimal("45"), before_send=guard,
    )
    adapter.cancel_working_order(working_order, before_send=guard)

    assert calls_at_guard == [3, 5, 7, 9, 11, 13, 15]
    assert all(call[1].startswith(f"{IG_LIVE_BASE_URL}/") for call in http.calls)
    assert [
        (method, url.removeprefix(IG_LIVE_BASE_URL), headers["VERSION"])
        for method, url, headers, _ in http.calls[3::2]
    ] == [
        ("POST", "/positions/otc", "2"),
        ("PUT", f"/positions/otc/{DEAL}", "2"),
        ("POST", "/positions/otc", "1"),
        ("POST", "/workingorders/otc", "2"),
        ("POST", "/workingorders/otc", "2"),
        ("PUT", f"/workingorders/otc/{DEAL}", "2"),
        ("DELETE", f"/workingorders/otc/{DEAL}", "2"),
    ]
    assert http.calls[7][2]["_method"] == "DELETE"

    active = False
    with pytest.raises(DemoScopeError, match="authorization"):
        adapter.positions()
    assert len(http.calls) == 16


def test_live_adapter_refuses_missing_confirmation_and_mismatched_environment():
    http = FakeHttp()
    adapter = IGManualLiveAdapter(
        _rest(http, environment=IGEnvironment.LIVE), ACCOUNT, authorize=lambda: True
    )

    with pytest.raises(DemoPreflightError, match="confirmation guard"):
        _open(adapter)
    with pytest.raises(DemoScopeError, match="endpoint"):
        IGManualLiveAdapter(_rest(http), ACCOUNT, authorize=lambda: True)
    with pytest.raises(DemoScopeError, match="authorization"):
        IGManualLiveAdapter(
            _rest(http, environment=IGEnvironment.LIVE), ACCOUNT, authorize=lambda: False
        )
    assert http.calls == []


def test_live_stop_rereads_position_inside_the_attested_wire_preflight(tmp_path):
    account = {"accounts": [{
        "accountId": ACCOUNT, "accountName": "Test CFD", "accountType": "CFD", "currency": "EUR",
        "preferred": True, "status": "ENABLED", "balance": {},
    }]}
    unchanged = {"positions": [_position_body()]}
    changed = {"positions": [_position_body(stopLevel=8166)]}
    http = FakeHttp(
        account, unchanged, _market_body(), _market_body(), account, unchanged,
        _server_session(), changed,
    )
    broker = IGManualLiveAdapter(
        _rest(http, environment=IGEnvironment.LIVE), ACCOUNT, authorize=lambda: True,
    )
    store = SQLiteStore(tmp_path / "live-stop.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    execution = ManualDemoExecution(
        broker, ACCOUNT, journal,
        lambda: DemoQuote(Decimal("8170"), Decimal("8171"), NOW, NOW),
        now=lambda: NOW, environment=IGEnvironment.LIVE,
    )
    ticket = execution.prepare_stop(DEAL, "8165")
    with pytest.raises(ManualDemoNotSentError, match="changed"):
        execution.submit(ticket, openings_blocked=True)

    assert [
        (method, url.removeprefix(IG_LIVE_BASE_URL)) for method, url, _, _ in http.calls
    ] == [
        ("GET", "/accounts"), ("GET", "/positions"), ("GET", f"/markets/{PILOT_EPIC}"),
        ("GET", f"/markets/{PILOT_EPIC}"), ("GET", "/accounts"), ("GET", "/positions"),
        ("GET", "/session"), ("GET", "/positions"),
    ]
    assert [entry.event_type for entry in journal.list_events()] == [
        "ig_live_started", "ig_live_cancelled",
    ]


def test_working_order_requires_the_client_reference_in_the_broker_acknowledgement():
    adapter, http = _adapter(
        {"accountId": ACCOUNT, "currency": "EUR"}, {"dealReference": "DOES_NOT_MATCH"},
    )

    with pytest.raises(DemoProtocolError, match="acknowledgement"):
        adapter.create_working_order(**_new_working_order())
    assert [call[0] for call in http.calls] == ["GET", "POST"]


@pytest.mark.parametrize(
    "fields",
    [
        {"epic": "NON.PILOT.EPIC"},
        {"size": Decimal("1")},
        {"direction": "BUY"},
        {"order_type": "MARKET"},
        {"level": Decimal("NaN")},
        {"stop_distance": None},
        {"good_till_date_utc": datetime(2026, 12, 10, 12, 45)},
        {"good_till_date_utc": NOW},
    ],
)
def test_working_order_create_fails_before_network_for_unqualified_ticket(fields):
    adapter, http = _adapter()

    with pytest.raises(DemoScopeError):
        adapter.create_working_order(**_new_working_order(**fields))
    assert not http.calls


def test_working_order_mutations_reject_live_and_wrong_session_before_write():
    adapter, http = _adapter(
        {"workingOrders": [_working_order()]},
        {"accountId": "OTHER-DEMO", "currency": "EUR"},
    )
    (order,) = adapter.working_orders()

    with pytest.raises(DemoPreflightError):
        adapter.cancel_working_order(order)
    assert [call[0] for call in http.calls] == ["GET", "GET"]

    adapter._adapter.environment = IGEnvironment.LIVE
    with pytest.raises(DemoScopeError):
        adapter.create_working_order(**_new_working_order())
    with pytest.raises(DemoScopeError):
        adapter.update_working_order(
            order, level=order.level, stop_distance=Decimal("10"),
            limit_distance=order.limit_distance,
        )
    with pytest.raises(DemoScopeError):
        adapter.cancel_working_order(order)
    assert [call[0] for call in http.calls] == ["GET", "GET"]


def test_cannot_modify_non_pilot_order_or_remove_existing_protection():
    adapter, http = _adapter({"workingOrders": [_working_order()]})
    (order,) = adapter.working_orders()
    out_of_scope_fields = (
        {"guaranteed_stop": True}, {"dma": True}, {"instrument_type": "KNOCKOUTS_INDICES"},
    )
    for fields in out_of_scope_fields:
        with pytest.raises(DemoScopeError):
            adapter.cancel_working_order(replace(order, **fields))
    with pytest.raises(DemoProtocolError):
        adapter.cancel_working_order(replace(order, deal_id="../unsafe"))
    with pytest.raises(DemoScopeError):
        adapter.update_working_order(
            order, level=order.level, stop_distance=Decimal("21"),
            limit_distance=order.limit_distance,
        )
    with pytest.raises(DemoScopeError):
        adapter.update_working_order(
            order, level=order.level, stop_distance=Decimal("20"), limit_distance=None,
        )
    assert [call[0] for call in http.calls] == ["GET"]


def _transaction_body(*rows):
    return {
        "transactions": list(rows),
        "metadata": {
            "size": len(rows),
            "pageData": {
                "pageNumber": 1,
                "pageSize": 100,
                "totalPages": int(bool(rows)),
            },
        },
    }


def _transaction(**changes):
    return {
        "dateUtc": "2026-12-08T10:27:31.123Z",
        "openDateUtc": "2026-12-08T09:10:01",
        "reference": "test-1",
        "currency": "EUR",
        "transactionType": "DEAL",
        "cashTransaction": False,
        "profitAndLoss": "€-1,234.56",
        **changes,
    }


def _ledger(adapter):
    return adapter.daily_ledger(starts_at_utc=START, ends_at_utc=NOW, currency="EUR")


def test_bounded_daily_ledger_keeps_exact_money_and_flags_overnight_and_cash():
    adapter, http = _adapter(
        _transaction_body(
            _transaction(),
            _transaction(
                reference="test-2", openDateUtc="2026-12-07T22:00:00Z", profitAndLoss="+12.34"
            ),
            _transaction(reference="test-3", cashTransaction=True, transactionType="DEPOSIT"),
        )
    )

    assert _ledger(adapter) == DemoDayLedger(Decimal("-1222.22"), True, True, 3)
    method, url, headers, _ = http.calls[0]
    assert (method, urlsplit(url).path, headers["VERSION"]) == (
        "GET",
        "/gateway/deal/history/transactions",
        "2",
    )
    assert parse_qs(urlsplit(url).query) == {
        "type": ["ALL"],
        "from": ["2026-12-07T23:00:00"],
        "to": ["2026-12-08T11:00:00.125000"],
        "pageNumber": ["1"],
        "pageSize": ["100"],
    }


def test_daily_ledger_accepts_attested_french_demo_trade():
    closed_trade = _transaction(transactionType="ORDRE", currency="E", profitAndLoss="E-3.50")
    adapter, _ = _adapter(_transaction_body(closed_trade))

    assert _ledger(adapter) == DemoDayLedger(Decimal("-3.50"), False, False, 1)


def test_french_trade_spelling_does_not_authorize_another_currency_or_cash_movement():
    adapter, _ = _adapter(
        _transaction_body(_transaction(transactionType="ORDRE", currency="USD")),
        _transaction_body(
            _transaction(transactionType="ORDRE", currency="E", cashTransaction=True)
        ),
        _transaction_body(
            _transaction(transactionType="DEAL", currency="E", profitAndLoss="E-3.50")
        ),
        _transaction_body(
            _transaction(transactionType="ORDRE", currency="E", profitAndLoss="£3.50")
        ),
    )

    assert _ledger(adapter) == DemoDayLedger(Decimal(0), False, True, 1)
    assert _ledger(adapter) == DemoDayLedger(Decimal(0), False, True, 1)
    with pytest.raises(DemoProtocolError, match="currency differs"):
        _ledger(adapter)
    with pytest.raises(DemoProtocolError, match="currency marker"):
        _ledger(adapter)


@pytest.mark.parametrize(
    "row",
    [
        _transaction(profitAndLoss="EUR (34,29)"),
        _transaction(profitAndLoss="€12,34"),
        _transaction(dateUtc="2026-12-08"),
        _transaction(dateUtc="2026-12-08T04:00:00+02:00"),
        _transaction(openDateUtc="2026-12-08T10:30:01"),
        _transaction(currency="USD"),
    ],
)
def test_invalid_daily_ledger_rows_are_rejected_without_using_partial_pnl(row):
    adapter, _ = _adapter(_transaction_body(row))

    with pytest.raises(DemoProtocolError):
        _ledger(adapter)


def test_empty_daily_ledger_requires_complete_paging_metadata():
    complete = _transaction_body()
    incomplete = _transaction_body()
    incomplete["metadata"]["pageData"]["totalPages"] = 2
    adapter, _ = _adapter(complete, incomplete, {"transactions": []})

    assert _ledger(adapter) == DemoDayLedger(Decimal(0), False, False, 0)
    for _ in range(2):
        with pytest.raises(DemoProtocolError):
            _ledger(adapter)


def _closed_transaction(**changes):
    return _transaction(
        **{
            "instrumentName": "France 40",
            "openLevel": "8001.00",
            "closeLevel": "8010.50",
            "size": "+0.5",
        } | changes
    )


def test_closed_trades_reads_exact_eur_records_without_mixing_cash_or_summing_rows():
    adapter, http = _adapter(_transaction_body(
        _closed_transaction(profitAndLoss="€4.75"),
        _closed_transaction(
            reference="test-2", transactionType="ORDRE", currency="E",
            profitAndLoss="E-3.50", size="-0.5", openLevel="8002.00", closeLevel="8009.00",
        ),
        _transaction(reference="test-3", cashTransaction=True, transactionType="DEPOSIT"),
    ))

    history = adapter.closed_trades(starts_at_utc=START, ends_at_utc=NOW)

    assert history.truncated is False
    long, short = history.rows
    assert long.reference == "test-1"
    assert short.reference == "test-2"
    assert long.currency == short.currency == "EUR"
    assert long.realized_pnl == Decimal("4.75")
    assert short.realized_pnl == Decimal("-3.50")
    assert long.signed_size == Decimal("0.5")
    assert short.signed_size == Decimal("-0.5")
    assert long.opened_at_utc == datetime(2026, 12, 8, 9, 10, 1, tzinfo=UTC)
    assert long.closed_at_utc == datetime(2026, 12, 8, 10, 27, 31, 123000, tzinfo=UTC)
    assert long.entry == Decimal("8001.00") and short.exit == Decimal("8009.00")
    assert "test-1" not in repr(history)
    method, url, headers, _ = http.calls[0]
    assert (method, urlsplit(url).path, headers["VERSION"]) == (
        "GET", "/gateway/deal/history/transactions", "2",
    )
    assert parse_qs(urlsplit(url).query) == {
        "type": ["ALL_DEAL"],
        "from": ["2026-12-07T23:00:00"],
        "to": ["2026-12-08T11:00:00.125000"],
        "pageNumber": ["1"],
        "pageSize": ["100"],
    }


def test_closed_trades_keeps_first_page_and_attests_incomplete_history():
    page = _transaction_body(_closed_transaction())
    page["metadata"]["pageData"]["totalPages"] = 2
    adapter, http = _adapter(page)

    history = adapter.closed_trades(starts_at_utc=START, ends_at_utc=NOW)

    assert history.truncated is True
    assert len(history.rows) == 1
    assert [call[0] for call in http.calls] == ["GET"]


@pytest.mark.parametrize(
    "changes",
    [
        {"reference": "x:y"},
        {"dateUtc": "2026-12-07T20:00:00Z"},
        {"openDateUtc": "2026-12-08T10:30:01"},
        {"currency": "USD"},
        {"transactionType": "ORDRE", "currency": "USD"},
        {"transactionType": "ORDRE", "currency": "E", "profitAndLoss": "£3.50"},
        {"profitAndLoss": "EUR (34,29)"},
        {"cashTransaction": "false"},
        {"size": "0.5"},
    ],
)
def test_closed_trades_refuses_malformed_or_unverified_rows(changes):
    adapter, _ = _adapter(_transaction_body(_closed_transaction(**changes)))

    with pytest.raises(DemoProtocolError):
        adapter.closed_trades(starts_at_utc=START, ends_at_utc=NOW)


def test_closed_trades_refuses_duplicate_references_and_incoherent_paging():
    inconsistent = _transaction_body(_closed_transaction())
    inconsistent["metadata"]["pageData"]["pageNumber"] = 2
    adapter, _ = _adapter(
        _transaction_body(_closed_transaction(), _closed_transaction()), inconsistent,
    )

    for _ in range(2):
        with pytest.raises(DemoProtocolError):
            adapter.closed_trades(starts_at_utc=START, ends_at_utc=NOW)


def test_recent_activity_returns_sanitized_bounded_recovery_evidence():
    body = {
        "activities": [
            {
                "date": "2026-12-08T11:00:00Z",
                "epic": PILOT_EPIC,
                "type": "POSITION",
                "status": "ACCEPTED",
                "channel": "PUBLIC_WEB_API",
                "details": {
                    "dealReference": REFERENCE,
                    "currency": "EUR",
                    "direction": "SELL",
                    "size": 0.5,
                    "actions": [{"affectedDealId": DEAL, "actionType": "POSITION_CLOSED"}],
                },
            }
        ],
        "metadata": {"paging": {"next": None}},
    }
    adapter, http = _adapter(body, body | {"metadata": {"paging": {"next": "/history/activity"}}})
    start = NOW - timedelta(minutes=5)

    (activity,) = adapter.recent_activity(starts_at_utc=start, ends_at_utc=NOW)
    assert activity.deal_reference == REFERENCE and activity.direction is OrderDirection.SELL
    assert activity.affected_deals == ((DEAL, "POSITION_CLOSED"),)
    assert activity.occurred_at_utc == NOW.replace(microsecond=0)
    assert REFERENCE not in repr(activity) and DEAL not in repr(activity)
    assert http.calls[0][2]["VERSION"] == "3"
    query = parse_qs(urlsplit(http.calls[0][1]).query)
    assert query["detailed"] == ["true"]
    assert query["filter"] == ["status==ACCEPTED;channel==PUBLIC_WEB_API"]

    with pytest.raises(DemoProtocolError, match="completeness"):
        adapter.recent_activity(starts_at_utc=start, ends_at_utc=NOW)
    with pytest.raises(DemoProtocolError, match="bounded UTC period"):
        adapter.recent_activity(starts_at_utc=START, ends_at_utc=NOW)
    assert len(http.calls) == 2


def _order_activity(action: str, *, direction: str, level: float, occurred: str):
    return {
        "date": occurred,
        "epic": PILOT_EPIC,
        "type": "POSITION",
        "status": "ACCEPTED",
        "channel": "PUBLIC_WEB_API",
        "details": {
            "dealReference": REFERENCE,
            "currency": "EUR",
            "direction": direction,
            "size": 0.5,
            "level": level,
            "marketName": "France 40 au comptant (1€)",
            "actions": [{"affectedDealId": DEAL, "actionType": action}],
        },
    }


def test_order_history_keeps_executed_prices_and_never_follows_the_next_url():
    close_row = _order_activity(
        "POSITION_CLOSED", direction="SELL", level=8334.3, occurred="2026-12-08T10:45:59"
    )
    open_row = _order_activity(
        "POSITION_OPENED", direction="BUY", level=8341.3, occurred="2026-12-08T09:32:42"
    )
    body = {
        "activities": [close_row, open_row, {"type": "ACCOUNT"}],
        "metadata": {"paging": {"next": f"{IG_LIVE_BASE_URL}/history/activity", "size": 100}},
    }
    adapter, http = _adapter(body)

    history = adapter.order_history(starts_at_utc=NOW - timedelta(days=30), ends_at_utc=NOW)
    closed, opened = history.activities

    assert history.truncated is True
    assert closed.affected_deals == ((DEAL, "POSITION_CLOSED"),)
    assert closed.direction is OrderDirection.SELL
    assert closed.occurred_at_utc == datetime(2026, 12, 8, 10, 45, 59, tzinfo=UTC)
    assert closed.level == Decimal("8334.3") and closed.size == Decimal("0.5")
    assert opened.affected_deals == ((DEAL, "POSITION_OPENED"),)
    assert opened.direction is OrderDirection.BUY
    assert opened.level == Decimal("8341.3") and opened.market_name == "France 40 au comptant (1€)"
    assert DEAL not in repr(history) and REFERENCE not in repr(history)
    [(method, url, headers, request_body)] = http.calls
    assert method == "GET" and url.startswith(IG_DEMO_BASE_URL) and request_body is None
    assert urlsplit(url).path == "/gateway/deal/history/activity" and headers["VERSION"] == "3"
    assert parse_qs(urlsplit(url).query)["pageSize"] == ["100"]
    assert parse_qs(urlsplit(url).query)["detailed"] == ["true"]


def test_order_history_requires_a_bounded_period_and_reports_empty_separately():
    adapter, http = _adapter(
        {"activities": [], "metadata": {"paging": {"next": None}}},
        {"activities": [], "metadata": {"paging": {"next": 42}}},
    )

    with pytest.raises(DemoProtocolError, match="bounded UTC period"):
        adapter.order_history(starts_at_utc=NOW - timedelta(days=31), ends_at_utc=NOW)
    empty = adapter.order_history(starts_at_utc=START, ends_at_utc=NOW)
    assert empty.activities == () and empty.truncated is False
    with pytest.raises(DemoProtocolError):
        adapter.order_history(starts_at_utc=START, ends_at_utc=NOW)
    assert len(http.calls) == 2


def test_working_order_history_preserves_trigger_level_and_broker_action():
    row = _order_activity(
        "LIMIT_ORDER_AMENDED", direction="BUY", level=7560.2, occurred="2026-12-08T11:00:00",
    ) | {"type": "WORKING_ORDER"}
    body = {"activities": [row], "metadata": {"paging": {"next": None}}}
    adapter, _ = _adapter(body, body)

    start = NOW - timedelta(minutes=5)
    (recent,) = adapter.recent_activity(starts_at_utc=start, ends_at_utc=NOW)
    (historical,) = adapter.order_history(starts_at_utc=start, ends_at_utc=NOW).activities
    for activity in (recent, historical):
        assert activity.activity_type == "WORKING_ORDER"
        assert activity.level == Decimal("7560.2")
        assert activity.affected_deals == ((DEAL, "LIMIT_ORDER_AMENDED"),)
        assert activity.deal_reference == REFERENCE
        assert DEAL not in repr(activity)


@pytest.mark.parametrize(
    ("environment", "base_url", "redirect_base"),
    [
        (IGEnvironment.DEMO, IG_DEMO_BASE_URL, IG_LIVE_BASE_URL),
        (IGEnvironment.LIVE, IG_LIVE_BASE_URL, IG_DEMO_BASE_URL),
    ],
)
def test_manual_urllib_blocks_cross_profile_redirect_and_hides_broker_details(
    monkeypatch, caplog, environment, base_url, redirect_base,
):
    requested_urls = []
    build_opener = ig_rest.urllib.request.build_opener

    class OfflineHTTPS(HTTPSHandler):
        def https_open(self, request):
            requested_urls.append(request.full_url)
            headers = Message()
            headers["Location"] = f"{redirect_base}/confirms/{REFERENCE}"
            response = addinfourl(
                io.BytesIO(f"broker detail {DEAL}".encode()), headers, request.full_url, 302
            )
            response.msg = "Found"
            return response

    monkeypatch.setattr(
        ig_rest.urllib.request,
        "build_opener",
        lambda *handlers: build_opener(ProxyHandler({}), OfflineHTTPS(), *handlers),
    )
    rest = _rest(None, environment=environment)
    adapter = (
        IGManualLiveAdapter(rest, ACCOUNT, authorize=lambda: True)
        if environment is IGEnvironment.LIVE else IGManualDemoAdapter(rest, ACCOUNT)
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(DemoProtocolError) as error:
        adapter.confirmation(REFERENCE)

    assert requested_urls == [f"{base_url}/confirms/{REFERENCE}"]
    for value in (DEAL, REFERENCE, "synthetic-token", "synthetic-cst"):
        assert value not in caplog.text
        assert value not in str(error.value)
