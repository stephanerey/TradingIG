"""Exercise the manual route against an in-memory IG gateway, without network I/O."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

import pytest

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoScopeError,
    IGManualDemoAdapter,
    IGManualLiveAdapter,
    cash_cfd_terms_from_market_details,
)
from trading_ig_assistant.adapters.ig_rest import HttpResponse, IGRestAdapter, IGSession
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    ExposureLimitKind,
    TradingMode,
)
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import (
    DemoQuote,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoNotSentError,
)

_NOW = datetime(2026, 12, 17, 10, tzinfo=UTC)
_EPIC = "CS.D.FIXTURE.CFD.IP"
_ACCOUNT = "SIM-ACCOUNT"
_ID = "FIXTURE-DEAL"
_DEFAULT_FEE = Decimal("0.10")


class _Gateway:
    """Respond only to modeled local requests. No external gateway exists."""

    def __init__(self, path, environment=IGEnvironment.DEMO, *, currency="EUR", epic=_EPIC):
        self.currency = currency
        self.contract_currency = currency
        self.fx_quote = None
        self.policy = AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC, max_positions=3, approved_strategies=("breakout",),
        )
        self.authorize_scanner = lambda _ticket: pytest.fail("manual order invoked Scanner")
        self.epic = epic
        self.environment = environment
        self.allow_mutation = self.allow_open = self.armed = True
        self.position = self.order = self.confirmation = None
        self.appear = True
        self.writes = []
        self.after_session = None
        self.bid, self.offer = Decimal(3670), Decimal(3671)
        self.observed = _NOW
        store = SQLiteStore(path / "journal.db")
        store.initialize()
        self.journal = JournalEventRepository(store)
        self.rest = IGRestAdapter(environment, http_client=self)
        self.rest._session = IGSession("fake-cst", "fake-token", _ACCOUNT)
        self.market = {
            "instrument": {
                "epic": epic, "expiry": "DFB", "type": "COMMODITIES", "unit": "CONTRACTS",
                "currencies": [{"code": currency, "isDefault": True}],
                "lotSize": 1, "contractSize": "5", "valueOfOnePip": f"{currency} 2.50",
                "onePipMeans": "1 $/Troy Ounce", "forceOpenAllowed": True,
                "stopsLimitsAllowed": True,
            },
            "snapshot": {
                "bid": 3670, "offer": 3671, "marketStatus": "TRADEABLE", "scalingFactor": 1,
                "decimalPlacesFactor": 2, "delayTime": 0,
            },
            "dealingRules": {
                "minDealSize": {"value": 0.25, "unit": "POINTS"},
                "maxDealSize": {"value": 10, "unit": "POINTS"},
                "dealSizeIncrement": 0.25,
                "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": 2},
                "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 50},
                "marketOrderPreference": "AVAILABLE_DEFAULT_ON",
            },
        }

    def quote(self):
        return DemoQuote(self.bid, self.offer, self.observed, _NOW)

    def base(self):
        broker = (
            IGManualLiveAdapter(self.rest, _ACCOUNT, authorize=lambda: True)
            if self.environment is IGEnvironment.LIVE else IGManualDemoAdapter(self.rest, _ACCOUNT)
        )
        return ManualDemoExecution(
            broker, _ACCOUNT, self.journal, self.quote, environment=self.environment,
            live_opening_armed=lambda: self.armed, account_currency=self.currency,
            portfolio_preferences=self.policy, fx_quote=self.fx_quote,
            opening_authorized=lambda: self.allow_open,
            mutation_authorized=lambda: self.allow_mutation,
            scanner_authorized=self.authorize_scanner,
            now=lambda: _NOW, sleep=lambda _delay: None,
        )

    def manual(self, *, fee=_DEFAULT_FEE, published=False):
        return self.base().for_manual_cfd(
            self.epic, currency=self.contract_currency, quote=self.quote, fee_per_side=fee,
            allow_published_fee=published,
        )

    def request(self, method, url, *, headers, json_body, timeout):
        path = urlsplit(url).path.removeprefix("/gateway/deal")
        if method != "GET":
            self.writes.append((method, path, json_body))
            response = self._mutate(method, path, json_body or {}, headers)
        elif path == "/accounts":
            response = {"accounts": [{
                "accountId": _ACCOUNT, "accountName": "Fictif", "accountType": "CFD",
                "currency": self.currency, "preferred": True, "status": "ENABLED",
                "balance": {"balance": 5000, "available": 5000, "deposit": 0, "profitLoss": 0},
            }]}
        elif path == f"/markets/{self.epic}":
            response = self.market
        elif path == "/session":
            if self.after_session:
                self.after_session()
            response = {"accountId": _ACCOUNT, "currency": self.currency}
        elif path == "/history/transactions":
            response = {"transactions": [], "metadata": {"size": 0, "pageData": {
                "pageNumber": 1, "pageSize": 100, "totalPages": 0,
            }}}
        elif path == "/positions":
            response = {"positions": [self.position] if self.position else []}
        elif path == "/workingorders":
            response = {"workingOrders": [self.order] if self.order else []}
        elif path.startswith("/confirms/"):
            assert path == "/confirms/" + self.confirmation["dealReference"]
            response = self.confirmation if self.appear else {}
        else:
            pytest.fail((method, path))
        return HttpResponse(200, {}, response)

    def _mutate(self, method, path, body, headers):
        ref = body.get("dealReference", f"fixture-{len(self.writes)}")
        terms = self.market["instrument"]
        market = {
            "epic": self.epic, "instrumentType": terms["type"], "marketStatus": "TRADEABLE",
            "expiry": terms["expiry"],
        }
        if path.startswith("/workingorders/otc"):
            if method == "POST":
                data = {
                    **body, "orderSize": body["size"], "orderLevel": body["level"],
                    "orderType": body["type"], "dealId": _ID, "dma": False,
                    "goodTillDateISO": (
                        body.get("goodTillDate", "").replace("/", "-").replace(" ", "T")
                    ),
                }
                self.order = {"workingOrderData": data, "marketData": market}
                status, effect = "OPEN", "OPENED"
            elif method == "PUT":
                data = self.order["workingOrderData"]
                data.update(body, orderLevel=body["level"])
                status = effect = "AMENDED"
            else:
                assert method == "DELETE"
                data = self.order["workingOrderData"]
                self.order = None
                status = effect = "DELETED"
            level, size = data["orderLevel"], data["orderSize"]
        elif path.startswith("/positions/otc"):
            if headers.get("_method") == "DELETE":
                data = body
                self.position = None
                status, effect = "CLOSED", "FULLY_CLOSED"
            elif method == "PUT":
                data = self.position["position"]
                data.update(body)
                status = effect = "AMENDED"
            else:
                sign = 1 if body["direction"] == "BUY" else -1
                entry = 3671 if sign == 1 else 3670
                data = {
                    **body, "dealId": _ID, "currency": body["currencyCode"],
                    "contractSize": terms["contractSize"], "controlledRisk": False,
                    "level": entry, "stopLevel": entry - sign * body["stopDistance"],
                    "limitLevel": entry + sign * body["limitDistance"],
                }
                self.position = {"position": data, "market": market}
                status, effect = "OPEN", "OPENED"
            level, size = data.get("level"), data["size"]
        else:
            pytest.fail((method, path))
        self.confirmation = {
            "dealReference": ref, "dealStatus": "ACCEPTED", "status": status, "dealId": _ID,
            "epic": self.epic, "direction": data["direction"], "size": size, "level": level,
            "affectedDeals": [{"dealId": _ID, "status": effect}],
        }
        return {"dealReference": ref}


@pytest.mark.parametrize("env", [IGEnvironment.DEMO, IGEnvironment.LIVE])
@pytest.mark.parametrize("currency", ["EUR", "USD"])
@pytest.mark.parametrize("direction", ["BUY", "SELL"])
def test_manual_order_and_position_management_on_exact_cfd(tmp_path, env, currency, direction):
    ig = _Gateway(tmp_path, env, currency=currency)
    manual = ig.manual()
    assert manual.verified_contract == cash_cfd_terms_from_market_details(
        ig.market, expected_epic=_EPIC, currency=currency,
    )
    ticket = manual.prepare_open(_EPIC, direction, "0,50", "6", "10")
    assert ticket.manual_cfd and ticket.scanner_signal_id is None and ticket.entry_band is None
    assert ticket.estimated_loss == Decimal("10.10")
    assert ticket.estimated_loss_at_stop == Decimal("7.60")
    assert ticket.estimated_net_target_gain == Decimal("12.40")
    assert not ig.writes
    position, = ig.manual().submit(ticket, openings_blocked=False)
    assert ig.writes[0][2]["currencyCode"] == currency
    assert ig.writes[0][2]["expiry"] == "DFB" and ig.writes[0][2]["size"] == 0.5
    started, confirmed = ig.journal.list_events()
    assert started.payload["origin"] == "manual_cfd" and "signal" not in started.payload
    assert confirmed.payload["result"] == "confirmed"
    assert ig.base().positions() == (position,) and ig.base().reconcile()
    stop = ig.manual().prepare_stop(_ID, "3667" if direction == "BUY" else "3674")
    assert ig.manual().submit(stop, openings_blocked=True)[0].stop_level == stop.stop_level
    close = ig.manual().prepare_close(_ID)
    assert ig.manual().submit(close, openings_blocked=True) == ()
    assert ig.writes[-1][2]["size"] == 0.5


@pytest.mark.parametrize("env", [IGEnvironment.DEMO, IGEnvironment.LIVE])
@pytest.mark.parametrize("order_type", ["LIMIT", "STOP"])
def test_dated_cfd_working_order_recovery_edit_and_cancel(tmp_path, env, order_type):
    ig = _Gateway(tmp_path, env, currency="USD")
    ig.market["instrument"]["expiry"] = "MAR-27"
    assert cash_cfd_terms_from_market_details(
        ig.market, expected_epic=_EPIC,
    ) == ig.manual().verified_contract
    assert ig.manual().verified_contract == cash_cfd_terms_from_market_details(
        ig.market, expected_epic=_EPIC, currency="USD",
    )
    scanner = ig.base().for_scanner_cfd(_EPIC, currency="USD", quote=ig.quote)
    assert scanner.verified_contract == ig.manual().verified_contract
    level, edited = ("3600", "3620") if order_type == "LIMIT" else ("3700", "3720")
    ticket = ig.manual().prepare_pending(
        _EPIC, "BUY", "0.75", order_type, level, "5", "10",
        good_till_date_utc=_NOW + timedelta(hours=2),
    )
    assert ticket.manual_cfd and ticket.cfd_contract.expiry == "MAR-27"
    ig.appear = False
    with pytest.raises(ManualDemoError, match="uncertain"):
        ig.manual().submit(ticket, openings_blocked=False)
    assert ig.writes[0][2]["currencyCode"] == "USD"
    assert ig.writes[0][2]["expiry"] == "MAR-27" and ig.writes[0][2]["size"] == 0.75
    ig.appear = True
    ig.order["workingOrderData"]["orderSize"] = 0.5
    assert not ig.base().reconcile()
    ig.order["workingOrderData"]["orderSize"] = 0.75
    assert ig.base().reconcile()
    assert len(ig.writes) == 1
    edit = ig.manual().prepare_pending_edit(_ID, edited, "4")
    assert edit.size == ticket.size and edit.limit_distance == ticket.limit_distance
    assert ig.manual().submit(edit, openings_blocked=False) == ()
    assert ig.base().working_orders()[0].level == Decimal(edited)
    ig.allow_open = ig.armed = False
    cancel = ig.manual().prepare_pending_cancel(_ID)
    assert ig.manual().submit(cancel, openings_blocked=True) == ()
    assert not ig.base().working_orders()
    assert [row[0] for row in ig.writes] == ["POST", "PUT", "DELETE"]


def test_manual_france40_size_above_minimum_legacy_scope_stays_minimum(tmp_path):
    ig = _Gateway(tmp_path, epic=PILOT_EPIC)
    ig.market["instrument"].update(
        expiry="-", type="INDICES", contractSize="1", valueOfOnePip="EUR 1",
        onePipMeans="1 index point",
    )
    ig.market["instrument"].pop("unit")
    ig.market["dealingRules"]["minDealSize"]["value"] = 0.5
    with pytest.raises(ManualDemoError, match="market"):
        ig.base().prepare_open(PILOT_EPIC, "BUY", "1.5", "4", "8")
    ticket = ig.manual().prepare_open(PILOT_EPIC, "BUY", "1.5", "4", "8")
    assert ticket.estimated_loss == Decimal("9.30")
    position, = ig.manual().submit(ticket, openings_blocked=False)
    assert position.size == Decimal("1.5")
    assert ig.manual().submit(ig.manual().prepare_close(_ID), openings_blocked=True) == ()


@pytest.mark.parametrize("size", ["0.01", "0.30", "11", "5"])
def test_no_trade_with_unsupported_size_or_excessive_risk(tmp_path, size):
    ig = _Gateway(tmp_path)
    with pytest.raises(ManualDemoError, match="risk" if size == "5" else "market"):
        ig.manual().prepare_open(_EPIC, "BUY", size, "6")
    assert not ig.writes


@pytest.mark.parametrize("case", ["quote", "revoked", "live", "terms", "spread", "suspended"])
def test_manual_contract_rechecks_before_send(tmp_path, case):
    ig = _Gateway(tmp_path, IGEnvironment.LIVE)
    child = ig.manual()
    ticket = child.prepare_open(_EPIC, "BUY", "0.5", "6", "10")
    if case == "quote":
        ig.observed -= timedelta(minutes=10)
    elif case == "revoked":
        ig.after_session = lambda: setattr(ig, "allow_mutation", False)
    elif case == "live":
        ig.after_session = lambda: setattr(ig, "armed", False)
    elif case == "terms":
        ig.market["dealingRules"]["dealSizeIncrement"] = 1
    elif case == "spread":
        ig.after_session = lambda: setattr(ig, "bid", Decimal(3669))
    with pytest.raises(ManualDemoNotSentError):
        child.submit(ticket, openings_blocked=case == "suspended")
    assert not ig.writes


def test_manual_and_scanner_routes_never_interchange_tickets(tmp_path):
    ig = _Gateway(tmp_path)
    child = ig.manual()
    scanner = ig.base().for_scanner_cfd(
        _EPIC, currency="EUR", quote=ig.quote, fee_per_side=Decimal("0.1"),
    )
    ticket = child.prepare_open(_EPIC, "BUY", "0.25", "6", "10")
    with pytest.raises(ManualDemoNotSentError):
        scanner.submit(ticket, openings_blocked=False)
    with pytest.raises(ManualDemoNotSentError):
        child.submit(replace(ticket, scanner_signal_id="forged"), openings_blocked=False)
    with pytest.raises(ManualDemoError):
        child.prepare_open(PILOT_EPIC, "BUY", "0.5", "6", "10")
    terms = {
        "reference": "TIGD" + "0" * 24, "direction": "BUY", "signal_id": "test",
        "entry_band": (Decimal(3670), Decimal(3673)),
        "stop_level": Decimal(3665), "target_level": Decimal(3681),
    }
    with pytest.raises(ManualDemoError):
        child.prepare_scanner_open(**terms)
    with pytest.raises(ManualDemoNotSentError):
        child.submit(scanner.prepare_scanner_open(**terms), openings_blocked=False)
    with pytest.raises(ManualDemoError):
        scanner.prepare_pending(_EPIC, "SELL", "0.25", "LIMIT", "3700", "6")
    assert not ig.writes


def test_user_quantity_must_still_match_at_position_recheck(tmp_path):
    ig = _Gateway(tmp_path)
    first = ig.manual().prepare_open(_EPIC, "BUY", "0.50", "6", "10")
    ig.manual().submit(first, openings_blocked=False)
    close = ig.manual().prepare_close(_ID)
    ig.after_session = lambda: ig.position["position"].update(size=0.25)
    with pytest.raises(ManualDemoNotSentError, match="changed"):
        ig.manual().submit(close, openings_blocked=True)
    assert len(ig.writes) == 1


@pytest.mark.parametrize("env", [IGEnvironment.DEMO, IGEnvironment.LIVE])
def test_manual_fee_requires_explicit_tariff_or_qualified_published_evidence(tmp_path, env):
    ig = _Gateway(tmp_path, env)
    with pytest.raises(ManualDemoError, match="costs_unavailable"):
        ig.manual(fee=None).prepare_open(_EPIC, "BUY", "0.5", "6", "10")
    if env is IGEnvironment.DEMO:
        order = ig.manual(fee=None, published=True).prepare_open(_EPIC, "BUY", "0.5", "6", "10")
        assert order.commission.per_unit_per_side == 0
        assert order.estimated_loss_at_stop == Decimal("7.50")
    else:
        with pytest.raises(ManualDemoError, match="costs_unavailable"):
            ig.manual(fee=None, published=True).prepare_open(_EPIC, "BUY", "0.5", "6", "10")
    assert not ig.writes


def test_alternate_currency_requires_broker_point_value_and_recheck(tmp_path):
    ig = _Gateway(tmp_path)
    details = ig.market["instrument"]
    details["currencies"] = [{"code": "USD", "isDefault": True}]
    details["valueOfOnePip"] = "USD 2.50"
    with pytest.raises(ManualDemoError, match="cfd_currency"):
        ig.manual()
    details["currencies"].append({"code": "EUR", "isDefault": False})
    with pytest.raises(ManualDemoError, match="cfd_currency"):
        ig.manual()
    assert cash_cfd_terms_from_market_details(
        ig.market, expected_epic=_EPIC, currency="EUR",
    ) is None
    details["currencies"][1]["valueOfOnePip"] = "EUR 2.25"
    child = ig.manual()
    ticket = child.prepare_open(_EPIC, "BUY", "0.5", "6", "10")
    assert ticket.estimated_loss_at_stop == Decimal("6.85")
    assert ticket.cfd_contract.currency == "EUR"
    scanner = IGManualDemoAdapter(ig.rest, _ACCOUNT).for_scanner_cfd(_EPIC, currency="EUR")
    assert scanner.cfd_contract == ticket.cfd_contract
    with pytest.raises(DemoScopeError):
        scanner.for_manual_cfd(_EPIC, currency="EUR")
    details["currencies"][1]["valueOfOnePip"] = "EUR 2.49"
    with pytest.raises(ManualDemoNotSentError):
        child.submit(ticket, openings_blocked=False)
    assert not ig.writes


def _cross_currency(ig, currency="USD"):
    ig.contract_currency = currency
    ig.market["instrument"].update(
        currencies=[{"code": currency, "isDefault": True}],
        valueOfOnePip=f"{currency} 2.50",
    )
    ig.fx = DemoQuote(Decimal("1.125"), Decimal("1.13"), _NOW, _NOW)

    def fx_quote(target):
        assert target == currency
        return ig.fx

    ig.fx_quote = fx_quote


@pytest.mark.parametrize("env", [IGEnvironment.DEMO, IGEnvironment.LIVE])
@pytest.mark.parametrize("currency, native", [("EUR", "USD"), ("USD", "EUR"), ("USD", "GBP")])
def test_foreign_cfd_risk_is_local_and_order_remains_native(tmp_path, env, currency, native):
    ig = _Gateway(tmp_path, env, currency=currency)
    _cross_currency(ig, native)
    ticket = ig.manual().prepare_open(_EPIC, "BUY", "0.5", "6", "10")
    assert ticket.account_currency == currency and ticket.cfd_contract.currency == native
    assert ticket.fx_rate.fee_rate == Decimal("0.008")
    assert ticket.estimated_loss == Decimal("10.10") / ig.fx.bid * Decimal("1.008")
    assert ticket.estimated_loss_at_stop == Decimal("7.60") / ig.fx.bid * Decimal("1.008")
    assert ticket.estimated_target_gain == Decimal("12.50") / ig.fx.offer * Decimal("0.992")
    assert ticket.estimated_net_target_gain == (
        ticket.estimated_target_gain - Decimal("0.10") / ig.fx.bid * Decimal("1.008")
    )
    assert ticket.risk_percent == ticket.estimated_loss / 5000 * 100
    assert ticket.budget == Decimal("50")
    ig.appear = False
    with pytest.raises(ManualDemoError, match="uncertain"):
        ig.manual().submit(ticket, openings_blocked=False)
    assert ig.writes[0][2]["currencyCode"] == native
    event, = ig.journal.list_events()
    assert event.payload["account_currency"] == currency
    assert event.payload["cfd_contract"]["currency"] == native
    assert event.payload["fx_rate"]["bid"] == "1.125"
    assert event.payload["commission"]["currency"] == native
    commission = Decimal(event.payload["commission"]["round_trip_account"])
    assert commission == ticket.fx_rate.loss(Decimal("0.10"))
    ig.appear = True
    assert ig.base().reconcile()
    position, = ig.base().positions()
    assert position.currency == native
    close = ig.manual().prepare_close(position.deal_id)
    assert ig.manual().submit(close, openings_blocked=True) == ()


@pytest.mark.parametrize("case", ["missing", "stale", "worse", "absent", "late"])
def test_fx_is_required_and_rechecked_during_preflight(tmp_path, case):
    ig = _Gateway(tmp_path)
    _cross_currency(ig)
    if case == "absent":
        ig.fx_quote = None
        with pytest.raises(ManualDemoError, match="account"):
            ig.manual()
        return
    if case == "missing":
        ig.fx = None
        with pytest.raises(ManualDemoError, match="fx_unavailable"):
            ig.manual().prepare_open(_EPIC, "SELL", "0.50", "6", "10")
        return
    ticket = ig.manual().prepare_open(_EPIC, "SELL", "0.50", "6", "10")
    if case == "stale":
        ig.fx = replace(ig.fx, observed_at_utc=_NOW - timedelta(minutes=5))
    elif case == "worse":
        ig.fx = replace(ig.fx, bid=Decimal("1.05"))
    else:
        ig.after_session = lambda: setattr(ig, "fx", None)
    with pytest.raises(ManualDemoNotSentError, match="fx_changed|fx_unavailable"):
        ig.manual().submit(ticket, openings_blocked=False)
    assert not ig.writes and not ig.base().reconciliation_required()


@pytest.mark.parametrize("automatic", [False, True])
def test_foreign_cfd_converted_notional_and_published_fee_threshold(tmp_path, automatic):
    ig = _Gateway(tmp_path)
    _cross_currency(ig)
    ig.authorize_scanner = lambda ticket: ticket.scanner_signal_id == "scanner"

    def prepare():
        if automatic:
            scoped = ig.base().for_scanner_cfd(
                _EPIC, currency="USD", quote=ig.quote, allow_published_fee=True,
            )
            ticket = scoped.prepare_scanner_open(
                "TIGD" + "0" * 24, "BUY", signal_id="scanner",
                entry_band=(Decimal(3670), Decimal(3673)),
                stop_level=Decimal(3665), target_level=Decimal(3681),
            )
        else:
            scoped = ig.manual(fee=None, published=True)
            ticket = scoped.prepare_pending(_EPIC, "BUY", "0.25", "LIMIT", "3600", "6", "10")
        return scoped, ticket

    # Nominal USD 2,294.375 is EUR 2,039.444... on the adverse side of EUR/USD.
    ig.policy = replace(
        ig.policy, limit_kind=ExposureLimitKind.AMOUNT, max_amount=Decimal("2039.44"),
    )
    with pytest.raises(ManualDemoError, match="amount_cap"):
        prepare()
    ig.policy = replace(ig.policy, max_amount=Decimal("2039.45"))
    scoped, ticket = prepare()
    assert ticket.commission.per_unit_per_side == 0
    scoped.submit(ticket, openings_blocked=False)
    assert ig.writes[0][2]["currencyCode"] == "USD"
    assert ig.writes[0][2]["size"] == 0.25
    with pytest.raises(ManualDemoError, match="amount_cap"):
        prepare()


def test_minimum_published_notional_uses_pending_level_and_conversion(tmp_path):
    ig = _Gateway(tmp_path)
    _cross_currency(ig)
    with pytest.raises(ManualDemoError, match="costs_unavailable"):
        ig.manual(fee=None, published=True).prepare_pending(
            _EPIC, "BUY", "0.25", "LIMIT", "543", "6", "10",
        )
    assert not ig.writes


@pytest.mark.parametrize("unit, kind, pip, meaning, scale, point", [
    ("SHARES", "SHARES", "0.01", "0.01 USD", 1, "1"),
    ("SHARES", "SHARES", "0.01", "0.01 USD per share", 100, "0.01"),
    ("AMOUNT", "CURRENCIES", "0.0001", "0.0001 USD per EUR", 10000, "0.0001"),
])
def test_unit_quantity_sent_unchanged_with_proven_per_unit_value(
    tmp_path, unit, kind, pip, meaning, scale, point,
):
    ig = _Gateway(tmp_path, currency="USD")
    ig.market["instrument"].update(
        unit=unit, type=kind, contractSize="1", lotSize=1, onePipMeans=meaning,
        valueOfOnePip=f"USD {pip}",
    )
    ig.market["snapshot"]["scalingFactor"] = scale
    ig.market["dealingRules"].update(
        minDealSize={"value": 1, "unit": "POINTS"}, dealSizeIncrement=1,
    )
    scanner = ig.base().for_scanner_cfd(_EPIC, currency="USD", quote=ig.quote)
    assert scanner.verified_contract == ig.manual().verified_contract
    assert scanner.verified_contract.unit == unit
    assert scanner.verified_contract.point_value == Decimal(point)
    ticket = ig.manual().prepare_open(_EPIC, "BUY", "2", "6", "10")
    assert ticket.estimated_loss_at_stop == 2 * Decimal(point) * 6 + Decimal("0.40")
    position, = ig.manual().submit(ticket, openings_blocked=False)
    assert position.size == 2 and ig.writes[0][2]["size"] == 2
    assert ig.journal.list_events()[0].payload["cfd_contract"]["unit"] == unit


@pytest.mark.parametrize("details", [
    {"unit": "SHARES", "type": "INDICES"},
    {"contractSize": "2"}, {"lotSize": 10},
    {"onePipMeans": "0.01 EUR"}, {"valueOfOnePip": "USD 1"},
])
def test_unit_ambiguity_fails_closed(tmp_path, details):
    ig = _Gateway(tmp_path, currency="USD")
    ig.market["instrument"].update(
        unit="SHARES", type="SHARES", contractSize="1", lotSize=1,
        onePipMeans="0.01 USD", valueOfOnePip="USD 0.01",
    )
    ig.market["instrument"].update(details)
    assert cash_cfd_terms_from_market_details(ig.market, expected_epic=_EPIC) is None
    with pytest.raises(ManualDemoError):
        ig.manual()
    assert not ig.writes


def test_read_only_account_cannot_bind_manual_route(tmp_path):
    ig = _Gateway(tmp_path)
    ig.policy = AccountTradingPreferences()
    with pytest.raises(ManualDemoError, match="blocked"):
        ig.manual()
    assert not ig.writes


@pytest.mark.parametrize("kind", [
    "INDICES", "COMMODITIES", "CURRENCIES", "SHARES", "RATES", "SECTORS",
])
def test_verified_cfd_family_preserves_daily_expiry(tmp_path, kind):
    ig = _Gateway(tmp_path)
    ig.market["instrument"].update(type=kind, expiry="26-MAR-27", onePipMeans="1 Point")
    scanner = ig.base().for_scanner_cfd(_EPIC, currency="EUR", quote=ig.quote)
    assert scanner.verified_contract == ig.manual().verified_contract
    ticket = ig.manual().prepare_pending(_EPIC, "BUY", "0.5", "LIMIT", "3600", "6", "10")
    ig.manual().submit(ticket, openings_blocked=False)
    assert ig.writes[0][2]["expiry"] == "26-MAR-27"
    assert ig.base().working_orders()[0].expiry == "26-MAR-27"


@pytest.mark.parametrize("expiry", ["00-JAN-27", "29-FEB-27", "31-APR-27", "11-XYZ-27"])
def test_unverified_calendar_date_does_not_authorize_an_order(tmp_path, expiry):
    ig = _Gateway(tmp_path)
    ig.market["instrument"]["expiry"] = expiry
    with pytest.raises(ManualDemoError, match="product_unsupported"):
        ig.manual()
    assert not ig.writes


@pytest.mark.parametrize("kind", [
    "BINARY", "BUNGEE_INDICES", "KNOCKOUTS_SHARES", "OPT_RATES", "SPRINT_MARKET",
    "TEST_MARKET", "UNKNOWN",
])
def test_non_cfd_families_never_reclassified_by_expiry_or_quantity(tmp_path, kind):
    ig = _Gateway(tmp_path)
    ig.market["instrument"].update(type=kind, expiry="26-MAR-27")
    assert cash_cfd_terms_from_market_details(ig.market, expected_epic=_EPIC) is None
    with pytest.raises(ManualDemoError, match="product_unsupported"):
        ig.manual()
    assert not ig.writes


def test_forex_contract_value_requires_quote_contract_and_scale_to_agree(tmp_path):
    ig = _Gateway(tmp_path, currency="USD")
    details = ig.market["instrument"]
    details.update(
        type="CURRENCIES", contractSize="100000", lotSize=1, valueOfOnePip="USD 10",
        onePipMeans="0.0001 USD per EUR",
    )
    ig.market["snapshot"]["scalingFactor"] = 10000
    ticket = ig.manual().prepare_open(_EPIC, "BUY", "0.25", "6", "10")
    assert ticket.estimated_loss_at_stop == Decimal("15.05")
    assert ticket.cfd_contract.point_value == 10
    for changes in (
        {"onePipMeans": "0.0001 EUR per USD"}, {"onePipMeans": "0.0001 USD per USD"},
        {"contractSize": "10000"}, {"valueOfOnePip": "USD 1"},
    ):
        modified = {**ig.market, "instrument": {**details, **changes}}
        assert cash_cfd_terms_from_market_details(modified, expected_epic=_EPIC) is None
    ig.market["snapshot"]["scalingFactor"] = 1
    assert cash_cfd_terms_from_market_details(ig.market, expected_epic=_EPIC) is None
    assert not ig.writes
