"""GUI V2 settings, including secure API and data-provider management."""

from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.app.config import AppConfig, IGEnvironment, ScannerExecutionCostConfig
from trading_ig_assistant.app.qt_api_credentials_controller import ApiCredentialsController
from trading_ig_assistant.app.qt_ig_profiles_controller import IGProfilesController
from trading_ig_assistant.domain.api_credentials import (
    ApiCredentialSource,
    ApiProviderState,
    ApiProviderStatus,
)
from trading_ig_assistant.domain.trading_preferences import TradingPreferences
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.automation_settings_panel import AutomationSettingsPanel
from trading_ig_assistant.ui.pages.ig_profile_form import IGProfileForm, SecretField
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY


class _ScannerExecutionCostsPanel(QtWidgets.QWidget):
    _FEE_TYPES = ("cash_or_dfb", "barrier", "option", "unknown")

    def __init__(
        self,
        language: LanguageManager,
        config: ScannerExecutionCostConfig,
        save: Callable[[ScannerExecutionCostConfig], None],
    ) -> None:
        super().__init__()
        self._language = language
        self._save = save
        self._status_key = ""
        layout = QtWidgets.QVBoxLayout(self)
        self._explanation = QtWidgets.QLabel()
        self._explanation.setWordWrap(True)
        layout.addWidget(self._explanation)
        form = QtWidgets.QFormLayout()
        self.fields: dict[str, QtWidgets.QLineEdit] = {}
        self._labels: dict[str, QtWidgets.QLabel] = {}
        for fee_type in self._FEE_TYPES:
            value = getattr(config, f"{fee_type}_fee_per_unit_per_side")
            edit = QtWidgets.QLineEdit(self._display_fee(value))
            edit.setClearButtonEnabled(True)
            edit.textChanged.connect(lambda _draft: self._set_status(""))
            label = QtWidgets.QLabel()
            label.setBuddy(edit)
            self.fields[fee_type] = edit
            self._labels[fee_type] = label
            form.addRow(label, edit)
        layout.addLayout(form)
        self.save = QtWidgets.QPushButton()
        self.save.clicked.connect(self._submit)
        layout.addWidget(self.save, alignment=QtCore.Qt.AlignLeft)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch(1)

    def retranslate(self) -> None:
        self._explanation.setText(self._text("explanation"))
        for fee_type, edit in self.fields.items():
            self._labels[fee_type].setText(self._text(fee_type))
            edit.setPlaceholderText(self._text("placeholder"))
        self.save.setText(self._text("save"))
        self._set_status(self._status_key)

    @QtCore.pyqtSlot()
    def _submit(self) -> None:
        fees: dict[str, Decimal | None] = {}
        for fee_type, edit in self.fields.items():
            text = edit.text().strip().replace(",", ".")
            if text and re.fullmatch(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+", text) is None:
                self._set_status("invalid")
                edit.setFocus()
                return
            fees[f"{fee_type}_fee_per_unit_per_side"] = Decimal(text) if text else None
        try:
            self._save(ScannerExecutionCostConfig(**fees, defaults_initialized=True))
        except (OSError, ValueError):
            self._set_status("save_failed")
            return
        for fee_type, edit in self.fields.items():
            edit.setText(self._display_fee(fees[f"{fee_type}_fee_per_unit_per_side"]))
        self._set_status("saved")

    def _display_fee(self, value: Decimal | None) -> str:
        if value is None:
            return ""
        whole, _, fractional = format(value, "f").partition(".")
        point = QtCore.QLocale(self._language.locale).decimalPoint()
        return f"{whole}{point}{fractional.rstrip('0').ljust(2, '0')}"

    def _set_status(self, key: str) -> None:
        self._status_key = key
        self.status.setText(self._text(key) if key else "")

    def _text(self, key: str) -> str:
        return self._language.text(f"settings.scanner_costs.{key}")


class _ProviderRow(QtWidgets.QGroupBox):
    def __init__(self, state: ApiProviderState, controller: ApiCredentialsController) -> None:
        super().__init__(state.definition.display_name)
        self.provider_id = state.definition.provider_id
        self._controller = controller
        self._state = state
        layout = QtWidgets.QGridLayout(self)
        self.enabled = QtWidgets.QCheckBox("Activé")
        self.enabled.toggled.connect(
            lambda checked: controller.set_enabled(self.provider_id, checked)
        )
        self.secret = SecretField()
        self.save_button = QtWidgets.QPushButton("Enregistrer / remplacer")
        self.save_button.clicked.connect(self._save)
        self.delete_button = QtWidgets.QPushButton("Supprimer")
        self.delete_button.clicked.connect(
            lambda: controller.delete_api_key(self.provider_id)
        )
        self.test_button = QtWidgets.QPushButton("Tester la connexion")
        self.test_button.clicked.connect(
            lambda: controller.test_connection(self.provider_id)
        )
        self.status = QtWidgets.QLabel()
        self.details = QtWidgets.QLabel()
        self.details.setWordWrap(True)
        layout.addWidget(self.enabled, 0, 0)
        layout.addWidget(self.secret, 0, 1, 1, 4)
        layout.addWidget(self.save_button, 1, 1)
        layout.addWidget(self.delete_button, 1, 2)
        layout.addWidget(self.test_button, 1, 3)
        layout.addWidget(self.status, 1, 4)
        layout.addWidget(self.details, 2, 0, 1, 5)
        layout.setColumnStretch(3, 1)
        self.apply_state(state)

    def apply_state(self, state: ApiProviderState) -> None:
        self._state = state
        blocked = self.enabled.blockSignals(True)
        self.enabled.setChecked(state.enabled)
        self.enabled.blockSignals(blocked)
        public = not state.definition.requires_api_key
        for widget in (
            self.secret,
            self.save_button,
            self.delete_button,
        ):
            widget.setVisible(not public)
        self.secret.edit.setPlaceholderText(
            "Clé enregistrée"
            if state.source is not ApiCredentialSource.NONE
            else "Clé API"
        )
        self.test_button.setEnabled(state.definition.connection_test_available)
        labels = {
            ApiProviderStatus.DISABLED: "Désactivé",
            ApiProviderStatus.CONNECTED: "Connecté",
            ApiProviderStatus.NOT_CONFIGURED: "Non configuré",
            ApiProviderStatus.ERROR: "Erreur",
            ApiProviderStatus.QUOTA_EXHAUSTED: "Quota atteint",
            ApiProviderStatus.PUBLIC: "Accès public",
            ApiProviderStatus.TESTING: "Test en cours",
        }
        status_text = labels[state.status]
        if (
            self.provider_id == "gdelt"
            and state.status is ApiProviderStatus.QUOTA_EXHAUSTED
        ):
            status_text = "Limité temporairement"
        self.status.setText(status_text)
        source = {
            ApiCredentialSource.KEYRING: "Coffre système",
            ApiCredentialSource.ENVIRONMENT: "Variable d’environnement (repli)",
            ApiCredentialSource.PUBLIC: "Sans clé",
            ApiCredentialSource.NONE: "Aucune clé",
        }[state.source]
        details = [f"Source : {source}"]
        if state.last_success_at_utc is not None:
            date = state.last_success_at_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            details.append(f"Dernier test réussi : {date}")
        if state.quota_used is not None:
            details.append(f"Consommation du test : {state.quota_used}")
        if state.quota_remaining is not None:
            details.append(f"Quota restant : {state.quota_remaining}")
        if state.definition.test_may_consume_quota:
            details.append("Le test explicite peut consommer du quota ; aucun test automatique.")
        if self.provider_id == "gdelt" and state.reason_code == "GDELT_RATE_LIMITED":
            details.append("Service public saturé (HTTP 429) ; réessayer plus tard.")
        self.details.setText(" · ".join(details))

    def set_test_busy(self, busy: bool) -> None:
        self.test_button.setEnabled(
            not busy and self._state.definition.connection_test_available
        )
        if busy:
            self.status.setText("Test en cours…")

    def _save(self) -> None:
        value = self.secret.draft.strip()
        if value:
            self._controller.set_api_key(self.provider_id, value)
            self.secret.clear()


class SettingsPage(QtWidgets.QWidget):
    locale_requested = QtCore.pyqtSignal(str)
    trading_preferences_changed = QtCore.pyqtSignal(object)

    def __init__(
        self,
        language: LanguageManager,
        config: AppConfig,
        api_credentials_controller: ApiCredentialsController | None = None,
        ig_profiles_controller: IGProfilesController | None = None,
        *,
        save_trading_preferences: Callable[[TradingPreferences], None] | None = None,
        save_scanner_execution_costs: Callable[[ScannerExecutionCostConfig], None] | None = None,
    ) -> None:
        super().__init__()
        self._language = language
        self._config = config
        self._api_controller = api_credentials_controller
        self._ig_controller = ig_profiles_controller
        self._save_trading_preferences = save_trading_preferences
        self.automation: AutomationSettingsPanel | None = None
        self.scanner_costs: _ScannerExecutionCostsPanel | None = None
        self._provider_rows: dict[str, _ProviderRow] = {}
        self._ig_forms: dict[IGEnvironment, IGProfileForm] = {}
        self._visible_secret: SecretField | None = None
        self._secret_timer = QtCore.QTimer(self)
        self._secret_timer.setSingleShot(True)
        self._secret_timer.setTimerType(QtCore.Qt.PreciseTimer)
        self._secret_timer.setInterval(8_000)
        self._secret_timer.timeout.connect(self._mask_secret)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        self.title = QtWidgets.QLabel()
        font = self.title.font()
        font.setPointSize(16)
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.currentChanged.connect(self._mask_secret)
        self._summaries: list[QtWidgets.QLabel] = []
        self._summary_by_tab: dict[str, QtWidgets.QLabel] = {}
        self._tab_keys = PAGE_SPEC_BY_KEY["settings"].tab_keys
        if self._save_trading_preferences is not None:
            self._tab_keys = ("tab.automation", "tab.connections", "tab.interface")
        if save_scanner_execution_costs is not None:
            self._tab_keys = (*self._tab_keys, "tab.scanner_costs")
        for key in self._tab_keys:
            if key == "tab.automation":
                self.automation = AutomationSettingsPanel(language, config.trading_preferences)
                self.automation.save_requested.connect(self._save_automation)
                panel = self.automation
            elif key == "tab.scanner_costs" and save_scanner_execution_costs is not None:
                self.scanner_costs = _ScannerExecutionCostsPanel(
                    language, config.scanner_execution_costs, save_scanner_execution_costs,
                )
                panel = self.scanner_costs
            elif key == "tab.connections" and (
                api_credentials_controller is not None or ig_profiles_controller is not None
            ):
                panel = self._build_provider_panel()
            elif key == "tab.interface":
                panel = self._build_interface_panel()
            else:
                panel = QtWidgets.QWidget()
                panel_layout = QtWidgets.QVBoxLayout(panel)
                summary = QtWidgets.QLabel()
                summary.setWordWrap(True)
                summary.setAlignment(QtCore.Qt.AlignTop)
                self._summaries.append(summary)
                self._summary_by_tab[key] = summary
                panel_layout.addWidget(summary)
                panel_layout.addStretch(1)
            self.tabs.addTab(panel, "")
        layout.addWidget(self.tabs, stretch=1)
        if api_credentials_controller is not None:
            api_credentials_controller.states_changed.connect(self._set_provider_states)
            api_credentials_controller.test_busy_changed.connect(self._set_test_busy)
            api_credentials_controller.secret_revealed.connect(self._reveal_secret)
            api_credentials_controller.error.connect(self._show_provider_error)
            api_credentials_controller.publish_states()
        application = QtWidgets.QApplication.instance()
        application.installEventFilter(self)
        self.retranslate_ui()

    def set_trading_account(
        self, environment: IGEnvironment | str | None, account_id: str | None,
        currency: str | None = None,
    ) -> None:
        if self.automation is not None:
            self.automation.set_account(environment, account_id, currency)

    def sync_trading_preferences(self) -> None:
        if self.automation is not None:
            self.automation.sync_preferences(self._config.trading_preferences)

    @QtCore.pyqtSlot(object)
    def _save_automation(self, preferences: TradingPreferences) -> None:
        if self.automation is None or self._save_trading_preferences is None:
            return
        try:
            self._save_trading_preferences(preferences)
        except (OSError, ValueError):
            self.automation.set_save_result(None)
            return
        self._config.trading_preferences = preferences
        self.automation.set_save_result(preferences)
        self.trading_preferences_changed.emit(preferences)

    def _build_provider_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        self._provider_notice = QtWidgets.QLabel()
        self._provider_notice.setWordWrap(True)
        layout.addWidget(self._provider_notice)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        self.provider_container = QtWidgets.QWidget()
        self.provider_layout = QtWidgets.QVBoxLayout(self.provider_container)
        if self._ig_controller is not None:
            self.ig_profiles = QtWidgets.QTabWidget()
            self.ig_profiles.currentChanged.connect(self._mask_secret)
            for environment in IGEnvironment:
                form = IGProfileForm(environment, self._ig_controller, self._language)
                self._ig_forms[environment] = form
                self.ig_profiles.addTab(form, f"IG {environment.value.upper()}")
                for name, field in (("password", form.password), ("api_key", form.api_key)):
                    field.reveal_requested.connect(
                        lambda env=environment, key=name, editor=field:
                            self._show_ig_secret(env, key, editor)
                    )
                    field.hide_requested.connect(self._mask_secret)
            self.provider_layout.addWidget(self.ig_profiles)
        self.provider_layout.addStretch(1)
        scroll.setWidget(self.provider_container)
        layout.addWidget(scroll, 1)
        return panel

    def _build_interface_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(panel)
        self.locale_combo = QtWidgets.QComboBox()
        self.locale_combo.addItem("Français", "fr_FR")
        self.locale_combo.addItem("English", "en_US")
        locale_index = self.locale_combo.findData(self._language.locale)
        self.locale_combo.setCurrentIndex(max(0, locale_index))
        self.locale_combo.currentIndexChanged.connect(self._emit_locale)
        self.locale_label = QtWidgets.QLabel()
        self.theme_value = QtWidgets.QLabel("Dark")
        self.theme_label = QtWidgets.QLabel()
        form.addRow(self.locale_label, self.locale_combo)
        form.addRow(self.theme_label, self.theme_value)
        return panel

    def retranslate_ui(self) -> None:
        self.title.setText(self._language.text("nav.settings"))
        for index, key in enumerate(self._tab_keys):
            self.tabs.setTabText(index, self._language.text(key))
        if self.automation is not None:
            self.automation.retranslate()
        if self.scanner_costs is not None:
            self.scanner_costs.retranslate()
        self.locale_label.setText(self._language.text("settings.language"))
        self.theme_label.setText(self._language.text("settings.theme"))
        if hasattr(self, "_provider_notice"):
            self._provider_notice.setText(self._language.text("ig_profiles.provider_notice"))
        for form in self._ig_forms.values():
            form.retranslate()
        mapping = {
            "tab.connections": "settings.connections_summary",
            "tab.markets": "settings.markets_summary",
            "tab.strategies": "settings.strategies_summary",
            "tab.risk": "settings.risk_summary",
            "tab.ai": "settings.ai_summary",
            "tab.notifications": "settings.notifications_summary",
            "tab.advanced": "settings.advanced_summary",
        }
        values = {
            "environment": self._config.environment.value.upper(),
            "bindings": len(self._config.product_market_bindings),
            "candidate": self._config.scanner_scoring.candidate_threshold,
            "watch": self._config.scanner_scoring.watch_threshold,
        }
        for tab_key, label in self._summary_by_tab.items():
            label.setText(self._language.text(mapping[tab_key]).format(**values))

    @QtCore.pyqtSlot(object)
    def _set_provider_states(self, value: object) -> None:
        if self._api_controller is None:
            return
        for state in value:
            if not isinstance(state, ApiProviderState):
                continue
            row = self._provider_rows.get(state.definition.provider_id)
            if row is None:
                row = _ProviderRow(state, self._api_controller)
                self._provider_rows[state.definition.provider_id] = row
                self.provider_layout.insertWidget(self.provider_layout.count() - 1, row)
                row.secret.reveal_requested.connect(
                    lambda provider_id=row.provider_id: self._show_provider_secret(provider_id)
                )
                row.secret.hide_requested.connect(self._mask_secret)
            else:
                row.apply_state(state)

    @QtCore.pyqtSlot(str, bool)
    def _set_test_busy(self, provider_id: str, busy: bool) -> None:
        if row := self._provider_rows.get(provider_id):
            row.set_test_busy(busy)

    @QtCore.pyqtSlot(str, object)
    def _reveal_secret(self, provider_id: str, value: object) -> None:
        row = self._provider_rows.get(provider_id)
        if row is not None and isinstance(value, SecretValue):
            self._show_secret(row.secret, value.reveal())

    def _show_ig_secret(
        self, environment: IGEnvironment, name: str, field: SecretField
    ) -> None:
        self._mask_secret()
        if self._ig_controller is None or not field.isVisible():
            return
        secret = self._ig_controller.reveal(environment, name) if not field.draft else None
        self._show_secret(field, secret.reveal() if secret is not None else None)

    def _show_provider_secret(self, provider_id: str) -> None:
        self._mask_secret()
        field = self._provider_rows[provider_id].secret
        if field.draft:
            self._show_secret(field)
        elif field.isVisible() and self._api_controller is not None:
            self._api_controller.reveal_api_key(provider_id)

    def _show_secret(self, field: SecretField, value: str | None = None) -> None:
        self._mask_secret()
        if field.isVisible() and field.reveal(value):
            self._visible_secret = field
            self._secret_timer.start()

    def _mask_secret(self) -> None:
        self._secret_timer.stop()
        if self._visible_secret is not None:
            self._visible_secret.mask()
            self._visible_secret = None

    def hideEvent(self, event) -> None:
        self._mask_secret()
        super().hideEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.window() and event.type() in (
            QtCore.QEvent.WindowDeactivate,
            QtCore.QEvent.Close,
        ):
            self._mask_secret()
        return super().eventFilter(watched, event)

    @QtCore.pyqtSlot(str, str)
    def _show_provider_error(self, provider_id: str, reason_code: str) -> None:
        row = self._provider_rows.get(provider_id)
        if row is not None:
            row.status.setText(f"Erreur : {reason_code}")

    @QtCore.pyqtSlot(int)
    def _emit_locale(self, index: int) -> None:
        locale = self.locale_combo.itemData(index)
        if locale:
            self.locale_requested.emit(str(locale))
