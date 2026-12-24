"""Projection du plan immuable et du ticket qui régit la décision."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from html import escape
from zoneinfo import ZoneInfo

import pyqtgraph as pg
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.v2.trigger import condition_text

PARIS = ZoneInfo("Europe/Paris")


def fmt(v, n=2):
    if v is None:
        return "—"
    return f"{v:,.{n}f}".replace(",", " ").replace(".", ",")


def money(t, value):
    return "—" if value is None else fmt(value) + " " + t.currency


def ticket_text(t, side):
    if not t:
        return "En attente des prix ou des paramètres financiers du contrat."
    maximum = "ASK maximal" if side == "BUY" else "BID minimal"
    bound = fmt(t.max_entry).removesuffix(",00")
    ratio = fmt(t.ratio, 6) if t.ratio is not None else "—"
    rows = []
    if any("ratio" in r.lower() for r in t.reasons) and t.max_entry is not None:
        rows.append(f"Ratio net insuffisant · {maximum} admissible {bound} avec ces hypothèses")
    rows.extend(t.reasons)

    def m(v):
        return money(t, v)

    def pct(x):
        return fmt(x * 100) + " %" if x is not None else "—"

    rows.extend(
        [
            f"{maximum} après frais et risque   {bound}  ·  Prix de calcul   {fmt(t.entry)}",
            f"Quantité   {fmt(t.size)}  ·  Couverture   {m(t.margin)}  ·  Budget   {m(t.budget)}",
            f"Gain brut   {m(t.gross)}  ·  Coûts cible   {m(t.cost)} ({pct(t.cost_fraction)})",
            f"Perte au stop   {m(t.risk)}  ·  Gain net   {m(t.net)}",
            f"Gain / risque   {ratio}  ·  Équilibre binaire   {pct(t.break_even)}",
            f"Spread inclus   {fmt(t.spread)} pt · {m(t.spread_cost)}  "
            f"·  Glissement   {m(t.slippage_cost)}",
            f"Commissions entrée / sortie   {m(t.commission_open)} / {m(t.commission_close)}",
            f"Financement   {m(t.financing)}  ·  Change   {m(t.conversion)}  "
            f"·  Autres   {m(t.other)}",
            f"Supplément de change cible / stop   {m(t.target_extra)} / {m(t.stop_extra)}",
            f"Coûts au stop   {m(t.stop_cost)}  ·  Perte défavorable   {m(t.adverse_risk)}",
            "Un stop non garanti peut être dépassé. Équilibre théorique pour deux issues fixes.",
            f"Profil {t.profile_version[:10]} · Conditions {t.terms_version[:14]}",
        ]
    )
    return "\n".join(rows)


def scenario_name(key):
    return {
        "breakout": "Cassure",
        "trend": "Tendance",
        "pullback": "Repli",
        "rebound": "Rebond",
        "reversal": "Retournement",
        "range": "Intervalle",
        "retest": "Cassure puis retest",
        "event": "Publication",
        "immediate": "Entrée immédiate",
        "touch": "Franchissement",
    }.get(key, key)


def _absence(book, contract, now):
    """Only show a reviewed field for this very contract. This is display-only."""
    if book is None or not contract or now is None:
        return ""
    market, epic, expiry = contract
    action = book.get(market, "action")
    if not action:
        return ""
    source = next(
        (r for r in reversed(book.history) if r.dossier_id == action.dossier_id), None
    )
    if not source or not any(
        r.get("market") == market
        and r.get("session", {}).get("epic") == epic
        and r.get("session", {}).get("expiry") == expiry
        for r in source.packet["dossier"]["markets"]
    ):
        return ""
    if reason := source.plan_rejection(market):
        state = "Plan écarté" if action.valid(now) else "Avis expiré · plan écarté"
        return f"{state} · {reason}\nAttendre une nouvelle analyse du contrat."
    if not action.valid(now):
        return "Avis expiré · attendre une nouvelle analyse du contrat."
    if action.value == "WAIT":
        return (
            f"Attente GPT · {action.reason}\n"
            "Aucun plan actif. Réexamen à la prochaine analyse autorisée."
        )
    if action.value == "REQUEST_LEVEL":
        return "Niveau demandé · aucune ouverture\n" + book.level_status(market, now)
    if action.value == "WATCH" and not any(p.epic == epic for p in source.plans):
        issues = [e for e in source.errors if e.startswith(market + " · ")]
        if issues:
            return "Plan écarté · " + " · ".join(issues) + "\nAttendre des preuves vérifiées."
    return ""


class PlanPanel(QtWidgets.QWidget):
    command = QtCore.pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.card = None
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        self.title = QtWidgets.QLabel()
        self.title.setWordWrap(True)
        self.title.setTextFormat(QtCore.Qt.PlainText)
        layout.addWidget(self.title)
        self.plot = pg.PlotWidget(background="#0c192a")
        self.plot.setMinimumSize(0, 68)
        self.plot.setMaximumHeight(210)
        self.plot.setMenuEnabled(False)
        self.plot.showGrid(x=False, y=True, alpha=0.25)
        self.plot.hideAxis("bottom")
        self.plot.hide()
        layout.addWidget(self.plot, 2)
        self.options = QtWidgets.QWidget()
        horizontal = QtWidgets.QHBoxLayout(self.options)
        horizontal.setContentsMargins(0, 0, 0, 0)
        self.checks = []
        for label in ("Zone", "Invalidation", "Stop", "Limite", "Marqueurs"):
            box = QtWidgets.QCheckBox(label)
            box.setChecked(True)
            box.toggled.connect(self.draw)
            self.checks.append(box)
            horizontal.addWidget(box)
        layout.addWidget(self.options)
        self.info = QtWidgets.QTextBrowser()
        self.info.setMinimumSize(0, 60)
        layout.addWidget(self.info, 4)
        line = QtWidgets.QHBoxLayout()
        layout.addLayout(line)
        self.actions = {}
        for name, label in (
            ("confirm", "Confirmer"),
            ("pause", "Suspendre"),
            ("resume", "Reprendre"),
            ("edit", "Modifier"),
            ("cancel", "Annuler"),
        ):
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(lambda _, verb=name: self._command(verb))
            self.actions[name] = button
            line.addWidget(button)
        self.create = QtWidgets.QPushButton("Préparer un plan local")
        line.addWidget(self.create)
        self._plot_key = None
        self.data = ()
        self.render(None)

    def _command(self, verb):
        card = self.card
        if not card:
            return
        p = card.plan
        values = {}
        if verb == "confirm":
            answer = QtWidgets.QMessageBox.question(
                self,
                "Confirmer en DÉMO",
                f"{p.epic} · {p.direction} · {fmt(card.ticket.size)}\n"
                f"Stop {fmt(p.stop)} · Limite {fmt(p.target)}\n"
                + ticket_text(card.ticket, p.direction)
                + "\nTransmettre cette ouverture à IG DÉMO ?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if answer != QtWidgets.QMessageBox.Yes:
                return
        if verb == "edit":
            dlg = QtWidgets.QDialog(self)
            dlg.setWindowTitle("Nouvelle révision manuelle · reconfirmation obligatoire")
            form = QtWidgets.QFormLayout(dlg)
            items = {}
            for key, caption, x in (
                ("entry", "Borne", p.entry),
                ("stop", "Stop", p.stop),
                ("target", "Limite", p.target),
                ("threshold", "Déclencheur", p.steps[0].threshold),
                ("invalid", "Invalidation", p.invalidation.threshold),
            ):
                items[key] = QtWidgets.QLineEdit(str(x))
                form.addRow(caption, items[key])
            buttons = QtWidgets.QDialogButtonBox(
                QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
            )
            buttons.accepted.connect(dlg.accept)
            buttons.rejected.connect(dlg.reject)
            form.addRow(buttons)
            if not dlg.exec():
                return
            try:
                values = {k: Decimal(b.text().replace(",", ".")) for k, b in items.items()}
                if any(not x.is_finite() or x <= 0 for x in values.values()):
                    raise ValueError
            except (ArithmeticError, ValueError):
                QtWidgets.QMessageBox.warning(self, "Révision", "Prix invalide")
                return
        self.command.emit((verb, p.epic, p.revision, card.approval, values))

    def draw(self, *_):
        if not self.card:
            return
        self.plot.clear()
        p = self.card.plan
        if self.data:
            self.plot.plot([float(y) for y in self.data], pen=pg.mkPen("#8acbff", width=1.6))
        for i, (name, price, color) in enumerate(
            (
                ("Seuil", p.steps[0].threshold, "#eec366"),
                ("Invalidation", p.invalidation.threshold, "#ff9b80"),
                ("Stop", p.stop, "#ff6676"),
                ("Limite", p.target, "#49d7af"),
            )
        ):
            if self.checks[i].isChecked() and price > 0:
                self.plot.addLine(
                    y=float(price),
                    pen=pg.mkPen(color, style=QtCore.Qt.DashLine),
                    label=name,
                    labelOpts={"position": 0.08 + 0.2 * i, "color": color},
                )
        if self.checks[4].isChecked() and self.card.price and self.card.price.bid:
            self.plot.plot(
                [len(self.data)],
                [float(self.card.price.bid)],
                symbol="o",
                symbolBrush="#64beff",
                symbolSize=7,
            )

    def render(self, card, data=(), now=None, *, book=None, contract=None):
        self.card = card
        self.create.setVisible(not card or card.ended)
        self.options.setVisible(bool(card and data))
        self.plot.setVisible(bool(card and data))
        for key, b in self.actions.items():
            b.setVisible(
                bool(
                    card
                    and not card.ended
                    and (key != "confirm" or card.approval)
                    and (key != "resume" or card.state == "Suspendu")
                    and (key != "pause" or card.state != "Suspendu")
                )
            )
        if not card:
            self.title.setText("Plan de séance")
            self.info.setPlainText(
                _absence(book, contract, now)
                or "Aucune révision exploitable pour ce contrat. "
                "Les indicateurs et les ordres manuels restent consultables."
            )
            return
        p = card.plan
        self.data = data
        key = p.revision, data, card.price.bid if card.price else None
        if key != self._plot_key and data:
            self.draw()
            self._plot_key = key
        now = now or datetime.now(PARIS)
        remain = max(
            0, int((min(p.expires_at, p.thesis_until, p.advice_until) - now).total_seconds())
        )
        self.title.setText(
            f"{'Achat' if p.direction == 'BUY' else 'Vente'} · {card.state} · "
            f"{card.mode.value}  |  {remain // 60} min {remain % 60:02}s"
        )
        t = card.ticket
        color = (
            "#57dcbc"
            if card.ended and "confirmées" in card.reason
            else "#ff9999"
            if card.ended or (t and not t.ok) or card.state == "Suspendu"
            else "#57dcbc"
            if card.approval
            else "#ffce7e"
        )
        side = "BID" if p.direction == "BUY" else "ASK"
        lines = [
            card.reason,
            card.progress,
            f"Borne du plan {fmt(p.entry)}  ·  Stop {side} {fmt(p.stop)}  "
            f"·  Limite {side} {fmt(p.target)}",
            "Invalidation · " + condition_text(p.invalidation),
            f"Entrée avant {p.expires_at.astimezone(PARIS):%Hh%M} Paris "
            f"· Horizon {p.horizon_minutes} min",
            f"Réexamen {p.review_at.astimezone(PARIS):%Hh%M} · {p.epic} · {p.expiry}",
            "Ticket archivé"
            if card.ended
            else "Ticket " + ("conditionnel" if not card.approval else "à confirmer"),
            *ticket_text(t, p.direction).splitlines(),
            f"{scenario_name(p.scenario)} · {p.rationale}",
            "Révision " + p.revision,
            "Références · " + ", ".join(p.evidence),
        ]
        if data:
            lines.append("Courbe de clôtures M5 BID et dernier prix de vente")
        value = "<br>".join(
            f'<b style="color:{color}">{escape(x)}</b>' if i in (0, 1, 6) else escape(x)
            for i, x in enumerate(lines)
        )
        if self.info.property("report") != value:
            bar = self.info.verticalScrollBar()
            position = bar.value() if self.info.property("rev") == p.revision else 0
            self.info.setProperty("rev", p.revision)
            self.info.setProperty("report", value)
            self.info.setHtml(value)
            bar.setValue(position)
