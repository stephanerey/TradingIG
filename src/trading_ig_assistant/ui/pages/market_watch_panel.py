"""Observation controls and source coverage for the GUI V2 market watch."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from html import escape
from typing import Protocol

from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchSourceState,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.plan_alerts_page import local_stamp


class MarketWatchController(Protocol):
    snapshot_changed: QtCore.pyqtBoundSignal

    def publish_current(self) -> None: ...
    def refresh(self) -> None: ...
    def set_running(self, running: bool) -> None: ...
    def set_auto_start_public(self, enabled: bool) -> None: ...
    def set_discovery_enabled(self, enabled: bool) -> None: ...


class MarketWatchPanel(QtWidgets.QWidget):
    def __init__(
        self, language: LanguageManager, controller: MarketWatchController, *,
        initial_snapshot: MarketWatchSnapshot | None = None,
    ) -> None:
        super().__init__()
        self._background_only = False
        self._market = ""
        self._language = language
        self._controller = controller
        self._snapshot: MarketWatchSnapshot | None = None
        layout = QtWidgets.QVBoxLayout(self)

        controls = QtWidgets.QHBoxLayout()
        self.run_button = QtWidgets.QPushButton()
        self.run_button.clicked.connect(self._toggle_running)
        self.refresh_button = QtWidgets.QPushButton()
        self.refresh_button.clicked.connect(controller.refresh)
        self.auto_start_checkbox = QtWidgets.QCheckBox()
        self.auto_start_checkbox.toggled.connect(controller.set_auto_start_public)
        self.discovery_checkbox = QtWidgets.QCheckBox()
        self.discovery_checkbox.toggled.connect(controller.set_discovery_enabled)
        controls.addWidget(self.run_button)
        controls.addWidget(self.refresh_button)
        controls.addStretch(1)
        controls.addWidget(self.auto_start_checkbox)
        controls.addWidget(self.discovery_checkbox)
        layout.addLayout(controls)

        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        self.summary.setProperty("role", "muted")
        layout.addWidget(self.summary)

        events_panel = QtWidgets.QWidget()
        events_layout = QtWidgets.QVBoxLayout(events_panel)
        events_layout.setContentsMargins(0, 0, 0, 0)
        event_controls = QtWidgets.QHBoxLayout()
        self.events_label = QtWidgets.QLabel()
        self.event_filter = QtWidgets.QComboBox()
        for value in ("all", "news", "scheduled"):
            self.event_filter.addItem("", value)
        self.event_filter.currentIndexChanged.connect(self._render_events)
        self.open_link_button = QtWidgets.QPushButton()
        self.open_link_button.clicked.connect(self._open_selected_link)
        self.market_filter = QtWidgets.QComboBox()
        self.market_filter.addItem("", "")
        self.market_filter.currentIndexChanged.connect(self._render_events)
        self.market_filter.hide()
        event_controls.addWidget(self.events_label, 1)
        event_controls.addWidget(self.market_filter)
        event_controls.addWidget(self.event_filter)
        event_controls.addWidget(self.open_link_button)
        events_layout.addLayout(event_controls)
        self.events_table = _read_only_table(7, stretch_column=0)
        self.events_table.itemSelectionChanged.connect(self._update_open_link)
        self.events_table.cellDoubleClicked.connect(lambda _row, _col: self._open_selected_link())
        events_layout.addWidget(self.events_table, 1)
        self.events_empty = QtWidgets.QLabel()
        self.events_empty.setWordWrap(True)
        self.events_empty.setProperty("role", "muted")
        events_layout.addWidget(self.events_empty)

        sources_panel = self.source_details = QtWidgets.QWidget()
        sources_layout = QtWidgets.QVBoxLayout(sources_panel)
        sources_layout.setContentsMargins(0, 0, 0, 0)
        self.sources_label = QtWidgets.QLabel()
        sources_layout.addWidget(self.sources_label)
        self.sources_table = _read_only_table(9, stretch_column=0)
        sources_layout.addWidget(self.sources_table, 1)

        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(events_panel)
        self.splitter.addWidget(sources_panel)
        self.splitter.setSizes([280, 200])
        layout.addWidget(self.splitter, 1)

        self.retranslate_ui()
        controller.snapshot_changed.connect(self.set_snapshot)
        if initial_snapshot is not None:
            self.set_snapshot(initial_snapshot)
        else:
            controller.publish_current()

    def set_background_only(self) -> None:
        self._background_only = True
        for widget in (
            self.run_button, self.refresh_button, self.auto_start_checkbox, self.discovery_checkbox,
            self.event_filter, self.source_details,
        ):
            widget.hide()
        self.market_filter.show()
        self.events_table.setColumnCount(8)
        # Keep operational timestamps and transmission delays available in tooltips.
        self.events_table.setColumnHidden(4, True)
        self.events_table.setColumnHidden(5, True)
        header = self.events_table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        metrics = self.events_table.fontMetrics()
        header.setMinimumSectionSize(metrics.horizontalAdvance("Attribution") + 24)
        for column, example in (
            (1, "Calendrier FOMC"), (2, "Valeurs concernées"),
            (3, "Échéance · 00/00 00:00:00 UTC+00:00"),
            (6, "Non confirmée"), (7, "Risque intrajournalier"),
        ):
            self.events_table.setColumnWidth(column, metrics.horizontalAdvance(example) + 32)
        self.set_calendar(False)
        self.retranslate_ui()

    def set_calendar(self, enabled: bool) -> None:
        self.event_filter.setCurrentIndex(
            self.event_filter.findData("scheduled" if enabled else "news")
        )

    def set_selected_market(self, market: str) -> None:
        if self._market == market:
            return
        self._market = market
        self._set_market_filter()
        self._render_events()

    def _set_market_filter(self) -> None:
        filtered = bool(self.market_filter.currentData())
        text = self._language.text
        with QtCore.QSignalBlocker(self.market_filter):
            self.market_filter.clear()
            self.market_filter.setAccessibleName(text("sentiment.market"))
            self.market_filter.addItem(
                "Toutes les valeurs" if self._language.locale == "fr_FR" else "All markets", ""
            )
            if self._market:
                self.market_filter.addItem(
                    text(f"watch.market.{self._market.lower()}"), self._market,
                )
                if filtered:
                    self.market_filter.setCurrentIndex(1)

    def set_snapshot(self, snapshot: MarketWatchSnapshot) -> None:
        self._snapshot = snapshot
        self._render()

    def retranslate_ui(self) -> None:
        text = self._language.text
        self.refresh_button.setText(text("watch.refresh"))
        self.auto_start_checkbox.setText(text("watch.auto_start"))
        self.auto_start_checkbox.setToolTip(text("watch.auto_start_tooltip"))
        self.events_label.setText(text("watch.events"))
        self.sources_label.setText(text("watch.sources"))
        self.open_link_button.setText(text("watch.open_link"))
        self.event_filter.setAccessibleName(text("watch.filter_label"))
        for index in range(self.event_filter.count()):
            value = self.event_filter.itemData(index)
            self.event_filter.setItemText(index, text(f"watch.filter.{value}"))
        self.events_table.setAccessibleName(text("watch.events"))
        self.sources_table.setAccessibleName(text("watch.sources"))
        self.events_table.setHorizontalHeaderLabels([
            text(f"watch.column.{name}")
            for name in (
                "event", "source", "markets", "original_time", "received_time", "lag",
                "verification",
            )
        ])
        if self._background_only:
            fr = self._language.locale == "fr_FR"
            self._set_market_filter()
            self.events_table.horizontalHeaderItem(2).setText(
                "Valeurs concernées" if fr else "Relevant markets"
            )
            self.events_table.horizontalHeaderItem(3).setText(
                "Heure locale" if fr else "Local time"
            )
            self.events_table.setHorizontalHeaderItem(
                7, QtWidgets.QTableWidgetItem("Risque intrajournalier" if fr else "Intraday risk"),
            )
        self.sources_table.setHorizontalHeaderLabels([
            text(f"watch.column.{name}")
            for name in (
                "source", "status", "cadence", "last_success", "next_due", "credits", "gap",
                "useful", "median_delay",
            )
        ])
        self.sources_table.horizontalHeaderItem(5).setToolTip(text("watch.credits_tooltip"))
        self.sources_table.horizontalHeaderItem(6).setToolTip(text("watch.gap_tooltip"))
        self.sources_table.horizontalHeaderItem(7).setToolTip(text("watch.useful_tooltip"))
        self.sources_table.horizontalHeaderItem(8).setToolTip(text("watch.median_delay_tooltip"))
        self._render()

    def _render(self) -> None:
        text = self._language.text
        snapshot = self._snapshot
        busy = bool(snapshot and snapshot.busy)
        running = bool(snapshot and snapshot.running)
        self.run_button.setText(text("watch.pause" if running else "watch.start"))
        self.run_button.setEnabled(not busy or running)
        self.refresh_button.setVisible(not running and not self._background_only)
        self.refresh_button.setEnabled(not busy and not running)
        with QtCore.QSignalBlocker(self.auto_start_checkbox):
            self.auto_start_checkbox.setChecked(bool(snapshot and snapshot.auto_start_public))
        self.discovery_checkbox.setEnabled(not busy)
        with QtCore.QSignalBlocker(self.discovery_checkbox):
            self.discovery_checkbox.setChecked(bool(snapshot and snapshot.discovery_enabled))

        sources = snapshot.sources if snapshot else ()
        with_x = any(source.source_id == "x-recent-posts" for source in sources)
        discovery = "watch.discovery_with_x" if with_x else "watch.discovery"
        self.discovery_checkbox.setText(text(discovery))
        self.discovery_checkbox.setToolTip(text(f"{discovery}_tooltip"))
        available = sum(source.status == "available" for source in sources)
        partial = sum(source.status == "partial" for source in sources)
        state = "busy" if busy else "running" if running else "paused"
        summary = text("watch.summary").format(
            state=text(f"watch.state.{state}"), available=available, total=len(sources)
        )
        if partial:
            summary += " · " + text("watch.partial_summary").format(count=partial)
        if snapshot and snapshot.error:
            summary += " · " + text("watch.failure")
        if snapshot and snapshot.auto_start_save_failed:
            summary += " · " + text("watch.auto_start_save_failed")
        self.summary.setText(summary)
        self._render_events()
        self._render_sources(sources)

    def _render_events(self) -> None:
        snapshot = self._snapshot
        items = snapshot.events if snapshot else ()
        filter_kind = self.event_filter.currentData()
        if filter_kind == "scheduled":
            items = tuple(sorted((item for item in items if _is_scheduled(item)), key=_sort_time))
        elif filter_kind == "news":
            items = tuple(item for item in items if not _is_scheduled(item))
        if self._background_only:
            market = self.market_filter.currentData()
            if market:
                items = tuple(
                    item for item in items if any(m.value == market for m in item.markets)
                )
        selected = self._selected_event()
        selected_id = selected.data(QtCore.Qt.UserRole + 1) if selected else None
        self.events_table.clearSelection()
        self.events_table.setRowCount(len(items))
        for row, item in enumerate(items):
            self._render_event(row, item)
            if item.item_id == selected_id:
                self.events_table.selectRow(row)
        self.events_empty.setText(self._language.text("watch.events_empty"))
        self.events_empty.setVisible(not items)
        self._update_open_link()

    def _render_event(self, row: int, item: WatchItem) -> None:
        text = self._language.text
        original_time = text("watch.time.unknown")
        exact = None
        if item.scheduled_date is not None:
            original_time = text("watch.time.scheduled_date").format(
                day=item.scheduled_date.isoformat()
            )
        elif item.published_date is not None:
            original_time = text("watch.time.published_date").format(
                day=item.published_date.isoformat()
            )
        else:
            for kind, stamp in (
                ("scheduled", item.scheduled_at_utc),
                ("published", item.published_at_utc),
                ("updated", item.updated_at_utc),
            ):
                if stamp is not None:
                    exact = stamp
                    original_time = text(f"watch.time.{kind}").format(
                        time=local_stamp(stamp) if self._background_only else _time(stamp)
                    )
                    break
        delay = None
        received = item.evidence_received_at_utc or item.observed_at_utc
        if not _is_scheduled(item) and item.published_at_utc is not None:
            elapsed = (received - item.published_at_utc).total_seconds()
            if elapsed >= 0:
                delay = int(elapsed)
        markets = tuple(text(f"watch.market.{market.value.lower()}") for market in item.markets)
        market_summary = ", ".join(markets[:2]) or "—"
        if len(markets) > 2:
            market_summary += f" +{len(markets) - 2}"
        values = (
            item.title, item.source, market_summary, original_time, _time(received),
            self._duration(delay), text(f"watch.verification.{item.verification}"),
        )
        if self._background_only:
            market = self.market_filter.currentData()
            # Risk belongs to the underlying and its next event, never infer it from a headline.
            risks = [
                (text(f"watch.market.{s.market.value.lower()}"),
                 text(f"sentiment.level.{s.event_risk.value}"))
                for s in self._snapshot.sentiments
                if s.horizon == SentimentHorizon.INTRADAY and s.next_event is not None
                and s.next_event.item_id == item.item_id
                and (not market or market == s.market.value)
            ]
            risk = " · ".join(f"{name} · {level}" for name, level in risks)
            values = (*values, risk or "—")
        for col, value in enumerate(values):
            cell = QtWidgets.QTableWidgetItem(value)
            cell.setToolTip(value)
            if col == 0:
                cell.setData(QtCore.Qt.UserRole, item.source_url)
                cell.setData(QtCore.Qt.UserRole + 1, item.item_id)
                tooltip = escape(value)
                if item.author:
                    tooltip += "<br>" + escape(item.author)
                cell.setToolTip(f"<qt>{tooltip}</qt>")
            elif col == 1:
                cell.setToolTip(f"<qt>{escape(value)}</qt>")
            elif col == 2 and markets:
                cell.setToolTip("\n".join(markets))
            elif col == 3 and item.scheduled_date is not None:
                cell.setToolTip(text("watch.time.scheduled_date_tooltip"))
            elif col == 3 and item.published_date is not None:
                cell.setToolTip(text("watch.time.published_date_tooltip"))
            elif col == 3 and self._background_only:
                tooltip = original_time
                if exact:
                    tooltip += "\n" + _precise_time(exact)
                tooltip += "\n" + text("watch.time.evidence_receipt").format(
                    time=_precise_time(received)
                )
                if delay is not None:
                    tooltip += "\n" + text("watch.column.lag") + " · " + self._duration(delay)
                cell.setToolTip(tooltip)
            elif col == 7 and value == "—":
                cell.setToolTip(
                    "Pas de risque attribué à cette publication dans la note intrajournalière."
                    if self._language.locale == "fr_FR" else
                    "No intraday assessment ties a risk to this publication."
                )
            elif col == 4:
                tooltip = text("watch.time.evidence_receipt").format(time=_precise_time(received))
                if received != item.observed_at_utc:
                    tooltip += "\n" + text("watch.time.first_receipt").format(
                        time=_precise_time(item.observed_at_utc)
                    )
                cell.setToolTip(tooltip)
            self.events_table.setItem(row, col, cell)

    def _render_sources(self, sources: tuple[WatchSourceState, ...]) -> None:
        text = self._language.text
        known_statuses = {
            "idle", "available", "partial", "stale", "unavailable", "disabled", "quota",
        }
        known_details = {
            "x_access_denied", "x_budget_exhausted", "x_network_error", "x_page_incomplete",
            "x_poll_too_soon", "x_rate_limited", "x_request_failed", "x_response_invalid",
            "x_token_missing",
            "invalid_feed_entries", "fed_statement_unconfirmed", "fed_statement_unreachable",
        }
        self.sources_table.setRowCount(len(sources))
        for row, source in enumerate(sources):
            state = source.status if source.status in known_statuses else "unavailable"
            coverage = (
                f"{source.useful_items}/{source.observed_items}" if source.useful_items is not None
                and source.observed_items is not None else "—"
            )
            values = (
                source.name,
                text(f"watch.source_status.{state}"),
                self._duration(source.interval_seconds),
                _time(source.last_success_at_utc),
                _time(source.next_due_at_utc),
                str(source.credits) if source.kind == "tavily" else "—",
                self._duration(source.gap_seconds),
                coverage,
                self._duration(source.publication_delay_seconds),
            )
            for col, value in enumerate(values):
                cell = QtWidgets.QTableWidgetItem(value)
                tooltip = value
                if col == 1:
                    tooltip += "\n" + text("watch.last_attempt").format(
                        time=_time(source.last_attempt_at_utc)
                    )
                    if source.detail and state in {"partial", "unavailable", "quota"}:
                        key = (
                            f"watch.source_detail.{source.detail}"
                            if source.detail in known_details else "watch.source_incomplete"
                        )
                        tooltip += "\n" + text(key)
                elif col == 7:
                    tooltip = text("watch.useful_tooltip")
                    if source.useful_markets:
                        tooltip += "\n" + ", ".join(
                            text(f"watch.market.{market.value.lower()}")
                            for market in source.useful_markets
                        )
                elif col == 8:
                    tooltip = text("watch.median_delay_tooltip")
                    if source.publication_delay_measured_at_utc:
                        tooltip += "\n" + text("watch.delay_sample").format(
                            count=source.publication_delay_samples,
                            time=_precise_time(source.publication_delay_measured_at_utc),
                        )
                cell.setToolTip(tooltip)
                self.sources_table.setItem(row, col, cell)

    def _duration(self, seconds: int | None) -> str:
        if seconds is None:
            return "—"
        unit_name, unit_size = "second", 1
        for name, threshold in (("day", 86400), ("hour", 3600), ("minute", 60)):
            if seconds >= threshold:
                unit_name, unit_size = name, threshold
                break
        value = seconds / unit_size
        formatted = self._language.text(f"watch.duration.{unit_name}")
        number = QtCore.QLocale(self._language.locale).toString(
            value, "f", 0 if value.is_integer() else 1
        )
        return formatted.format(value=number)

    def _toggle_running(self) -> None:
        self._controller.set_running(not bool(self._snapshot and self._snapshot.running))

    def _selected_event(self) -> QtWidgets.QTableWidgetItem | None:
        rows = self.events_table.selectionModel().selectedRows()
        return self.events_table.item(rows[0].row(), 0) if rows else None

    def _selected_link(self) -> QtCore.QUrl | None:
        item = self._selected_event()
        raw_url = item.data(QtCore.Qt.UserRole) if item else None
        if not isinstance(raw_url, str):
            return None
        url = QtCore.QUrl(raw_url, QtCore.QUrl.StrictMode)
        if url.isValid() and url.scheme() == "https" and url.host() and not url.userInfo():
            return url
        return None

    def _update_open_link(self) -> None:
        self.open_link_button.setEnabled(self._selected_link() is not None)

    def _open_selected_link(self) -> None:
        url = self._selected_link()
        if url is not None:
            QtGui.QDesktopServices.openUrl(url)


def _read_only_table(columns: int, *, stretch_column: int) -> QtWidgets.QTableWidget:
    table = QtWidgets.QTableWidget(0, columns)
    table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
    table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(stretch_column, QtWidgets.QHeaderView.Stretch)
    return table


def _time(stamp: datetime | None) -> str:
    return stamp.astimezone(UTC).strftime("%Y-%m-%d %H:%M") if stamp else "—"


def _precise_time(stamp: datetime) -> str:
    return stamp.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _is_scheduled(item: WatchItem) -> bool:
    return item.scheduled_at_utc is not None or item.scheduled_date is not None


def _sort_time(item: WatchItem) -> datetime:
    if item.scheduled_at_utc is not None:
        return item.scheduled_at_utc
    return datetime.combine(item.scheduled_date or date.max, time.max, tzinfo=UTC)
