"""Read-only market analysis and local alert display."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from urllib.parse import urlsplit

import pyqtgraph as pg
from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.plan_alerts_page import PlanAlertsPage
from trading_ig_assistant.ui.pages.trading_workspace import STATUS_COLORS, StatusPart


@dataclass(frozen=True)
class MarketPlanRow:
    market: str
    name: str
    decision: str
    bias: str
    horizon: str
    motivation: str
    upcoming: str
    review: str
    detail: str
    prices: tuple[tuple[float, float], ...] = ()
    annotations: tuple[tuple[str, float, str], ...] = ()
    sources: tuple[tuple[str, str], ...] = ()
    chart_label: str = ""
    decision_tone: str = ""
    motivation_tone: str = ""
    status_lines: tuple[tuple[StatusPart, ...], ...] = ()
    reference_epic: str = ""
    opinion: str = "—"
    alert_active: bool = False
    simulated_epic: str = ""
    scenario_key: tuple = ()
    direction: str = ""
    condition: str = ""
    summary: str = ""
    ai_detail: str = ""
    contract_details: tuple[tuple[str, str], ...] = ()
    contract_drafts: tuple[tuple[str, str], ...] = ()
    contract_states: tuple[tuple[str, tuple[str, str, str]], ...] = ()


class _CompactLabel(QtWidgets.QLabel):
    """A keyboard-focusable detail button exposes the complete text at any size."""

    def __init__(self) -> None:
        super().__init__()
        self.setTextFormat(QtCore.Qt.PlainText)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self._full = ""

    def display(self, text: str) -> None:
        self._full = text
        self.setToolTip(escape(text))
        self.setAccessibleName(text)
        self._fit()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full, QtCore.Qt.ElideRight, self.width()))



class _StatusDelegate(QtWidgets.QStyledItemDelegate):
    def initStyleOption(self, option: QtWidgets.QStyleOptionViewItem,
                        index: QtCore.QModelIndex) -> None:
        super().initStyleOption(option, index)
        brush = index.data(QtCore.Qt.ForegroundRole)
        if isinstance(brush, QtGui.QBrush) and brush.style() != QtCore.Qt.NoBrush:
            option.palette.setBrush(QtGui.QPalette.HighlightedText, brush)


class MarketPlansPanel(QtWidgets.QWidget):
    analysis_requested = QtCore.pyqtSignal()

    rows_changed = QtCore.pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("marketPlansPanel")
        self._rows: tuple[MarketPlanRow, ...] = ()
        self._plotted: object = None
        self._detailed_market: tuple[str, str] | None = None
        self._language: LanguageManager | None = None
        self._market = self._epic = ""
        self.session_feed = None
        self._layout = QtWidgets.QVBoxLayout(self)
        self._toolbar = QtWidgets.QWidget()
        self._toolbar.setObjectName("marketPlansToolbar")
        outer = QtWidgets.QVBoxLayout(self._toolbar)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        toolbar = QtWidgets.QHBoxLayout()
        self.priority = QtWidgets.QLabel()
        self.analyze = QtWidgets.QPushButton("Analyser mes marchés maintenant")
        self.analyze.setObjectName("analyzeMarketPlans")
        self.analyze.clicked.connect(self.analysis_requested)
        self.status = QtWidgets.QLabel()
        for label in (self.priority, self.status):
            label.setTextFormat(QtCore.Qt.PlainText)
            label.setWordWrap(True)
            label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.status.setProperty("role", "muted")
        self.compact_priority = _CompactLabel()
        self.compact_status = _CompactLabel()
        self.compact_status.setProperty("role", "muted")
        self.more = QtWidgets.QPushButton()
        self.more.setCheckable(True)
        self.more.toggled.connect(self.status.setVisible)
        self.more.toggled.connect(self.priority.setVisible)
        self.more.toggled.connect(self._compact_mode)
        self._summary = QtWidgets.QWidget()
        summary_layout = QtWidgets.QVBoxLayout(self._summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(0)
        summary_layout.addWidget(self.compact_priority)
        summary_layout.addWidget(self.compact_status)
        toolbar.addWidget(self._summary, 1)
        toolbar.addStretch(0)
        toolbar.addWidget(self.analyze)
        toolbar.addWidget(self.more)
        outer.addLayout(toolbar)
        outer.addWidget(self.priority)
        outer.addWidget(self.status)
        self._summary.hide()
        self.more.hide()
        self._layout.addWidget(self._toolbar)
        self.alert = QtWidgets.QLabel()
        self.alert.setTextFormat(QtCore.Qt.PlainText)
        self.alert.setWordWrap(True)
        self.alert.hide()
        self._layout.addWidget(self.alert)
        self.detail = QtWidgets.QTextBrowser()
        self.detail.setObjectName("marketPlanDetail")
        self.detail.setOpenExternalLinks(True)
        self.detail.setMinimumWidth(0)
        self._layout.addWidget(self.detail, 1)

    @property
    def rows(self) -> tuple[MarketPlanRow, ...]:
        return self._rows

    @property
    def integrated(self) -> bool:
        return self._language is not None

    @property
    def english(self) -> bool:
        return self._language is not None and self._language.locale == "en_US"

    def integrate(self, language: LanguageManager) -> QtWidgets.QWidget:
        """Share one command strip and one selection with the daily workspace."""
        if self.integrated:
            return self._toolbar
        self._language = language
        self._layout.removeWidget(self._toolbar)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.alerts_page = PlanAlertsPage(language)
        language.language_changed.connect(self.alerts_page.retranslate_ui)
        self.alerts_page.setParent(self)
        self.alerts_page.hide()
        self.more.show()
        self.status.hide()
        self.priority.hide()
        self._compact_mode()
        return self._toolbar

    def clear_observations(self) -> None:
        """Invalidate the displayed scope before the controller's next update."""
        if self.integrated:
            self.alerts_page.reset()
            self._market = self._epic = ""
            self.set_view((), priority="", status="", can_analyze=False)

    def _compact_mode(self) -> None:
        self._summary.setVisible(not self.more.isChecked())
        self.more.setText("AI details" if self.english else "Détails IA")
        self.more.setToolTip(
            "Status, quota, last successful analysis and next check" if self.english else
            "État, quota, dernier résultat valide et prochaine vérification"
        )

    def row_for(self, market: str) -> MarketPlanRow | None:
        return next((row for row in self._rows if row.market == market), None)

    def select_market(self, market: str, epic: str = "") -> None:
        if (self._market, self._epic) != (market, epic):
            self._detailed_market = None
            self._market, self._epic = market, epic
            if self.integrated:
                self._display_selection()

    def _standalone(self) -> None:
        """Standalone comparison and reference chart, never built in the daily workspace."""
        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setObjectName("marketPlansTable")
        self.table.setHorizontalHeaderLabels(
            (
                "Marché",
                "Décision",
                "Tendance M5",
                "Horizon",
                "Scénario / motif",
                "À venir",
                "Réexamen",
            )
        )
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setItemDelegate(_StatusDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        header.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        for column, width in enumerate((111, 102, 98, 65, 212, 148, 157)):
            self.table.setColumnWidth(column, width)
        self.table.verticalHeader().setDefaultSectionSize(29)
        self.table.setFixedHeight(194)
        self.table.currentCellChanged.connect(self._display_selection)
        self._layout.insertWidget(1, self.table)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.chart = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem(utcOffset=0)})
        self.chart.setBackground("#101a29")
        self.chart.setMinimumWidth(225)
        self.chart.showGrid(x=True, y=True, alpha=0.16)
        self.chart.setLabel("bottom", "UTC")
        self.chart.setLabel("left", "Cours de référence")
        splitter.addWidget(self.chart)
        splitter.addWidget(self.detail)
        splitter.setSizes([520, 600])
        self._layout.addWidget(splitter, 1)

    def set_view(
        self,
        rows: tuple[MarketPlanRow, ...],
        *,
        priority: str,
        status: str,
        can_analyze: bool,
        compact: str = "",
        retry: bool = False,
        resume: bool = False,
    ) -> None:
        self.priority.setText(priority)
        self.status.setText(status)
        self.analyze.setEnabled(can_analyze)
        fee = (
            "Manual requests may incur OpenAI API charges outside the automatic quota."
            if self.english else
            "Chaque clic peut entraîner des frais API OpenAI, hors plafond automatique."
        )
        self.analyze.setToolTip(fee if can_analyze else status)
        self.analyze.setAccessibleDescription(self.analyze.toolTip())
        label = "Analyse my markets" if self.english else "Analyser mes marchés"
        if not self.integrated:
            label += " maintenant"
        if retry or "Relance disponible" in status:
            label = "Retry now" if self.english else "Relancer maintenant"
        elif resume or "Reprise disponible" in status:
            label = "Resume summary" if self.english else "Reprendre la synthèse"
        self.analyze.setText(label)
        if self.integrated:
            self._compact_mode()
            self.compact_priority.display(priority)
            self.compact_status.display(compact or status)
            changed = rows != self._rows
            self._rows = rows
            if changed:
                self.rows_changed.emit()
            self._display_selection()
            return
        if not hasattr(self, "table"):
            self._standalone()
        if self._rows == rows:
            return
        index = self.table.currentRow()
        selected = self._rows[index].market if 0 <= index < len(self._rows) else None
        self._rows = rows
        with QtCore.QSignalBlocker(self.table):
            self.table.setRowCount(len(rows))
            for number, row in enumerate(rows):
                values = (
                    row.name,
                    row.decision,
                    row.bias,
                    row.horizon,
                    row.motivation,
                    row.upcoming,
                    row.review,
                )
                for column, value in enumerate(values):
                    item = self.table.item(number, column)
                    if item is None:
                        item = QtWidgets.QTableWidgetItem()
                        self.table.setItem(number, column, item)
                    if item.text() != value:
                        item.setText(value)
                        item.setToolTip(escape(value))
                    tone = {1: row.decision_tone, 4: row.motivation_tone}.get(column)
                    if item.data(QtCore.Qt.UserRole) != tone:
                        item.setData(QtCore.Qt.UserRole, tone)
                        colors = STATUS_COLORS.get(tone)
                        foreground, background = (
                            (QtGui.QBrush(QtGui.QColor(color)) for color in colors)
                            if colors else (QtGui.QBrush(), QtGui.QBrush())
                        )
                        item.setForeground(foreground)
                        item.setBackground(background)
                if row.market == selected:
                    self.table.setCurrentCell(number, 0)
            if rows and (selected is None or all(row.market != selected for row in rows)):
                self.table.setCurrentCell(0, 0)
        self._display_selection()

    def set_alert(self, message: str) -> None:
        # The controller also emits a tray message for the complete universe. It has no
        # structured identifiers, so it must never be attached to a market chart.
        if not message:
            self.alert.clear()
            self.alert.hide()

    def _display_selection(self, *_args: object) -> None:
        if self.integrated:
            feed = self.session_feed
            if feed and self._epic and (self._epic in feed.issues or self._epic in feed.views):
                from trading_ig_assistant.ui.pages.session_detail import render

                self.alert.hide()
                self._detailed_market = None
                if self._epic in feed.issues:
                    self.detail.setProperty("planHtml", None)
                    self.detail.setPlainText(feed.issues[self._epic])
                else:
                    render(self.detail, feed.views[self._epic])
                return
            row = self.row_for(self._market)
            # No fallback to a different plan, even within the same underlying.
            primary = next((
                alert for alert in self.alerts_page.active
                if row and (not self._epic or self._epic == row.reference_epic)
                and alert.market == row.market and alert.reference_epic == row.reference_epic
                and alert.scenario_key == row.scenario_key
            ), None)
            self.alert.setText(self.alerts_page.describe(primary) if primary else "")
            self.alert.setVisible(primary is not None)
        else:
            index = self.table.currentRow()
            row = self._rows[index] if 0 <= index < len(self._rows) else None
        if row is None:
            self.detail.setProperty("planHtml", None)
            self.detail.setPlainText(
                ("No analysis available for this market" if self.english
                 else "Analyse indisponible pour cette valeur") if self._market else
                ("Select a market" if self.english else "Sélectionner une valeur")
            )
            if not self.integrated:
                self.chart.clear()
                self.chart.setTitle("")
            self._plotted = None
            self._detailed_market = None
            return
        detail = escape(row.detail).replace("\n", "<br>")
        if row.status_lines:
            details = "<br>".join(" · ".join(part.html() for part in line)
                                  for line in row.status_lines)
            detail = details + "<br><br>" + detail
        if self.integrated:
            context = ""
            if self._epic and row.reference_epic != self._epic:
                prefix = "Selected contract" if self.english else "Contrat sélectionné"
                reference = "Analysis reference" if self.english else "Référence de l’analyse"
                context = (
                    f"<p>{prefix} · {escape(self._epic)}<br>"
                    f"{reference} · {escape(row.reference_epic or '—')}</p>"
                )
            review = "Review" if self.english else "Réexamen"
            opinion = "AI view" if self.english else "Avis IA"
            event = "Next event" if self.english else "Prochaine annonce"
            condition = row.condition or row.motivation
            selected = self._epic or row.reference_epic
            card = dict(row.contract_details).get(selected)
            if not card:
                card = (("Contract data unavailable" if self.english else
                         "Fiche du contrat indisponible") + " · " + selected)
            def paragraph(value: str) -> str:
                return "<p>" + escape(value).replace("\n", "<br>") + "</p>" if value else ""

            policy = ("Simulation only · no IG order" if self.english else
                      "Simulation uniquement · aucun envoi à IG")
            reference = (f'<b>{escape(row.name)} · {escape(row.reference_epic)}</b>'
                         + paragraph(row.summary or condition)
                         + f'{review} · {escape(row.review)}<br>{event} · {escape(row.upcoming)}')
            details = paragraph(card)
            first = (details + reference if selected != row.reference_epic else reference + details)
            detail = (
                f'<b>{policy}</b><br>{first}'
                f'<p>{opinion} · {escape(row.opinion)}</p>{paragraph(row.ai_detail)}'
                f'{context}{detail}'
            )
        links = tuple(
            f'<a href="{escape(url, quote=True)}">{escape(title)}</a>'
            for title, url in row.sources
            if _web_link(url)
        )
        if links:
            detail += "<p>Sources · " + "<br>".join(links) + "</p>"
        if self.detail.property("planHtml") != detail:
            scrollbar = self.detail.verticalScrollBar()
            position = scrollbar.value() if self._detailed_market == (row.market, self._epic) else 0
            self.detail.setProperty("planHtml", detail)
            self.detail.setHtml(detail)
            scrollbar.setValue(position)
        self._detailed_market = (row.market, self._epic)
        if self.integrated:
            return
        chart_key = (row.market, row.chart_label, row.prices, row.annotations)
        if chart_key == self._plotted:
            return
        self.chart.clear()
        self.chart.setTitle(row.chart_label)
        if row.prices:
            timestamps = [timestamp for timestamp, _ in row.prices]
            prices = [price for _, price in row.prices]
            self.chart.plot(timestamps, prices, pen=pg.mkPen("#63aef8", width=2))
            for label, price, color in row.annotations:
                position = 0.26 if label == "Zone basse" else 0.08
                self.chart.addItem(
                    pg.InfiniteLine(
                        pos=price,
                        angle=0,
                        pen=pg.mkPen(color, style=QtCore.Qt.DashLine),
                        label=label,
                        labelOpts={"position": position, "color": color},
                    )
                )
            self.chart.enableAutoRange()
        self._plotted = chart_key


def _web_link(url: str) -> bool:
    try:
        uri = urlsplit(url)
    except ValueError:
        return False
    return uri.scheme == "https" and bool(uri.hostname) and uri.username is None
