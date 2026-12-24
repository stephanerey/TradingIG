"""Santé des stratégies. Projections asynchrones en lecture seule."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal as D

import pyqtgraph as pg
from PyQt5 import QtCore as C
from PyQt5 import QtGui as G
from PyQt5 import QtWidgets as W

from trading_ig_assistant.ui.theme import DARK_THEME_TOKENS as THEME
from trading_ig_assistant.v2.benchmark import GPT, TECH
from trading_ig_assistant.v2.capital import PARIS, ZERO
from trading_ig_assistant.v2.health import (
    DIMENSIONS,
    STAGES,
    WINDOWS,
    Filter,
    HealthJournal,
    Scope,
)
from trading_ig_assistant.v2.health_report import (
    Report,
    eur,
    fmt,
    limits_rows,
    lines,
    pct,
    report,
)

_COLORS = {
    "green": THEME.semantic_profit,
    "orange": "#FF974C",
    "yellow": "#F9D568",
    "red": THEME.semantic_loss,
}
_KEYS = ("Stratégie", "Version", "Marché", "Sens", "Configuration", "Horizon")
_METRICS = (
    "Brut réalisé",
    "Coûts cumulés",
    "Net rapproché",
    "Rendement compte",
    "Espérance / position",
    "Profit factor",
)
_ACTIONS = {
    "allow": "Plan confirmé",
    "veto": "Veto explicite",
    "waiting": "Attente",
    "failure": "Panne",
    "rejected": "Avis rejeté",
    "missing": "Indisponible",
}


def _label(text="", role="", size=None):
    item = W.QLabel()
    item.setTextFormat(C.Qt.PlainText)
    item.setText(text)
    if role:
        item.setProperty("role", role)
    if size:
        font = item.font()
        font.setPointSize(size)
        font.setBold(True)
        item.setFont(font)
    item.setWordWrap(True)
    item.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
    return item


def _panel(title):
    frame = W.QFrame()
    frame.setProperty("role", "panel")
    stack = W.QVBoxLayout(frame)
    stack.setContentsMargins(12, 9, 12, 10)
    stack.setSpacing(6)
    stack.addWidget(_label(title, size=11))
    return frame, stack


class _Data(C.QAbstractTableModel):
    def __init__(self, parent, headers):
        super().__init__(parent)
        self.headers = headers
        self.rows = ()

    def columnCount(self, parent=None):
        return len(self.headers)

    def rowCount(self, parent=None):
        return len(self.rows)

    def headerData(self, section, orientation, role):
        if role == C.Qt.DisplayRole and orientation == C.Qt.Horizontal:
            return self.headers[section]

    def data(self, index, role=C.Qt.DisplayRole):
        if not index.isValid():
            return None
        if role in (C.Qt.DisplayRole, C.Qt.ToolTipRole):
            return str(self.rows[index.row()][index.column()])
        if role == C.Qt.TextAlignmentRole:
            return int(C.Qt.AlignVCenter | (C.Qt.AlignRight if index.column() else C.Qt.AlignLeft))


class _DateAxis(pg.DateAxisItem):
    def tickStrings(self, values, scale, spacing):
        if not hasattr(self, "zoomLevel"):
            return super().tickStrings(values, scale, spacing)
        return [
            datetime.fromtimestamp(value, PARIS).strftime("%d/%m" if spacing >= 86400 else "%H:%M")
            for value in values
        ]


class _Chart(pg.PlotWidget):
    def sizeHint(self):
        return C.QSize(320, 130)


class _Table(W.QTableView):
    def sizeHint(self):
        return C.QSize(285, 112)

    def __init__(self, *headers):
        super().__init__()
        self.values = _Data(self, headers)
        self.setModel(self.values)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(20)
        self.verticalHeader().setDefaultSectionSize(22)
        self.horizontalHeader().setResizeContentsPrecision(60)
        self.horizontalHeader().setMinimumSectionSize(52)
        self.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)
        self.setMinimumHeight(96)

    def show_rows(self, rows):
        self.values.beginResetModel()
        self.values.rows = tuple(rows)
        self.values.endResetModel()


class _Result(C.QObject):
    ready = C.pyqtSignal(object, object, object)


class _Read(C.QRunnable):
    def __init__(self, journal, scope, filters):
        super().__init__()
        self.journal, self.scope, self.filters = journal, scope, filters
        self.result = _Result()

    def run(self):
        try:
            scopes = self.journal.scopes()
            if self.scope and self.scope not in scopes:
                scopes = (self.scope, *scopes)
            scope = self.scope or (scopes[0] if scopes else None)
            view = report(self.journal, scope, self.filters) if scope else None
        except Exception as exc:
            self.result.ready.emit((), None, type(exc).__name__)
        else:
            self.result.ready.emit(scopes, view, "")


class StrategyHealthPage(W.QWidget):
    """Le signal de synthèse n'est jamais une autorisation d'ouverture."""

    summaryChanged = C.pyqtSignal(str)

    def __init__(self, journal: HealthJournal | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("strategyHealth")
        self.journal = journal or HealthJournal()
        self.scope = None
        self.view: Report | None = None
        self._active = None
        self._again = False
        self._refusals = ()
        root = W.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 10)
        head = W.QHBoxLayout()
        head.addWidget(_label("Santé des stratégies", size=15), 2)
        self.updated = _label("En attente de données", "secondary")
        self.updated.setAlignment(C.Qt.AlignRight | C.Qt.AlignVCenter)
        head.addWidget(self.updated, 2)
        self.reload = W.QPushButton("Actualiser")
        self.reload.clicked.connect(self.refresh)
        head.addWidget(self.reload)
        root.addLayout(head)
        self.banner = _label("Échantillon insuffisant · aucune mesure disponible", size=11)
        self.banner.setObjectName("healthStatus")
        self.banner.setMargin(6)
        root.addWidget(self.banner)
        controls = W.QHBoxLayout()
        self.accounts = W.QComboBox()
        self.accounts.setObjectName("healthScope")
        self.accounts.setAccessibleName("Environnement, compte et mode")
        self.accounts.setMinimumWidth(140)
        self.accounts.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
        self.accounts.currentIndexChanged.connect(self._account)
        controls.addWidget(self.accounts, 2)
        self.window_buttons = W.QButtonGroup(self)
        for n in WINDOWS:
            btn = W.QPushButton(f"{n} dernières" if n else "Depuis l’origine")
            btn.setCheckable(True)
            self.window_buttons.addButton(btn, n)
            controls.addWidget(btn)
        self.window_buttons.button(0).setChecked(True)
        self.window_buttons.buttonClicked.connect(self.refresh)
        self.filters_button = W.QPushButton("Filtres")
        self.filters_button.setCheckable(True)
        controls.addWidget(self.filters_button)
        root.addLayout(controls)
        options = W.QWidget()
        grid = W.QGridLayout(options)
        grid.setContentsMargins(0, 0, 0, 0)
        self.combos = {}
        for i, key in enumerate(DIMENSIONS):
            combo = W.QComboBox()
            combo.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
            combo.setAccessibleName(_KEYS[i])
            combo.setObjectName("health_" + key)
            combo.currentIndexChanged.connect(self.refresh)
            self.combos[key] = combo
            grid.addWidget(combo, i // 3, i % 3)
        self.dates = []
        for i, title in enumerate(("Depuis", "Jusqu’au")):
            field = W.QDateEdit()
            field.setAccessibleName(title)
            field.setDisplayFormat("dd/MM/yyyy")
            field.setCalendarPopup(True)
            field.setSpecialValueText(title + "…")
            field.setDate(field.minimumDate())
            field.dateChanged.connect(self.refresh)
            self.dates.append(field)
            grid.addWidget(field, i, 3)
        options.hide()
        self.filters_button.toggled.connect(options.setVisible)
        root.addWidget(options)
        self.sample = _label("Aucune position clôturée", "secondary")
        root.addWidget(self.sample)
        self.values = []
        cards = W.QHBoxLayout()
        for title in _METRICS:
            card = W.QFrame()
            card.setProperty("role", "accountMetric")
            box = W.QVBoxLayout(card)
            box.addWidget(_label(title, "metricTitle"))
            value = _label("—", "metricValue")
            box.addWidget(value)
            self.values.append(value)
            cards.addWidget(card, 1)
        root.addLayout(cards)
        self.tabs = W.QTabWidget()
        root.addWidget(self.tabs, 1)
        self._overview()
        self._details()
        self._timer = C.QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(60000)
        self.refresh()

    def _overview(self):
        summary = W.QWidget()
        grid = W.QGridLayout(summary)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        grid.setRowStretch(0, 7)
        grid.setRowStretch(1, 4)
        panel, box = _panel("Capital corrigé des apports · valeur de part")
        self.curve = _Chart(
            background=THEME.surface_1, axisItems={"bottom": _DateAxis(orientation="bottom")}
        )
        self.curve.showGrid(x=False, y=True, alpha=0.15)
        self.curve.setMinimumHeight(105)
        self.curve.getPlotItem().hideButtons()
        self.curve.addLegend(
            offset=(8, 8), brush=THEME.surface_1, labelTextColor=THEME.text_secondary
        )
        self.curve.setMenuEnabled(False)
        box.addWidget(self.curve, 1)
        self.capital = _label("Capitaux propres non renseignés", "secondary")
        box.addWidget(self.capital)
        grid.addWidget(panel, 0, 0)
        panel, box = _panel("Protections du compte entier")
        self.limits = _Table("Limite", "Actuel", "Engagé", "Plafond", "Reste")
        box.addWidget(self.limits)
        self.protection = _label("Références de risque absentes", "secondary")
        box.addWidget(self.protection)
        grid.addWidget(panel, 0, 1)
        panel, box = _panel("Résultats nets par marché et stratégie")
        self.groups = _Table("Marché · stratégie · version", "N", "Réussite", "Net", "Espérance")
        box.addWidget(self.groups)
        grid.addWidget(panel, 1, 0)
        panel, box = _panel("Écart net avec le témoin · virtuel")
        self.delta = _label("—", size=15)
        box.addWidget(self.delta)
        self.benchmark = _label("Aucune séance appariée", "secondary")
        box.addWidget(self.benchmark)
        box.addStretch()
        grid.addWidget(panel, 1, 1)
        area = W.QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(summary)
        self.tabs.addTab(area, "Vue d’ensemble")

    def _details(self):
        details = W.QWidget()
        layout = W.QVBoxLayout(details)
        self.summary = _label()
        layout.addWidget(self.summary)
        self.positions = _Table(
            "Clôture Paris", "Marché", "Sens", "Net", "R", "MFE", "MAE", "Prix observés", "Qualité"
        )
        layout.addWidget(self.positions)
        self.tabs.addTab(details, "Positions et coûts")
        decisions = W.QWidget()
        layout = W.QVBoxLayout(decisions)
        self.refusal_title = _label("Aucune idée enregistrée")
        layout.addWidget(self.refusal_title)
        self.funnel = _Table("Séance · marché · produit", *STAGES.values(), "Taux de refus")
        layout.addWidget(self.funnel)
        self.refusals = _Table(
            "Ticket d’origine", "Produit", "Sens", "Prix", "Motif principal", "Justification"
        )
        self.refusals.selectionModel().currentRowChanged.connect(self._ticket)
        layout.addWidget(self.refusals)
        self.ticket = W.QPlainTextEdit()
        self.ticket.setReadOnly(True)
        self.ticket.setPlaceholderText("Sélectionnez un refus pour consulter le ticket d’origine.")
        layout.addWidget(self.ticket)
        self.tabs.addTab(decisions, "Idées et refus")
        experiment = W.QWidget()
        layout = W.QVBoxLayout(experiment)
        self.evidence = _label()
        layout.addWidget(self.evidence)
        self.peers = _Table(
            "Portefeuille",
            "Séances",
            "N",
            "Rendement",
            "Recul max.",
            "Rotation",
            "Exposition (s)",
            "Délai (ms)",
        )
        layout.addWidget(self.peers)
        self.quality = _Table("Analyse ou issue observée", "Effectif")
        layout.addWidget(self.quality)
        self.matches_title = _label(
            "Comparaison DÉMO avec simulation sur les décisions communes", "secondary"
        )
        self.matches = _Table(
            "DÉMO − simulation",
            "Sens",
            "Phase",
            "Remplissages simulés / DÉMO",
            "Écart prix",
            "Écart taille",
            "Délai",
            "Écart net",
            "État",
        )
        layout.addWidget(self.matches_title)
        layout.addWidget(self.matches)
        self.tabs.addTab(experiment, "Expérimentation")

    def _account(self):
        self.set_scope(self.accounts.currentData())

    def set_scope(self, scope: Scope | None):
        if scope == self.scope:
            return
        self.scope = scope
        for combo in self.combos.values():
            with C.QSignalBlocker(combo):
                combo.clear()
        self.refresh()

    @C.pyqtSlot()
    def refresh(self):
        if self._active:
            self._again = True
            return
        start, end = [
            f.date().toPyDate() if f.date() != f.minimumDate() else None for f in self.dates
        ]
        filters = Filter(
            window=self.window_buttons.checkedId(),
            start=start,
            end=end,
            **{k: c.currentData() or "" for k, c in self.combos.items()},
        )
        self._active = _Read(self.journal, self.scope, filters)
        self._active.result.ready.connect(self._render, C.Qt.QueuedConnection)
        C.QThreadPool.globalInstance().start(self._active)

    @C.pyqtSlot(object, object, object)
    def _render(self, scopes, r, error):
        self._active = None
        if self._again:
            self._again = False
            self.refresh()
            return
        self.view = r
        if error or not r:
            text = (
                f"Mesures indisponibles · {error}"
                if error
                else "Échantillon insuffisant · en attente de la première séance"
            )
            self.banner.setText(text)
            self.summaryChanged.emit(text)
            self.tabs.setEnabled(False)
            for value in self.values:
                value.setText("—")
            return
        self.tabs.setEnabled(True)
        self.scope = r.scope
        with C.QSignalBlocker(self.accounts):
            self.accounts.clear()
            for item in scopes:
                self.accounts.addItem(item.label, item)
            self.accounts.setCurrentIndex(scopes.index(r.scope))
        for i, (key, combo) in enumerate(self.combos.items()):
            with C.QSignalBlocker(combo):
                combo.clear()
                combo.addItem(_KEYS[i] + " · tout", "")
                for choice in r.choices[key]:
                    combo.addItem(choice, choice)
                combo.setCurrentIndex(max(0, combo.findData(getattr(r.selection, key))))
        status, s = r.status, r.stats
        self.banner.setText(
            f"●  {status.title}   ·   {status.reason}"
            + (f" · {status.performance}" if status.performance else "")
        )
        palette = self.banner.palette()
        palette.setColor(G.QPalette.WindowText, G.QColor(_COLORS[status.color]))
        self.banner.setPalette(palette)
        self.summaryChanged.emit(f"{status.title} · {s.count} positions · {eur(s.net)}")
        self.updated.setText(
            r.updated.strftime("Données au %d/%m/%Y · %H:%M:%S Paris")
            if r.updated
            else "Aucune mesure disponible"
        )
        span = ""
        if s.positions:
            dates = [
                p.closed.astimezone(PARIS).strftime("%d/%m/%y")
                for p in (s.positions[0], s.positions[-1])
            ]
            span = f" · {dates[0]} au {dates[1]}"
        bounds = " – ".join(map(eur, r.bounds)) if r.bounds else "indisponible"
        warning = " · fenêtre incomplète" if len(s.positions) < r.selection.window else ""
        self.sample.setText(
            f"{s.count}/{len(s.positions)} résultats · {s.sessions} séances"
            f"{span}{warning} · intervalle descriptif de l’espérance {bounds}"
            f" · {r.unmatched} dossiers incomplets"
        )
        metrics = (
            eur(s.gross),
            eur(sum(s.fees.values(), ZERO)) if s.count else "—",
            eur(s.net),
            pct(r.account.performance),
            eur(s.expectancy),
            fmt(s.profit_factor),
        )
        for label, text in zip(self.values, metrics, strict=True):
            label.setText(text)
            label.setToolTip(text)
        if s.count and not s.losses:
            self.values[-1].setText("Sans perte")
        self._draw(r)
        self._fill_tables(r)

    def _draw(self, r):
        a, c = r.account, r.comparison
        self.curve.clear()
        for name, curve, color, style in (
            ("Compte", a, THEME.text_primary, C.Qt.SolidLine),
            (GPT, r.peers[GPT], THEME.semantic_profit, C.Qt.SolidLine),
            (TECH, r.peers[TECH], THEME.accent_cyan, C.Qt.DashLine),
        ):
            if not curve.units or name == "Compte" and r.scope.environment.startswith("VIRTUEL"):
                continue
            self.curve.plot(
                [e.at.timestamp() for e in curve.points],
                list(map(float, curve.units)),
                name=name,
                pen=pg.mkPen(color, width=2, style=style),
                symbol="o" if len(curve.units) == 1 else None,
            )
        self.curve.setVisible(bool(a.units or any(p.units for p in r.peers.values())))
        current = a.drawdowns[-1] if a.drawdowns else None
        self.capital.setText(
            f"Capitaux propres {eur(a.equity)} · flux {eur(a.flows)}\n"
            f"Recul actuel {pct(current)} · maximal {pct(max(a.drawdowns, default=None))}"
            if a.points
            else f"Capitaux propres {eur(a.equity)} · valeur de part indisponible."
        )
        self.groups.show_rows(
            (" · ".join(key), v.count, pct(v.win_rate), eur(v.net), eur(v.expectancy))
            for key, v in r.groups.items()
        )
        self.limits.show_rows(limits_rows(r.limits))
        self.limits.setVisible(bool(self.limits.values.rows))
        budget = r.limits.get("budget", {})
        text = r.limits.get("protected") or "État des protections à confirmer"
        if budget.get("reasons") and text != " · ".join(budget["reasons"]):
            text += " · " + " · ".join(budget["reasons"])
        if r.status.color == "red":
            text += " · Surveillance et sorties maintenues. Revue des verrous avant reprise."
        if r.status.next_review:
            text += f" · Prochaine revue {r.status.next_review}"
        self.protection.setText(text)
        self.delta.setText(eur(c.difference))
        veto_label = "veto comparable" if c.vetoes == 1 else "veto comparables"
        self.benchmark.setText(
            f"Avec GPT {eur(c.gpt)} · technique seule {eur(c.technical)}\n"
            f"{len(c.sessions)} séances · {c.vetoes} {veto_label}\n"
            f"Pertes évitées {eur(c.avoided)} · gains manqués {eur(c.missed)}\n"
            "Estimations hors résultat."
            if c.sessions
            else "Aucune séance commune. Comparaison prospective en attente."
        )

    def _fill_tables(self, r):
        c, s = r.comparison, r.stats
        info = lines(r)
        fees = " · ".join(f"{k} {eur(v)}" for k, v in s.fees.items()) or "Aucun frais rapproché"
        self.summary.setText(
            "\n".join(
                (
                    *info[1:5],
                    fees,
                    f"{s.ideas} idées · {s.fills} exécutions · "
                    f"{sum(p.provisional for p in s.positions)} "
                    f"frais provisoires · pertes consécutives {s.streak}, maximum {s.worst_streak}",
                    f"R cumulé {fmt(s.r_sum)} · moyen {fmt(s.r_mean)}"
                    f" · risque inconnu {s.unknown_risk}"
                    f" · durée moyenne {fmt(s.mean_seconds, ' s')}"
                    f" · écart non attribué {eur(r.account.residual)}",
                    "Notionnels aller-retour · "
                    + " · ".join(f"{k} {eur(v)}" for k, v in s.volumes.items()),
                )
            )
        )
        self.positions.show_rows(
            (
                p.closed.astimezone(PARIS).strftime("%d/%m/%y %H:%M:%S"),
                p.meta.get("market", "—"),
                p.meta.get("side", "—"),
                eur(p.net),
                fmt(p.multiple),
                eur(p.mfe),
                eur(p.mae),
                p.marks,
                " · ".join(sorted(p.problems))
                or ("Provisoire" if p.provisional else f"{p.missing_marks} prix manquants"),
            )
            for p in reversed(s.positions)
        )
        self.funnel.show_rows(
            (
                f"{f.day} · {f.market} · {f.epic}",
                *(f.counts.get(k, 0) for k in STAGES),
                pct(D(f.rejected) / f.ideas) if f.ideas else "—",
            )
            for f in r.funnel
        )
        self._refusals = tuple(e for f in r.funnel for e in f.refusals)
        self.refusals.show_rows(
            (
                e.at.astimezone(PARIS).strftime("%d/%m/%Y %H:%M:%S"),
                e.data.get("epic", "—"),
                e.data.get("side", "—"),
                (e.data.get("ticket") or {}).get("entry"),
                STAGES[e.data["stage"]],
                " · ".join(e.data.get("reasons", [])),
            )
            for e in self._refusals
        )
        self.ticket.clear()
        excluded = {
            f.epic
            for f in r.funnel
            if f.ideas and f.ideas == f.rejected and not f.counts.get("opened")
        }
        self.refusal_title.setText(
            "Une idée par étape et un motif principal par séance et contrat."
            + (
                " Toutes les idées refusées sur au moins une séance · "
                + ", ".join(sorted(excluded))
                if excluded
                else ""
            )
            if r.funnel
            else "Aucune idée enregistrée sur cette période."
        )
        paired = " – ".join(map(eur, c.interval)) if c.interval else "indisponible"
        self.evidence.setText(
            "\n".join(
                (
                    *info[5:],
                    f"Intervalle de l’écart moyen par séance {paired}"
                    f" · {c.unavailable} séances non appariées",
                    f"Coûts API {eur(c.costs)} · {c.estimated} estimés"
                    f" · écart après API {eur(c.after_api)}",
                )
            )
        )
        self.peers.show_rows(
            (
                arm,
                v["sessions"],
                v["positions"],
                pct(v["return"]),
                pct(v["drawdown"]),
                fmt(v["turnover"]),
                v["seconds"],
                v["delay_ms"] or "—",
            )
            for arm, v in c.metrics.items()
        )
        self.quality.show_rows((_ACTIONS.get(k, STAGES.get(k, k)), v) for k, v in c.quality.items())

        self.matches_title.setVisible(bool(r.matches))
        self.matches.setVisible(bool(r.matches))
        self.matches.show_rows(
            (
                x["epic"],
                x["side"],
                "Ouverture" if x["opening"] else "Sortie",
                " / ".join(map(str, x["fills"])),
                fmt(x.get("price")),
                fmt(x.get("quantity")),
                str(x.get("delay", "—")),
                eur(x.get("net_eur")),
                x.get("reason", "Apparié"),
            )
            for x in r.matches
        )

    def _ticket(self, index, previous):
        if index.isValid() and index.row() < len(self._refusals):
            d = self._refusals[index.row()].data
            self.ticket.setPlainText(json.dumps(d, ensure_ascii=False, indent=2))
