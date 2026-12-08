"""Application boundary for editing and testing isolated IG profiles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from PyQt5 import QtCore

from trading_ig_assistant.adapters.credentials import (
    IGCredentials,
    KeyringCredentialStore,
    SecretValue,
)
from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.app.config import (
    AppConfig,
    IGConnectionProfileConfig,
    IGEnvironment,
    save_config,
)


@dataclass(frozen=True)
class IGProfileState:
    identifier: str
    configured: bool
    last_test_status: str | None
    last_success_at_utc: str | None


def probe_ig_profile(
    environment: IGEnvironment,
    credentials: IGCredentials,
    *,
    adapter_factory: Callable[..., IGRestAdapter] = IGRestAdapter,
) -> None:
    """Verify authentication and account read access using an isolated session."""
    adapter = adapter_factory(environment=environment, read_only=True)
    adapter.login(credentials)
    try:
        adapter.get_accounts()
    finally:
        adapter.logout()


class _ProfileProbeWorker(QtCore.QObject):
    completed = QtCore.pyqtSignal(bool)

    def __init__(self, probe, environment: IGEnvironment, credentials: IGCredentials) -> None:
        super().__init__()
        self._probe = probe
        self._environment = environment
        self._credentials = credentials

    @QtCore.pyqtSlot()
    def run(self) -> None:
        try:
            self._probe(self._environment, self._credentials)
        except Exception:
            self.completed.emit(False)
        else:
            self.completed.emit(True)


class IGProfilesController(QtCore.QObject):
    changed = QtCore.pyqtSignal(object)
    error = QtCore.pyqtSignal(object, str)
    busy_changed = QtCore.pyqtSignal(bool)

    def __init__(
        self,
        store: KeyringCredentialStore,
        config: AppConfig,
        config_path: Path,
        *,
        connection_in_use: Callable[[], bool] | None = None,
        probe: Callable[[IGEnvironment, IGCredentials], None] = probe_ig_profile,
    ) -> None:
        super().__init__()
        self._store = store
        self._config = config
        self._config_path = config_path
        self._connection_in_use = connection_in_use or (lambda: False)
        self._probe = probe
        self._thread: QtCore.QThread | None = None
        self._worker: _ProfileProbeWorker | None = None
        self._testing: IGEnvironment | None = None

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def _load(self, environment: IGEnvironment) -> IGCredentials | None:
        profile = self._config.connection_profiles[environment]
        try:
            return self._store.load_profile(environment.value, profile.identifier)
        except RuntimeError:
            self.error.emit(environment, "ig_profiles.store_error")
            return None

    def state(self, environment: IGEnvironment) -> IGProfileState:
        profile = self._config.connection_profiles[environment]
        credentials = self._load(environment)
        return IGProfileState(
            identifier=credentials.username if credentials else profile.identifier,
            configured=credentials is not None,
            last_test_status=(
                "testing" if self._testing is environment else profile.last_test_status
            ),
            last_success_at_utc=profile.last_success_at_utc,
        )

    def reveal(self, environment: IGEnvironment, field: str) -> SecretValue | None:
        credentials = self._load(environment)
        if credentials is None:
            return None
        return credentials.password if field == "password" else credentials.api_key

    def save(
        self, environment: IGEnvironment, identifier: str, password: str, api_key: str
    ) -> bool:
        if self.busy or self._connection_in_use():
            self.error.emit(environment, "ig_profiles.disconnect_first")
            return False
        try:
            profile = self._config.connection_profiles[environment]
            old = self._store.load_profile(environment.value, profile.identifier)
            identifier = identifier.strip()
            api_key = api_key.strip()
            if old is not None and old.username == identifier and not (password or api_key):
                return True
            if old is not None and old.username == identifier:
                password = password or old.password
                api_key = api_key or old.api_key
            credentials = IGCredentials(identifier, password, api_key)
            self._store.save_profile(environment.value, credentials)
        except ValueError:
            self.error.emit(environment, "ig_profiles.required")
            return False
        except RuntimeError:
            self.error.emit(environment, "ig_profiles.store_error")
            return False
        self._config.connection_profiles[environment] = IGConnectionProfileConfig(
            environment,
            identifier=identifier,
            selected_account_id=(
                profile.selected_account_id if profile.identifier == identifier else None
            ),
        )
        self._persist(environment)
        return True

    def delete(self, environment: IGEnvironment) -> bool:
        if self.busy or self._connection_in_use():
            self.error.emit(environment, "ig_profiles.disconnect_first")
            return False
        try:
            self._store.delete_profile(environment.value)
        except RuntimeError:
            self.error.emit(environment, "ig_profiles.store_error")
            return False
        self._config.connection_profiles[environment] = IGConnectionProfileConfig(environment)
        self._persist(environment)
        return True

    def test_connection(self, environment: IGEnvironment) -> None:
        if self.busy or self._connection_in_use():
            self.error.emit(environment, "ig_profiles.disconnect_first")
            return
        try:
            profile = self._config.connection_profiles[environment]
            credentials = self._store.load_profile(environment.value, profile.identifier)
        except RuntimeError:
            self.error.emit(environment, "ig_profiles.store_error")
            return
        if credentials is None:
            self.error.emit(environment, "ig_profiles.required")
            return
        thread = QtCore.QThread(self)
        worker = _ProfileProbeWorker(self._probe, environment, credentials)
        worker.moveToThread(thread)
        self._testing, self._thread, self._worker = environment, thread, worker
        thread.started.connect(worker.run)
        worker.completed.connect(self._finish_result)
        worker.completed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._clear_worker)
        thread.finished.connect(thread.deleteLater)
        self.busy_changed.emit(True)
        self.changed.emit(environment)
        thread.start()

    @QtCore.pyqtSlot(bool)
    def _finish_result(self, success: bool) -> None:
        environment = self._testing
        if environment is None:
            return
        profile = self._config.connection_profiles[environment]
        self._config.connection_profiles[environment] = replace(
            profile,
            last_test_status="success" if success else "failed",
            last_success_at_utc=(
                datetime.now(UTC).isoformat() if success else profile.last_success_at_utc
            ),
        )
        self._persist(environment)

    @QtCore.pyqtSlot()
    def _clear_worker(self) -> None:
        environment = self._testing
        self._testing, self._thread, self._worker = None, None, None
        self.changed.emit(environment)
        self.busy_changed.emit(False)

    def _persist(self, environment: IGEnvironment) -> None:
        self.changed.emit(environment)
        try:
            save_config(self._config, self._config_path)
        except OSError:
            self.error.emit(environment, "ig_profiles.config_error")
