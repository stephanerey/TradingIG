from datetime import UTC, datetime
from unittest import mock

import pytest

from trading_ig_assistant.adapters.credentials import IGCredentials
from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC, DemoScopeError
from trading_ig_assistant.adapters.ig_rest import (
    IGAPIError,
    IGRestAdapter,
    IGSession,
    LiveTradingDisabledError,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.runtime.ig_session_runtime import (
    ActiveIGConnection,
    ReadOnlyIGSessionRuntime,
)
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.services.ig_connection_service import (
    AccountSwitchNotConfirmedError,
    IGConnectionRequest,
)


class FakeReadOnlyAdapter:
    def __init__(self) -> None:
        self.credentials: IGCredentials | None = None
        self.logged_out = False
        self.switch_result = "ACCOUNT-B"

    def login(self, credentials: IGCredentials) -> IGSession:
        self.credentials = credentials
        return IGSession(
            cst="fake-cst",
            security_token="fake-token",
            current_account_id="ACCOUNT-A",
        )

    def get_accounts(self) -> list[Account]:
        return [
            Account(account_id="ACCOUNT-A", account_name="Demo A"),
            Account(account_id="ACCOUNT-B", account_name="Demo B"),
        ]

    def switch_account(self, _account_id: str) -> IGSession:
        return IGSession(
            cst="fake-cst",
            security_token="fake-token",
            current_account_id=self.switch_result,
        )

    def logout(self) -> None:
        self.logged_out = True


def _request(*, selected_account_id: str | None = None) -> IGConnectionRequest:
    return IGConnectionRequest(
        environment=IGEnvironment.DEMO,
        username="synthetic-user",
        password="fake-password",
        api_key="fake-api-key",
        selected_account_id=selected_account_id,
    )


def test_read_only_session_runtime_owns_one_adapter_until_disconnect() -> None:
    adapter = FakeReadOnlyAdapter()
    factory_calls: list[IGEnvironment] = []
    runtime = ReadOnlyIGSessionRuntime(
        lambda environment: factory_calls.append(environment) or adapter
    )

    connection = runtime.connect(_request())

    assert runtime.active_connection is connection
    assert connection.adapter is adapter
    assert factory_calls == [IGEnvironment.DEMO]
    assert adapter.credentials is not None
    assert "fake-password" not in repr(adapter.credentials)

    runtime.disconnect()

    assert runtime.active_connection is None
    assert adapter.logged_out is True


def test_default_live_adapter_is_always_constructed_read_only() -> None:
    runtime = ReadOnlyIGSessionRuntime()
    sentinel = object()

    with mock.patch(
        "trading_ig_assistant.app.runtime.ig_session_runtime.IGRestAdapter",
        return_value=sentinel,
    ) as adapter_type:
        adapter = runtime._default_adapter_factory(IGEnvironment.LIVE)

    assert adapter is sentinel
    adapter_type.assert_called_once_with(environment=IGEnvironment.LIVE, read_only=True)


def test_manual_demo_pins_runtime_account_until_worker_finishes() -> None:
    adapter = FakeReadOnlyAdapter()
    runtime = ReadOnlyIGSessionRuntime(lambda _environment: adapter)
    connection = runtime.connect(_request())
    with mock.patch(
        "trading_ig_assistant.app.runtime.ig_session_runtime.IGManualDemoAdapter"
    ) as demo_adapter:
        with runtime.manual_demo_session(connection, "ACCOUNT-A") as broker:
            assert broker is demo_adapter.return_value
            demo_adapter.assert_called_once_with(adapter, "ACCOUNT-A")
            with pytest.raises(RuntimeError, match="busy"):
                runtime.switch_account("ACCOUNT-B")
            with pytest.raises(RuntimeError, match="busy"):
                runtime.disconnect()
        runtime.switch_account("ACCOUNT-B")
        with pytest.raises(RuntimeError, match="context_changed"):
            with runtime.manual_demo_session(connection, "ACCOUNT-A"):
                pytest.fail("a stale ticket reached the broker")
        runtime.disconnect()
        assert adapter.logged_out


def test_manual_live_requires_opt_in_and_only_owns_the_attested_runtime_scope() -> None:
    http = mock.Mock()
    adapter = IGRestAdapter(environment=IGEnvironment.LIVE, http_client=http)
    adapter._session = IGSession("fake-cst", "fake-token", "ACCOUNT-A")
    connection = ActiveIGConnection(IGEnvironment.LIVE, "ACCOUNT-A", [], adapter)
    default_runtime = ReadOnlyIGSessionRuntime()
    default_runtime.replace_for_legacy_migration(connection)

    with pytest.raises(RuntimeError, match="live_disabled"):
        with default_runtime.manual_live_session(connection, "ACCOUNT-A"):
            pytest.fail("default runtime provided LIVE mutation access")

    enabled_runtime = ReadOnlyIGSessionRuntime(manual_live_enabled=True)
    enabled_runtime.replace_for_legacy_migration(connection)
    with pytest.raises(RuntimeError, match="context_changed"):
        with enabled_runtime.manual_demo_session(connection, "ACCOUNT-A"):
            pytest.fail("DEMO context provided LIVE mutation access")
    with pytest.raises(RuntimeError, match="context_changed"):
        with enabled_runtime.manual_live_session(connection, "ACCOUNT-B"):
            pytest.fail("wrong account provided LIVE mutation access")
    with enabled_runtime.manual_live_session(connection, "ACCOUNT-A") as broker:
        assert broker.environment is IGEnvironment.LIVE
        assert adapter.read_only is True
        with pytest.raises(LiveTradingDisabledError):
            adapter.create_otc_position()
        with pytest.raises(RuntimeError, match="busy"):
            enabled_runtime.disconnect()
    with pytest.raises(DemoScopeError, match="authorization"):
        broker.positions()
    http.request.assert_not_called()


def test_runtime_live_quotes_are_bound_to_live_account_and_generation() -> None:
    runtime = TradingRuntime(manual_live_enabled=True)
    generation = runtime.begin_generation()
    connection = ActiveIGConnection(
        IGEnvironment.LIVE, "ACCOUNT-A", [], IGRestAdapter(IGEnvironment.LIVE)
    )
    now = datetime(2026, 12, 12, 12, tzinfo=UTC)
    quote = Quote(PILOT_EPIC, 8000, 8001, timestamp_ms=int(now.timestamp() * 1000))

    runtime.publish_manual_live_price(generation, quote, now)
    assert runtime.read_manual_live_quote(generation) is None
    runtime.replace_ig_connection_for_legacy_migration(connection)
    runtime.publish_manual_demo_price(generation, quote, now)
    assert runtime.read_manual_live_quote(generation) is None
    stale_owner = ActiveIGConnection(IGEnvironment.LIVE, "ACCOUNT-A", [], connection.adapter)
    runtime.publish_manual_live_price(generation, quote, now, expected=stale_owner)
    assert runtime.read_manual_live_quote(generation) is None
    runtime.publish_manual_live_price(generation, quote, now)
    assert runtime.read_manual_live_quote(generation) is not None
    connection.current_account_id = "ACCOUNT-B"
    assert runtime.read_manual_live_quote(generation) is None
    runtime.publish_manual_live_price(generation, quote, now)
    assert runtime.read_manual_live_quote(generation) is not None
    current_generation = runtime.begin_generation()
    runtime.publish_manual_live_price(generation, quote, now)
    assert runtime.read_manual_live_quote(current_generation) is None


def test_read_only_session_runtime_rejects_a_second_active_adapter() -> None:
    adapter = FakeReadOnlyAdapter()
    factory_calls = 0

    def factory(_environment: IGEnvironment):
        nonlocal factory_calls
        factory_calls += 1
        return adapter

    runtime = ReadOnlyIGSessionRuntime(factory)
    runtime.connect(_request())

    try:
        runtime.connect(_request())
    except RuntimeError as exc:
        assert "disconnect" in str(exc)
    else:
        raise AssertionError("a second active IG adapter must be rejected")

    assert factory_calls == 1
    runtime.disconnect()


def test_read_only_session_runtime_requires_confirmed_account_switch() -> None:
    adapter = FakeReadOnlyAdapter()
    runtime = ReadOnlyIGSessionRuntime(lambda _environment: adapter)
    connection = runtime.connect(_request())
    adapter.switch_result = "OTHER"

    try:
        runtime.switch_account("ACCOUNT-B")
    except AccountSwitchNotConfirmedError:
        pass
    else:
        raise AssertionError("an unconfirmed account switch must be rejected")

    assert connection.current_account_id == "ACCOUNT-A"
    assert runtime.active_connection is connection
    runtime.disconnect()


def test_failed_connection_logs_out_and_keeps_runtime_empty() -> None:
    class FailingAdapter(FakeReadOnlyAdapter):
        def get_accounts(self) -> list[Account]:
            raise RuntimeError("synthetic account failure")

    adapter = FailingAdapter()
    runtime = ReadOnlyIGSessionRuntime(lambda _environment: adapter)

    try:
        runtime.connect(_request())
    except RuntimeError as exc:
        assert "synthetic account failure" in str(exc)
    else:
        raise AssertionError("the synthetic connection must fail")

    assert runtime.active_connection is None
    assert adapter.logged_out is True


def test_fresh_invalid_client_token_retries_one_clean_session() -> None:
    class InvalidTokenAdapter(FakeReadOnlyAdapter):
        def get_accounts(self) -> list[Account]:
            raise IGAPIError(
                "IG REST request failed with HTTP 401: "
                "{'errorCode': 'error.security.client-token-invalid'}"
            )

    first = InvalidTokenAdapter()
    second = FakeReadOnlyAdapter()
    adapters = [first, second]
    delays: list[float] = []
    runtime = ReadOnlyIGSessionRuntime(
        lambda _environment: adapters.pop(0),
        token_retry_delay_seconds=0.25,
        sleep_fn=delays.append,
    )

    connection = runtime.connect(_request())

    assert connection.adapter is second
    assert first.logged_out is True
    assert delays == [0.25]
    runtime.disconnect()


def test_two_invalid_client_tokens_return_actionable_connection_error() -> None:
    class InvalidTokenAdapter(FakeReadOnlyAdapter):
        def get_accounts(self) -> list[Account]:
            raise IGAPIError(
                "IG REST request failed with HTTP 401: "
                "{'errorCode': 'error.security.client-token-invalid'}"
            )

    first = InvalidTokenAdapter()
    second = InvalidTokenAdapter()
    adapters = [first, second]
    runtime = ReadOnlyIGSessionRuntime(
        lambda _environment: adapters.pop(0),
        token_retry_delay_seconds=0,
        sleep_fn=lambda _delay: None,
    )

    try:
        runtime.connect(_request())
    except IGAPIError as exc:
        assert str(exc) == "connection.session_token_invalid"
    else:
        raise AssertionError("two rejected session tokens must fail explicitly")

    assert runtime.active_connection is None
    assert first.logged_out is True
    assert second.logged_out is True

