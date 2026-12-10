"""Paper-only ticket proposal widget with deterministic risk evaluation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
from trading_ig_assistant.domain.adapter_contracts import ExecutionStatus, OrderDirection
from trading_ig_assistant.domain.market_data import (
    QUOTE_FRESHNESS_SECONDS,
    PriceEvidence,
    Quote,
)
from trading_ig_assistant.domain.positions import PaperFillAssumptions, PaperQuote
from trading_ig_assistant.domain.products import ProductType, TradableProduct
from trading_ig_assistant.domain.risk import (
    AccountRiskState,
    ExposureState,
    PortfolioRiskSnapshot,
    RiskDecision,
    RiskSettingsLayer,
)
from trading_ig_assistant.domain.tickets import TicketDraft
from trading_ig_assistant.services.paper_session import (
    LOCAL_PAPER_ACCOUNT,
    PaperOrderRecord,
    PaperTicketSubmission,
)
from trading_ig_assistant.services.risk_engine import RiskEngine, resolve_risk_settings
from trading_ig_assistant.services.ticket_builder import TicketBuilder, TicketValidationError
from trading_ig_assistant.utils.money import format_money

DEFAULT_STOP_DISTANCE = 4.0
DEFAULT_TARGET_DISTANCE = 12.0
DEFAULT_MAXIMUM_KO_LOSS = 9.0


@dataclass(frozen=True)
class ScannerDraftFeedback:
    state: Literal["waiting", "blocked", "ready"]
    reason: str
    reason_codes: tuple[str, ...] = ()


class _ScannerTicketOnHold(ValueError):
    """The Scanner proposal is waiting for its next review."""


class PaperTicketWidget(QtWidgets.QScrollArea):
    """Build, evaluate and explicitly request a local Paper-only submission."""

    paper_execution_requested = QtCore.pyqtSignal(object)
    scanner_inputs_changed = QtCore.pyqtSignal()

    def __init__(
        self,
        parent: QtWidgets.QWidget | None = None,
        *,
        now_provider: Callable[[], datetime] | None = None,
        allow_execution: bool = True,
    ) -> None:
        super().__init__(parent)
        self._now_provider = now_provider or (lambda: datetime.now(UTC))
        self._allow_execution = allow_execution
        self._product: TradableProduct | None = None
        self._verified_underlying_id: str | None = None
        self._chart_source: TradableProduct | None = None
        self._quote: Quote | None = None
        self._quote_received_at_utc: datetime | None = None
        self._price_evidence: PriceEvidence | None = None
        self._expected_price_environment: str | None = None
        self._expected_price_account_ref: str | None = None
        self._open_exposures: tuple[ExposureState, ...] = ()
        self._scanner_signal: ScannerSignalVM | None = None
        self._fresh_scanner_candidate: Callable[[], ScannerSignalVM | None] | None = None
        self._scanner_context_blocker: Callable[[], str | None] | None = None
        self._scanner_wait_message: str | None = None
        self._scanner_feedback: ScannerDraftFeedback | None = None
        self._scanner_intent: str | None = None
        self._scanner_signal_replaced = False
        self._manual_fields: tuple[int, bool, float, float] | None = None
        self.last_ticket: TicketDraft | None = None
        self.last_submission: PaperTicketSubmission | None = None
        self.last_decision: RiskDecision | None = None
        self.last_outcome_approved = False

        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)

        content = QtWidgets.QWidget()
        content.setMinimumSize(0, 0)
        content.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        layout = QtWidgets.QVBoxLayout(content)
        layout.setSizeConstraint(QtWidgets.QLayout.SetNoConstraint)

        self.mode_banner = QtWidgets.QLabel(
            "MODE SIMULATION — proposition locale, aucune transmission à IG"
        )
        self.mode_banner.setWordWrap(True)
        self.mode_banner.setAlignment(QtCore.Qt.AlignCenter)
        self.mode_banner.setStyleSheet(
            "QLabel { background: #13233b; color: #eaf1fb; border: 1px solid #284563; "
            "padding: 6px; font-weight: 700; }"
        )
        layout.addWidget(self.mode_banner)

        self.product_status = QtWidgets.QLabel("Sélectionnez un produit.")
        self.product_status.setWordWrap(True)
        layout.addWidget(self.product_status)

        self.scanner_status = QtWidgets.QLabel()
        self.scanner_status.setObjectName("paperTicketScannerStatus")
        self.scanner_status.setTextFormat(QtCore.Qt.PlainText)
        self.scanner_status.setWordWrap(True)
        self.scanner_status.hide()
        layout.addWidget(self.scanner_status)

        form = QtWidgets.QFormLayout()
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        layout.addLayout(form)

        self.product_currency = QtWidgets.QLineEdit()
        self.product_currency.setMaxLength(3)
        self.product_currency.setPlaceholderText("Code 3 lettres, ex. EUR")

        self.direction = QtWidgets.QComboBox()
        self.direction.addItem("Achat", OrderDirection.BUY)
        self.direction.addItem("Vente", OrderDirection.SELL)
        self.direction.setToolTip(
            "Sens de l'opération simulée, indépendant de l'exposition du produit. "
            "Achat est proposé par défaut lors du changement de produit."
        )

        self._levels_are_relative = True
        level_mode = QtWidgets.QWidget()
        level_mode_layout = QtWidgets.QHBoxLayout(level_mode)
        level_mode_layout.setContentsMargins(0, 0, 0, 0)
        self.relative_levels = QtWidgets.QRadioButton("Relatif (distances)")
        self.absolute_levels = QtWidgets.QRadioButton("Absolu (prix)")
        self.relative_levels.setChecked(True)
        level_mode_layout.addWidget(self.relative_levels)
        level_mode_layout.addWidget(self.absolute_levels)
        level_mode_layout.addStretch(1)

        self.quantity = _money_spin(decimals=4, maximum=1_000_000, minimum=0.0001)
        self.quantity.setValue(1.0)
        self.stop = _money_spin(decimals=6, maximum=1_000_000_000)
        self.target = _money_spin(decimals=6, maximum=1_000_000_000)
        self.stop.setValue(DEFAULT_STOP_DISTANCE)
        self.target.setValue(DEFAULT_TARGET_DISTANCE)
        self.knockout = _money_spin(decimals=6, maximum=1_000_000_000)
        self.maximum_ko_loss = _money_spin(decimals=2, maximum=1_000_000_000)
        self.maximum_ko_loss.setValue(DEFAULT_MAXIMUM_KO_LOSS)
        self.maximum_ko_loss.setToolTip(
            "Hypothèse initiale de simulation à confirmer; ce n'est pas une perte certifiée par IG."
        )
        self.fee_per_unit = _money_spin(decimals=4, maximum=1_000_000)
        self.slippage_points = _money_spin(decimals=6, maximum=1_000_000)

        self.equity_reference = _money_spin(decimals=2, maximum=1_000_000_000)
        self.equity_reference.setValue(1_000.0)
        self.equity_current = _money_spin(decimals=2, maximum=1_000_000_000)
        self.equity_current.setValue(1_000.0)
        self.daily_net_pnl = _money_spin(
            decimals=2,
            maximum=1_000_000_000,
            minimum=-1_000_000_000,
        )
        self.risk_percent = _money_spin(decimals=2, maximum=100, minimum=0.01)
        self.risk_percent.setValue(1.0)
        self.minimum_rr = _money_spin(decimals=2, maximum=100, minimum=0.01)
        self.minimum_rr.setValue(2.0)
        self.fx_rate_to_eur = _money_spin(decimals=6, maximum=1_000_000)

        form.addRow("Devise produit", self.product_currency)
        form.addRow("Sens", self.direction)
        form.addRow("Taille", self.quantity)
        form.addRow("Mode stop / objectif", level_mode)
        self.stop_label = QtWidgets.QLabel()
        self.target_label = QtWidgets.QLabel()
        form.addRow(self.stop_label, self.stop)
        form.addRow(self.target_label, self.target)
        form.addRow("KO absolu (0 = aucun)", self.knockout)
        form.addRow("Perte max KO (hypothèse)", self.maximum_ko_loss)
        form.addRow("Frais/unité/côté", self.fee_per_unit)
        form.addRow("Slippage points/côté", self.slippage_points)
        form.addRow("Equity référence", self.equity_reference)
        form.addRow("Equity actuelle", self.equity_current)
        form.addRow("P&L net journalier", self.daily_net_pnl)
        form.addRow("Risque par trade (%)", self.risk_percent)
        form.addRow("R/R minimal", self.minimum_rr)
        form.addRow("FX devise → EUR (0 si EUR)", self.fx_rate_to_eur)

        self.level_help = QtWidgets.QLabel()
        self.level_help.setWordWrap(True)
        self.level_help.setMinimumWidth(0)
        self.level_help.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored,
            QtWidgets.QSizePolicy.Preferred,
        )
        self.level_help.setStyleSheet("QLabel { color: #4b5563; font-style: italic; }")
        form.addRow(self.level_help)
        self._update_level_mode_ui()

        self.evaluate_button = QtWidgets.QPushButton("Évaluer la proposition simulée")
        self.evaluate_button.setEnabled(False)
        self.evaluate_button.clicked.connect(self.evaluate_proposal)
        layout.addWidget(self.evaluate_button)

        self.execute_button = QtWidgets.QPushButton("Ouvrir la position simulée locale")
        self.execute_button.setEnabled(False)
        self.execute_button.setToolTip("Simulation locale uniquement : aucune transmission à IG.")
        self.execute_button.clicked.connect(self.request_paper_execution)
        self.execute_button.setVisible(allow_execution)
        layout.addWidget(self.execute_button)

        self.summary = QtWidgets.QTextEdit()
        self.summary.setObjectName("paperTicketSummary")
        self.summary.setReadOnly(True)
        self.summary.setMinimumHeight(150)
        self.summary.setPlainText(
            "Aucune proposition. Un prix reçu récemment et des niveaux explicites sont requis."
        )
        layout.addWidget(self.summary)
        layout.addStretch(1)
        self.setWidget(content)

        for field in (
            self.quantity,
            self.knockout,
            self.maximum_ko_loss,
            self.fee_per_unit,
            self.slippage_points,
            self.equity_reference,
            self.equity_current,
            self.daily_net_pnl,
            self.risk_percent,
            self.minimum_rr,
            self.fx_rate_to_eur,
        ):
            field.valueChanged.connect(self._on_form_input_changed)
        self.stop.valueChanged.connect(self._invalidate_evaluation)
        self.target.valueChanged.connect(self._invalidate_evaluation)
        self.direction.currentIndexChanged.connect(self._invalidate_evaluation)
        self.product_currency.textChanged.connect(self._on_form_input_changed)
        self.relative_levels.toggled.connect(self._on_relative_mode_toggled)

    def set_product(self, product: TradableProduct | None) -> None:
        if product is None:
            self.clear_scanner_signal()
            self._product = None
            self._quote = None
            self._quote_received_at_utc = None
            self.product_status.setText("Sélectionnez un produit.")
            self.product_currency.clear()
            self.product_currency.setReadOnly(False)
            self.evaluate_button.setEnabled(False)
            self._invalidate_evaluation()
            return
        product_changed = self._product is None or self._product.epic != product.epic
        if product_changed:
            self.clear_scanner_signal()
            self._quote = None
            self._quote_received_at_utc = None
            self._price_evidence = None
            self._verified_underlying_id = None
        self._product = product
        metadata_currency = (product.currency or "").strip().upper()
        self.product_currency.blockSignals(True)
        if metadata_currency:
            self.product_currency.setText(metadata_currency)
            self.product_currency.setReadOnly(True)
            self.product_currency.setToolTip("Devise fournie par la métadonnée produit IG.")
        else:
            if product_changed:
                self.product_currency.clear()
            self.product_currency.setReadOnly(False)
            self.product_currency.setToolTip(
                "Métadonnée IG absente : confirmer explicitement le code devise du produit."
            )
        self.product_currency.blockSignals(False)
        self._invalidate_evaluation()
        if product_changed:
            self.direction.setCurrentIndex(self.direction.findData(OrderDirection.BUY))
        if self._scanner_signal is None and product.min_size is not None and product.min_size > 0:
            self.quantity.setValue(product.min_size)
        if product.ko_level is not None and product.ko_level > 0:
            with QtCore.QSignalBlocker(self.knockout):
                self.knockout.setValue(product.ko_level)
        self._refresh_product_status()

    def set_verified_underlying_id(self, underlying_id: str | None) -> None:
        """Attach an exact, externally verified product-to-underlying binding."""

        value = (underlying_id or "").strip()
        self._verified_underlying_id = value or None
        self._invalidate_evaluation()

    def set_open_exposures(self, exposures: tuple[ExposureState, ...]) -> None:
        if exposures == self._open_exposures:
            return
        self._open_exposures = exposures
        self._invalidate_evaluation()

    @property
    def scanner_signal(self) -> ScannerSignalVM | None:
        return self._scanner_signal

    @property
    def scanner_feedback(self) -> ScannerDraftFeedback | None:
        return self._scanner_feedback

    def use_scanner_signal(
        self,
        signal: ScannerSignalVM,
        current_candidate: Callable[[], ScannerSignalVM | None],
        *,
        context_blocker: Callable[[], str | None] | None = None,
    ) -> None:
        self.clear_scanner_signal()
        self._manual_fields = (
            self.direction.currentIndex(), self.relative_levels.isChecked(),
            self.stop.value(), self.target.value(),
        )
        self._fresh_scanner_candidate = current_candidate
        self._scanner_context_blocker = context_blocker
        self._apply_scanner_signal(signal)

    def refresh_scanner_signal(
        self,
        signal: ScannerSignalVM | None = None,
        *,
        message: str | None = None,
    ) -> bool:
        """Review the draft and optionally adopt the caller's fresh Scanner signal."""

        current = self._scanner_signal
        if current is None:
            return False
        if signal is not None and signal != current:
            if (
                signal.signal_id == current.signal_id
                or signal.product_epic != current.product_epic
                or signal.strategy_id != current.strategy_id
                or signal.side != current.side
                or signal.generated_at_utc <= current.generated_at_utc
                or signal.valid_until_utc <= self._now_provider()
                or signal.invalidation is None
                or signal.target is None
            ):
                self._scanner_wait_message = "Le nouveau signal ne correspond pas au ticket."
                self.evaluate_proposal()
                return False
            self._apply_scanner_signal(signal)
            self._scanner_signal_replaced = True
        self._scanner_wait_message = message
        self.evaluate_proposal()
        return True

    def _apply_scanner_signal(self, signal: ScannerSignalVM) -> None:
        assert signal.invalidation is not None and signal.target is not None
        self._scanner_signal = signal
        self._scanner_intent = f"paper-ui-{uuid4().hex}"
        self.direction.setCurrentIndex(self.direction.findData(OrderDirection(signal.side.upper())))
        self.absolute_levels.setChecked(True)
        self.stop.setValue(float(signal.invalidation))
        self.target.setValue(float(signal.target))
        self._enable_scanner_fields(False)
        self._invalidate_evaluation()

    def clear_scanner_signal(self) -> None:
        self._scanner_signal = None
        self._fresh_scanner_candidate = None
        self._scanner_context_blocker = None
        self._scanner_wait_message = None
        self._scanner_feedback = None
        self._scanner_intent = None
        self._scanner_signal_replaced = False
        self._set_scanner_status(None)
        if self._manual_fields is not None:
            direction, relative, stop, target = self._manual_fields
            self._manual_fields = None
            self.direction.setCurrentIndex(direction)
            mode = self.relative_levels if relative else self.absolute_levels
            mode.setChecked(True)
            self.stop.setValue(stop)
            self.target.setValue(target)
            self._enable_scanner_fields(True)
            self._invalidate_evaluation()

    def _set_scanner_status(self, message: str | None) -> None:
        self.scanner_status.setText(message or "")
        self.scanner_status.setVisible(message is not None)

    def _enable_scanner_fields(self, enabled: bool) -> None:
        for field in (
            self.direction, self.relative_levels, self.absolute_levels, self.stop, self.target
        ):
            field.setEnabled(enabled)

    def set_chart_source(self, product: TradableProduct | None) -> None:
        self._chart_source = product
        self._refresh_product_status()

    def set_quote(
        self,
        quote: Quote | None,
        *,
        received_at_utc: datetime | None = None,
    ) -> None:
        if quote is None:
            had_quote_or_evaluation = self._quote is not None or self.last_submission is not None
            self._quote = None
            self._quote_received_at_utc = None
            self._price_evidence = None
            self._invalidate_evaluation()
            if had_quote_or_evaluation:
                self.summary.setPlainText(
                    "Cotation précédente invalidée. Attendez une nouvelle cotation "
                    "et réévaluez la proposition simulée."
                )
            self._refresh_product_status()
            return
        if self._product is None or quote.epic != self._product.epic:
            return
        # A proof is tied to one exact observation.  Replacing the visible quote
        # must never retain the authorization attached to the previous tick.
        self._price_evidence = None
        self._quote = quote
        self._quote_received_at_utc = received_at_utc or self._now_provider()
        self._invalidate_evaluation()
        if quote.delayed is True:
            self.summary.setPlainText(
                "Cotation différée : proposition simulée indisponible jusqu'à réception "
                "d'un prix utilisable."
            )
        self._refresh_product_status()

    def set_price_evidence(self, evidence: PriceEvidence | None) -> None:
        if evidence is not None and (
            self._product is None or evidence.identity.product_epic != self._product.epic
        ):
            return
        self._price_evidence = evidence
        self._invalidate_evaluation()
        self._refresh_product_status()

    def set_expected_price_scope(
        self,
        environment: str | None,
        account_ref: str | None,
    ) -> None:
        """Bind future price evidence to the active IG environment and account."""

        normalized_environment = (environment or "").strip().upper() or None
        normalized_account_ref = (account_ref or "").strip() or None
        if normalized_environment not in {None, "DEMO", "LIVE"}:
            raise ValueError("Unsupported IG price environment")
        if (
            normalized_environment == self._expected_price_environment
            and normalized_account_ref == self._expected_price_account_ref
        ):
            return
        self._expected_price_environment = normalized_environment
        self._expected_price_account_ref = normalized_account_ref
        self._price_evidence = None
        self._invalidate_evaluation()
        self._refresh_product_status()

    @QtCore.pyqtSlot()
    def evaluate_proposal(self) -> None:
        self._invalidate_evaluation()
        try:
            submission, decision, extra_rejections, ui_warnings = self._build_and_evaluate()
        except _ScannerTicketOnHold as exc:
            self._scanner_feedback = ScannerDraftFeedback("waiting", str(exc))
            status = f"EN ATTENTE — {exc}"
            self._set_scanner_status(status)
            self.summary.setPlainText(status)
            return
        except (TicketValidationError, ValueError) as exc:
            if self._scanner_signal is not None:
                self._scanner_feedback = ScannerDraftFeedback("blocked", str(exc))
            self._set_scanner_status(None)
            origin = (
                f"Signal du Scanner · {self._scanner_signal.signal_id}\n"
                if self._scanner_signal is not None else ""
            )
            self.summary.setPlainText(f"{origin}REFUSÉ — {exc}\n\nAucune exécution n'a été tentée.")
            return

        ticket = submission.ticket
        self.last_ticket = ticket
        self.last_submission = submission
        self.last_decision = decision
        rejection_codes = [_simulation_label(reason.value) for reason in decision.reasons]
        rejection_codes.extend(_simulation_label(reason) for reason in extra_rejections)
        self.last_outcome_approved = decision.approved and not extra_rejections
        if self._scanner_signal is not None:
            self._scanner_feedback = (
                ScannerDraftFeedback("ready", "")
                if self.last_outcome_approved
                else ScannerDraftFeedback(
                    "blocked", "Contrôle du risque refusé.",
                    (*[reason.value for reason in decision.reasons], *extra_rejections),
                )
            )
        self._set_scanner_status(
            "Signal réévalué après l’annonce. Confirmation manuelle requise."
            if self._scanner_signal_replaced and self.last_outcome_approved else None
        )
        self.execute_button.setEnabled(self._allow_execution and self.last_outcome_approved)
        status = "APPROUVÉ POUR SIMULATION UNIQUEMENT" if self.last_outcome_approved else "REFUSÉ"
        estimated_gain = (
            format_money(ticket.estimated_gain)
            if ticket.estimated_gain is not None
            else "inconnu"
        )
        ratio = (
            _format_decimal(ticket.reward_risk_ratio)
            if ticket.reward_risk_ratio is not None
            else "inconnu"
        )
        budget = (
            format_money(decision.budget_reference)
            if decision.budget_reference is not None
            else "inconnu"
        )
        loss_reference = (
            format_money(decision.estimated_loss_reference)
            if decision.estimated_loss_reference is not None
            else "inconnu"
        )
        warnings = [
            *(_simulation_label(warning) for warning in ticket.warnings),
            *(_simulation_label(warning) for warning in ui_warnings),
        ]
        lines = [
            status,
            "Nature : SIMULATION LOCALE UNIQUEMENT",
            f"Produit: {ticket.intent.product_id}",
            f"Sens: {ticket.intent.direction.value}",
            (
                "Mode niveaux: RELATIF — distances converties localement"
                if self._levels_are_relative
                else "Mode niveaux: ABSOLU — niveaux de prix saisis"
            ),
            f"Entrée simulée: {_format_decimal(ticket.entry_price)}",
            f"Stop résolu: {_format_optional_decimal(ticket.intent.requested_stop)}",
            f"Objectif résolu: {_format_optional_decimal(ticket.intent.requested_target)}",
            f"KO absolu: {_format_optional_decimal(ticket.intent.requested_ko)}",
            f"Perte ticket estimée: {format_money(ticket.estimated_loss)}",
            f"Perte risque en EUR: {loss_reference}",
            f"Budget risque en EUR: {budget}",
            f"Gain net potentiel estimé: {estimated_gain}",
            f"R/R estimé: {ratio}",
            f"Frais estimés: {format_money(ticket.fee_estimate)}",
            f"Spread estimé: {format_money(ticket.spread_cost)}",
            f"Glissement estimé: {format_money(ticket.slippage_estimate)}",
            f"Rejets: {', '.join(rejection_codes) if rejection_codes else 'aucun'}",
            f"Avertissements: {', '.join(warnings)}",
            "",
            "Aucune exécution n'a été tentée. Cette proposition ne prouve aucune capacité IG.",
        ]
        if self._scanner_signal is not None:
            signal = self._scanner_signal
            lines[2:2] = [
                f"Signal du Scanner · {signal.strategy_id} · {signal.signal_id}",
                f"Zone d’entrée {signal.entry_low} à {signal.entry_high} · "
                f"Valide jusqu’au {signal.valid_until_utc:%H:%M:%S} UTC",
            ]
        if decision.exposure is not None:
            facts = decision.exposure
            lines.insert(-2, f"Positions au contrôle {facts.global_used}/{facts.global_limit}")
        self.summary.setPlainText("\n".join(lines))

    @QtCore.pyqtSlot()
    def request_paper_execution(self) -> None:
        """Re-evaluate current inputs, then emit one immutable Paper-only request."""

        if not self._allow_execution:
            return
        self.evaluate_proposal()
        if not self.last_outcome_approved or self.last_submission is None:
            return
        self.execute_button.setEnabled(False)
        self.summary.append("\nSoumission à la session de simulation locale…")
        self.paper_execution_requested.emit(self.last_submission)

    def show_execution_result(self, record: PaperOrderRecord) -> None:
        self._scanner_feedback = None
        self._set_scanner_status(None)
        result = record.outcome.execution_result
        if result.status is ExecutionStatus.CONFIRMED:
            detail = result.broker_reference or record.submission.ticket.intent.intent_id
            self.summary.append(
                "\nPOSITION SIMULÉE OUVERTE — "
                f"{_simulation_label(detail)}"
                "\nSimulation locale uniquement; aucune transmission à IG."
            )
            return
        self.summary.append(
            "\nOUVERTURE SIMULÉE REFUSÉE — "
            f"{_simulation_label(result.message or result.status.value)}"
            "\nAucune transmission à IG."
        )

    def show_execution_cancelled(self) -> None:
        """Return an approved draft to an actionable state after operator cancellation."""

        self.summary.append(
            "\nOuverture simulée annulée par l’opérateur. Aucune exécution tentée."
        )
        self.execute_button.setEnabled(self._allow_execution and self.last_outcome_approved)

    def _build_and_evaluate(
        self,
    ) -> tuple[PaperTicketSubmission, RiskDecision, list[str], list[str]]:
        if self._scanner_signal is not None:
            blocker = self._scanner_context_blocker() if self._scanner_context_blocker else None
            if reason := blocker or self._scanner_wait_message:
                raise _ScannerTicketOnHold(reason)
        product = self._product
        quote = self._quote
        if product is None:
            raise ValueError("aucun produit sélectionné")
        if product.product_type is ProductType.UNKNOWN:
            raise ValueError("type de produit non supporté ou inconnu")
        if quote is None or quote.bid is None or quote.offer is None:
            raise ValueError("aucun bid/ask récent reçu")
        if quote.delayed is True:
            raise ValueError("cotation IG différée; attendre un prix utilisable")
        if not self._quote_is_fresh():
            raise ValueError("prix périmé; attendre une nouvelle cotation")
        now = self._now_provider()
        market_status = (quote.market_state or product.status or "").upper()
        if market_status != "TRADEABLE":
            raise ValueError("marché non confirmé TRADEABLE")

        knockout = _optional_decimal(self.knockout.value())
        maximum_ko_loss = _optional_decimal(self.maximum_ko_loss.value())
        if product.product_type is ProductType.BARRIER and (
            knockout is None or maximum_ko_loss is None
        ):
            raise ValueError(
                "une Barrière exige le niveau KO et une estimation explicite de perte max KO"
            )

        direction = self.direction.currentData()
        if not isinstance(direction, OrderDirection):
            direction = OrderDirection(str(direction))
        currency = self.product_currency.text().strip().upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("confirmer la devise produit avec un code de trois lettres")
        metadata_currency = (product.currency or "").strip().upper()
        if metadata_currency and currency != metadata_currency:
            raise ValueError("la devise confirmée ne correspond pas à la métadonnée produit")
        evidence_error = self._price_evidence_error(currency=currency, now=now)
        if evidence_error is not None:
            raise ValueError(evidence_error)
        evidence = self._price_evidence
        assert evidence is not None
        paper_quote = PaperQuote(
            product_id=product.epic,
            observed_at_utc=now,
            bid=Decimal(str(quote.bid)),
            ask=Decimal(str(quote.offer)),
            currency=currency,
            fresh=True,
            market_open=True,
            product_supported=True,
            provenance="gui-received-quote",
        )
        assumptions = PaperFillAssumptions(
            fee_per_unit_per_side=_decimal(self.fee_per_unit.value()),
            slippage_points_per_side=_decimal(self.slippage_points.value()),
            model_version="paper-gui-preview-v1",
        )
        entry_price = self._preview_entry_price(direction, assumptions)
        if entry_price is None:
            raise ValueError("aucun prix d'entrée simulé disponible")
        signal = self._scanner_signal
        stop, target = self._resolved_stop_target(direction, entry_price)
        if signal is not None:
            if now >= signal.valid_until_utc:
                raise ValueError("le signal du Scanner a expiré")
            if self._fresh_scanner_candidate is None or self._fresh_scanner_candidate() != signal:
                raise ValueError("la décision du Scanner a changé depuis la préparation")
            if signal.product_epic != product.epic or signal.side != direction.value.lower():
                raise ValueError("le signal ne correspond plus au produit ou au sens du ticket")
            stop, target = signal.invalidation, signal.target
        ticket = TicketBuilder().build(
            intent_id=self._scanner_intent or f"paper-ui-{uuid4().hex}",
            account=LOCAL_PAPER_ACCOUNT,
            quote=paper_quote,
            underlying_id=self._verified_underlying_id or product.epic,
            direction=direction,
            quantity=_decimal(self.quantity.value()),
            stop=stop,
            target=target,
            knockout=knockout,
            expires_at_utc=signal.valid_until_utc if signal else now + timedelta(minutes=15),
            assumptions=assumptions,
            signal_id=signal.signal_id if signal else None,
        )
        if signal is not None:
            assert signal.entry_low is not None and signal.entry_high is not None
            if not signal.entry_low <= ticket.entry_price <= signal.entry_high:
                raise ValueError("le prix d’entrée simulé est hors de la zone du signal")
        risk_request = TicketBuilder.risk_request(
            ticket,
            maximum_ko_loss=maximum_ko_loss,
        )
        fx_rate = _optional_decimal(self.fx_rate_to_eur.value())
        account_state = AccountRiskState(
            account=LOCAL_PAPER_ACCOUNT,
            currency=currency,
            equity_reference_day=_decimal(self.equity_reference.value()),
            equity_current=_decimal(self.equity_current.value()),
            daily_net_pnl=_decimal(self.daily_net_pnl.value()),
            confirmed=True,
            active_for_opening=True,
            fx_rate_to_reference=fx_rate,
        )
        execution_snapshot = PortfolioRiskSnapshot(
            reference_currency="EUR",
            accounts=(account_state,),
            exposure_complete=True,
        )
        preview_snapshot = PortfolioRiskSnapshot(
            reference_currency=execution_snapshot.reference_currency,
            accounts=execution_snapshot.accounts,
            open_exposures=self._open_exposures,
            exposure_complete=execution_snapshot.exposure_complete,
        )
        settings = resolve_risk_settings(
            global_settings=RiskSettingsLayer(
                per_trade_fraction=_decimal(self.risk_percent.value()) / Decimal("100")
            )
        )
        decision = RiskEngine().evaluate(risk_request, preview_snapshot, settings)
        extra_rejections: list[str] = []
        if ticket.reward_risk_ratio is None or ticket.reward_risk_ratio < _decimal(
            self.minimum_rr.value()
        ):
            extra_rejections.append("reward_risk_below_minimum")
        ui_warnings = [
            (
                "LOCAL_PAPER_EXPOSURE_INCLUDED"
                if self._open_exposures
                else "LOCAL_VOLATILE_PAPER_PORTFOLIO"
            ),
        ]
        if self._verified_underlying_id is None:
            ui_warnings.append("UNDERLYING_MAPPING_UNVERIFIED_PRODUCT_EPIC_USED")
        else:
            ui_warnings.append("EXACT_PRODUCT_BINDING_VERIFIED")
        if not metadata_currency:
            ui_warnings.append(f"PRODUCT_CURRENCY_USER_CONFIRMED:{currency}")
        if product.product_type is ProductType.BARRIER:
            ui_warnings.append("KO_MAX_LOSS_ASSUMPTION_REQUIRES_REVIEW")
        if self._levels_are_relative:
            ui_warnings.append("RELATIVE_LEVELS_RESOLVED_LOCALLY")
        if currency != "EUR":
            ui_warnings.append("MANUAL_FX_RATE")
        submission = PaperTicketSubmission(
            ticket=ticket,
            risk_request=risk_request,
            risk_snapshot=execution_snapshot,
            risk_settings=settings,
            quote=paper_quote,
            assumptions=assumptions,
            price_evidence=evidence,
            scanner_strategy_id=signal.strategy_id if signal else None,
        )
        return submission, decision, extra_rejections, ui_warnings

    @QtCore.pyqtSlot(bool)
    def _on_relative_mode_toggled(self, relative: bool) -> None:
        if relative == self._levels_are_relative:
            return
        direction = self._selected_direction()
        assumptions = PaperFillAssumptions(
            fee_per_unit_per_side=_decimal(self.fee_per_unit.value()),
            slippage_points_per_side=_decimal(self.slippage_points.value()),
            model_version="paper-gui-preview-v1",
        )
        entry_price = self._preview_entry_price(direction, assumptions)
        if entry_price is not None:
            stop_value = _decimal(self.stop.value())
            target_value = _decimal(self.target.value())
            if relative:
                if direction is OrderDirection.BUY:
                    stop_value = entry_price - stop_value
                    target_value = target_value - entry_price
                else:
                    stop_value = stop_value - entry_price
                    target_value = entry_price - target_value
            elif direction is OrderDirection.BUY:
                stop_value = entry_price - stop_value
                target_value = entry_price + target_value
            else:
                stop_value = entry_price + stop_value
                target_value = entry_price - target_value
            self.stop.blockSignals(True)
            self.target.blockSignals(True)
            self.stop.setValue(float(max(stop_value, Decimal("0"))))
            self.target.setValue(float(max(target_value, Decimal("0"))))
            self.stop.blockSignals(False)
            self.target.blockSignals(False)
        self._levels_are_relative = relative
        self._update_level_mode_ui()
        self._invalidate_evaluation()

    def _update_level_mode_ui(self) -> None:
        if self._levels_are_relative:
            self.stop_label.setText("Distance stop")
            self.target_label.setText("Distance objectif")
            self.stop.setSuffix(" points")
            self.target.setSuffix(" points")
            self.level_help.setText(
                "Distances relatives positives, comme dans le ticket IG : achat = stop sous "
                "l'entrée et objectif au-dessus; vente = règle inverse. Le KO reste absolu."
            )
            return
        self.stop_label.setText("Stop absolu")
        self.target_label.setText("Objectif absolu")
        self.stop.setSuffix("")
        self.target.setSuffix("")
        self.level_help.setText(
            "Niveaux absolus — Achat : stop/KO < entrée et objectif > entrée; "
            "Vente : règle inverse."
        )

    def _selected_direction(self) -> OrderDirection:
        direction = self.direction.currentData()
        if isinstance(direction, OrderDirection):
            return direction
        return OrderDirection(str(direction))

    def _preview_entry_price(
        self,
        direction: OrderDirection,
        assumptions: PaperFillAssumptions,
    ) -> Decimal | None:
        quote = self._quote
        if quote is None or quote.bid is None or quote.offer is None:
            return None
        if direction is OrderDirection.BUY:
            return Decimal(str(quote.offer)) + assumptions.slippage_points_per_side
        return Decimal(str(quote.bid)) - assumptions.slippage_points_per_side

    def _resolved_stop_target(
        self,
        direction: OrderDirection,
        entry_price: Decimal,
    ) -> tuple[Decimal, Decimal]:
        stop_input = _optional_decimal(self.stop.value())
        target_input = _optional_decimal(self.target.value())
        input_kind = "distance" if self._levels_are_relative else "niveau"
        if stop_input is None:
            raise ValueError(f"{input_kind} stop requis")
        if target_input is None:
            raise ValueError(f"{input_kind} objectif requis pour évaluer le R/R")
        if not self._levels_are_relative:
            return stop_input, target_input
        if direction is OrderDirection.BUY:
            stop = entry_price - stop_input
            target = entry_price + target_input
        else:
            stop = entry_price + stop_input
            target = entry_price - target_input
        if stop <= 0 or target <= 0:
            raise ValueError("les distances relatives produisent un niveau de prix invalide")
        return stop, target

    @QtCore.pyqtSlot()
    def _on_form_input_changed(self) -> None:
        self._invalidate_evaluation()
        if self._scanner_signal is not None:
            self.scanner_inputs_changed.emit()

    @QtCore.pyqtSlot()
    def _invalidate_evaluation(self) -> None:
        self._scanner_feedback = None
        self.last_ticket = None
        self.last_submission = None
        self.last_decision = None
        self.last_outcome_approved = False
        if hasattr(self, "execute_button"):
            self.execute_button.setEnabled(False)

    def _quote_is_fresh(self) -> bool:
        if self._quote_received_at_utc is None:
            return False
        if self._quote is not None and self._quote.delayed is True:
            return False
        age = (self._now_provider() - self._quote_received_at_utc).total_seconds()
        return 0 <= age <= QUOTE_FRESHNESS_SECONDS

    def _price_evidence_error(
        self,
        *,
        currency: str | None,
        now: datetime | None = None,
    ) -> str | None:
        product = self._product
        quote = self._quote
        evidence = self._price_evidence
        if evidence is None:
            return "preuve de prix IG absente; attendre une cotation attestée"
        if product is None or quote is None or quote.bid is None or quote.offer is None:
            return "preuve de prix sans cotation correspondante"
        identity = evidence.identity
        if identity.product_epic != product.epic or identity.source_epic != product.epic:
            return "preuve de prix incompatible avec le produit exact"
        if identity.product_type != product.product_type.value:
            return "preuve de prix incompatible avec le type de produit"
        if self._expected_price_environment is not None and (
            identity.environment.upper() != self._expected_price_environment
        ):
            return "preuve de prix issue d'un autre environnement IG"
        if self._expected_price_account_ref is not None and (
            identity.account_ref != self._expected_price_account_ref
        ):
            return "preuve de prix issue d'un autre compte IG"
        if currency is not None and identity.currency.upper() != currency.upper():
            return "preuve de prix incompatible avec la devise confirmée"
        if evidence.bid != Decimal(str(quote.bid)) or evidence.ask != Decimal(str(quote.offer)):
            return "preuve de prix incompatible avec le bid/ask affiché"
        if self._quote_received_at_utc != evidence.received_at_utc:
            return "preuve de prix incompatible avec l'observation affichée"
        quote_state = (quote.market_state or product.status or "").upper()
        if quote_state and evidence.market_state.upper() != quote_state:
            return "preuve de prix incompatible avec l'état du marché"
        required_rights = {"price:bid", "price:ask", "use:simulation-only"}
        if not required_rights.issubset(set(identity.rights)):
            return "droits de la preuve de prix insuffisants pour la simulation"
        if not evidence.is_usable_at(now or self._now_provider()):
            return "preuve de prix IG périmée ou non exploitable"
        return None

    def _refresh_product_status(self) -> None:
        product = self._product
        if product is None:
            return
        quote_text = "cotation directe récente en attente"
        if (
            self._quote is not None
            and self._quote.bid is not None
            and self._quote.offer is not None
        ):
            freshness = (
                "différé"
                if self._quote.delayed is True
                else "récent"
                if self._quote_is_fresh()
                else "périmé"
            )
            quote_text = f"bid {self._quote.bid:g} / ask {self._quote.offer:g} ({freshness})"
        elif self._chart_source is not None and self._chart_source.epic != product.epic:
            source_name = self._chart_source.name or self._chart_source.epic
            quote_text = (
                "cotation directe du produit sélectionné en attente; "
                f"le graphique utilise {source_name} comme sous-jacent, "
                "sans réutiliser son prix pour le ticket"
            )
        self.product_status.setText(
            f"{product.name or product.epic} — {product.product_type.value} — {quote_text}"
        )
        currency = self.product_currency.text().strip().upper()
        proof_ready = self._price_evidence_error(
            currency=currency if len(currency) == 3 and currency.isalpha() else None
        ) is None
        quote_ready = (
            self._quote is not None
            and self._quote.bid is not None
            and self._quote.offer is not None
            and self._quote_is_fresh()
            and proof_ready
        )
        self.evaluate_button.setEnabled(quote_ready)


def _money_spin(
    *,
    decimals: int,
    maximum: float,
    minimum: float = 0.0,
) -> QtWidgets.QDoubleSpinBox:
    field = QtWidgets.QDoubleSpinBox()
    field.setDecimals(decimals)
    field.setRange(minimum, maximum)
    field.setSingleStep(0.1)
    field.setGroupSeparatorShown(True)
    return field


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


def _optional_decimal(value: float) -> Decimal | None:
    decimal_value = _decimal(value)
    return decimal_value if decimal_value > 0 else None


def _format_decimal(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.0001")), "f").rstrip("0").rstrip(".")


def _format_optional_decimal(value: Decimal | None) -> str:
    return _format_decimal(value) if value is not None else "aucun"


def _simulation_label(value: str) -> str:
    """Hide the legacy internal PAPER vocabulary at the presentation boundary."""

    return (
        value.replace("PAPER_", "SIMULATION_")
        .replace("PAPER-", "SIMULATION-")
        .replace("Paper", "simulation")
    )
