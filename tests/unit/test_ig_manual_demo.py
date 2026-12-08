"""Exercise the exact IG DEMO wire contract entirely offline."""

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


def test_demo_urllib_blocks_redirect_and_hides_broker_response_details(monkeypatch, caplog):
    requested_urls = []
    build_opener = ig_rest.urllib.request.build_opener

    class OfflineHTTPS(HTTPSHandler):
        def https_open(self, request):
            requested_urls.append(request.full_url)
            headers = Message()
            headers["Location"] = f"{IG_LIVE_BASE_URL}/confirms/{REFERENCE}"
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
    adapter = IGManualDemoAdapter(_rest(None), ACCOUNT)

    with caplog.at_level(logging.DEBUG), pytest.raises(DemoProtocolError) as error:
        adapter.confirmation(REFERENCE)

    assert requested_urls == [f"{IG_DEMO_BASE_URL}/confirms/{REFERENCE}"]
    for value in (DEAL, REFERENCE, "synthetic-token", "synthetic-cst"):
        assert value not in caplog.text
        assert value not in str(error.value)
