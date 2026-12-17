"""Append-only observations of client dispatches to OpenAI Responses."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal
from urllib.error import HTTPError, URLError
from uuid import uuid4

from trading_ig_assistant.adapters.openai_market_context import (
    OpenAIContextProviderError,
    OpenAIHttpResponse,
    ResponsesTransport,
    _fetch_response,
)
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
    ) -> ResponsesTransport:
        if kind not in _KINDS:
            raise ValueError("Unknown OpenAI activity kind")
        model = _safe_model(model)
        markets = _safe_markets(markets)
        send = transport or _fetch_response

        def dispatch(
            url: str, headers: Mapping[str, str], body: bytes,
            timeout_seconds: float, max_response_bytes: int,
        ) -> OpenAIHttpResponse:
            secrets = _header_secrets(headers)
            request_text = _display_text(body, secrets)
            started = OpenAIRequestActivity(
                uuid4().hex, kind, model, markets, self._stamp(), request_text=request_text,
            )
            self._report(started, on_activity)
            try:
                response = send(url, headers, body, timeout_seconds, max_response_bytes)
            except Exception as exc:
                self._report(replace(
                    started, status="failed", detail=_failure_detail(exc),
                    finished_at_utc=max(started.started_at_utc, self._stamp()),
                ), on_activity)
                raise
            self._report(replace(
                started, status="response",
                finished_at_utc=max(started.started_at_utc, self._stamp()),
                response_text=_display_text(response.body, secrets),
            ), on_activity)
            return response

        return dispatch

    def recent(self, *, limit: int = 20) -> tuple[OpenAIRequestActivity, ...]:
        """Return the latest status of each recently active request, newest first."""
        if not 1 <= limit <= 100:
            raise ValueError("OpenAI activity history requires a bounded limit")
        events = self._repository.recent_events_for_instrument(
            account_ref=_SCOPE, instrument_id=_INSTRUMENT, event_types=(_EVENT_TYPE,),
            limit=limit * 2,
        )
        activities: dict[str, OpenAIRequestActivity] = {}
        for event in events:
            if event.correlation_id not in activities and (activity := _read_activity(event)):
                activities[event.correlation_id] = activity
                if len(activities) == limit:
                    break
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
                f"{_SCOPE}:{activity.request_id}:{activity.status}",
                activity.finished_at_utc or activity.started_at_utc, _EVENT_TYPE,
                activity.request_id, _SCOPE, _INSTRUMENT,
                payload={
                    "kind": activity.kind,
                    "model": activity.model,
                    "markets": list(activity.markets),
                    "started_at_utc": activity.started_at_utc.isoformat(),
                    "status": activity.status,
                    "detail": activity.detail,
                },
            ))
        except Exception:
            _LOGGER.debug("OpenAI activity journal unavailable")


def _failure_detail(error: Exception) -> str:
    cause = error.__cause__
    http = error if isinstance(error, HTTPError) else cause
    if isinstance(http, HTTPError) and type(http.code) is int and 100 <= http.code <= 599:
        return f"HTTP {http.code}"
    if isinstance(error, (URLError, OSError)) or isinstance(cause, (URLError, OSError)) or (
        isinstance(error, OpenAIContextProviderError)
        and error.reason_code == "AI_PROVIDER_UNREACHABLE"
    ):
        return "NETWORK"
    return "TRANSPORT_FAILURE"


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
    detail = payload.get("detail")
    if not isinstance(detail, str) or not re.fullmatch(
        r"(?:HTTP [1-5][0-9]{2}|NETWORK|TRANSPORT_FAILURE)?", detail,
    ):
        detail = ""
    return OpenAIRequestActivity(
        event.correlation_id, kind, _safe_model(payload.get("model")),
        _safe_markets(payload.get("markets")), started,
        event.timestamp_utc if status != "started" else None, status, detail,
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
    if len(body) > _JSON_LIMIT:
        return "[Contenu trop volumineux]"
    try:
        value = _safe_content(json.loads(body), secrets)
        pretty = json.dumps(value, ensure_ascii=False, indent=2)
    except (ValueError, UnicodeError, TypeError, RecursionError):
        return "[Contenu JSON indisponible]"
    if len(pretty) > _DISPLAY_LIMIT:
        return pretty[:_DISPLAY_LIMIT] + "\n[Contenu abrégé]"
    return pretty
