"""Manual IG DEMO order form and read-only projection of broker positions."""

from __future__ import annotations

import re
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_EPIC
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoConfirmation,
    ManualDemoPositionRow,
)
from trading_ig_assistant.services.manual_demo_execution import preview_pilot_cfd_amount
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.utils.money import format_money


class ManualDemoPositionsTable(QtWidgets.QTableWidget):
    """Display one broker position snapshot and preserve selections by opaque ID."""

    _columns = ("epic", "direction", "size", "entry_level", "stop", "limit", "currency")

    def __init__(self, language: LanguageManager) -> None:
        super().__init__(0, len(self._columns))
        self._language = language
        self.rows: tuple[ManualDemoPositionRow, ...] = ()
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.setMinimumHeight(90)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.retranslate_ui()

    def set_positions(self, rows: tuple[ManualDemoPositionRow, ...]) -> None:
        previous = self.selected_position()
        selected_id = previous.position_id if previous is not None else None
        self.rows = rows
        with QtCore.QSignalBlocker(self):
            self.clearSelection()
            self.setRowCount(len(rows))
            for index, row in enumerate(rows):
                values = (
                    row.epic,
                    self._language.text(f"manual_demo.{row.direction.lower()}"),
                    str(row.size),
                    str(row.entry_level),
                    str(row.stop_level) if row.stop_level is not None else "—",
                    str(row.limit_level) if row.limit_level is not None else "—",
                    row.currency,
                )
                for column, value in enumerate(values):
                    item = QtWidgets.QTableWidgetItem(value)
                    if not row.manageable:
                        item.setToolTip(self._language.text("manual_demo.position_read_only"))
                    self.setItem(index, column, item)
                if row.position_id == selected_id:
                    self.selectRow(index)

    def selected_position(self) -> ManualDemoPositionRow | None:
        selected = self.selectionModel().selectedRows()
        return self.rows[selected[0].row()] if selected else None

    def retranslate_ui(self) -> None:
        self.setHorizontalHeaderLabels([
            self._language.text(f"manual_demo.{column}") for column in self._columns
        ])
        self.set_positions(self.rows)


class ManualDemoConfirmationPanel(QtWidgets.QWidget):
    """Apply the same scoped, reject-by-default confirmation to both order tickets."""

    confirmation_requested = QtCore.pyqtSignal(str)
    confirmation_cancelled = QtCore.pyqtSignal(str)

    def __init__(self, language: LanguageManager) -> None:
        super().__init__()
        self._language = language
        self._environment = IGEnvironment.DEMO
        self._scope: str | None = None
        self._epoch = 0
        self._busy = False
        self._openings_blocked = True
        self._reconciliation_required = False
        self._confirmation: QtWidgets.QMessageBox | None = None
        self._confirmation_ticket: tuple[str, int] | None = None

    def set_environment(self, environment: IGEnvironment) -> None:
        if self._environment is not environment:
            self._invalidate_confirmation()
            self._environment = environment
            self.retranslate_ui()

    def _text(self, key: str) -> str:
        return self._language.text(key, ig_environment=self._environment.value.upper())

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._sync_controls()

    def set_openings_blocked(self, blocked: bool) -> None:
        self._openings_blocked = blocked
        with QtCore.QSignalBlocker(self.arm_openings):
            self.arm_openings.setChecked(not blocked)
        self._sync_controls()

    def set_reconciliation_required(self, required: bool) -> None:
        if required and not self._reconciliation_required:
            self._invalidate_confirmation()
        self._reconciliation_required = required
        self._sync_controls()

    def show_ticket(self, ticket: ManualDemoConfirmation) -> None:
        economics = ticket.economics
        if ticket.environment is not self._environment or (
            economics is not None and (
                not economics.ok or economics.epic != ticket.epic or economics.size != ticket.size
            )
        ):
            self.confirmation_cancelled.emit(ticket.ticket_id)
            return
        text = self._text
        decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
        account = ticket.account_label or ticket.account_ref
        lines = [
            text(f"manual_demo.confirm.{ticket.action}"),
            text("manual_demo.confirm.account").format(account=account),
        ]
        if ticket.action in {"open", "pending_create"}:
            lines.append(text("manual_demo.confirm.pilot_account"))
        lines.append(text("manual_demo.confirm.market").format(
            epic=ticket.epic, side=text(f"manual_demo.{ticket.direction.lower()}")
        ))
        fx = ticket.fx_rate
        currency = fx.account_currency if fx else ticket.currency
        if ticket.contract:
            lines.append(f"{ticket.contract.expiry} · {ticket.currency}")
        if fx and fx.account_currency != ticket.currency:
            lines.append(text("manual_demo.confirm.fx").format(
                pair=f"{currency}/{ticket.currency}",
                bid=format(fx.bid, ".6f").replace(".", decimal_point),
                offer=format(fx.offer, ".6f").replace(".", decimal_point),
                fee=format_money(fx.fee_rate * 100, decimal_point=decimal_point),
            ))
        if ticket.order_type is not None:
            lines.append(text(f"manual_demo.pending.type.{ticket.order_type.lower()}"))
            expiry = (
                ticket.good_till_date_utc.astimezone().strftime("%d/%m/%Y %H:%M UTC%z")
                + ticket.good_till_date_utc.strftime(" (%Y-%m-%d %H:%M UTC)")
                if ticket.good_till_date_utc is not None else text("manual_demo.pending.gtc")
            )
            lines.append(text("manual_demo.pending.confirm.expiry").format(value=expiry))
        for field, value in (
            ("size", ticket.size),
            ("quote", ticket.quote_price),
            ("previous_entry", ticket.previous_entry_level if ticket.action == "pending_edit"
             else None),
            ("entry", ticket.entry_level),
            ("stop_distance", ticket.stop_distance),
            ("limit_distance", ticket.limit_distance),
            ("previous_stop", ticket.previous_stop_level),
            ("stop_level", ticket.stop_level),
        ):
            if value is not None:
                rendered = format(value, "f").replace(".", decimal_point)
                lines.append(text(f"manual_demo.confirm.{field}").format(value=rendered))
        for field, amount in (
            ("at_stop", ticket.estimated_loss_at_stop),
            ("after_fees", ticket.estimated_net_target_gain),
            ("loss", None if economics else ticket.estimated_loss),
            ("gain", ticket.estimated_target_gain if not fx or not fx.fee_rate else None),
            ("budget", ticket.budget),
        ):
            if amount is not None:
                value = format_money(amount, decimal_point=decimal_point)
                lines.append(text(f"manual_demo.confirm.{field}").format(
                    value=value, currency=currency,
                ))
        if economics:
            ratio = f"{economics.ratio:.6f}".replace(".", decimal_point)
            fees = format_money(economics.cost, decimal_point=decimal_point)
            lines.append(
                f"Gain / risque net {ratio} · Frais à la cible {fees} {currency}"
                if self._language.locale.startswith("fr")
                else f"Net reward / risk {ratio} · Target costs {fees} {currency}"
            )
        if ticket.action in {"open", "pending_create", "pending_edit"}:
            lines.append(text("manual_demo.confirm.slippage"))
        if ticket.action in {"pending_create", "pending_edit"}:
            lines.append(text("manual_demo.pending.native"))
        self.present_confirmation(ticket.ticket_id, "\n".join(lines))
        if economics and self._confirmation is not None:
            from trading_ig_assistant.ui.pages.session_v2 import ticket_text

            self._confirmation.setDetailedText(ticket_text(economics, ticket.direction))

    def present_confirmation(self, ticket_id: str, summary: str) -> None:
        if not self._can_mutate() or not self.isVisible() or self._confirmation is not None:
            self.confirmation_cancelled.emit(ticket_id)
            return
        dialog = QtWidgets.QMessageBox(self)
        dialog.setObjectName("ManualDemoConfirmation")
        live = self._environment is IGEnvironment.LIVE
        dialog.setIcon(QtWidgets.QMessageBox.Warning if live else QtWidgets.QMessageBox.Question)
        dialog.setWindowTitle(self._text(
            "manual_live.confirm_title" if live else "manual_demo.confirm_title"
        ))
        dialog.setTextFormat(QtCore.Qt.PlainText)
        intro = self._text("manual_live.confirm_text" if live else "manual_demo.confirm_text")
        dialog.setText(f"{intro}\n\n{summary}")
        dialog.setStandardButtons(QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        dialog.setDefaultButton(QtWidgets.QMessageBox.No)
        dialog.setEscapeButton(QtWidgets.QMessageBox.No)
        dialog.button(QtWidgets.QMessageBox.Yes).setText(
            self._text("manual_live.confirm_yes" if live else "manual_demo.confirm_yes")
        )
        dialog.button(QtWidgets.QMessageBox.No).setText(
            self._text("manual_demo.confirm_no")
        )
        self._confirmation = dialog
        self._confirmation_ticket = (ticket_id, self._epoch)
        dialog.finished.connect(self._confirmation_finished)
        dialog.open()

    @QtCore.pyqtSlot(int)
    def _confirmation_finished(self, answer: int) -> None:
        dialog, ticket = self._confirmation, self._confirmation_ticket
        self._confirmation = None
        self._confirmation_ticket = None
        if dialog is None or ticket is None:
            return
        dialog.deleteLater()
        ticket_id, epoch = ticket
        if (
            answer == QtWidgets.QMessageBox.Yes
            and self._epoch == epoch
            and self.isVisible()
            and self._can_mutate()
        ):
            self.confirmation_requested.emit(ticket_id)
        else:
            self.confirmation_cancelled.emit(ticket_id)

    def hideEvent(self, event) -> None:
        self._invalidate_confirmation()
        super().hideEvent(event)

    def _invalidate_confirmation(self) -> None:
        self._epoch += 1
        if self._confirmation is not None:
            self._confirmation.reject()

    def _can_mutate(self) -> bool:
        return bool(self._scope) and not self._busy and not self._reconciliation_required


class ManualDemoPanel(ManualDemoConfirmationPanel):
    """Collect explicit user intentions without creating or changing an order."""

    open_prepare_requested = QtCore.pyqtSignal(str, str, str, str, str)
    stop_prepare_requested = QtCore.pyqtSignal(str, str)
    close_prepare_requested = QtCore.pyqtSignal(str)
    refresh_requested = QtCore.pyqtSignal()
    reconcile_requested = QtCore.pyqtSignal()
    openings_blocked_changed = QtCore.pyqtSignal(bool)
    initial_read_requested = QtCore.pyqtSignal()

    def __init__(self, language: LanguageManager, *, workspace_managed: bool = False) -> None:
        super().__init__(language)
        self._workspace_managed = workspace_managed
        self._status_key: str | None = None

        layout = QtWidgets.QVBoxLayout(self)
        self.status = QtWidgets.QLabel()
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.entry_group = QtWidgets.QGroupBox()
        entry = QtWidgets.QGridLayout(self.entry_group)
        self.product = QtWidgets.QComboBox()
        self.product.setObjectName("manualDemoProduct")
        self.product.setMinimumContentsLength(12)
        self.product.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLength)
        self.product.currentIndexChanged.connect(self._sync_controls)
        self.direction = QtWidgets.QComboBox()
        self.direction.addItem("", "BUY")
        self.direction.addItem("", "SELL")
        self.direction.setCurrentIndex(-1)
        self.direction.currentIndexChanged.connect(self._sync_controls)
        self.quantity = QtWidgets.QLineEdit()
        self.quantity.textChanged.connect(self._sync_controls)
        self.stop_distance = QtWidgets.QLineEdit()
        self.stop_distance.textChanged.connect(self._sync_controls)
        self.limit_distance = QtWidgets.QLineEdit()
        self.limit_distance.textChanged.connect(self._sync_controls)
        self._product_label = QtWidgets.QLabel()
        self._direction_label = QtWidgets.QLabel()
        self._quantity_label = QtWidgets.QLabel()
        self._stop_distance_label = QtWidgets.QLabel()
        self._limit_distance_label = QtWidgets.QLabel()
        self._knockout_note = QtWidgets.QLabel()
        self._knockout_note.setWordWrap(True)
        self._knockout_note.setProperty("role", "secondary")
        self.stop_estimate = QtWidgets.QLabel()
        self.limit_estimate = QtWidgets.QLabel()
        for estimate in (self.stop_estimate, self.limit_estimate):
            estimate.setWordWrap(True)
            estimate.setProperty("role", "secondary")
        self._product_label.setBuddy(self.product)
        entry.addWidget(self._product_label, 0, 0, 1, 4)
        entry.addWidget(self.product, 1, 0, 1, 4)
        entry.addWidget(self._knockout_note, 2, 0, 1, 4)
        for column, (label, field) in enumerate((
            (self._direction_label, self.direction),
            (self._quantity_label, self.quantity),
            (self._stop_distance_label, self.stop_distance),
            (self._limit_distance_label, self.limit_distance),
        )):
            label.setBuddy(field)
            entry.addWidget(label, 3, column)
            entry.addWidget(field, 4, column)
            entry.setColumnStretch(column, 1)
        entry.addWidget(self.stop_estimate, 5, 2)
        entry.addWidget(self.limit_estimate, 5, 3)
        self.arm_openings = QtWidgets.QCheckBox()
        self.arm_openings.toggled.connect(self._toggle_openings)
        entry.addWidget(self.arm_openings, 6, 0, 1, 3)
        self.arm_openings.setVisible(not workspace_managed)
        self.prepare_open = QtWidgets.QPushButton()
        self.prepare_open.clicked.connect(self._prepare_open)
        entry.addWidget(self.prepare_open, 6, 3)
        layout.addWidget(self.entry_group)

        controls = QtWidgets.QHBoxLayout()
        self._positions_label = QtWidgets.QLabel()
        controls.addWidget(self._positions_label, stretch=1)
        self.refresh = QtWidgets.QPushButton()
        self.refresh.clicked.connect(self.refresh_requested)
        controls.addWidget(self.refresh)
        self.reconcile = QtWidgets.QPushButton()
        self.reconcile.clicked.connect(self.reconcile_requested)
        controls.addWidget(self.reconcile)
        layout.addLayout(controls)

        self.positions = ManualDemoPositionsTable(language)
        self.positions.itemSelectionChanged.connect(self._position_selected)
        layout.addWidget(self.positions, stretch=1)

        actions = QtWidgets.QHBoxLayout()
        self.stop_level = QtWidgets.QLineEdit()
        self.stop_level.textChanged.connect(self._sync_controls)
        self._stop_level_label = QtWidgets.QLabel()
        self._stop_level_label.setBuddy(self.stop_level)
        actions.addWidget(self._stop_level_label)
        actions.addWidget(self.stop_level)
        self.prepare_stop = QtWidgets.QPushButton()
        self.prepare_stop.clicked.connect(self._prepare_stop)
        actions.addWidget(self.prepare_stop)
        actions.addStretch(1)
        self.prepare_close = QtWidgets.QPushButton()
        self.prepare_close.clicked.connect(self._prepare_close)
        actions.addWidget(self.prepare_close)
        layout.addLayout(actions)

        self.set_candidates(())
        self.set_status_key("manual_demo.unavailable")
        self.retranslate_ui()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._workspace_managed and self._scope is not None:
            self.initial_read_requested.emit()

    def set_opening_visible(self, visible: bool) -> None:
        self.entry_group.setVisible(visible)
        self._sync_controls()

    def set_context(self, scope: str | None) -> None:
        """Invalidate the previous snapshot and any displayed confirmation on scope change."""

        if scope == self._scope:
            return
        self._scope = scope
        self._invalidate_confirmation()
        self.set_candidates(())
        self.set_positions(())
        self.direction.setCurrentIndex(-1)
        self.quantity.clear()
        self.stop_distance.clear()
        self.limit_distance.clear()
        self.stop_level.clear()
        self.set_openings_blocked(True)
        self.set_status_key("manual_demo.ready" if scope else "manual_demo.unavailable")
        self._sync_controls()
        if self._workspace_managed and scope is not None and self.isVisible():
            self.initial_read_requested.emit()

    def set_candidates(self, candidates: tuple[tuple[str, str], ...]) -> None:
        selected = self.product.currentData()
        with QtCore.QSignalBlocker(self.product):
            self.product.clear()
            self.product.addItem(self._language.text("manual_demo.product_prompt"), None)
            for epic, name in candidates:
                self.product.addItem(f"{name} [{epic}]" if name else epic, epic)
            existing = self.product.findData(selected)
            self.product.setCurrentIndex(max(0, existing))
        self._sync_controls()

    def set_positions(self, rows: tuple[ManualDemoPositionRow, ...]) -> None:
        previous = self.positions.selected_position()
        self.positions.set_positions(rows)
        current = self.positions.selected_position()
        if current is None or current != previous:
            self.stop_level.clear()
        self._sync_controls()

    def set_status(self, text: str) -> None:
        self._status_key = None
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def set_status_key(self, key: str) -> None:
        self._status_key = key
        self.status.setText(self._text(key) if key else "")
        self.status.setVisible(bool(key))

    def retranslate_ui(self) -> None:
        text = self._text
        widgets = {
            "entry_group": self.entry_group,
            "product": self._product_label,
            "direction": self._direction_label,
            "quantity": self._quantity_label,
            "stop_distance": self._stop_distance_label,
            "limit_distance": self._limit_distance_label,
            "knockout_note": self._knockout_note,
            "arm_openings": self.arm_openings,
            "prepare_open": self.prepare_open,
            "positions": self._positions_label,
            "refresh": self.refresh,
            "reconcile": self.reconcile,
            "stop_level": self._stop_level_label,
            "prepare_stop": self.prepare_stop,
            "prepare_close": self.prepare_close,
        }
        for field, widget in widgets.items():
            label = text(f"manual_demo.{field}")
            if isinstance(widget, QtWidgets.QGroupBox):
                widget.setTitle(label)
            else:
                widget.setText(label)
        self.product.setItemText(0, text("manual_demo.product_prompt"))
        self.direction.setItemText(0, text("manual_demo.buy"))
        self.direction.setItemText(1, text("manual_demo.sell"))
        self.direction.setPlaceholderText(text("manual_demo.direction_prompt"))
        self.limit_distance.setPlaceholderText(text("manual_demo.limit_placeholder"))
        for estimate in (self.stop_estimate, self.limit_estimate):
            estimate.setToolTip(text("manual_demo.estimate_tooltip"))
        self.positions.retranslate_ui()
        if self._status_key is not None:
            self.set_status_key(self._status_key)
        self._sync_controls()

    def _position_selected(self) -> None:
        self.stop_level.clear()
        self._sync_controls()

    def _sync_controls(self, *_args: object) -> None:
        ready = bool(self._scope) and not self._busy
        allowed = self._can_mutate()
        can_open = allowed and not self._openings_blocked and not self.entry_group.isHidden()
        self.arm_openings.setEnabled(allowed)
        for field in (
            self.product, self.direction, self.quantity, self.stop_distance, self.limit_distance
        ):
            field.setEnabled(can_open)
        limit = self.limit_distance.text().strip()
        self.prepare_open.setEnabled(
            can_open
            and bool(self.product.currentData())
            and bool(self.direction.currentData())
            and _positive_input(self.quantity.text()) is not None
            and _positive_input(self.stop_distance.text()) is not None
            and (not limit or _positive_input(limit) is not None)
        )
        self._sync_estimates()
        selected = self.positions.selected_position()
        can_manage = allowed and selected is not None and selected.manageable
        can_tighten = can_manage and selected.stop_editable
        self.stop_level.setEnabled(can_tighten)
        self.prepare_stop.setEnabled(
            can_tighten and _positive_input(self.stop_level.text()) is not None
        )
        self.prepare_close.setEnabled(can_manage)
        self.refresh.setEnabled(ready)
        self.reconcile.setEnabled(ready and self._reconciliation_required)

    def _sync_estimates(self) -> None:
        eligible = bool(self._scope) and self.product.currentData() == PILOT_EPIC
        size = self.quantity.text() if eligible else ""
        decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
        for field, estimate, kind, sign in (
            (self.stop_distance, self.stop_estimate, "stop", -1),
            (self.limit_distance, self.limit_estimate, "limit", 1),
        ):
            amount = preview_pilot_cfd_amount(size, field.text()) if eligible else None
            value = (
                "—" if amount is None
                else f"{format_money(sign * amount, decimal_point=decimal_point, signed=True)} EUR"
            )
            estimate.setText(self._language.text(f"manual_demo.{kind}_estimate").format(value=value))

    def _toggle_openings(self, armed: bool) -> None:
        if not self._can_mutate():
            self.set_openings_blocked(True)
            return
        self._openings_blocked = not armed
        self._sync_controls()
        self.openings_blocked_changed.emit(not armed)

    def _prepare_open(self) -> None:
        if not self.prepare_open.isEnabled():
            return
        size = _positive_input(self.quantity.text())
        stop = _positive_input(self.stop_distance.text())
        limit = self.limit_distance.text().strip()
        limit_distance = _positive_input(limit) if limit else ""
        if size is not None and stop is not None and limit_distance is not None:
            self.open_prepare_requested.emit(
                self.product.currentData(), self.direction.currentData(), size, stop, limit_distance
            )

    def _prepare_stop(self) -> None:
        if not self.prepare_stop.isEnabled():
            return
        position = self.positions.selected_position()
        stop = _positive_input(self.stop_level.text())
        if position is not None and stop is not None:
            self.stop_prepare_requested.emit(position.position_id, stop)

    def _prepare_close(self) -> None:
        if not self.prepare_close.isEnabled():
            return
        position = self.positions.selected_position()
        if position is not None:
            self.close_prepare_requested.emit(position.position_id)


def _positive_input(value: str) -> str | None:
    normalized = value.strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", normalized) or Decimal(normalized) <= 0:
        return None
    return normalized
