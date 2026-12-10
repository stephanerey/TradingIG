"""Read-only inspection of the local simulation journal."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from html import escape

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.dashboard import DashboardVM, PositionRowVM
from trading_ig_assistant.app.projections.paper_history import PaperHistoryVM, PaperJournalRowVM
from trading_ig_assistant.app.projections.research_dashboard import (
    PositionReviewVM,
    ProposalWatchVM,
    ResearchDashboardVM,
)
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationRow,
    ScannerObservationState,
)
from trading_ig_assistant.domain.journal import PnlStatus
from trading_ig_assistant.domain.proposal_close_audit import ProposalCloseAudit
from trading_ig_assistant.domain.proposal_lifecycle import ProposalState
from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit
from trading_ig_assistant.domain.proposal_scanner_audit import (
    ScannerProposalReviewAudit,
    ScannerProposalReviewStep,
)
from trading_ig_assistant.domain.risk import RiskRejectionReason
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.models.scanner_ticket_status import (
    ScannerTicketStatus,
    ScannerTicketTransition,
)
from trading_ig_assistant.utils.money import format_money

_UNKNOWN = "—"
_STATE_FILTERS = {
    "watching": frozenset({"detected", "watching", "qualified", "approved", "submitted"}),
    "executed": frozenset({"executed", "closed"}),
    "refused": frozenset({"blocked", "rejected", "failed"}),
    "withdrawn": frozenset({"cancelled"}),
    "expired": frozenset({"expired"}),
    "previous_review": frozenset({"previous_review"}),
}
_TICKET_PRIORITY = {"ready": 0, "waiting": 1, "blocked": 2}
_UNSCHEDULED = datetime.max.replace(tzinfo=UTC)
_STATES = frozenset(state.value for state in ProposalState)
_REASONS = frozenset(reason.value for reason in RiskRejectionReason) | {
    "reward_risk_below_minimum",
    "local_simulation_proposal_detected",
    "risk_inputs_attested",
    "risk_rejected",
    "local_simulation_confirmed",
    "local_paper_broker_submission",
    "local_simulation_fill_confirmed",
    "local_simulation_position_closed",
    "scanner_ticket_withdrawn",
    "scanner_ticket_expired",
}
_PROPOSAL_COLUMNS = ("product", "strategy", "state", "reason", "updated_utc", "valid_utc")
_POSITION_COLUMNS = (
    "product",
    "state",
    "direction",
    "quantity",
    "entry",
    "mark",
    "protection",
    "pnl",
)
_SCANNER_COLUMNS = ("market", "signal", "technical", "reason")
_SCANNER_TICKET_COLUMNS = ("product", "direction", "state", "reason", "deadline_utc")
_TICKET_HISTORY_COLUMNS = ("ticket_decided_utc", "state", "reason", "deadline_utc")
_SCANNER_SIGNAL_REASONS = frozenset(
    {
        "breakout_confirmed",
        "breakout_too_extended",
        "event_price_and_context_confirmed",
        "no_confirmed_breakout",
        "no_pullback_zone",
        "pullback_confirmed",
        "technical_consensus_divergent",
        "trend_confirmed",
        "trend_not_aligned",
    }
)
_SCANNER_BLOCKING_REASONS = (
    "component_veto",
    "missing_context",
    "execution_cost_input_missing",
    "below_watch_threshold",
)
_SCANNER_CONTEXT_REASONS = frozenset(
    {
        "CALENDAR_COVERAGE_UNKNOWN",
        "NEWS_CONTRADICTORY",
        "NEWS_EVIDENCE_UNKNOWN",
        "NEWS_NEUTRAL",
        "NEWS_CONFIRMS_TECHNICAL",
        "NEWS_OPPOSES_TECHNICAL",
    }
)
_ARCHIVED_REVIEW_REASONS = {
    "CALENDAR_HOLD": "monitor.tickets.calendar_hold",
    "SCANNER_FRESH_SIGNAL_REQUIRED": "watchlist.scanner_proposal.scanner_fresh_signal_required",
    "SCANNER_SIGNAL_CHANGED": "monitor.review.signal_changed",
    "SCANNER_LEVELS_UNAVAILABLE": "watchlist.scanner_proposal.scanner_levels_unavailable",
    "SCANNER_TICKET_UNAVAILABLE": "monitor.review.ticket_unavailable",
    "CATALOGUE_QUOTE_UNAVAILABLE": "monitor.review.quote_unavailable",
    "POST_ANNOUNCEMENT_QUOTE_REQUIRED": "watchlist.scanner_proposal.post_announcement_quote",
    "TICKET_VALIDATION_BLOCKED": "monitor.review.validation_blocked",
    "SCANNER_PRICE_CHECK_REQUIRED": "monitor.review.price_check_required",
    "SCANNER_READY": "monitor.review.checks_passed",
}
_TICKET_QUOTE_REASONS = frozenset(
    {
        "BID_OFFER_INVALID",
        "BID_OFFER_UNAVAILABLE",
        "BROKER_DELAYED",
        "EXACT_PRODUCT_BINDING_REQUIRED",
        "IG_ACCOUNT_REQUIRED",
        "IG_ENVIRONMENT_REQUIRED",
        "LIVE_QUOTE_REQUIRED",
        "LIVE_QUOTE_STALE",
        "MARKET_NOT_CONFIRMED_TRADEABLE",
        "PRODUCT_CURRENCY_UNAVAILABLE",
        "PRODUCT_TYPE_UNKNOWN",
    }
)


@dataclass(frozen=True)
class _TableRow:
    row_id: str
    proposal_id: str | None
    cells: tuple[str, ...]
    details: str | None = None


class _MonitoringTableModel(QtCore.QAbstractTableModel):
    def __init__(self, language: LanguageManager, columns: tuple[str, ...]) -> None:
        super().__init__()
        self._language = language
        self._columns = columns
        self.rows: tuple[_TableRow, ...] = ()

    def rowCount(self, parent: QtCore.QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QtCore.QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self._columns)

    def headerData(self, section, orientation, role=QtCore.Qt.DisplayRole):
        if (
            role == QtCore.Qt.DisplayRole
            and orientation == QtCore.Qt.Horizontal
            and 0 <= section < len(self._columns)
        ):
            return self._language.text(f"monitor.column.{self._columns[section]}")
        return None

    def data(self, index, role=QtCore.Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        row = self.rows[index.row()]
        if role == QtCore.Qt.UserRole:
            return row.row_id
        if role == QtCore.Qt.UserRole + 1:
            return row.proposal_id
        if role == QtCore.Qt.ToolTipRole and row.details is not None:
            return "<qt>" + escape(row.details).replace("\n", "<br>") + "</qt>"
        if role == QtCore.Qt.AccessibleDescriptionRole:
            return row.details
        if role in {QtCore.Qt.DisplayRole, QtCore.Qt.ToolTipRole}:
            return row.cells[index.column()]
        return None

    def set_rows(self, rows: tuple[_TableRow, ...]) -> None:
        if rows == self.rows:
            return
        if tuple((row.row_id, row.proposal_id) for row in rows) == tuple(
            (row.row_id, row.proposal_id) for row in self.rows
        ):
            old, self.rows = self.rows, rows
            for index, (previous, current) in enumerate(zip(old, rows, strict=True)):
                if previous != current:
                    self.dataChanged.emit(
                        self.index(index, 0), self.index(index, len(self._columns) - 1)
                    )
            return
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def retranslate_ui(self) -> None:
        self.headerDataChanged.emit(QtCore.Qt.Horizontal, 0, len(self._columns) - 1)


class SimulationMonitoringPanel(QtWidgets.QWidget):
    scanner_ticket_requested = QtCore.pyqtSignal(str)

    def __init__(self, language: LanguageManager) -> None:
        super().__init__()
        self._language = language
        self._snapshot: ResearchDashboardVM | None = None
        self._scanner_observations: tuple[ScannerObservationRow, ...] = ()
        self._scanner_tickets: tuple[ScannerTicketStatus, ...] = ()
        self._ticket_detail_epic: str | None = None
        self._open_positions: dict[tuple[str, str, str], list[PositionRowVM]] = {}
        self._close_events: dict[tuple[str, str], list[PaperJournalRowVM]] = {}
        self._selected_proposal_id: str | None = None

        layout = QtWidgets.QVBoxLayout(self)
        self.open_scanner_ticket_button = QtWidgets.QToolButton()
        self.open_scanner_ticket_button.setObjectName("openScannerTicket")
        self.open_scanner_ticket_button.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.open_scanner_ticket_button.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        self._scanner_ticket_model = _MonitoringTableModel(language, _SCANNER_TICKET_COLUMNS)
        self._ticket_heading, self.scanner_ticket_table, ticket_panel = self._table(
            self._scanner_ticket_model, action=self.open_scanner_ticket_button
        )
        self.scanner_ticket_table.setObjectName("scannerTickets")
        self.scanner_ticket_table.verticalHeader().setDefaultSectionSize(22)
        ticket_header = self.scanner_ticket_table.horizontalHeader()
        ticket_header.setFixedHeight(24)
        for column, width in ((0, 205), (1, 60), (2, 128), (4, 154)):
            ticket_header.resizeSection(column, width)
        ticket_header.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        self.scanner_ticket_status = QtWidgets.QLabel()
        self.scanner_ticket_status.setObjectName("scannerTicketsStatus")
        self.scanner_ticket_status.setWordWrap(True)
        self.scanner_ticket_status.setProperty("role", "muted")
        ticket_panel.layout().addWidget(self.scanner_ticket_status)
        self.scanner_ticket_table.doubleClicked.connect(self._request_scanner_ticket)
        self.open_scanner_ticket_button.clicked.connect(self._open_selected_scanner_ticket)

        self._ticket_history_model = _MonitoringTableModel(language, _TICKET_HISTORY_COLUMNS)
        self._ticket_history_heading, self.scanner_ticket_history_table, self._ticket_details = (
            self._table(self._ticket_history_model)
        )
        history_table = self.scanner_ticket_history_table
        history_table.setObjectName("scannerTicketHistory")
        history_table.verticalHeader().setDefaultSectionSize(20)
        history_header = history_table.horizontalHeader()
        history_header.setFixedHeight(24)
        for column, width in ((0, 149), (1, 128), (3, 154)):
            history_header.resizeSection(column, width)
        history_header.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        self.scanner_ticket_risk = QtWidgets.QLabel()
        self.scanner_ticket_risk.setObjectName("scannerTicketRisk")
        self.scanner_ticket_risk.setTextFormat(QtCore.Qt.PlainText)
        self.scanner_ticket_risk.setWordWrap(True)
        self.scanner_ticket_risk.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred
        )
        self._ticket_details.layout().insertWidget(0, self.scanner_ticket_risk)
        ticket_panel.layout().addWidget(self._ticket_details)
        self.scanner_ticket_table.selectionModel().currentRowChanged.connect(
            self._refresh_scanner_ticket_details
        )
        layout.addWidget(ticket_panel)

        self._scanner_model = _MonitoringTableModel(language, _SCANNER_COLUMNS)
        self._scanner_heading, self.scanner_table, scanner_panel = self._table(self._scanner_model)
        self.scanner_table.setObjectName("scannerObservations")
        self.scanner_table.verticalHeader().setDefaultSectionSize(20)
        scanner_header = self.scanner_table.horizontalHeader()
        scanner_header.setFixedHeight(24)
        for column, width in enumerate((126, 118, 78)):
            scanner_header.resizeSection(column, width)
        scanner_header.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        self.scanner_status = QtWidgets.QLabel()
        self.scanner_status.setWordWrap(True)
        self.scanner_status.setTextFormat(QtCore.Qt.PlainText)
        self.scanner_status.setProperty("role", "muted")
        self.scanner_table.selectionModel().currentRowChanged.connect(self._refresh_scanner_stage)
        scanner_panel.layout().addWidget(self.scanner_status)
        layout.addWidget(scanner_panel)

        self.summary_label = QtWidgets.QLabel()
        self.summary_label.setWordWrap(True)
        self.summary_label.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred
        )
        layout.addWidget(self.summary_label)

        self._journal_filters = QtWidgets.QWidget()
        filters = QtWidgets.QHBoxLayout(self._journal_filters)
        filters.setContentsMargins(0, 0, 0, 0)
        self.status_filter = QtWidgets.QComboBox()
        self.instrument_filter = QtWidgets.QComboBox()
        self.strategy_filter = QtWidgets.QComboBox()
        self.period_filter = QtWidgets.QComboBox()
        self._filters = {
            "state": self.status_filter,
            "product": self.instrument_filter,
            "strategy": self.strategy_filter,
            "period": self.period_filter,
        }
        self._filter_labels = {}
        for field, combo in self._filters.items():
            label = QtWidgets.QLabel()
            label.setBuddy(combo)
            self._filter_labels[field] = label
            combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            filters.addWidget(label)
            filters.addWidget(combo, 1)
            combo.currentIndexChanged.connect(self._refresh_proposals)
        layout.addWidget(self._journal_filters)

        self._proposal_model = _MonitoringTableModel(language, _PROPOSAL_COLUMNS)
        self._position_model = _MonitoringTableModel(language, _POSITION_COLUMNS)
        self._proposals_heading, self.proposal_table, proposals = self._table(self._proposal_model)
        self._positions_heading, self.position_table, positions = self._table(self._position_model)
        self._positions_panel = positions
        for section in (proposals, positions):
            section.setMinimumHeight(112)
        for table in (self.proposal_table, self.position_table):
            table.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Ignored)
            table.setMinimumHeight(72)
            table.horizontalHeader().setFixedHeight(26)
        proposal_header = self.proposal_table.horizontalHeader()
        for column, width in enumerate((126, 105, 148, 130, 123, 123)):
            proposal_header.resizeSection(column, width)
        proposal_header.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        position_header = self.position_table.horizontalHeader()
        for column, width in enumerate((126, 122, 54, 60, 64, 76, 104, 120)):
            position_header.resizeSection(column, width)
        position_header.setSectionResizeMode(7, QtWidgets.QHeaderView.Stretch)
        self.proposal_table.selectionModel().currentRowChanged.connect(self._proposal_selected)
        self.position_table.selectionModel().currentRowChanged.connect(self._position_selected)
        self.position_table.clicked.connect(self._position_selected)

        self._detail_heading = QtWidgets.QLabel()
        self.detail_text = QtWidgets.QPlainTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Ignored
        )
        self.detail_text.setMinimumHeight(52)
        details = QtWidgets.QWidget()
        details.setMinimumHeight(84)
        details_layout = QtWidgets.QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addWidget(self._detail_heading)
        details_layout.addWidget(self.detail_text, stretch=1)
        self._journal = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self._journal.addWidget(proposals)
        self._journal.addWidget(positions)
        self._journal.addWidget(details)
        self._journal.setChildrenCollapsible(False)
        self._journal.setSizes((130, 112, 220))
        self._journal_scroll = QtWidgets.QScrollArea()
        self._journal_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self._journal_scroll.setWidgetResizable(True)
        self._journal_scroll.setWidget(self._journal)
        self._journal_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self._journal_scroll.setMinimumHeight(44)
        layout.addWidget(self._journal_scroll, stretch=1)
        self._empty_journal_space = QtWidgets.QWidget()
        layout.addWidget(self._empty_journal_space, stretch=1)

    @staticmethod
    def _table(model: _MonitoringTableModel, *, action: QtWidgets.QAbstractButton | None = None):
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        heading = QtWidgets.QLabel()
        table = QtWidgets.QTableView()
        table.setModel(model)
        table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Fixed)
        table.verticalHeader().setDefaultSectionSize(26)
        if action is None:
            layout.addWidget(heading)
        else:
            toolbar = QtWidgets.QHBoxLayout()
            toolbar.addWidget(heading, stretch=1)
            toolbar.addWidget(action)
            layout.addLayout(toolbar)
        layout.addWidget(table, stretch=1)
        return heading, table, panel

    def set_research(self, snapshot: ResearchDashboardVM | None) -> None:
        self._snapshot = snapshot
        if not any(
            proposal.proposal_id == self._selected_proposal_id
            for proposal in self._available_proposals()
        ):
            self._selected_proposal_id = None
        self._refresh_filter_options()
        self._refresh_proposals()
        self._refresh_positions()

    def set_scanner_observations(self, rows: tuple[ScannerObservationRow, ...]) -> None:
        if rows == self._scanner_observations:
            return
        self._scanner_observations = rows
        self._refresh_scanner_observations()

    def set_scanner_tickets(self, rows: tuple[ScannerTicketStatus, ...]) -> None:
        if rows != self._scanner_tickets:
            previous = {row.draft_id for row in self._scanner_tickets}
            self._scanner_tickets = rows
            self._refresh_scanner_tickets()
            if self._snapshot and self._snapshot.scanner_draft_observations and (
                previous != {row.draft_id for row in rows}
            ):
                self._refresh_filter_options()
                self._refresh_proposals()

    def set_dashboard(self, snapshot: DashboardVM) -> None:
        positions = defaultdict(list)
        for row in snapshot.open_positions:
            if row.intent_id is not None:
                positions[row.position_id, row.intent_id, row.product_id].append(row)
        self._open_positions = positions
        self._refresh_positions()

    def set_paper_history(self, snapshot: PaperHistoryVM) -> None:
        closes = defaultdict(list)
        for row in snapshot.rows:
            if row.event_type == "PAPER_POSITION_CLOSED" and row.instrument_id is not None:
                closes[row.correlation_id, row.instrument_id].append(row)
        self._close_events = closes
        self._refresh_positions()

    def retranslate_ui(self) -> None:
        tr = self._language.text
        self._ticket_heading.setText(tr("monitor.tickets.heading"))
        self.scanner_ticket_table.setAccessibleName(tr("monitor.tickets.heading"))
        self.scanner_ticket_history_table.setAccessibleName(tr("monitor.tickets.history_name"))
        self.scanner_ticket_status.setText(tr("monitor.tickets.empty"))
        self.open_scanner_ticket_button.setText(tr("monitor.tickets.open"))
        self.open_scanner_ticket_button.setToolTip(tr("monitor.tickets.open_tooltip"))
        self._scanner_heading.setText(tr("monitor.scanner.heading"))
        self.scanner_table.setAccessibleName(tr("monitor.scanner.heading"))
        self._proposals_heading.setText(tr("monitor.proposals"))
        self._positions_heading.setText(tr("monitor.positions"))
        self._detail_heading.setText(tr("monitor.transitions"))
        for field, label in self._filter_labels.items():
            label.setText(tr(f"monitor.filter.{field}"))
        for model in (
            self._scanner_ticket_model,
            self._ticket_history_model,
            self._scanner_model,
            self._proposal_model,
            self._position_model,
        ):
            model.retranslate_ui()
        self._refresh_scanner_tickets()
        self._refresh_scanner_observations()
        self._refresh_filter_options()
        self._refresh_proposals()
        self._refresh_positions()

    def _refresh_scanner_tickets(self) -> None:
        rows = sorted(
            self._scanner_tickets,
            key=lambda row: (
                _TICKET_PRIORITY[row.state], row.hold_until_utc or _UNSCHEDULED,
                row.instrument.casefold(), row.epic,
            ),
        )
        table = self.scanner_ticket_table
        previously_selected = table.currentIndex().data(QtCore.Qt.UserRole)
        with QtCore.QSignalBlocker(table.selectionModel()):
            self._scanner_ticket_model.set_rows(
                tuple(self._scanner_ticket_row(row) for row in rows)
            )
            if rows:
                selected = next(
                    (index for index, row in enumerate(rows) if row.epic == previously_selected), 0
                )
                if selected != table.currentIndex().row():
                    table.selectRow(selected)
        row_height = table.verticalHeader().defaultSectionSize()
        viewport_height = table.horizontalHeader().height() + min(4, len(rows)) * row_height + 2
        if table.maximumHeight() != viewport_height:
            table.setFixedHeight(viewport_height)
        table.setVisible(bool(rows))
        self.scanner_ticket_status.setVisible(not rows)
        self.open_scanner_ticket_button.setVisible(bool(rows))
        self._refresh_scanner_ticket_details()

    def _scanner_ticket_row(self, row: ScannerTicketStatus) -> _TableRow:
        tr = self._language.text
        instrument = row.epic if row.instrument == row.epic else f"{row.epic} · {row.instrument}"
        side = tr(f"monitor.direction.{row.side}")
        state = tr(f"monitor.tickets.state.{row.state}")
        reason = row.reason or (
            tr("monitor.tickets.reevaluated") if row.reevaluated else _UNKNOWN
        )
        details = [instrument, f"{side} · {state}"]
        if row.reason:
            details.append(row.reason)
        if row.reevaluated:
            details.append(tr("monitor.tickets.reevaluated"))

        time_cell, time_detail = self._ticket_deadline(row)
        if time_detail:
            details.append(time_detail)
        return _TableRow(
            row.epic, None, (instrument, side, state, reason, time_cell), "\n".join(details)
        )

    def _ticket_deadline(
        self, row: ScannerTicketStatus | ScannerTicketTransition | ScannerProposalReviewStep
    ) -> tuple[str, str]:
        if row.state == "waiting":
            deadline, kind = row.hold_until_utc, "resume"
        else:
            deadline = row.valid_until_utc if row.state == "ready" else None
            kind = "valid"
        if deadline is None:
            return _UNKNOWN, ""
        tr = self._language.text
        label = tr(f"monitor.tickets.{kind}")
        return (
            label.format(time=deadline.strftime(tr("monitor.tickets.short_time"))),
            label.format(time=f"{_time(deadline)} UTC"),
        )

    def _refresh_scanner_ticket_details(self) -> None:
        epic = self.scanner_ticket_table.currentIndex().data(QtCore.Qt.UserRole)
        selected = next((ticket for ticket in self._scanner_tickets if ticket.epic == epic), None)
        changes = selected.transitions if selected is not None else ()
        audit = selected.risk_audit if selected is not None else None
        risk = " · ".join(line.strip() for line in self._risk_lines(audit))
        if risk != self.scanner_ticket_risk.text():
            self.scanner_ticket_risk.setText(risk)
        history = tuple(
            self._scanner_ticket_history_row(index, transition)
            for index, transition in reversed(tuple(enumerate(changes)))
        )
        self._ticket_history_model.set_rows(history)
        table = self.scanner_ticket_history_table
        if epic != self._ticket_detail_epic:
            self._ticket_detail_epic = epic
            table.scrollToTop()
        height = (
            table.horizontalHeader().height()
            + min(2, len(history)) * table.verticalHeader().defaultSectionSize()
            + 2
        )
        if height != table.maximumHeight():
            table.setFixedHeight(height)
        tr = self._language.text
        heading = tr("monitor.tickets.history").format(epic=epic) if epic else ""
        if heading != self._ticket_history_heading.text():
            self._ticket_history_heading.setText(heading)
        self._ticket_details.setVisible(bool(history or risk))
        self.scanner_ticket_risk.setVisible(bool(risk))
        self._ticket_history_heading.setVisible(bool(history))
        table.setVisible(bool(history))

    def _scanner_ticket_history_row(
        self, index: int, transition: ScannerTicketTransition
    ) -> _TableRow:
        tr = self._language.text
        timestamp = _time(transition.at_utc)
        state = tr(f"monitor.tickets.state.{transition.state}")
        reason = transition.reason or (
            tr("monitor.tickets.reevaluated") if transition.reevaluated else _UNKNOWN
        )
        deadline, time_detail = self._ticket_deadline(transition)
        notes = [f"{timestamp} UTC · {state}", reason]
        if time_detail:
            notes.append(time_detail)
        notes.extend(line.strip() for line in self._risk_lines(transition.risk_audit))
        return _TableRow(
            f"{transition.at_utc.isoformat()}:{index}",
            None,
            (timestamp, state, reason, deadline),
            "\n".join(notes),
        )

    def _open_selected_scanner_ticket(self) -> None:
        self._request_scanner_ticket(self.scanner_ticket_table.currentIndex())

    def _request_scanner_ticket(self, index: QtCore.QModelIndex) -> None:
        epic = index.data(QtCore.Qt.UserRole)
        if epic and index.model() is self._scanner_ticket_model:
            self.scanner_ticket_requested.emit(epic)

    def _refresh_scanner_observations(self) -> None:
        rows = self._scanner_observations
        self._scanner_model.set_rows(tuple(self._scanner_table_row(row) for row in rows))
        table = self.scanner_table
        row_height = table.verticalHeader().defaultSectionSize()
        table_height = table.horizontalHeader().height() + len(rows) * row_height + 2
        if table.maximumHeight() != table_height:
            table.setFixedHeight(table_height)
        table.setVisible(bool(rows))
        self._refresh_scanner_stage()

    def _refresh_scanner_stage(self) -> None:
        tr = self._language.text
        rows = self._scanner_observations
        index = self.scanner_table.currentIndex().row()
        if not rows:
            message = tr("monitor.scanner.empty")
        elif 0 <= index < len(rows):
            row = rows[index]
            stage = "\n".join((*self._scanner_context_lines(row), self._scanner_stage(row)))
            message = tr("monitor.scanner.stage_summary").format(
                market=row.name, stage=stage, reason=self._scanner_reason(row)
            )
        else:
            message = ""
        if message != self.scanner_status.text():
            self.scanner_status.setText(message)
        self.scanner_status.setVisible(bool(message))

    def _scanner_stage(self, row: ScannerObservationRow) -> str:
        tr = self._language.text
        if row.state is ScannerObservationState.CANDIDATE:
            if row.context is not None and row.context.combined_direction.value == "wait":
                return tr("monitor.scanner.stage.candidate_wait")
            return tr("monitor.scanner.stage.candidate")
        if row.state is ScannerObservationState.WATCH:
            return tr("monitor.scanner.stage.watch")
        if row.state in {
            ScannerObservationState.EXPIRED,
            ScannerObservationState.CONFLICT,
            ScannerObservationState.RESTRICTED,
            ScannerObservationState.WAIT,
        }:
            return tr("monitor.scanner.stage.not_qualified")
        return tr("monitor.scanner.stage.waiting")

    def _scanner_table_row(self, row: ScannerObservationRow) -> _TableRow:
        tr = self._language.text
        label = tr(f"monitor.scanner.state.{row.state.value}")
        side = row.signal.side if row.signal is not None else None
        if side in {"buy", "sell"} and row.state in {
            ScannerObservationState.CANDIDATE,
            ScannerObservationState.WATCH,
        }:
            label = tr(f"monitor.scanner.{row.state.value}.{side}")
        reason = self._scanner_reason(row)
        score = _UNKNOWN if row.technical_score is None else f"{_number(row.technical_score)}/100"
        details = self._scanner_details(row, reason)
        context = row.context
        if context is not None:
            if context.calendar_reason == "CALENDAR_HOLD":
                reason = tr("monitor.scanner.context.hold_short")
            elif context.combined_direction.value == "wait":
                reason = tr("monitor.scanner.context.wait_short")
            elif context.news_reason == "NEWS_CONFIRMS_TECHNICAL":
                reason = tr("monitor.scanner.context.aligned_short")
        return _TableRow(row.underlying_id, None, (row.name, label, score, reason), details)

    def _scanner_reason(self, row: ScannerObservationRow) -> str:
        tr = self._language.text
        signal = row.signal
        if row.state is ScannerObservationState.UNAVAILABLE:
            for code in ("data_stale", "data_discontinuous"):
                if code.upper() in row.reason_codes:
                    return tr(f"monitor.scanner.reason.{code}")
        if row.state is ScannerObservationState.RESTRICTED or (
            row.state is ScannerObservationState.WAIT
            and signal is not None
            and signal.side in {"buy", "sell"}
        ):
            blockers = {code.lower() for code in row.reason_codes}
            for code in _SCANNER_BLOCKING_REASONS:
                if code in blockers:
                    return tr(f"monitor.scanner.reason.{code}")
            if any(code.startswith("missing_") for code in blockers):
                return tr("monitor.scanner.reason.missing_evidence")
            return tr("monitor.scanner.reason.restricted")

        if row.state in {
            ScannerObservationState.WAIT,
            ScannerObservationState.CANDIDATE,
        }:
            evidence = (*signal.reason_codes, *row.reason_codes) if signal else row.reason_codes
            for code in evidence:
                if code.lower() in _SCANNER_SIGNAL_REASONS:
                    return tr(f"monitor.scanner.reason.{code.lower()}")
        return tr(f"monitor.scanner.reason.{row.state.value}").format(
            observed=row.observed_candles, required=row.required_candles
        )

    def _scanner_details(self, row: ScannerObservationRow, reason: str) -> str:
        tr = self._language.text
        details = [f"{row.name} · {row.reference_epic}", reason, self._scanner_stage(row)]
        details.extend(self._scanner_context_lines(row))
        context = row.context
        if context is not None and context.assessment is not None:
            contribution = max(
                (proof for proof in context.assessment.evidence if proof.contribution),
                key=lambda proof: abs(proof.contribution or 0),
                default=None,
            )
            if contribution is not None:
                details.append(
                    tr("monitor.scanner.context.contribution").format(
                        title=contribution.item.title,
                        source=contribution.item.source,
                        count=contribution.contribution,
                    )
                )
        if row.evaluated_at_utc is not None:
            details.append(tr("monitor.scanner.evaluated").format(time=_time(row.evaluated_at_utc)))
        signal = row.signal
        if signal is not None:
            details.append(
                tr("monitor.scanner.detail").format(
                    strategy=signal.strategy_id,
                    instrument=signal.product_epic,
                    expiry=_time(signal.valid_until_utc),
                )
            )
            if signal.entry_low is not None and signal.entry_high is not None:
                details.append(
                    tr("monitor.scanner.levels").format(
                        low=_number(signal.entry_low),
                        high=_number(signal.entry_high),
                        stop=_number(signal.invalidation),
                        target=_number(signal.target),
                    )
                )
        return "\n".join(details)

    def _scanner_context_lines(self, row: ScannerObservationRow) -> tuple[str, ...]:
        context = row.context
        if context is None:
            return ()
        tr = self._language.text
        calendar = [
            tr("monitor.scanner.context.calendar").format(
                direction=tr(f"monitor.direction.{context.calendar_direction.value}")
            )
        ]
        score_detail = tr("monitor.scanner.context.news_unknown")
        assessment = context.assessment
        if assessment is not None:
            event = assessment.next_event
            if event is not None:
                if event.scheduled_at_utc is not None:
                    when = event.scheduled_at_utc.strftime("%Y-%m-%d %H:%M UTC")
                else:
                    when = event.scheduled_date.isoformat() if event.scheduled_date else _UNKNOWN
                calendar.append(
                    tr("sentiment.next_event").format(
                        title=event.title, date=when, source=event.source
                    )
                )
            until = assessment.hold_until_utc
            calendar.append(
                tr(f"sentiment.timing.{assessment.timing}").format(
                    until=until.strftime("%Y-%m-%d %H:%M UTC") if until else _UNKNOWN
                )
            )
            if assessment.score is not None:
                score = f"+{assessment.score}" if assessment.score > 0 else str(assessment.score)
                score_detail = " · ".join(
                    (
                        tr("sentiment.on_100").format(score=score),
                        tr(f"sentiment.bias.{assessment.bias.value}"),
                    )
                )
            if assessment.contradictory:
                score_detail += " · " + tr("sentiment.discordant")
        elif context.calendar_reason == "CALENDAR_COVERAGE_UNKNOWN":
            calendar.append(tr("sentiment.timing.unknown"))
        combined = context.combined_direction.value
        direction_key = (
            f"monitor.scanner.watch.{combined}"
            if row.state is ScannerObservationState.WATCH and combined in {"buy", "sell"}
            else f"monitor.direction.{combined}"
        )
        result = tr("monitor.scanner.context.result").format(
            technical=tr(f"monitor.direction.{context.technical_direction.value}"),
            direction=tr(direction_key),
        )
        if context.news_reason in _SCANNER_CONTEXT_REASONS:
            result += " · " + tr(f"monitor.scanner.context.reason.{context.news_reason.lower()}")
        return (
            result,
            " · ".join(calendar),
            tr("monitor.scanner.context.news").format(score=score_detail),
        )

    def _available_proposals(self) -> tuple[ProposalWatchVM, ...]:
        if self._snapshot is None:
            return ()
        active = {row.draft_id for row in self._scanner_tickets}
        previous = tuple(
            row for row in self._snapshot.scanner_draft_observations
            if row.proposal_id not in active
        )
        return (*self._snapshot.proposals, *previous)

    def _refresh_filter_options(self) -> None:
        tr = self._language.text
        proposals = self._available_proposals()
        instruments = sorted({item.instrument_id for item in proposals})
        strategies = sorted({item.strategy_id for item in proposals})
        self._set_options(
            self.status_filter,
            [(item, tr(f"monitor.status.{item}")) for item in ("all", *_STATE_FILTERS)],
        )
        self._set_options(
            self.instrument_filter,
            [(None, tr("monitor.all_products")), *((item, item) for item in instruments)],
        )
        self._set_options(
            self.strategy_filter,
            [
                (None, tr("monitor.all_strategies")),
                *((item, self._strategy(item)) for item in strategies),
            ],
        )
        self._set_options(
            self.period_filter,
            [(item, tr(f"monitor.period.{item}")) for item in ("all", "today", "7d")],
        )

    @staticmethod
    def _set_options(combo: QtWidgets.QComboBox, choices: list[tuple[str | None, str]]) -> None:
        if choices == [
            (combo.itemData(index), combo.itemText(index)) for index in range(combo.count())
        ]:
            return
        previous = combo.currentData()
        with QtCore.QSignalBlocker(combo):
            combo.clear()
            for key, label in choices:
                combo.addItem(label, key)
            combo.setCurrentIndex(max(0, combo.findData(previous)))

    def _refresh_proposals(self) -> None:
        snapshot = self._snapshot
        available = self._available_proposals()
        proposals = tuple(item for item in available if self._matches_filters(item))
        rows = tuple(
            _TableRow(
                item.proposal_id,
                item.proposal_id,
                (
                    item.instrument_id,
                    self._strategy(item.strategy_id),
                    self._state(item.state),
                    self._proposal_reason(item),
                    _time(item.updated_at_utc),
                    _UNKNOWN if item.state == "previous_review" else _time(item.expires_at_utc),
                ),
            )
            for item in proposals
        )
        with QtCore.QSignalBlocker(self.proposal_table.selectionModel()):
            self._proposal_model.set_rows(rows)
            if not any(row.proposal_id == self._selected_proposal_id for row in rows):
                self._selected_proposal_id = rows[0].proposal_id if rows else None
            self._select_proposal_row()

        tr = self._language.text
        if snapshot is None:
            summary = tr("monitor.unavailable")
        elif not available:
            summary = tr("monitor.empty")
        elif not snapshot.proposals:
            summary = tr("monitor.previous_review.summary").format(count=len(rows))
        else:
            today_utc = snapshot.generated_at_utc.date()
            today = tuple(
                item
                for item in snapshot.proposals
                if item.created_at_utc is not None
                and item.created_at_utc.date() == today_utc
            )
            qualified_today = {
                item.proposal_id
                for item in snapshot.decisions
                if item.decision == "qualified" and item.occurred_at_utc.date() == today_utc
            }
            summary = tr("monitor.summary").format(
                count=len(rows),
                total=len(available),
                today=len(today),
                qualified=len(qualified_today),
                blocked=sum(item.state == "blocked" for item in today),
                waiting=sum(
                    item.state in _STATE_FILTERS["watching"] and item.state != "qualified"
                    for item in today
                ),
                open=sum(position.state == "executed" for position in snapshot.positions),
            )
        self.summary_label.setText(summary)
        has_journal = snapshot is not None and bool(available or snapshot.positions)
        self._journal_filters.setVisible(has_journal)
        self._journal_scroll.setVisible(has_journal)
        self._empty_journal_space.setVisible(not has_journal)
        self._refresh_detail()

    def _proposal_reason(self, item: ProposalWatchVM) -> str:
        if item.state != "previous_review" or item.scanner_review_audit is None:
            return self._reasons(item.reason_codes)
        last = item.scanner_review_audit.steps[-1]
        reason = " · ".join(self._archived_review_reason(code) for code in last.reason_codes)
        return f"{reason} · {last.calendar_title}" if last.calendar_title else reason

    def _matches_filters(self, item: ProposalWatchVM) -> bool:
        states = _STATE_FILTERS.get(self.status_filter.currentData())
        instrument = self.instrument_filter.currentData()
        strategy = self.strategy_filter.currentData()
        if (
            (states is not None and item.state not in states)
            or (self.status_filter.currentData() == "withdrawn" and not item.scanner_unsubmitted)
            or (instrument is not None and item.instrument_id != instrument)
            or (strategy is not None and item.strategy_id != strategy)
        ):
            return False
        period = self.period_filter.currentData()
        if period == "all":
            return True
        if item.created_at_utc is None or self._snapshot is None:
            return False
        now = self._snapshot.generated_at_utc
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if period == "7d":
            start -= timedelta(days=6)
        return start <= item.created_at_utc <= now

    def _refresh_positions(self) -> None:
        positions = self._snapshot.positions if self._snapshot else ()
        only_previous_reviews = self._snapshot is not None and not self._snapshot.proposals
        self._positions_panel.setVisible(bool(positions) or not only_previous_reviews)
        self._position_model.set_rows(
            tuple(
                _TableRow(item.position_id, item.proposal_id, self._position_cells(item))
                for item in positions
            )
        )

    def _position_cells(self, item: PositionReviewVM) -> tuple[str, ...]:
        tr = self._language.text
        prefix = (item.instrument_id, self._state(item.state))
        if (audit := _archived_close(item)) is not None:
            separator = QtCore.QLocale(self._language.locale).decimalPoint()
            quantity, entry, exit_price, stop, target = (
                _number(value, decimal_point=separator)
                for value in (
                    audit.quantity, audit.entry_price, audit.close_price, audit.stop, audit.target
                )
            )
            return (
                *prefix,
                tr(f"monitor.direction.{audit.direction.value.lower()}"),
                quantity,
                entry,
                exit_price,
                f"{stop} / {target}",
                _pnl(audit.net_pnl, audit.currency, decimal_point=separator),
            )
        if item.order_intent_id is None:
            return (*prefix, *(_UNKNOWN,) * 6)
        if item.state == "executed":
            matched = self._open_positions.get(
                (item.position_id, item.order_intent_id, item.instrument_id), ()
            )
            if len(matched) == 1:
                row = matched[0]
                direction = row.direction.lower()
                return (
                    *prefix,
                    tr(f"monitor.direction.{direction}")
                    if direction in {"buy", "sell"}
                    else _UNKNOWN,
                    _number(row.quantity),
                    _number(row.entry_price.value),
                    _number(row.mark_price.value),
                    f"{_number(row.current_stop)} / {_number(row.target)}",
                    _pnl(row.net_pnl.value, row.net_pnl.currency, estimated=row.net_pnl.estimate),
                )
        if item.state == "closed":
            matched = self._close_events.get((item.order_intent_id, item.instrument_id), ())
            if len(matched) == 1 and matched[0].pnl_status is PnlStatus.REALIZED:
                row = matched[0]
                return (*prefix, *(_UNKNOWN,) * 5, _pnl(row.pnl_amount, row.pnl_currency))
        return (*prefix, *(_UNKNOWN,) * 6)

    def _select_proposal_row(self) -> None:
        for index, row in enumerate(self._proposal_model.rows):
            if row.proposal_id == self._selected_proposal_id:
                if self.proposal_table.currentIndex().row() != index:
                    self.proposal_table.selectRow(index)
                    self.proposal_table.scrollTo(self._proposal_model.index(index, 0))
                return
        self.proposal_table.selectionModel().clear()

    def _proposal_selected(
        self, current: QtCore.QModelIndex, _previous: QtCore.QModelIndex
    ) -> None:
        if current.isValid():
            self._selected_proposal_id = current.data(QtCore.Qt.UserRole)
            self._refresh_detail()

    def _position_selected(self, index: QtCore.QModelIndex, *_) -> None:
        if index.isValid():
            self._selected_proposal_id = index.data(QtCore.Qt.UserRole + 1)
            with QtCore.QSignalBlocker(self.proposal_table.selectionModel()):
                self._select_proposal_row()
            self._refresh_detail()

    def _refresh_detail(self) -> None:
        tr = self._language.text
        snapshot = self._snapshot
        proposal = (
            next(
                (
                    item
                    for item in self._available_proposals()
                    if item.proposal_id == self._selected_proposal_id
                ),
                None,
            )
            if snapshot
            else None
        )
        lines: list[str] = []
        if snapshot is not None and proposal is not None:
            previous_review = proposal.state == "previous_review"
            heading = "monitor.previous_review.detail" if previous_review else "monitor.detail"
            lines.extend(
                (
                    tr(heading).format(
                        product=proposal.instrument_id,
                        strategy=self._strategy(proposal.strategy_id),
                        detected=_time(proposal.created_at_utc),
                        expiry=_time(proposal.expires_at_utc),
                    ),
                    tr("monitor.reference").format(proposal=proposal.proposal_id),
                )
            )
            review = proposal.scanner_review_audit
            if review is not None:
                lines.extend(
                    self._archived_review_lines(review, unsubmitted=proposal.scanner_unsubmitted)
                )
                if previous_review:
                    lines.extend(("", tr("monitor.previous_review.resume")))
                else:
                    lines.extend(("", tr("monitor.review.lifecycle")))
            elif proposal.scanner_origin and proposal.signal_id:
                lines.append(tr("monitor.scanner_origin").format(signal=proposal.signal_id))
            lines.append("")
            for transition in reversed(snapshot.decisions):
                if transition.proposal_id != proposal.proposal_id:
                    continue
                reason = self._reasons(transition.reason_codes)
                codes = ", ".join(transition.reason_codes)
                state = self._state(transition.decision)
                lines.append(f"{_time(transition.occurred_at_utc)} · {state} · {reason}")
                if codes:
                    lines.append(f"    {codes}")
                lines.extend(self._risk_lines(transition.risk_audit))
                if transition.position_id:
                    lines.append(
                        tr("monitor.position_reference").format(position=transition.position_id)
                    )
            for position in snapshot.positions:
                if position.proposal_id != proposal.proposal_id:
                    continue
                if (audit := _archived_close(position)) is not None:
                    lines.extend(("", *self._close_lines(audit)))
        text = "\n".join(lines) if lines else tr("monitor.no_selection")
        if self.detail_text.toPlainText() != text:
            self.detail_text.setPlainText(text)

    def _archived_review_lines(
        self, audit: ScannerProposalReviewAudit, *, unsubmitted: bool,
    ) -> list[str]:
        tr = self._language.text
        signal_label = (
            "monitor.review.unsubmitted_signals" if unsubmitted else "monitor.review.signals"
        )
        lines = [
            tr(signal_label).format(
                initial=audit.initial_signal_id, final=audit.final_signal_id
            ),
            "",
            tr("monitor.review.unsubmitted_heading" if unsubmitted else "monitor.review.heading"),
        ]
        for step in audit.steps:
            state = tr(f"monitor.tickets.state.{step.state}")
            reasons = [self._archived_review_reason(code) for code in step.reason_codes]
            if step.reevaluated:
                reasons.append(tr("monitor.tickets.reevaluated"))
            if step.calendar_title:
                reasons.append(step.calendar_title)
            reason = " · ".join(dict.fromkeys(reasons)) or _UNKNOWN
            lines.append(f"{_time(step.at_utc)} · {state} · {reason}")
            _, deadline = self._ticket_deadline(step)
            if deadline:
                lines.append(f"    {deadline}")
            lines.extend(self._risk_lines(step.risk_audit))
        return lines

    def _archived_review_reason(self, code: str) -> str:
        tr = self._language.text
        if code.lower() in _REASONS:
            return tr(f"monitor.reason.{code.lower()}")
        upper = code.upper()
        if upper in _SCANNER_CONTEXT_REASONS:
            return tr(f"monitor.scanner.context.reason.{code.lower()}")
        if upper in _TICKET_QUOTE_REASONS:
            return tr(f"paper.ticket.reason.{upper}")
        return tr(_ARCHIVED_REVIEW_REASONS.get(upper, "monitor.review.unknown_reason"))

    def _close_lines(self, audit: ProposalCloseAudit) -> list[str]:
        tr = self._language.text
        separator = QtCore.QLocale(self._language.locale).decimalPoint()
        return [
            tr("monitor.close.summary").format(
                position=audit.position_id,
                reason=tr(f"monitor.close.reason.{audit.exit_reason.value}"),
                pnl=_pnl(audit.net_pnl, audit.currency, decimal_point=separator),
            ),
            tr("monitor.close.prices").format(
                quantity=_number(audit.quantity, decimal_point=separator),
                entry=_number(audit.entry_price, decimal_point=separator),
                exit=_number(audit.close_price, decimal_point=separator),
            ),
        ]

    def _risk_lines(self, audit: ProposalRiskAudit | None) -> list[str]:
        if audit is None:
            return []
        tr = self._language.text
        lines: list[str] = []
        if audit.estimated_loss is not None or audit.budget is not None:
            separator = QtCore.QLocale(self._language.locale).decimalPoint()
            lines.append(
                tr("monitor.risk_amounts").format(
                    loss=_money(audit.estimated_loss, audit.currency, decimal_point=separator),
                    budget=_money(audit.budget, audit.currency, decimal_point=separator),
                )
            )
        exposure = audit.exposure
        if exposure is not None:
            lines.append(
                tr("monitor.risk_capacity").format(
                    used=exposure.global_used,
                    limit=exposure.global_limit,
                    market_used=exposure.underlying_used,
                    market_limit=exposure.underlying_limit,
                )
            )
        return lines

    def _reasons(self, codes: tuple[str, ...]) -> str:
        tr = self._language.text
        return (
            ", ".join(
                dict.fromkeys(
                    tr(f"monitor.reason.{code.lower()}")
                    if code.lower() in _REASONS
                    else tr("monitor.other_reason")
                    for code in codes
                )
            )
            or _UNKNOWN
        )

    def _state(self, state: str) -> str:
        if state == "previous_review":
            return self._language.text("monitor.state.previous_review")
        return self._language.text(f"monitor.state.{state}") if state in _STATES else _UNKNOWN

    def _strategy(self, strategy: str) -> str:
        return (
            self._language.text("monitor.manual_strategy")
            if strategy == "manual-paper"
            else strategy
        )


def _time(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value is not None else _UNKNOWN


def _number(value: Decimal | None, *, decimal_point: str = ".") -> str:
    if value is None:
        return _UNKNOWN
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered.replace(".", decimal_point)


def _money(
    value: Decimal | None, currency: str | None, *, signed: bool = False, decimal_point: str = "."
) -> str:
    if value is None or not currency:
        return _UNKNOWN
    return f"{format_money(value, signed=signed, decimal_point=decimal_point)} {currency}"


def _pnl(
    value: Decimal | None,
    currency: str | None,
    *,
    estimated: bool = False,
    decimal_point: str = ".",
) -> str:
    rendered = _money(value, currency, signed=True, decimal_point=decimal_point)
    return f"≈ {rendered}" if estimated and rendered != _UNKNOWN else rendered


def _archived_close(item: PositionReviewVM) -> ProposalCloseAudit | None:
    audit = item.close_audit
    return (
        audit
        if item.state == "closed" and audit is not None and audit.position_id == item.position_id
        else None
    )
