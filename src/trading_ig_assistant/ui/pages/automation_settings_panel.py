"""Account-scoped authorization and data preferences for the trading workspace."""

from __future__ import annotations

from dataclasses import replace

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.analysis import TECHNICAL_STRATEGY_IDS
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    ExposureLimitKind,
    TradingMode,
    TradingPreferences,
    parse_exposure_amount,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager


class AutomationSettingsPanel(QtWidgets.QWidget):
    save_requested = QtCore.pyqtSignal(object)

    def __init__(self, language: LanguageManager, preferences: TradingPreferences) -> None:
        super().__init__()
        self._language = language
        self._preferences = preferences
        self._scope: tuple[IGEnvironment, str, str | None] | None = None

        self._account_group = QtWidgets.QGroupBox()
        account_form = QtWidgets.QFormLayout(self._account_group)
        account_form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldsStayAtSizeHint)
        self._account = QtWidgets.QLabel()
        self._account.setTextFormat(QtCore.Qt.PlainText)
        self._account.setWordWrap(True)
        account_form.addRow(self._account)

        self.mode = QtWidgets.QComboBox()
        self.mode.setObjectName("tradingAutomationMode")
        for mode in TradingMode:
            self.mode.addItem("", mode.value)
        self._mode_label = QtWidgets.QLabel()
        account_form.addRow(self._mode_label, self.mode)

        self.limit_kind = QtWidgets.QComboBox()
        self.limit_kind.setObjectName("tradingExposureLimitKind")
        for limit in ExposureLimitKind:
            self.limit_kind.addItem("", limit.value)
        self._limit_kind_label = QtWidgets.QLabel()
        account_form.addRow(self._limit_kind_label, self.limit_kind)

        self.max_positions = QtWidgets.QSpinBox()
        self.max_positions.setObjectName("tradingMaximumOpenPositions")
        self.max_positions.setRange(1, 2_147_483_647)
        self._positions_label = QtWidgets.QLabel()
        account_form.addRow(self._positions_label, self.max_positions)

        self.max_amount = QtWidgets.QLineEdit()
        self.max_amount.setObjectName("tradingMaximumNotionalAmount")
        self._amount_label = QtWidgets.QLabel()
        account_form.addRow(self._amount_label, self.max_amount)

        self._exposure_hint = QtWidgets.QLabel()
        self._exposure_hint.setWordWrap(True)
        account_form.addRow(self._exposure_hint)

        self._strategy_group = QtWidgets.QGroupBox()
        strategy_layout = QtWidgets.QHBoxLayout(self._strategy_group)
        self.strategies = {}
        for strategy in TECHNICAL_STRATEGY_IDS:
            checkbox = QtWidgets.QCheckBox()
            self.strategies[strategy.value] = checkbox
            strategy_layout.addWidget(checkbox)
        strategy_layout.addStretch(1)
        account_form.addRow(self._strategy_group)

        self._data_group = QtWidgets.QGroupBox()
        data_form = QtWidgets.QFormLayout(self._data_group)
        data_form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldsStayAtSizeHint)
        self._data_hint = QtWidgets.QLabel()
        self._data_hint.setWordWrap(True)
        data_form.addRow(self._data_hint)
        self.public_watch = QtWidgets.QCheckBox()
        self.tavily_enabled = QtWidgets.QCheckBox()
        self.x_enabled = QtWidgets.QCheckBox()
        self.market_plans_enabled = QtWidgets.QCheckBox()
        self.market_plans_automatic = QtWidgets.QCheckBox()
        self.market_plans_model = QtWidgets.QLineEdit()
        self.market_plans_model.setMaxLength(80)
        self._market_plans_model_label = QtWidgets.QLabel()
        data_form.addRow(self.public_watch)
        data_form.addRow(self.tavily_enabled)
        data_form.addRow(self.x_enabled)
        data_form.addRow(self.market_plans_enabled)
        data_form.addRow(self.market_plans_automatic)
        data_form.addRow(self._market_plans_model_label, self.market_plans_model)
        self.market_plans_enabled.toggled.connect(self.market_plans_automatic.setEnabled)
        self.ai_daily_limit = QtWidgets.QSpinBox()
        self.ai_daily_limit.setObjectName("tradingOpenAIDailyLimit")
        self.ai_daily_limit.setRange(0, 2_147_483_647)
        self._ai_limit_label = QtWidgets.QLabel()
        data_form.addRow(self._ai_limit_label, self.ai_daily_limit)

        self._notice = QtWidgets.QLabel()
        self._notice.setWordWrap(True)
        self._status_key = ""
        self.save = QtWidgets.QPushButton()
        self.save.setObjectName("saveTradingAutomationPreferences")
        self.save.clicked.connect(self._submit)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self._account_group)
        layout.addWidget(self._data_group)
        layout.addWidget(self._notice)
        layout.addWidget(self.save, alignment=QtCore.Qt.AlignLeft)
        layout.addStretch(1)

        self.mode.currentIndexChanged.connect(self._refresh_account_controls)
        self.limit_kind.currentIndexChanged.connect(self._refresh_account_controls)
        self._load_preferences()
        self.retranslate()

    def set_account(
        self, environment: IGEnvironment | str | None, account_id: str | None, currency: str | None
    ) -> None:
        normalized_environment = str(environment or "").lower()
        scope = (
            (IGEnvironment(normalized_environment), account_id, currency)
            if normalized_environment in ("demo", "live") and account_id and account_id.strip()
            else None
        )
        if self._scope != scope:
            same_account = scope is not None and self._scope is not None and (
                scope[:2] == self._scope[:2]
            )
            self._scope = scope
            if same_account:
                self._refresh_account_controls()
            else:
                self._set_status("")
                self._load_preferences()

    def set_save_result(self, preferences: TradingPreferences | None) -> None:
        if preferences is None:
            self._set_status("save_failed")
        else:
            self._preferences = preferences
            self._load_preferences()
            self._set_status("saved")

    def sync_preferences(self, preferences: TradingPreferences) -> None:
        if preferences != self._preferences:
            self._preferences = preferences
            self._load_preferences()

    def retranslate(self) -> None:
        self._account_group.setTitle(self._text("account"))
        self._mode_label.setText(self._text("mode"))
        self._limit_kind_label.setText(self._text("limit"))
        self._positions_label.setText(self._text("positions"))
        self._amount_label.setText(self._text("amount"))
        self._exposure_hint.setText(self._text("exposure_hint"))
        self._strategy_group.setTitle(self._text("strategies"))
        for index, mode in enumerate(TradingMode):
            self.mode.setItemText(index, self._text(f"mode.{mode.value}"))
        for index, limit in enumerate(ExposureLimitKind):
            self.limit_kind.setItemText(index, self._text(f"limit.{limit.value}"))
        for strategy, checkbox in self.strategies.items():
            checkbox.setText(self._language.text(f"lab.strategy.{strategy}"))
        self._data_group.setTitle(self._text("data"))
        self._data_hint.setText(self._text("data_hint"))
        self.public_watch.setText(self._text("public_watch"))
        self.tavily_enabled.setText(self._text("tavily"))
        self.x_enabled.setText(self._text("x"))
        self.market_plans_enabled.setText(self._text("market_plans_enabled"))
        self.market_plans_automatic.setText(self._text("market_plans_automatic"))
        self._market_plans_model_label.setText(self._text("market_plans_model"))
        self.ai_daily_limit.setSpecialValueText(self._text("disabled"))
        self.ai_daily_limit.setToolTip(self._text("ai_daily_scope"))
        self._ai_limit_label.setText(self._text("ai_daily_limit"))
        self._ai_limit_label.setToolTip(self._text("ai_daily_scope"))
        self.save.setText(self._text("save"))
        self._refresh_account_controls()
        self._set_status(self._status_key)

    def _load_preferences(self) -> None:
        account = (
            self._preferences.account(self._scope[0], self._scope[1])
            if self._scope is not None else AccountTradingPreferences()
        )
        self.mode.setCurrentIndex(self.mode.findData(account.mode.value))
        self.limit_kind.setCurrentIndex(self.limit_kind.findData(account.limit_kind.value))
        self.max_positions.setValue(account.max_positions)
        decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
        self.max_amount.setText(
            ""
            if account.max_amount is None
            else format(account.max_amount, ".2f").replace(".", decimal_point)
        )
        for strategy, checkbox in self.strategies.items():
            checkbox.setChecked(strategy in account.approved_strategies)
        self.public_watch.setChecked(self._preferences.public_watch)
        self.tavily_enabled.setChecked(self._preferences.tavily_enabled)
        self.x_enabled.setChecked(self._preferences.x_enabled)
        self.market_plans_enabled.setChecked(self._preferences.market_plans_enabled)
        self.market_plans_automatic.setEnabled(self._preferences.market_plans_enabled)
        self.market_plans_automatic.setChecked(self._preferences.market_plans_automatic)
        self.market_plans_model.setText(self._preferences.market_plans_model)
        self.ai_daily_limit.setValue(self._preferences.ai_daily_limit)
        self._refresh_account_controls()

    def _refresh_account_controls(self) -> None:
        connected = self._scope is not None
        if self._scope is None:
            self._account.setText(self._text("connect_account"))
        else:
            environment, account_id, currency = self._scope
            alias = f"…{account_id[-2:]}" if len(account_id) >= 4 else "…"
            self._account.setText(f"IG {environment.value.upper()} · {alias} · {currency or '—'}")
        self.mode.setEnabled(connected)
        self.limit_kind.setEnabled(connected)
        amount_limit = self.limit_kind.currentData() == ExposureLimitKind.AMOUNT.value
        self._positions_label.setVisible(not amount_limit)
        self.max_positions.setVisible(not amount_limit)
        self.max_positions.setEnabled(connected)
        self._amount_label.setVisible(amount_limit)
        self.max_amount.setVisible(amount_limit)
        self.max_amount.setEnabled(connected)
        self._strategy_group.setEnabled(connected)

    def _submit(self) -> None:
        try:
            preferences = replace(
                self._preferences,
                public_watch=self.public_watch.isChecked(),
                tavily_enabled=self.tavily_enabled.isChecked(),
                x_enabled=self.x_enabled.isChecked(),
                ai_daily_limit=self.ai_daily_limit.value(),
                market_plans_enabled=self.market_plans_enabled.isChecked(),
                market_plans_automatic=self.market_plans_automatic.isChecked(),
                market_plans_model=self.market_plans_model.text().strip(),
            )
        except ValueError:
            self._set_status("market_plans_invalid_model")
            return
        if self._scope is not None:
            environment, account_id, currency = self._scope
            mode = TradingMode(self.mode.currentData())
            limit_kind = ExposureLimitKind(self.limit_kind.currentData())
            strategies = tuple(
                strategy for strategy, checkbox in self.strategies.items() if checkbox.isChecked()
            )
            if mode is TradingMode.AUTOMATIC and not strategies:
                self._set_status("strategy_required")
                return
            current = preferences.account(environment, account_id)
            amount = current.max_amount
            if limit_kind is ExposureLimitKind.AMOUNT:
                if currency != "EUR" and mode is not TradingMode.READ_ONLY:
                    self._set_status("currency_required")
                    return
                try:
                    amount = parse_exposure_amount(self.max_amount.text())
                except ValueError:
                    if mode is TradingMode.READ_ONLY and current.mode is not TradingMode.READ_ONLY:
                        self.save_requested.emit(
                            preferences.with_account(
                                environment, account_id, replace(current, mode=mode)
                            )
                        )
                        return
                    self._set_status("invalid_amount")
                    return
            preferences = preferences.with_account(
                environment, account_id,
                AccountTradingPreferences(
                    mode, limit_kind, self.max_positions.value(), amount, strategies,
                ),
            )
        self.save_requested.emit(preferences)

    def _set_status(self, key: str) -> None:
        self._status_key = key
        self._notice.setText(self._text(key) if key else "")

    def _text(self, key: str) -> str:
        return self._language.text(f"settings.automation.{key}")
