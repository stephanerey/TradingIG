"""Réglages expérimentaux par compte. Aucun accès aux services d'ordre."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.v2.risk import Account, Profile, RiskBook

# UI percentages, raw fractions in files and in risk calculations.
_FIELDS = {
    "max_trade_risk_fraction": ("Risque par position", "%"),
    "max_open_and_reserved_risk_fraction": ("Risque ouvert et réservé", "%"),
    "max_daily_loss_fraction": ("Perte par jour", "%"),
    "max_weekly_loss_fraction": ("Perte par semaine", "%"),
    "max_drawdown_fraction": ("Baisse depuis le sommet", "%"),
    "max_openings_daily": ("Ouvertures par jour", "entier"),
    "max_openings_per_underlying_daily": ("Par sous-jacent et jour", "entier"),
    "suspend_after_consecutive_losses": ("Pertes consécutives", "entier"),
    "min_net_reward_to_risk": ("Gain net / risque minimal", "ratio"),
    "max_target_cost_fraction_of_gross": ("Frais / gain brut maximal", "%"),
}
_BOUNDS = {"%": "0 à 100 %", "entier": "entier ≥ 1", "ratio": "ratio > 0"}


class RiskSettings(QtWidgets.QWidget):
    """Import and restore stage a draft. Only an explicit save creates a new revision."""

    changed = QtCore.pyqtSignal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.book: RiskBook | None = None
        self.account: Account | None = None
        self.current = Profile()
        self.fields: dict[str, QtWidgets.QLineEdit] = {}
        root = QtWidgets.QVBoxLayout(self)
        self.heading = QtWidgets.QLabel()
        self.heading.setWordWrap(True)
        root.addWidget(self.heading)
        self.panel = QtWidgets.QWidget()
        root.addWidget(self.panel)
        layout = QtWidgets.QVBoxLayout(self.panel)
        layout.setContentsMargins(0, 0, 0, 0)
        self.history = QtWidgets.QComboBox()
        self.history.setAccessibleName("Versions du profil")
        self.history.activated[int].connect(self._load_history)
        layout.addWidget(self.history)
        grid = QtWidgets.QGridLayout()
        for row, (key, (label, unit)) in enumerate(_FIELDS.items()):
            caption = QtWidgets.QLabel(label)
            caption.setWordWrap(True)
            edit = QtWidgets.QLineEdit()
            edit.setAccessibleName(label)
            edit.setAlignment(QtCore.Qt.AlignRight)
            edit.setMaxLength(32)
            edit.setMaximumWidth(140)
            caption.setBuddy(edit)
            self.fields[key] = edit
            grid.addWidget(caption, row, 0)
            grid.addWidget(edit, row, 1)
            grid.addWidget(QtWidgets.QLabel(_BOUNDS[unit]), row, 2)
        grid.setColumnStretch(0, 1)
        layout.addLayout(grid)
        actions = QtWidgets.QHBoxLayout()
        self.load = QtWidgets.QPushButton("Importer…")
        self.reset = QtWidgets.QPushButton("Par défaut")
        self.save = QtWidgets.QPushButton("Appliquer")
        self.load.clicked.connect(self._import)
        self.reset.clicked.connect(lambda: self._draft(Profile()))
        self.save.clicked.connect(self._save)
        for action in (self.load, self.reset, self.save):
            actions.addWidget(action)
        layout.addLayout(actions)
        self.reason = QtWidgets.QComboBox()
        self.reason.addItems(["Pertes consécutives", "Drawdown"])
        self.reason.setAccessibleName("Motif de suspension à examiner")
        self.report = QtWidgets.QLineEdit()
        self.report.setPlaceholderText("Compte rendu de la revue, sans donnée sensible")
        self.report.setAccessibleName("Compte rendu de la revue humaine")
        self.review = QtWidgets.QPushButton("Examiner la reprise…")
        self.review.clicked.connect(self._review)
        review = QtWidgets.QHBoxLayout()
        review.addWidget(self.reason)
        review.addWidget(self.review)
        layout.addSpacing(8)
        layout.addLayout(review)
        layout.addWidget(self.report)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(QtCore.Qt.PlainText)
        root.addWidget(self.status)
        root.addStretch()
        self.bind(None, None)

    def bind(self, book: RiskBook | None, account: Account | None) -> None:
        prior = self.account
        previous = self.book
        self.book, self.account = book, account
        enabled = bool(
            book and account and account.confirmed and account.environment in ("DEMO", "SIMULATION")
        )
        self.panel.setEnabled(enabled)
        if not enabled:
            self.heading.setText("Sélectionnez un compte DÉMO ou de simulation confirmé.")
            self.report.clear()
            self.history.clear()
            self._draft(Profile())
            self.status.clear()
            return
        if (
            prior
            and self.book is previous
            and prior.scope == account.scope
            and self.history.count()
        ):
            return  # refresh the latest account without overwriting an edit
        self.report.clear()
        self._refresh()

    def _refresh(self) -> None:
        try:
            self.current = self.book.get_profile(self.account)
            versions = self.book.profile_history(self.account) or (self.current,)
        except (ValueError, sqlite3.Error):
            self.status.setText("Lecture des protections impossible.")
            self.panel.setEnabled(False)
            return
        self.history.clear()
        for i, p in reversed(list(enumerate(versions, 1))):
            self.history.addItem(f"Version {i} · {p.profile_id} · {p.version[:8]}", p)
        self._draft(self.current)
        self.heading.setText(
            f"{self.account.environment} · compte …{self.account.scope[-6:]} · profil expérimental"
        )
        self.status.setText(
            "Les limites antérieures plus strictes restent applicables. "
            "Un changement de profil ne réarme aucune entrée."
        )

    def _load_history(self, index: int) -> None:
        self._draft(self.history.itemData(index))

    def _draft(self, profile: Profile) -> None:
        self._profile_id = profile.profile_id
        for key, edit in self.fields.items():
            value = getattr(profile, key)
            if _FIELDS[key][1] == "%":
                value *= 100
            text = str(value) if type(value) is int else format(value.normalize(), "f")
            edit.setText(text.replace(".", ","))
        self.status.setText("Brouillon chargé. Cliquez sur Appliquer pour le valider.")

    def _import(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Importer un profil", "", "JSON (*.json)"
        )
        if path:
            try:
                self._draft(Profile.from_json(Path(path).read_text(encoding="utf-8-sig")))
            except (OSError, ValueError, ArithmeticError):
                self.status.setText("Profil illisible ou incompatible. Réglages inchangés.")

    def _save(self) -> None:
        values = {}
        for key, edit in self.fields.items():
            name, unit = _FIELDS[key]
            try:
                raw = edit.text().strip().replace(",", ".")
                value = int(raw) if unit == "entier" else Decimal(raw)
                if unit == "%":
                    value /= 100
                values[key] = value
                Profile(**{key: value})
            except (ValueError, ArithmeticError):
                edit.setFocus()
                self.status.setText(f"{name} · {_BOUNDS[unit]} requis")
                return
        try:
            draft = Profile(profile_id=self._profile_id, **values)
            self.book.save_profile(
                self.account,
                draft,
                datetime.now(UTC),
                expected_version=self.current.version,
            )
        except (ArithmeticError, ValueError, sqlite3.Error):
            self.status.setText("Enregistrement refusé. Vérifiez la version et les valeurs.")
            return
        self._refresh()
        self.status.setText("Profil appliqué. Aucun ordre activé.")
        self.changed.emit()

    def _review(self) -> None:
        text = self.report.text().strip()
        if not text:
            self.status.setText("Un compte rendu humain est requis avant toute décision.")
            return
        reason = self.reason.currentText()
        account = self.account
        dialog = QtWidgets.QMessageBox
        answer = dialog.question(
            self,
            "Décision humaine",
            f"{reason} · approuver un nouveau cycle de contrôle si les conditions sont réunies ? "
            "Les autres suspensions restent effectives. Aucun ordre ne sera réarmé.",
            dialog.Yes | dialog.No | dialog.Cancel,
            dialog.Cancel,
        )
        if answer == dialog.Cancel or self.account is None or self.account.scope != account.scope:
            return
        try:
            result = self.book.review(
                self.account,
                datetime.now(UTC),
                reason=reason,
                report=text,
                approved=answer == dialog.Yes,
            )
        except (ValueError, sqlite3.Error):
            self.status.setText("Revue refusée. Vérifiez le verrou et le compte rendu.")
            return
        self.report.clear()
        self.status.setText(
            "Revue enregistrée. "
            + (" · ".join(result.reasons) if result.reasons else "Aucun ordre réarmé.")
        )
        self.changed.emit()
