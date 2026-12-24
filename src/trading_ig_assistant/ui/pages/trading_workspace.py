"""The daily trading workspace renders projections and emits user intents."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from html import escape

from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.utils.money import format_money

STATUS_COLORS = {
    "preparing": ("#93caff", "#142a43"),
    "waiting": ("#f8cb82", "#35271a"),
    "blocked": ("#ff9da1", "#3a222a"),
    "ready": ("#7be0b6", "#163228"),
}


@dataclass(frozen=True)
class StatusPart:
    text: str
    tone: str = ""

    def html(self) -> str:
        value = escape(self.text)
        if self.tone in STATUS_COLORS:
            foreground, _ = STATUS_COLORS[self.tone]
            return f'<span style="color:{foreground}">{value}</span>'
        return value


@dataclass(frozen=True)
class FollowedMarketRow:
    id: str
    label: str
    quote: str = ""
    technical: str = ""
    news: str = ""
    reason: str = ""
    detail: str = ""
    market: str = ""
    reference_epic: str = ""


@dataclass(frozen=True)
class OpportunityRow:
    id: str
    label: str
    side: str
    status: str
    reason: str
    followed: bool = False
    ready: bool = False
    quantity: Decimal | None = None
    stop: Decimal | None = None
    limit: Decimal | None = None
    risk: Decimal | None = None
    risk_percent: Decimal | None = None
    gain: Decimal | None = None
    currency: str = ""
    technical: str = ""
    news: str = ""
    provenance: str = ""
    detail: str = ""
    ai: str = ""
    epic: str = ""


@dataclass(frozen=True)
class LedgerRow:
    id: str
    label: str
    group: str
    status: str
    side: str = ""
    quantity: Decimal | None = None
    entry: Decimal | None = None
    stop: Decimal | None = None
    limit: Decimal | None = None
    pnl: Decimal | None = None
    currency: str = ""
    timestamp: str = ""
    detail: str = ""
    can_manage: bool = False
    pnl_estimate: bool = False
    source_state: str = ""
    validity: str = ""
    observed_utc: datetime | None = None
    stop_distance: Decimal | None = None
    limit_distance: Decimal | None = None
    can_edit_stop: bool = True
    exit_price: Decimal | None = None
    knock_out: Decimal | None = None
    is_barrier: bool | None = None
    mark_status: str = ""


@dataclass(frozen=True)
class _TableRow:
    key: str
    values: tuple[str, ...]
    detail: str = ""
    checkable: bool = False
    situation_tone: str = ""


class _RowsModel(QtCore.QAbstractTableModel):
    checked_changed = QtCore.pyqtSignal()

    def __init__(
        self, language: LanguageManager, columns: tuple[str, ...], *, with_checkbox: bool = False
    ) -> None:
        super().__init__()
        self._language = language
        self._columns = columns
        self._with_checkbox = with_checkbox
        self.rows: tuple[_TableRow, ...] = ()
        self.checked: set[str] = set()

    def set_rows(self, rows: tuple[_TableRow, ...]) -> None:
        if self.rows == rows:
            return
        if self.checked:
            new_by_key = {row.key: row for row in rows}
            self.checked.intersection_update(
                row.key for row in self.rows if row.checkable and row == new_by_key.get(row.key)
            )
        if tuple(row.key for row in rows) == tuple(row.key for row in self.rows):
            self.rows = rows
            if rows:
                self.dataChanged.emit(
                    self.index(0, 0), self.index(len(rows) - 1, len(self._columns) - 1)
                )
        else:
            self.beginResetModel()
            self.rows = rows
            self.endResetModel()
        self.checked_changed.emit()

    def clear_checked(self) -> None:
        if not self.checked:
            return
        self.checked.clear()
        if self.rows:
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(self.rows) - 1, 0), [QtCore.Qt.CheckStateRole]
            )
        self.checked_changed.emit()

    def retranslate(self) -> None:
        self.headerDataChanged.emit(QtCore.Qt.Horizontal, 0, len(self._columns) - 1)

    def rowCount(self, parent: QtCore.QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QtCore.QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self._columns)

    def headerData(
        self, section: int, orientation: QtCore.Qt.Orientation, role: int = QtCore.Qt.DisplayRole
    ) -> object:
        if (
            orientation == QtCore.Qt.Horizontal
            and role == QtCore.Qt.DisplayRole
            and 0 <= section < len(self._columns)
        ):
            key = self._columns[section]
            if key.startswith("daily."):
                return self._language.text(key)
            return self._language.text(f"workspace.{key}") if key else ""
        return None

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.DisplayRole) -> object:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == QtCore.Qt.DisplayRole:
            return row.values[index.column()]
        if (
            role == QtCore.Qt.ForegroundRole and self._columns[index.column()] == "daily.situation"
            and row.situation_tone in STATUS_COLORS
        ):
            return QtGui.QColor(STATUS_COLORS[row.situation_tone][0])
        if role == QtCore.Qt.UserRole:
            return row.key
        if role == QtCore.Qt.ToolTipRole:
            value = row.values[index.column()] or row.detail
            if row.detail and self._columns[0] == "daily.instrument":
                value = value + "\n" + row.detail
            return _tooltip(value) if value else None
        if role == QtCore.Qt.CheckStateRole and self._checkbox(index):
            return QtCore.Qt.Checked if row.key in self.checked else QtCore.Qt.Unchecked
        return None

    def flags(self, index: QtCore.QModelIndex) -> QtCore.Qt.ItemFlags:
        flags = super().flags(index)
        return flags | QtCore.Qt.ItemIsUserCheckable if self._checkbox(index) else flags

    def setData(
        self, index: QtCore.QModelIndex, value: object, role: int = QtCore.Qt.EditRole
    ) -> bool:
        if role != QtCore.Qt.CheckStateRole or not self._checkbox(index):
            return False
        key = self.rows[index.row()].key
        if value == QtCore.Qt.Checked:
            self.checked.add(key)
        else:
            self.checked.discard(key)
        self.dataChanged.emit(index, index, [QtCore.Qt.CheckStateRole])
        self.checked_changed.emit()
        return True

    def _checkbox(self, index: QtCore.QModelIndex) -> bool:
        return (
            self._with_checkbox and index.isValid() and index.column() == 0
            and self.rows[index.row()].checkable
        )


_GROUPS = ("open", "pending", "closed", "missed", "reconcile")
_VALUE_COLUMNS = ("instrument", "quote", "technical", "news", "reason")
_OPPORTUNITY_COLUMNS = (
    "", "instrument", "side", "quantity", "stop_limit", "risk", "gain", "notes", "status"
)
_LEDGER_COLUMNS = (
    "instrument", "side", "quantity", "entry", "stop_limit", "pnl", "status", "time"
)


class TradingWorkspace(QtWidgets.QWidget):
    ledger_changed = QtCore.pyqtSignal()
    position_marks_changed = QtCore.pyqtSignal()
    submit_requested = QtCore.pyqtSignal(tuple)
    pause_requested = QtCore.pyqtSignal()
    add_market_requested = QtCore.pyqtSignal()
    market_details_requested = QtCore.pyqtSignal(str)
    stop_requested = QtCore.pyqtSignal(str)
    close_requested = QtCore.pyqtSignal(str)

    def __init__(
        self, language: LanguageManager, parent: QtWidgets.QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._language = language
        self._account = self._scope = self._status = ""
        self._mode = "read_only"
        self._paused = False
        self._submission_busy = False
        self._tendency = self._upcoming = self._coverage = ""
        self._followed: tuple[FollowedMarketRow, ...] = ()
        self._opportunities: tuple[OpportunityRow, ...] = ()
        self._scanner_readiness: tuple[tuple[StatusPart, ...] | str, ...] = ()
        self._scanner_references: tuple[str, ...] = ()
        self._scanner_summaries: dict[str, str] = {}
        self._scanner_blocked: frozenset[str] = frozenset()
        self._ledger: tuple[LedgerRow, ...] = ()
        self._ledger_summary = ""
        self._ledger_group = "open"
        self._detail: tuple[str, str] | None = None
        self._detail_market = self._detail_position = ""

        self.setObjectName("tradingWorkspace")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(7)
        header = QtWidgets.QHBoxLayout()
        self._title = _label()
        self._title.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Preferred)
        font = self._title.font()
        font.setPointSize(16)
        font.setBold(True)
        self._title.setFont(font)
        header.addWidget(self._title)
        self._account_label = _label(muted=True)
        header.addWidget(self._account_label, 1)
        self.pause_button = QtWidgets.QPushButton()
        self.pause_button.setObjectName("workspacePause")
        self.pause_button.clicked.connect(self.pause_requested)
        header.addWidget(self.pause_button)
        layout.addLayout(header)

        market_band = QtWidgets.QFrame()
        market_band.setProperty("role", "panel")
        market_layout = QtWidgets.QHBoxLayout(market_band)
        market_layout.setContentsMargins(12, 6, 12, 6)
        self._market_labels = []
        for key in ("tendency", "upcoming", "coverage"):
            box = QtWidgets.QVBoxLayout()
            box.setSpacing(2)
            title = _label(muted=True)
            value = _label()
            box.addWidget(title)
            box.addWidget(value)
            market_layout.addLayout(box, 1 if key != "upcoming" else 2)
            self._market_labels.append((key, title, value))
        layout.addWidget(market_band)

        market_tools = QtWidgets.QHBoxLayout()
        self._followed_title = _label()
        self._followed_title.setTextInteractionFlags(QtCore.Qt.NoTextInteraction)
        market_tools.addWidget(self._followed_title, 1)
        self.add_market_button = QtWidgets.QPushButton()
        self.add_market_button.setObjectName("workspaceAddMarket")
        self.add_market_button.clicked.connect(self.add_market_requested)
        market_tools.addWidget(self.add_market_button)
        layout.addLayout(market_tools)
        self._followed_model = _RowsModel(language, _VALUE_COLUMNS)
        self._market_tools = market_tools
        self._header_layout = header
        self._band = market_band
        self.followed_table = _table(self._followed_model, "workspaceFollowed")
        followed_header = self.followed_table.horizontalHeader()
        metrics = self.followed_table.fontMetrics()
        sample_widths = {
            "quote": "≈ 000000.00 / 000000.00",
            "technical": "100.00/100 · recalcul M1",
            "news": "+100/100 · 24 h",
        }
        for column, sample in sample_widths.items():
            section = _VALUE_COLUMNS.index(column)
            followed_header.setSectionResizeMode(section, QtWidgets.QHeaderView.Interactive)
            self.followed_table.setColumnWidth(section, metrics.horizontalAdvance(sample) + 22)
        self.followed_table.clicked.connect(self._open_followed)
        self.followed_table.activated.connect(self._open_followed)
        layout.addWidget(self.followed_table)
        self._followed_empty = _label(muted=True)
        layout.addWidget(self._followed_empty)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setObjectName("workspaceTabs")
        self._build_opportunities()
        self._build_ledger()
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.proposal_panel = splitter
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self.tabs)
        self._build_detail()
        splitter.addWidget(self._detail_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        self.tabs.currentChanged.connect(self._close_detail)
        language.language_changed.connect(self.retranslate_ui)
        self.retranslate_ui()

    def _build_opportunities(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(7, 7, 7, 7)
        toolbar = QtWidgets.QHBoxLayout()
        self.opportunity_filter = QtWidgets.QComboBox()
        self.opportunity_filter.setObjectName("workspaceOpportunityFilter")
        self.opportunity_filter.addItem("", "all")
        self.opportunity_filter.addItem("", "followed")
        self.opportunity_filter.currentIndexChanged.connect(self._render_opportunities)
        toolbar.addWidget(self.opportunity_filter)
        self._opportunity_count = _label(muted=True)
        toolbar.addWidget(self._opportunity_count, 1)
        self.submit_button = QtWidgets.QPushButton()
        self.submit_button.setObjectName("workspaceReviewOrders")
        self.submit_button.clicked.connect(self._submit_selected)
        toolbar.addWidget(self.submit_button)
        layout.addLayout(toolbar)
        self._opportunity_empty = _label(muted=True)
        layout.addWidget(self._opportunity_empty)
        self._scanner_readiness_panel = QtWidgets.QFrame()
        self._scanner_readiness_panel.setProperty("role", "panel")
        status_layout = QtWidgets.QVBoxLayout(self._scanner_readiness_panel)
        status_layout.setContentsMargins(10, 8, 10, 8)
        self._scanner_readiness_title = _label(muted=True)
        status_layout.addWidget(self._scanner_readiness_title)
        self._scanner_readiness_body = _label()
        self._scanner_readiness_body.setObjectName("workspaceScannerReadiness")
        self._scanner_readiness_body.setTextFormat(QtCore.Qt.RichText)
        status_scroll = QtWidgets.QScrollArea()
        status_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        status_scroll.setWidgetResizable(True)
        status_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        status_scroll.setMaximumHeight(132)
        status_scroll.setWidget(self._scanner_readiness_body)
        status_layout.addWidget(status_scroll)
        self._scanner_read_only = _label(muted=True)
        status_layout.addWidget(self._scanner_read_only)
        layout.addWidget(self._scanner_readiness_panel)
        self._opportunity_model = _RowsModel(
            self._language, _OPPORTUNITY_COLUMNS, with_checkbox=True
        )
        self._opportunity_model.checked_changed.connect(self._update_submit)
        self.opportunities_table = _table(self._opportunity_model, "workspaceOpportunities")
        self.opportunities_table.clicked.connect(self._open_opportunity)
        self.opportunities_table.activated.connect(self._open_opportunity)
        self.opportunities_table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.Fixed
        )
        self.opportunities_table.setColumnWidth(0, 30)
        self.opportunities_table.verticalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeToContents
        )
        layout.addWidget(self.opportunities_table, 1)
        self._opportunity_spacer = QtWidgets.QWidget()
        layout.addWidget(self._opportunity_spacer, 1)
        self.tabs.addTab(page, "")

    def _build_ledger(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(7, 7, 7, 7)
        toolbar = QtWidgets.QHBoxLayout()
        self._ledger_filters = QtWidgets.QButtonGroup(self)
        self._ledger_buttons: dict[str, QtWidgets.QPushButton] = {}
        for group in _GROUPS:
            button = QtWidgets.QPushButton()
            button.setObjectName(f"workspaceLedger{group.title()}")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, group=group: self._select_group(group))
            self._ledger_filters.addButton(button)
            self._ledger_buttons[group] = button
            toolbar.addWidget(button)
        self._ledger_buttons[self._ledger_group].setChecked(True)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self._ledger_totals = _label(muted=True)
        layout.addWidget(self._ledger_totals)
        self._ledger_model = _RowsModel(self._language, _LEDGER_COLUMNS)
        self.ledger_table = _table(self._ledger_model, "workspaceLedger")
        self.ledger_table.clicked.connect(self._open_ledger)
        self.ledger_table.activated.connect(self._open_ledger)
        layout.addWidget(self.ledger_table, 1)
        self._ledger_empty = _label(muted=True)
        layout.addWidget(self._ledger_empty)
        self.tabs.addTab(page, "")

    def _build_detail(self) -> None:
        self._detail_panel = QtWidgets.QFrame()
        self._detail_panel.setProperty("role", "panel")
        self._detail_panel.setMinimumWidth(210)
        panel_layout = QtWidgets.QVBoxLayout(self._detail_panel)
        header = QtWidgets.QHBoxLayout()
        self._detail_title = _label()
        header.addWidget(self._detail_title, 1)
        self._detail_close = QtWidgets.QPushButton()
        self._detail_close.setText("×")
        self._detail_close.setFixedWidth(30)
        self._detail_close.clicked.connect(self._close_detail)
        header.addWidget(self._detail_close)
        panel_layout.addLayout(header)
        self._detail_body = QtWidgets.QPlainTextEdit()
        self._detail_body.setObjectName("workspaceDetail")
        self._detail_body.setReadOnly(True)
        panel_layout.addWidget(self._detail_body, 1)
        self._detail_market_button = QtWidgets.QPushButton()
        self._detail_market_button.clicked.connect(self._request_market_details)
        panel_layout.addWidget(self._detail_market_button)
        self._detail_stop_button = QtWidgets.QPushButton()
        self._detail_stop_button.clicked.connect(self._request_stop)
        panel_layout.addWidget(self._detail_stop_button)
        self._detail_position_button = QtWidgets.QPushButton()
        self._detail_position_button.clicked.connect(self._request_close)
        panel_layout.addWidget(self._detail_position_button)
        self._detail_panel.hide()

    def set_status(
        self, *, account: str, mode: str, paused: bool = False, status: str = "", scope: str = ""
    ) -> None:
        if mode not in {"manual", "automatic", "read_only"}:
            mode = "read_only"
        context_changed = (scope, account) != (self._scope, self._account)
        if context_changed or (mode, paused) != (self._mode, self._paused):
            self._opportunity_model.clear_checked()
            self._close_detail()
        if context_changed:
            self._followed = ()
            self._opportunities = ()
            self._scanner_readiness = self._scanner_references = ()
            self._scanner_summaries = {}
            self._scanner_blocked = frozenset()
            self._ledger = ()
            self._ledger_summary = ""
            self.ledger_changed.emit()
            self._render_market()
            self._render_ledger()
        self._account = account
        self._scope = scope
        self._mode = mode
        self._paused = paused
        self._status = status
        self._render_status()
        self._render_opportunities()

    def set_market(
        self, *, tendency: str = "", upcoming: str = "", coverage: str = "",
        followed: tuple[FollowedMarketRow, ...] = ()
    ) -> None:
        self._tendency, self._upcoming, self._coverage = tendency, upcoming, coverage
        self._followed = followed
        self._render_market()

    def set_opportunities(self, rows: tuple[OpportunityRow, ...]) -> None:
        self._opportunities = rows
        self._render_opportunities()

    def set_scanner_readiness(
        self, reasons: tuple[tuple[StatusPart, ...] | str, ...], *,
        references: tuple[str, ...] = (), summaries: dict[str, str] | None = None,
        blocked: frozenset[str] = frozenset(),
    ) -> None:
        if (self._scanner_readiness != reasons or self._scanner_references != references
                or self._scanner_blocked != blocked
                or self._scanner_summaries != (summaries or {})):
            self._scanner_readiness = reasons
            self._scanner_references = references
            self._scanner_summaries = summaries or {}
            self._scanner_blocked = blocked
            self._render_opportunities()

    def set_pilot_quote(self, quote: object, generation: int) -> None:
        self._pilot_quote = (quote, generation)

    def set_submission_busy(self, busy: bool) -> None:
        self._submission_busy = busy
        self._update_submit()

    def set_ledger(self, rows: tuple[LedgerRow, ...], *, summary: str = "") -> None:
        changed = (rows, summary) != self.ledger_snapshot()
        self._ledger = rows
        self._ledger_summary = summary
        self._render_ledger()
        if changed:
            self.ledger_changed.emit()

    def set_position_marks(self, rows: tuple[LedgerRow, ...]) -> None:
        """Only refresh quotes on the exact positions still displayed in this account."""
        current = tuple(row for row in self._ledger if row.group == "open")
        if rows == current or [row.id for row in rows] != [row.id for row in current]:
            return
        marks = iter(rows)
        self._ledger = tuple(
            next(marks) if row.group == "open" else row for row in self._ledger
        )
        self.position_marks_changed.emit()

    def ledger_snapshot(self) -> tuple[tuple[LedgerRow, ...], str]:
        return self._ledger, self._ledger_summary

    def show_ledger(self) -> None:
        self.tabs.setCurrentIndex(1)

    def install_market_plans(self, panel: QtWidgets.QWidget) -> None:
        self.tabs.addTab(panel, self._text("market_plans"))
        self.tabs.setCurrentWidget(panel)

    def retranslate_ui(self, *_args: object) -> None:
        self._title.setText(self._text("title"))
        self._followed_title.setText(self._text("followed"))
        self._followed_empty.setText(self._text("followed_empty"))
        self.add_market_button.setText(self._text("add_market"))
        self.pause_button.setText(self._text("pause"))
        self.tabs.setTabText(0, self._text("opportunities"))
        self.tabs.setTabText(1, self._text("ledger"))
        if self.tabs.count() > 2:
            self.tabs.setTabText(2, self._text("market_plans"))
        self.opportunity_filter.setItemText(0, self._text("all_markets"))
        self.opportunity_filter.setItemText(1, self._text("followed"))
        self.submit_button.setText(self._text("review"))
        self._scanner_readiness_title.setText(self._text("scanner.title"))
        self._scanner_read_only.setText(self._text("scanner.read_only"))
        for group, button in self._ledger_buttons.items():
            button.setText(self._text(group))
        self._detail_close.setToolTip(self._text("close_detail"))
        self._detail_close.setAccessibleName(self._text("close_detail"))
        self._detail_market_button.setText(self._text("market_detail"))
        self._detail_stop_button.setText(self._text("adjust_stop"))
        self._detail_position_button.setText(self._text("close_position"))
        for model in (self._followed_model, self._opportunity_model, self._ledger_model):
            model.retranslate()
        self._render_status()
        self._render_market()
        self._render_opportunities()
        self._render_ledger()

    def _text(self, key: str) -> str:
        return self._language.text(f"workspace.{key}")

    def _render_status(self) -> None:
        self._account_label.setText(
            " · ".join(filter(None, (self._account, self._text(self._mode), self._status)))
        )
        self.pause_button.setVisible(self._mode == "automatic" and not self._paused)
        if self._mode != "manual":
            self._opportunity_model.clear_checked()
        self.opportunities_table.setColumnHidden(0, self._mode != "manual")
        self.submit_button.setVisible(self._mode == "manual")

    def _render_market(self) -> None:
        values = (self._tendency, self._upcoming, self._coverage)
        for (key, title, label), value in zip(self._market_labels, values, strict=True):
            title.setText(self._text(key))
            label.setText(value or self._text("unknown"))
            label.setToolTip(_tooltip(value) if value else "")
        self._followed_model.set_rows(tuple(
            _TableRow(row.id, (row.label, row.quote, row.technical, row.news, row.reason))
            for row in self._followed
        ))
        header_height = self.followed_table.horizontalHeader().sizeHint().height()
        row_height = self.followed_table.verticalHeader().defaultSectionSize()
        content_height = header_height + row_height * min(len(self._followed), 5) + 2
        self.followed_table.setFixedHeight(max(72, content_height))
        self.followed_table.setVisible(bool(self._followed))
        self._followed_empty.setVisible(not self._followed)
        if self._detail and self._detail[0] == "followed":
            self._refresh_detail()

    def _render_opportunities(self, *_args: object) -> None:
        followed_only = self.opportunity_filter.currentData() == "followed"
        rows = tuple(row for row in self._opportunities if not followed_only or row.followed)
        self._opportunity_model.set_rows(tuple(self._opportunity_display(row) for row in rows))
        self._opportunity_count.setText(self._text("counts").format(
            total=len(rows), ready=sum(row.ready for row in rows)
        ))
        self._opportunity_empty.setText(self._text(
            "opportunity_empty" if self._opportunities else "scanner.no_proposal"
        ))
        self._opportunity_empty.setVisible(not rows)
        self._scanner_readiness_panel.setVisible(bool(self._scanner_readiness))
        self._scanner_readiness_body.setText("<br>\n".join(
            escape(line) if isinstance(line, str) else " · ".join(part.html() for part in line)
            for line in self._scanner_readiness
        ))
        self._scanner_read_only.setVisible(self._mode == "read_only")
        self.opportunities_table.setVisible(bool(rows))
        self._opportunity_spacer.setVisible(not rows)
        self._update_submit()
        if self._detail and self._detail[0] == "opportunity":
            self._refresh_detail()

    def _opportunity_display(self, row: OpportunityRow) -> _TableRow:
        risk = self._cash(row.risk, row.currency)
        if row.risk_percent is not None:
            risk += f" · {self._cash(row.risk_percent, '%')}"
        return _TableRow(
            row.id,
            (
                "", row.label, self._side(row.side), self._number(row.quantity),
                f"{self._number(row.stop)} / {self._number(row.limit)}", risk,
                self._cash(row.gain, row.currency),
                " / ".join(value or "—" for value in (row.technical, row.news, row.ai)),
                "\n".join(filter(None, (row.status, row.reason))),
            ),
            row.detail,
            row.ready and self._mode == "manual" and not self._paused,
        )

    def _render_ledger(self) -> None:
        rows = tuple(row for row in self._ledger if row.group == self._ledger_group)
        self._ledger_model.set_rows(tuple(self._ledger_display(row) for row in rows))
        self._ledger_totals.setText(self._ledger_summary)
        self._ledger_totals.setVisible(bool(self._ledger_summary))
        self._ledger_empty.setText(self._text(f"{self._ledger_group}_empty"))
        self._ledger_empty.setVisible(not rows)
        for column in (3, 4, 5):
            self.ledger_table.setColumnHidden(column, self._ledger_group == "missed")
        if self._detail and self._detail[0] == "ledger":
            self._refresh_detail()

    def _ledger_display(self, row: LedgerRow) -> _TableRow:
        pnl = self._cash(row.pnl, row.currency, signed=True)
        if row.pnl is not None and row.pnl_estimate:
            pnl = f"≈ {pnl}"
        return _TableRow(
            row.id,
            (
                row.label, self._side(row.side), self._number(row.quantity),
                self._number(row.entry), f"{self._number(row.stop)} / {self._number(row.limit)}",
                pnl, row.status, row.timestamp or "—",
            ),
            row.detail,
        )

    def _cash(self, value: Decimal | None, currency: str, *, signed: bool = False) -> str:
        if value is None:
            return "—"
        point = "," if self._language.locale == "fr_FR" else "."
        return f"{format_money(value, decimal_point=point, signed=signed)} {currency}".rstrip()

    def _number(self, value: Decimal | None) -> str:
        if value is None:
            return "—"
        result = format(value, "f")
        return result.replace(".", ",") if self._language.locale == "fr_FR" else result

    def _side(self, value: str) -> str:
        side = value.lower()
        return self._text(side) if side in {"buy", "sell"} else value or "—"

    def _update_submit(self) -> None:
        self.submit_button.setEnabled(
            self._mode == "manual" and not self._paused and not self._submission_busy
            and bool(self._opportunity_model.checked)
        )

    def _submit_selected(self) -> None:
        if self._mode != "manual" or self._paused or self._submission_busy:
            return
        checked = self._opportunity_model.checked
        ids = tuple(
            row.key for row in self._opportunity_model.rows if row.checkable and row.key in checked
        )
        if ids:
            self._opportunity_model.clear_checked()
            self.submit_requested.emit(ids)

    def _select_group(self, group: str) -> None:
        self._ledger_group = group
        self._close_detail()
        self._render_ledger()

    def _open_followed(self, index: QtCore.QModelIndex) -> None:
        self._show_detail("followed", index)

    def _open_opportunity(self, index: QtCore.QModelIndex) -> None:
        if index.column() != 0:
            self._show_detail("opportunity", index)

    def _open_ledger(self, index: QtCore.QModelIndex) -> None:
        self._show_detail("ledger", index)

    def _show_detail(self, kind: str, index: QtCore.QModelIndex) -> None:
        if index.isValid():
            self._detail = (kind, index.data(QtCore.Qt.UserRole))
            self._refresh_detail()

    def _refresh_detail(self) -> None:
        if self._detail is None:
            return
        kind, key = self._detail
        self._detail_market = self._detail_position = ""
        if kind == "followed":
            row = next((item for item in self._followed if item.id == key), None)
            if row:
                self._detail_market = row.id
                self._display_detail(row.label, row.reason, row.detail)
                return
        elif kind == "opportunity":
            row = next((item for item in self._opportunities if item.id == key), None)
            if row and (self.opportunity_filter.currentData() != "followed" or row.followed):
                self._detail_market = row.epic
                self._display_detail(row.label, row.status, row.reason, row.provenance, row.detail)
                return
        else:
            row = next((
                item for item in self._ledger if item.id == key and item.group == self._ledger_group
            ), None)
            if row:
                if row.can_manage and row.group == "open" and self._mode != "read_only":
                    self._detail_position = row.id
                self._display_detail(row.label, row.status, row.timestamp, row.detail)
                return
        self._close_detail()

    def _display_detail(self, label: str, *parts: str) -> None:
        self._detail_title.setText(label)
        description = "\n\n".join(filter(None, parts))
        if self._detail_body.toPlainText() != description:
            self._detail_body.setPlainText(description)
        self._detail_market_button.setVisible(bool(self._detail_market))
        self._detail_stop_button.setVisible(bool(self._detail_position))
        self._detail_position_button.setVisible(bool(self._detail_position))
        self._detail_panel.show()

    def _close_detail(self, *_args: object) -> None:
        self._detail = None
        self._detail_market = self._detail_position = ""
        self._detail_panel.hide()

    def _request_market_details(self) -> None:
        if self._detail_market:
            self.market_details_requested.emit(self._detail_market)

    def _request_stop(self) -> None:
        if self._detail_position:
            self.stop_requested.emit(self._detail_position)

    def _request_close(self) -> None:
        if self._detail_position:
            self.close_requested.emit(self._detail_position)


def _label(*, muted: bool = False) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel()
    label.setTextFormat(QtCore.Qt.PlainText)
    label.setWordWrap(True)
    label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
    if muted:
        label.setProperty("role", "muted")
    return label


def _tooltip(value: str) -> str:
    escaped = escape(value).replace("\n", "<br>")
    return f"<p>{escaped}</p>"


def _table(model: _RowsModel, name: str) -> QtWidgets.QTableView:
    table = QtWidgets.QTableView()
    table.setObjectName(name)
    table.setModel(model)
    table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
    table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.verticalHeader().setResizeContentsPrecision(60)
    table.horizontalHeader().setMinimumSectionSize(24)
    table.horizontalHeader().setResizeContentsPrecision(60)
    table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    table.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
    return table
