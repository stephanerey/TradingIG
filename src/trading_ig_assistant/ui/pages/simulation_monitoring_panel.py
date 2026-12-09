"""Read-only inspection of the local simulation journal."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.dashboard import DashboardVM, PositionRowVM
from trading_ig_assistant.app.projections.paper_history import PaperHistoryVM, PaperJournalRowVM
from trading_ig_assistant.app.projections.research_dashboard import (
    PositionReviewVM,
    ProposalWatchVM,
    ResearchDashboardVM,
)
from trading_ig_assistant.domain.journal import PnlStatus
from trading_ig_assistant.domain.proposal_lifecycle import ProposalState
from trading_ig_assistant.domain.risk import RiskRejectionReason
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager

_UNKNOWN = "—"
_STATE_FILTERS = {
    "watching": frozenset({"detected", "watching", "qualified", "approved", "submitted"}),
    "executed": frozenset({"executed", "closed"}),
    "refused": frozenset({"blocked", "rejected", "failed"}),
    "expired": frozenset({"expired"}),
}
_STATES = frozenset(state.value for state in ProposalState)
_REASONS = frozenset(reason.value for reason in RiskRejectionReason) | {
    "local_simulation_proposal_detected",
    "risk_inputs_attested",
    "risk_rejected",
    "local_simulation_confirmed",
    "local_paper_broker_submission",
    "local_simulation_fill_confirmed",
    "local_simulation_position_closed",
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


@dataclass(frozen=True)
class _TableRow:
    row_id: str
    proposal_id: str
    cells: tuple[str, ...]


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
    def __init__(self, language: LanguageManager) -> None:
        super().__init__()
        self._language = language
        self._snapshot: ResearchDashboardVM | None = None
        self._open_positions: dict[tuple[str, str, str], list[PositionRowVM]] = {}
        self._close_events: dict[tuple[str, str], list[PaperJournalRowVM]] = {}
        self._selected_proposal_id: str | None = None

        layout = QtWidgets.QVBoxLayout(self)
        self.summary_label = QtWidgets.QLabel()
        self.summary_label.setWordWrap(True)
        self.summary_label.setSizePolicy(
            QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred
        )
        layout.addWidget(self.summary_label)

        filters = QtWidgets.QHBoxLayout()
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
        layout.addLayout(filters)

        self._proposal_model = _MonitoringTableModel(language, _PROPOSAL_COLUMNS)
        self._position_model = _MonitoringTableModel(language, _POSITION_COLUMNS)
        self._proposals_heading, self.proposal_table, proposals = self._table(self._proposal_model)
        self._positions_heading, self.position_table, positions = self._table(self._position_model)
        proposal_header = self.proposal_table.horizontalHeader()
        for column, width in enumerate((126, 105, 120, 130, 123, 123)):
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
        details = QtWidgets.QWidget()
        details_layout = QtWidgets.QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addWidget(self._detail_heading)
        details_layout.addWidget(self.detail_text)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        splitter.addWidget(proposals)
        splitter.addWidget(positions)
        splitter.addWidget(details)
        splitter.setChildrenCollapsible(False)
        splitter.setSizes((180, 130, 170))
        layout.addWidget(splitter, stretch=1)

    @staticmethod
    def _table(model: _MonitoringTableModel):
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
        layout.addWidget(heading)
        layout.addWidget(table)
        return heading, table, panel

    def set_research(self, snapshot: ResearchDashboardVM | None) -> None:
        self._snapshot = snapshot
        if snapshot is None or not any(
            proposal.proposal_id == self._selected_proposal_id for proposal in snapshot.proposals
        ):
            self._selected_proposal_id = None
        self._refresh_filter_options()
        self._refresh_proposals()
        self._refresh_positions()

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
        self._proposals_heading.setText(tr("monitor.proposals"))
        self._positions_heading.setText(tr("monitor.positions"))
        self._detail_heading.setText(tr("monitor.transitions"))
        for field, label in self._filter_labels.items():
            label.setText(tr(f"monitor.filter.{field}"))
        for model in (self._proposal_model, self._position_model):
            model.retranslate_ui()
        self._refresh_filter_options()
        self._refresh_proposals()
        self._refresh_positions()

    def _refresh_filter_options(self) -> None:
        tr = self._language.text
        proposals = self._snapshot.proposals if self._snapshot else ()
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
        available = snapshot.proposals if snapshot else ()
        proposals = tuple(item for item in available if self._matches_filters(item))
        rows = tuple(
            _TableRow(
                item.proposal_id,
                item.proposal_id,
                (
                    item.instrument_id,
                    self._strategy(item.strategy_id),
                    self._state(item.state),
                    self._reasons(item.reason_codes),
                    _time(item.updated_at_utc),
                    _time(item.expires_at_utc),
                ),
            )
            for item in proposals
        )
        with QtCore.QSignalBlocker(self.proposal_table.selectionModel()):
            self._proposal_model.set_rows(rows)
            if self._selected_proposal_id is None and rows:
                self._selected_proposal_id = rows[0].proposal_id
            self._select_proposal_row()

        tr = self._language.text
        if snapshot is None:
            summary = tr("monitor.unavailable")
        elif not available:
            summary = tr("monitor.empty")
        else:
            today_utc = snapshot.generated_at_utc.date()
            today = tuple(
                item
                for item in available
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
        self._refresh_detail()

    def _matches_filters(self, item: ProposalWatchVM) -> bool:
        states = _STATE_FILTERS.get(self.status_filter.currentData())
        instrument = self.instrument_filter.currentData()
        strategy = self.strategy_filter.currentData()
        if (
            (states is not None and item.state not in states)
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
        self._position_model.set_rows(
            tuple(
                _TableRow(item.position_id, item.proposal_id, self._position_cells(item))
                for item in positions
            )
        )

    def _position_cells(self, item: PositionReviewVM) -> tuple[str, ...]:
        tr = self._language.text
        prefix = (item.instrument_id, self._state(item.state))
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
                    for item in snapshot.proposals
                    if item.proposal_id == self._selected_proposal_id
                ),
                None,
            )
            if snapshot
            else None
        )
        lines: list[str] = []
        if snapshot is not None and proposal is not None:
            lines.extend(
                (
                    tr("monitor.detail").format(
                        product=proposal.instrument_id,
                        strategy=self._strategy(proposal.strategy_id),
                        detected=_time(proposal.created_at_utc),
                        expiry=_time(proposal.expires_at_utc),
                    ),
                    tr("monitor.reference").format(proposal=proposal.proposal_id),
                    "",
                )
            )
            for transition in reversed(snapshot.decisions):
                if transition.proposal_id != proposal.proposal_id:
                    continue
                reason = self._reasons(transition.reason_codes)
                codes = ", ".join(transition.reason_codes)
                state = self._state(transition.decision)
                lines.append(f"{_time(transition.occurred_at_utc)} · {state} · {reason}")
                if codes:
                    lines.append(f"    {codes}")
                if transition.position_id:
                    lines.append(
                        tr("monitor.position_reference").format(position=transition.position_id)
                    )
        text = "\n".join(lines) if lines else tr("monitor.no_selection")
        if self.detail_text.toPlainText() != text:
            self.detail_text.setPlainText(text)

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
        return self._language.text(f"monitor.state.{state}") if state in _STATES else _UNKNOWN

    def _strategy(self, strategy: str) -> str:
        return (
            self._language.text("monitor.manual_strategy")
            if strategy == "manual-paper"
            else strategy
        )


def _time(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value is not None else _UNKNOWN


def _number(value: Decimal | None) -> str:
    if value is None:
        return _UNKNOWN
    rendered = format(value, "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def _pnl(value: Decimal | None, currency: str | None, *, estimated: bool = False) -> str:
    if value is None or not currency:
        return _UNKNOWN
    prefix = "≈ " if estimated else ""
    return f"{prefix}{value:+.2f} {currency}"
