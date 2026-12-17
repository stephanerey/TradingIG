"""Native CFD working orders on the scoped IG DEMO session."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_SIZE
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoController,
    ManualDemoWorkingOrderRow,
    ManualDemoWorkingOrdersSnapshot,
)
from trading_ig_assistant.services.manual_demo_execution import preview_pilot_cfd_amount
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.manual_demo_panel import (
    ManualDemoConfirmationPanel,
    _positive_input,
)
from trading_ig_assistant.utils.money import format_money


class ManualDemoWorkingOrdersPanel(ManualDemoConfirmationPanel):
    _columns = ("epic", "direction", "type", "size", "entry", "stop", "target", "expiry")

    def __init__(self, language: LanguageManager, controller: ManualDemoController) -> None:
        super().__init__(language)
        self._controller = controller
        self._snapshot: ManualDemoWorkingOrdersSnapshot | None = None
        self._statuses = ""
        self._read_timer = QtCore.QTimer(self)
        self._read_timer.setSingleShot(True)
        self._read_timer.timeout.connect(self._read_if_visible)

        layout = QtWidgets.QVBoxLayout(self)
        toolbar = QtWidgets.QHBoxLayout()
        self.heading = QtWidgets.QLabel()
        toolbar.addWidget(self.heading, stretch=1)
        self.refresh = QtWidgets.QPushButton()
        self.refresh.clicked.connect(controller.refresh_working_orders)
        self.reconcile = QtWidgets.QPushButton()
        self.reconcile.clicked.connect(controller.reconcile)
        toolbar.addWidget(self.refresh)
        toolbar.addWidget(self.reconcile)
        layout.addLayout(toolbar)
        self.status = QtWidgets.QLabel()
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.orders = QtWidgets.QTableWidget(0, len(self._columns))
        self.orders.setObjectName("manualDemoWorkingOrders")
        self.orders.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.orders.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.orders.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.orders.verticalHeader().hide()
        header = self.orders.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.orders.itemSelectionChanged.connect(self._sync_controls)
        layout.addWidget(self.orders, stretch=1)

        selection_actions = QtWidgets.QHBoxLayout()
        selection_actions.addStretch(1)
        self.edit_order = QtWidgets.QPushButton()
        self.edit_order.clicked.connect(self._edit_order)
        self.cancel_order = QtWidgets.QPushButton()
        self.cancel_order.clicked.connect(self._cancel_order)
        selection_actions.addWidget(self.edit_order)
        selection_actions.addWidget(self.cancel_order)
        layout.addLayout(selection_actions)

        self.new_order = QtWidgets.QGroupBox()
        fields = QtWidgets.QGridLayout(self.new_order)
        self.direction = QtWidgets.QComboBox()
        self.direction.addItem("", "BUY")
        self.direction.addItem("", "SELL")
        self.direction.setCurrentIndex(-1)
        self.order_type = QtWidgets.QComboBox()
        self.order_type.addItem("", "LIMIT")
        self.order_type.addItem("", "STOP")
        self.size = QtWidgets.QLineEdit(format(PILOT_SIZE, "f"))
        self.entry_level = QtWidgets.QLineEdit()
        self.stop_distance = QtWidgets.QLineEdit()
        self.limit_distance = QtWidgets.QLineEdit()
        self._labels: dict[str, QtWidgets.QLabel] = {}
        for index, (key, widget) in enumerate((
            ("direction", self.direction), ("type", self.order_type), ("size", self.size),
            ("entry", self.entry_level), ("stop", self.stop_distance),
            ("target", self.limit_distance),
        )):
            row, column = divmod(index, 3)
            label = self._labels[key] = QtWidgets.QLabel()
            label.setBuddy(widget)
            fields.addWidget(label, row * 2, column)
            fields.addWidget(widget, row * 2 + 1, column)
        for editor in (self.size, self.entry_level, self.stop_distance, self.limit_distance):
            editor.textChanged.connect(self._sync_controls)
        self.direction.currentIndexChanged.connect(self._sync_controls)
        self.order_type.currentIndexChanged.connect(self._sync_controls)

        self.expiry_enabled = QtWidgets.QCheckBox()
        self.expiry_enabled.toggled.connect(self._sync_controls)
        self.expiry = QtWidgets.QDateTimeEdit()
        self.expiry.setTimeSpec(QtCore.Qt.UTC)
        self.expiry.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.expiry.setCalendarPopup(True)
        self._reset_expiry()
        fields.addWidget(self.expiry_enabled, 4, 0)
        fields.addWidget(self.expiry, 4, 1)
        self.prepare_order = QtWidgets.QPushButton()
        self.prepare_order.clicked.connect(self._prepare_order)
        fields.addWidget(self.prepare_order, 4, 2)
        self.estimates = QtWidgets.QLabel()
        self.estimates.setWordWrap(True)
        fields.addWidget(self.estimates, 5, 0, 1, 3)
        layout.addWidget(self.new_order)
        self.arm_openings = QtWidgets.QCheckBox()
        self.arm_openings.toggled.connect(lambda armed: controller.set_openings_blocked(not armed))
        layout.addWidget(self.arm_openings)
        self.arm_openings.setVisible(not controller.workspace_managed)
        self.expiry.dateTimeChanged.connect(self._sync_controls)

        self.confirmation_requested.connect(controller.confirm)
        self.confirmation_cancelled.connect(controller.cancel_confirmation)
        controller.busy_changed.connect(self.set_busy)
        controller.context_changed.connect(self._set_scope)
        controller.environment_changed.connect(self.set_environment)
        controller.openings_blocked_changed.connect(self.set_openings_blocked)
        controller.reconciliation_required_changed.connect(self.set_reconciliation_required)
        controller.working_orders_changed.connect(self._set_snapshot)
        controller.status_changed.connect(self._set_status)
        self.retranslate_ui()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._schedule_read()

    def retranslate_ui(self) -> None:
        tr = self._text
        self.heading.setText(tr("manual_demo.pending.heading"))
        self.new_order.setTitle(tr("manual_demo.pending.new"))
        self.refresh.setText(tr("manual_demo.refresh"))
        self.reconcile.setText(tr("manual_demo.reconcile"))
        self.edit_order.setText(tr("manual_demo.pending.edit"))
        self.cancel_order.setText(tr("manual_demo.pending.cancel"))
        self.prepare_order.setText(tr("manual_demo.pending.prepare"))
        self.arm_openings.setText(tr("manual_demo.arm_openings"))
        self.arm_openings.setToolTip(tr("manual_demo.pending.native"))
        self.expiry_enabled.setText(tr("manual_demo.pending.expiry_enabled"))
        self.limit_distance.setPlaceholderText(tr("manual_demo.limit_placeholder"))
        self.direction.setItemText(0, tr("manual_demo.buy"))
        self.direction.setItemText(1, tr("manual_demo.sell"))
        self.order_type.setItemText(0, tr("manual_demo.pending.type.limit"))
        self.order_type.setItemText(1, tr("manual_demo.pending.type.stop"))
        self.order_type.setToolTip(tr("manual_demo.pending.type_hint"))
        for key, label in self._labels.items():
            label.setText(tr(f"manual_demo.pending.{key}"))
        self.orders.setHorizontalHeaderLabels([
            tr(f"manual_demo.pending.column.{field}" if field in {"entry", "stop", "target"}
               else f"manual_demo.pending.{field}")
            for field in self._columns
        ])
        for field in ("entry", "stop", "target"):
            self.orders.horizontalHeaderItem(self._columns.index(field)).setToolTip(
                tr(f"manual_demo.pending.{field}")
            )
        self._render_rows()
        self._sync_controls()

    def set_opening_visible(self, visible: bool) -> None:
        self.new_order.setVisible(visible)
        self.arm_openings.setVisible(visible and not self._controller.workspace_managed)
        self._sync_controls()

    def _set_scope(self, scope: str | None) -> None:
        if self._scope == scope:
            return
        self._scope = scope
        self._invalidate_confirmation()
        self._set_snapshot(None)
        self.direction.setCurrentIndex(-1)
        self.size.setText(format(PILOT_SIZE, "f"))
        self.entry_level.clear()
        self.stop_distance.clear()
        self.limit_distance.clear()
        self.expiry_enabled.setChecked(False)
        self._reset_expiry()

    def _reset_expiry(self) -> None:
        self.expiry.setDateTime(QtCore.QDateTime.currentDateTimeUtc().addSecs(3600))

    def _set_snapshot(self, snapshot: ManualDemoWorkingOrdersSnapshot | None) -> None:
        self._snapshot = snapshot if self._scope is not None else None
        self._render_rows()
        self._sync_controls()

    def _set_status(self, key: str) -> None:
        self._statuses = key
        self._sync_controls()

    def _schedule_read(self) -> None:
        if self.isVisible() and self._scope is not None and not self._busy:
            if self._snapshot is None and self._confirmation is None:
                self._read_timer.start(0)

    def _read_if_visible(self) -> None:
        if self.isVisible() and self._scope is not None and not self._busy:
            if self._confirmation is None:
                self._controller.refresh_working_orders_if_unchecked()

    def _selected(self) -> ManualDemoWorkingOrderRow | None:
        indexes = self.orders.selectionModel().selectedRows()
        if self._snapshot is None or not indexes:
            return None
        return self._snapshot.rows[indexes[0].row()]

    def _render_rows(self) -> None:
        rows = self._snapshot.rows if self._snapshot is not None else ()
        selected = self.orders.currentItem()
        selected_id = selected.data(QtCore.Qt.UserRole) if selected is not None else None
        tr = self._text
        with QtCore.QSignalBlocker(self.orders):
            self.orders.clearSelection()
            self.orders.setRowCount(len(rows))
            for index, row in enumerate(rows):
                expiry = (
                    _local_time(row.good_till_date_utc)
                    if row.good_till_date_utc is not None else (
                        tr("manual_demo.pending.gtc")
                        if row.time_in_force == "GOOD_TILL_CANCELLED" else "—"
                    )
                )
                decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
                values = (
                    f"{row.epic} · {row.currency}",
                    tr(f"manual_demo.{row.direction.lower()}"),
                    tr(f"manual_demo.pending.type.{row.order_type.lower()}"),
                    _edit_number(row.size).replace(".", decimal_point),
                    _edit_number(row.entry_level).replace(".", decimal_point),
                    _edit_number(row.stop_distance).replace(".", decimal_point) or "—",
                    _edit_number(row.limit_distance).replace(".", decimal_point) or "—", expiry,
                )
                for column, value in enumerate(values):
                    item = QtWidgets.QTableWidgetItem(value)
                    item.setData(QtCore.Qt.UserRole, row.order_id)
                    item.setToolTip(
                        value if row.manageable
                        else value + "\n" + tr("manual_demo.pending.read_only")
                    )
                    if column == self._columns.index("expiry") and row.good_till_date_utc:
                        item.setToolTip(
                            item.toolTip() + "\n"
                            + row.good_till_date_utc.strftime("%Y-%m-%d %H:%M UTC")
                        )
                    self.orders.setItem(index, column, item)
                if row.order_id == selected_id:
                    self.orders.selectRow(index)

    def _sync_controls(self, *_args: object) -> None:
        allowed = self._can_mutate()
        ready = bool(self._scope) and not self._busy
        can_create = allowed and not self._openings_blocked
        self.new_order.setEnabled(can_create)
        self.arm_openings.setEnabled(allowed)
        self.refresh.setEnabled(ready)
        self.reconcile.setEnabled(ready and self._reconciliation_required)
        self.reconcile.setVisible(bool(self._scope) and self._reconciliation_required)
        self.expiry.setEnabled(can_create and self.expiry_enabled.isChecked())
        self.prepare_order.setEnabled(
            can_create and not self.new_order.isHidden()
            and bool(self.direction.currentData())
            and all(_positive_input(editor.text()) is not None for editor in (
                self.size, self.entry_level, self.stop_distance
            ))
            and (not self.limit_distance.text().strip()
                 or _positive_input(self.limit_distance.text()) is not None)
        )
        selected = self._selected()
        manageable = allowed and selected is not None and selected.manageable
        can_edit = (
            can_create and selected is not None and selected.manageable
            and selected.stop_distance is not None
        )
        self.edit_order.setEnabled(can_edit)
        self.cancel_order.setEnabled(manageable)
        self._render_status()
        self._render_estimates()
        self._schedule_read()

    def _render_status(self) -> None:
        tr = self._text
        snapshot = self._snapshot
        self.status.setToolTip("")
        if self._scope is None:
            status = tr("manual_demo.unavailable")
        elif self._statuses:
            status = tr(self._statuses)
        elif snapshot is None:
            status = tr("manual_demo.pending.unchecked")
        elif snapshot.unavailable:
            status = tr("manual_demo.error.working_orders_unavailable")
        elif not snapshot.rows:
            status = tr("manual_demo.pending.empty")
        else:
            assert snapshot.checked_at_utc is not None
            status = tr("manual_demo.pending.checked").format(
                timestamp=_local_time(snapshot.checked_at_utc)
            )
            self.status.setToolTip(snapshot.checked_at_utc.strftime("%Y-%m-%d %H:%M:%S UTC"))
        self.status.setText(status)

    def _render_estimates(self) -> None:
        tr = self._language.text
        decimal_point = QtCore.QLocale(self._language.locale).decimalPoint()
        size = self.size.text() if self._scope is not None else ""
        loss = preview_pilot_cfd_amount(size, self.stop_distance.text())
        gain = preview_pilot_cfd_amount(size, self.limit_distance.text())
        self.estimates.setVisible(loss is not None or gain is not None)
        self.estimates.setText(tr("manual_demo.pending.estimates").format(
            loss="—" if loss is None else format_money(-loss, decimal_point=decimal_point),
            gain="—" if gain is None else format_money(
                gain, decimal_point=decimal_point, signed=True
            ),
        ))

    def _prepare_order(self) -> None:
        if not self.prepare_order.isEnabled():
            return
        self._controller.prepare_pending(
            self.direction.currentData(), self.size.text(), self.order_type.currentData(),
            self.entry_level.text(), self.stop_distance.text(), self.limit_distance.text(),
            datetime.fromtimestamp(self.expiry.dateTime().toSecsSinceEpoch(), UTC).replace(second=0)
            if self.expiry_enabled.isChecked() else None,
        )

    def _edit_order(self) -> None:
        order = self._selected()
        if order is None or not self.edit_order.isEnabled():
            return
        scope = self._scope
        tr = self._language.text
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(tr("manual_demo.pending.edit"))
        form = QtWidgets.QFormLayout(dialog)
        level = QtWidgets.QLineEdit(_edit_number(order.entry_level))
        stop = QtWidgets.QLineEdit(_edit_number(order.stop_distance))
        target = QtWidgets.QLineEdit(_edit_number(order.limit_distance))
        form.addRow(tr("manual_demo.pending.entry"), level)
        form.addRow(tr("manual_demo.pending.stop"), stop)
        form.addRow(tr("manual_demo.pending.target"), target)
        target.setPlaceholderText(tr("manual_demo.pending.keep_target"))
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText(tr("manual_demo.pending.prepare"))
        buttons.button(QtWidgets.QDialogButtonBox.Cancel).setText(tr("manual_demo.confirm_no"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if (
            dialog.exec_() == QtWidgets.QDialog.Accepted
            and scope == self._scope and self.isVisible()
        ):
            self._controller.prepare_pending_edit(
                order.order_id, level.text(), stop.text(), target.text(),
            )
        dialog.deleteLater()

    def _cancel_order(self) -> None:
        order = self._selected()
        if order is not None and self.cancel_order.isEnabled():
            self._controller.prepare_pending_cancel(order.order_id)


def _local_time(stamp: datetime) -> str:
    return stamp.astimezone().strftime("%d/%m/%Y %H:%M UTC%z")


def _edit_number(value: Decimal | None) -> str:
    return "" if value is None else format(value, "f")
