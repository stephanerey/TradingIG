"""Exercise exact scanner CFD scope against a simulated IG gateway."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

import pytest

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoPosition,
    DemoPreflightError,
    DemoProtocolError,
    DemoScopeError,
    IGManualDemoAdapter,
    IGManualLiveAdapter,
    qualify_cfd_details,
)
from trading_ig_assistant.adapters.ig_rest import HttpResponse, IGRestAdapter, IGSession
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.adapter_contracts import OrderDirection

_EPIC = "CS.D.TESTMETAL.CASH.IP"
_ACCOUNT = "FIXTURE-CFD"
_REFERENCE = "fixture-reference"
_DEAL_ID = "fixture-deal"
_NOW = datetime(2026, 12, 16, 10, tzinfo=UTC)


class _Gateway:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def request(self, method, url, *, headers, json_body, timeout):
        self.calls.append((method, urlsplit(url).path, headers, json_body))
        return HttpResponse(200, {}, next(self.responses))


def _account(*, currency="USD", account_type="CFD"):
    return {"accounts": [{
        "accountId": _ACCOUNT, "accountName": "Fictif", "accountType": account_type,
        "currency": currency, "preferred": True, "status": "ENABLED", "balance": {},
    }]}


def _market(*, status="TRADEABLE", scaling=1, **instrument):
    return {
        "instrument": {
            "epic": _EPIC, "expiry": "DFB", "type": "COMMODITIES", "unit": "CONTRACTS",
            "currencies": [{"code": "USD", "isDefault": True}, {"code": "EUR", "isDefault": False}],
            "lotSize": 1, "contractSize": "5", "valueOfOnePip": "USD 2.50",
            "onePipMeans": "1 $/Troy Ounce", "forceOpenAllowed": status == "TRADEABLE",
            "stopsLimitsAllowed": True, **instrument,
        },
        "snapshot": {
            "bid": 3670, "offer": 3671, "marketStatus": status, "scalingFactor": scaling,
            "decimalPlacesFactor": 2, "delayTime": 0,
        },
        "dealingRules": {
            "minDealSize": {"unit": "POINTS", "value": 0.25},
            "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": 2},
            "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 50},
            "marketOrderPreference": "AVAILABLE_DEFAULT_ON",
        },
    }


def _fixture(*responses, environment=IGEnvironment.DEMO, authorize=lambda: True):
    gateway = _Gateway(*responses)
    rest = IGRestAdapter(environment, http_client=gateway)
    rest._session = IGSession("fixture-cst", "fixture-security-token", _ACCOUNT)
    adapter = (IGManualLiveAdapter(rest, _ACCOUNT, authorize=authorize)
               if environment is IGEnvironment.LIVE else IGManualDemoAdapter(rest, _ACCOUNT))
    return adapter, rest, gateway


def _open(adapter, **changes):
    return adapter.open_position(**({
        "epic": _EPIC, "expiry": "DFB", "currency": "USD", "size": Decimal("0.25"),
        "direction": OrderDirection.BUY, "stop_distance": Decimal("4"),
        "limit_distance": Decimal("8"), "deal_reference": _REFERENCE,
    } | changes))


def _position() -> DemoPosition:
    return DemoPosition(
        _DEAL_ID, _REFERENCE, _EPIC, OrderDirection.BUY, Decimal("0.25"), "USD",
        Decimal("3671"), Decimal("3667"), Decimal("3679"), False, False,
        "COMMODITIES", Decimal(5), "TRADEABLE", "DFB",
    )


@pytest.mark.parametrize("environment", [IGEnvironment.DEMO, IGEnvironment.LIVE])
def test_verified_cfd_writes_exact_scoped_payloads(environment):
    session = {"accountId": _ACCOUNT, "currency": "USD"}
    ack = {"dealReference": _REFERENCE}
    adapter, _rest, gateway = _fixture(
        _account(), _market(), _market(), session, ack, session, ack, session, ack,
        environment=environment,
    )
    cfd = adapter.for_scanner_cfd(_EPIC, currency="USD")
    assert adapter.cfd_contract is None
    assert cfd.cfd_contract is not None
    assert cfd.cfd_contract.point_value == Decimal("2.50")
    assert cfd.cfd_contract.contract_size == Decimal(5)
    assert cfd.cfd_contract.minimum_size == Decimal("0.25")
    assert cfd.environment is environment

    at_guard = []

    def guard():
        at_guard.append(gateway.calls[-1][1])

    assert _open(cfd, before_send=guard) == _REFERENCE
    assert cfd.tighten_stop(_position(), Decimal("3669"), before_send=guard) == _REFERENCE
    assert cfd.close_position(_position(), before_send=guard) == _REFERENCE
    assert at_guard == ["/gateway/deal/session"] * 3
    opened, tightened, closed = [item for item in gateway.calls if item[0] != "GET"]
    assert opened[3]["epic"] == _EPIC and opened[3]["expiry"] == "DFB"
    assert opened[3]["currencyCode"] == "USD" and opened[3]["size"] == 0.25
    assert opened[3]["stopDistance"] == 4 and opened[3]["limitDistance"] == 8
    assert (tightened[0], tightened[1], tightened[3]["stopLevel"]) == (
        "PUT", f"/gateway/deal/positions/otc/{_DEAL_ID}", 3669,
    )
    assert closed[2]["_method"] == "DELETE"
    assert closed[3]["dealId"] == _DEAL_ID and closed[3]["direction"] == "SELL"


@pytest.mark.parametrize("instrument", [
    {"type": "KNOCKOUTS_COMMODITIES"}, {"type": "OPT_COMMODITIES"}, {"type": "BINARY"},
    {"expiry": "XYZ-26"}, {"unit": "AMOUNT"}, {"epic": PILOT_EPIC},
    {
        "currencies": [{"code": "USD", "isDefault": False}, {"code": "EUR", "isDefault": True}],
        "valueOfOnePip": "EUR 2.50",
    },
    {"onePipMeans": "0.01 $/Troy Ounce"}, {"valueOfOnePip": "GBP 2.50"},
    {"valueOfOnePip": "0"},
])
def test_unverified_instrument_is_rejected_before_any_order(instrument):
    adapter, _rest, gateway = _fixture(_account(), _market(**instrument))
    with pytest.raises((DemoScopeError, DemoProtocolError)):
        adapter.for_scanner_cfd(_EPIC, currency="USD")
    assert [item[0] for item in gateway.calls] == ["GET", "GET"]


def test_scaled_levels_require_the_same_dealer_terms_at_recheck():
    adapter, _rest, gateway = _fixture(
        _account(), _market(scaling=10, onePipMeans="0.1 $/Troy Ounce"), _market(),
    )
    cfd = adapter.for_scanner_cfd(_EPIC, currency="USD")
    assert cfd.cfd_contract.scaling_factor == Decimal(10)
    with pytest.raises(DemoScopeError, match="terms have changed"):
        _open(cfd)
    assert [item[0] for item in gateway.calls] == ["GET", "GET", "GET"]


def test_account_wide_closed_history_accepts_currency_attested_by_ig():
    transactions = {
        "transactions": [{
            "transactionType": "DEAL", "currency": "USD", "cashTransaction": False,
            "dateUtc": _NOW.isoformat(), "reference": _REFERENCE, "instrumentName": "Gold",
            "profitAndLoss": "USD 9.50", "size": "+0.25",
        }],
        "metadata": {"size": 1, "pageData": {"pageNumber": 1, "pageSize": 100, "totalPages": 1}},
    }
    adapter, _rest, gateway = _fixture(_account(), transactions)
    result = adapter.closed_trades(
        starts_at_utc=_NOW - timedelta(days=1), ends_at_utc=_NOW, currency="USD",
    )
    assert result.rows[0].currency == "USD"
    assert result.rows[0].realized_pnl == Decimal("9.50")
    assert [call[:2] for call in gateway.calls] == [
        ("GET", "/gateway/deal/accounts"), ("GET", "/gateway/deal/history/transactions"),
    ]


def test_verified_scope_can_close_but_cannot_open_in_close_only_market():
    market = _market(status="CLOSINGS_ONLY")
    adapter, _rest, gateway = _fixture(
        _account(), market, market, {"accountId": _ACCOUNT, "currency": "USD"},
        {"dealReference": _REFERENCE},
    )
    cfd = adapter.for_scanner_cfd(_EPIC, currency="USD")
    # Neither a different position nor a pilot pending order may escape the child scope.
    with pytest.raises(DemoScopeError):
        cfd.close_position(replace(_position(), epic=PILOT_EPIC))
    with pytest.raises(DemoScopeError):
        cfd.create_working_order(
            epic=PILOT_EPIC, direction=OrderDirection.BUY, size=Decimal("0.5"), order_type="STOP",
            level=Decimal("3675"), stop_distance=Decimal("3"), deal_reference=_REFERENCE,
        )
    with pytest.raises(DemoScopeError, match="protected market opening"):
        _open(cfd)
    assert cfd.close_position(_position()) == _REFERENCE
    assert [item[0] for item in gateway.calls] == ["GET", "GET", "GET", "GET", "POST"]


def test_verified_live_inherits_the_same_authorization_and_session_preflight():
    active = True

    def disable():
        nonlocal active
        active = False

    adapter, _rest, gateway = _fixture(
        _account(), _market(), _market(), _market(), {"accountId": _ACCOUNT, "currency": "USD"},
        environment=IGEnvironment.LIVE, authorize=lambda: active,
    )
    cfd = adapter.for_scanner_cfd(_EPIC, currency="USD")
    with pytest.raises(DemoPreflightError, match="confirmation guard"):
        _open(cfd)
    with pytest.raises(DemoPreflightError, match="scope changed"):
        _open(cfd, before_send=disable)
    assert all(call[0] == "GET" for call in gateway.calls)


def test_verified_child_reads_account_ledger_in_its_native_currency():
    trade = {
        "dateUtc": _NOW.isoformat(), "openDateUtc": (_NOW - timedelta(minutes=3)).isoformat(),
        "reference": _REFERENCE, "transactionType": "DEAL", "cashTransaction": False,
        "currency": "USD", "profitAndLoss": "-US$12.30",
    }
    history = {"transactions": [trade], "metadata": {"size": 1, "pageData": {
        "pageSize": 100, "pageNumber": 1, "totalPages": 1,
    }}}
    adapter, _rest, _gateway = _fixture(_account(), _market(), history)
    cfd = adapter.for_scanner_cfd(_EPIC, currency="USD")
    ledger = cfd.daily_ledger(
        starts_at_utc=_NOW - timedelta(hours=4), ends_at_utc=_NOW, currency="USD",
    )
    assert ledger.net_pnl == Decimal("-12.30")


@pytest.mark.parametrize(("description", "factor"), [
    ("1", 1), ("1.0", 1), ("1.00", 1), ("0.01 USD per barrel", 100),
    ("0.01 USD par baril", 100), ("1 US$ per troy ounce", 1),
])
def test_contract_pip_alternative_units_require_matching_scale(description, factor):
    body = _market(onePipMeans=description, scaling=factor)
    terms, issue = qualify_cfd_details(body, expected_epic=_EPIC)
    assert issue is None and terms.point_value == Decimal("2.50")
    assert terms.currency == "USD"
    body["snapshot"]["scalingFactor"] = 10
    assert qualify_cfd_details(body, expected_epic=_EPIC) == (None, "CFD_PRICE_UNIT_UNVERIFIED")


@pytest.mark.parametrize(("changes", "code"), [
    ({"onePipMeans": "0.01"}, "CFD_PRICE_UNIT_UNVERIFIED"),
    ({"onePipMeans": "1 USD per barrel x 10"}, "CFD_PRICE_UNIT_UNVERIFIED"),
    ({"onePipMeans": "1", "type": "CURRENCIES"}, "CFD_PRICE_UNIT_UNVERIFIED"),
    ({"unit": "UNKNOWN"}, "CFD_PRODUCT_UNSUPPORTED"),
    ({"currencies": [{"code": "USD"}, {"code": "EUR"}]}, "CFD_CURRENCY_UNVERIFIED"),
    ({"contractSize": None}, "CFD_DETAILS_INVALID"),
    ({"epic": "WRONG"}, "CFD_IDENTITY_UNVERIFIED"),
])
def test_contract_rejection_does_not_replace_a_missing_unit_or_leak_data(changes, code):
    assert qualify_cfd_details(_market(**changes), expected_epic=_EPIC) == (None, code)
