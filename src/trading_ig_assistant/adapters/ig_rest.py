"""Read-only IG REST adapter skeleton for P00 validation."""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from threading import RLock
from typing import Any, Protocol

from trading_ig_assistant.adapters.credentials import IGCredentials
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.adapter_contracts import (
    AccountIsolationError,
    AccountRef,
    BrokerCapabilities,
    CapabilitySupport,
)
from trading_ig_assistant.domain.instruments import (
    Account,
    MarketCategory,
    MarketDetails,
    MarketNavigation,
    MarketNavigationNode,
    MarketSummary,
)
from trading_ig_assistant.domain.market_data import PriceSeries
from trading_ig_assistant.utils.redaction import (
    is_secret_key,
    mask_identifier,
    redact_mapping,
    redact_text,
)

IG_DEMO_BASE_URL = "https://demo-api.ig.com/gateway/deal"
IG_LIVE_BASE_URL = "https://api.ig.com/gateway/deal"
LOGGER = logging.getLogger(__name__)
_MARKETS_MAX_EPICS = 50
_MARKETS_EPIC = re.compile(r"[A-Za-z0-9._]{6,30}")


class IGAPIError(RuntimeError):
    """Raised when IG returns an error or a malformed response."""


class IGHTTPError(IGAPIError):
    """An IG REST HTTP failure with its status and structured broker code."""

    def __init__(self, status_code: int, payload: Any, detail: str) -> None:
        super().__init__(f"IG REST request failed with HTTP {status_code}: {detail}")
        self.status_code = status_code
        code = payload.get("errorCode") if isinstance(payload, dict) else None
        self.error_code = code if isinstance(code, str) else None


class IGMarketResponseError(IGAPIError):
    """The broker response does not match the requested market schema."""


class LiveTradingDisabledError(RuntimeError):
    """Raised for any order-execution attempt in P00."""


@dataclass(frozen=True)
class IGSession:
    cst: str = field(repr=False)
    security_token: str = field(repr=False)
    current_account_id: str | None = None
    lightstreamer_endpoint: str | None = None


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass(frozen=True)
class HistoricalPriceAttempt:
    max_points: int
    success: bool
    price_count: int = 0
    error: str | None = None


@dataclass(frozen=True)
class HistoricalPriceFetchResult:
    epic: str
    resolution: str
    requested_max_points: int
    selected_max_points: int | None
    series: PriceSeries | None
    attempts: tuple[HistoricalPriceAttempt, ...]

    @property
    def succeeded(self) -> bool:
        return self.series is not None and self.selected_max_points is not None


class HttpClient(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None = None,
        timeout: float,
    ) -> HttpResponse:
        """Perform an HTTP request."""


class UrllibHttpClient:
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None = None,
        timeout: float,
    ) -> HttpResponse:
        return self._send(method, url, headers=headers, json_body=json_body, timeout=timeout)

    def _request_manual(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None = None,
        timeout: float,
        base_url: str,
    ) -> HttpResponse:
        return self._send(
            method, url, headers=headers, json_body=json_body, timeout=timeout, manual_base=base_url
        )

    def _send(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None,
        timeout: float,
        manual_base: str | None = None,
    ) -> HttpResponse:
        body_bytes = None
        if json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            headers = {**headers, "Content-Type": "application/json; charset=UTF-8"}

        request = urllib.request.Request(
            url=url,
            data=body_bytes,
            headers=headers,
            method=method.upper(),
        )

        open_url = urllib.request.urlopen
        if manual_base is not None:
            open_url = urllib.request.build_opener(_NoIGRedirect()).open
        logged_url = manual_base or _safe_url_for_log(url)

        try:
            LOGGER.debug(
                "HTTP request start method=%s url=%s headers=%s has_body=%s timeout=%s",
                method.upper(),
                logged_url,
                redact_mapping(headers),
                json_body is not None,
                timeout,
            )
            with open_url(request, timeout=timeout) as response:
                raw_body = response.read().decode("utf-8")
                parse_options = {"parse_float": Decimal} if manual_base else {}
                parsed_body = json.loads(raw_body, **parse_options) if raw_body else {}
                LOGGER.debug(
                    "HTTP request success method=%s url=%s status=%s",
                    method.upper(),
                    logged_url,
                    response.status,
                )
                return HttpResponse(
                    status_code=response.status,
                    headers=dict(response.headers.items()),
                    body=parsed_body,
                )
        except urllib.error.HTTPError as exc:
            if manual_base is not None:
                exc.close()
                raise IGAPIError(f"IG manual REST request failed with HTTP {exc.code}.") from None
            raw_body = exc.read().decode("utf-8", errors="replace")
            try:
                parsed_body = json.loads(raw_body) if raw_body else {}
            except json.JSONDecodeError:
                parsed_body = {"error": raw_body}
            detail = _safe_error_detail(parsed_body, headers, json_body)
            LOGGER.debug(
                "HTTP request HTTPError method=%s url=%s status=%s body=%s",
                method.upper(),
                logged_url,
                exc.code,
                detail,
            )
            raise IGHTTPError(exc.code, parsed_body, detail) from None
        except urllib.error.URLError as exc:
            if manual_base is not None:
                raise IGAPIError("IG manual REST request failed.") from None
            detail = _safe_error_detail({"reason": str(exc.reason)}, headers, json_body)
            LOGGER.debug(
                "HTTP request URLError method=%s url=%s reason=%s",
                method.upper(),
                logged_url,
                detail,
            )
            raise IGAPIError(f"IG REST request failed: {detail}") from None


class _NoIGRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class IGRestAdapter:
    """Broker-facing REST adapter.

    P00 supports authentication and read-only data retrieval. All order paths are hard-blocked.
    """

    def __init__(
        self,
        environment: IGEnvironment = IGEnvironment.DEMO,
        *,
        http_client: HttpClient | None = None,
        timeout: float = 10.0,
        read_only: bool = True,
    ) -> None:
        self.environment = environment
        self.timeout = timeout
        self.read_only = read_only
        self._http_client = http_client or UrllibHttpClient()
        self._session: IGSession | None = None
        self._api_key: str | None = None
        self._session_lock = RLock()

    @property
    def provider_id(self) -> str:
        return "ig"

    @property
    def broker_id(self) -> str:
        return "ig"

    def capabilities(self, account: AccountRef, _product_id: str) -> BrokerCapabilities:
        if account.broker_id != self.broker_id or account.environment != self.environment.value:
            raise AccountIsolationError(
                "IG capability request does not match the adapter environment."
            )
        if (
            self._session is not None
            and self._session.current_account_id is not None
            and account.account_id != self._session.current_account_id
        ):
            raise AccountIsolationError("IG capability request does not match the active account.")
        return BrokerCapabilities(
            discover_products=CapabilitySupport.SUPPORTED,
            read_accounts=CapabilitySupport.SUPPORTED,
        )

    @property
    def base_url(self) -> str:
        if self.environment == IGEnvironment.LIVE:
            return IG_LIVE_BASE_URL
        return IG_DEMO_BASE_URL

    @property
    def session(self) -> IGSession | None:
        return self._session

    def login(self, credentials: IGCredentials) -> IGSession:
        with self._session_lock:
            return self._login(credentials)

    def _login(self, credentials: IGCredentials) -> IGSession:
        LOGGER.debug(
            "IG login start environment=%s",
            self.environment.value,
        )
        self._api_key = credentials.api_key.reveal()
        response = self._request(
            "POST",
            "/session",
            version="2",
            json_body={
                "identifier": credentials.username,
                "password": credentials.password.reveal(),
            },
            include_session=False,
        )
        cst = _case_insensitive_header(response.headers, "CST")
        security_token = _case_insensitive_header(response.headers, "X-SECURITY-TOKEN")
        if not cst or not security_token:
            raise IGAPIError("IG login succeeded without expected session tokens.")

        self._session = IGSession(
            cst=cst,
            security_token=security_token,
            current_account_id=response.body.get("currentAccountId"),
            lightstreamer_endpoint=response.body.get("lightstreamerEndpoint"),
        )
        LOGGER.debug(
            "IG login success environment=%s current_account=%s lightstreamer=%s",
            self.environment.value,
            mask_identifier(self._session.current_account_id),
            bool(self._session.lightstreamer_endpoint),
        )
        return self._session

    def logout(self) -> None:
        with self._session_lock:
            self._logout()

    def _logout(self) -> None:
        LOGGER.debug(
            "IG logout start environment=%s has_session=%s",
            self.environment.value,
            self._session is not None,
        )
        if self._session is not None:
            try:
                self._request("DELETE", "/session", version="1", include_session=True)
            except IGAPIError as exc:
                if not is_invalid_security_token_error(exc):
                    raise
                LOGGER.debug("IG logout ignored invalid security token")
        self._session = None
        LOGGER.debug("IG logout complete environment=%s", self.environment.value)

    def switch_account(self, account_id: str, *, set_default: bool = False) -> IGSession:
        """Switch the active IG account for subsequent read-only calls.

        IG may return a new security token when changing account context. Preserve and reuse it
        immediately so later requests do not keep using a stale token.
        """
        with self._session_lock:
            return self._switch_account(account_id, set_default=set_default)

    def _switch_account(self, account_id: str, *, set_default: bool) -> IGSession:

        if self._session is None:
            raise IGAPIError("IG REST session is not authenticated.")
        LOGGER.debug(
            "IG switch account start environment=%s account=%s set_default=%s",
            self.environment.value,
            mask_identifier(account_id),
            set_default,
        )
        response = self._request(
            "PUT",
            "/session",
            version="1",
            json_body={"accountId": account_id, "defaultAccount": set_default},
            include_session=True,
        )
        cst = _case_insensitive_header(response.headers, "CST") or self._session.cst
        security_token = (
            _case_insensitive_header(response.headers, "X-SECURITY-TOKEN")
            or self._session.security_token
        )
        self._session = IGSession(
            cst=cst,
            security_token=security_token,
            current_account_id=account_id,
            lightstreamer_endpoint=self._session.lightstreamer_endpoint,
        )
        LOGGER.debug(
            "IG switch account success environment=%s account=%s token_refreshed=%s",
            self.environment.value,
            mask_identifier(account_id),
            bool(_case_insensitive_header(response.headers, "X-SECURITY-TOKEN")),
        )
        return self._session

    def get_accounts(self) -> list[Account]:
        LOGGER.debug("IG get accounts start environment=%s", self.environment.value)
        response = self._request("GET", "/accounts", version="1")
        accounts = response.body.get("accounts", [])
        parsed_accounts = [
            Account(
                account_id=str(item.get("accountId", "")),
                account_name=str(item.get("accountName", "")),
                account_type=item.get("accountType"),
                currency=item.get("currency"),
                balance=_optional_float(item.get("balance", {}).get("balance")),
                available=_optional_float(item.get("balance", {}).get("available")),
                deposit=_optional_float(item.get("balance", {}).get("deposit")),
                profit_loss=_optional_float(item.get("balance", {}).get("profitLoss")),
                preferred=bool(item.get("preferred", False)),
                raw=item,
            )
            for item in accounts
        ]
        LOGGER.debug("IG get accounts success count=%s", len(parsed_accounts))
        return parsed_accounts

    def search_markets(self, query: str) -> list[MarketSummary]:
        LOGGER.debug("IG search markets start query=%r", query)
        encoded_query = urllib.parse.urlencode({"searchTerm": query})
        response = self._request("GET", f"/markets?{encoded_query}", version="1")
        markets = response.body.get("markets", []) if isinstance(response.body, dict) else None
        if not isinstance(markets, list):
            raise IGMarketResponseError("IG market search returned an invalid list.")
        parsed_markets = [
            _market_summary_from_mapping(item) for item in markets if isinstance(item, dict)
        ]
        LOGGER.debug("IG search markets success query=%r count=%s", query, len(parsed_markets))
        return parsed_markets

    def get_categories(self) -> list[MarketCategory]:
        LOGGER.debug("IG categories start environment=%s", self.environment.value)
        response = self._request("GET", "/categories", version="1")
        categories = response.body.get("categories", [])
        parsed_categories = [
            MarketCategory(
                category_id=str(item.get("id") or item.get("categoryId") or item.get("code") or ""),
                name=str(item.get("name") or item.get("categoryName") or item.get("code") or ""),
                raw=item,
            )
            for item in categories
        ]
        LOGGER.debug("IG categories success count=%s", len(parsed_categories))
        return parsed_categories

    def get_category_instruments(self, category_id: str) -> list[MarketSummary]:
        LOGGER.debug("IG category instruments start category_id=%s", category_id)
        encoded_id = urllib.parse.quote(category_id, safe="")
        response = self._request("GET", f"/categories/{encoded_id}/instruments", version="1")
        instruments = (
            response.body.get("instruments")
            or response.body.get("markets")
            or response.body.get("marketDetails")
            or []
        )
        parsed_instruments = [_market_summary_from_mapping(item) for item in instruments]
        LOGGER.debug(
            "IG category instruments success category_id=%s count=%s",
            category_id,
            len(parsed_instruments),
        )
        return parsed_instruments

    def get_market_navigation(self, node_id: str | None = None) -> MarketNavigation:
        LOGGER.debug("IG market navigation start node_id=%s", node_id or "<root>")
        response = self._request_market_navigation(node_id)
        nodes = [
            MarketNavigationNode(
                node_id=str(item.get("id", "")),
                name=str(item.get("name", "")),
                raw=item,
            )
            for item in response.body.get("nodes", [])
        ]
        markets = [_market_summary_from_mapping(item) for item in response.body.get("markets", [])]
        LOGGER.debug(
            "IG market navigation success node_id=%s nodes=%s markets=%s",
            node_id or "<root>",
            len(nodes),
            len(markets),
        )
        return MarketNavigation(nodes=nodes, markets=markets, raw=response.body)

    def _request_market_navigation(self, node_id: str | None = None) -> HttpResponse:
        suffix = f"/{urllib.parse.quote(node_id, safe='')}" if node_id else ""
        primary_path = f"/market-navigation{suffix}"
        try:
            return self._request("GET", primary_path, version="1")
        except IGAPIError as exc:
            if "HTTP 404" not in str(exc):
                raise
            LOGGER.debug(
                "IG market navigation primary path unavailable; trying legacy path node_id=%s",
                node_id or "<root>",
            )
        return self._request("GET", f"/marketnavigation{suffix}", version="1")

    def get_market_details(self, epic: str) -> MarketDetails:
        LOGGER.debug("IG market details start epic=%s", epic)
        encoded_epic = urllib.parse.quote(epic, safe="")
        response = self._request("GET", f"/markets/{encoded_epic}", version="3")
        body = response.body
        instrument = body.get("instrument", {}) if isinstance(body, dict) else None
        if not isinstance(instrument, dict):
            raise IGMarketResponseError("IG market details returned an invalid instrument.")
        details = MarketDetails(
            epic=str(instrument.get("epic") or body.get("epic") or epic),
            instrument_name=str(instrument.get("name") or instrument.get("instrumentName") or ""),
            raw=body,
        )
        LOGGER.debug("IG market details success epic=%s name=%r", epic, details.instrument_name)
        return details

    def get_markets_details(self, epics: tuple[str, ...]) -> tuple[MarketDetails, ...]:
        """Return one bounded, validated batch of market details in request order."""
        if not epics:
            return ()
        if len(epics) > _MARKETS_MAX_EPICS or any(
            not isinstance(epic, str) or _MARKETS_EPIC.fullmatch(epic) is None for epic in epics
        ):
            raise ValueError("IG market details require at most 50 valid EPICs.")
        expected = set(epics)
        if len(expected) != len(epics):
            raise ValueError("IG market details require distinct EPICs.")
        query = urllib.parse.urlencode({"epics": ",".join(epics), "filter": "ALL"})
        response = self._request("GET", f"/markets?{query}", version="2")
        rows = response.body.get("marketDetails") if isinstance(response.body, dict) else None
        if not isinstance(rows, list) or len(rows) > len(expected):
            raise IGMarketResponseError("IG market details returned an invalid list.")

        by_epic: dict[str, MarketDetails] = {}
        for row in rows:
            instrument = row.get("instrument") if isinstance(row, dict) else None
            epic = instrument.get("epic") if isinstance(instrument, dict) else None
            if (
                not isinstance(epic, str) or epic not in expected or epic in by_epic
                or row.get("epic") not in (None, epic)
            ):
                raise IGMarketResponseError(
                    "IG market details returned a missing, unexpected or duplicate EPIC."
                )
            name = instrument.get("name") or instrument.get("instrumentName")
            by_epic[epic] = MarketDetails(epic, name if isinstance(name, str) else "", row)
        return tuple(by_epic[epic] for epic in epics if epic in by_epic)

    def get_session_prices(
        self, epic: str, *, resolution: str, points: int, expected_session: IGSession,
    ) -> PriceSeries:
        """One DEMO read. API v3 offers snapshotTimeUTC without guessing account time."""
        if (
            self.environment is not IGEnvironment.DEMO or self.read_only is not True
            or self.session is not expected_session or not expected_session
            or not expected_session.current_account_id
        ):
            raise AccountIsolationError("Session DÉMO historique différente")
        if (
            not isinstance(epic, str) or not _MARKETS_EPIC.fullmatch(epic)
            or resolution not in ("HOUR", "MINUTE_5")
            or type(points) is not int or not 1 <= points <= 192
        ):
            raise ValueError("Demande historique de séance invalide")
        query = urllib.parse.urlencode(
            {"resolution": resolution, "max": points, "pageSize": points, "pageNumber": 1}
        )
        response = self._request(
            "GET", f"/prices/{epic}?{query}", version="3", historical_session=expected_session,
        )
        if self.session is not expected_session:
            raise AccountIsolationError("Session modifiée pendant la lecture de séance")
        body = response.body
        if (
            not isinstance(body, dict) or body.get("epic", epic) != epic
            or body.get("resolution", resolution) != resolution
            or not isinstance(body.get("prices"), list) or len(body["prices"]) > points
        ):
            raise IGMarketResponseError("Historique IG incompatible avec le contrat demandé")
        return PriceSeries(epic=epic, prices=body["prices"], raw=body)

    def get_prices(
        self,
        epic: str,
        *,
        resolution: str | None = None,
        max_points: int | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> PriceSeries:
        request_mode = "snapshot"
        LOGGER.debug(
            "IG prices start epic=%s resolution=%s max_points=%s start=%s end=%s",
            epic,
            resolution,
            max_points,
            start_time.isoformat() if start_time else None,
            end_time.isoformat() if end_time else None,
        )
        encoded_epic = urllib.parse.quote(epic, safe="")
        if resolution is None and start_time is None and end_time is None and max_points is None:
            request_mode = "snapshot"
            response = self._request("GET", f"/prices/{encoded_epic}", version="3")
        elif start_time is not None and end_time is not None and resolution is not None:
            request_mode = "date-range"
            try:
                query = urllib.parse.urlencode(
                    {
                        "startdate": _format_ig_datetime(start_time),
                        "enddate": _format_ig_datetime(end_time),
                    }
                )
                response = self._request(
                    "GET",
                    f"/prices/{encoded_epic}/{resolution}?{query}",
                    version="1",
                )
                if not response.body.get("prices") and max_points is not None:
                    LOGGER.debug(
                        "IG prices fallback epic=%s resolution=%s requested_mode=%s "
                        "fallback_mode=max-points reason=empty-price-list max_points=%s",
                        epic,
                        resolution,
                        request_mode,
                        max_points,
                    )
                    response = self._request(
                        "GET",
                        f"/prices/{encoded_epic}/{resolution}/{max_points}",
                        version="2",
                    )
                    request_mode = "max-points-fallback"
            except IGAPIError as exc:
                if not (max_points is not None and _is_malformed_date_error(exc)):
                    raise
                LOGGER.debug(
                    "IG prices fallback epic=%s resolution=%s requested_mode=%s "
                    "fallback_mode=max-points reason=malformed-date max_points=%s error=%s",
                    epic,
                    resolution,
                    request_mode,
                    max_points,
                    exc,
                )
                response = self._request(
                    "GET",
                    f"/prices/{encoded_epic}/{resolution}/{max_points}",
                    version="2",
                )
                request_mode = "max-points-fallback"
        else:
            request_mode = "max-points"
            response = self._request(
                "GET",
                f"/prices/{encoded_epic}/{resolution}/{max_points}",
                version="2",
            )
        series = PriceSeries(
            epic=epic,
            prices=list(response.body.get("prices", [])),
            raw=response.body,
        )
        LOGGER.debug(
            "IG prices success epic=%s resolution=%s mode=%s count=%s",
            epic,
            resolution,
            request_mode,
            len(series.prices),
        )
        return series

    def create_otc_position(self, *_args: Any, **_kwargs: Any) -> None:
        raise LiveTradingDisabledError("Live order execution is not implemented in P00.")

    def update_position(self, *_args: Any, **_kwargs: Any) -> None:
        raise LiveTradingDisabledError("Position updates are not implemented in P00.")

    def close_position(self, *_args: Any, **_kwargs: Any) -> None:
        raise LiveTradingDisabledError("Position closing is not implemented in P00.")

    def create_working_order(self, *_args: Any, **_kwargs: Any) -> None:
        raise LiveTradingDisabledError("Working-order execution is not implemented in P00.")

    def _request(
        self,
        method: str,
        path: str,
        *,
        version: str,
        json_body: dict[str, Any] | None = None,
        include_session: bool = True,
        extra_headers: dict[str, str] | None = None,
        manual_scope: tuple[IGEnvironment, IGSession] | None = None,
        historical_session: IGSession | None = None,
    ) -> HttpResponse:
        base_url = self.base_url
        session = self._session
        if historical_session is not None and (
            session is not historical_session or base_url != IG_DEMO_BASE_URL
            or self.environment is not IGEnvironment.DEMO or method != "GET"
        ):
            raise AccountIsolationError("Session DÉMO historique différente")
        if manual_scope is not None:
            environment, expected_session = manual_scope
            if (
                (environment is not IGEnvironment.DEMO and environment is not IGEnvironment.LIVE)
                or self.environment is not environment
                or base_url != ig_base_url(environment)
                or session is not expected_session
                or self.read_only is not True
                or not include_session
            ):
                raise LiveTradingDisabledError("The original IG manual session is required.")
        headers = {
            "Accept": "application/json; charset=UTF-8",
            "VERSION": version,
        }
        if self._api_key:
            headers["X-IG-API-KEY"] = self._api_key
        if extra_headers:
            headers.update(extra_headers)
        if include_session:
            if session is None:
                raise IGAPIError("IG REST session is not authenticated.")
            headers["CST"] = session.cst
            headers["X-SECURITY-TOKEN"] = session.security_token

        url = f"{base_url}{path}"
        if manual_scope is not None and isinstance(self._http_client, UrllibHttpClient):
            response = self._http_client._request_manual(
                method, url, headers=headers, json_body=json_body, timeout=self.timeout,
                base_url=base_url,
            )
        else:
            response = self._http_client.request(
                method, url, headers=headers, json_body=json_body, timeout=self.timeout
            )
        if response.status_code >= 400:
            if manual_scope is not None:
                raise IGAPIError(f"IG manual REST request failed with HTTP {response.status_code}.")
            raise IGHTTPError(
                response.status_code, response.body,
                _safe_error_detail(response.body, headers, json_body),
            )
        return response


def ig_base_url(environment: IGEnvironment) -> str:
    if environment is IGEnvironment.LIVE:
        return IG_LIVE_BASE_URL
    if environment is IGEnvironment.DEMO:
        return IG_DEMO_BASE_URL
    raise LiveTradingDisabledError("The manual session requires an exact IG profile.")


def _case_insensitive_header(headers: dict[str, str], name: str) -> str | None:
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None


def _safe_error_detail(
    payload: Any, headers: dict[str, str], request_body: dict[str, Any] | None
) -> str:
    """Redact labelled secrets and request values echoed in arbitrary error fields."""
    secrets = [value for key, value in headers.items() if is_secret_key(key)]
    if request_body is not None:
        secrets.extend(
            value for key, value in request_body.items()
            if isinstance(value, str) and (is_secret_key(key) or key == "identifier")
        )
    safe = redact_mapping(payload) if isinstance(payload, dict) else {"error": payload}
    # Include the escaped forms found in repr() when values contain quotes or backslashes.
    return redact_text(str(safe), secrets + [repr(value)[1:-1] for value in secrets])


def is_invalid_security_token_error(error: Exception | str) -> bool:
    message = str(error).lower()
    return (
        "invalid-security-token" in message
        or "client-token-invalid" in message
        or "invalid security token" in message
    )


def is_historical_allowance_error(error: Exception | str) -> bool:
    message = str(error).lower()
    return (
        "error.public-api.exceeded-account-historical-data-allowance" in message
        or "exceeded-account-historical-data-allowance" in message
        or "historical-data-allowance" in message
    )


def build_historical_fallback_ladder(requested_max_points: int) -> list[int]:
    ladder = [requested_max_points]
    for candidate in (5000, 3000, 2000, 1000, 600, 300, 120):
        if candidate < requested_max_points and candidate not in ladder:
            ladder.append(candidate)
    return ladder


def load_prices_with_adaptive_fallback(
    adapter: IGRestAdapter,
    epic: str,
    *,
    resolution: str,
    requested_max_points: int,
    use_fallback_ladder: bool = True,
    stop_on_allowance_error: bool = False,
) -> HistoricalPriceFetchResult:
    attempts: list[HistoricalPriceAttempt] = []
    ladder = (
        build_historical_fallback_ladder(requested_max_points)
        if use_fallback_ladder
        else [requested_max_points]
    )
    for max_points in ladder:
        try:
            series = adapter.get_prices(epic, resolution=resolution, max_points=max_points)
        except Exception as exc:
            attempts.append(
                HistoricalPriceAttempt(
                    max_points=max_points,
                    success=False,
                    error=str(exc),
                )
            )
            if is_historical_allowance_error(exc):
                if stop_on_allowance_error:
                    return HistoricalPriceFetchResult(
                        epic=epic,
                        resolution=resolution,
                        requested_max_points=requested_max_points,
                        selected_max_points=None,
                        series=None,
                        attempts=tuple(attempts),
                    )
                continue
            return HistoricalPriceFetchResult(
                epic=epic,
                resolution=resolution,
                requested_max_points=requested_max_points,
                selected_max_points=None,
                series=None,
                attempts=tuple(attempts),
            )
        if not series.prices:
            attempts.append(
                HistoricalPriceAttempt(
                    max_points=max_points,
                    success=False,
                    error="empty-price-list",
                )
            )
            continue
        attempts.append(
            HistoricalPriceAttempt(
                max_points=max_points,
                success=True,
                price_count=len(series.prices),
            )
        )
        return HistoricalPriceFetchResult(
            epic=epic,
            resolution=resolution,
            requested_max_points=requested_max_points,
            selected_max_points=max_points,
            series=series,
            attempts=tuple(attempts),
        )
    return HistoricalPriceFetchResult(
        epic=epic,
        resolution=resolution,
        requested_max_points=requested_max_points,
        selected_max_points=None,
        series=None,
        attempts=tuple(attempts),
    )


def _safe_url_for_log(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path
    for private_prefix in ("/gateway/deal/confirms/", "/gateway/deal/positions/otc/"):
        if path.startswith(private_prefix):
            path = f"{private_prefix}[redacted]"
            break
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _market_summary_from_mapping(item: dict[str, Any]) -> MarketSummary:
    return MarketSummary(
        epic=str(item.get("epic", "")),
        instrument_name=str(
            item.get("instrumentName") or item.get("name") or item.get("instrument") or ""
        ),
        instrument_type=item.get("instrumentType"),
        expiry=item.get("expiry"),
        market_status=item.get("marketStatus"),
        raw=item,
    )


def _format_ig_datetime(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S")


def _is_malformed_date_error(error: Exception | str) -> bool:
    message = str(error).lower()
    return "malformed.date" in message and "http 400" in message
