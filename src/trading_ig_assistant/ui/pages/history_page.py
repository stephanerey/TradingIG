"""Separate IG results, local journal and simulation tools."""

from __future__ import annotations

from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.dashboard import DashboardVM
from trading_ig_assistant.app.projections.optimization import OptimizationReviewVM
from trading_ig_assistant.app.projections.paper_history import PaperHistoryVM
from trading_ig_assistant.app.projections.research_diagnostics import ResearchExperimentVM
from trading_ig_assistant.app.qt_strategy_lab_controller import StrategyLabController
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.ledger_panel import LedgerPanel
from trading_ig_assistant.ui.pages.positions_page import PositionsPage
from trading_ig_assistant.ui.pages.strategy_lab_panel import StrategyLabPanel
from trading_ig_assistant.ui.pages.trading_workspace import TradingWorkspace
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY
from trading_ig_assistant.utils.money import format_money


class HistoryPage(QtWidgets.QWidget):
    simulations_requested = QtCore.pyqtSignal()

    def __init__(
        self,
        language: LanguageManager,
        strategy_lab_controller: StrategyLabController | None = None,
    ) -> None:
        super().__init__()
        self._language = language
        self._workspace: TradingWorkspace | None = None
        self._positions: PositionsPage | None = None
        self._monitoring: QtWidgets.QWidget | None = None
        self._section = "history"
        self._snapshot: DashboardVM | None = None
        self._paper_history: PaperHistoryVM | None = None
        self._optimization: OptimizationReviewVM | None = None
        self._research: tuple[ResearchExperimentVM, ...] = ()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        self.title = QtWidgets.QLabel()
        font = self.title.font()
        font.setPointSize(16)
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)
        self.tabs = QtWidgets.QTabWidget()
        self._messages: list[QtWidgets.QLabel] = []
        journal_panel = QtWidgets.QWidget()
        journal_layout = QtWidgets.QVBoxLayout(journal_panel)
        self.journal_scope = QtWidgets.QLabel()
        self.journal_scope.setWordWrap(True)
        journal_layout.addWidget(self.journal_scope)
        self.journal_filter = QtWidgets.QLineEdit()
        self.journal_filter.textChanged.connect(self._apply_journal_filter)
        journal_layout.addWidget(self.journal_filter)
        self.journal_table = QtWidgets.QTableWidget(0, 6)
        self.journal_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.journal_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.journal_table.horizontalHeader().setStretchLastSection(True)
        journal_layout.addWidget(self.journal_table)
        self.tabs.addTab(journal_panel, "")
        pnl_panel = QtWidgets.QWidget()
        pnl_layout = QtWidgets.QVBoxLayout(pnl_panel)
        self.pnl_scope = QtWidgets.QLabel()
        self.pnl_scope.setWordWrap(True)
        pnl_layout.addWidget(self.pnl_scope)
        self.pnl_table = QtWidgets.QTableWidget(0, 4)
        self.pnl_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.pnl_table.horizontalHeader().setStretchLastSection(True)
        pnl_layout.addWidget(self.pnl_table)
        self.tabs.addTab(pnl_panel, "")
        statistics_panel = QtWidgets.QWidget()
        statistics_layout = QtWidgets.QVBoxLayout(statistics_panel)
        self.statistics_scope = QtWidgets.QLabel()
        self.statistics_scope.setWordWrap(True)
        statistics_layout.addWidget(self.statistics_scope)
        self.statistics_table = QtWidgets.QTableWidget(0, 2)
        self.statistics_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.statistics_table.horizontalHeader().setStretchLastSection(True)
        statistics_layout.addWidget(self.statistics_table)
        self.tabs.addTab(statistics_panel, "")
        optimization_panel = QtWidgets.QWidget()
        optimization_layout = QtWidgets.QVBoxLayout(optimization_panel)
        self.optimization_status = QtWidgets.QLabel()
        self.optimization_status.setWordWrap(True)
        optimization_layout.addWidget(self.optimization_status)
        self.optimization_scope = QtWidgets.QLabel()
        self.optimization_scope.setWordWrap(True)
        self.optimization_scope.setProperty("role", "muted")
        optimization_layout.addWidget(self.optimization_scope)
        self.optimization_table = QtWidgets.QTableWidget(0, 2)
        self.optimization_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.optimization_table.horizontalHeader().setStretchLastSection(True)
        optimization_layout.addWidget(self.optimization_table, stretch=1)
        self._local_tabs = [journal_panel, pnl_panel, statistics_panel]
        self.optimization_panel = optimization_panel
        self.tabs.addTab(optimization_panel, "")
        self.strategy_lab_tab = QtWidgets.QWidget()
        strategy_lab_layout = QtWidgets.QVBoxLayout(self.strategy_lab_tab)
        self.strategy_lab = (
            StrategyLabPanel(language, strategy_lab_controller)
            if strategy_lab_controller is not None else None
        )
        if self.strategy_lab is not None:
            strategy_lab_layout.addWidget(self.strategy_lab, stretch=2)
        self.strategy_lab_summary = QtWidgets.QLabel()
        self.strategy_lab_summary.setWordWrap(True)
        strategy_lab_layout.addWidget(self.strategy_lab_summary)
        self.strategy_lab_table = QtWidgets.QTableWidget(0, 10)
        self.strategy_lab_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.strategy_lab_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.strategy_lab_table.horizontalHeader().setStretchLastSection(True)
        strategy_lab_layout.addWidget(self.strategy_lab_table, stretch=1)
        self.tabs.addTab(self.strategy_lab_tab, "")
        layout.addWidget(self.tabs, stretch=1)
        self.retranslate_ui()

    def bind_workspace(self, workspace: TradingWorkspace) -> None:
        if self._workspace is not None:
            return
        self._workspace = workspace
        self.ig_closed = LedgerPanel(workspace, self._language, "closed")
        self.sent_orders = LedgerPanel(workspace, self._language, "submission")
        self.missed = LedgerPanel(workspace, self._language, "missed")
        self._broker_tabs = [self.ig_closed, self.sent_orders]
        self._sim_tabs = [self.missed, self.strategy_lab_tab, self.optimization_panel]
        for panel in (self.ig_closed, self.sent_orders, self.missed):
            self.tabs.addTab(panel, "")
        self.origin_bar = QtWidgets.QWidget()
        controls = QtWidgets.QHBoxLayout(self.origin_bar)
        controls.setContentsMargins(0, 0, 0, 0)
        self.origin_label = QtWidgets.QLabel()
        self.origin = QtWidgets.QComboBox()
        self.origin.setObjectName("historyOrigin")
        self.origin_label.setBuddy(self.origin)
        self.origin.addItem("", "ig")
        self.origin.addItem("", "local")
        self.origin.currentIndexChanged.connect(self._select_origin)
        self.test_strategy = QtWidgets.QPushButton()
        self.test_strategy.clicked.connect(self.simulations_requested)
        controls.addWidget(self.origin_label)
        controls.addWidget(self.origin)
        controls.addStretch()
        controls.addWidget(self.test_strategy)
        self.layout().insertWidget(1, self.origin_bar)
        self.retranslate_ui()
        self.show_section("history")

    def install_simulations(
        self, positions: PositionsPage, monitoring: QtWidgets.QWidget | None = None,
    ) -> None:
        """Transfer each existing panel exactly once, retaining its signal connections."""
        if self._workspace is None:
            return
        if self._positions is None:
            self._positions = positions
            self.tabs.addTab(positions.paper_panel, "")
            self._sim_tabs.insert(1, positions.paper_panel)
            if positions.order_history_panel is not None:
                self.tabs.addTab(positions.order_history_panel, "")
                self._broker_tabs.append(positions.order_history_panel)
                positions.manual_scope_changed.connect(self._scope_changed)
        if monitoring is not None and self._monitoring is None:
            self._monitoring = monitoring
            self.tabs.addTab(monitoring, "")
            self._sim_tabs.insert(1, monitoring)
        # Keep the existing widgets and their signals while placing simulation tools in use order.
        bar = self.tabs.tabBar()
        for widget in self._sim_tabs:
            bar.moveTab(self.tabs.indexOf(widget), self.tabs.count() - 1)
        self._translate_sections()
        self._show_current_origin()

    def _scope_changed(self) -> None:
        self._show_current_origin()

    def _select_origin(self) -> None:
        if self._section == "history":
            self._show_current_origin()

    def _show_current_origin(self) -> None:
        if self._section == "simulations":
            visible = self._sim_tabs
        elif self.origin.currentData() == "ig":
            visible = self._broker_tabs
            if self._positions is not None and not self._positions.manual_available:
                visible = [p for p in visible if p is not self._positions.order_history_panel]
        else:
            visible = self._local_tabs
        for panel in visible:
            self.tabs.setTabVisible(self.tabs.indexOf(panel), True)
        if self.tabs.currentWidget() not in visible:
            self.tabs.setCurrentWidget(visible[0])
        for index in range(self.tabs.count()):
            if self.tabs.widget(index) not in visible:
                self.tabs.setTabVisible(index, False)

    def show_section(self, key: str) -> None:
        if self._workspace is None:
            return
        self._section = "simulations" if key == "simulations" else "history"
        self.origin_bar.setVisible(self._section == "history")
        self._translate_sections()
        self._show_current_origin()

    def show_strategy_lab(self) -> None:
        self.show_section("simulations")
        self.tabs.setCurrentWidget(self.strategy_lab_tab)

    def _translate_sections(self) -> None:
        fr = self._language.locale == "fr_FR"
        tr = self._language.text
        if self._section == "simulations":
            self.title.setText("Simulations")
        else:
            self.title.setText("Historique" if fr else "History")
        self.origin_label.setText("&Origine" if fr else "&Source")
        self.origin.setItemText(0, "IG · compte sélectionné" if fr else "IG · selected account")
        self.origin.setItemText(1, "Simulation locale" if fr else "Local simulation")
        self.test_strategy.setText("Tester une stratégie" if fr else "Test a strategy")
        names = {
            self.ig_closed: tr("workspace.closed"),
            self.sent_orders: "Réponses IG au Scanner" if fr else "Scanner replies from IG",
            self.missed: tr("workspace.missed"),
            self.strategy_lab_tab: (
                "Tests de stratégie et rejeu" if fr else "Strategy tests & replay"
            ),
            self.optimization_panel: tr("tab.ai_optimization"),
        }
        if self._positions is not None:
            names[self._positions.paper_panel] = (
                "Positions simulées" if fr else "Simulated positions"
            )
            if self._positions.order_history_panel is not None:
                names[self._positions.order_history_panel] = (
                    "Activité du compte IG" if fr else "IG account activity"
                )
        if self._monitoring is not None:
            names[self._monitoring] = tr("tab.simulation_monitoring")
        for panel, title in names.items():
            self.tabs.setTabText(self.tabs.indexOf(panel), title)

    def _message_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        message = QtWidgets.QLabel()
        message.setAlignment(QtCore.Qt.AlignCenter)
        message.setWordWrap(True)
        layout.addWidget(message)
        self._messages.append(message)
        return panel

    def set_snapshot(self, snapshot: DashboardVM) -> None:
        self._snapshot = snapshot
        self._refresh()

    def set_paper_history(self, snapshot: PaperHistoryVM) -> None:
        self._paper_history = snapshot
        self._refresh_journal()

    def set_optimization(self, snapshot: OptimizationReviewVM) -> None:
        self._optimization = snapshot
        self._refresh_optimization()

    def set_research(self, snapshots: tuple[ResearchExperimentVM, ...]) -> None:
        self._research = snapshots
        self._refresh_research()

    def retranslate_ui(self) -> None:
        self.title.setText(self._language.text("nav.history"))
        if self.strategy_lab is not None:
            self.strategy_lab.retranslate_ui()
        keys = PAGE_SPEC_BY_KEY["history"].tab_keys
        for index, key in enumerate(keys[:3] if self._workspace is not None else keys):
            self.tabs.setTabText(index, self._language.text(key))
        self.pnl_table.setHorizontalHeaderLabels(
            tuple(
                self._language.text(key)
                for key in (
                    "history.period",
                    "history.period_key",
                    "history.amount",
                    "history.events",
                )
            )
        )
        self.journal_scope.setText(self._language.text("history.journal_scope"))
        self.journal_filter.setPlaceholderText(
            self._language.text("history.journal_filter")
        )
        self.journal_table.setHorizontalHeaderLabels(
            tuple(
                self._language.text(key)
                for key in (
                    "history.timestamp",
                    "history.event_type",
                    "history.instrument",
                    "history.correlation",
                    "history.pnl",
                    "history.pnl_status",
                )
            )
        )
        self.statistics_scope.setText(self._language.text("history.statistics_scope"))
        self.statistics_table.setHorizontalHeaderLabels(
            (
                self._language.text("history.metric"),
                self._language.text("history.value"),
            )
        )
        self.optimization_table.setHorizontalHeaderLabels(
            (
                self._language.text("optimization.evidence"),
                self._language.text("optimization.value"),
            )
        )
        self.strategy_lab_table.setHorizontalHeaderLabels(
            (
                "Expérience",
                "Stratégie",
                "Dataset",
                "Rejeu",
                "Partition",
                "Statut",
                "Trades",
                "Esp. R",
                "PF",
                "DD / incertitudes",
            ) if self._language.locale == "fr_FR" else (
                "Experiment", "Strategy", "Dataset", "Replay", "Partition", "Status",
                "Trades", "Expected R", "PF", "DD / uncertainties",
            )
        )
        if self._workspace is not None:
            self._translate_sections()
            for ledger in (self.ig_closed, self.sent_orders, self.missed):
                ledger.retranslate_ui()
        self._refresh()
        self._refresh_journal()
        self._refresh_optimization()
        self._refresh_research()

    def _amount(self, amount: Decimal) -> str:
        return format_money(amount, decimal_point="," if self._language.locale == "fr_FR" else ".")

    def _refresh(self) -> None:
        snapshot = self._snapshot
        totals = () if snapshot is None else snapshot.realized_pnl
        self.pnl_scope.setText(self._language.text("history.pnl_scope"))
        self.pnl_table.setRowCount(len(totals))
        for row_index, total in enumerate(totals):
            values = (
                total.period.value.upper(),
                total.period_key,
                f"{self._amount(total.amount.value)} {total.amount.currency}"
                if total.amount.value is not None else "N/A",
                str(total.event_count),
            )
            for column, value in enumerate(values):
                self.pnl_table.setItem(row_index, column, QtWidgets.QTableWidgetItem(value))
        self._refresh_statistics()

    def _refresh_statistics(self) -> None:
        snapshot = self._snapshot
        values: tuple[tuple[str, str], ...] = ()
        if snapshot is not None and snapshot.win_rate is not None:
            profit_factor = (
                str(snapshot.profit_factor)
                if snapshot.profit_factor is not None
                else "N/A"
            )
            drawdown = (
                f"{self._amount(snapshot.drawdown.value)} {snapshot.drawdown.currency}"
                if snapshot.drawdown is not None
                and snapshot.drawdown.value is not None
                else "N/A"
            )
            values = (
                (
                    self._language.text("history.win_rate"),
                    f"{snapshot.win_rate * 100:.2f}%",
                ),
                (self._language.text("history.profit_factor"), profit_factor),
                (self._language.text("history.drawdown"), drawdown),
            )
        self.statistics_table.setRowCount(len(values))
        for row, (metric, value) in enumerate(values):
            self.statistics_table.setItem(row, 0, QtWidgets.QTableWidgetItem(metric))
            self.statistics_table.setItem(row, 1, QtWidgets.QTableWidgetItem(value))

    def _refresh_journal(self) -> None:
        rows = () if self._paper_history is None else self._paper_history.rows
        self.journal_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            pnl = (
                f"{self._amount(row.pnl_amount)} {row.pnl_currency}"
                if row.pnl_amount is not None and row.pnl_currency is not None
                else "N/A"
            )
            values = (
                row.timestamp_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
                _simulation_label(row.event_type),
                row.instrument_id or "N/A",
                row.correlation_id,
                pnl,
                row.pnl_status.value.upper(),
            )
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                item.setData(QtCore.Qt.UserRole, row.event_id)
                if column == 0:
                    item.setToolTip(row.timestamp_utc.strftime("%Y-%m-%d %H:%M:%S UTC"))
                self.journal_table.setItem(row_index, column, item)
        self._apply_journal_filter(self.journal_filter.text())

    def _refresh_optimization(self) -> None:
        snapshot = self._optimization
        if snapshot is None:
            self.optimization_status.setText(self._language.text("history.ai_unavailable"))
            self.optimization_scope.setToolTip("")
            self.optimization_scope.setText(self._language.text("optimization.safety"))
            self.optimization_table.setRowCount(0)
            return
        self.optimization_status.setText(
            self._language.text("optimization.status.insufficient").format(
                count=snapshot.trade_count
            )
        )
        self.optimization_scope.setToolTip(
            snapshot.generated_at_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
        )
        self.optimization_scope.setText(
            self._language.text("optimization.scope_summary").format(
                scope=self._language.text("optimization.closed_trades_scope"),
                timestamp=snapshot.generated_at_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
            )
        )
        rows = [
            (
                self._language.text("optimization.closed_trades"),
                str(snapshot.trade_count),
            ),
            (
                self._language.text("optimization.currencies"),
                ", ".join(snapshot.currencies) or "N/A",
            ),
            (
                self._language.text("optimization.dataset_version"),
                snapshot.dataset_version or "N/A",
            ),
            (
                self._language.text("optimization.external_ai"),
                self._language.text("optimization.not_authorized"),
            ),
            (
                self._language.text("optimization.proposals"),
                str(len(snapshot.proposals)),
            ),
        ]
        rows.extend(
            (
                self._language.text("optimization.blocker"),
                self._language.text(f"optimization.reason.{reason}"),
            )
            for reason in snapshot.reason_codes
        )
        self.optimization_table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self.optimization_table.setItem(
                    row,
                    column,
                    QtWidgets.QTableWidgetItem(value),
                )

    def _refresh_research(self) -> None:
        empty = "aucune" if self._language.locale == "fr_FR" else "none"
        self.strategy_lab_summary.setText(
            self._language.text("lab.saved_results").format(count=len(self._research))
        )
        self.strategy_lab_table.setVisible(bool(self._research) or self.strategy_lab is None)
        self.strategy_lab_table.setRowCount(len(self._research))
        for row, snapshot in enumerate(self._research):
            values = (
                snapshot.experiment_id,
                snapshot.strategy_id,
                snapshot.dataset_version,
                snapshot.replay_mode,
                snapshot.partition_label,
                snapshot.candidate_status,
                str(snapshot.trade_count),
                format(snapshot.expectancy_r, "f"),
                (
                    format(snapshot.profit_factor, "f")
                    if snapshot.profit_factor is not None
                    else "N/A"
                ),
                f"{self._amount(snapshot.max_drawdown)} · "
                f"{', '.join(snapshot.uncertainty_codes) or empty}",
            )
            for column, value in enumerate(values):
                self.strategy_lab_table.setItem(
                    row,
                    column,
                    QtWidgets.QTableWidgetItem(value),
                )

    @QtCore.pyqtSlot(str)
    def _apply_journal_filter(self, text: str) -> None:
        query = text.strip().casefold()
        for row in range(self.journal_table.rowCount()):
            haystack = " ".join(
                self.journal_table.item(row, column).text()
                for column in range(self.journal_table.columnCount())
                if self.journal_table.item(row, column) is not None
            ).casefold()
            self.journal_table.setRowHidden(row, bool(query and query not in haystack))


def _simulation_label(value: str) -> str:
    return (
        value.replace("PAPER_", "SIMULATION_")
        .replace("PAPER-", "SIMULATION-")
        .replace("Paper", "simulation")
    )
