"""Préparation de séance, indépendante des commandes d'activation."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from PyQt5 import QtCore as C
from PyQt5 import QtGui as G
from PyQt5 import QtWidgets as W

PARIS = ZoneInfo("Europe/Paris")
GREEN, AMBER, BLUE = "#72dfc4", "#ffc182", "#83caff"
PREF = {"read_only": "Lecture seule", "manual": "Manuel", "automatic": "Automatique"}


def money(v):
    return "Inconnu" if v is None else f"{v:,.2f} €".replace(",", " ").replace(".", ",")


def clock(t):
    return t.astimezone(PARIS).strftime("%d/%m à %H h %M min %S s")


def timing(plans):
    pref = plans._preferences
    hours = pref.plan_priority
    if not pref.market_plans_enabled or not pref.market_plans_automatic:
        return "Plans IA sur demande ou désactivés"
    window = (
        "Créneaux par marché en heure de Paris"
        if pref.session_hours
        else "Priorités UTC " + ", ".join(f"{h} h" for h in hours)
        if hours
        else "Lun–ven de 8 h à 22 h Paris"
    )
    due = plans.next_automatic
    when = "en cours" if plans._research else clock(due) if due else "non programmé"
    reason = plans.seance.wait_reason
    return "   ·   ".join(filter(None, (window, "Prochain cycle " + when, reason)))


def trading_hours(pref, market, now):
    if not market:
        return "Créneau à vérifier · marché non associé"
    start, end = pref.interval(market)
    due = pref.next_session(market, now)
    when = "créneau en cours" if due == now else "prochain créneau le " + clock(due)
    return (
        f"Idées et ouvertures automatiques · lun–ven de {start:02} h à {end:02} h Paris "
        f"· {when}. Suivi M5 et protections indépendants de ce créneau."
    )


def stage(plans, item, card, now):
    if card and not card.ended:
        return card.state, card.reason, BLUE
    latest = plans.v2_book.get(item.market, "action")
    if latest:
        source = next(
            (r for r in reversed(plans.v2_book.history) if r.dossier_id == latest.dossier_id),
            None,
        )
        if not source or not any(
            r.get("market") == item.market
            and r.get("session", {}).get("epic") == item.epic
            and r.get("session", {}).get("expiry") == item.expiry
            for r in source.packet["dossier"]["markets"]
        ):
            latest = None
    if latest and (reason := source.plan_rejection(item.market)):
        state = "Plan écarté" if latest.valid(now) else "Avis expiré · plan écarté"
        return state, reason, AMBER
    if latest and latest.valid(now):
        if latest.value == "REQUEST_LEVEL":
            return (
                "Niveau demandé",
                plans.v2_book.level_status(item.market, now) or latest.reason,
                AMBER,
            )
        if latest.value == "WAIT":
            return "Attente", latest.reason, BLUE
        return "À vérifier", "Surveillance sans plan actif · vérifier les preuves", AMBER
    if card:
        return card.state, card.reason, AMBER
    return (
        "Avis expiré" if latest else "Sans avis actif",
        plans.seance.issues.get(item.epic, "Attendre la prochaine synthèse applicable"),
        AMBER,
    )


class Preparation(W.QWidget):
    configure = C.pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(625)
        root = W.QVBoxLayout(self)
        root.setContentsMargins(2, 6, 2, 0)
        root.setSpacing(8)
        row = W.QHBoxLayout()
        root.addLayout(row)
        self.fields = []
        for title in (
            "Préférence DÉMO",
            "Mode effectif",
            "Plafond théorique",
            "Capacité financière",
            "Mobilisable sur IG",
        ):
            box = W.QFrame()
            box.setStyleSheet("QFrame {background: #102035; border-radius: 6px}")
            inside = W.QVBoxLayout(box)
            inside.setSpacing(3)
            heading = W.QLabel(title)
            heading.setWordWrap(True)
            heading.setStyleSheet("color:#a7bdd6")
            inside.addWidget(heading)
            label = W.QLabel("—")
            label.setWordWrap(True)
            self.fields.append(label)
            inside.addWidget(label)
            row.addWidget(box, 1)
        self.transition = self.caption(root)
        self.cycle = self.caption(root)
        self.reasons = self.caption(root, AMBER)
        self.recover = W.QCheckBox(
            "Reprendre après une coupure temporaire sur cette connexion DÉMO uniquement"
        )
        self.recover.setToolTip(
            "Choix pris en compte à la confirmation. Compte à plat, rapprochement complet, "
            "nouveau plan et nouvelles confirmations requis. Option limitée à la séance."
        )
        root.addWidget(self.recover)
        table = self.table = W.QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(
            ("Contrat suivi", "Historique IA", "Plan", "Conditions du ticket")
        )
        table.verticalHeader().hide()
        table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        table.setMinimumHeight(165)
        table.setAlternatingRowColors(True)
        root.addWidget(table, 3)
        bar = W.QHBoxLayout()
        self.title = W.QLabel()
        self.title.setWordWrap(True)
        self.title.setTextFormat(C.Qt.PlainText)
        self.title.setStyleSheet("font-weight:600; color:#add6ff")
        bar.addWidget(self.title, 1)
        self.prospective = W.QPushButton("Initialiser la simulation locale…")
        bar.addWidget(self.prospective)
        self.review = W.QPushButton("Vérifier ici")
        bar.addWidget(self.review)
        root.addLayout(bar)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(98)
        root.addWidget(self.details, 2)
        self.lines = []
        table.currentCellChanged.connect(self._selection)
        self.review.clicked.connect(self._open)
        self.clear()

    @staticmethod
    def caption(root, color="#dae9fb"):
        label = W.QLabel()
        label.setTextFormat(C.Qt.PlainText)
        label.setWordWrap(True)
        label.setStyleSheet(f"color: {color}")
        root.addWidget(label)
        return label

    def _open(self):
        i = self.table.currentRow()
        if 0 <= i < len(self.lines):
            self.configure.emit(self.lines[i][0])

    def _selection(self, *_):
        i = self.table.currentRow()
        self.review.setEnabled(0 <= i < len(self.lines))
        if self.review.isEnabled():
            epic, detail = self.lines[i]
            self.title.setText(epic + "   ·   Contrôles et prochaine étape")
            if self.details.toPlainText() != detail:
                scroll = self.details.verticalScrollBar()
                offset = scroll.value() if self.details.property("epic") == epic else 0
                self.details.setProperty("epic", epic)
                self.details.setPlainText(detail)
                scroll.setValue(offset)

    def clear(self):
        self.lines.clear()
        self.table.setRowCount(0)
        self.review.setEnabled(False)
        self.prospective.setEnabled(False)
        self.recover.setChecked(False)
        for label in [*self.fields, self.transition, self.cycle, self.reasons, self.title]:
            label.setText("—")
        self.details.clear()
        self.transition.setText("Connectez un compte DÉMO pour vérifier la préparation de séance.")

    def render(self, data, mode, budget, plans, cards, now):
        for label, (text, color) in zip(
            self.fields,
            (
                (PREF.get(data.preference, "Inconnue"), BLUE),
                (mode, BLUE if mode == "Observation" else GREEN if data.authorized else AMBER),
                (money(data.theoretical), BLUE),
                (
                    data.status + "e"
                    if data.status in ("Inconnu", "Épuisé", "Bloqué")
                    else data.status,
                    GREEN if budget.ok else AMBER,
                ),
                (money(data.usable), GREEN if data.usable else AMBER),
            ),
            strict=True,
        ):
            style = f"font-size: 15px; font-weight: 600; color:{color}"
            if label.styleSheet() != style:
                label.setStyleSheet(style)
            if label.text() != text:
                label.setText(text)
        self.transition.setText(
            "Dernière transition   ·   "
            + clock(data.transition[0])
            + "   ·   "
            + data.transition[1]
        )
        self.cycle.setText(
            "Plans IA   ·   "
            + (getattr(plans, "provider_status", "") or timing(plans))
            + ("\nVeille autorisée" if plans._preferences.public_watch else "\nVeille désactivée")
            + "   ·   Suivi local M5 indépendant de la plage IA"
        )
        self.recover.setEnabled(mode == "Observation")
        causes = list(dict.fromkeys((*data.causes, *data.auto_blockers)))
        self.prospective.setEnabled(mode == "Observation" and not data.prospective)
        if data.prospective:
            from datetime import datetime
            from decimal import Decimal

            info = data.prospective
            causes.append(
                f"Simulation locale · {money(Decimal(info['amount']))} au "
                f"{clock(datetime.fromisoformat(info['started']))} · aucune autorisation IG"
            )
        if budget.reasons:
            causes.append("Vérifier ici les capitaux et le contrat · limites dans Risque")
        if mode == "Observation" and data.can_activate:
            causes.append("Contrat prêt · choisir Automatique DÉMO puis confirmer")
        self.reasons.setToolTip("\n".join((*causes, *data.capital)))
        self.reasons.setText(
            "   ·   ".join(causes)
            or "Contrôles du compte satisfaits. Chaque plan reste soumis au contrôle du ticket."
        )
        lines = []
        if not data.contracts:
            self.table.setRowCount(0)
            self.lines.clear()
            self.review.setEnabled(False)
            self.details.clear()
            self.title.setText("Aucun favori vérifié · ajouter un contrat au compte DÉMO.")
            return
        table = self.table
        current = table.currentRow()
        key = self.lines[current][0] if 0 <= current < len(self.lines) else ""
        with C.QSignalBlocker(table):
            if table.rowCount() != len(data.contracts):
                table.setRowCount(len(data.contracts))
            for i, item in enumerate(data.contracts):
                card = cards.get(item.epic)
                state, reason, color = stage(plans, item, card, now)
                obstacle = (
                    "Contrat non qualifié · taille incalculable"
                    if any("incalculable" in m for m in item.missing)
                    else "Contrat non qualifié"
                    if item.missing
                    else "Données disponibles"
                )
                if item.qualified:
                    if data.status == "Épuisé":
                        obstacle = "Budget épuisé"
                    elif card and card.ticket and any(
                        "Minimum trop risqué" in r for r in card.ticket.reasons
                    ):
                        obstacle = "Minimum trop risqué"
                checks = [
                    data.summary,
                    *data.capital,
                    reason,
                    trading_hours(plans._preferences, item.market, now),
                    item.series,
                    item.limits,
                    *item.missing,
                    item.costs,
                ]
                if item.alternatives:
                    checks.extend(
                        [
                            "Autres contrats cotés à choisir dans Rechercher une valeur. "
                            "Aucune substitution automatique.",
                            *item.alternatives,
                        ]
                    )
                if item.delayed:
                    checks.append("À recalculer ensuite · " + " · ".join(item.delayed))
                checks.append(
                    "Stop, limite, marge, gain et risque nets seront contrôlés "
                    "sur le plan au cours exécutable."
                )
                detail = "\n".join(filter(None, checks))
                lines.append((item.epic, detail))
                for j, (value, tint) in enumerate(
                    (
                        (item.label, "#f1f6fc"),
                        (item.series, GREEN if item.series == "Séries reçues" else AMBER),
                        (state, color),
                        (obstacle, GREEN if obstacle == "Données disponibles" else AMBER),
                    )
                ):
                    cell = table.item(i, j)
                    if cell is None:
                        cell = W.QTableWidgetItem()
                        table.setItem(i, j, cell)
                    if cell.text() != value or cell.toolTip() != detail:
                        cell.setText(value)
                        cell.setForeground(G.QColor(tint))
                        cell.setToolTip(detail)
            self.lines = lines
            idx = next((i for i, x in enumerate(lines) if x[0] == key), 0)
            if table.currentRow() != idx:
                table.setCurrentCell(idx, 0)
        self._selection()
