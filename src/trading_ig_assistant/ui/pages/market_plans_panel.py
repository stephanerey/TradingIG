"""Read-only market analysis and local alert display."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from urllib.parse import urlsplit

import pyqtgraph as pg
from PyQt5 import QtCore, QtGui, QtWidgets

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


class _StatusDelegate(QtWidgets.QStyledItemDelegate):
    def initStyleOption(self, option: QtWidgets.QStyleOptionViewItem,
                        index: QtCore.QModelIndex) -> None:
        super().initStyleOption(option, index)
        brush = index.data(QtCore.Qt.ForegroundRole)
        if isinstance(brush, QtGui.QBrush) and brush.style() != QtCore.Qt.NoBrush:
            option.palette.setBrush(QtGui.QPalette.HighlightedText, brush)


class MarketPlansPanel(QtWidgets.QWidget):
    analysis_requested = QtCore.pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("marketPlansPanel")
        self._rows: tuple[MarketPlanRow, ...] = ()
        self._plotted: object = None
        self._detailed_market: str | None = None
        layout = QtWidgets.QVBoxLayout(self)
        toolbar = QtWidgets.QHBoxLayout()
        self.priority = QtWidgets.QLabel()
        self.priority.setTextFormat(QtCore.Qt.PlainText)
        self.priority.setWordWrap(True)
        toolbar.addWidget(self.priority, 1)
        self.analyze = QtWidgets.QPushButton("Analyser mes marchés maintenant")
        self.analyze.setObjectName("analyzeMarketPlans")
        self.analyze.clicked.connect(self.analysis_requested)
        toolbar.addWidget(self.analyze)
        layout.addLayout(toolbar)
        self.status = QtWidgets.QLabel()
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")
        layout.addWidget(self.status)

        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setObjectName("marketPlansTable")
        self.table.setHorizontalHeaderLabels(
            (
                "Marché",
                "Décision",
                "Biais",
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
        for column, width in enumerate((117, 111, 76, 62, 215, 212, 202)):
            self.table.setColumnWidth(column, width)
        self.table.verticalHeader().setDefaultSectionSize(29)
        self.table.setFixedHeight(194)
        self.table.currentCellChanged.connect(self._display_selection)
        layout.addWidget(self.table)

        self.alert = QtWidgets.QLabel()
        self.alert.setTextFormat(QtCore.Qt.PlainText)
        self.alert.setWordWrap(True)
        self.alert.hide()
        layout.addWidget(self.alert)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.chart = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem(utcOffset=0)})
        self.chart.setBackground("#101a29")
        self.chart.setMinimumWidth(225)
        self.chart.showGrid(x=True, y=True, alpha=0.16)
        self.chart.setLabel("bottom", "UTC")
        self.chart.setLabel("left", "Cours de référence")
        splitter.addWidget(self.chart)
        self.detail = QtWidgets.QTextBrowser()
        self.detail.setObjectName("marketPlanDetail")
        self.detail.setOpenExternalLinks(True)
        splitter.addWidget(self.detail)
        splitter.setSizes([520, 600])
        layout.addWidget(splitter, 1)

    def set_view(
        self,
        rows: tuple[MarketPlanRow, ...],
        *,
        priority: str,
        status: str,
        can_analyze: bool,
    ) -> None:
        self.priority.setText(priority)
        self.status.setText(status)
        self.analyze.setEnabled(can_analyze)
        self.analyze.setToolTip(status if not can_analyze else "")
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
        self.alert.setText(message)
        self.alert.setVisible(bool(message))

    def _display_selection(self, *_args: object) -> None:
        index = self.table.currentRow()
        row = self._rows[index] if 0 <= index < len(self._rows) else None
        if row is None:
            self.detail.clear()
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
        links = tuple(
            f'<a href="{escape(url, quote=True)}">{escape(title)}</a>'
            for title, url in row.sources
            if _web_link(url)
        )
        if links:
            detail += "<p>Sources · " + "<br>".join(links) + "</p>"
        if self.detail.property("planHtml") != detail:
            scrollbar = self.detail.verticalScrollBar()
            position = scrollbar.value() if self._detailed_market == row.market else 0
            self.detail.setProperty("planHtml", detail)
            self.detail.setHtml(detail)
            scrollbar.setValue(position)
        self._detailed_market = row.market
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
