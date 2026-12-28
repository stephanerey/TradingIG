import json
import socket
import ssl
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

from trading_ig_assistant.adapters.openai_market_context import (
    OPENAI_RESPONSES_URL,
    OpenAIContextProviderError,
    OpenAIHttpResponse,
)
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.openai_activity import (
    OpenAIActivityJournal,
    failure_detail,
    provider_failure,
)

_NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
_FIXTURE_KEY = "fixture-provider-header-value"
_FIXTURE_ACCOUNT = "fixture-private-account"


def _encoded(value) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode()


def _response(value) -> OpenAIHttpResponse:
    return OpenAIHttpResponse(_encoded(value), OPENAI_RESPONSES_URL, "application/json")


@pytest.fixture
def repository(tmp_path):
    store = SQLiteStore(tmp_path / "activity.sqlite")
    store.initialize()
    return JournalEventRepository(store)


def test_dispatch_tracks_both_times_and_only_keeps_sanitized_bodies_in_memory(repository):
    times = iter((_NOW, _NOW + timedelta(seconds=2)))
    activity = OpenAIActivityJournal(repository, now=lambda: next(times))
    seen = []
    headers = {"Authorization": f"Bearer {_FIXTURE_KEY}", "Content-Type": "application/json"}
    body = _encoded({
        "model": "fixture-model", "max_output_tokens": 200,
        "input": json.dumps({
            "market": "FRANCE_40", "quote": 8_232.60,
            "account_id": _FIXTURE_ACCOUNT, "embedded": {"accessToken": "nested-private"},
            "message": f"Aucune clé à afficher {_FIXTURE_KEY}",
        }),
        "headers": {"private": "unexpected-private-header"},
    })
    result = _response({
        "output": [{"text": json.dumps({
            "summary": "Revoir la zone de prix", "password": "hidden-password",
            "message": f"Bearer {_FIXTURE_KEY}", "context": "Authorization: ghp_fixture01234567",
        })}],
        "usage": {"input_tokens": 116, "output_tokens": 41},
    })

    def transport(endpoint, forwarded_headers, forwarded_body, timeout, response_limit):
        assert endpoint == OPENAI_RESPONSES_URL
        assert forwarded_headers == {**headers, "X-Client-Request-Id": seen[0].request_id}
        assert forwarded_body == body and timeout == 60 and response_limit == 10_000
        assert activity.recent()[0].status == "started"
        assert seen[0].request_text and not seen[0].response_text
        return result

    send = activity.track(
        kind="plans_structured", model="fixture-model", markets=("FRANCE_40", "SPOT_GOLD"),
        transport=transport, on_activity=seen.append,
    )
    assert activity.recent() == ()
    assert send(OPENAI_RESPONSES_URL, headers, body, 60, 10_000) is result

    first, last = seen
    assert first.started_at_utc == _NOW and first.finished_at_utc is None
    assert last.finished_at_utc == _NOW + timedelta(seconds=2)
    assert first.request_id == last.request_id and last.status == "response"
    assert last.request_text == first.request_text
    assert "8232.6" in last.request_text and "max_output_tokens" in last.request_text
    assert "Revoir la zone de prix" in last.response_text and "input_tokens" in last.response_text
    combined = last.request_text + last.response_text
    assert all(value not in combined for value in (
        _FIXTURE_KEY, _FIXTURE_ACCOUNT, "nested-private", "unexpected-private-header",
        "hidden-password", "ghp_fixture01234567", "Bearer",
    ))

    (restored,) = OpenAIActivityJournal(repository).recent()
    assert restored.request_id == last.request_id
    assert (restored.kind, restored.markets) == ("plans_structured", ("FRANCE_40", "SPOT_GOLD"))
    assert restored.status == "response" and restored.finished_at_utc == last.finished_at_utc
    assert restored.request_text == restored.response_text == ""
    assert restored.request_bytes == len(body)
    assert restored.request_sha256 == sha256(body).hexdigest()
    assert restored.response_bytes == len(result.body)
    assert restored.response_sha256 == sha256(result.body).hexdigest()
    records = json.dumps([event.payload for event in repository.list_events()])
    assert len(repository.list_events()) == 2
    assert all(value not in records for value in (_FIXTURE_KEY, _FIXTURE_ACCOUNT, "Revoir", "8232"))


@pytest.mark.parametrize(("cause", "detail"), [
    (HTTPError(OPENAI_RESPONSES_URL, 429, "fixture-private-http-details", None, None), "HTTP 429"),
    (URLError("fixture-private-network-details"), "NETWORK"),
])
def test_failed_transport_has_safe_status_and_propagates_original_error(repository, cause, detail):
    activity = OpenAIActivityJournal(repository, now=lambda: _NOW)
    seen = []

    def transport(*_args):
        raise OpenAIContextProviderError("fixture-private-provider-message") from cause

    send = activity.track(
        kind="plans_web", model="fixture-model", markets=("SPOT_GOLD",), transport=transport,
        on_activity=seen.append,
    )
    with pytest.raises(OpenAIContextProviderError) as error:
        send(OPENAI_RESPONSES_URL, {}, _encoded({"input": "Brief Or Spot"}), 60, 10_000)

    assert error.value.__cause__ is cause
    assert [item.status for item in seen] == ["started", "failed"]
    assert seen[-1].detail == detail and seen[-1].response_text == ""
    (stored,) = activity.recent()
    assert stored.detail == detail and stored.status == "failed"
    assert stored.response_bytes is None and not stored.response_sha256
    assert "fixture-private" not in repr(stored)


def test_activity_io_and_observer_failure_do_not_prevent_the_transport():
    class BrokenJournal:
        def append(self, _event):
            raise OSError("private journal details")

    seen = []

    def observer(activity):
        seen.append(activity)
        raise RuntimeError("observer failure")

    send = OpenAIActivityJournal(BrokenJournal()).track(
        kind="watch_automatic", model="fixture-model", markets=(),
        transport=lambda *_args: _response({"status": "completed"}), on_activity=observer,
    )
    result = send(OPENAI_RESPONSES_URL, {}, b"Broken body", 60, 10_000)

    assert result.body == _encoded({"status": "completed"})
    assert [item.status for item in seen] == ["started", "response"]
    assert "Broken body" not in seen[0].request_text


def test_recent_shows_latest_state_once_and_body_preview_is_bounded(repository):
    activity = OpenAIActivityJournal(repository, now=lambda: _NOW)
    seen = []
    for kind in ("watch_manual", "plans_web", "plans_structured"):
        send = activity.track(
            kind=kind, model="fixture-model", markets=("FRANCE_40",),
            transport=lambda *_args: _response({"text": "a" * 100_000}), on_activity=seen.append,
        )
        send(OPENAI_RESPONSES_URL, {}, _encoded({"input": "Demande"}), 60, 200_000)

    assert len(seen[-1].response_text) < 50_000
    assert seen[-1].response_text.endswith("[Contenu abrégé]")
    assert [item.kind for item in activity.recent(limit=2)] == ["plans_structured", "plans_web"]
    assert all(item.status == "response" for item in activity.recent(limit=2))

@pytest.mark.parametrize(("cause", "detail", "delivery"), [
    (URLError(socket.gaierror("private")), "DNS", "not_sent"),
    (URLError(ssl.SSLCertVerificationError("private")), "TLS_HANDSHAKE", "not_sent"),
    (ssl.SSLError("private"), "TLS", "no_response"),
    (URLError(ConnectionRefusedError("private")), "CONNECTION_REFUSED", "not_sent"),
    (ConnectionResetError("private"), "CONNECTION_INTERRUPTED", "no_response"),
    (URLError(TimeoutError("private")), "TIMEOUT", "no_response"),
])
def test_transport_diagnostics_omit_network_exception_messages(repository, cause, detail, delivery):
    def transport(*_args):
        raise OpenAIContextProviderError("private") from cause

    accounted = []
    send = OpenAIActivityJournal(repository, now=lambda: _NOW).track(
        kind="watch_automatic", model="fixture", markets=("SPOT_GOLD",),
        transport=transport, on_dispatch=accounted.append,
    )
    with pytest.raises(OpenAIContextProviderError) as error:
        send(OPENAI_RESPONSES_URL, {}, b"{}", 110., 10_000)
    assert failure_detail(error.value) == detail
    record, = OpenAIActivityJournal(repository).recent()
    assert record.delivery == delivery and record.detail == detail
    assert accounted == ([] if delivery == "not_sent" else ["watch_automatic"])
    assert "private" not in repr(repository.list_events())


@pytest.mark.parametrize(
    ("status", "code", "detail"),
    [
        (401, None, "HTTP 401"),
        (403, None, "HTTP 403"),
        (503, None, "HTTP 503"),
        (429, "insufficient_quota", "HTTP 429 QUOTA"),
        (429, "credit_balance_exhausted", "HTTP 429 QUOTA"),
        (429, "project_spend_limit_exceeded", "HTTP 429 SPENDING_LIMIT"),
        (429, "organization_spend_limit_exceeded", "HTTP 429 SPENDING_LIMIT"),
        (429, "organization_usage_limit_exceeded", "HTTP 429 USAGE_LIMIT"),
        (429, "slow_down", "HTTP 429 RATE_LIMIT"),
        (429, "rate_limit_exceeded", "HTTP 429 RATE_LIMIT"),
        (429, "nonstandard", "HTTP 429"),
    ],
)
def test_only_safe_http_metadata_survives(repository, status, code, detail):
    def transport(*_args):
        raise HTTPError(
            OPENAI_RESPONSES_URL, status, "private",
            {"retry-after": "9", "X-Request-ID": "req_fixture", "Set-Cookie": "private"},
            BytesIO(_encoded({"error": {"code": code, "type": "requests", "message": "private"}})),
        )

    records = []
    accounted = []
    send = OpenAIActivityJournal(repository, now=lambda: _NOW).track(
        kind="watch_manual", model="fixture", markets=("SPOT_GOLD",),
        transport=transport, on_activity=records.append, on_dispatch=accounted.append,
    )
    with pytest.raises(HTTPError) as error:
        send(OPENAI_RESPONSES_URL, {}, b"{}", 110., 10_000)
    assert failure_detail(error.value) == detail + " Retry-After 9s"
    assert accounted == ["watch_manual"]
    record, = OpenAIActivityJournal(repository).recent()
    assert record.delivery == "received"
    assert record.provider_request_id == "req_fixture"
    assert record.detail == detail + " Retry-After 9s"
    assert record.provider_error_code == (code if code and code != "nonstandard" else "")
    assert record.provider_error_type == ("requests" if status == 429 else "")
    assert records[-1].response_text == ""
    assert "private" not in repr(repository.list_events())


@pytest.mark.parametrize(
    ("headers", "seconds"),
    [
        ({"Retry-After": "Wed, 16 Dec 2026 10:10:00 GMT"}, 600),
        ({"retry-after-ms": "2450", "Retry-After": "10"}, 2.45),
        ({"retry-after-ms": "0", "Retry-After": "10"}, 10),
        ({"retry-after-ms": "1200000000"}, 1_200_000),
        ({"Retry-After": "private", "retry-after-ms": "-20"}, None),
        ({"Retry-After": "9" * 100}, None),
    ],
)
def test_429_checks_both_fields_and_reads_error_only_once(headers, seconds):
    body = _encoded({"error": {"code": "rate_limit_error", "type": "credit_balance_exhausted"}})
    error = HTTPError(OPENAI_RESPONSES_URL, 429, "private", headers, BytesIO(body))
    assert failure_detail(error).startswith("HTTP 429 QUOTA")
    limit = provider_failure(error)
    assert limit.category == "quota" and limit.error_type == "credit_balance_exhausted"
    assert limit.deadline(_NOW) == (_NOW + timedelta(seconds=seconds) if seconds else None)
    assert "private" not in repr(limit)
