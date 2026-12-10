"""One-shot preview and consent for the optional Strategy Lab summary."""

from __future__ import annotations

from collections.abc import Callable

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.openai_market_context import ResponsesTransport
from trading_ig_assistant.services.strategy_lab_ai_summary import (
    MAX_OUTPUT_TOKENS,
    StrategyLabAIPreview,
    StrategyLabAISummary,
    build_strategy_lab_ai_preview,
    run_strategy_lab_ai_summary,
)
from trading_ig_assistant.services.strategy_lab_runner import StrategyLabExperimentResult
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager


class _SummarySignals(QtCore.QObject):
    completed = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)


class _ReplaySummaryWorker(QtCore.QRunnable):
    def __init__(
        self,
        preview: StrategyLabAIPreview,
        key_reader: Callable[[], str | None],
        transport: ResponsesTransport | None,
    ) -> None:
        super().__init__()
        self.signals = _SummarySignals()
        self._preview = preview
        self._key_reader = key_reader
        self._transport = transport

    def run(self) -> None:
        try:
            key = (self._key_reader() or "").strip()
            if not key:
                self.signals.failed.emit("key_unavailable")
                return
            summary = run_strategy_lab_ai_summary(
                self._preview, api_key=key, transport=self._transport,
            )
        except Exception:
            self.signals.failed.emit("failed")
            return
        self.signals.completed.emit(summary)


class StrategyLabAIDialog(QtWidgets.QDialog):
    """Display the exact JSON request and ask once before starting the worker."""

    def __init__(
        self,
        language: LanguageManager,
        experiment: StrategyLabExperimentResult,
        fold_number: int,
        *,
        synthetic: bool,
        key_reader: Callable[[], str | None],
        model: str,
        parent: QtWidgets.QWidget | None = None,
        transport: ResponsesTransport | None = None,
    ) -> None:
        super().__init__(parent)
        self._language = language
        self._key_reader = key_reader
        self._transport = transport
        self._started = False
        self.preview = build_strategy_lab_ai_preview(
            experiment, fold_number, synthetic=synthetic, model=model, locale=language.locale,
        )
        self.setWindowTitle(language.text("strategy_lab_ai.title"))
        self.resize(790, 560)
        layout = QtWidgets.QVBoxLayout(self)
        source = language.text("strategy_lab_ai.source")
        if self.preview.context_incomplete:
            source = f"{source}\n{language.text('strategy_lab_ai.context_unknown')}"
        self.source = QtWidgets.QLabel(source)
        self.source.setTextFormat(QtCore.Qt.PlainText)
        self.source.setWordWrap(True)
        layout.addWidget(self.source)
        self.budget = QtWidgets.QLabel(self._budget_text())
        self.budget.setTextFormat(QtCore.Qt.PlainText)
        self.budget.setWordWrap(True)
        layout.addWidget(self.budget)
        self.payload = QtWidgets.QPlainTextEdit()
        self.payload.setObjectName("strategyLabAIRequestPreview")
        self.payload.setReadOnly(True)
        self.payload.setAccessibleName(language.text("strategy_lab_ai.payload"))
        self.payload.setPlainText(self.preview.body)
        layout.addWidget(self.payload, 1)
        self.status = QtWidgets.QLabel(language.text("strategy_lab_ai.consent"))
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.result = QtWidgets.QPlainTextEdit()
        self.result.setReadOnly(True)
        self.result.setAccessibleName(language.text("strategy_lab_ai.hypotheses"))
        self.result.setObjectName("strategyLabAIResult")
        self.result.hide()
        layout.addWidget(self.result, 1)
        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Yes | QtWidgets.QDialogButtonBox.No
        )
        self.yes_button = self.buttons.button(QtWidgets.QDialogButtonBox.Yes)
        self.yes_button.setText(language.text("strategy_lab_ai.yes"))
        self.yes_button.setAutoDefault(False)
        self.no_button = self.buttons.button(QtWidgets.QDialogButtonBox.No)
        self.no_button.setText(language.text("strategy_lab_ai.no"))
        self.no_button.setDefault(True)
        self.no_button.setFocus()
        self.buttons.accepted.connect(self._start_summary)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _budget_text(self) -> str:
        tr = self._language.text
        cost = self.preview.estimated_cost_usd
        if cost is not None:
            estimate = format(cost * 100, ".2f")
            if self._language.locale == "fr_FR":
                estimate = estimate.replace(".", ",")
            cost_text = tr("strategy_lab_ai.cost").format(cost=estimate)
        else:
            cost_text = tr("strategy_lab_ai.cost_unknown")
        return tr("strategy_lab_ai.budget").format(
            model=self.preview.model,
            size=self.preview.request_bytes,
            input_tokens=self.preview.estimated_input_tokens,
            output_tokens=MAX_OUTPUT_TOKENS,
            estimate=cost_text,
        )

    @QtCore.pyqtSlot()
    def _start_summary(self) -> None:
        if self._started:
            return
        self._started = True
        self.yes_button.hide()
        self.no_button.setText(self._language.text("strategy_lab_ai.close"))
        self.status.setText(self._language.text("strategy_lab_ai.running"))
        worker = _ReplaySummaryWorker(self.preview, self._key_reader, self._transport)
        worker.signals.completed.connect(self._show_summary)
        worker.signals.failed.connect(self._show_error)
        QtCore.QThreadPool.globalInstance().start(worker)

    @QtCore.pyqtSlot(object)
    def _show_summary(self, result: StrategyLabAISummary) -> None:
        tr = self._language.text
        self.status.setText(tr("strategy_lab_ai.consultative"))
        sections = [result.summary]
        for key, values in (
            ("strategy_lab_ai.hypotheses", result.hypotheses),
            ("strategy_lab_ai.limitations", result.limitations),
        ):
            if values:
                sections.append("\n".join((tr(key), *(f"• {item}" for item in values))))
        self.result.setPlainText("\n\n".join(sections))
        self.result.show()

    @QtCore.pyqtSlot(str)
    def _show_error(self, reason: str) -> None:
        self.status.setText(self._language.text(f"strategy_lab_ai.{reason}"))
