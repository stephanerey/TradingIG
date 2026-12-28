"""Account-scoped authorization and data preferences for the trading workspace."""

from __future__ import annotations

from dataclasses import replace

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.analysis import TECHNICAL_STRATEGY_IDS
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.trading_preferences import (
    MARKET_PLANS_CYCLE_TIMEOUT_SECONDS,
    MARKET_PLANS_WEB_REQUEST_COST,
    AccountTradingPreferences,
    ExposureLimitKind,
    PlanCostEstimate,
    TradingMode,
    TradingPreferences,
    parse_exposure_amount,
    valid_plan_hours,
    valid_plan_timeouts,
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

        self._estimates_group = QtWidgets.QGroupBox()
        estimates_grid = QtWidgets.QGridLayout(self._estimates_group)
        estimates_grid.setVerticalSpacing(4)
        self._estimates_hint = QtWidgets.QLabel()
        self._estimates_hint.setWordWrap(True)
        estimates_grid.addWidget(self._estimates_hint, 0, 0, 1, 3)
        self._slippage_label = QtWidgets.QLabel()
        self._financing_label = QtWidgets.QLabel()
        estimates_grid.addWidget(self._slippage_label, 1, 1)
        estimates_grid.addWidget(self._financing_label, 1, 2)
        self._market_labels = {}
        self.estimates = {}
        for index, market in enumerate(CanonicalUnderlyingId, start=2):
            label = QtWidgets.QLabel()
            self._market_labels[market] = label
            estimates_grid.addWidget(label, index, 0)
            slippage, financing = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
            self.estimates[market] = slippage, financing
            for column, field in enumerate((slippage, financing), start=1):
                estimates_grid.addWidget(field, index, column)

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
        self.market_plans_automatic.setObjectName("marketPlansAutomatic")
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
        self.web_timeout = QtWidgets.QSpinBox()
        self.synthesis_timeout = QtWidgets.QSpinBox()
        self.web_timeout.setObjectName("marketPlansWebTimeout")
        self.synthesis_timeout.setObjectName("marketPlansSynthesisTimeout")
        self._web_label = QtWidgets.QLabel()
        self._synthesis_label = QtWidgets.QLabel()
        for label, field in (
            (self._web_label, self.web_timeout), (self._synthesis_label, self.synthesis_timeout),
        ):
            field.setRange(1, MARKET_PLANS_CYCLE_TIMEOUT_SECONDS - 1)
            field.setSuffix(" s")
            data_form.addRow(label, field)
        self.ai_daily_limit = QtWidgets.QSpinBox()
        self.ai_daily_limit.setObjectName("tradingOpenAIDailyLimit")
        self.ai_daily_limit.setRange(0, 2_147_483_647)
        self._ai_limit_label = QtWidgets.QLabel()
        data_form.addRow(self._ai_limit_label, self.ai_daily_limit)
        self.priority_hours = QtWidgets.QLineEdit()
        self.priority_hours.setObjectName("marketPlansPriorityHoursUtc")
        self.priority_hours.setMaxLength(120)
        self.priority_hours.setPlaceholderText("06, 10, 14, 18")
        self._priority_label = QtWidgets.QLabel()
        self._priority_help = QtWidgets.QLabel()
        self._priority_help.setWordWrap(True)
        data_form.addRow(self._priority_label, self.priority_hours)
        data_form.addRow(self._priority_help)
        self.sessions = {}
        data_form.addRow(QtWidgets.QLabel("Idées et entrées automatiques · Paris, lun–ven"))
        for market, name in zip(CanonicalUnderlyingId, (
            "US Tech 100", "France 40", "Allemagne 40", "Or Spot", "Pétrole US"
        ), strict=True):
            line = QtWidgets.QHBoxLayout()
            start, end = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
            for field in (start, end):
                field.setRange(8, 22)
                field.setSuffix(" h")
                line.addWidget(field)
            self.sessions[market.value] = start, end
            data_form.addRow(name, line)
        self.families = {k: QtWidgets.QCheckBox(text) for k,text in (
            ("breakout","Cassure confirmée"),("retest","Cassure et retour sur le seuil"),
            ("rebound","Rebond ou rejet"))}
        for field in self.families.values():
            data_form.addRow(field)

        self._active = QtWidgets.QLabel()
        self._active.setObjectName("marketPlansSavedMode")
        self._active.setWordWrap(True)
        self._notice = QtWidgets.QLabel()
        self._notice.setObjectName("automationSaveStatus")
        self._notice.setWordWrap(True)
        self._status_key = ""
        self.save = QtWidgets.QPushButton()
        self.save.setObjectName("saveTradingAutomationPreferences")
        self.save.clicked.connect(self._submit)

        options = QtWidgets.QWidget()
        columns = QtWidgets.QHBoxLayout(options)
        columns.setContentsMargins(0, 0, 0, 0)
        left = QtWidgets.QVBoxLayout()
        left.addWidget(self._account_group)
        left.addWidget(self._estimates_group)
        left.addStretch()
        columns.addLayout(left, 1)
        columns.addWidget(self._data_group, 1, QtCore.Qt.AlignTop)
        scroll = QtWidgets.QScrollArea()
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setSizeAdjustPolicy(QtWidgets.QAbstractScrollArea.AdjustToContents)
        scroll.setWidget(options)
        options.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addWidget(self._active)
        actions = QtWidgets.QHBoxLayout()
        actions.addWidget(self.save)
        actions.addWidget(self._notice, 1)
        layout.addLayout(actions)

        for start,end in self.sessions.values():
            start.valueChanged.connect(self._edited)
            end.valueChanged.connect(self._edited)
        self.mode.currentIndexChanged.connect(self._refresh_account_controls)
        self.limit_kind.currentIndexChanged.connect(self._refresh_account_controls)
        self._load_preferences()
        self.retranslate()
        for field in (
            self.public_watch, self.tavily_enabled, self.x_enabled, self.market_plans_enabled,
            self.market_plans_automatic, *self.strategies.values(), *self.families.values(),
        ):
            field.toggled.connect(self._edited)
        for field in (
            self.ai_daily_limit, self.web_timeout, self.synthesis_timeout, self.max_positions,
        ):
            field.valueChanged.connect(self._edited)
        for field in (self.max_amount, self.market_plans_model, self.priority_hours):
            field.textChanged.connect(self._edited)
        for fields in self.estimates.values():
            for field in fields:
                field.textChanged.connect(self._edited)
        for field in (self.mode, self.limit_kind):
            field.currentIndexChanged.connect(self._edited)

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
                # The AI draft belongs to this PC and survives IG disconnections.
                self._load_account()
                self._set_status("")

    def set_save_result(self, preferences: TradingPreferences | None) -> None:
        if preferences is None:
            self._set_status("save_failed")
        else:
            self._preferences = preferences
            self._load_preferences()
            self._set_status("saved")

    def sync_preferences(self, preferences: TradingPreferences) -> None:
        if preferences != self._preferences:
            data_changed = replace(preferences, accounts=self._preferences.accounts) != (
                self._preferences
            )
            self._preferences = preferences
            if data_changed:
                self._load_preferences()
            else:
                self._load_account()
            self._set_status("")

    def retranslate(self) -> None:
        self._account_group.setTitle(self._text("account"))
        self._mode_label.setText(self._text("mode"))
        self._limit_kind_label.setText(self._text("limit"))
        self._positions_label.setText(self._text("positions"))
        self._exposure_hint.setText(self._text("exposure_hint"))
        self._strategy_group.setTitle(self._text("strategies"))
        self._estimates_group.setTitle(self._text("estimates"))
        self._estimates_hint.setText(self._text("estimates_hint"))
        self._slippage_label.setText(self._text("slippage"))
        self._financing_label.setText(self._text("financing"))
        for market, label in self._market_labels.items():
            label.setText(self._language.text(f"lab.market.{market.value}"))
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
        self._web_label.setText(self._text("web_timeout"))
        self._synthesis_label.setText(self._text("synthesis_timeout"))
        self.ai_daily_limit.setSpecialValueText(self._text("disabled"))
        self.ai_daily_limit.setToolTip(self._text("ai_daily_scope"))
        self._ai_limit_label.setText(self._text("ai_daily_limit"))
        self._ai_limit_label.setToolTip(self._text("ai_daily_scope"))
        self._priority_label.setText(self._text("priority_hours"))
        self._priority_help.setText(self._text("priority_hint"))
        self.save.setText(self._text("save"))
        self._refresh_account_controls()
        self._set_status(self._status_key)

    def _load_account(self) -> None:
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
        self._saved_account_inputs = self._account_inputs()
        self._refresh_account_controls()

    def _load_preferences(self) -> None:
        self._load_account()
        for market, (start,end) in self.sessions.items():
            a,b = self._preferences.interval(market)
            start.setValue(a)
            end.setValue(b)
        for k,field in self.families.items():
            field.setChecked(k in self._preferences.idea_families)
        self.public_watch.setChecked(self._preferences.public_watch)
        self.tavily_enabled.setChecked(self._preferences.tavily_enabled)
        self.x_enabled.setChecked(self._preferences.x_enabled)
        self.market_plans_enabled.setChecked(self._preferences.market_plans_enabled)
        self.market_plans_automatic.setEnabled(self._preferences.market_plans_enabled)
        self.market_plans_automatic.setChecked(self._preferences.market_plans_automatic)
        self.market_plans_model.setText(self._preferences.market_plans_model)
        self.web_timeout.setValue(self._preferences.market_plans_web_timeout_seconds)
        self.synthesis_timeout.setValue(self._preferences.market_plans_synthesis_timeout_seconds)
        self.ai_daily_limit.setValue(self._preferences.ai_daily_limit)
        self.priority_hours.setText(", ".join(
            f"{hour:02d}" for hour in self._preferences.market_plans_priority_hours_utc
        ))
        decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
        saved = dict(self._preferences.plan_estimates)
        for market, (slippage, financing) in self.estimates.items():
            costs = saved.get(market)
            slippage.setText(
                format(costs.slippage_points_per_side, "f").replace(".", decimal_point)
                if costs else ""
            )
            financing.setText(
                format(costs.financing_per_unit, "f").replace(".", decimal_point) if costs else ""
            )
        self._saved_estimates_inputs = self._estimates_inputs()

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
        currency_label = self._scope[2] if self._scope else None
        self._amount_label.setText(self._text("amount").format(currency=currency_label or "—"))
        self._amount_label.setVisible(amount_limit)
        self.max_amount.setVisible(amount_limit)
        self.max_amount.setEnabled(connected)
        self._strategy_group.setEnabled(connected)

    def _account_inputs(self) -> tuple[object, ...]:
        return (
            self.mode.currentData(), self.limit_kind.currentData(), self.max_positions.value(),
            self.max_amount.text(), tuple(box.isChecked() for box in self.strategies.values()),
        )

    def _hours(self) -> tuple[int, ...] | None:
        text = self.priority_hours.text().strip()
        if not text:
            return ()
        parts = [part.strip() for part in text.split(",")]
        if not all(part.isdecimal() and len(part) <= 2 for part in parts):
            return None
        values = tuple(int(part) for part in parts)
        return values if valid_plan_hours(values) else None

    def _data_inputs(self) -> dict[str, object]:
        return dict(
            public_watch=self.public_watch.isChecked(),
            tavily_enabled=self.tavily_enabled.isChecked(),
            x_enabled=self.x_enabled.isChecked(),
            ai_daily_limit=self.ai_daily_limit.value(),
            market_plans_priority_hours_utc=self._hours(),
            idea_families=tuple(k for k,field in self.families.items() if field.isChecked()),
            session_hours=tuple((m,a.value(),b.value()) for m,(a,b) in self.sessions.items()
                                if (a.value(),b.value()) != (8,22)),
            market_plans_enabled=self.market_plans_enabled.isChecked(),
            market_plans_automatic=self.market_plans_automatic.isChecked(),
            market_plans_model=self.market_plans_model.text().strip(),
            market_plans_web_timeout_seconds=self.web_timeout.value(),
            market_plans_synthesis_timeout_seconds=self.synthesis_timeout.value(),
        )

    def _estimates_inputs(self) -> dict[CanonicalUnderlyingId, tuple[str, str]]:
        return {
            market: (slippage.text().strip(), financing.text().strip())
            for market, (slippage, financing) in self.estimates.items()
        }

    @QtCore.pyqtSlot()
    def _edited(self) -> None:
        self._set_status("")

    def _submit(self) -> None:
        if (any(a.value() >= b.value() for a,b in self.sessions.values())
            or not any(field.isChecked() for field in self.families.values())):
            self._notice.setText("Vérifiez les plages de séance et sélectionnez une famille.")
            return
        hours = self._hours()
        if hours is None or (
            self.market_plans_enabled.isChecked() and self.market_plans_automatic.isChecked()
            and 0 < self.ai_daily_limit.value() < len(hours) * MARKET_PLANS_WEB_REQUEST_COST
        ):
            self._set_status("invalid_priority_hours")
            return
        if not valid_plan_timeouts(self.web_timeout.value(), self.synthesis_timeout.value()):
            self._set_status("invalid_timeouts")
            return
        try:
            estimates = tuple(
                (market, PlanCostEstimate.parse(*values))
                for market, values in self._estimates_inputs().items() if any(values)
            )
        except ValueError:
            self._set_status("invalid_estimates")
            return
        try:
            preferences = replace(
                self._preferences, plan_estimates=estimates, **self._data_inputs(),
            )
        except ValueError:
            self._set_status("market_plans_invalid_model")
            return
        if self._scope is not None and self._account_inputs() != self._saved_account_inputs:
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
                if mode is not TradingMode.READ_ONLY and not (
                    currency and len(currency) == 3 and currency.isascii()
                    and currency.isalpha() and currency.isupper()
                ):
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
        saved = self._preferences
        if not saved.market_plans_enabled:
            mode = "plans_disabled"
        elif not saved.market_plans_automatic:
            mode = "plans_manual"
        elif saved.ai_daily_limit < MARKET_PLANS_WEB_REQUEST_COST:
            mode = "plans_insufficient_limit"
        else:
            mode = "plans_automatic"
        self._active.setText(self._text(mode).format(
            limit=saved.ai_daily_limit, required=MARKET_PLANS_WEB_REQUEST_COST,
        ))
        dirty = self._saved_account_inputs != self._account_inputs() or any(
            value != getattr(saved, name) for name, value in self._data_inputs().items()
        ) or self._estimates_inputs() != self._saved_estimates_inputs
        message = self._text(key) if key else ""
        if dirty:
            message = " ".join(filter(None, (self._text("unsaved"), message)))
        self._notice.setText(message)
        state = "warning" if dirty or (key and key != "saved") else ""
        if state != self._notice.property("state"):
            self._notice.setProperty("state", state)
            self._notice.style().unpolish(self._notice)
            self._notice.style().polish(self._notice)

    def _text(self, key: str) -> str:
        return self._language.text(f"settings.automation.{key}")
