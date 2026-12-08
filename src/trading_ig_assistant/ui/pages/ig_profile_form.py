"""IG settings form and masked editor shared with API provider settings."""

from __future__ import annotations

from datetime import datetime

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.qt_ig_profiles_controller import IGProfilesController
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager


class SecretField(QtWidgets.QWidget):
    reveal_requested = QtCore.pyqtSignal()
    hide_requested = QtCore.pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = QtWidgets.QLineEdit()
        self.edit.setEchoMode(QtWidgets.QLineEdit.Password)
        self.button = QtWidgets.QPushButton()
        self.button.clicked.connect(self._toggle)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.button)
        self._stored_value_visible = False
        self._show_text = "Afficher"
        self._hide_text = "Masquer"
        self.button.setText(self._show_text)

    @property
    def draft(self) -> str:
        return "" if self._stored_value_visible else self.edit.text()

    def set_labels(self, show: str, hide: str) -> None:
        self._show_text, self._hide_text = show, hide
        self.button.setText(hide if self.is_revealed() else show)

    def is_revealed(self) -> bool:
        return self.edit.echoMode() == QtWidgets.QLineEdit.Normal

    def reveal(self, stored_value: str | None) -> bool:
        if not self.draft:
            if not stored_value:
                return False
            self._stored_value_visible = True
            self.edit.setReadOnly(True)
            self.edit.setText(stored_value)
        self.edit.setEchoMode(QtWidgets.QLineEdit.Normal)
        self.button.setText(self._hide_text)
        return True

    def mask(self) -> None:
        self.edit.setEchoMode(QtWidgets.QLineEdit.Password)
        if self._stored_value_visible:
            self.edit.setText("")
            self.edit.setReadOnly(False)
            self._stored_value_visible = False
        self.button.setText(self._show_text)

    def clear(self) -> None:
        self.mask()
        self.edit.setText("")

    def _toggle(self) -> None:
        if self.is_revealed():
            self.hide_requested.emit()
        else:
            self.reveal_requested.emit()


class IGProfileForm(QtWidgets.QWidget):
    def __init__(
        self,
        environment: IGEnvironment,
        controller: IGProfilesController,
        language: LanguageManager,
    ) -> None:
        super().__init__()
        self.environment = environment
        self._controller = controller
        self._language = language
        self.identifier = QtWidgets.QLineEdit()
        self.password = SecretField()
        self.api_key = SecretField()
        self._identifier_label = QtWidgets.QLabel()
        self._password_label = QtWidgets.QLabel()
        self._api_key_label = QtWidgets.QLabel()
        for label, field in (
            (self._identifier_label, self.identifier),
            (self._password_label, self.password.edit),
            (self._api_key_label, self.api_key.edit),
        ):
            label.setBuddy(field)
        self.save_button = QtWidgets.QPushButton()
        self.delete_button = QtWidgets.QPushButton()
        self.test_button = QtWidgets.QPushButton()
        self.configuration_status = QtWidgets.QLabel()
        self.test_status = QtWidgets.QLabel()
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)

        layout = QtWidgets.QGridLayout(self)
        layout.addWidget(self._identifier_label, 0, 0)
        layout.addWidget(self.identifier, 0, 1, 1, 3)
        layout.addWidget(self._password_label, 1, 0)
        layout.addWidget(self.password, 1, 1, 1, 3)
        layout.addWidget(self._api_key_label, 2, 0)
        layout.addWidget(self.api_key, 2, 1, 1, 3)
        layout.addWidget(self.save_button, 3, 1)
        layout.addWidget(self.delete_button, 3, 2)
        layout.addWidget(self.test_button, 3, 3)
        layout.addWidget(self.configuration_status, 4, 0, 1, 4)
        layout.addWidget(self.test_status, 5, 0, 1, 4)
        layout.addWidget(self.error, 6, 0, 1, 4)
        layout.setColumnStretch(3, 1)

        self.save_button.clicked.connect(self._save)
        self.delete_button.clicked.connect(self._confirm_delete)
        self.test_button.clicked.connect(self._test)
        controller.changed.connect(self._refresh)
        controller.error.connect(self._show_error)
        controller.busy_changed.connect(lambda _busy: self._refresh(environment))
        self.identifier.setText(controller.state(environment).identifier)
        self.retranslate()

    def retranslate(self) -> None:
        text = self._language.text
        self._identifier_label.setText(text("ig_profiles.identifier"))
        self._password_label.setText(text("ig_profiles.password"))
        self._api_key_label.setText(text("ig_profiles.api_key"))
        for field in (self.password, self.api_key):
            field.set_labels(text("ig_profiles.show"), text("ig_profiles.hide"))
        self.save_button.setText(text("ig_profiles.save"))
        self.delete_button.setText(text("ig_profiles.delete"))
        self.test_button.setText(text("ig_profiles.test"))
        self._refresh(self.environment)

    def _refresh(self, environment: IGEnvironment) -> None:
        if environment is not self.environment:
            return
        state = self._controller.state(self.environment)
        text = self._language.text
        configured = "configured" if state.configured else "missing"
        self.configuration_status.setText(text(f"ig_profiles.{configured}"))
        placeholder = text("ig_profiles.saved") if state.configured else ""
        self.password.edit.setPlaceholderText(placeholder)
        self.api_key.edit.setPlaceholderText(placeholder)
        date = "—"
        if state.last_success_at_utc:
            try:
                date = datetime.fromisoformat(state.last_success_at_utc).astimezone().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            except ValueError:
                pass
        status = state.last_test_status
        if status not in {"testing", "success", "failed"}:
            status = "untested"
        self.test_status.setText(
            text("ig_profiles.test_status").format(
                status=text(f"ig_profiles.{status}"),
                date=date,
            )
        )
        ready = not self._controller.busy
        self.save_button.setEnabled(ready)
        self.delete_button.setEnabled(ready and state.configured)
        self.test_button.setEnabled(ready and state.configured)

    def _save(self) -> None:
        self.error.clear()
        if self._controller.save(
            self.environment, self.identifier.text(), self.password.draft, self.api_key.draft
        ):
            self._clear_credentials()

    def _test(self) -> None:
        self.error.clear()
        if self.password.draft or self.api_key.draft or self.identifier.text().strip() != (
            self._controller.state(self.environment).identifier
        ):
            self._show_error(self.environment, "ig_profiles.save_before_test")
            return
        self._controller.test_connection(self.environment)

    def _confirm_delete(self) -> None:
        text = self._language.text
        self.error.clear()
        confirmed = QtWidgets.QMessageBox.question(
            self,
            text("ig_profiles.delete"),
            text("ig_profiles.confirm_delete").format(profile=self.environment.value.upper()),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if confirmed == QtWidgets.QMessageBox.Yes and self._controller.delete(self.environment):
            self._clear_credentials()

    def _clear_credentials(self) -> None:
        self.password.clear()
        self.api_key.clear()
        self.identifier.setText(self._controller.state(self.environment).identifier)

    def _show_error(self, environment: IGEnvironment, message: str) -> None:
        if environment is self.environment:
            self.error.setText(self._language.text(message))
