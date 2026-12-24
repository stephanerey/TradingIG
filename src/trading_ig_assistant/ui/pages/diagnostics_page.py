"""Observed service health for GUI V2 without active probing."""

from __future__ import annotations

from datetime import UTC, datetime

from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.health import HealthServiceVM, public_watch_receptions
from trading_ig_assistant.app.projections.research_diagnostics import (
    MarketSeriesHealthVM,
)
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.openai_activity import OpenAIRequestActivity
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY
from trading_ig_assistant.ui.theme.tokens import DARK_THEME_TOKENS

_MARKETS_BY_EPIC = {epic: market.value for market, epic in INITIAL_IG_REFERENCE_EPICS}
_QUALITY_REASONS = {
    "NO_ATTESTED_CANDLES": "diagnostics.quality.no_attested_candles",
    "STALE_SERIES": "diagnostics.quality.stale",
}
_ACTIVITY_HEADERS = ("type", "started", "finished", "state", "model", "markets", "detail")
_ACTIVITY_KINDS = {"plans_web", "plans_structured", "watch_automatic", "watch_manual"}
_ACTIVITY_COLORS = {
    "started": DARK_THEME_TOKENS.semantic_warning,
    "response": DARK_THEME_TOKENS.semantic_profit,
    "failed": DARK_THEME_TOKENS.semantic_loss,
}
_CANONICAL_MARKETS = frozenset(market.value for market in CanonicalUnderlyingId)


class DiagnosticsPage(QtWidgets.QWidget):
    archive_requested = QtCore.pyqtSignal(object)

    def __init__(
        self, language: LanguageManager, *, archive_navigation: bool = False,
        background_watch: bool = False,
    ) -> None:
        super().__init__()
        self._language = language
        self._archive_navigation = archive_navigation
        self._background_watch = background_watch
        self._public_watch: MarketWatchSnapshot | None = None
        self._health: tuple[HealthServiceVM, ...] = ()
        self._series_health: tuple[MarketSeriesHealthVM, ...] = ()
        self._openai_activity: tuple[OpenAIRequestActivity, ...] = ()
        self._displayed_activity: tuple[OpenAIRequestActivity, ...] = ()
        self._activity_payloads = ("", "")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        self.title = QtWidgets.QLabel()
        font = self.title.font()
        font.setPointSize(16)
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)
        from trading_ig_assistant import __version__

        layout.addWidget(QtWidgets.QLabel(f"TradingIG v{__version__}"))
        self.tabs = QtWidgets.QTabWidget()
        health_panel = QtWidgets.QWidget()
        health_layout = QtWidgets.QVBoxLayout(health_panel)
        self.health_table = QtWidgets.QTableWidget(0, 5)
        self.health_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.health_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        health_header = self.health_table.horizontalHeader()
        health_header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        health_header.setStretchLastSection(True)
        health_layout.addWidget(self.health_table)
        self.tabs.addTab(health_panel, "")
        quality_panel = QtWidgets.QWidget()
        quality_layout = QtWidgets.QVBoxLayout(quality_panel)
        self.quality_summary = QtWidgets.QLabel()
        self.quality_summary.setWordWrap(True)
        quality_layout.addWidget(self.quality_summary)
        self.archive_hint = QtWidgets.QLabel()
        self.archive_hint.setWordWrap(True)
        self.archive_hint.setProperty("role", "muted")
        self.archive_hint.hide()
        quality_layout.addWidget(self.archive_hint)
        self.quality_table = QtWidgets.QTableWidget(0, 10)
        self.quality_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.quality_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.quality_table.verticalHeader().hide()
        quality_header = self.quality_table.horizontalHeader()
        quality_header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        quality_header.setSectionResizeMode(9, QtWidgets.QHeaderView.Stretch)
        self.quality_table.cellDoubleClicked.connect(self._request_archive)
        self.open_archive = QtWidgets.QPushButton()
        self.open_archive.clicked.connect(
            lambda: self._request_archive(self.quality_table.currentRow(), 0)
        )
        self.quality_table.currentCellChanged.connect(self._update_archive_access)
        quality_layout.addWidget(self.open_archive, 0, QtCore.Qt.AlignLeft)
        quality_layout.addWidget(self.quality_table)
        self.tabs.addTab(quality_panel, "")
        # Keep the existing tab identifiers for incidents and AI requests.
        self._sources = QtWidgets.QWidget()
        self._sources_layout = QtWidgets.QVBoxLayout(self._sources)
        self._sources_index = self.tabs.addTab(self._sources, "")
        self.tabs.setTabVisible(self._sources_index, False)
        incident_panel = QtWidgets.QWidget()
        incident_layout = QtWidgets.QVBoxLayout(incident_panel)
        self.incident_message = QtWidgets.QLabel()
        self.incident_message.setAlignment(QtCore.Qt.AlignCenter)
        self.incident_message.setWordWrap(True)
        incident_layout.addWidget(self.incident_message)
        self.tabs.addTab(incident_panel, "")
        activity_panel = QtWidgets.QWidget()
        activity_layout = QtWidgets.QVBoxLayout(activity_panel)
        self.openai_activity_summary = QtWidgets.QLabel()
        self.openai_activity_summary.setWordWrap(True)
        activity_layout.addWidget(self.openai_activity_summary)
        self.openai_attempt_detail = QtWidgets.QLabel()
        self.openai_attempt_detail.setWordWrap(True)
        self.openai_attempt_detail.setTextFormat(QtCore.Qt.PlainText)
        self.openai_attempt_detail.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        activity_layout.addWidget(self.openai_attempt_detail)
        self.openai_activity_table = QtWidgets.QTableWidget(0, len(_ACTIVITY_HEADERS))
        self.openai_activity_table.setObjectName("openaiActivityTable")
        self.openai_activity_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.openai_activity_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.openai_activity_table.verticalHeader().hide()
        activity_header = self.openai_activity_table.horizontalHeader()
        activity_header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        activity_header.setSectionResizeMode(5, QtWidgets.QHeaderView.Interactive)
        activity_header.setSectionResizeMode(6, QtWidgets.QHeaderView.Stretch)
        self.openai_activity_table.setColumnWidth(5, 155)
        self.openai_activity_table.currentCellChanged.connect(self._refresh_activity_detail)
        activity_splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        activity_splitter.setChildrenCollapsible(False)
        activity_splitter.addWidget(self.openai_activity_table)
        payloads = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        payloads.setChildrenCollapsible(False)
        self.openai_request_label, self.openai_request_text = self._activity_payload_pane(payloads)
        response_label, response_text = self._activity_payload_pane(payloads)
        self.openai_response_label, self.openai_response_text = response_label, response_text
        payloads.setSizes([500, 500])
        activity_splitter.addWidget(payloads)
        activity_splitter.setSizes([240, 280])
        activity_layout.addWidget(activity_splitter)
        self.tabs.addTab(activity_panel, "")
        layout.addWidget(self.tabs, stretch=1)
        self.retranslate_ui()

    def set_health(self, snapshots: tuple[HealthServiceVM, ...]) -> None:
        self._health = snapshots
        self._refresh()

    def set_public_watch(self, snapshot: MarketWatchSnapshot | None) -> None:
        self._public_watch = snapshot
        self._refresh()

    def set_data_quality(self, snapshots: tuple[MarketSeriesHealthVM, ...]) -> None:
        self._series_health = snapshots
        self._refresh_data_quality()

    def install_source_details(self, widget: QtWidgets.QWidget | None) -> None:
        if widget is None or self._sources_layout.indexOf(widget) >= 0:
            return
        self._sources_layout.addWidget(widget)
        widget.show()
        self.tabs.setTabVisible(self._sources_index, True)

    def show_source_details(self) -> None:
        if self._sources_layout.count():
            self.tabs.setCurrentWidget(self._sources)

    def set_openai_activity(self, rows: tuple[OpenAIRequestActivity, ...]) -> None:
        if self._openai_activity == rows:
            return
        self._openai_activity = rows
        self._refresh_openai_activity()

    def retranslate_ui(self) -> None:
        self.title.setText(self._language.text("nav.diagnostics"))
        spec = PAGE_SPEC_BY_KEY["diagnostics"]
        for index, key in enumerate((*spec.tab_keys, "tab.openai_activity")):
            self.tabs.setTabText(index, self._language.text(key))
        self.health_table.setHorizontalHeaderLabels(
            tuple(
                self._language.text(key)
                for key in (
                    "diagnostics.service",
                    "diagnostics.state",
                    "diagnostics.summary",
                    "diagnostics.observed",
                    "diagnostics.reasons",
                )
            )
        )
        self.quality_table.setHorizontalHeaderLabels(
            tuple(
                self._language.text(f"diagnostics.quality.{key}")
                for key in (
                    "market", "epic", "basis", "resolution", "candles", "first",
                    "last", "age", "gaps", "state",
                )
            )
        )
        fr = self._language.locale == "fr_FR"
        self.quality_table.horizontalHeaderItem(5).setText("Première" if fr else "First")
        self.quality_table.horizontalHeaderItem(6).setText("Dernière" if fr else "Last")
        self.tabs.setTabText(
            self._sources_index, "Sources de veille" if fr else "News sources",
        )
        self.open_archive.setText(
            "Préparer le rejeu de la série" if fr else "Prepare series replay"
        )
        self.openai_activity_table.setHorizontalHeaderLabels(tuple(
            self._language.text(f"diagnostics.openai.{key}") for key in _ACTIVITY_HEADERS
        ))
        self.openai_request_label.setText(self._language.text("diagnostics.openai.request_body"))
        self.openai_response_label.setText(self._language.text("diagnostics.openai.response_body"))
        self.incident_message.setText(self._language.text("diagnostics.no_active_probe"))
        self._refresh()
        self._refresh_data_quality()
        self._refresh_openai_activity()

    def _refresh(self) -> None:
        rows = [
            (
                self._service_name(snapshot.service_id),
                self._language.text(f"diagnostics.status.{snapshot.status.value}"),
                self._summary(snapshot.summary),
                snapshot.observed_at_utc,
                ", ".join(snapshot.reason_codes) or "N/A",
            )
            for snapshot in self._health
            if not (self._background_watch and snapshot.service_id == "official-news")
        ]
        if self._background_watch:
            rows.append(self._watch_health_row())
        self.health_table.setRowCount(len(rows))
        for row_index, values in enumerate(rows):
            for column, value in enumerate(values):
                if column == 3:
                    cell = QtWidgets.QTableWidgetItem(_local_stamp(value))
                    cell.setToolTip(_utc_text(value))
                else:
                    cell = QtWidgets.QTableWidgetItem(value)
                self.health_table.setItem(row_index, column, cell)

    def _watch_health_row(self) -> tuple[str, str, str, datetime | None, str]:
        watch = self._public_watch
        received, total = public_watch_receptions(watch, datetime.now(UTC)) if watch else ((), 0)
        if watch is None:
            status, state = Availability.WARMING_UP, "waiting"
        elif watch.error:
            status, state = Availability.UNAVAILABLE, "error"
        elif not watch.running:
            status, state = Availability.STALE if received else Availability.UNAVAILABLE, "paused"
        elif received:
            status, state = Availability.READY, "collecting"
        elif watch.busy or all(source.last_attempt_at_utc is None for source in watch.sources):
            status, state = Availability.WARMING_UP, "waiting"
        else:
            status, state = Availability.UNAVAILABLE, "unavailable"
        text = self._language.text
        return (
            text("diagnostics.public_watch"), text(f"diagnostics.status.{status.value}"),
            text(f"diagnostics.public_watch.{state}"), max(received, default=None),
            text("diagnostics.public_watch.coverage").format(available=len(received), total=total),
        )

    def _refresh_data_quality(self) -> None:
        degraded = sum(item.status.value != "ready" for item in self._series_health)
        text = self._language.text
        if self._series_health:
            self.quality_summary.setText(text("diagnostics.quality.summary").format(
                total=len(self._series_health), degraded=degraded
            ))
        else:
            self.quality_summary.setText(text("diagnostics.quality.empty"))
        self.archive_hint.setText(text("diagnostics.quality.archive_hint"))
        self.archive_hint.setVisible(any(
            self._can_request_archive(item) for item in self._series_health
        ))
        self.quality_table.setRowCount(len(self._series_health))
        for row, snapshot in enumerate(self._series_health):
            market = _MARKETS_BY_EPIC.get(snapshot.source_epic)
            status = text(f"diagnostics.quality.status.{snapshot.status.value}")
            reasons = tuple(
                text(_QUALITY_REASONS[code]) if code in _QUALITY_REASONS else code
                for code in snapshot.reason_codes
            )
            values = (
                text(f"lab.market.{market}") if market else snapshot.instrument_id,
                snapshot.source_epic,
                snapshot.scope.price_basis.value.upper() if snapshot.scope else "—",
                snapshot.timeframe,
                str(snapshot.candle_count),
                _local_stamp(snapshot.first_candle_at_utc),
                _local_stamp(snapshot.last_candle_at_utc),
                (
                    f"{snapshot.freshness_seconds}s"
                    if snapshot.freshness_seconds is not None
                    else "N/A"
                ),
                str(snapshot.gap_count),
                " · ".join((status, *reasons)),
            )
            for column, value in enumerate(values):
                cell = QtWidgets.QTableWidgetItem(value)
                tooltips = [value]
                if column == 5:
                    tooltips.append(_utc_text(snapshot.first_candle_at_utc))
                elif column == 6:
                    tooltips.append(_utc_text(snapshot.last_candle_at_utc))
                if self._can_request_archive(snapshot):
                    tooltips.append(text("diagnostics.quality.archive_hint"))
                cell.setToolTip("\n".join(tooltips))
                self.quality_table.setItem(row, column, cell)

        self.open_archive.setVisible(self._archive_navigation)
        self._update_archive_access()

    def _update_archive_access(self) -> None:
        row = self.quality_table.currentRow()
        self.open_archive.setEnabled(
            0 <= row < len(self._series_health)
            and self._can_request_archive(self._series_health[row])
        )

    def _can_request_archive(self, row: MarketSeriesHealthVM) -> bool:
        return (
            self._archive_navigation and row.scope is not None
            and row.scope.source_epic in _MARKETS_BY_EPIC
            and row.scope.resolution_seconds == 60 and row.candle_count > 0
            and row.first_candle_at_utc is not None and row.last_candle_at_utc is not None
        )

    @QtCore.pyqtSlot(int, int)
    def _request_archive(self, row: int, _column: int) -> None:
        if 0 <= row < len(self._series_health):
            selection = self._series_health[row]
            if self._can_request_archive(selection):
                self.archive_requested.emit(selection)

    def show_archive_unavailable(self) -> None:
        self.archive_hint.setText(self._language.text("diagnostics.quality.archive_unavailable"))
        self.archive_hint.show()

    def _refresh_openai_activity(self) -> None:
        text = self._language.text
        current = self._selected_activity()
        current_id = current.request_id if current is not None else None
        rows = tuple(sorted(
            self._openai_activity, key=lambda row: row.started_at_utc, reverse=True,
        ))
        self._displayed_activity = rows
        if rows:
            offsets = {
                stamp.astimezone().strftime("%z")
                for row in rows for stamp in (row.started_at_utc, row.finished_at_utc)
                if stamp is not None
            }
            zone = next(iter(offsets)) if len(offsets) == 1 else ""
            for column in (1, 2):
                suffix = _ACTIVITY_HEADERS[column]
                title = text(f"diagnostics.openai.{suffix}")
                self.openai_activity_table.horizontalHeaderItem(column).setText(
                    f"{title} · UTC{zone}" if zone else title
                )
        self.openai_activity_summary.setText(
            text("diagnostics.openai.notice") if rows else text("diagnostics.openai.empty")
        )
        table = self.openai_activity_table
        with QtCore.QSignalBlocker(table):
            table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                values = self._activity_row(row)
                for column, value in enumerate(values):
                    cell = QtWidgets.QTableWidgetItem(value)
                    timestamp = {1: row.started_at_utc, 2: row.finished_at_utc}.get(column)
                    if timestamp is not None:
                        if not zone:
                            cell.setText(_local_stamp(timestamp))
                        local = timestamp.astimezone().strftime("%Z %z")
                        utc = timestamp.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
                        cell.setToolTip(f"{value} {local}\n{utc}")
                    else:
                        cell.setToolTip(value)
                    if column == 3 and row.status in _ACTIVITY_COLORS:
                        cell.setForeground(QtGui.QColor(_ACTIVITY_COLORS[row.status]))
                    table.setItem(index, column, cell)
            if rows:
                selected = next(
                    (i for i, row in enumerate(rows) if row.request_id == current_id), 0,
                )
                table.setCurrentCell(selected, 0)
        self._refresh_activity_detail()

    def _activity_row(self, row: OpenAIRequestActivity) -> tuple[str, ...]:
        text = self._language.text
        markets = ", ".join(
            text(f"lab.market.{market}") if market in _CANONICAL_MARKETS else market
            for market in row.markets
        )
        unavailable = text("diagnostics.openai.unavailable")
        end_time = text("diagnostics.openai.pending") if row.status == "started" else unavailable
        kind = row.kind if row.kind in _ACTIVITY_KINDS else "unknown"
        state = row.status if row.status in _ACTIVITY_COLORS else "unknown"
        return (
            text(f"diagnostics.openai.kind.{kind}"),
            _local_text(row.started_at_utc),
            _local_text(row.finished_at_utc) if row.finished_at_utc is not None else end_time,
            text(f"diagnostics.openai.state.{state}"),
            row.model or unavailable,
            markets or unavailable,
            " · ".join(filter(None, (row.detail, row.validation if not row.detail else "")))
            or text("diagnostics.openai.no_detail"),
        )

    @staticmethod
    def _activity_payload_pane(
        splitter: QtWidgets.QSplitter,
    ) -> tuple[QtWidgets.QLabel, QtWidgets.QPlainTextEdit]:
        pane = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(pane)
        label = QtWidgets.QLabel()
        editor = QtWidgets.QPlainTextEdit()
        editor.setReadOnly(True)
        editor.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont))
        label.setBuddy(editor)
        layout.addWidget(label)
        layout.addWidget(editor)
        splitter.addWidget(pane)
        return label, editor

    def _selected_activity(self) -> OpenAIRequestActivity | None:
        index = self.openai_activity_table.currentRow()
        if 0 <= index < len(self._displayed_activity):
            return self._displayed_activity[index]
        return None

    def _refresh_activity_detail(self, *_args: object) -> None:
        item = self._selected_activity()
        text = self._language.text
        metadata = self._attempt_summary(item) if item else ""
        self.openai_attempt_detail.setText(metadata)
        self.openai_attempt_detail.setVisible(bool(metadata))
        no_selection = text("diagnostics.openai.select")
        no_payload = text("diagnostics.openai.body_unavailable")
        waiting = text("diagnostics.openai.awaiting_response")
        self.openai_request_text.setPlaceholderText(no_payload if item else no_selection)
        response_hint = waiting if item and item.status == "started" else no_payload
        self.openai_response_text.setPlaceholderText(response_hint if item else no_selection)
        payloads = (item.request_text or "", item.response_text or "") if item else ("", "")
        for editor, previous, payload in zip(
            (self.openai_request_text, self.openai_response_text),
            self._activity_payloads, payloads, strict=True,
        ):
            if previous != payload:
                editor.setPlainText(payload)
        self._activity_payloads = payloads

    def _attempt_summary(self, item: OpenAIRequestActivity) -> str:
        if not item.cycle_id:
            return ""
        fr = self._language.locale == "fr_FR"
        origin = {
            "manual": "Manuel" if fr else "Manual",
            "automatic": "Automatique" if fr else "Automatic",
        }.get(item.origin, "—")
        delivery = {
            "not_sent": "Non envoyé" if fr else "Not sent",
            "sending": "Envoi en cours" if fr else "Sending",
            "received": "Réponse reçue" if fr else "Response received",
            "no_response": (
                "Envoi tenté sans réponse · coût inconnu" if fr
                else "Attempted without response · cost unknown"
            ),
        }.get(item.delivery, "—")
        elapsed = f"{item.duration_seconds:.2f} s" if item.duration_seconds is not None else "—"
        timeout = f"{item.timeout_seconds:.2f} s" if item.timeout_seconds is not None else "—"
        progress = [
            origin, delivery, f"{elapsed} / {timeout}", item.detail,
            f"Validation · {item.validation}" if item.validation else "",
        ]
        if item.scenario_count is not None:
            count_label = "Scénarios validés" if fr else "Validated scenarios"
            progress.append(f"{count_label} · {item.scenario_count}")
        if item.cycle_status:
            label = {"cancelled": "annulé", "expired": "expiré", "validated": "validé",
                     "failed": "échec"}.get(item.cycle_status, item.cycle_status)
            progress.append("Cycle " + (label if fr else item.cycle_status))
        if item.retained is not None and item.kind == "plans_structured":
            label = "Plans retenus localement" if fr else "Locally retained plans"
            progress.append(f"{label} · {item.retained}")
        progress.extend(item.rejections)
        ids = f"Cycle {item.cycle_id} · Client {item.request_id}"
        if item.provider_request_id:
            ids += f" · OpenAI {item.provider_request_id}"
        return " · ".join(filter(None, progress)) + "\n" + ids

    def _service_name(self, service_id: str) -> str:
        known = {
            "ig-rest",
            "ig-streaming",
            "openai",
            "paper-sqlite",
            "official-news",
        }
        if service_id not in known:
            return service_id
        return self._language.text(f"diagnostics.service.{service_id}")

    def _summary(self, summary: str) -> str:
        key = summary.strip().lower().replace(" ", "_")
        known = {
            "connected",
            "connecting",
            "disconnected",
            "live",
            "not_configured",
            "empty_session",
            "unsaved_changes",
            "snapshot_saved",
            "error",
            "metadata_available",
            "not_collected",
            "configured",
            "last_request_available",
            "last_request_stale",
            "ready",
            "running",
        }
        if key not in known:
            return summary
        return self._language.text(f"diagnostics.summary.{key}")


def _utc_text(value: datetime | None) -> str:
    if value is None:
        return "N/A"
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _local_stamp(value: datetime | None) -> str:
    if value is None:
        return "—"
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S UTC%z")


def _local_text(value: datetime) -> str:
    moment = QtCore.QDateTime.fromMSecsSinceEpoch(int(value.timestamp() * 1000), QtCore.Qt.UTC)
    return moment.toLocalTime().toString("dd/MM/yyyy HH:mm:ss")
