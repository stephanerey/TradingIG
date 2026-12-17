"""Passive views over the current workspace ledger. No broker callbacks or polling."""

from __future__ import annotations

from datetime import UTC
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.trading_workspace import (
    LedgerRow,
    TradingWorkspace,
    _label,
    _RowsModel,
    _table,
    _TableRow,
)
from trading_ig_assistant.utils.money import format_money

_MARKETS_BY_EPIC = {epic: market.value for market, epic in INITIAL_IG_REFERENCE_EPICS}
_COLUMNS = {
    "open": ("instrument", "side", "quantity", "entry", "stop_limit", "pnl", "time"),
    "pending": ("instrument", "side", "quantity", "entry", "stop_limit", "status", "time"),
    "closed": ("instrument", "entry", "pnl", "time"),
    "missed": ("instrument", "side", "status", "time"),
    "submission": ("instrument", "side", "status"),
    "reconcile": ("instrument", "side", "status"),
}


class _LedgerModel(_RowsModel):
    def __init__(self, language: LanguageManager, group: str) -> None:
        super().__init__(language, _COLUMNS[group])
        self.group = group

    def headerData(self, section, orientation, role=QtCore.Qt.DisplayRole):
        if (
            orientation == QtCore.Qt.Horizontal and role == QtCore.Qt.DisplayRole
            and 0 <= section < len(self._columns)
        ):
            fr = self._language.locale == "fr_FR"
            field = self._columns[section]
            if field == "time" and self.group in {"pending", "missed"}:
                return "Validité" if fr else "Valid until"
            if field == "time" and self.group == "closed":
                return "Clôture" if fr else "Closed"
            if field == "status" and self.group == "pending":
                return "Type"
            if field == "entry" and self.group == "pending":
                return "Niveau d’ouverture" if fr else "Opening level"
            if field == "pnl":
                return "Gains / pertes" if fr else "Profit / loss"
        return super().headerData(section, orientation, role)


def _belongs(row: LedgerRow, group: str) -> bool:
    if group == "submission":
        return row.group == "reconcile" and row.source_state in {"sent", "rejected"}
    if group == "reconcile":
        return row.group == "reconcile" and row.source_state not in {"sent", "rejected"}
    return row.group == group


class LedgerPanel(QtWidgets.QWidget):
    """Use one selection per projection and never carry a row index across a reset."""

    def __init__(
        self, workspace: TradingWorkspace, language: LanguageManager, group: str
    ) -> None:
        super().__init__()
        self._workspace = workspace
        self._language = language
        self.group = group
        self.model = _LedgerModel(language, group)
        self._instructions = ""
        self.table = _table(self.model, f"accountLedger_{group}")
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.horizontalHeader().setMinimumSectionSize(82)
        self.status = _label()
        self.detail = QtWidgets.QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setTabChangesFocus(True)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.table)
        self.splitter.addWidget(self.detail)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(self.splitter, 1)
        self.actions = QtWidgets.QHBoxLayout()
        self.actions.addStretch()
        layout.addLayout(self.actions)
        self.adjust = QtWidgets.QPushButton()
        self.exit_position = QtWidgets.QPushButton()
        self.actions.addWidget(self.adjust)
        self.actions.addWidget(self.exit_position)
        self.adjust.clicked.connect(lambda: self._manage(stop=True))
        self.exit_position.clicked.connect(lambda: self._manage(stop=False))
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        workspace.ledger_changed.connect(self.refresh)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        tr = self._language.text
        self.adjust.setText(tr("workspace.adjust_stop"))
        self.exit_position.setText(tr("workspace.close_position"))
        self.model.retranslate()
        self.refresh()

    def _value(self, row: LedgerRow) -> _TableRow:
        fr = self._language.locale == "fr_FR"
        point = "," if fr else "."
        tr = self._language.text

        def number(value: Decimal | None) -> str:
            return format(value, "f").replace(".", point) if value is not None else "—"

        def protection(level: Decimal | None, distance: Decimal | None) -> str:
            if level is None and distance is not None:
                return f"Δ {number(distance)} pts"
            return number(level)

        pnl = "—"
        if row.pnl is not None:
            prefix = "≈ " if row.pnl_estimate else ""
            amount = format_money(row.pnl, decimal_point=point, signed=True)
            pnl = f"{prefix}{amount} {row.currency}".strip()
        side = row.side.lower()
        timestamp = row.timestamp
        if row.validity == "GOOD_TILL_CANCELLED" and not timestamp:
            timestamp = tr("manual_demo.pending.gtc")
        stop = protection(row.stop, row.stop_distance)
        limit = protection(row.limit, row.limit_distance)
        status = row.status
        if self.group == "pending" and row.status.upper() in {"LIMIT", "STOP"}:
            status = tr(f"manual_demo.pending.type.{row.status.lower()}")
        instrument = row.label
        market = _MARKETS_BY_EPIC.get(instrument)
        if market:
            instrument = tr(f"lab.market.{market}")
        if row.currency and not instrument.endswith(row.currency):
            instrument = f"{instrument} · {row.currency}"
        values = {
            "instrument": instrument,
            "side": tr(f"workspace.{side}") if side in {"buy", "sell"} else row.side or "—",
            "entry": number(row.entry),
            "quantity": number(row.quantity),
            "stop_limit": f"{stop} / {limit}",
            "status": status, "time": timestamp or "—", "pnl": pnl,
        }
        utc = ""
        if row.observed_utc is not None:
            utc = row.observed_utc.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        detail = "\n".join(filter(None, (row.label if market else "", row.detail, utc)))
        return _TableRow(row.id, tuple(values[key] for key in _COLUMNS[self.group]), detail)

    def refresh(self) -> None:
        rows, summary = self._workspace.ledger_snapshot()
        selected = self._selected_key()
        values = tuple(self._value(item) for item in rows if _belongs(item, self.group))
        self.model.set_rows(values)
        if selected and selected != self._selected_key():
            for index, row in enumerate(values):
                if row.key == selected:
                    self.table.selectRow(index)
                    break
        fr = self._language.locale == "fr_FR"
        tr = self._language.text
        label = "reconcile" if self.group == "submission" else self.group
        message = ""
        if self.group == "closed":
            message = summary or tr("workspace.ledger_unavailable")
        elif self.group in {"open", "pending"} and not values and (
            not summary or summary == tr("workspace.ledger_unavailable")
        ):
            message = tr("workspace.ledger_unavailable")
        elif not values:
            message = tr(f"workspace.{label}_empty")
        elif self.group == "open":
            message = (
                "Sélectionnez une position pour voir les actions disponibles."
                if fr else "Select a position to see available actions."
            )
        elif self.group == "pending":
            message = (
                "Ordres confirmés par IG · Δ indique une distance en points."
                if fr else "Orders confirmed by IG · Δ denotes a distance in points."
            )
        self._instructions = message
        self.status.setText(message)
        self.status.setVisible(bool(message))
        self._selection_changed()

    def _selected_key(self) -> str | None:
        selected = self.table.selectionModel().selectedRows()
        return selected[0].data(QtCore.Qt.UserRole) if selected else None

    def _selected_position(self) -> LedgerRow | None:
        key = self._selected_key()
        if self.group == "open" and key:
            rows, _ = self._workspace.ledger_snapshot()
            return next((r for r in rows if r.group == "open" and r.id == key), None)
        return None

    def _selection_changed(self) -> None:
        position = self._selected_position()
        if self.group == "open":
            self.status.setText(
                f"{position.label} · {position.status}" if position else self._instructions
            )
        can_manage = bool(position and position.can_manage)
        can_adjust = bool(can_manage and position.stop is not None and position.can_edit_stop)
        self.adjust.setVisible(can_adjust)
        self.adjust.setEnabled(can_adjust)
        self.exit_position.setVisible(can_manage)
        self.exit_position.setEnabled(can_manage)
        key = self._selected_key()
        detail = next((row.detail for row in self.model.rows if row.key == key), "")
        if position and not can_manage:
            text = (
                "Consultation seule pour cette position dans le mode actuel."
                if self._language.locale == "fr_FR"
                else "This position is read-only in the current mode."
            )
            detail = text + "\n" + detail
        if self.detail.toPlainText() != detail:
            self.detail.setPlainText(detail)
        self.detail.setVisible(bool(detail))

    def _manage(self, *, stop: bool) -> None:
        position = self._selected_position()
        if not self.isVisible() or position is None or not position.can_manage:
            return
        if stop:
            if position.stop is not None and position.can_edit_stop:
                self._workspace.stop_requested.emit(position.id)
        else:
            self._workspace.close_requested.emit(position.id)

