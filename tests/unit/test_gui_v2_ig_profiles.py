from __future__ import annotations

from datetime import datetime
from threading import get_ident

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets
from test_api_credential_manager import FakeKeyring

from trading_ig_assistant.adapters.credentials import (
    IGCredentials,
    KeyringApiKeyStore,
    KeyringCredentialStore,
    SecretValue,
)
from trading_ig_assistant.adapters.ig_rest import IGAPIError, IGRestAdapter, IGSession
from trading_ig_assistant.app.config import AppConfig, IGEnvironment, load_config
from trading_ig_assistant.app.qt_api_credentials_controller import ApiCredentialsController
from trading_ig_assistant.app.qt_connection_controller import ReadOnlyConnectionController
from trading_ig_assistant.app.qt_ig_profiles_controller import (
    IGProfilesController,
    probe_ig_profile,
)
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.services.api_credential_manager import ApiCredentialManager
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.settings_page import SettingsPage

DEMO, LIVE = IGEnvironment.DEMO, IGEnvironment.LIVE


@pytest.fixture
def application():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def profiles(application, tmp_path):
    backend = FakeKeyring()
    store = KeyringCredentialStore(keyring_backend=backend)
    config = AppConfig()
    path = tmp_path / "config.json"
    return backend, store, config, path, IGProfilesController(store, config, path)


def _wait_for_idle(controller) -> None:
    if not controller.busy:
        return
    loop = QtCore.QEventLoop()
    timer = QtCore.QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)

    def on_busy(busy):
        if not busy:
            loop.quit()

    controller.busy_changed.connect(on_busy)
    timer.start(3000)
    loop.exec()
    controller.busy_changed.disconnect(on_busy)
    assert not controller.busy


def test_fresh_restart_partial_edits_and_provider_isolation(profiles) -> None:
    backend, store, config, path, controller = profiles
    providers = KeyringApiKeyStore(keyring_backend=backend)
    for provider_id in ("ig", "tavily", "openai"):
        providers.set(provider_id, SecretValue(f"synthetic-{provider_id}-standalone"))
    prior = dict(backend.values)
    assert not controller.state(DEMO).configured
    assert not controller.state(LIVE).configured
    assert controller.save(DEMO, "same-user", "demo-password", "demo-key")
    assert controller.save(LIVE, "same-user", "live-password", "live-key")
    assert controller.save(DEMO, "same-user", "", "replacement-demo")
    assert controller.save(LIVE, "same-user", "replacement-live", "")
    assert not controller.save(DEMO, "new-user", "", "incomplete-key")
    assert controller.save(LIVE, "same-user", "", "")

    loaded_config = load_config(path)
    restarted_store = KeyringCredentialStore(keyring_backend=backend)
    restarted = IGProfilesController(restarted_store, loaded_config, path)
    assert restarted.reveal(DEMO, "password") == SecretValue("demo-password")
    assert restarted.reveal(DEMO, "api_key") == SecretValue("replacement-demo")
    assert restarted.reveal(LIVE, "password") == SecretValue("replacement-live")
    assert restarted.reveal(LIVE, "api_key") == SecretValue("live-key")
    assert restarted.delete(DEMO)
    assert not restarted.state(DEMO).configured
    assert restarted.state(LIVE).configured
    assert all(backend.values[key] == value for key, value in prior.items())
    assert len(backend.values) == len(prior) + 1
    json_text = path.read_text(encoding="utf-8")
    assert all(secret not in json_text for secret in (*prior.values(), "replacement-live"))
    manager = ApiCredentialManager(providers, environment={"IG_API_KEY": "synthetic-env"})
    assert "ig" not in {definition.provider_id for definition in manager.definitions}
    for provider_id in ("tavily", "openai"):
        assert manager.get_api_key(provider_id) == SecretValue(
            f"synthetic-{provider_id}-standalone"
        )


def test_legacy_scoped_credentials_are_read_and_unscoped_ones_never_fall_back(profiles) -> None:
    backend, store, config, path, controller = profiles
    service = "trading-ig-assistant"
    config.ig_username = "legacy-name"
    config.connection_profiles[DEMO].identifier = "legacy-name"
    config.connection_profiles[LIVE].identifier = "legacy-name"
    for suffix in ("password", "api_key"):
        backend.set_password(service, f"legacy-name:{suffix}", f"ambiguous-{suffix}")
        backend.set_password(service, f"demo:{suffix}", f"demo-{suffix}")
    assert controller.reveal(DEMO, "api_key") == SecretValue("demo-api_key")
    assert not controller.state(LIVE).configured
    assert controller.save(DEMO, "legacy-name", "", "new-demo-key")
    assert controller.delete(DEMO)
    assert store.load_profile("demo", "legacy-name") is None
    assert backend.get_password(service, "legacy-name:api_key") == "ambiguous-api_key"
    assert load_config(path).connection_profiles[DEMO].identifier == ""


class _FakeAdapter:
    def __init__(self, fail_on_read=False) -> None:
        self.fail_on_read = fail_on_read
        self.credentials = None
        self.calls = []

    def login(self, credentials):
        self.calls.append("login")
        self.credentials = credentials
        return IGSession("fake-cst", "fake-token")

    def get_accounts(self):
        self.calls.append("get_accounts")
        if self.fail_on_read:
            raise RuntimeError("private-payload")
        return []

    def logout(self):
        self.calls.append("logout")


def test_probe_and_runtime_use_the_exact_saved_key_for_each_environment(profiles) -> None:
    backend, store, config, path, _controller = profiles
    KeyringApiKeyStore(keyring_backend=backend).set("ig", SecretValue("old-global-key"))
    reads = []
    probes = []

    def probe(environment, credentials):
        probes.append((environment, credentials, get_ident()))

    def factory(environment):
        adapter = _FakeAdapter()
        reads.append((environment, adapter))
        return adapter

    controller = IGProfilesController(store, config, path, probe=probe)
    runtime = ReadOnlyConnectionController(
        runtime=TradingRuntime(ig_adapter_factory=factory),
        config=config,
        config_path=path,
        credential_store=store,
        profile_test_busy=lambda: controller.busy,
    )
    assert not probes
    for environment, connect in ((DEMO, runtime.connect_demo), (LIVE, runtime.connect_live)):
        assert controller.save(environment, "same-user", "test-password", f"{environment}-key")
        expected = controller.reveal(environment, "api_key")
        controller.test_connection(environment)
        assert controller.state(environment).last_test_status == "testing"
        _wait_for_idle(controller)
        observed_environment, probed_credentials, worker_tid = probes[-1]
        assert (observed_environment, probed_credentials.api_key) == (environment, expected)
        assert worker_tid != get_ident()
        connect()
        _wait_for_idle(runtime)
        assert reads[-1][0] == environment
        assert reads[-1][1].credentials.api_key == expected
        assert runtime.active_connection is not None
        runtime.disconnect()
        status = load_config(path).connection_profiles[environment]
        assert status.last_test_status == "success"
        assert datetime.fromisoformat(status.last_success_at_utc).utcoffset().total_seconds() == 0


def test_failed_probe_preserves_last_success_and_does_not_expose_exception(profiles) -> None:
    _, store, config, path, _controller = profiles
    calls = []

    def probe(_environment, _credentials):
        calls.append(True)
        if len(calls) > 1:
            raise RuntimeError("synthetic-secret-provider-error")

    controller = IGProfilesController(store, config, path, probe=probe)
    assert controller.save(DEMO, "fixture", "fixture-password", "fixture-key")
    controller.test_connection(DEMO)
    _wait_for_idle(controller)
    success = controller.state(DEMO).last_success_at_utc
    controller.test_connection(DEMO)
    _wait_for_idle(controller)
    assert controller.state(DEMO).last_test_status == "failed"
    assert controller.state(DEMO).last_success_at_utc == success
    assert "synthetic-secret-provider-error" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("fail_on_read", [False, True])
def test_probe_uses_read_only_rest_and_logs_out_after_account_read(fail_on_read) -> None:
    adapter = _FakeAdapter(fail_on_read)

    def factory(**kwargs):
        assert kwargs == {"environment": LIVE, "read_only": True}
        return adapter

    credentials = IGCredentials("test-user", "test-password", "test-key")
    if fail_on_read:
        with pytest.raises(RuntimeError, match="private-payload"):
            probe_ig_profile(LIVE, credentials, adapter_factory=factory)
    else:
        probe_ig_profile(LIVE, credentials, adapter_factory=factory)
    assert adapter.calls == ["login", "get_accounts", "logout"]


def test_login_redacts_echoed_credentials_from_the_rest_error(caplog) -> None:
    from trading_ig_assistant.adapters.ig_rest import HttpResponse

    class HttpClient:
        def request(self, *args, **kwargs):
            return HttpResponse(
                status_code=400,
                headers={},
                body={"message": "test-key:test-password:test-user"},
            )

    adapter = IGRestAdapter(http_client=HttpClient())
    with caplog.at_level("DEBUG"), pytest.raises(IGAPIError) as error:
        adapter.login(IGCredentials("test-user", "test-password", "test-key"))
    for value in ("test-key", "test-password", "test-user"):
        assert value not in str(error.value)
        assert value not in caplog.text


def test_settings_mask_after_timeout_switch_and_window_deactivation(profiles, application) -> None:
    backend, _, config, path, controller = profiles
    provider_store = KeyringApiKeyStore(keyring_backend=backend)
    provider_store.set("openai", SecretValue("sample-openai"))
    provider_store.set("tavily", SecretValue("sample-tavily"))
    manager = ApiCredentialManager(provider_store, environment={})
    providers = ApiCredentialsController(manager, config, path)
    assert controller.save(DEMO, "fixture", "fixture-password", "fixture-key")
    assert controller.save(LIVE, "fixture", "live-password", "live-key")
    language = LanguageManager()
    page = SettingsPage(language, config, providers, controller)
    page.show()
    application.processEvents()
    demo, live = page._ig_forms[DEMO], page._ig_forms[LIVE]
    openai = page._provider_rows["openai"].secret
    tavily = page._provider_rows["tavily"].secret
    try:
        demo.api_key.button.click()
        assert demo.api_key.edit.text() == "fixture-key"
        assert demo.api_key.is_revealed()
        assert demo.api_key.draft == ""
        demo.password.button.click()
        assert not demo.api_key.edit.text()
        assert demo.password.is_revealed()
        demo.password.button.click()
        assert not demo.password.edit.text()
        demo.api_key.button.click()
        page.ig_profiles.setCurrentIndex(1)
        assert not demo.api_key.edit.text()
        live.api_key.button.click()
        openai.button.click()
        assert not live.api_key.edit.text()
        assert openai.is_revealed()
        tavily.button.click()
        assert not openai.edit.text()
        assert tavily.is_revealed()
        application.sendEvent(page, QtCore.QEvent(QtCore.QEvent.WindowDeactivate))
        assert not tavily.edit.text()
        live.api_key.button.click()
        page.tabs.setCurrentIndex(1)
        assert not live.api_key.edit.text()
        page.tabs.setCurrentIndex(0)
        live.api_key.button.click()
        assert page._secret_timer.interval() == 8000
        assert live.api_key.is_revealed()
        QtTest.QTest.qWait(8200)
        assert not live.api_key.edit.text()
        live.password.button.click()
        assert live.password.is_revealed()
        page.close()
        assert not live.password.edit.text()
    finally:
        page.close()
        language.close()


def test_delete_button_requires_confirmation(profiles, application, monkeypatch) -> None:
    _, _, config, path, controller = profiles
    assert controller.save(DEMO, "fixture", "fixture-password", "fixture-key")
    language = LanguageManager()
    page = SettingsPage(language, config, ig_profiles_controller=controller)
    page.show()
    application.processEvents()
    form = page._ig_forms[DEMO]
    try:
        monkeypatch.setattr(
            QtWidgets.QMessageBox, "question", lambda *args: QtWidgets.QMessageBox.No
        )
        form.delete_button.click()
        assert controller.state(DEMO).configured
        monkeypatch.setattr(
            QtWidgets.QMessageBox, "question", lambda *args: QtWidgets.QMessageBox.Yes
        )
        form.delete_button.click()
        assert not controller.state(DEMO).configured
    finally:
        page.close()
        language.close()
