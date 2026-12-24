"""Passive intraday detail for the exact contract selected in the daily workspace."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt5 import QtCore, QtWidgets

if TYPE_CHECKING:
    from trading_ig_assistant.app.intraday_monitor import IntradayRow


def _text(name: str, role: str = "") -> QtWidgets.QLabel:
    label = QtWidgets.QLabel()
    label.setObjectName(name)
    if role:
        label.setProperty("role", role)
    label.setTextFormat(QtCore.Qt.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
    label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
    return label


class IntradayPanel(QtWidgets.QScrollArea):
    """No ticket, transport, credentials or independent decision logic."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("intradaySimulation")
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        surface = QtWidgets.QWidget()
        self.setWidget(surface)
        layout = QtWidgets.QVBoxLayout(surface)
        layout.setContentsMargins(8, 7, 8, 8)
        layout.setSpacing(6)
        self._header = _text("intradayHeader", "accountIdentity")
        self._header.setText("Simulation locale · Aucun envoi à IG")
        layout.addWidget(self._header)
        self._instrument = _text("intradayContract", "secondary")
        layout.addWidget(self._instrument)

        box = QtWidgets.QFrame()
        box.setProperty("role", "accountMetric")
        layout.addWidget(box)
        primary = QtWidgets.QVBoxLayout(box)
        primary.setContentsMargins(8, 6, 8, 7)
        primary.setSpacing(3)
        self._direction = _text("intradayDecision", "accountIdentity")
        self._next = _text("intradayNext")
        primary.addWidget(self._direction)
        primary.addWidget(self._next)

        self._facts = QtWidgets.QWidget()
        layout.addWidget(self._facts)
        fields = QtWidgets.QGridLayout(self._facts)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setHorizontalSpacing(8)
        fields.setVerticalSpacing(4)
        self._values = []
        for i, (name, title) in enumerate(
            (
                ("Price", "Prix de référence"),
                ("Duration", "Durée"),
                ("Advice", "Avis IA"),
                ("Money", "Faisabilité en €"),
            )
        ):
            caption = QtWidgets.QLabel(title)
            caption.setProperty("role", "secondary")
            fields.addWidget(caption, i, 0, QtCore.Qt.AlignTop)
            value = _text(f"intraday{name}")
            value.setAccessibleName(title)
            fields.addWidget(value, i, 1)
            self._values.append(value)
        fields.setColumnStretch(1, 1)
        self._detail = _text("intradayDetail")
        self._detail.setContentsMargins(0, 4, 0, 0)
        fields.addWidget(self._detail, len(self._values), 0, 1, 2)
        layout.addStretch(1)
        self._epic = ""
        self._content = None
        self.display("", None, "Sélectionner un contrat suivi.")

    def display(self, epic: str, row: IntradayRow | None, notice: str = "") -> None:
        if row is not None and row.epic != epic:
            row = None
            notice = "Contrat sélectionné en attente de données."
        key = (epic, row, notice)
        if key == self._content:
            return
        self._content = key
        if epic != self._epic:
            self.verticalScrollBar().setValue(0)
            self._epic = epic
        self._instrument.setText(f"{epic} · Signal M5 · Tendance M15" if epic else "")
        self._instrument.setVisible(bool(epic))
        self._direction.setText(
            " · ".join(filter(None, (row.side, row.reason)))
            if row
            else notice or "En attente de données."
        )
        self._next.setText(f"Suite · {row.next_step}" if row and row.next_step else "")
        self._next.setVisible(bool(row and row.next_step))
        self._facts.setVisible(row is not None)
        if row is not None:
            values = (row.price, row.duration, row.advice, row.money)
            for label, value in zip(self._values, values, strict=True):
                if label.text() != (value or "—"):
                    label.setText(value or "—")
            if self._detail.text() != row.detail:
                self._detail.setText(row.detail)
        else:
            for label in (*self._values, self._detail):
                label.clear()
