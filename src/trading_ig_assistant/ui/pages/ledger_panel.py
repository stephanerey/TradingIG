"""Passive views over the current workspace ledger. No broker callbacks or polling."""

from __future__ import annotations

from datetime import UTC
from decimal import Decimal
from zoneinfo import ZoneInfo

from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.trading_workspace import (
    STATUS_COLORS,
    LedgerRow,
    TradingWorkspace,
    _label,
    _RowsModel,
    _table,
    _TableRow,
)
from trading_ig_assistant.utils.money import format_money

_MARKETS_BY_EPIC = {epic: market.value for market, epic in INITIAL_IG_REFERENCE_EPICS}
_PARIS = ZoneInfo("Europe/Paris")
_COLUMNS = {
    "open": (
        "instrument", "side", "quantity", "entry", "exit_price", "pnl",
        "stop", "limit", "knock_out", "time", "mark_status",
    ),
    "pending": ("instrument", "side", "quantity", "entry", "stop_limit", "status", "time"),
    "closed": ("instrument", "quantity", "entry", "exit_price", "pnl", "time"),
    "missed": ("instrument", "side", "status", "time"),
    "submission": ("instrument", "side", "status"),
    "reconcile": ("instrument", "side", "status"),
}
_OPEN_HEADERS = {
    "exit_price": ("Cours de sortie", "Exit price"),
    "stop": ("Stop", "Stop"),
    "limit": ("Limite", "Limit"),
    "knock_out": ("KO", "KO"),
    "time": ("Heure (Paris)", "Time (Paris)"),
    "mark_status": ("Valorisation", "Valuation"),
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
            if self.group == "open" and field in _OPEN_HEADERS:
                return _OPEN_HEADERS[field][0 if fr else 1]
            if field == "time" and self.group in {"pending", "missed"}:
                return "Validité" if fr else "Valid until"
            if field == "exit_price" and self.group == "closed":
                return "Sortie" if fr else "Exit"
            if field == "time" and self.group == "closed":
                return "Clôture" if fr else "Closed"
            if field == "status" and self.group == "pending":
                return "Type"
            if field == "entry" and self.group == "pending":
                return "Niveau d’ouverture" if fr else "Opening level"
            if field == "pnl":
                return "Gains / pertes" if fr else "Profit / loss"
        return super().headerData(section, orientation, role)

    def data(self, index, role=QtCore.Qt.DisplayRole):
        if self.group == "open" and index.isValid():
            field = self._columns[index.column()]
            if role == QtCore.Qt.TextAlignmentRole and field not in {
                "instrument", "side", "mark_status",
            }:
                return QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter
            if role == QtCore.Qt.ForegroundRole:
                tone = self.rows[index.row()].situation_tone
                if field == "pnl" and tone in {"ready", "blocked"}:
                    return QtGui.QColor(STATUS_COLORS[tone][0])
                if field == "mark_status" and tone == "waiting":
                    return QtGui.QColor(STATUS_COLORS[tone][0])
        return super().data(index, role)


def _basket_summary(positions: tuple[LedgerRow, ...], fr: bool) -> str:
    """Keep contracts in their settlement currency, with explicit missing marks."""
    totals: dict[str, Decimal] = {}
    estimated: set[str] = set()
    marked = 0
    for row in positions:
        if row.pnl is None or not row.currency:
            continue
        marked += 1
        totals[row.currency] = totals.get(row.currency, Decimal(0)) + row.pnl
        if row.pnl_estimate:
            estimated.add(row.currency)
    if fr:
        label = "Panier" if marked == len(positions) else "Panier partiel"
        count = "positions valorisées" if len(positions) > 1 else "position valorisée"
    else:
        label = "Basket" if marked == len(positions) else "Partial basket"
        count = "positions valued" if len(positions) > 1 else "position valued"
    parts = [label, f"{marked}/{len(positions)} {count}"]
    if marked:
        parts.append("Gains / pertes latents" if fr else "Unrealised P/L")
    for currency, total in sorted(totals.items()):
        amount = format_money(total, decimal_point="," if fr else ".", signed=True)
        prefix = "≈ " if currency in estimated else ""
        parts.append(f"{prefix}{amount} {currency}")
    return "  ·  ".join(parts)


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
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        if group == "open":
            # Keep columns steady while the closing quote and the P/L change.
            header.setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
            samples = (
                "", "Vente", "999,99", "99999,99", "99999,99 ASK", "≈ +9999,99 USD",
                "99999,99", "99999,99", "Sans objet", "00:00:00", "Cours IG indisponible",
            )
            size = self.table.fontMetrics().horizontalAdvance
            for index, sample in enumerate(samples):
                title = self.model.headerData(index, QtCore.Qt.Horizontal)
                self.table.setColumnWidth(index, max(size(sample) + 12, size(title) + 20))
        else:
            header.setMinimumSectionSize(82)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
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
        if group == "open":
            self.basket = _label()
            self.basket.setProperty("role", "accountIdentity")
            layout.addWidget(self.basket)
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
        if group == "open":
            workspace.position_marks_changed.connect(self.refresh)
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
            if self.group == "open" and value is not None:
                # Keep sub-cent increments and fractional quantities intact.
                whole, _, digits = format(value, "f").partition(".")
                return whole + point + digits.rstrip("0").ljust(2, "0")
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
            "entry": number(row.entry), "exit_price": number(row.exit_price),
            "quantity": number(row.quantity),
            "stop_limit": f"{stop} / {limit}",
            "status": status, "time": timestamp or "—", "pnl": pnl,
        }
        tone = ""
        utc = ""
        if self.group == "open":
            if row.pnl is None:
                tone = "waiting"
            elif row.pnl != 0:
                tone = "ready" if row.pnl > 0 else "blocked"
            if row.observed_utc is not None:
                values["time"] = row.observed_utc.astimezone(_PARIS).strftime("%H:%M:%S")
            exit_price = number(row.exit_price)
            if row.exit_price is not None and side in {"buy", "sell"}:
                exit_price += " BID" if side == "buy" else " ASK"
            if row.is_barrier is False:
                ko = "Sans objet" if fr else "N/A"
            elif row.is_barrier and row.knock_out is None:
                ko = "Inconnu" if fr else "Unknown"
            else:
                ko = number(row.knock_out)
            mark = row.mark_status
            if not mark:
                if row.pnl is None:
                    mark = "Indisponible" if fr else "Unavailable"
                elif row.pnl_estimate:
                    mark = "Estimée" if fr else "Estimated"
                else:
                    mark = "Valorisée" if fr else "Valued"
            values.update(
                exit_price=exit_price, stop=stop, limit=limit, knock_out=ko, mark_status=mark,
            )
        elif row.observed_utc is not None:
            utc = row.observed_utc.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        detail = "\n".join(filter(None, (row.label if market else "", row.detail, utc)))
        return _TableRow(
            row.id, tuple(values[key] for key in _COLUMNS[self.group]), detail, situation_tone=tone,
        )

    def refresh(self) -> None:
        rows, summary = self._workspace.ledger_snapshot()
        selected = self._selected_key()
        items = tuple(item for item in rows if _belongs(item, self.group))
        values = tuple(self._value(item) for item in items)
        self.model.set_rows(values)
        if selected and selected != self._selected_key():
            for index, row in enumerate(values):
                if row.key == selected:
                    self.table.selectRow(index)
                    break
        fr = self._language.locale == "fr_FR"
        tr = self._language.text
        if self.group == "open":
            self.basket.setText(_basket_summary(items, fr) if items else "")
            self.basket.setVisible(bool(items))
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

