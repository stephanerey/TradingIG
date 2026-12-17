"""An exact-contract draft in the workspace. All IG actions use the existing controller."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_CURRENCY, PILOT_SIZE
from trading_ig_assistant.app.projections.catalogue import ProductRowVM
from trading_ig_assistant.app.projections.order_ticket import (
    OrderPreview,
    can_estimate,
    indicative_quote,
    pilot_contract,
    preview_order,
    verified_terms,
)
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoConfirmation,
    ManualDemoController,
    ManualDemoSubmissionStatus,
)
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_plans import MarketQuote
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.services.cfd_fx import CfdFxRate, cfd_fx_rate
from trading_ig_assistant.services.manual_demo_execution import (
    PILOT_EUROS_PER_POINT,
    QUOTE_LIFETIME,
    SLIPPAGE_POINTS,
    DemoQuote,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.demo_barrier_panel import DemoBarrierPanel
from trading_ig_assistant.ui.pages.manual_demo_panel import ManualDemoConfirmationPanel
from trading_ig_assistant.utils.money import format_money


def _label(*, muted: bool = False) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel()
    label.setTextFormat(QtCore.Qt.PlainText)
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    if muted:
        label.setProperty("role", "muted")
    return label


def _timestamp(value: datetime) -> str:
    return value.astimezone().strftime("%H:%M:%S UTC%z")


_REASONS = {
    "direction": ("Choisir Vente ou Achat.", "Select Sell or Buy."),
    "size": ("Vérifier la quantité, le minimum, le maximum et le pas du contrat.",
             "Check the contract size, minimum, maximum and increment."),
    "stop": ("Stop obligatoire en points. Vérifier la distance et le pas.",
             "A stop in points is required. Check the distance and increment."),
    "limit": ("Vérifier la distance de la limite et le pas.",
              "Check the limit distance and increment."),
    "level": ("Vérifier le niveau d’ouverture.", "Check the opening level."),
    "above": ("Le niveau doit dépasser le cours d’entrée.",
              "The level must exceed the entry price."),
    "below": ("Le niveau doit être inférieur au cours d’entrée.",
              "The level must be below the entry price."),
    "quote": ("Cotation absente ou périmée. Attendre Vente et Achat récents.",
              "Price missing or stale. Wait for a fresh bid and ask."),
}


class OrderTicket(ManualDemoConfirmationPanel):
    """The selected row, never the displayed chart's underlying, defines the draft."""

    manual_tool_open = QtCore.pyqtSignal(bool)

    def __init__(
        self, language: LanguageManager, manual: ManualDemoController | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        super().__init__(language)
        self._manual = manual
        self._now = now
        self._suspended = False
        self._draft = False
        self._dirty = False
        self._engaged = False
        self._identity: tuple | None = None
        self._row: ProductRowVM | None = None
        self._reference: ProductRowVM | None = None
        self._quote: DemoQuote | None = None
        self._fx_quote: DemoQuote | None = None
        self._selected_environment = ""
        self._account = self._account_ref = self._order_account_ref = ""
        self._requested_epoch: int | None = None
        self._submitted_epoch: int | None = None
        self._status_key = ""
        self._submission: ManualDemoSubmissionStatus | None = None
        self._own_submission_status = False
        self._expiry_timer = QtCore.QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.timeout.connect(self._sync_controls)
        self.setObjectName("workspaceOrderTicket")
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        outer.addWidget(self.scroll)
        body = QtWidgets.QWidget()
        self.scroll.setWidget(body)
        layout = QtWidgets.QVBoxLayout(body)
        layout.setContentsMargins(6, 6, 6, 6)
        self.heading = _label()
        self.heading.setProperty("role", "accountIdentity")
        self.explanation = _label(muted=True)
        layout.addWidget(self.heading)
        layout.addWidget(self.explanation)
        self.prepare_ticket = QtWidgets.QPushButton()
        self.prepare_ticket.setObjectName("prepareWorkspaceOrder")
        self.prepare_ticket.clicked.connect(self._prepare)
        layout.addWidget(self.prepare_ticket)
        self.reference = _label()
        layout.addWidget(self.reference)
        self.barrier = DemoBarrierPanel(language, now)
        layout.addWidget(self.barrier)
        self._build_form(layout)
        self.status = _label()
        layout.addWidget(self.status)
        self.review = QtWidgets.QPushButton()
        self.review.setObjectName("reviewWorkspaceOrder")
        self.review.setProperty("role", "primary")
        self.review.clicked.connect(self._request_review)
        layout.addWidget(self.review)
        layout.addStretch()
        self.retranslate_ui()
        if manual is not None:
            manual.setProperty("workspaceOrderTicket", True)
            manual.context_changed.connect(self._set_scope)
            manual.environment_changed.connect(self.set_environment)
            manual.openings_blocked_changed.connect(self.set_openings_blocked)
            manual.busy_changed.connect(self.set_busy)
            manual.reconciliation_required_changed.connect(self.set_reconciliation_required)
            manual.confirmation_ready.connect(self.show_ticket)
            manual.submission_status_changed.connect(self._set_submission)
            manual.status_changed.connect(self._set_status)
            self.confirmation_requested.connect(self._confirm)
            self.confirmation_cancelled.connect(manual.cancel_confirmation)
            self.arm_openings.toggled.connect(self._toggle_arm)
            manual.publish_current()

    def _build_form(self, layout: QtWidgets.QVBoxLayout) -> None:
        self.form = QtWidgets.QWidget()
        fields = QtWidgets.QVBoxLayout(self.form)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(5)
        layout.addWidget(self.form)
        self.tabs = QtWidgets.QTabBar()
        self.tabs.addTab("")
        self.tabs.addTab("")
        fields.addWidget(self.tabs)
        self.deferred = QtWidgets.QWidget()
        fields.addWidget(self.deferred)
        grid = QtWidgets.QGridLayout(self.deferred)
        grid.setContentsMargins(0, 0, 0, 0)
        self.order_type = QtWidgets.QComboBox()
        self.order_type.addItem("", "LIMIT")
        self.order_type.addItem("", "STOP")
        self.level = QtWidgets.QLineEdit()
        self.expiry_enabled = QtWidgets.QCheckBox()
        self.expiry = QtWidgets.QDateTimeEdit()
        self.expiry.setTimeSpec(QtCore.Qt.UTC)
        self.expiry.setDisplayFormat("dd/MM/yyyy HH:mm")
        self.expiry.setCalendarPopup(True)
        self.level_label = _label()
        self.level_label.setBuddy(self.level)
        self.type_label = _label()
        self.type_label.setBuddy(self.order_type)
        self.validity = _label(muted=True)
        grid.addWidget(self.type_label, 0, 0)
        grid.addWidget(self.level_label, 0, 1)
        grid.addWidget(self.order_type, 1, 0)
        grid.addWidget(self.level, 1, 1)
        grid.addWidget(self.expiry_enabled, 2, 0)
        grid.addWidget(self.expiry, 2, 1)
        grid.addWidget(self.validity, 3, 0, 1, 2)
        sides = QtWidgets.QHBoxLayout()
        self.side = QtWidgets.QButtonGroup(self)
        self.sell, self.buy = QtWidgets.QPushButton(), QtWidgets.QPushButton()
        for button in (self.sell, self.buy):
            button.setCheckable(True)
            self.side.addButton(button)
            sides.addWidget(button)
        fields.addLayout(sides)
        self.freshness = _label(muted=True)
        fields.addWidget(self.freshness)
        quantity = QtWidgets.QGridLayout()
        self.quantity = QtWidgets.QLineEdit()
        self.stop = QtWidgets.QLineEdit()
        self.limit = QtWidgets.QLineEdit()
        self.quantity_label, self.stop_label, self.limit_label = _label(), _label(), _label()
        self.point_value = _label(muted=True)
        for label, field, row, column in (
            (self.quantity_label, self.quantity, 0, 0),
            (self.stop_label, self.stop, 2, 0), (self.limit_label, self.limit, 2, 1),
        ):
            label.setBuddy(field)
            quantity.addWidget(label, row, column)
            quantity.addWidget(field, row + 1, column)
            field.setMaxLength(16)
        quantity.addWidget(self.point_value, 0, 1, 2, 1)
        quantity.setColumnStretch(0, 1)
        quantity.setColumnStretch(1, 1)
        fields.addLayout(quantity)
        self.levels = _label()
        summary = QtWidgets.QFrame()
        summary.setProperty("role", "panel")
        recap = QtWidgets.QVBoxLayout(summary)
        recap.setContentsMargins(10, 8, 10, 8)
        self.outcome = _label()
        self.outcome.setProperty("role", "accountIdentity")
        self.costs = _label()
        self.costs.setProperty("role", "secondary")
        for label in (self.outcome, self.costs):
            label.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Minimum)
        recap.addWidget(self.outcome)
        recap.addWidget(self.costs)
        self.arm_openings = QtWidgets.QCheckBox()
        fields.addWidget(self.levels)
        fields.addWidget(summary)
        fields.addWidget(self.arm_openings)
        self.tabs.currentChanged.connect(self._edit)
        self.order_type.currentIndexChanged.connect(self._edit)
        self.expiry_enabled.toggled.connect(self._edit)
        self.expiry.dateTimeChanged.connect(self._edit)
        for field in (self.quantity, self.level, self.stop, self.limit):
            field.textChanged.connect(self._edit)
        self.side.buttonClicked.connect(self._edit)
        self.barrier.quantity.valueChanged.connect(self._edit)
        self.barrier.target.valueChanged.connect(self._edit)

    def _tr(self, fr: str, en: str) -> str:
        return fr if self._language.locale == "fr_FR" else en

    def _points(self, value: Decimal | None) -> str:
        return "—" if value is None else format(value, "f").replace(".", self._tr(",", "."))

    def _money(self, value: Decimal | None) -> str:
        terms = self._row.cfd_terms if self._row else None
        currency = terms.currency if terms else PILOT_CURRENCY
        return "—" if value is None else (
            format_money(value, decimal_point=self._tr(",", ".")) + " " + currency
        )

    @property
    def dirty(self) -> bool:
        return self._dirty

    def suspend_contract(self) -> None:
        """A missing row or changed maturity cannot replace the draft or keep it executable."""
        if self._suspended:
            return
        self._suspended = True
        self._row = self._reference = self._quote = None
        self._requested_epoch = None
        self._invalidate_confirmation()
        self._set_engaged(False)
        self._sync_controls()

    def discard(self) -> None:
        self._suspended = False
        self._draft = self._dirty = False
        self._own_submission_status = False
        self._requested_epoch = None
        self._invalidate_confirmation()
        self._set_engaged(False)
        self.side.setExclusive(False)
        self.sell.setChecked(False)
        self.buy.setChecked(False)
        self.side.setExclusive(True)
        self.tabs.setCurrentIndex(0)
        self.order_type.setCurrentIndex(0)
        self.expiry_enabled.setChecked(False)
        self.expiry.setDateTime(QtCore.QDateTime.fromSecsSinceEpoch(
            int((self._now() + timedelta(hours=1)).timestamp()), QtCore.Qt.UTC,
        ))
        self.stop.clear()
        self.limit.clear()
        self.level.clear()
        terms = self._row.cfd_terms if self._row else None
        self.quantity.setText(self._points(terms.minimum_size if terms else PILOT_SIZE))
        self.barrier.set_contract(None, None)
        self.scroll.verticalScrollBar().setValue(0)
        self._sync_controls()

    def current_quotes(
        self, row: ProductRowVM | None, generation: int,
    ) -> tuple[DemoQuote | None, DemoQuote | None]:
        terms = verified_terms(row)
        if terms and self._manual and self._manual.account_currency:
            return (
                self._manual.contract_quote(terms, generation),
                self._manual.conversion_quote(terms, generation),
            )
        return None, None

    def _conversion(self) -> CfdFxRate | None:
        terms = verified_terms(self._row)
        if not terms or not self._manual or not self._manual.account_currency:
            return None
        return cfd_fx_rate(
            self._manual.account_currency, terms.currency, self._fx_quote, self._now(),
        )

    def _needs_conversion(self) -> bool:
        terms = verified_terms(self._row)
        return bool(
            terms and self._manual and self._manual.account_currency
            and self._manual.account_currency != terms.currency
        )

    def set_contract(
        self, row: ProductRowVM | None, *, generation: int, environment: str,
        account_ref: str, account_label: str, reference: ProductRowVM | None = None,
        pilot_quote: DemoQuote | None = None, order_account_ref: str = "",
        contract_quote: MarketQuote | None = None, exact_quote: DemoQuote | None = None,
        fx_quote: DemoQuote | None = None,
    ) -> None:
        if self._identity is not None and generation < self._identity[0]:
            return
        identity = (
            generation, environment, account_ref, order_account_ref,
            row.epic if row else None, row.product_type if row else None,
            row.expiry if row else None, verified_terms(row),
        )
        if (
            self._dirty and self._identity and identity[:4] == self._identity[:4]
            and identity != self._identity
        ):
            self.suspend_contract()
            return
        self._suspended = False
        self._selected_environment = environment
        self._account_ref = account_ref
        self._order_account_ref = order_account_ref
        self._account = account_label
        self._fx_quote = fx_quote
        self._row, self._reference = row, reference
        if self._identity != identity:
            self._identity = identity
            self._quote = None
            self.discard()
        terms = verified_terms(row)
        if terms and self._eligible():
            # Only the current account's authenticated PRICE may enable an IG action.
            quote = exact_quote
        else:
            quote = indicative_quote(row, pilot_quote, contract_quote)
        if (
            quote is None or self._quote is None
            or quote.observed_at_utc >= self._quote.observed_at_utc
        ):
            self._quote = quote
        self._sync_controls()

    def _edit(self, *_args) -> None:
        if self._draft:
            self._dirty = True
            self._invalidate_confirmation()
            self._sync_controls()

    def _set_scope(self, scope: str | None) -> None:
        if scope != self._scope:
            self._scope = scope
            self._status_key = ""
            self._submission = None
            self.discard()

    def _set_engaged(self, engaged: bool) -> None:
        if self._engaged != engaged:
            self._engaged = engaged
            self.manual_tool_open.emit(engaged)

    def _set_status(self, key: str) -> None:
        self._status_key = key
        self._sync_controls()

    def _set_submission(self, status: ManualDemoSubmissionStatus | None) -> None:
        own_submission = status and self._submitted_epoch == self._epoch
        if status is not None:
            self._submitted_epoch = None
        if status == self._submission and not own_submission:
            return
        self._submission = status
        self._own_submission_status = bool(own_submission)
        if own_submission and status.status_key in {
            "manual_demo.submitted", "manual_demo.pending.confirmed",
            "manual_demo.pending.confirmed_list_unavailable",
        }:
            self.discard()
        self._sync_controls()

    def _confirm(self, ticket_id: str) -> None:
        self._submitted_epoch = self._epoch
        self._manual.confirm(ticket_id)

    def _toggle_arm(self, armed: bool) -> None:
        if self._manual and not self._manual.workspace_managed and self._engaged:
            self._manual.set_openings_blocked(not armed)

    def _eligible(self) -> bool:
        terms = verified_terms(self._row)
        compatible = (
            self._manual and self._manual.workspace_managed
            and self._manual.account_currency
        ) if terms else (
            pilot_contract(self._row) and self._manual
            and self._manual.account_currency in (None, PILOT_CURRENCY)
        )
        return bool(
            self._manual and self._scope
            and self._selected_environment == self._environment.value.upper()
            and self._account_ref and self._account_ref != opaque_ig_account_ref(None)
            and self._order_account_ref and compatible
        )

    def _prepare(self) -> None:
        if (
            self._draft or self._row is None or not self.isVisible()
            or not self.prepare_ticket.isVisible()
        ):
            return
        self._draft = True
        self._sync_controls()
        if self._eligible():
            self._set_engaged(True)
            self._manual.refresh_if_unchecked()
        if self.form.isVisible():
            self.sell.setFocus()
        elif self.barrier.isVisible():
            self.barrier.quantity.setFocus()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_controls()

    def hideEvent(self, event) -> None:
        self._expiry_timer.stop()
        self._set_engaged(False)
        super().hideEvent(event)

    def retranslate_ui(self) -> None:
        tr = self._tr
        self.prepare_ticket.setText(tr("Préparer le ticket", "Prepare ticket"))
        self.tabs.setTabText(0, tr("Transaction", "Deal"))
        self.tabs.setTabText(1, tr("Ordre différé", "Working order"))
        self.type_label.setText(tr("Type d’entrée", "Entry type"))
        self.order_type.setItemText(0, tr("Limite", "Limit"))
        self.order_type.setItemText(1, "Stop")
        self.level_label.setText(tr("Niveau d’ouverture", "Opening level"))
        self.expiry_enabled.setText(tr("Échéance UTC", "Expiry UTC"))
        self.quantity_label.setText(tr("Quantité", "Size"))
        self.stop_label.setText(tr("Stop obligatoire (pts)", "Required stop (pts)"))
        self.limit_label.setText(tr("Limite (pts)", "Limit (pts)"))
        self.limit.setPlaceholderText(tr("Facultative", "Optional"))
        self.arm_openings.setText(self._text("manual_demo.arm_openings"))
        self.review.setText(tr("Vérifier avant confirmation", "Review before confirming"))
        self.barrier.retranslate_ui()
        self._sync_controls()

    def _render_barrier(self, row: ProductRowVM) -> None:
        observation = row.demo_barrier
        if observation and (
            observation.epic != row.epic or observation.account_ref != self._account_ref
            or observation.environment.value.upper() != self._selected_environment
            or (row.expiry and observation.expiry and row.expiry != observation.expiry)
            or (row.ko_level is not None and row.ko_level != observation.knockout)
            or (row.currency and row.currency != observation.currency)
        ):
            observation = None
        self.barrier.set_contract(
            (self._selected_environment, self._account_ref, row.epic), observation,
        )
        self.barrier.show()
        reference = self._reference
        name = self._tr("Sous-jacent", "Underlying")
        if reference is None or reference.epic == row.epic:
            self.reference.setText(name + self._tr(" · cours indisponible", " · price unavailable"))
        else:
            stamp = reference.provenance.observed_at_utc
            prices = f"{self._points(reference.bid)} / {self._points(reference.offer)} pts"
            self.reference.setText(
                f"{name} · {reference.epic} · {prices} · "
                + self._tr("indicatif", "indicative") + (f" · {_timestamp(stamp)}" if stamp else "")
            )
            self.reference.setToolTip(stamp.isoformat() if stamp else "")

    def _direction(self) -> str | None:
        return "BUY" if self.buy.isChecked() else "SELL" if self.sell.isChecked() else None

    def _order_type(self) -> str | None:
        return self.order_type.currentData() if self.tabs.currentIndex() == 1 else None

    def _expiry(self) -> datetime | None:
        if self._order_type() is None or not self.expiry_enabled.isChecked():
            return None
        stamp = self.expiry.dateTime().toSecsSinceEpoch()
        return datetime.fromtimestamp(stamp, UTC).replace(second=0)

    def _preview(self) -> OrderPreview:
        return preview_order(
            self._row, self._quote, self._now(), direction=self._direction(),
            size=self.quantity.text(), stop=self.stop.text(), limit=self.limit.text(),
            order_type=self._order_type(), level=self.level.text(),
        )

    def _sync_controls(self, *_args) -> None:
        self._expiry_timer.stop()
        row = self._row
        tr = self._tr
        eligible = self._eligible()
        if self._confirmation is not None and not self._can_mutate():
            self._invalidate_confirmation()
        if not eligible:
            self._set_engaged(False)
        barrier = bool(self._draft and row and row.product_type == ProductType.BARRIER)
        estimate = can_estimate(row)
        self.prepare_ticket.setVisible(
            bool(row and not self._draft and (row.product_type == ProductType.BARRIER or estimate))
        )
        self.tabs.setTabVisible(1, eligible or pilot_contract(row))
        # Measure after applying the current theme and revealing the supported tabs.
        self.tabs.setMinimumHeight(self.tabs.sizeHint().height())
        self.form.setVisible(self._draft and estimate)
        self.review.setVisible(self._draft and eligible)
        self.reference.setVisible(barrier)
        if barrier:
            self._render_barrier(row)
        elif self._suspended:
            self.barrier.hide()
        else:
            self.barrier.set_contract(None, None)
        self.status.hide()
        self.explanation.hide()
        if self._suspended:
            self.review.setEnabled(False)
            self.heading.setText(tr(
                "Contrat indisponible · brouillon suspendu" if self._draft
                else "Contrat indisponible",
                "Contract unavailable · draft suspended" if self._draft
                else "Contract unavailable",
            ))
            self._explain(tr(
                "Attendre le retour du même contrat et de son échéance.",
                "Wait for the original contract and expiry.",
            ))
            return
        if row is None:
            self.heading.setText(tr("Choisir un contrat", "Choose a contract"))
            return
        env = {
            "DEMO": tr("IG DÉMO", "IG DEMO"), "LIVE": tr("IG RÉEL", "IG LIVE"),
        }.get(self._selected_environment, tr("Hors session", "Offline"))
        currency = row.currency
        if estimate:
            currency = row.cfd_terms.currency if row.cfd_terms else PILOT_CURRENCY
        self.heading.setText(
            f"{env} · {self._account or '—'} · {currency or '—'}\n"
            + (row.epic if row.name == row.epic else f"{row.name} · {row.epic}")
            + (f" · {row.expiry}" if row.expiry and row.expiry != "-" else "")
        )
        if row.product_type == ProductType.BARRIER:
            if not self._draft:
                self._explain(tr("Barrière · Simulation uniquement", "Barrier · Simulation only"))
            return
        if not estimate:
            if row.product_type == ProductType.OPTION:
                self._explain(tr(
                    "Option · l’envoi à IG n’est pas disponible dans ce ticket CFD.",
                    "Option · IG submission is unavailable in this CFD ticket.",
                ))
            elif row.product_type != ProductType.CASH_OR_DFB or not row.exact_identity:
                self._explain(tr(
                    "En attente de l’identification du contrat et de son échéance par IG.",
                    "Waiting for IG to verify the contract and expiry.",
                ))
            else:
                self._explain(tr(
                    "Données IG incomplètes ou incohérentes. Vérifier la devise, la valeur "
                    "du point et la quantité minimale du contrat.",
                    "Missing or inconsistent IG terms. Check the currency, point value "
                    "and minimum contract size.",
                ))
            return
        if not eligible:
            account_currency = self._manual.account_currency if self._manual else None
            if account_currency and account_currency != currency:
                self._explain(tr(
                    f"Contrat en {currency} · compte en {account_currency}. Valeur du point "
                    f"non vérifiée en {account_currency}. Estimation en {currency} uniquement.",
                    f"{currency} contract · {account_currency} account. Point value unverified "
                    f"in {account_currency}. Estimate in {currency} only.",
                ))
            else:
                self._explain(tr(
                    "Estimation uniquement. Vérifier la connexion au compte CFD et le mode "
                    "Confirmation manuelle ou Automatique dans Paramètres.",
                    "Estimate only. Check the CFD account connection and select manual "
                    "confirmation or automatic mode in Settings.",
                ))
        elif self._needs_conversion():
            account = self._manual.account_currency
            self._explain(tr(
                f"Ordre en {currency} · risque en {account}. Confirmation requise avant envoi.",
                f"Order in {currency} · risk in {account}. Confirm before submission.",
            ))
        else:
            self._explain(tr(
                "CFD · Brouillon manuel. Confirmation requise avant envoi.",
                "CFD · Manual draft. Confirmation required before submission.",
            ))
        if self._draft:
            self._render_values()
        self._render_status()

    def _explain(self, text: str) -> None:
        self.explanation.setText(text)
        self.explanation.show()

    def _render_status(self) -> None:
        tr = self._tr
        if not self._eligible():
            reason = self._preview().reason if self._draft else None
            if reason:
                self.status.setText(tr(*_REASONS[reason]))
                self.status.show()
            return
        text = ""
        if self._busy:
            text = tr("Vérification IG en cours…", "Checking with IG…")
        elif self._status_key.startswith("manual_demo.error"):
            text = self._text(self._status_key)
        elif self._submission is not None and (
            self._own_submission_status or not self._draft or self._reconciliation_required
        ):
            text = self._text(self._submission.status_key)
            if self._submission.reason_key:
                text = text.format(reason=self._text(self._submission.reason_key))
        if self._reconciliation_required and self._draft and not self._busy:
            text += "\n" + tr(
                "À vérifier auprès d’IG depuis Positions ou Ordres différés.",
                "Verify with IG from Positions or Working orders.",
            )
        elif self._draft and not self._busy:
            reason = self._preview().reason
            if reason:
                text += "\n" + tr(*_REASONS[reason])
        if self._needs_conversion() and self._conversion() is None:
            missing = self._text("manual_demo.error.fx_unavailable")
            if self._manual and (terms := verified_terms(self._row)):
                missing += f" {self._manual.account_currency}/{terms.currency}"
            if missing not in text:
                text += "\n" + missing
        self.status.setText(text.strip())
        self.status.setVisible(bool(text))

    def _render_values(self) -> None:
        tr, money, pts = self._tr, self._money, self._points
        preview = self._preview()
        self.deferred.setVisible(self.tabs.currentIndex() == 1)
        self.expiry.setEnabled(self.expiry_enabled.isChecked())
        expiry = self._expiry()
        self.validity.setText(
            expiry.astimezone().strftime("%d/%m/%Y %H:%M UTC%z") if expiry is not None
            else self._text("manual_demo.pending.gtc")
        )
        self.validity.setToolTip(expiry.isoformat() if expiry else "")
        terms = self._row.cfd_terms
        point = terms.point_value if terms else PILOT_EUROS_PER_POINT
        minimum = terms.minimum_size if terms else PILOT_SIZE
        unit = terms.unit if terms else "CONTRACTS"
        measure = {
            "CONTRACTS": tr("contrat", "contract"),
            "SHARES": tr("action", "share"),
            "AMOUNT": tr("unité", "unit"),
        }.get(unit, unit)
        bounds = [f"min. {pts(minimum)}"]
        maximum = terms.max_size if terms and terms.max_size else self._row.max_size
        if maximum is not None:
            bounds.append(f"max. {pts(maximum)}")
        if terms and terms.size_step:
            bounds.append(tr("pas ", "step ") + pts(terms.size_step))
        self.point_value.setText(
            tr("Valeur du point", "Point value") + f" · {money(point)}"
            + "\n" + tr("par ", "per ") + measure + " · " + " · ".join(bounds)
        )
        quote = self._quote
        self.buy.setText(tr("Achat", "Buy") + "   " + pts(quote.offer if quote else None))
        self.sell.setText(tr("Vente", "Sell") + "   " + pts(quote.bid if quote else None))
        fresh = preview.spread_points is not None
        price = tr("Cours récents (pts)", "Fresh prices (pts)") if fresh else tr(
            "Cours périmés ou manquants (pts)", "Stale or missing prices (pts)",
        )
        self.freshness.setText(price + (" · " + _timestamp(quote.observed_at_utc) if quote else ""))
        self.freshness.setToolTip(
            f"{quote.observed_at_utc.isoformat()} → {quote.received_at_utc.isoformat()}"
            if quote else ""
        )
        if self.isVisible() and fresh:
            end = min(quote.observed_at_utc, quote.received_at_utc) + QUOTE_LIFETIME
            if self._needs_conversion() and self._conversion() and self._fx_quote:
                fx = self._fx_quote
                end = min(end, min(fx.observed_at_utc, fx.received_at_utc) + QUOTE_LIFETIME)
            self._expiry_timer.start(max(1, ceil((end - self._now()).total_seconds() * 1000)))
        self.levels.setText(
            tr("Niveaux indicatifs", "Indicative levels") + f" · Stop {pts(preview.stop_level)}"
            + tr(" · Limite ", " · Limit ") + pts(preview.limit_level)
        )
        ratio = (
            format_money(preview.reward_risk, decimal_point=tr(",", "."))
            if preview.reward_risk is not None else "—"
        )
        self.outcome.setText(
            tr("Perte brute au stop ", "Gross loss at stop ") + money(preview.gross_loss)
            + tr("\nGain brut à la limite ", "\nGross gain at limit ") + money(preview.gross_gain)
            + tr(" · Gain/risque ", " · Reward/risk ") + ratio
        )
        if self._needs_conversion() and (fx := self._conversion()):
            point = tr(",", ".")
            def converted(value: Decimal | None, *, loss: bool) -> str:
                if value is None:
                    return "—"
                amount = fx.loss(value) if loss else fx.gain(value)
                return f"{format_money(amount, decimal_point=point)} {fx.account_currency}"

            self.outcome.setText(
                self.outcome.text() + tr("\nChange estimé · perte ", "\nFX estimate · loss ")
                + converted(preview.gross_loss, loss=True) + " · gain "
                + converted(preview.gross_gain, loss=False)
                + tr(" · frais de change estimés ", " · estimated FX fee ")
                + format_money(fx.fee_rate * 100, decimal_point=point) + " %"
            )
        slippage = (
            f"{pts(SLIPPAGE_POINTS)} pt ({money(preview.slippage_reserve)})"
            if preview.slippage_reserve is not None else tr("inconnu", "unknown")
        )
        self.costs.setText(
            tr("Exposition à l’entrée ", "Exposure at entry ") + money(preview.notional)
            + tr(" · Couverture non fournie par le ticket",
                 " · Margin unavailable in ticket")
            + f"\nSpread {pts(preview.spread_points)} pts ({money(preview.spread_cost)})"
            + tr(" · Glissement envisagé ", " · Slippage reserve ")
            + slippage
            + tr(
                "\nStop non garanti. Le spread figure dans les cours. "
                "Frais d’ouverture, commissions "
                "aller et retour et financement non chiffrés.",
                "\nNon-guaranteed stop. The spread is in the prices. "
                "No estimates for opening fees, "
                "both commissions or funding.",
            )
        )
        self.arm_openings.setVisible(self._eligible() and not self._manual.workspace_managed)
        self.arm_openings.setEnabled(super()._can_mutate())
        self.review.setEnabled(self._can_mutate() and self._confirmation is None)

    def _can_mutate(self) -> bool:
        return bool(
            self._draft and self._eligible() and not self._openings_blocked
            and super()._can_mutate() and self._preview().reason is None
            and (not self._needs_conversion() or self._conversion() is not None)
        )

    def _request_review(self) -> None:
        if not self.isVisible() or not self._can_mutate() or self._confirmation is not None:
            return
        self._set_engaged(True)
        self._requested_epoch = self._epoch
        if self._order_type() is not None:
            self._manual.prepare_pending(
                self._direction(), self.quantity.text(), self._order_type(), self.level.text(),
                self.stop.text(), self.limit.text(), self._expiry(),
                self._row.epic,
            )
        else:
            self._manual.prepare_open(
                self._row.epic, self._direction(), self.quantity.text(),
                self.stop.text(), self.limit.text(),
            )

    def show_ticket(self, ticket: ManualDemoConfirmation) -> None:
        if ticket.action not in {"open", "pending_create"}:
            return
        request, self._requested_epoch = self._requested_epoch, None
        if (
            request != self._epoch or not self._can_mutate() or not self.isVisible()
            or ticket.epic != self._row.epic or ticket.account_ref != self._order_account_ref
            or ticket.environment is not self._environment
            or ticket.contract != verified_terms(self._row)
            or (self._needs_conversion() and (
                ticket.fx_rate is None
                or ticket.fx_rate.account_currency != self._manual.account_currency
                or ticket.fx_rate.contract_currency != ticket.currency
            ))
            or ticket.currency != (ticket.contract.currency if ticket.contract else PILOT_CURRENCY)
        ):
            self.confirmation_cancelled.emit(ticket.ticket_id)
            return
        preview = self._preview()
        pending = ticket.action == "pending_create"
        if (
            pending != (self._order_type() is not None)
            or ticket.direction != self._direction() or ticket.size != preview.size
            or ticket.stop_distance != preview.stop or ticket.limit_distance != preview.limit
            or ticket.order_type != self._order_type()
            or (pending and ticket.entry_level != preview.entry)
            or ticket.good_till_date_utc != self._expiry()
        ):
            self.confirmation_cancelled.emit(ticket.ticket_id)
            return
        super().show_ticket(replace(ticket, account_label=self._account or ticket.account_label))
        if self._confirmation is not None:
            text = (
                self._tr("Placer un ordre différé", "Place working order")
                if pending else self._tr("Placer un ordre", "Place order")
            )
            self._confirmation.button(QtWidgets.QMessageBox.Yes).setText(text)

