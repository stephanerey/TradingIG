"""Append-only observations of client dispatches to OpenAI Responses."""

from __future__ import annotations

import json
import logging
import re
import socket
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http.client import IncompleteRead, RemoteDisconnected
from typing import Literal
from urllib.error import HTTPError, URLError
from uuid import uuid4

from trading_ig_assistant.adapters.openai_market_context import (
    OpenAIContextProviderError,
    OpenAIHttpResponse,
    ResponsesTransport,
    _fetch_response,
)
from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.utils.redaction import REDACTED, is_secret_key, redact_text

OpenAIRequestKind = Literal["plans_web", "plans_structured", "watch_automatic", "watch_manual"]
OpenAIRequestStatus = Literal["started", "response", "failed"]
_KINDS = frozenset({"plans_web", "plans_structured", "watch_automatic", "watch_manual"})
_MARKETS = frozenset(market.value for market in CanonicalUnderlyingId)
_SCOPE = "openai:activity"
_INSTRUMENT = "openai:responses"
_EVENT_TYPE = "openai_request_activity"
_LOGGER = logging.getLogger(__name__)
_DISPLAY_LIMIT = 48_000
_JSON_LIMIT = 1_000_000
_PRIVATE_KEYS = frozenset({
    "account", "accountbalance", "accountid", "accountnumber", "accountref", "accountscope",
    "apikey", "authorization", "availablefunds", "balance", "cookie", "credential", "credentials",
    "dealid", "dealreference", "email", "equity", "headers", "identifier", "password",
    "portfoliobalance", "proxyauthorization", "requestheaders", "responseheaders", "setcookie",
    "username", "xapikey", "xigapikey", "xsecuritytoken",
})
_TOKEN_COUNT_KEYS = frozenset({
    "cachedtokens", "inputtokens", "maxoutputtokens", "outputtokens", "reasoningtokens",
    "totaltokens",
})
_CREDENTIAL_SIGNATURE = re.compile(
    r"\b(?:bearer[ \t]+[A-Za-z0-9._~+/-]+=*|sk-[A-Za-z0-9_-]{10,}|"
    r"tvly-[A-Za-z0-9_-]{8,}|(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{10,}|"
    r"ig-account:[a-f0-9]{12,})\b",
    re.IGNORECASE,
)
_PRIVATE_TEXT_FIELD = re.compile(
    r"(\b(?:api[-_ ]?key|password|account[-_ ]?(?:id|number|ref)|(?:access[-_ ]?)?token|"
    r"secret|authorization)\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&}]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class OpenAIRequestActivity:
    request_id: str
    kind: OpenAIRequestKind
    model: str
    markets: tuple[str, ...]
    started_at_utc: datetime
    finished_at_utc: datetime | None = None
    status: OpenAIRequestStatus = "started"
    detail: str = ""
    request_text: str = field(default="", repr=False)
    response_text: str = field(default="", repr=False)
    origin: AnalysisOrigin | None = None
    cycle_id: str = ""
    provider_request_id: str = ""
    timeout_seconds: float | None = None
    duration_seconds: float | None = None
    delivery: str = ""
    validation: str = ""
    scenario_count: int | None = None
    rejections: tuple[str, ...] = ()
    retained: int | None = None
    cycle_status: str = ""
    request_bytes: int | None = None
    response_bytes: int | None = None
    request_sha256: str = ""
    response_sha256: str = ""
    provider_error_code: str = ""
    provider_error_type: str = ""

    def with_cycle(self, event: JournalEvent) -> OpenAIRequestActivity:
        """Attach local conversion separately from provider schema acceptance."""
        if event.correlation_id != self.cycle_id or event.event_type != "market_plan_cycle":
            return self
        count = event.payload.get("retained")
        status = event.payload.get("status")
        reasons = event.payload.get("refusals")
        outcomes = ("cancelled", "expired", "validated", "failed")
        return replace(
            self, retained=count if type(count) is int and count >= 0 else None,
            cycle_status=status if status in outcomes else "",
            rejections=tuple(dict.fromkeys((
                *self.rejections,
                *(_safe_code(x) for x in reasons if _safe_code(x)),
            ))) if isinstance(reasons, list) else self.rejections,
        )


@dataclass
class ActivityTransport:
    """One attempt at a time. Application validation follows the HTTP response."""

    kind: OpenAIRequestKind
    model: str
    markets: tuple[str, ...]
    send: ResponsesTransport
    journal: OpenAIActivityJournal | None = None
    observer: Callable[[OpenAIRequestActivity], None] | None = None
    origin: AnalysisOrigin | None = None
    cycle_id: str = ""
    on_dispatch: Callable[[str], None] | None = None
    monotonic: Callable[[], float] = time.monotonic
    deadline: float | None = None
    allowed: Callable[[], bool] | None = None
    last: OpenAIRequestActivity | None = field(init=False, default=None)

    def _emit(self, activity: OpenAIRequestActivity) -> None:
        self.last = activity
        if self.journal is not None:
            self.journal._report(activity, self.observer)

    def _now(self) -> datetime:
        return self.journal._stamp() if self.journal else datetime.now(UTC)

    def check(self, now: float) -> None:
        if self.deadline is not None and now >= self.deadline:
            raise OpenAIContextProviderError("Expired", reason_code="AI_PLAN_EXPIRED")
        if self.allowed is not None and not self.allowed():
            raise OpenAIContextProviderError("Cancelled", reason_code="AI_PLAN_CANCELLED")

    def __call__(
        self, url: str, headers: Mapping[str, str], body: bytes,
        timeout_seconds: float, max_response_bytes: int,
    ) -> OpenAIHttpResponse:
        secrets = _header_secrets(headers)
        request_id = uuid4().hex
        headers = {**headers, "X-Client-Request-Id": request_id}
        started = OpenAIRequestActivity(
            request_id, self.kind, self.model, self.markets, self._now(),
            request_text=_display_text(body, secrets) if self.journal else "",
            request_bytes=len(body) if isinstance(body, bytes) else None,
            request_sha256=sha256(body).hexdigest() if isinstance(body, bytes) else "",
            origin=self.origin, cycle_id=_safe_id(self.cycle_id) or request_id,
            timeout_seconds=timeout_seconds, delivery="sending",
        )
        self._emit(started)
        start = self.monotonic()
        sent = False
        try:
            self.check(start)
            if self.deadline is not None:
                timeout_seconds = min(timeout_seconds, self.deadline - start)
            sent = True
            response = self.send(url, headers, body, timeout_seconds, max_response_bytes)
        except Exception as exc:
            detail = failure_detail(exc)
            http = _http_error(exc)
            failure = provider_failure(exc)
            sent = sent and detail not in {"DNS", "TLS_HANDSHAKE", "CONNECTION_REFUSED"}
            delivery = "received" if http else "no_response" if sent else "not_sent"
            provider_id = _http_header(http, "x-request-id")
            self._emit(replace(
                started, status="failed", detail=detail, delivery=delivery,
                provider_request_id=_safe_id(provider_id, secrets),
                provider_error_code=failure.code if failure else "",
                provider_error_type=failure.error_type if failure else "",
                timeout_seconds=timeout_seconds, duration_seconds=max(0., self.monotonic() - start),
                finished_at_utc=max(started.started_at_utc, self._now()),
            ))
            raise
        else:
            finish = self.monotonic()
            self._emit(replace(
                started, status="response", delivery="received",
                timeout_seconds=timeout_seconds, duration_seconds=max(0., finish - start),
                provider_request_id=_safe_id(response.provider_request_id, secrets),
                finished_at_utc=max(started.started_at_utc, self._now()),
                response_text=_display_text(response.body, secrets) if self.journal else "",
                response_bytes=len(response.body) if isinstance(response.body, bytes) else None,
                response_sha256=(
                    sha256(response.body).hexdigest() if isinstance(response.body, bytes) else ""
                ),
            ))
            self.check(finish)
            if finish - start >= timeout_seconds:
                raise OpenAIContextProviderError("Late response", reason_code="TIMEOUT")
            return response
        finally:
            # The automatic lease already holds the capacity. Count an uncertain dispatch
            # conservatively, but release unstarted phases and proven connection refusals.
            if sent and self.on_dispatch is not None:
                self.on_dispatch(self.kind)

    def validate(
        self, status: str, *, scenario_count: int | None = None, rejections: tuple[str, ...] = (),
    ) -> None:
        if self.last is None or self.last.validation:
            return
        self._emit(replace(
            self.last, validation=_safe_code(status), scenario_count=scenario_count,
            rejections=tuple(_safe_code(code) for code in rejections),
        ))


class OpenAIActivityJournal:
    def __init__(
        self, repository: JournalEventRepository, *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repository, self._now = repository, now

    def track(
        self, *, kind: OpenAIRequestKind, model: str, markets: tuple[str, ...],
        transport: ResponsesTransport | None = None,
        on_activity: Callable[[OpenAIRequestActivity], None] | None = None,
        origin: AnalysisOrigin | None = None,
        cycle_id: str = "",
        on_dispatch: Callable[[str], None] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> ActivityTransport:
        if kind not in _KINDS:
            raise ValueError("Unknown OpenAI activity kind")
        if origin is None and kind.startswith("watch_"):
            origin = AnalysisOrigin(kind.removeprefix("watch_"))
        return ActivityTransport(
            kind, _safe_model(model), _safe_markets(markets), transport or _fetch_response,
            self, on_activity, origin, cycle_id, on_dispatch, monotonic,
        )

    def recent(self, *, limit: int = 20) -> tuple[OpenAIRequestActivity, ...]:
        """Return the latest status of each recently active request, newest first."""
        if not 1 <= limit <= 100:
            raise ValueError("OpenAI activity history requires a bounded limit")
        events = self._repository.recent_events_for_instrument(
            account_ref=_SCOPE, instrument_id=_INSTRUMENT, event_types=(_EVENT_TYPE,),
            limit=limit * 3,
        )
        activities: dict[str, OpenAIRequestActivity] = {}
        for event in events:
            if event.correlation_id not in activities and (activity := _read_activity(event)):
                activities[event.correlation_id] = activity
                if len(activities) == limit:
                    break
        if any(a.kind.startswith("plans_") and a.cycle_id for a in activities.values()):
            cycles = self._repository.recent_events_for_instrument(
                account_ref="market-plans:analysis", instrument_id="market-plans:analysis",
                event_types=("market_plan_cycle",), limit=limit * 3,
            )
            indexed = {event.correlation_id: event for event in cycles}
            for key, activity in activities.items():
                if cycle := indexed.get(activity.cycle_id):
                    activities[key] = activity.with_cycle(cycle)
        return tuple(activities.values())

    def _stamp(self) -> datetime:
        try:
            value = self._now()
            if value.utcoffset() is not None:
                return value.astimezone(UTC)
        except Exception:
            _LOGGER.debug("OpenAI activity clock unavailable")
        return datetime.now(UTC)

    def _report(
        self, activity: OpenAIRequestActivity,
        observer: Callable[[OpenAIRequestActivity], None] | None,
    ) -> None:
        if observer is not None:
            try:
                observer(activity)
            except Exception:
                _LOGGER.debug("OpenAI activity observer unavailable")
        try:
            self._repository.append(JournalEvent(
                f"{_SCOPE}:{activity.request_id}:{activity.validation or activity.status}",
                activity.finished_at_utc or activity.started_at_utc, _EVENT_TYPE,
                activity.request_id, _SCOPE, _INSTRUMENT,
                payload={
                    "kind": activity.kind,
                    "model": activity.model,
                    "markets": list(activity.markets),
                    "started_at_utc": activity.started_at_utc.isoformat(),
                    "status": activity.status,
                    "detail": activity.detail,
                    "origin": activity.origin.value if activity.origin is not None else None,
                    "cycle_id": activity.cycle_id,
                    "provider_request_id": activity.provider_request_id,
                    "provider_error_code": _provider_code(activity.provider_error_code),
                    "provider_error_type": _provider_code(activity.provider_error_type),
                    "timeout_seconds": activity.timeout_seconds,
                    "duration_seconds": activity.duration_seconds,
                    "delivery": activity.delivery,
                    "validation": activity.validation,
                    "scenario_count": activity.scenario_count,
                    "rejections": list(activity.rejections),
                    # Fingerprint only the serialized bodies. Delivery remains a separate fact.
                    "request_bytes": activity.request_bytes,
                    "request_sha256": activity.request_sha256,
                    "response_bytes": activity.response_bytes,
                    "response_sha256": activity.response_sha256,
                },
            ))
        except Exception:
            _LOGGER.debug("OpenAI activity journal unavailable")


def _causes(error: BaseException):
    for _ in range(8):
        yield error
        reason = error.reason if isinstance(error, URLError) else None
        cause = reason if isinstance(reason, BaseException) else error.__cause__
        if cause is None:
            return
        error = cause


def _http_error(error: Exception) -> HTTPError | None:
    return next((e for e in _causes(error) if isinstance(e, HTTPError)), None)


def _http_header(http: HTTPError | None, key: str) -> str:
    if http is None or not http.headers:
        return ""
    return next((v for k, v in http.headers.items() if k.lower() == key.lower()), "")


@dataclass(frozen=True)
class ProviderFailure:
    """Only allowlisted metadata. The provider body is consumable exactly once."""

    category: str
    status: int
    code: str
    error_type: str
    delay_ms: int | None = None
    retry_at: datetime | None = None
    delay_source: str = ""

    def deadline(self, now: datetime) -> datetime | None:
        if self.delay_ms is not None:
            return now + timedelta(milliseconds=self.delay_ms)
        if self.retry_at and self.retry_at > now:
            return self.retry_at
        return None


_LIMITS = {
    "billing_hard_limit_reached": "spending_limit",
    "project_spend_limit_exceeded": "spending_limit",
    "organization_spend_limit_exceeded": "spending_limit",
    "organization_usage_limit_exceeded": "usage_limit",
    "usage_limit_reached": "usage_limit",
    "usage_limit_exceeded": "usage_limit",
    "insufficient_quota": "quota",
    "credit_balance_exhausted": "quota",
    "quota_exceeded": "quota",
    "rate_limit_exceeded": "rate_limit",
    "rate_limit_error": "rate_limit",
    "slow_down": "rate_limit",
}
_PROVIDER_CODES = frozenset(_LIMITS) | {"tokens", "requests", "invalid_request_error"}


def _provider_code(value: object) -> str:
    return value if isinstance(value, str) and value in _PROVIDER_CODES else ""


def provider_failure(error: Exception) -> ProviderFailure | None:
    """Parse an HTTP incident, also when the adapter has wrapped the HTTPError."""
    http = _http_error(error)
    if http is None or http.code != 429:
        return None
    if hasattr(http, "_safe_limit"):
        return http._safe_limit
    record = {}
    try:
        body = json.loads(http.read(16_384))
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            record = body["error"]
    except (ValueError, TypeError, RecursionError, AttributeError, OSError, IncompleteRead):
        pass
    code = _provider_code(record.get("code"))
    kind = _provider_code(record.get("type"))
    # A firm limit always takes precedence over a generic rate error.
    category = next((v for k, v in _LIMITS.items() if k in (code, kind)), "unknown_429")
    result = ProviderFailure(category, 429, code, kind)
    for name, scale in (("retry-after-ms", 1), ("retry-after", 1000)):
        raw = _http_header(http, name)
        if not isinstance(raw, str) or len(raw) > 64 or not (value := raw.strip()):
            continue
        if re.fullmatch(r"[0-9]{1,11}" if scale == 1 else r"[0-9]{1,9}", value):
            if scale == 1 and not int(value):
                continue
            result = replace(result, delay_ms=int(value) * scale, delay_source=name)
            break
        if name == "retry-after":
            try:
                dt = parsedate_to_datetime(value)
                if dt.tzinfo:
                    result = replace(result, retry_at=dt.astimezone(UTC), delay_source=name)
            except (TypeError, ValueError, OverflowError):
                pass
    http._safe_limit = result
    return result


def _http_detail(http: HTTPError) -> str:
    detail = getattr(http, "_safe_openai_detail", None)
    if detail is not None:
        return detail
    if type(http.code) is not int or not 100 <= http.code <= 599:
        return "HTTP"
    detail = f"HTTP {http.code}"
    failure = provider_failure(http)
    if failure:
        detail += {
            "quota": " QUOTA",
            "spending_limit": " SPENDING_LIMIT",
            "usage_limit": " USAGE_LIMIT",
            "rate_limit": " RATE_LIMIT",
        }.get(failure.category, "")
    retry = _http_header(http, "Retry-After")
    retry = retry.strip() if isinstance(retry, str) and len(retry) <= 64 else ""
    if failure and failure.delay_source == "retry-after-ms":
        detail += f" Retry-After {failure.delay_ms}ms"
        retry = ""
    if retry:
        if re.fullmatch(r"[0-9]{1,9}", retry):
            detail += f" Retry-After {retry}s"
        else:
            try:
                instant = parsedate_to_datetime(retry)
                if instant.tzinfo:
                    detail += f" Retry-After {instant.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"
            except (TypeError, ValueError, OverflowError):
                pass
    http._safe_openai_detail = detail
    return detail


def failure_detail(error: Exception) -> str:
    """Retain a bounded diagnostic from the exception chain, never exception strings."""
    network = False
    for cause in _causes(error):
        if isinstance(cause, HTTPError):
            return _http_detail(cause)
        if isinstance(cause, socket.gaierror):
            return "DNS"
        if isinstance(cause, ssl.SSLCertVerificationError):
            return "TLS_HANDSHAKE"
        if isinstance(cause, ssl.SSLError):
            return "TLS"
        if isinstance(cause, TimeoutError):
            return "TIMEOUT"
        if isinstance(cause, ConnectionRefusedError):
            return "CONNECTION_REFUSED"
        if isinstance(cause, (ConnectionError, IncompleteRead, RemoteDisconnected)):
            return "CONNECTION_INTERRUPTED"
        if isinstance(cause, (json.JSONDecodeError, UnicodeDecodeError)):
            return "INVALID_JSON"
        network |= isinstance(cause, OSError)
    code = getattr(error, "reason_code", "")
    if network or code == "AI_PROVIDER_UNREACHABLE":
        return "NETWORK"
    return _safe_code(code) if code else "TRANSPORT_FAILURE"


def _safe_code(value: object) -> str:
    if not isinstance(value, str) or _CREDENTIAL_SIGNATURE.search(value):
        return ""
    if re.fullmatch(
        r"HTTP [1-5][0-9]{2}(?: QUOTA| RATE_LIMIT| SPENDING_LIMIT| USAGE_LIMIT)?"
        r"(?: Retry-After (?:[0-9]{1,9}s|[0-9]{1,11}ms|[0-9T:Z-]{20}))?|[A-Z0-9_]{1,96}", value,
    ):
        return value
    return ""


def _safe_id(value: object, secrets: tuple[str, ...] = ()) -> str:
    if (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value)
            and not _CREDENTIAL_SIGNATURE.search(value)
            and not any(secret in value for secret in secrets)):
        return value
    return ""


def _seconds(value: object) -> float | None:
    return float(value) if type(value) in (float, int) and 0 <= value < 86400 else None


def _fingerprint(payload: dict, prefix: str) -> tuple[int | None, str]:
    size, value = payload.get(f"{prefix}_bytes"), payload.get(f"{prefix}_sha256")
    if (type(size) is int and size >= 0 and isinstance(value, str)
            and re.fullmatch("[a-f0-9]{64}", value)):
        return size, value
    return None, ""


def _read_activity(event: JournalEvent) -> OpenAIRequestActivity | None:
    payload = event.payload
    kind, status = payload.get("kind"), payload.get("status")
    if not isinstance(kind, str) or kind not in _KINDS or status not in (
        "started", "response", "failed",
    ):
        return None
    try:
        started = datetime.fromisoformat(payload["started_at_utc"])
    except (KeyError, TypeError, ValueError):
        return None
    if started.utcoffset() != UTC.utcoffset(started) or event.timestamp_utc < started:
        return None
    origin = payload.get("origin")
    delivery = payload.get("delivery")
    count = payload.get("scenario_count")
    rejections = payload.get("rejections")
    request_size, request_hash = _fingerprint(payload, "request")
    response_size, response_hash = _fingerprint(payload, "response")
    return OpenAIRequestActivity(
        event.correlation_id, kind, _safe_model(payload.get("model")),
        _safe_markets(payload.get("markets")), started,
        event.timestamp_utc if status != "started" else None, status,
        _safe_code(payload.get("detail")),
        origin=AnalysisOrigin(origin) if origin in ("manual", "automatic") else None,
        cycle_id=_safe_id(payload.get("cycle_id")),
        provider_request_id=_safe_id(payload.get("provider_request_id")),
        provider_error_code=_provider_code(payload.get("provider_error_code")),
        provider_error_type=_provider_code(payload.get("provider_error_type")),
        timeout_seconds=_seconds(payload.get("timeout_seconds")),
        duration_seconds=_seconds(payload.get("duration_seconds")),
        delivery=delivery if delivery in ("received", "not_sent", "sending", "no_response") else "",
        validation=_safe_code(payload.get("validation")),
        scenario_count=count if type(count) is int and count >= 0 else None,
        request_bytes=request_size, request_sha256=request_hash,
        response_bytes=response_size, response_sha256=response_hash,
        rejections=tuple(_safe_code(x) for x in rejections) if isinstance(rejections, list) else (),
    )


def _safe_model(value: object) -> str:
    return (
        value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", value)
        and not _CREDENTIAL_SIGNATURE.search(value) else "unknown"
    )


def _safe_markets(value: object) -> tuple[str, ...]:
    if not isinstance(value, (tuple, list)):
        return ()
    return tuple(dict.fromkeys(
        market for market in value if isinstance(market, str) and market in _MARKETS
    ))


def _private_key(key: str) -> bool:
    normalized = "".join(character for character in key.lower() if character.isalnum())
    return normalized in _PRIVATE_KEYS or (
        normalized not in _TOKEN_COUNT_KEYS and is_secret_key(key)
    )


def _header_secrets(headers: Mapping[str, str]) -> tuple[str, ...]:
    values = set()
    for key, value in headers.items():
        if _private_key(key):
            credential = value.strip()
            if credential.lower().startswith(("bearer ", "basic ")):
                credential = credential.partition(" ")[2].strip()
            if credential:
                values.add(credential)
    return tuple(sorted(values, key=len, reverse=True))


def _safe_content(value: object, secrets: tuple[str, ...], depth: int = 0) -> object:
    if depth >= 20:
        return "[Contenu imbriqué omis]"
    if isinstance(value, dict):
        return {
            _safe_string(key, secrets): REDACTED if _private_key(key) else (
                _safe_content(child, secrets, depth + 1)
            )
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [_safe_content(item, secrets, depth + 1) for item in value]
    if isinstance(value, str):
        # Responses encodes the application input and structured output again as JSON strings.
        if value.lstrip().startswith(("{", "[")):
            try:
                nested = json.loads(value)
            except (ValueError, RecursionError):
                pass
            else:
                return _safe_content(nested, secrets, depth + 1)
        return _safe_string(value, secrets)
    return value


def _safe_string(value: str, secrets: tuple[str, ...]) -> str:
    value = _CREDENTIAL_SIGNATURE.sub(REDACTED, value)
    value = redact_text(value, secrets)
    return _PRIVATE_TEXT_FIELD.sub(lambda match: match[1] + REDACTED, value)


def _display_text(body: bytes, secrets: tuple[str, ...]) -> str:
    if not isinstance(body, bytes):
        return "[Contenu JSON indisponible]"
    if len(body) > _JSON_LIMIT:
        return "[Contenu trop volumineux]"
    try:
        document = json.loads(body)
        if isinstance(document, dict) and document.get("error"):
            return "[Corps d’erreur omis]"
        value = _safe_content(document, secrets)
        pretty = json.dumps(value, ensure_ascii=False, indent=2)
    except (ValueError, UnicodeError, TypeError, RecursionError):
        return "[Contenu JSON indisponible]"
    if len(pretty) > _DISPLAY_LIMIT:
        return pretty[:_DISPLAY_LIMIT] + "\n[Contenu abrégé]"
    return pretty
