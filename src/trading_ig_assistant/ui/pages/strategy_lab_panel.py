"""Local, explicitly launched Strategy Lab controls and replay results."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.research_diagnostics import MarketSeriesHealthVM
from trading_ig_assistant.app.qt_strategy_lab_controller import StrategyLabController
from trading_ig_assistant.domain.market_data import ChartPriceBasis
from trading_ig_assistant.domain.market_history import MarketDataIssueKind
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.replay import ReplayMode
from trading_ig_assistant.persistence.repositories import MarketCandleScope
from trading_ig_assistant.services.market_news_analysis import DEFAULT_MARKET_NEWS_MODEL
from trading_ig_assistant.services.market_sentiment_economics_service import (
    PortfolioReplayCapResult,
    ReplayEconomicsAssumptions,
    ReplayEconomicsStatus,
)
from trading_ig_assistant.services.market_sentiment_replay_service import (
    MAX_SENTIMENT_REPLAY_CANDLES,
)
from trading_ig_assistant.services.replay_postmortem_service import (
    ReplayPostmortemVariant,
    summarize_replay_context,
    technical_reference_for_filtered_signal,
)
from trading_ig_assistant.services.strategy_lab_runner import (
    MAX_PORTFOLIO_REPLAY_CANDLES_PER_MARKET,
    MAX_STRATEGY_LAB_WINDOWED_CANDLES,
    MAX_STRATEGY_LAB_WINDOWED_DAYS,
    StrategyLabArchiveSelection,
    StrategyLabExperimentResult,
    StrategyLabRunRequest,
    StrategyLabRunResult,
    export_strategy_lab_postmortem,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.utils.money import format_money

_REFERENCES = dict(INITIAL_IG_REFERENCE_EPICS)
_MODES = ("fixture", "archive", "archive_windows", "capacity_fixture", "capacity_archive")
_ARCHIVE_MODES = frozenset({"archive", "archive_windows", "capacity_archive"})
_STRATEGIES = ("trend_follow", "breakout", "pullback")
_PROFILES = ("standard", "prudent", "reactif", "comparison")
_RESULT_COLUMNS = ("profile", "variant", "window", "sample", "entries", "closed", "pnl", "drawdown")
_CAPACITY_COLUMNS = ("max", "variant", "markets", "entries", "closed", "pnl", "drawdown")
_REPLAY_MODES = (
    ("point_in_time", ReplayMode.POINT_IN_TIME_REPLAY),
    ("ex_post", ReplayMode.EX_POST_DISCOVERY),
)
_DATASET_ERRORS = frozenset({
    "EMPTY_DATASET", "DATASET_LIMIT_EXCEEDED", "INSUFFICIENT_WARMUP", "DATASET_GAP",
    "INVALID_RECEIPT", "WINDOW_LIMIT_EXCEEDED",
})
_EXPLANATIONS = {
    "BRACKET_BREACHED_AT_OPEN": "lab.reason.levels",
    "CALENDAR_COVERAGE_UNKNOWN": "monitor.scanner.context.reason.calendar_coverage_unknown",
    "CALENDAR_HOLD": "monitor.tickets.calendar_hold",
    "AWAIT_FRESH_SIGNAL": "workspace.workflow.await_fresh_signal",
    "NEWS_CONTRADICTORY": "monitor.scanner.context.reason.news_contradictory",
    "NEWS_EVIDENCE_UNKNOWN": "monitor.scanner.context.reason.news_evidence_unknown",
    "NEWS_OPPOSES_TECHNICAL": "monitor.scanner.context.reason.news_opposes_technical",
    "NO_LATER_OPEN_IN_SAMPLE": "lab.reason.sample_end",
    "OPEN_OUTSIDE_ENTRY_ZONE": "lab.reason.entry_zone",
    "POSITION_ALREADY_OPEN": "lab.reason.open_position",
    "PRIOR_EXIT_NOT_YET_OBSERVED": "lab.reason.exit_unknown",
    "SIGNAL_EXPIRED_BEFORE_OPEN": "lab.reason.signal_expired",
    "TECHNICAL_WAIT": "lab.reason.technical_wait",
    "UNOBSERVED_ENTRY_GAP": "lab.reason.price_gap",
}


class StrategyLabPanel(QtWidgets.QWidget):
    def __init__(self, language: LanguageManager, controller: StrategyLabController) -> None:
        super().__init__()
        self._language = language
        self._controller = controller
        self._account_refs: dict[str, str] = {}
        self._selected_run_account: tuple[str, str] | None = None
        self._research_result: StrategyLabRunResult | None = None
        self._capacity_result: tuple[PortfolioReplayCapResult, ...] = ()
        self._result_rows: list[
            tuple[StrategyLabExperimentResult, int, ReplayPostmortemVariant]
        ] = []
        self._suggested_dates = False
        self._busy = False
        self._status_key = "idle"
        self._status_gap: tuple[datetime, datetime] | None = None
        self._progress_counts = (0, 0)
        self._field_labels: dict[str, QtWidgets.QLabel] = {}

        self.mode = QtWidgets.QComboBox()
        self.mode.setObjectName("strategyLabSource")
        self.strategy = QtWidgets.QComboBox()
        self.profile = QtWidgets.QComboBox()
        self.replay_mode = QtWidgets.QComboBox()
        self.environment = QtWidgets.QComboBox()
        for value in ("demo", "live"):
            self.environment.addItem(value.upper(), value)
        self.market = QtWidgets.QComboBox()
        self.market_second = QtWidgets.QComboBox()
        self.market_third = QtWidgets.QComboBox()
        self.price_basis = QtWidgets.QComboBox()
        for basis in ChartPriceBasis:
            self.price_basis.addItem(basis.value.upper(), basis)
        self.price_basis.setCurrentIndex(self.price_basis.findData(ChartPriceBasis.MID))
        end = datetime.now(UTC).replace(second=0, microsecond=0)
        self.start_at = _date_edit(end - timedelta(hours=4))
        self.end_at = _date_edit(end)
        self.currency = QtWidgets.QLineEdit("EUR")
        self.currency.setMaxLength(3)
        self.currency.setMaximumWidth(76)
        self.equity = _spin(10000, 0.01, 100000000, 2)
        self.cash_point = _spin(1, 0.01, 100000, 2)
        self.spread = _spin(0.02, 0, 100000, 4)
        self.fee = _spin(0.01, 0, 100000, 2)
        self.slippage = _spin(0.01, 0, 100000, 4)
        self.walk_forward = QtWidgets.QCheckBox()
        self.run_button = QtWidgets.QPushButton()
        self.run_button.setObjectName("strategyLabRun")
        self.cancel_button = QtWidgets.QPushButton()
        self.export_button = QtWidgets.QPushButton()
        self.ai_button = QtWidgets.QPushButton()
        self.status = QtWidgets.QLabel()
        self.status.setObjectName("strategyLabStatus")
        self.status.setWordWrap(True)
        self.coverage_button = QtWidgets.QPushButton()
        self.coverage_button.setObjectName("strategyLabCoverage")
        self.coverage_button.hide()
        self.result_table = QtWidgets.QTableWidget(0, len(_RESULT_COLUMNS))
        self.result_table.setObjectName("strategyLabResults")
        self.result_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.result_table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.result_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        header = self.result_table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.result_table.verticalHeader().hide()
        self.result_table.setMinimumHeight(98)
        self.detail = QtWidgets.QLabel()
        self.detail.setObjectName("strategyLabDetails")
        self.detail.setTextFormat(QtCore.Qt.PlainText)
        self.detail.setWordWrap(True)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._form = QtWidgets.QWidget()
        fields = QtWidgets.QGridLayout(self._form)
        fields.setContentsMargins(0, 0, 0, 0)
        rows = (
            (("source", self.mode), ("strategy", self.strategy), ("profile", self.profile)),
            (
                ("environment", self.environment), ("market", self.market),
                ("basis", self.price_basis),
            ),
            (("start", self.start_at), ("end", self.end_at), ("currency", self.currency)),
            (("second", self.market_second), ("third", self.market_third)),
            (("equity", self.equity), ("cash_point", self.cash_point), ("spread", self.spread)),
            (("fee", self.fee), ("slippage", self.slippage), ("mode", self.replay_mode)),
        )
        for row, entries in enumerate(rows):
            for position, (key, field) in enumerate(entries):
                label = QtWidgets.QLabel()
                label.setBuddy(field)
                self._field_labels[key] = label
                fields.addWidget(label, row, 2 * position)
                fields.addWidget(field, row, 2 * position + 1)
        for column in (1, 3, 5):
            fields.setColumnStretch(column, 1)
        layout.addWidget(self._form)
        controls = QtWidgets.QHBoxLayout()
        controls.addWidget(self.walk_forward)
        controls.addStretch(1)
        for button in (self.run_button, self.cancel_button, self.export_button, self.ai_button):
            controls.addWidget(button)
        layout.addLayout(controls)
        coverage_row = QtWidgets.QHBoxLayout()
        coverage_row.addWidget(self.status, stretch=1)
        coverage_row.addWidget(self.coverage_button)
        layout.addLayout(coverage_row)
        layout.addWidget(self.result_table, stretch=1)
        layout.addWidget(self.detail)

        self.mode.currentIndexChanged.connect(self._sync_controls)
        self.replay_mode.currentIndexChanged.connect(self._sync_controls)
        self.run_button.clicked.connect(self._run)
        self.cancel_button.clicked.connect(controller.cancel)
        self.export_button.clicked.connect(self._export)
        self.ai_button.clicked.connect(self._request_ai)
        self.coverage_button.clicked.connect(self._show_archive_coverage)
        self.result_table.currentCellChanged.connect(self._show_detail)
        controller.busy_changed.connect(self._set_busy)
        controller.progress.connect(self._set_progress)
        controller.completed.connect(self._show_result)
        controller.capacity_completed.connect(self._show_capacity)
        controller.failed.connect(self._show_error)
        controller.cancelled.connect(self._show_cancelled)
        self.retranslate_ui()

    def set_account_refs(self, account_refs: dict[str, str], current_environment: str) -> None:
        self._account_refs = account_refs
        if not self._scope_is_current():
            self._controller.cancel()
            self._research_result = None
            self._capacity_result = ()
            self._render_results()
            self._set_status("account_changed")
        if not self._busy:
            index = self.environment.findData(current_environment.lower())
            if index >= 0:
                self.environment.setCurrentIndex(index)

    def _scope_is_current(self) -> bool:
        if self._selected_run_account is None:
            return True
        environment, account_ref = self._selected_run_account
        return self._account_refs.get(environment) == account_ref

    def suggest_dates(self, series: Sequence[MarketSeriesHealthVM]) -> None:
        if self._suggested_dates or self._busy:
            return
        environment = self.environment.currentData()
        account_ref = self._account_refs.get(environment)
        if account_ref is None:
            return
        basis = self.price_basis.currentData()
        candidates = tuple(
            row for row in series
            if row.scope is not None
            and row.scope.environment == environment
            and row.scope.account_ref == account_ref
            and row.scope.price_basis == basis
            and row.scope.source_epic == row.source_epic
            and row.scope.resolution_seconds == 60
            and row.source_epic in _REFERENCES.values()
            and row.timeframe == "60s"
            and row.candle_count >= 24
            and row.first_candle_at_utc is not None and row.last_candle_at_utc is not None
        )
        if not candidates:
            return
        row = max(candidates, key=lambda item: item.candle_count)
        self._suggested_dates = True
        assert row.first_candle_at_utc is not None and row.last_candle_at_utc is not None
        end = row.last_candle_at_utc + timedelta(minutes=1)
        self.start_at.setDateTime(_qt_date(max(row.first_candle_at_utc, end - timedelta(hours=6))))
        self.end_at.setDateTime(_qt_date(end))
        market = next(
            market for market, epic in INITIAL_IG_REFERENCE_EPICS if epic == row.source_epic
        )
        self.market.setCurrentIndex(self.market.findData(market.value))

    def prefill_archive(
        self,
        scope: MarketCandleScope,
        first_candle_at_utc: datetime,
        last_candle_at_utc: datetime,
    ) -> bool:
        market = next(
            (market for market, epic in _REFERENCES.items() if epic == scope.source_epic),
            None,
        )
        if (
            self._busy
            or market is None
            or scope.resolution_seconds != 60
            or self._account_refs.get(scope.environment) != scope.account_ref
            or any(
                instant.utcoffset() != timedelta(0) or instant.second or instant.microsecond
                for instant in (first_candle_at_utc, last_candle_at_utc)
            )
            or last_candle_at_utc < first_candle_at_utc
        ):
            return False
        end = last_candle_at_utc + timedelta(minutes=1)
        start = max(first_candle_at_utc, end - timedelta(minutes=MAX_SENTIMENT_REPLAY_CANDLES))
        self.mode.setCurrentIndex(self.mode.findData("archive"))
        self.environment.setCurrentIndex(self.environment.findData(scope.environment))
        self.market.setCurrentIndex(self.market.findData(market.value))
        self.price_basis.setCurrentIndex(self.price_basis.findData(scope.price_basis))
        self.start_at.setDateTime(_qt_date(start))
        self.end_at.setDateTime(_qt_date(end))
        self._suggested_dates = True
        self._selected_run_account = None
        self._research_result = None
        self._capacity_result = ()
        self._render_results()
        self._set_status("prefilled")
        return True

    def retranslate_ui(self) -> None:
        tr = self._language.text
        self._form.setLocale(QtCore.QLocale(self._language.locale))
        for key, label in self._field_labels.items():
            label.setText(tr(f"lab.field.{key}"))
        self.walk_forward.setText(tr("lab.walk_forward"))
        self.run_button.setText(tr("lab.run"))
        self.cancel_button.setText(tr("lab.cancel"))
        self.export_button.setText(tr("lab.export"))
        self.ai_button.setText(tr("lab.ai"))
        self.coverage_button.setText(tr("lab.archive.details"))
        for combo, group, options in (
            (self.mode, "source", _MODES),
            (self.strategy, "strategy", _STRATEGIES),
            (self.profile, "profile", _PROFILES),
        ):
            _populate_combo(combo, [(tr(f"lab.{group}.{key}"), key) for key in options])
        _populate_combo(self.replay_mode, [
            (tr(f"lab.mode.{label}"), value.value) for label, value in _REPLAY_MODES
        ])
        markets = [(f"{tr(f'lab.market.{market.value}')} · {epic}", market.value)
                   for market, epic in INITIAL_IG_REFERENCE_EPICS]
        for combo in (self.market, self.market_second):
            _populate_combo(combo, markets)
        _populate_combo(self.market_third, [(tr("lab.no_third"), None), *markets])
        if self.market_second.currentIndex() == self.market.currentIndex() and len(markets) > 1:
            self.market_second.setCurrentIndex((self.market.currentIndex() + 1) % len(markets))
        self._sync_controls()
        self._render_results()
        self._refresh_status()

    def _sync_controls(self) -> None:
        mode = self.mode.currentData()
        is_archive = mode in _ARCHIVE_MODES
        is_capacity = mode in {"capacity_fixture", "capacity_archive"}
        for key in ("environment", "market", "basis", "start", "end"):
            self._field_labels[key].setVisible(is_archive)
            self._field_labels[key].buddy().setVisible(is_archive)
        for key in ("second", "third"):
            included = mode == "capacity_archive"
            self._field_labels[key].setVisible(included)
            self._field_labels[key].buddy().setVisible(included)
        point_in_time = self.replay_mode.currentData() == ReplayMode.POINT_IN_TIME_REPLAY.value
        self.walk_forward.setVisible(not is_capacity and point_in_time)
        self.profile.setEnabled(not is_capacity)
        self.replay_mode.setEnabled(not is_capacity)
        for key in ("currency", "equity", "cash_point", "spread", "fee", "slippage", "strategy"):
            self._field_labels[key].buddy().setEnabled(mode != "capacity_fixture")
        self._form.setEnabled(not self._busy)
        self.walk_forward.setEnabled(not self._busy)
        self.run_button.setEnabled(not self._busy)
        self.cancel_button.setVisible(self._busy)
        self.export_button.setEnabled(not self._busy and bool(self._result_rows))
        self.ai_button.setVisible(
            self._controller.openai_key_reader is not None and bool(self._result_rows)
        )
        self.ai_button.setEnabled(not self._busy)

    def _run(self) -> None:
        mode = self.mode.currentData()
        archive = None
        capacity = None
        selected_account = None
        if mode in _ARCHIVE_MODES:
            environment = self.environment.currentData()
            account_ref = self._account_refs.get(environment)
            if account_ref is None:
                self._set_status("account")
                return
            selected_account = environment, account_ref
            markets = [self.market.currentData()]
            if mode == "capacity_archive":
                markets.append(self.market_second.currentData())
                third = self.market_third.currentData()
                if third is not None:
                    markets.append(third)
                if len(set(markets)) != len(markets):
                    self._set_status("distinct")
                    return
            starts = _edit_utc(self.start_at)
            ends = _edit_utc(self.end_at)
            separate = mode == "archive_windows"
            span = (
                timedelta(days=MAX_STRATEGY_LAB_WINDOWED_DAYS) if separate
                else timedelta(minutes=self._archive_limit())
            )
            if ends <= starts or ends - starts > span:
                self._set_status("windowed_period" if separate else "period")
                return
            selections = tuple(
                StrategyLabArchiveSelection(
                    market=CanonicalUnderlyingId(key),
                    scope=MarketCandleScope(
                        environment, account_ref, _REFERENCES[CanonicalUnderlyingId(key)],
                        ChartPriceBasis(self.price_basis.currentData()),
                    ),
                    starts_at_utc=starts,
                    ends_at_utc=ends,
                )
                for key in markets
            )
            if mode in {"archive", "archive_windows"}:
                archive = selections[0]
            else:
                capacity = selections
        elif mode == "capacity_fixture":
            capacity = ()
        currency = "EUR" if capacity == () else self.currency.text().strip().upper()
        if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
            self._set_status("currency")
            return
        assumptions = ReplayEconomicsAssumptions(
            initial_equity=Decimal(str(self.equity.value())),
            cash_per_point=Decimal(str(self.cash_point.value())),
            spread_points=Decimal(str(self.spread.value())),
            fee_per_unit_per_side=Decimal(str(self.fee.value())),
            slippage_points_per_side=Decimal(str(self.slippage.value())),
        )
        try:
            replay_mode = (
                ReplayMode(self.replay_mode.currentData()) if capacity is None
                else ReplayMode.POINT_IN_TIME_REPLAY
            )
            request = StrategyLabRunRequest(
                strategy_id=self.strategy.currentData(),
                profile=self.profile.currentData() if capacity is None else "standard",
                assumptions=assumptions,
                archive=archive,
                walk_forward=(
                    self.walk_forward.isChecked() and capacity is None
                    and replay_mode is ReplayMode.POINT_IN_TIME_REPLAY
                ),
                currency=currency,
                mode=replay_mode,
                separate_windows=mode == "archive_windows",
            )
        except ValueError:
            self._set_status("run")
            return
        if self._controller.start(request, capacity=capacity):
            self._selected_run_account = selected_account
            self._research_result = None
            self._capacity_result = ()
            self._render_results()
            self._set_status("running")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._sync_controls()

    def _set_progress(self, current: int, total: int) -> None:
        if not self._scope_is_current():
            return
        self._progress_counts = current, total
        self._set_status("progress")

    def _show_result(self, result: StrategyLabRunResult) -> None:
        if not self._scope_is_current():
            return
        self._research_result = result
        self._capacity_result = ()
        self._render_results()
        if result.windows:
            self._set_status("archive_windows")
        elif result.synthetic:
            self._set_status(
                "synthetic_exploration" if result.mode is ReplayMode.EX_POST_DISCOVERY
                else "synthetic"
            )
        elif result.mode is ReplayMode.EX_POST_DISCOVERY:
            self._set_status("exploration")
        else:
            self._set_status("archive_done")

    def _show_capacity(self, result: tuple[PortfolioReplayCapResult, ...]) -> None:
        if not self._scope_is_current():
            return
        self._capacity_result = result
        self._research_result = None
        self._render_results()
        self._set_status("capacity_synthetic" if self.mode.currentData() == "capacity_fixture"
                         else "capacity_done")

    def _show_error(self, code: str, gap: tuple[datetime, datetime] | None) -> None:
        if not self._scope_is_current():
            return
        prefix, _, detail = code.partition(".")
        status = code if prefix == "dataset" and detail in _DATASET_ERRORS else "run"
        self._set_status(status, gap=gap)

    def _show_cancelled(self) -> None:
        if self._scope_is_current():
            self._set_status("cancelled")

    def _set_status(self, key: str, *, gap: tuple[datetime, datetime] | None = None) -> None:
        self._status_key = key
        self._status_gap = gap
        self._refresh_status()

    def _refresh_status(self) -> None:
        current, total = self._progress_counts
        tr = self._language.text
        message = tr(f"lab.status.{self._status_key}").format(
            current=current, total=total, limit=self._archive_limit(),
            days=MAX_STRATEGY_LAB_WINDOWED_DAYS,
        )
        if self._status_gap is not None:
            start, end = self._status_gap
            message += "\n" + tr("lab.status.dataset.gap_interval").format(
                first=_utc_text(start), last=_utc_text(end),
            )
        if self._research_result is not None:
            result = self._research_result
            dataset = result.dataset
            message += "\n" + tr("lab.run_coverage").format(
                candles=dataset.candle_count,
                first=_utc_text(dataset.first_available_at_utc),
                last=_utc_text(dataset.last_available_at_utc),
            )
            if result.validation_plan is not None:
                plan = result.validation_plan
                message += "\n" + tr("lab.run_partitions").format(
                    windows=len(plan.folds), train=plan.train_points,
                    validation=plan.validation_points, test=plan.test_points,
                )
            if result.windows:
                closures = sum(
                    item.issue_kind is MarketDataIssueKind.EXPECTED_CLOSURE
                    for item in result.breaks
                )
                message += "\n" + tr("lab.run_windows").format(
                    tested=sum(window.tested for window in result.windows),
                    total=len(result.windows), closures=closures,
                    other=len(result.breaks) - closures,
                )
            if result.declined is not None:
                message += "\n" + tr("lab.audit.summary").format(count=len(result.declined.rows))
        self.status.setText(message)
        self.coverage_button.setVisible(
            self._research_result is not None
            and bool(self._research_result.windows or self._research_result.declined is not None)
        )

    def _show_archive_coverage(self) -> None:
        result = self._research_result
        if result is None or (not result.windows and result.declined is None):
            return
        tr = self._language.text
        dialog = QtWidgets.QDialog(self)
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        dialog.setWindowTitle(tr("lab.archive.details"))
        dialog.resize(780, 430)
        layout = QtWidgets.QVBoxLayout(dialog)
        display = QtWidgets.QPlainTextEdit(self._archive_coverage_detail(result), dialog)
        display.setReadOnly(True)
        layout.addWidget(display)
        controls = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close, parent=dialog)
        controls.rejected.connect(dialog.reject)
        layout.addWidget(controls)
        dialog.open()

    def _archive_coverage_detail(self, result: StrategyLabRunResult) -> str:
        tr = self._language.text
        windows = (
            tr("lab.archive.window_detail").format(
                number=item.number, candles=item.candle_count,
                start=_utc_text(item.starts_at_utc), end=_utc_text(item.ends_at_utc),
                state=tr("lab.archive.tested" if item.tested else "lab.archive.too_short"),
            )
            for item in result.windows
        )
        breaks = (
            tr("lab.archive.break_detail").format(
                kind=tr(f"lab.archive.break.{item.issue_kind.value}"),
                start=_utc_text(item.starts_at_utc), end=_utc_text(item.ends_at_utc),
            )
            for item in result.breaks
        )
        lines = []
        if result.windows:
            lines.extend((tr("lab.archive.coverage"), *windows, *breaks))
        if result.declined is not None:
            lines.extend((
                "", tr("lab.audit.heading"),
                tr("lab.audit.summary").format(count=len(result.declined.rows)),
            ))
            if result.declined.rows:
                lines.append(tr("lab.audit.unmeasurable"))
            if result.declined.limited:
                lines.append(tr("lab.audit.limited"))
            lines.extend(
                tr("lab.audit.row").format(
                    at=_utc_text(item.decided_at_utc),
                    state=tr(f"monitor.state.{item.state.value}"),
                    reasons=", ".join(item.reason_codes),
                )
                for item in result.declined.rows
            )
        return "\n".join(lines).lstrip()

    def _archive_limit(self) -> int:
        if self.mode.currentData() == "capacity_archive":
            return MAX_PORTFOLIO_REPLAY_CANDLES_PER_MARKET
        if self.mode.currentData() == "archive_windows":
            return MAX_STRATEGY_LAB_WINDOWED_CANDLES
        return MAX_SENTIMENT_REPLAY_CANDLES

    def _render_results(self) -> None:
        tr = self._language.text
        self._result_rows.clear()
        rows = []
        if self._research_result is not None:
            for experiment in self._research_result.experiments:
                for fold in experiment.folds:
                    for variant in fold.postmortem.variants:
                        self._result_rows.append((experiment, fold.number, variant))
                        metrics = variant.metrics
                        counts = dict(variant.status_counts)
                        window = (
                            tr("lab.window.full") if fold.postmortem.test_partition is None
                            else str(fold.number)
                        )
                        if experiment.window_number is not None:
                            window = tr("lab.window.archive").format(
                                number=experiment.window_number, fold=window,
                            )
                        rows.append((
                            tr(f"lab.profile.{experiment.profile}"),
                            tr(f"lab.variant.{variant.variant.value}"),
                            window,
                            str(len(fold.postmortem.rows)),
                            str(counts.get(ReplayEconomicsStatus.EXECUTED, 0)),
                            str(metrics.trade_count),
                            self._money(metrics.net_pnl, metrics.config.currency)
                            if metrics.trade_count else "—",
                            self._money(metrics.max_drawdown, metrics.config.currency)
                            if metrics.trade_count else "—",
                        ))
        else:
            for item in self._capacity_result:
                rows.append((
                    str(item.position_cap), tr(f"lab.variant.{item.variant.value}"),
                    str(len(item.legs)), str(item.executed_count), str(item.closed_count),
                    self._money(item.net_pnl, item.currency),
                    self._money(item.max_drawdown, item.currency),
                ))
        columns = _CAPACITY_COLUMNS if self._capacity_result else _RESULT_COLUMNS
        with QtCore.QSignalBlocker(self.result_table):
            self.result_table.setColumnCount(len(columns))
            self.result_table.setHorizontalHeaderLabels(
                [tr(f"lab.column.{key}") for key in columns]
            )
            self.result_table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                for column, value in enumerate(row):
                    item = QtWidgets.QTableWidgetItem(value)
                    item.setToolTip(value)
                    self.result_table.setItem(index, column, item)
            if rows:
                self.result_table.selectRow(0)
        self.result_table.setVisible(bool(rows))
        self._show_detail(0)
        self._sync_controls()

    def _show_detail(self, row: int, *_args: int) -> None:
        if 0 <= row < len(self._result_rows):
            experiment, fold_number, variant = self._result_rows[row]
            fold = next(fold for fold in experiment.folds if fold.number == fold_number)
            report = fold.postmortem
            counts = dict(variant.status_counts)
            tr = self._language.text
            window = (
                tr("lab.window.full") if report.test_partition is None
                else tr("lab.window.test").format(fold=fold_number)
            )
            if experiment.window_number is not None:
                window = tr("lab.window.archive").format(
                    number=experiment.window_number, fold=window,
                )
            text = tr("lab.sample_detail").format(
                window=window, sample=len(report.rows), start=_utc_text(report.starts_at_utc),
                end=_utc_text(report.ends_at_utc), dataset=report.dataset_sha256[:12],
                interval=report.timeframe, version=report.rules_version,
                waits=counts.get(ReplayEconomicsStatus.WAIT, 0),
                refused=counts.get(ReplayEconomicsStatus.RISK_REFUSED, 0),
                unfilled=counts.get(ReplayEconomicsStatus.NOT_FILLED, 0),
                calendar=report.coverage.calendar_covered_decisions,
                news=report.coverage.news_directional_decisions,
                holds=report.coverage.calendar_hold_decisions,
                contradictory=report.coverage.contradictory_news_decisions,
            )
            reasons = [
                f"{tr(_EXPLANATIONS[code])} ({count})"
                for code, count in variant.reason_counts if code in _EXPLANATIONS
            ]
            if reasons:
                text += "\n" + " · ".join(reasons[:4])
            metrics = variant.metrics
            if metrics.trade_count:
                factor = (
                    self._decimal_text(metrics.profit_factor)
                    if metrics.profit_factor is not None else "—"
                )
                text += "\n" + tr("lab.metrics_detail").format(
                    win=self._decimal_text(metrics.win_rate * Decimal("100")),
                    expectancy=self._decimal_text(metrics.expectancy_r), factor=factor,
                    uncertain=metrics.uncertain_trade_count,
                )
            else:
                text += "\n" + tr("lab.metrics_empty")
            groups = summarize_replay_context(report, variant.variant)
            details = " · ".join(
                tr("lab.regime.group").format(
                    context=tr(f"lab.regime.{group.context}"),
                    decisions=group.decisions, closed=group.closed,
                    pnl=(
                        self._money(group.net_pnl, report.currency)
                        if group.net_pnl is not None else "—"
                    ),
                )
                for group in groups
            )
            text += "\n" + tr("lab.regime.summary").format(
                market=tr(f"lab.market.{report.market.value}"), detail=details,
            )
            forced = sum(group.forced_closes for group in groups)
            if forced and experiment.window_number is not None:
                text += "\n" + tr("lab.archive.forced_closes").format(count=forced)
            references = [
                technical_reference_for_filtered_signal(entry, outcome)[0]
                for entry in report.rows
                for outcome in entry.outcomes if outcome.variant is variant.variant
            ]
            filtered = sum(status is not None for status in references)
            if filtered:
                text += "\n" + tr("lab.regime.references").format(
                    measurable=references.count("technical_comparison"), total=filtered,
                )
        elif 0 <= row < len(self._capacity_result):
            item = self._capacity_result[row]
            text = self._language.text("lab.capacity_detail").format(
                cap=item.position_cap, peak=item.peak_open_positions,
                risk=self._money(item.peak_open_risk_amount, item.currency),
            )
        else:
            text = ""
        self.detail.setText(text)
        self.detail.setVisible(bool(text))

    def _money(self, value: Decimal, currency: str) -> str:
        return f"{self._decimal_text(value)} {currency}"

    def _decimal_text(self, value: Decimal) -> str:
        decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
        return format_money(value, decimal_point=decimal_point)

    def _export(self) -> None:
        row = self.result_table.currentRow()
        if self._research_result is None or not 0 <= row < len(self._result_rows):
            return
        experiment, fold_number, _variant = self._result_rows[row]
        tr = self._language.text
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, tr("lab.export"), "", tr("lab.csv_filter"),
        )
        if not path:
            return
        destination = Path(path)
        if not destination.suffix:
            destination = destination.with_suffix(".csv")
        try:
            export_strategy_lab_postmortem(
                destination, experiment, synthetic=self._research_result.synthetic,
                fold_number=fold_number,
            )
        except FileExistsError:
            self._set_status("export_exists")
        except (OSError, ValueError):
            self._set_status("export_failed")
        else:
            self._set_status("export_done")

    def _request_ai(self) -> None:
        row = self.result_table.currentRow()
        key_reader = self._controller.openai_key_reader
        if (key_reader is None or self._research_result is None
                or not 0 <= row < len(self._result_rows)):
            return
        from trading_ig_assistant.ui.pages.strategy_lab_ai_dialog import StrategyLabAIDialog

        experiment, fold_number, _variant = self._result_rows[row]
        try:
            dialog = StrategyLabAIDialog(
                self._language, experiment, fold_number,
                synthetic=self._research_result.synthetic, key_reader=key_reader,
                model=DEFAULT_MARKET_NEWS_MODEL, parent=self,
            )
        except ValueError:
            self._set_status("ai_unavailable")
            return
        dialog.exec_()
        dialog.deleteLater()


def _populate_combo(combo: QtWidgets.QComboBox, choices: list[tuple[str, str | None]]) -> None:
    previous = combo.currentData()
    with QtCore.QSignalBlocker(combo):
        combo.clear()
        for text, value in choices:
            combo.addItem(text, value)
        combo.setCurrentIndex(max(combo.findData(previous), 0))


def _qt_date(value: datetime) -> QtCore.QDateTime:
    return QtCore.QDateTime.fromMSecsSinceEpoch(int(value.timestamp() * 1000), QtCore.Qt.UTC)


def _date_edit(value: datetime) -> QtWidgets.QDateTimeEdit:
    editor = QtWidgets.QDateTimeEdit()
    editor.setTimeSpec(QtCore.Qt.UTC)
    editor.setDateTime(_qt_date(value))
    editor.setDisplayFormat("yyyy-MM-dd HH:mm")
    editor.setCalendarPopup(True)
    return editor


def _edit_utc(editor: QtWidgets.QDateTimeEdit) -> datetime:
    return datetime.fromtimestamp(editor.dateTime().toMSecsSinceEpoch() / 1000, UTC)


def _utc_text(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M UTC")


def _spin(value: float, minimum: float, maximum: float, decimals: int) -> QtWidgets.QDoubleSpinBox:
    widget = QtWidgets.QDoubleSpinBox()
    widget.setDecimals(decimals)
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    return widget
