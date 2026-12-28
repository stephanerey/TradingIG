"""Broker evidence and mutations for supervised IG orders and verified cash CFDs."""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Callable
from copy import copy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from trading_ig_assistant.adapters.ig_rest import (
    IGAPIError,
    IGRestAdapter,
    IGSession,
    LiveTradingDisabledError,
    ig_base_url,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_navigation import SPOT_GOLD_REFERENCE_EPIC

PILOT_EPIC = "IX.D.CAC.IMF.IP"
PILOT_CURRENCY = "EUR"
PILOT_EXPIRY = "-"
PILOT_SIZE = Decimal("0.5")
_TRANSACTION_PAGE_SIZE = 100
_ACTIVITY_PAGE_SIZE = 50
_ORDER_HISTORY_PAGE_SIZE = 100
_MAX_DECIMAL = Decimal("1000000000")
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,64}")
_REFERENCE = re.compile(r"[A-Za-z0-9_-]{1,30}")
_EPIC = re.compile(r"[A-Za-z0-9._]{6,30}")
_CURRENCY = re.compile(r"[A-Z]{3}")
_DECIMAL_TEXT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
# Standard CFD families exposed by IG /markets/{epic} v3. Other product types
# (including options, knock-outs and bungees) require separate valuation rules.
_CFD_TYPES = frozenset({
    "INDICES", "COMMODITIES", "CURRENCIES", "SHARES", "RATES", "SECTORS",
})
_CASH_EXPIRIES = frozenset({"-", "DFB"})
_EXPIRY_MONTHS = (
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
)
_DATED_EXPIRY = re.compile(r"(?:([0-9]{2})-)?([A-Z]{3})-([0-9]{2})")
_FX_PIP = re.compile(
    r"(?P<amount>(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)) (?P<quote>[A-Z]{3}) per (?P<base>[A-Z]{3})",
)
_PIP_MEANING = re.compile(
    r"(?P<amount>(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)) "
    r"(?:index points?|points?|(?:[A-Z]{3}|[$€£])(?:\s*/\s*[A-Za-z ]+)?)",
    re.IGNORECASE,
)
_CURRENCY_MARKERS = {"EUR": ("€",), "USD": ("US$", "$"), "GBP": ("£",)}
_ISO_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})?"
)
_ISO_ORDER_EXPIRATION = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?"
    r"(?:Z|[+-][0-9]{2}:[0-9]{2})?"
)
_WORKING_ORDERS_PATH = "/workingorders"
_WORKING_ORDERS_OTC_PATH = f"{_WORKING_ORDERS_PATH}/otc"
_WORKING_ORDER_TYPES = ("LIMIT", "STOP")
_GOOD_TILL_CANCELLED = "GOOD_TILL_CANCELLED"
_GOOD_TILL_DATE = "GOOD_TILL_DATE"
_EUR_AMOUNT = re.compile(
    r"(?P<sign>[+-]?)(?:€\s*)?(?P<value>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)"
)


class DemoScopeError(LiveTradingDisabledError):
    """The active session or trade is outside the authorized manual pilot."""


class CfdQualificationError(DemoScopeError):
    def __init__(self, reason: str, field: str, detail: str = "invalid") -> None:
        super().__init__("The exact IG CFD could not be qualified.")
        self.reason = reason
        self.field = field
        self.detail = detail


class DemoPreflightError(DemoScopeError):
    """A preflight read failed before the transport could send any mutation."""


class DemoProtocolError(IGAPIError):
    """IG evidence is missing, unverified or malformed."""


@dataclass(frozen=True)
class DemoDistance:
    value: Decimal
    unit: str


@dataclass(frozen=True)
class DemoMarket:
    epic: str
    expiry: str
    instrument_type: str
    currencies: tuple[str, ...]
    bid: Decimal | None
    offer: Decimal | None
    status: str
    delay_minutes: int
    update_time: str | None
    min_size: Decimal
    min_stop: DemoDistance
    max_stop: DemoDistance
    lot_size: Decimal
    contract_size: Decimal
    value_of_one_pip: str
    one_pip_means: str
    force_open_allowed: bool
    stops_limits_allowed: bool
    market_order_allowed: bool
    scaling_factor: Decimal = Decimal(1)
    decimal_places: int = 2
    max_size: Decimal | None = None
    size_step: Decimal | None = None


@dataclass(frozen=True)
class VerifiedCfdContract:
    epic: str
    expiry: str
    instrument_type: str
    currency: str
    minimum_size: Decimal
    point_value: Decimal
    contract_size: Decimal
    lot_size: Decimal = Decimal(1)
    decimal_places: int = 2
    scaling_factor: Decimal = Decimal(1)
    max_size: Decimal | None = None
    size_step: Decimal | None = None
    unit: str = "CONTRACTS"
    # The journal retains the economic terms, never the active catalogue proof.
    _demo_commodity_kind: str | None = field(default=None, compare=False, repr=False)

    def accepts_size(self, size: Decimal, *, manual: bool) -> bool:
        if not isinstance(size, Decimal) or not size.is_finite():
            return False
        if not manual:
            return size == self.minimum_size
        if size < self.minimum_size or self.max_size is not None and size > self.max_size:
            return False
        try:
            _outbound_decimal(size)
            return self.size_step is None or (size - self.minimum_size) % self.size_step == 0
        except (DemoScopeError, ArithmeticError):
            return False


@dataclass(frozen=True)
class _DemoUnitProfile:
    instrument_type: str
    expiry: str
    currency: str
    minimum_size: Decimal
    decimal_places: int
    pip_description: str
    commodity_kind: str | None = None


# Exact public DEMO v2/v3 instrument fields observed on 18 Dec 2026. A trading
# name, an asset family or a single currency code alone never selects a profile.
_DEMO_UNIT_PROFILES = {
    SPOT_GOLD_REFERENCE_EPIC: _DemoUnitProfile(
        "CURRENCIES", "-", "USD", Decimal("0.1"), 2, "1", "spot_gold",
    ),
    "IX.D.NASDAQ.IEN.IP": _DemoUnitProfile(
        "INDICES", "-", "USD", Decimal("0.2"), 1, "1 Index Point",
    ),
    "EN.D.CL.FWE3.IP": _DemoUnitProfile(
        "COMMODITIES", "JAN-27", "EUR", Decimal(1), 1, "1 cent per barrel", "oil_future",
    ),
}


def _demo_unit_profile(
    terms: DemoMarket | VerifiedCfdContract, environment: IGEnvironment | None,
) -> _DemoUnitProfile | None:
    if environment is not IGEnvironment.DEMO:
        return None
    profile = _DEMO_UNIT_PROFILES.get(terms.epic)
    # The same EPIC was reassigned. The 21/22 Dec DEMO v2 and v3 snapshots
    # attest the same unit on APR-27 only. This never certifies tradability.
    if terms.epic == "EN.D.CL.FWE3.IP" and terms.expiry == "APR-27":
        profile = _DemoUnitProfile(
            "COMMODITIES", "APR-27", "EUR", Decimal(1), 1, "1 cent per barrel", "oil_future",
        )
    if (
        profile is None or terms.instrument_type != profile.instrument_type
        or terms.expiry != profile.expiry or terms.decimal_places != profile.decimal_places
        or not terms.scaling_factor == terms.contract_size == terms.lot_size == Decimal(1)
    ):
        return None
    if isinstance(terms, DemoMarket):
        if (
            terms.currencies != (profile.currency,) or terms.min_size != profile.minimum_size
            or terms.one_pip_means != profile.pip_description
            or terms.value_of_one_pip != "1.00"
        ):
            return None
    elif (
        terms.unit != "CONTRACTS" or terms.currency != profile.currency
        or terms.minimum_size != profile.minimum_size or terms.point_value != Decimal(1)
    ):
        return None
    return profile


def demo_commodity_fee_kind(
    contract: VerifiedCfdContract | None, environment: IGEnvironment | None,
) -> str | None:
    """Identify a verified DEMO commodity for its separate tariff check."""
    if not isinstance(contract, VerifiedCfdContract) or not contract._demo_commodity_kind:
        return None
    profile = _demo_unit_profile(contract, environment)
    if profile is None or profile.commodity_kind != contract._demo_commodity_kind:
        return None
    return profile.commodity_kind


@dataclass(frozen=True)
class DemoPosition:
    deal_id: str = field(repr=False)
    deal_reference: str = field(repr=False)
    epic: str
    direction: OrderDirection
    size: Decimal
    currency: str
    level: Decimal
    stop_level: Decimal | None
    limit_level: Decimal | None
    controlled_risk: bool
    trailing: bool
    instrument_type: str
    contract_size: Decimal
    market_status: str
    expiry: str = PILOT_EXPIRY


@dataclass(frozen=True)
class DemoWorkingOrder:
    deal_id: str = field(repr=False)
    epic: str
    direction: OrderDirection
    size: Decimal
    currency: str
    level: Decimal
    order_type: str
    stop_distance: Decimal | None
    limit_distance: Decimal | None
    time_in_force: str
    good_till_date_utc: datetime | None
    guaranteed_stop: bool
    dma: bool
    instrument_type: str
    expiry: str


@dataclass(frozen=True)
class DemoConfirmation:
    deal_reference: str = field(repr=False)
    deal_id: str | None = field(repr=False)
    deal_status: str
    status: str | None
    direction: OrderDirection | None
    epic: str | None
    size: Decimal | None
    level: Decimal | None
    stop_level: Decimal | None
    affected_deals: tuple[tuple[str, str], ...] = field(repr=False)
    reason: str | None = field(default=None, repr=False)
    limit_level: Decimal | None = None


@dataclass(frozen=True)
class DemoDayLedger:
    net_pnl: Decimal
    has_overnight_trade: bool
    has_non_trade_transactions: bool
    transaction_count: int


@dataclass(frozen=True)
class DemoActivity:
    deal_reference: str | None = field(repr=False)
    epic: str | None
    currency: str | None
    activity_type: str
    status: str
    channel: str
    direction: OrderDirection | None
    size: Decimal | None
    stop_level: Decimal | None
    affected_deals: tuple[tuple[str, str], ...] = field(repr=False)
    occurred_at_utc: datetime | None = None
    level: Decimal | None = None
    market_name: str | None = None


@dataclass(frozen=True)
class DemoOrderHistory:
    activities: tuple[DemoActivity, ...]
    truncated: bool


@dataclass(frozen=True)
class IGClosedTrade:
    reference: str = field(repr=False)
    closed_at_utc: datetime
    name: str
    currency: str
    realized_pnl: Decimal
    entry: Decimal | None
    exit: Decimal | None
    opened_at_utc: datetime | None = None
    signed_size: Decimal | None = None


@dataclass(frozen=True)
class IGClosedTrades:
    rows: tuple[IGClosedTrade, ...]
    truncated: bool


class IGManualDemoAdapter:
    """Use the already active IG DEMO session for a single attested account."""

    _environment = IGEnvironment.DEMO

    def __init__(self, adapter: IGRestAdapter, account_id: str) -> None:
        self._adapter = adapter
        self._account_id = account_id
        self._account_currency = PILOT_CURRENCY
        self._session = adapter.session
        self._cfd_contract: VerifiedCfdContract | None = None
        self._manual_cfd = False
        self._require_scope()

    @property
    def environment(self) -> IGEnvironment:
        return self._environment

    @property
    def cfd_contract(self) -> VerifiedCfdContract | None:
        return self._cfd_contract

    def for_scanner_cfd(
        self, epic: str, *, currency: str, account_currency: str | None = None,
    ) -> IGManualDemoAdapter:
        return self._for_verified_cfd(
            epic, currency=currency, account_currency=account_currency, manual=False,
        )

    def for_manual_cfd(
        self, epic: str, *, currency: str, account_currency: str | None = None,
    ) -> IGManualDemoAdapter:
        return self._for_verified_cfd(
            epic, currency=currency, account_currency=account_currency, manual=True,
        )

    def _for_verified_cfd(
        self, epic: str, *, currency: str, account_currency: str | None, manual: bool,
    ) -> IGManualDemoAdapter:
        return self._bind_cfd(
            epic, currency=currency, account_currency=account_currency, manual=manual
        )[0]

    def _bind_cfd(
        self, epic: str, *, currency: str, account_currency: str | None, manual: bool,
    ) -> tuple[IGManualDemoAdapter, DemoMarket]:
        """Bind one exact CFD and order route to the original authenticated account."""
        _identifier(epic, _EPIC)
        _currency(currency)
        account_currency = currency if account_currency is None else _currency(account_currency)
        # Session and ledger remain in account currency. The service qualifies the
        # FX pair and quote and must recheck the risk in the pre-submission guard.
        if self._cfd_contract is not None:
            if (epic, currency, account_currency, manual) != (
                self._cfd_contract.epic, self._cfd_contract.currency,
                self._account_currency, self._manual_cfd,
            ):
                raise DemoScopeError("The exact CFD scope cannot be widened.")
            return self, self.market(epic)
        accounts = tuple(
            account for account in self.accounts() if account.account_id == self._account_id
        )
        if len(accounts) != 1 or (
            accounts[0].account_type != "CFD" or accounts[0].currency != account_currency
            or accounts[0].raw.get("status") != "ENABLED"
        ):
            raise DemoScopeError("IG did not attest an enabled CFD account in the exact currency.")
        market, instrument = self._read_market(epic)
        verified = copy(self)
        verified._manual_cfd = manual
        verified._account_currency = account_currency
        verified._cfd_contract = _verify_cfd(
            market, instrument, currency, environment=self.environment,
        )
        verified._require_scope()
        return verified, market

    def accounts(self) -> tuple[Account, ...]:
        return tuple(
            _parse_account(item)
            for item in _objects(self._request("GET", "/accounts", version="1").get("accounts"))
        )

    def market(self, epic: str) -> DemoMarket:
        contract = self._cfd_contract
        if epic != (contract.epic if contract is not None else PILOT_EPIC):
            raise DemoScopeError("IG market lies outside the authorized exact contract scope.")
        market, instrument = self._read_market(epic)
        if contract is not None:
            current = _verify_cfd(
                market, instrument, contract.currency, environment=self.environment,
            )
            if current != contract or current._demo_commodity_kind != contract._demo_commodity_kind:
                raise DemoScopeError("The verified IG CFD contract terms have changed.")
        return market

    def _read_market(self, epic: str) -> tuple[DemoMarket, dict[str, Any]]:
        body = self._request("GET", f"/markets/{_identifier(epic, _EPIC)}", version="3")
        market = _parse_market(body)
        if market.epic != epic or body.get("epic") not in (None, epic):
            raise DemoProtocolError("IG returned a different market from the exact EPIC requested.")
        return market, _object(body.get("instrument"))

    def positions(self) -> tuple[DemoPosition, ...]:
        body = self._request("GET", "/positions", version="2")
        positions = tuple(_parse_position(item) for item in _objects(body.get("positions")))
        if len({position.deal_id for position in positions}) != len(positions):
            raise DemoProtocolError("IG returned duplicate positions.")
        return positions

    def has_working_orders(self) -> bool:
        # Exposure is account-wide even when an order is outside the pilot.
        return bool(self._working_order_rows())

    def working_orders(self) -> tuple[DemoWorkingOrder, ...]:
        return tuple(_parse_working_order(row) for row in self._working_order_rows())

    def _working_order_rows(self) -> list[dict[str, Any]]:
        # IG's Java client and R07 attest the spelling used by the gateway.
        body = self._request("GET", _WORKING_ORDERS_PATH, version="2")
        keys = [key for key in ("workingOrders", "working-orders") if key in body]
        if len(keys) != 1:
            raise DemoProtocolError("IG working orders collection is missing or ambiguous.")
        rows = _objects(body[keys[0]])
        deal_ids = {
            _identifier(_object(row.get("workingOrderData")).get("dealId"), _IDENTIFIER)
            for row in rows
        }
        if len(deal_ids) != len(rows):
            raise DemoProtocolError("IG returned duplicate working orders.")
        return rows

    def daily_ledger(
        self, *, starts_at_utc: datetime, ends_at_utc: datetime, currency: str
    ) -> DemoDayLedger:
        if currency != self._account_currency:
            raise DemoScopeError("The IG ledger must use the authorized account currency.")
        _require_utc_range(starts_at_utc, ends_at_utc, maximum=timedelta(hours=25))
        query = urlencode(
            {
                "type": "ALL",
                "from": starts_at_utc.replace(tzinfo=None).isoformat(),
                "to": ends_at_utc.replace(tzinfo=None).isoformat(),
                "pageSize": _TRANSACTION_PAGE_SIZE,
                "pageNumber": 1,
            }
        )
        body = self._request("GET", f"/history/transactions?{query}", version="2")
        rows = _objects(body.get("transactions"))
        meta = _object(body.get("metadata"))
        page = _object(meta.get("pageData"))
        total_pages = _integer(page.get("totalPages"))
        if (
            _integer(meta.get("size")) != len(rows)
            or _integer(page.get("pageNumber")) != 1
            or _integer(page.get("pageSize")) != _TRANSACTION_PAGE_SIZE
            or len(rows) > _TRANSACTION_PAGE_SIZE
            or total_pages not in (0, 1)
            or (total_pages == 0 and rows)
        ):
            raise DemoProtocolError("IG transaction history completeness could not be verified.")

        net_pnl = Decimal(0)
        overnight = non_trade = False
        references: set[str] = set()
        for row in rows:
            closed = _utc_datetime(row.get("dateUtc"))
            reference = _identifier(row.get("reference"), _IDENTIFIER)
            if reference in references or not starts_at_utc <= closed <= ends_at_utc:
                raise DemoProtocolError(
                    "IG transaction history has duplicate or out-of-period rows."
                )
            references.add(reference)
            transaction_type = _string(row.get("transactionType"))
            cash_transaction = _boolean(row.get("cashTransaction"))
            localized_trade = (
                currency == PILOT_CURRENCY and transaction_type == "ORDRE"
                and row.get("currency") == "E"
            )
            if (transaction_type != "DEAL" and not localized_trade) or cash_transaction:
                non_trade = True
                continue
            if row.get("currency") != currency and not localized_trade:
                raise DemoProtocolError("IG trade currency differs from the ledger currency.")
            opened = _utc_datetime(row.get("openDateUtc"))
            if opened > closed:
                raise DemoProtocolError("IG transaction opening time follows its closing time.")
            overnight |= opened < starts_at_utc
            net_pnl += _money_for_currency(row.get("profitAndLoss"), currency, localized_trade)
        return DemoDayLedger(net_pnl, overnight, non_trade, len(rows))

    def recent_activity(
        self, *, starts_at_utc: datetime, ends_at_utc: datetime
    ) -> tuple[DemoActivity, ...]:
        _require_utc_range(starts_at_utc, ends_at_utc, maximum=timedelta(minutes=5))
        query = urlencode(
            {
                "from": starts_at_utc.replace(tzinfo=None).isoformat(),
                "to": ends_at_utc.replace(tzinfo=None).isoformat(),
                "detailed": "true",
                "filter": "status==ACCEPTED;channel==PUBLIC_WEB_API",
                "pageSize": _ACTIVITY_PAGE_SIZE,
            }
        )
        body = self._request("GET", f"/history/activity?{query}", version="3")
        rows = _objects(body.get("activities"))
        paging = _object(_object(body.get("metadata")).get("paging"))
        if paging.get("next") not in (None, "") or len(rows) >= _ACTIVITY_PAGE_SIZE:
            raise DemoProtocolError("IG activity history completeness could not be verified.")
        activities = []
        for row in rows:
            occurred = _utc_datetime(row.get("date"))
            if not starts_at_utc <= occurred <= ends_at_utc:
                raise DemoProtocolError("IG activity history contains an out-of-period row.")
            activities.append(_parse_activity(row, occurred))
        return tuple(activities)

    def order_history(
        self, *, starts_at_utc: datetime, ends_at_utc: datetime
    ) -> DemoOrderHistory:
        """Return recent DEMO position and working-order activity as one bounded page."""

        _require_utc_range(starts_at_utc, ends_at_utc, maximum=timedelta(days=30))
        query = urlencode(
            {
                "from": starts_at_utc.replace(tzinfo=None).isoformat(),
                "to": ends_at_utc.replace(tzinfo=None).isoformat(),
                "detailed": "true",
                "pageSize": _ORDER_HISTORY_PAGE_SIZE,
            }
        )
        body = self._request("GET", f"/history/activity?{query}", version="3")
        rows = _objects(body.get("activities"))
        paging = _object(_object(body.get("metadata")).get("paging"))
        if "next" not in paging or len(rows) > _ORDER_HISTORY_PAGE_SIZE:
            raise DemoProtocolError("IG order history is missing bounded paging metadata.")
        continuation = _optional_string(paging["next"]) if paging["next"] != "" else None
        activities = []
        for row in rows:
            if row.get("type") not in (
                "POSITION", "EDIT_STOP_AND_LIMIT", "WORKING_ORDER", "SYSTEM",
            ):
                continue
            if row.get("epic") is None and row.get("type") == "SYSTEM":
                continue
            occurred = _utc_datetime(row.get("date"))
            if not starts_at_utc <= occurred <= ends_at_utc:
                raise DemoProtocolError("IG order history contains an out-of-period row.")
            activities.append(_parse_activity(row, occurred, include_trade_fields=True))
        return DemoOrderHistory(tuple(activities), truncated=continuation is not None)

    def closed_trades(
        self, *, starts_at_utc: datetime, ends_at_utc: datetime, currency: str | None = None,
        position_fills: bool = False,
    ) -> IGClosedTrades:
        """Read one bounded, currency-qualified page of realized broker records."""
        _require_utc_range(starts_at_utc, ends_at_utc, maximum=timedelta(days=30))
        if currency is None:
            currency = self._account_currency
        elif currency != self._account_currency:
            _currency(currency)
            if self._cfd_contract is not None or not any(
                account.account_id == self._account_id and account.currency == currency
                for account in self.accounts()
            ):
                raise DemoProtocolError("IG did not attest the history account currency.")
        query = urlencode({
            "type": "ALL_DEAL",
            "from": starts_at_utc.replace(tzinfo=None).isoformat(),
            "to": ends_at_utc.replace(tzinfo=None).isoformat(),
            "pageSize": _TRANSACTION_PAGE_SIZE,
            "pageNumber": 1,
        })
        body = self._request("GET", f"/history/transactions?{query}", version="2")
        rows = _objects(body.get("transactions"))
        meta = _object(body.get("metadata"))
        page = _object(meta.get("pageData"))
        total_pages = _integer(page.get("totalPages"))
        if (
            _integer(meta.get("size")) != len(rows)
            or _integer(page.get("pageNumber")) != 1
            or _integer(page.get("pageSize")) != _TRANSACTION_PAGE_SIZE
            or len(rows) > _TRANSACTION_PAGE_SIZE
            or (total_pages == 0 and rows)
        ):
            raise DemoProtocolError("IG transaction history metadata is inconsistent.")
        trades = []
        seen: set[str] = set()
        for row in rows:
            transaction_type = _string(row.get("transactionType"))
            cash_transaction = _boolean(row.get("cashTransaction"))
            if transaction_type not in ("DEAL", "ORDRE") or cash_transaction:
                continue
            localized = transaction_type == "ORDRE"
            if (localized and currency != PILOT_CURRENCY) or row.get("currency") != (
                "E" if localized else currency
            ):
                raise DemoProtocolError("The account currency cannot consolidate this transaction.")
            closed = _utc_datetime(row.get("dateUtc"))
            reference = _identifier(row.get("reference"), _IDENTIFIER)
            # An individual position may be reduced at distinct timestamps. A repeated
            # timestamp remains ambiguous. V1 keeps its unique-reference contract.
            identity = f"{reference}|{closed.isoformat()}" if position_fills else reference
            if identity in seen or not starts_at_utc <= closed <= ends_at_utc:
                raise DemoProtocolError("IG returned duplicate or out-of-period trade references.")
            seen.add(identity)
            opened_at = row.get("openDateUtc")
            opened = _utc_datetime(opened_at) if opened_at is not None else None
            if opened is not None and opened > closed:
                raise DemoProtocolError("IG transaction opening time follows its closing time.")
            trades.append(IGClosedTrade(
                reference, closed, _string(row.get("instrumentName")), currency,
                _money_for_currency(row.get("profitAndLoss"), currency, localized),
                _optional_positive(row.get("openLevel")), _optional_positive(row.get("closeLevel")),
                opened, _closed_trade_size(row.get("size")),
            ))
        return IGClosedTrades(tuple(trades), truncated=total_pages > 1)

    def open_session_position(
        self, *, account_currency: str,
        check_market: Callable[[VerifiedCfdContract, DemoMarket], None],
        **order,
    ) -> str:
        """One DEMO preflight for one guarded opening, with no cross-attempt cache."""
        if (
            self.environment is not IGEnvironment.DEMO or self._cfd_contract is not None
            or order.get("fixed_levels") is None or order.get("before_send") is None
        ):
            raise DemoPreflightError("Ouverture de séance DÉMO non vérifiée")
        exact, market = self._bind_cfd(
            order["epic"], currency=order["currency"], account_currency=account_currency,
            manual=True,
        )
        if exact.cfd_contract is None:
            raise DemoPreflightError("Contrat DÉMO non qualifié")
        check_market(exact.cfd_contract, market)
        return exact._open_position(market, **order)

    def open_position(
        self,
        *,
        epic: str,
        expiry: str,
        currency: str,
        direction: OrderDirection,
        size: Decimal,
        stop_distance: Decimal,
        deal_reference: str,
        limit_distance: Decimal | None = None,
        before_send: Callable[[], None] | None = None,
        fixed_levels: tuple[Decimal, Decimal] | None = None,
    ) -> str:
        return self._open_position(
            None, epic=epic, expiry=expiry, currency=currency, direction=direction, size=size,
            stop_distance=stop_distance, deal_reference=deal_reference,
            limit_distance=limit_distance, before_send=before_send, fixed_levels=fixed_levels,
        )

    def _open_position(
        self,
        bound_market: DemoMarket | None,
        /,
        *,
        epic: str,
        expiry: str,
        currency: str,
        direction: OrderDirection,
        size: Decimal,
        stop_distance: Decimal,
        deal_reference: str,
        limit_distance: Decimal | None = None,
        before_send: Callable[[], None] | None = None,
        fixed_levels: tuple[Decimal, Decimal] | None = None,
    ) -> str:
        if not isinstance(direction, OrderDirection):
            raise DemoScopeError("Manual IG requires a recognized order direction.")
        contract = self._cfd_contract
        if contract is None:
            _require_pilot_instrument(epic, expiry, currency)
            if not isinstance(size, Decimal) or not size.is_finite() or size != PILOT_SIZE:
                raise DemoScopeError("Manual IG requires the exact pilot trade size.")
        else:
            _require_cfd_instrument(contract, epic, expiry, currency)
            if not contract.accepts_size(size, manual=self._manual_cfd):
                raise DemoScopeError("IG trade size is outside the verified CFD scope.")
            market = bound_market if bound_market is not None else self.market(epic)
            if not (
                market.epic == epic and market.status == "TRADEABLE" and market.delay_minutes == 0
                and market.force_open_allowed and market.stops_limits_allowed
                and market.market_order_allowed
            ):
                raise DemoScopeError("IG does not permit a protected market opening on this CFD.")
        reference = _identifier(deal_reference, _REFERENCE)
        body = {
            "currencyCode": currency,
            "dealReference": reference,
            "direction": direction.value,
            "epic": epic,
            "expiry": expiry,
            "forceOpen": True,
            "guaranteedStop": False,
            "orderType": "MARKET",
            "size": _outbound_decimal(size),
            "stopDistance": _outbound_decimal(stop_distance),
            "timeInForce": "FILL_OR_KILL",
            "trailingStop": False,
        }
        if limit_distance is not None:
            body["limitDistance"] = _outbound_decimal(limit_distance)
        if fixed_levels is not None:
            if (
                self.environment is not IGEnvironment.DEMO or contract is None
                or not self._manual_cfd or before_send is None or limit_distance is None
            ):
                raise DemoScopeError("Fixed levels require a scoped DEMO contract and guard.")
            stop, target = fixed_levels
            sign = 1 if direction is OrderDirection.BUY else -1
            if (
                stop_distance <= 0 or limit_distance <= 0
                or (target - stop) * sign != stop_distance + limit_distance
            ):
                raise DemoScopeError("Inconsistent absolute protection levels.")
            del body["stopDistance"], body["limitDistance"]
            body["stopLevel"] = _outbound_decimal(stop)
            body["limitLevel"] = _outbound_decimal(target)
        ack = self._mutation(
            "POST", "/positions/otc", version="2", body=body, before_send=before_send
        )
        if ack != reference:
            raise DemoProtocolError("IG acknowledgement differs from the requested deal reference.")
        return ack

    def tighten_stop(
        self,
        position: DemoPosition,
        stop_level: Decimal,
        *,
        before_send: Callable[[], None] | None = None,
    ) -> str:
        self._require_execution_position(position)
        level = _outbound_decimal(stop_level)
        current = position.stop_level
        if (
            position.controlled_risk is not False
            or position.trailing is not False
            or current is None
            or not current.is_finite()
            or (position.direction is OrderDirection.BUY and stop_level <= current)
            or (position.direction is OrderDirection.SELL and stop_level >= current)
        ):
            raise DemoScopeError("Manual IG may only tighten an existing normal fixed stop.")
        body: dict[str, Any] = {"guaranteedStop": False, "trailingStop": False, "stopLevel": level}
        if position.limit_level is not None:
            body["limitLevel"] = _outbound_decimal(position.limit_level)
        return self._mutation(
            "PUT",
            f"/positions/otc/{position.deal_id}",
            version="2",
            body=body,
            before_send=before_send,
        )

    def create_working_order(
        self,
        *,
        epic: str,
        direction: OrderDirection,
        size: Decimal,
        order_type: str,
        level: Decimal,
        stop_distance: Decimal,
        limit_distance: Decimal | None = None,
        good_till_date_utc: datetime | None = None,
        deal_reference: str,
        before_send: Callable[[], None] | None = None,
    ) -> str:
        self._require_working_order_scope()
        if not isinstance(direction, OrderDirection):
            raise DemoScopeError("Manual IG requires a recognized order direction.")
        contract = self._cfd_contract
        if contract is None:
            _require_pilot_instrument(epic, PILOT_EXPIRY, PILOT_CURRENCY)
            if not isinstance(size, Decimal) or not size.is_finite() or size != PILOT_SIZE:
                raise DemoScopeError("Manual IG requires the exact pilot trade size.")
        else:
            if epic != contract.epic or not contract.accepts_size(size, manual=True):
                raise DemoScopeError("IG working order differs from the verified CFD.")
            self._require_pending_market(epic, editing=False)
        reference = _identifier(deal_reference, _REFERENCE)
        body = _working_order_body(
            order_type, level, stop_distance, limit_distance, good_till_date_utc,
        )
        body.update(
            currencyCode=self._execution_currency,
            dealReference=reference,
            direction=direction.value,
            epic=epic,
            expiry=contract.expiry if contract is not None else PILOT_EXPIRY,
            forceOpen=True,
            size=_outbound_decimal(size),
        )
        ack = self._mutation(
            "POST", _WORKING_ORDERS_OTC_PATH, version="2", body=body, before_send=before_send,
        )
        if ack != reference:
            raise DemoProtocolError("IG acknowledgement differs from the requested deal reference.")
        return ack

    def update_working_order(
        self,
        order: DemoWorkingOrder,
        *,
        level: Decimal,
        stop_distance: Decimal,
        limit_distance: Decimal | None,
        before_send: Callable[[], None] | None = None,
    ) -> str:
        self._require_working_order_scope(order)
        if self._cfd_contract is not None:
            self._require_pending_market(order.epic, editing=True)
        body = _working_order_body(
            order.order_type, level, stop_distance, limit_distance, order.good_till_date_utc,
        )
        if (
            (order.stop_distance is not None and stop_distance > order.stop_distance)
            or (order.limit_distance is not None and limit_distance is None)
        ):
            raise DemoScopeError("Manual IG requires the existing order protections.")
        return self._mutation(
            "PUT",
            f"{_WORKING_ORDERS_OTC_PATH}/{order.deal_id}",
            version="2",
            body=body,
            before_send=before_send,
        )

    def cancel_working_order(
        self,
        order: DemoWorkingOrder,
        *,
        before_send: Callable[[], None] | None = None,
    ) -> str:
        self._require_working_order_scope(order)
        return self._mutation(
            "DELETE",
            f"{_WORKING_ORDERS_OTC_PATH}/{order.deal_id}",
            version="2",
            before_send=before_send,
        )

    def close_position(
        self, position: DemoPosition, *, before_send: Callable[[], None] | None = None
    ) -> str:
        self._require_execution_position(position)
        direction = (
            OrderDirection.SELL if position.direction is OrderDirection.BUY else OrderDirection.BUY
        )
        body = {
            "dealId": position.deal_id,
            "direction": direction.value,
            "orderType": "MARKET",
            "size": _outbound_decimal(position.size),
            "timeInForce": "FILL_OR_KILL",
        }
        return self._mutation(
            "POST",
            "/positions/otc",
            version="1",
            body=body,
            extra_headers={"_method": "DELETE"},
            before_send=before_send,
        )

    def confirmation(self, deal_reference: str) -> DemoConfirmation:
        reference = _identifier(deal_reference, _REFERENCE)
        body = self._request("GET", f"/confirms/{reference}", version="1")
        return _parse_confirmation(body, reference)

    @property
    def _execution_currency(self) -> str:
        return self._cfd_contract.currency if self._cfd_contract is not None else PILOT_CURRENCY

    def _require_working_order_scope(self, order: DemoWorkingOrder | None = None) -> None:
        if self._cfd_contract is None:
            if order is not None:
                _require_pilot_working_order(order)
            return
        if not self._manual_cfd:
            raise DemoScopeError("Scanner cash CFD scope supports market positions only.")
        if order is not None:
            _identifier(order.deal_id, _IDENTIFIER)
            if not matches_cfd_working_order(order, self._cfd_contract):
                raise DemoScopeError("IG working order differs from the verified CFD.")

    def _require_pending_market(self, epic: str, *, editing: bool) -> None:
        market = self.market(epic)
        if (
            market.status != "TRADEABLE" and not (editing and market.status == "EDITS_ONLY")
            or market.delay_minutes != 0 or not market.force_open_allowed
            or not market.stops_limits_allowed
        ):
            raise DemoScopeError("IG does not permit this protected working order.")

    def _require_execution_position(self, position: DemoPosition) -> None:
        contract = self._cfd_contract
        if contract is None:
            _require_pilot_position(position)
            return
        _require_cfd_instrument(contract, position.epic, position.expiry, position.currency)
        _identifier(position.deal_id, _IDENTIFIER)
        if (
            position.instrument_type != contract.instrument_type
            or position.contract_size != contract.contract_size
            or not isinstance(position.direction, OrderDirection)
            or not isinstance(position.size, Decimal)
            or not position.size.is_finite() or position.size <= 0
        ):
            raise DemoScopeError("IG position does not attest the verified CFD terms.")

    def _mutation(
        self,
        method: str,
        path: str,
        *,
        version: str,
        body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        before_send: Callable[[], None] | None = None,
    ) -> str:
        if self.environment is IGEnvironment.LIVE and before_send is None:
            raise DemoPreflightError("Manual LIVE requires a pre-submission confirmation guard.")
        if (
            self._manual_cfd or self._execution_currency != self._account_currency
        ) and before_send is None:
            raise DemoPreflightError("Manual CFD requires a pre-submission confirmation guard.")
        # Keep a local login, logout or account switch from interleaving with the attestation/write.
        with self._adapter._session_lock:
            try:
                session = self._request("GET", "/session", version="1")
            except (DemoScopeError, DemoProtocolError):
                raise DemoPreflightError(
                    "IG session attestation failed before submission."
                ) from None
            if (
                session.get("accountId") != self._account_id
                or session.get("currency") != self._account_currency
            ):
                raise DemoPreflightError(
                    "IG did not attest the permitted account and currency."
                )
            if before_send is not None:
                before_send()
            if self.environment is IGEnvironment.LIVE:
                try:
                    self._require_scope()
                except DemoScopeError:
                    raise DemoPreflightError(
                        "Manual LIVE scope changed before submission."
                    ) from None
            response = self._request(
                method, path, version=version, body=body, extra_headers=extra_headers
            )
        return _identifier(response.get("dealReference"), _REFERENCE)

    def _require_scope(self) -> IGSession:
        if (
            self._adapter.environment is not self.environment
            or self._adapter.base_url != ig_base_url(self.environment)
        ):
            raise DemoScopeError("Manual execution requires the official IG profile endpoint.")
        session = self._adapter.session
        if (
            not self._account_id
            or session is None
            or session is not self._session
            or session.current_account_id != self._account_id
            or self._adapter.read_only is not True
        ):
            raise DemoScopeError(
                "Manual execution requires the original authenticated IG account."
            )
        return session

    def _request(
        self,
        method: str,
        path: str,
        *,
        version: str,
        body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        session = self._require_scope()
        try:
            response = self._adapter._request(
                method,
                path,
                version=version,
                json_body=body,
                extra_headers=extra_headers,
                manual_scope=(self.environment, session),
            )
        except LiveTradingDisabledError:
            raise DemoScopeError(
                "The original authenticated IG session is required."
            ) from None
        except (IGAPIError, OSError, ValueError):
            raise DemoProtocolError("IG did not return a usable manual order response.") from None
        self._require_scope()
        if not 200 <= response.status_code < 300:
            raise DemoProtocolError("IG did not return a successful HTTP status.")
        return _object(response.body)


class IGManualLiveAdapter(IGManualDemoAdapter):
    """Use the exact LIVE session while an opted-in runtime operation owns it."""

    _environment = IGEnvironment.LIVE

    def __init__(
        self, adapter: IGRestAdapter, account_id: str, *, authorize: Callable[[], bool]
    ) -> None:
        self._authorize = authorize
        super().__init__(adapter, account_id)

    def _require_scope(self) -> IGSession:
        if self._authorize() is not True:
            raise DemoScopeError("Manual LIVE authorization is no longer active.")
        return super()._require_scope()


def _size_rule(rules: dict[str, Any], key: str) -> Decimal | None:
    raw = rules.get(key)
    if raw is None:
        return None
    if isinstance(raw, dict):
        if raw.get("unit") != "POINTS":
            raise DemoProtocolError("IG returned an unsupported dealing-size unit.")
        raw = raw.get("value")
    return _positive(raw)


class _CfdFieldError(DemoProtocolError):
    """Report only a fixed public path, never a value returned by the broker."""

    def __init__(self, field: str, detail: str = "invalid") -> None:
        super().__init__("IG returned unverifiable CFD terms.")
        self.field = field
        self.detail = detail


def _market_field(row: dict[str, Any], path: str, parse: Any) -> Any:
    key = path.rsplit('.', 1)[-1]
    try:
        return parse(row.get(key))
    except (DemoProtocolError, ArithmeticError, ValueError) as exc:
        raise _CfdFieldError(path, "missing" if key not in row else "invalid") from exc


def _market_size_rule(rules: dict[str, Any], key: str) -> Decimal | None:
    try:
        return _size_rule(rules, key)
    except (DemoProtocolError, ArithmeticError, ValueError) as exc:
        raise _CfdFieldError(f"dealingRules.{key}") from exc


def _parse_market(body: dict[str, Any]) -> DemoMarket:
    instrument = _market_field(body, "instrument", _object)
    snapshot = _market_field(body, "snapshot", _object)
    rules = _market_field(body, "dealingRules", _object)
    minimum_size = _market_field(rules, "dealingRules.minDealSize", _distance)
    # minStepDistance is a price distance, never a quantity increment.
    maximum_size = _market_size_rule(rules, "maxDealSize")
    size_step = _market_size_rule(rules, "dealSizeIncrement")
    if maximum_size is not None and maximum_size < minimum_size.value:
        raise _CfdFieldError("dealingRules.maxDealSize", "inconsistent")
    preference = rules.get("marketOrderPreference")
    currencies = tuple(
        _market_field(item, "instrument.currencies[].code", _currency)
        for item in _market_field(instrument, "instrument.currencies", _objects)
    )
    if minimum_size.unit != "POINTS":
        raise _CfdFieldError("dealingRules.minDealSize.unit")
    if not currencies:
        raise _CfdFieldError("instrument.currencies", "empty")
    if preference not in ("AVAILABLE_DEFAULT_OFF", "AVAILABLE_DEFAULT_ON", "NOT_AVAILABLE"):
        raise _CfdFieldError(
            "dealingRules.marketOrderPreference",
            "invalid" if "marketOrderPreference" in rules else "missing",
        )
    bid = _market_field(snapshot, "snapshot.bid", _optional_positive)
    offer = _market_field(snapshot, "snapshot.offer", _optional_positive)
    if bid is not None and offer is not None and offer < bid:
        raise _CfdFieldError("snapshot.offer", "inverted")
    min_stop = _market_field(rules, "dealingRules.minNormalStopOrLimitDistance", _distance)
    max_stop = _market_field(rules, "dealingRules.maxStopOrLimitDistance", _distance)
    if min_stop.unit == max_stop.unit and min_stop.value > max_stop.value:
        raise _CfdFieldError("dealingRules.maxStopOrLimitDistance", "inconsistent")
    return DemoMarket(
        epic=_market_field(instrument, "instrument.epic", _string),
        expiry=_market_field(instrument, "instrument.expiry", _string),
        instrument_type=_market_field(instrument, "instrument.type", _string),
        currencies=currencies,
        bid=bid,
        offer=offer,
        status=_market_field(snapshot, "snapshot.marketStatus", _string),
        delay_minutes=_market_field(snapshot, "snapshot.delayTime", _integer),
        update_time=_market_field(snapshot, "snapshot.updateTime", _optional_string),
        min_size=minimum_size.value,
        min_stop=min_stop,
        max_stop=max_stop,
        lot_size=_market_field(instrument, "instrument.lotSize", _positive),
        contract_size=_market_field(instrument, "instrument.contractSize", _positive),
        value_of_one_pip=_market_field(instrument, "instrument.valueOfOnePip", _string),
        one_pip_means=_market_field(instrument, "instrument.onePipMeans", _string),
        force_open_allowed=_market_field(instrument, "instrument.forceOpenAllowed", _boolean),
        stops_limits_allowed=_market_field(instrument, "instrument.stopsLimitsAllowed", _boolean),
        market_order_allowed=preference != "NOT_AVAILABLE",
        scaling_factor=_market_field(snapshot, "snapshot.scalingFactor", _positive),
        decimal_places=_market_field(snapshot, "snapshot.decimalPlacesFactor", _integer),
        max_size=maximum_size, size_step=size_step,
    )


def cash_cfd_terms_from_market_details(
    body: dict[str, Any], *, expected_epic: str, currency: str | None = None,
    environment: IGEnvironment | None = None,
) -> VerifiedCfdContract | None:
    """Qualify an exact cash or dated CFD from one IG payload."""
    return qualify_cfd_details(
        body, expected_epic=expected_epic, currency=currency, environment=environment,
    )[0]


def qualify_cfd_details(
    body: dict[str, Any], *, expected_epic: str, currency: str | None = None,
    environment: IGEnvironment | None = None,
) -> tuple[VerifiedCfdContract | None, str | None]:
    """Return a closed diagnostic code, never a response payload or exception text."""
    result = inspect_cfd_details(
        body, expected_epic=expected_epic, currency=currency, environment=environment,
    )
    return result.terms, result.issue


@dataclass(frozen=True)
class CfdQualification:
    terms: VerifiedCfdContract | None
    issue: str | None
    field: str | None
    detail: str | None
    currency: str | None


def inspect_cfd_details(
    body: dict[str, Any], *, expected_epic: str, currency: str | None = None,
    environment: IGEnvironment | None = None,
) -> CfdQualification:
    """The account and native inspections call the exact same execution validator."""
    try:
        market = _parse_market(body)
        if market.epic != expected_epic or body.get("epic") not in (None, expected_epic):
            path = "instrument.epic" if market.epic != expected_epic else "epic"
            return CfdQualification(None, "CFD_IDENTITY_UNVERIFIED", path, "mismatch", currency)
        instrument = _object(body.get("instrument"))
        terms = _verify_cfd(market, instrument, currency, environment=environment)
        return CfdQualification(terms, None, None, None, terms.currency)
    except CfdQualificationError as exc:
        issue = {
            "cfd_currency": "CFD_CURRENCY_UNVERIFIED",
            "cfd_price_unit": "CFD_PRICE_UNIT_UNVERIFIED",
        }.get(exc.reason, "CFD_PRODUCT_UNSUPPORTED")
        return CfdQualification(None, issue, exc.field, exc.detail, currency)
    except _CfdFieldError as exc:
        return CfdQualification(None, "CFD_DETAILS_INVALID", exc.field, exc.detail, currency)
    except (DemoScopeError, DemoProtocolError, ArithmeticError, ValueError):
        return CfdQualification(None, "CFD_DETAILS_INVALID", "instrument", "invalid", currency)


def _contract_pip_amount(market: DemoMarket, currency: str, pip_value: Decimal) -> Decimal:
    description = " ".join(market.one_pip_means.split())
    meaning = _PIP_MEANING.fullmatch(description)
    if meaning is not None:
        return _positive(meaning["amount"])
    # The catalogue already handles a bare one-point unit. Accept exactly the
    # same forms on an unscaled contract, never a pip fraction without a unit.
    if (
        market.instrument_type in ("INDICES", "COMMODITIES")
        and description in ("1", "1.0", "1.00") and market.scaling_factor == 1
    ):
        return Decimal(1)
    if market.instrument_type == "COMMODITIES":
        commodity = re.fullmatch(
            r"([0-9]+(?:[.][0-9]+)?) (USD|US[$]|[$]) "
            r"(?:per (?:barrel|troy ounce)|par (?:baril|once troy))", description, re.I,
        )
        if commodity:
            return _positive(commodity[1])
    if market.instrument_type == "CURRENCIES":
        fx = _fx_pip(description, currency)
        if fx and _positive(fx["amount"]) * market.contract_size == pip_value:
            return _positive(fx["amount"])
    raise CfdQualificationError("cfd_price_unit", "instrument.onePipMeans")


def _verify_cfd(
    market: DemoMarket, instrument: dict[str, Any], currency: str | None = None,
    *, environment: IGEnvironment | None = None,
) -> VerifiedCfdContract:
    if (
        market.epic == PILOT_EPIC and "unit" not in instrument
        and currency in (None, PILOT_CURRENCY)
    ):
        # The legacy verified EUR pilot may omit only the contract unit in its exact details.
        terms = _verify_cfd(market, {**instrument, "unit": "CONTRACTS"}, PILOT_CURRENCY)
        if (
            terms.instrument_type == "INDICES" and terms.expiry == PILOT_EXPIRY
            and terms.minimum_size == PILOT_SIZE and terms.point_value == Decimal(1)
            and terms.contract_size == terms.lot_size == terms.scaling_factor == Decimal(1)
        ):
            return terms
        raise CfdQualificationError("product_unsupported", "instrument", "pilot")
    if market.expiry not in _CASH_EXPIRIES and not (
        _valid_dated_expiry(market.expiry) and market.epic != PILOT_EPIC
    ):
        raise CfdQualificationError("product_unsupported", "instrument.expiry")
    unit = instrument.get("unit")
    if (
        market.instrument_type not in _CFD_TYPES
        or unit not in ("CONTRACTS", "SHARES", "AMOUNT")
        or unit == "SHARES" and market.instrument_type != "SHARES"
        or unit != "CONTRACTS" and (
            market.lot_size != Decimal(1) or market.contract_size != Decimal(1)
        )
    ):
        path = "instrument.type" if market.instrument_type not in _CFD_TYPES else "instrument.unit"
        raise CfdQualificationError("product_unsupported", path)
    currencies = _objects(instrument.get("currencies"))
    defaults = [row for row in currencies if row.get("isDefault") is True]
    if len(currencies) != len(set(market.currencies)):
        raise _CfdFieldError("instrument.currencies[].code", "duplicate")
    if any(
        "isDefault" in row and type(row["isDefault"]) is not bool for row in currencies
    ):
        raise _CfdFieldError("instrument.currencies[].isDefault")
    profile = _demo_unit_profile(market, environment) if unit == "CONTRACTS" else None
    native = defaults[0] if len(defaults) == 1 else None
    if native is None and len(currencies) == 1:
        # A DEMO EUR account can receive a USD-only menu with no preselected
        # row. Never infer a currency for a menu with multiple choices.
        if "isDefault" not in currencies[0] or (
            profile and profile.currency == "USD" and currencies[0]["isDefault"] is False
        ):
            native = currencies[0]
    if native is None:
        raise CfdQualificationError(
            "cfd_currency", "instrument.currencies[].isDefault",
            "multiple_defaults" if defaults else "no_default",
        )
    native_currency = _currency(native.get("code"))
    if profile and "valueOfOnePip" in native:
        # A conflicting explicit per-currency value invalidates the unit profile.
        path = "instrument.currencies[].valueOfOnePip"
        value = _market_field(native, path, lambda raw: _positive(
            _without_currency_marker(raw, native_currency) if isinstance(raw, str) else raw
        ))
        if value != Decimal(1):
            raise _CfdFieldError(path, "inconsistent")
    value = market.value_of_one_pip
    execution_currency = currency or native_currency
    if currency is not None and native_currency != currency:
        if currency not in market.currencies:
            raise CfdQualificationError(
                "cfd_currency", "instrument.currencies[].code", "not_offered",
            )
        # A currency menu alone is not evidence of the point value in another currency.
        # Require a per-currency value or an explicitly denominated instrument value.
        selected = next(row for row in currencies if row["code"] == currency)
        if "valueOfOnePip" in selected:
            raw = selected["valueOfOnePip"]
            selected_value = raw if isinstance(raw, str) else str(_positive(raw))
            marked = _without_currency_marker(value, currency)
            if marked != value and (
                _positive(marked) != _positive(_without_currency_marker(selected_value, currency))
            ):
                raise CfdQualificationError(
                    "cfd_currency", "instrument.currencies[].valueOfOnePip", "inconsistent",
                )
            value = selected_value
        elif _without_currency_marker(value, currency) == value:
            raise CfdQualificationError(
                "cfd_currency", "instrument.currencies[].valueOfOnePip", "missing",
            )

    try:
        pip_value = _positive(_without_currency_marker(value, execution_currency))
    except (DemoProtocolError, ArithmeticError, ValueError) as exc:
        path = "instrument.valueOfOnePip"
        if execution_currency != native_currency and "valueOfOnePip" in selected:
            path = "instrument.currencies[].valueOfOnePip"
        raise _CfdFieldError(path) from exc
    if unit == "CONTRACTS":
        # IG scales some prices to quote one pip as one level point.
        # In these exact unscaled profiles, one quoted point is one pip.
        # FWE3 is already displayed in cents, not dollars per barrel.
        amount = Decimal(1) if profile else _contract_pip_amount(
            market, execution_currency, pip_value,
        )
        if amount * market.scaling_factor != 1:
            raise CfdQualificationError("cfd_price_unit", "snapshot.scalingFactor")
        point_value = pip_value
    else:
        point_value = _unit_point_value(market, execution_currency, pip_value, unit)
    _outbound_decimal(market.min_size)
    if market.decimal_places > 12:
        raise DemoScopeError("IG CFD price precision exceeds the supported wire precision.")
    return VerifiedCfdContract(
        market.epic, market.expiry, market.instrument_type, execution_currency, market.min_size,
        point_value, market.contract_size, market.lot_size, market.decimal_places,
        market.scaling_factor, market.max_size, market.size_step, unit,
        _demo_commodity_kind=profile.commodity_kind if profile else None,
    )


def _valid_dated_expiry(expiry: str) -> bool:
    # IG OTC accepts both MMM-YY and DD-MMM-YY. Keep the exact broker string.
    match = _DATED_EXPIRY.fullmatch(expiry)
    if match is None:
        return False
    day, month, year = match.groups()
    if month not in _EXPIRY_MONTHS:
        return False
    if day is None:
        return True
    _, last_day = monthrange(2000 + int(year), _EXPIRY_MONTHS.index(month) + 1)
    return 1 <= int(day) <= last_day


def _fx_pip(description: str, currency: str) -> re.Match[str] | None:
    match = _FX_PIP.fullmatch(description)
    if match is None or match["quote"] != currency or match["base"] == currency:
        return None
    return match


def _unit_point_value(
    market: DemoMarket, currency: str, pip_value: Decimal, unit: str,
) -> Decimal:
    """Verify one share or one amount unit directly, without a contract multiplier."""
    description = " ".join(market.one_pip_means.split())
    raw, _, meaning = description.partition(" ")
    currencies = (currency, *_CURRENCY_MARKERS.get(currency, ()))
    explicit_unit = (
        meaning in currencies
        or unit == "SHARES" and re.fullmatch(
            rf"{currency}(?: */ *| per )(?i:share)", meaning,
        )
        or unit == "AMOUNT" and market.instrument_type == "CURRENCIES"
        and _fx_pip(description, currency) is not None
    )
    if not explicit_unit or _positive(raw) != pip_value:
        raise CfdQualificationError("cfd_price_unit", "instrument.onePipMeans")
    value = Decimal(1) / market.scaling_factor
    if value * market.scaling_factor != 1:
        raise CfdQualificationError("cfd_price_unit", "snapshot.scalingFactor")
    return value


def _parse_account(body: dict[str, Any]) -> Account:
    balances = _object(body.get("balance"))
    return Account(
        account_id=_identifier(body.get("accountId"), _IDENTIFIER),
        account_name=_string(body.get("accountName")),
        account_type=_string(body.get("accountType")),
        currency=_currency(body.get("currency")),
        balance=_optional_float(balances.get("balance")),
        available=_optional_float(balances.get("available")),
        deposit=_optional_float(balances.get("deposit")),
        profit_loss=_optional_float(balances.get("profitLoss")),
        preferred=_boolean(body.get("preferred")),
        raw={"status": _string(body.get("status"))},
    )


def _parse_position(body: dict[str, Any]) -> DemoPosition:
    position = _object(body.get("position"))
    market = _object(body.get("market"))
    if "stopLevel" not in position or "limitLevel" not in position:
        raise DemoProtocolError("IG did not return the position's stop and limit state.")
    trailing_step = _optional_positive(position.get("trailingStep"))
    trailing_distance = _optional_positive(position.get("trailingStopDistance"))
    return DemoPosition(
        deal_id=_identifier(position.get("dealId"), _IDENTIFIER),
        deal_reference=_identifier(position.get("dealReference"), _REFERENCE),
        epic=_string(market.get("epic")),
        direction=_direction(position.get("direction")),
        size=_positive(position.get("size")),
        currency=_currency(position.get("currency")),
        level=_positive(position.get("level")),
        stop_level=_optional_positive(position["stopLevel"]),
        limit_level=_optional_positive(position["limitLevel"]),
        controlled_risk=_boolean(position.get("controlledRisk")),
        trailing=trailing_step is not None or trailing_distance is not None,
        instrument_type=_string(market.get("instrumentType")),
        contract_size=_positive(position.get("contractSize")),
        market_status=_string(market.get("marketStatus")),
        expiry=_string(market.get("expiry")),
    )


def _parse_working_order(body: dict[str, Any]) -> DemoWorkingOrder:
    order = _object(body.get("workingOrderData"))
    market = _object(body.get("marketData"))
    epic = _string(order.get("epic"))
    order_type = _string(order.get("orderType"))
    time_in_force = _string(order.get("timeInForce"))
    if epic != market.get("epic") or order_type not in _WORKING_ORDER_TYPES:
        raise DemoProtocolError("IG working-order instrument or type is inconsistent.")
    return DemoWorkingOrder(
        deal_id=_identifier(order.get("dealId"), _IDENTIFIER),
        epic=epic,
        direction=_direction(order.get("direction")),
        size=_positive(order.get("orderSize")),
        currency=_currency(order.get("currencyCode")),
        level=_positive(order.get("orderLevel")),
        order_type=order_type,
        stop_distance=_optional_positive(order.get("stopDistance")),
        limit_distance=_optional_positive(order.get("limitDistance")),
        time_in_force=time_in_force,
        good_till_date_utc=_working_expiration(time_in_force, order.get("goodTillDateISO")),
        guaranteed_stop=_boolean(order.get("guaranteedStop")),
        dma=_boolean(order.get("dma")),
        instrument_type=_string(market.get("instrumentType")),
        expiry=_string(market.get("expiry")),
    )


def _working_expiration(time_in_force: str, date_iso: Any) -> datetime | None:
    if time_in_force == _GOOD_TILL_CANCELLED and date_iso in (None, ""):
        return None
    if time_in_force != _GOOD_TILL_DATE:
        raise DemoProtocolError("IG working-order expiration is inconsistent.")
    raw = _string(date_iso)
    if _ISO_ORDER_EXPIRATION.fullmatch(raw) is None:
        raise DemoProtocolError("IG working-order expiration is not an ISO-8601 timestamp.")
    try:
        parsed = datetime.fromisoformat(raw)
        # IG can omit the UTC offset and seconds in this V2 field.
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    except (ValueError, OverflowError):
        raise DemoProtocolError("IG working-order expiration is invalid.") from None


def _parse_confirmation(body: dict[str, Any], reference: str) -> DemoConfirmation:
    if body.get("dealReference") != reference:
        raise DemoProtocolError("IG confirmation differs from the requested deal reference.")
    deal_status = body.get("dealStatus")
    status = body.get("status")
    if deal_status not in ("ACCEPTED", "REJECTED") or status not in (
        None,
        "OPEN",
        "AMENDED",
        "CLOSED",
        "PARTIALLY_CLOSED",
        "DELETED",
    ):
        raise DemoProtocolError("IG sent an unknown confirmation status.")
    deal_id = body.get("dealId")
    if deal_status == "ACCEPTED" and (deal_id is None or status is None):
        raise DemoProtocolError("IG acceptance lacks the corresponding deal identity or status.")
    direction = body.get("direction")
    affected = []
    for item in _objects(body.get("affectedDeals"), nullable=deal_status == "REJECTED"):
        affected_status = _string(item.get("status"))
        if affected_status not in (
            "AMENDED",
            "DELETED",
            "FULLY_CLOSED",
            "OPENED",
            "PARTIALLY_CLOSED",
        ):
            raise DemoProtocolError("IG sent an unknown affected-deal status.")
        affected.append((_identifier(item.get("dealId"), _IDENTIFIER), affected_status))
    return DemoConfirmation(
        deal_reference=reference,
        deal_id=None if deal_id is None else _identifier(deal_id, _IDENTIFIER),
        deal_status=deal_status,
        status=status,
        direction=None if direction is None else _direction(direction),
        epic=_optional_string(body.get("epic")),
        size=_optional_positive(body.get("size")),
        level=_optional_positive(body.get("level")),
        stop_level=_optional_positive(body.get("stopLevel")),
        affected_deals=tuple(affected),
        reason=_optional_string(body.get("reason")),
        limit_level=_optional_positive(body.get("limitLevel")),
    )


def _parse_activity(
    row: dict[str, Any], occurred: datetime, *, include_trade_fields: bool = False
) -> DemoActivity:
    details = _object(row.get("details"))
    reference = details.get("dealReference")
    currency = details.get("currency")
    direction = details.get("direction")
    affected = tuple(
        (_identifier(item.get("affectedDealId"), _IDENTIFIER), _string(item.get("actionType")))
        for item in _objects(
            details.get("actions"),
            nullable=include_trade_fields and row.get("status") != "ACCEPTED",
        )
    )
    return DemoActivity(
        deal_reference=None if reference is None else _identifier(reference, _REFERENCE),
        epic=_optional_string(row.get("epic")),
        currency=None if currency is None else _currency(currency),
        activity_type=_string(row.get("type")),
        status=_string(row.get("status")),
        channel=_string(row.get("channel")),
        direction=None if direction is None else _direction(direction),
        size=_optional_positive(details.get("size")),
        stop_level=_optional_positive(details.get("stopLevel")),
        affected_deals=affected,
        occurred_at_utc=occurred,
        level=(
            _optional_positive(details.get("level"))
            if include_trade_fields or row.get("type") == "WORKING_ORDER" else None
        ),
        market_name=_optional_string(details.get("marketName")) if include_trade_fields else None,
    )


def _require_pilot_instrument(epic: str, expiry: str, currency: str) -> None:
    if (epic, expiry, currency) != (PILOT_EPIC, PILOT_EXPIRY, PILOT_CURRENCY):
        raise DemoScopeError("Manual IG is restricted to the France 40 EUR cash pilot.")


def _require_cfd_instrument(
    contract: VerifiedCfdContract, epic: str, expiry: str, currency: str,
) -> None:
    if (epic, expiry, currency) != (contract.epic, contract.expiry, contract.currency):
        raise DemoScopeError("IG operation differs from the verified exact CFD contract.")


def _require_pilot_position(position: DemoPosition) -> None:
    _require_pilot_instrument(position.epic, position.expiry, position.currency)
    _identifier(position.deal_id, _IDENTIFIER)
    if (
        position.instrument_type != "INDICES"
        or not isinstance(position.direction, OrderDirection)
        or not isinstance(position.size, Decimal)
        or not position.size.is_finite()
        or position.size != PILOT_SIZE
    ):
        raise DemoScopeError("Manual IG requires an attested pilot position.")


def matches_cfd_working_order(order: DemoWorkingOrder, contract: VerifiedCfdContract) -> bool:
    time_in_force = _GOOD_TILL_CANCELLED if order.good_till_date_utc is None else _GOOD_TILL_DATE
    return (
        order.epic == contract.epic and order.expiry == contract.expiry
        and order.instrument_type == contract.instrument_type
        and order.currency == contract.currency and isinstance(order.direction, OrderDirection)
        and contract.accepts_size(order.size, manual=True)
        and order.guaranteed_stop is False and order.dma is False
        and order.order_type in _WORKING_ORDER_TYPES and order.time_in_force == time_in_force
    )


def _require_pilot_working_order(order: DemoWorkingOrder) -> None:
    _require_pilot_instrument(order.epic, order.expiry, order.currency)
    _identifier(order.deal_id, _IDENTIFIER)
    time_in_force = _GOOD_TILL_CANCELLED if order.good_till_date_utc is None else _GOOD_TILL_DATE
    if (
        order.instrument_type != "INDICES"
        or not isinstance(order.direction, OrderDirection)
        or not isinstance(order.size, Decimal)
        or not order.size.is_finite()
        or order.size != PILOT_SIZE
        or order.guaranteed_stop is not False
        or order.dma is not False
        or order.order_type not in _WORKING_ORDER_TYPES
        or order.time_in_force != time_in_force
    ):
        raise DemoScopeError("Manual IG requires an attested pilot working order.")


def _working_order_body(
    order_type: str,
    level: Decimal,
    stop_distance: Decimal,
    limit_distance: Decimal | None,
    good_till_date_utc: datetime | None,
) -> dict[str, Any]:
    if order_type not in _WORKING_ORDER_TYPES:
        raise DemoScopeError("Manual IG requires a STOP or LIMIT working order.")
    body: dict[str, Any] = {
        "guaranteedStop": False,
        "level": _outbound_decimal(level),
        "stopDistance": _outbound_decimal(stop_distance),
        "timeInForce": _GOOD_TILL_CANCELLED,
        "type": order_type,
    }
    if limit_distance is not None:
        body["limitDistance"] = _outbound_decimal(limit_distance)
    if good_till_date_utc is not None:
        if (
            not isinstance(good_till_date_utc, datetime)
            or good_till_date_utc.utcoffset() != timedelta()
            or good_till_date_utc.microsecond
        ):
            raise DemoScopeError("IG working-order expiration requires exact UTC seconds.")
        body["goodTillDate"] = good_till_date_utc.strftime("%Y/%m/%d %H:%M:%S")
        body["timeInForce"] = _GOOD_TILL_DATE
    return body


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DemoProtocolError("IG returned an invalid object.")
    return value


def _objects(value: Any, *, nullable: bool = False) -> list[dict[str, Any]]:
    if nullable and value is None:
        return []
    if not isinstance(value, list):
        raise DemoProtocolError("IG returned an invalid collection.")
    return [_object(item) for item in value]


def _string(value: Any) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise DemoProtocolError("IG returned a missing or invalid text field.")
    return value


def _optional_string(value: Any) -> str | None:
    return None if value is None else _string(value)


def _identifier(value: Any, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise DemoProtocolError("IG deal, account or transaction identity is invalid.")
    return value


def _currency(value: Any) -> str:
    if not isinstance(value, str) or _CURRENCY.fullmatch(value) is None:
        raise DemoProtocolError("IG returned an invalid currency.")
    return value


def _direction(value: Any) -> OrderDirection:
    if value not in ("BUY", "SELL"):
        raise DemoProtocolError("IG returned an invalid order direction.")
    return OrderDirection(value)


def _boolean(value: Any) -> bool:
    if type(value) is not bool:
        raise DemoProtocolError("IG returned a missing or invalid permission or state flag.")
    return value


def _integer(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise DemoProtocolError("IG returned a missing or invalid integer.")
    return value


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise DemoProtocolError("IG returned an invalid decimal value.")
    if isinstance(value, str) and _DECIMAL_TEXT.fullmatch(value) is None:
        raise DemoProtocolError("IG returned an invalid decimal value.")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise DemoProtocolError("IG returned an invalid decimal value.") from None
    if not number.is_finite() or not -_MAX_DECIMAL <= number <= _MAX_DECIMAL:
        raise DemoProtocolError("IG returned a non-finite or out-of-bounds decimal value.")
    return number


def _positive(value: Any) -> Decimal:
    number = _decimal(value)
    if number <= 0:
        raise DemoProtocolError("IG returned a missing or non-positive decimal value.")
    return number


def _optional_positive(value: Any) -> Decimal | None:
    return None if value is None else _positive(value)


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(_decimal(value))


def _distance(value: Any) -> DemoDistance:
    rule = _object(value)
    unit = rule.get("unit")
    if unit not in ("POINTS", "PERCENTAGE"):
        raise DemoProtocolError("IG returned an unsupported dealing-rule unit.")
    return DemoDistance(value=_positive(rule.get("value")), unit=unit)


def _outbound_decimal(value: Decimal) -> float:
    if not isinstance(value, Decimal) or not value.is_finite() or not 0 < value <= _MAX_DECIMAL:
        raise DemoScopeError("Manual IG requires a positive bounded order value.")
    wire = float(value)
    wire_decimal = Decimal(str(wire))
    if wire_decimal != value or wire_decimal.as_tuple().exponent < -12:
        raise DemoScopeError("The IG REST numeric field cannot represent the exact order value.")
    return wire


def _utc_datetime(value: Any) -> datetime:
    raw = _string(value)
    if _ISO_TIME.fullmatch(raw) is None:
        raise DemoProtocolError("IG history time does not include ISO-8601 seconds.")
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        raise DemoProtocolError("IG history time is invalid.") from None
    if stamp.tzinfo is not None and stamp.utcoffset() != timedelta(0):
        raise DemoProtocolError("IG UTC history time has a non-UTC offset.")
    return stamp.replace(tzinfo=UTC)


def _require_utc_range(starts_at: datetime, ends_at: datetime, *, maximum: timedelta) -> None:
    if (
        starts_at.utcoffset() != timedelta(0)
        or ends_at.utcoffset() != timedelta(0)
        or not timedelta(0) <= ends_at - starts_at <= maximum
    ):
        raise DemoProtocolError("IG history requires a bounded UTC period.")


def _money_eur(value: Any, *, localized: bool = False) -> Decimal:
    raw = _string(value)
    if localized:
        if not raw.startswith("E"):
            raise DemoProtocolError("IG P/L is missing the localized EUR currency marker.")
        raw = f"€{raw[1:]}"
    if raw.startswith("€") and raw[1:2] in ("+", "-"):
        raw = f"{raw[1]}€{raw[2:]}"
    match = _EUR_AMOUNT.fullmatch(raw)
    if match is None:
        raise DemoProtocolError("IG P/L has an unsupported EUR money format.")
    return _decimal(match["sign"] + match["value"].replace(",", ""))


def _without_currency_marker(amount: str, currency: str) -> str:
    sign = amount[:1] if amount[:1] in ("+", "-") else ""
    rest = amount[len(sign):].strip()
    for marker in (currency, *_CURRENCY_MARKERS.get(currency, ())):
        if rest.startswith(marker):
            return sign + rest[len(marker):].strip()
        if rest.endswith(marker):
            return sign + rest[:-len(marker)].strip()
    return amount


def _money_for_currency(value: Any, currency: str, localized: bool) -> Decimal:
    if currency == PILOT_CURRENCY:
        return _money_eur(value, localized=localized)
    raw = _without_currency_marker(_string(value), currency)
    pattern = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,2})?"
    if re.fullmatch(pattern, raw) is None:
        raise DemoProtocolError("IG P/L has an unsupported amount format for its currency.")
    return _decimal(raw.replace(",", ""))


def _closed_trade_size(value: Any) -> Decimal | None:
    if value is None:
        return None
    raw = _string(value)
    if not raw.startswith(("+", "-")):
        raise DemoProtocolError("IG transaction size does not attest its direction.")
    size = _decimal(raw)
    if not size:
        raise DemoProtocolError("IG returned a zero transaction size.")
    return size
