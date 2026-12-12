"""Observed Barrière contract and local estimates from the read-only IG details path."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from math import ceil

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.barrier_demo import DemoBarrierObservation
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.utils.money import format_money


class DemoBarrierPanel(QtWidgets.QGroupBox):
    def __init__(self, language: LanguageManager, now: Callable[[], datetime]) -> None:
        super().__init__()
        self.setObjectName("demoBarrierObservation")
        self._language = language
        self._now = now
        self._scope: tuple[str, str, str] | None = None
        self._observation: DemoBarrierObservation | None = None
        self._expiry_timer = QtCore.QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.timeout.connect(self._refresh)

        layout = QtWidgets.QVBoxLayout(self)
        self.contract = self._label()
        self.quote = self._label()
        self.status = self._label()
        self.constraints = self._label()
        layout.addWidget(self.contract)
        layout.addWidget(self.quote)
        fields = QtWidgets.QHBoxLayout()
        self.quantity_label = QtWidgets.QLabel()
        self.quantity = QtWidgets.QDoubleSpinBox()
        self.quantity.setDecimals(4)
        self.quantity.setRange(0.0001, 100000)
        self.quantity.setValue(1)
        self.quantity_label.setBuddy(self.quantity)
        fields.addWidget(self.quantity_label)
        fields.addWidget(self.quantity)
        self.target_label = QtWidgets.QLabel()
        self.target = QtWidgets.QDoubleSpinBox()
        self.target.setDecimals(4)
        self.target.setRange(0, 1000000)
        self.target_label.setBuddy(self.target)
        fields.addWidget(self.target_label)
        fields.addWidget(self.target)
        fields.addStretch(1)
        layout.addLayout(fields)
        layout.addWidget(self.status)
        layout.addWidget(self.constraints)
        self.quantity.valueChanged.connect(self._refresh)
        self.target.valueChanged.connect(self._refresh)
        self.hide()
        self.retranslate_ui()

    def set_contract(
        self, scope: tuple[str, str, str] | None, observation: DemoBarrierObservation | None,
    ) -> None:
        if scope == self._scope and observation == self._observation:
            return
        same_contract = scope == self._scope
        self._scope, self._observation = scope, observation
        if not same_contract:
            with QtCore.QSignalBlocker(self.quantity), QtCore.QSignalBlocker(self.target):
                self.quantity.setValue(1)
                self.target.setValue(0)
        self.setVisible(scope is not None)
        self._set_title()
        self._refresh()

    def retranslate_ui(self) -> None:
        tr = self._language.text
        self._set_title()
        self.quantity.setLocale(QtCore.QLocale(self._language.locale))
        self.target.setLocale(self.quantity.locale())
        self.quantity_label.setText(tr("barrier_demo.quantity"))
        self.target_label.setText(tr("barrier_demo.target"))
        self.target.setSpecialValueText(tr("barrier_demo.none"))
        self.constraints.setText(tr("barrier_demo.constraints"))
        self._refresh()

    def _set_title(self) -> None:
        environment = self._scope[0] if self._scope else "DEMO"
        self.setTitle(self._language.text("barrier_demo.title", ig_environment=environment))

    def showEvent(self, event: QtCore.QEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh()

    def hideEvent(self, event: QtCore.QEvent) -> None:  # noqa: N802
        self._expiry_timer.stop()
        super().hideEvent(event)

    def _refresh(self) -> None:
        self._expiry_timer.stop()
        tr = self._language.text
        row = self._observation
        now = self._now()
        if row is None:
            self.contract.clear()
            self.quote.clear()
            self.quantity.setEnabled(False)
            self.target.setEnabled(False)
            self.status.setText(tr("barrier_demo.awaiting_details"))
            return
        em = "—"
        separator = self.quantity.locale().decimalPoint()
        exposure = tr(f"barrier_demo.exposure.{row.exposure or 'unknown'}")
        if row.exposure_from_label:
            exposure += tr("barrier_demo.from_label")
        self.contract.setText(tr("barrier_demo.contract").format(
            side=exposure, ko=_points(row.knockout, separator), expiry=row.expiry or em,
            state=row.status or em,
        ))
        self.quote.setText(tr("barrier_demo.quote").format(
            premium=_points(row.offer, separator),
            time=_time(row.quoted_at_utc), received=_time(row.received_at_utc),
            source=tr(f"barrier_demo.source.{row.quote_source}"),
            unit_value=(
                f"{format_money(row.value_per_point, decimal_point=separator)} {row.currency}"
                if row.value_per_point is not None and row.currency else em
            ),
        ))
        target = Decimal(str(self.target.value()))
        estimate = row.estimate(
            quantity=Decimal(str(self.quantity.value())), target=target, now=now,
        )
        self.quantity.setEnabled(estimate is not None)
        self.target.setEnabled(estimate is not None)
        if estimate is None:
            missing = []
            if row.knockout is None:
                missing.append(tr("barrier_demo.missing.ko"))
            if row.offer is None:
                missing.append(tr("barrier_demo.missing.premium"))
            if row.value_per_point is None or row.currency is None:
                missing.append(tr("barrier_demo.missing.value"))
            if not row.has_fresh_quote(now):
                missing.append(tr("barrier_demo.missing.time"))
            self.status.setText(tr("barrier_demo.unavailable").format(fields=", ".join(missing)))
            return
        prime, outcome = estimate
        self.status.setText(tr("barrier_demo.estimate").format(
            prime=format_money(prime, decimal_point=separator),
            loss=format_money(-prime, decimal_point=separator, signed=True),
            target=(
                f"{format_money(outcome, decimal_point=separator, signed=True)} {row.currency}"
                if outcome is not None else em
            ),
            currency=row.currency,
        ))
        expires = row.quote_expires_at_utc
        if self.isVisible() and expires is not None:
            self._expiry_timer.start(max(1, ceil((expires - now).total_seconds() * 1000)))

    @staticmethod
    def _label() -> QtWidgets.QLabel:
        label = QtWidgets.QLabel()
        label.setWordWrap(True)
        label.setTextFormat(QtCore.Qt.PlainText)
        return label


def _points(value: Decimal | None, decimal_point: str) -> str:
    return format(value, "f").replace(".", decimal_point) if value is not None else "—"


def _time(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S UTC") if value is not None else "—"
