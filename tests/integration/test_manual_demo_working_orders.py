"""Verify the manual DEMO lifecycle across SQLite and the REST adapter."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

import pytest

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoScopeError,
    IGManualDemoAdapter,
)
from trading_ig_assistant.adapters.ig_rest import (
    IG_DEMO_BASE_URL,
    HttpResponse,
    IGRestAdapter,
    IGSession,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import DemoQuote, ManualDemoExecution

ACCOUNT = "SYNTHETIC-DEMO"
ORDER_ID = "SYNTHETIC-WORKING-ORDER"
NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)
EXPIRY = NOW + timedelta(hours=5)
MARKET = {"epic": PILOT_EPIC, "instrumentType": "INDICES", "expiry": "-"}
MARKET_RESPONSE = {
    "instrument": {
        "epic": PILOT_EPIC, "expiry": "-", "type": "INDICES", "currencies": [{"code": "EUR"}],
        "lotSize": 1, "contractSize": "1", "valueOfOnePip": "1", "onePipMeans": "1 Index Point",
        "forceOpenAllowed": True, "stopsLimitsAllowed": True,
    },
    "snapshot": {
        "bid": 8000, "offer": 8001, "delayTime": 0, "marketStatus": "TRADEABLE",
        "scalingFactor": 1, "decimalPlacesFactor": 1,
    },
    "dealingRules": {
        "marketOrderPreference": "AVAILABLE_DEFAULT_OFF",
        "minDealSize": {"unit": "POINTS", "value": 0.5},
        "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": 4},
        "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 75},
    },
}


class _WorkingOrdersTransport:
    def __init__(self) -> None:
        self.calls = []
        self.order = None
        self.confirmations = {}
        self.session_attested = False

    def request(self, method, url, *, headers, json_body, timeout):
        assert url.startswith(f"{IG_DEMO_BASE_URL}/")
        assert headers["CST"] == "synthetic-token"
        assert headers["X-SECURITY-TOKEN"] == "synthetic-security-token"
        path = urlsplit(url).path.removeprefix("/gateway/deal")
        version = headers["VERSION"]
        self.calls.append((method, path, version, json_body))
        if method != "GET":
            response = self._mutate(method, path, version, json_body)
        else:
            response = self._read(path, version)
        return HttpResponse(200, {}, response)

    def _read(self, path, version):
        if (path, version) == ("/workingorders", "2"):
            return {"workingOrders": [] if self.order is None else [{
                "workingOrderData": self.order.copy(), "marketData": MARKET,
            }]}
        if (path, version) == ("/positions", "2"):
            return {"positions": []}
        if (path, version) == ("/session", "1"):
            self.session_attested = True
            return {"accountId": ACCOUNT, "currency": "EUR"}
        if (path, version) == ("/accounts", "1"):
            return {"accounts": [{
                "accountId": ACCOUNT, "accountType": "CFD", "currency": "EUR",
                "status": "ENABLED", "accountName": "Compte fictif", "preferred": True,
                "balance": {"balance": 10000, "available": 10000, "deposit": 0, "profitLoss": 0},
            }]}
        if (path, version) == (f"/markets/{PILOT_EPIC}", "3"):
            return MARKET_RESPONSE
        if (path, version) == ("/history/transactions", "2"):
            return {"transactions": [], "metadata": {
                "size": 0, "pageData": {"totalPages": 0, "pageNumber": 1, "pageSize": 100},
            }}
        if path.startswith("/confirms/") and version == "1":
            return self.confirmations[path.rsplit("/", 1)[1]]
        raise AssertionError(f"Unexpected synthetic read {path} V{version}")

    def _mutate(self, method, path, version, body):
        expected_path = "/workingorders/otc"
        if method != "POST":
            expected_path += f"/{ORDER_ID}"
        assert path == expected_path and version == "2"
        assert self.session_attested
        self.session_attested = False
        if method == "POST":
            assert self.order is None
            assert type(body["size"]) is float
            self.order = {
                "dealId": ORDER_ID, "epic": body["epic"], "direction": body["direction"],
                "currencyCode": body["currencyCode"], "orderSize": body["size"], "dma": False,
            }
            reference = body["dealReference"]
            status, effect = "OPEN", "OPENED"
        elif method == "PUT":
            reference = "SYNTHETIC-AMENDMENT"
            status, effect = "AMENDED", "AMENDED"
        else:
            assert method == "DELETE" and body is None
            reference = "SYNTHETIC-CANCELLATION"
            status, effect = "DELETED", "DELETED"
        assert self.order is not None
        if body is not None:
            assert all(
                type(body[field]) is float for field in ("level", "stopDistance", "limitDistance")
            )
            expiration = datetime.strptime(body["goodTillDate"], "%Y/%m/%d %H:%M:%S")
            self.order.update(
                orderLevel=body["level"], orderType=body["type"],
                stopDistance=body["stopDistance"], limitDistance=body["limitDistance"],
                timeInForce=body["timeInForce"], guaranteedStop=body["guaranteedStop"],
                goodTillDateISO=expiration.isoformat(timespec="minutes"),
            )
        self.confirmations[reference] = {
            "dealReference": reference, "dealId": ORDER_ID, "dealStatus": "ACCEPTED",
            "status": status, "epic": self.order["epic"], "direction": self.order["direction"],
            "size": self.order["orderSize"], "level": self.order["orderLevel"],
            "affectedDeals": [{"dealId": ORDER_ID, "status": effect}],
        }
        if method == "DELETE":
            self.order = None
        return {"dealReference": reference}


def test_native_working_order_lifecycle_uses_real_service_adapter_and_journal(tmp_path):
    transport = _WorkingOrdersTransport()
    rest = IGRestAdapter(IGEnvironment.DEMO, http_client=transport)
    rest._session = IGSession("synthetic-token", "synthetic-security-token", ACCOUNT)
    adapter = IGManualDemoAdapter(rest, ACCOUNT)
    store = SQLiteStore(tmp_path / "synthetic-journal.db")
    store.initialize()
    journal = JournalEventRepository(store)
    execution = ManualDemoExecution(
        adapter, ACCOUNT, journal, lambda: DemoQuote(Decimal(8000), Decimal(8001), NOW, NOW),
        now=lambda: NOW,
    )

    create = execution.prepare_pending(PILOT_EPIC, "BUY", "0,5", "STOP", "8010", "8", "16", EXPIRY)
    assert all(call[0] == "GET" for call in transport.calls)
    assert execution.submit(create, openings_blocked=False) == ()
    (original,) = execution.working_orders()
    assert (original.level, original.stop_distance, original.limit_distance) == (8010, 8, 16)

    edit = execution.prepare_pending_edit(original.deal_id, "8012", "7")
    assert execution.submit(edit, openings_blocked=False) == ()
    (changed,) = execution.working_orders()
    assert (changed.level, changed.stop_distance, changed.limit_distance) == (8012, 7, 16)
    assert changed.good_till_date_utc == EXPIRY and changed.order_type == "STOP"

    cancel = execution.prepare_pending_cancel(changed.deal_id)
    assert execution.submit(cancel, openings_blocked=True) == ()
    assert execution.working_orders() == ()
    assert not execution.reconciliation_required()
    moves = [call for call in transport.calls if call[0] != "GET"]
    assert [move[0] for move in moves] == ["POST", "PUT", "DELETE"]
    assert moves[0][3]["dealReference"] == create.ticket_id
    assert moves[0][3]["expiry"] == "-" and moves[0][3]["currencyCode"] == "EUR"
    assert moves[0][3]["goodTillDate"] == moves[1][3]["goodTillDate"] == "2026/12/10 17:00:00"
    confirmed_effects = [
        event.payload["effect"] for event in journal.list_events()
        if event.event_type == "ig_demo_confirmed"
    ]
    assert confirmed_effects == ["working_order", "working_order", "working_order_deleted"]
    assert ORDER_ID not in str([dict(event.payload) for event in journal.list_events()])

    call_count = len(transport.calls)
    rest.environment = IGEnvironment.LIVE
    with pytest.raises(DemoScopeError):
        adapter.working_orders()
    assert len(transport.calls) == call_count
