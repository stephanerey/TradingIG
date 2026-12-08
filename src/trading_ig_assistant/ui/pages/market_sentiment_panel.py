"""Explain the watch assessment for the selected market and horizon."""

from __future__ import annotations

from datetime import datetime
from html import escape

from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerVM
from trading_ig_assistant.domain.market_sentiment import (
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager

_METRICS = ("technical", "sentiment", "impact", "confidence")
_COLUMNS = ("evidence", "source", "received", "weight", "reason")


class MarketSentimentPanel(QtWidgets.QWidget):
    watch_requested = QtCore.pyqtSignal()

    def __init__(self, language: LanguageManager) -> None:
        super().__init__()
        self._language = language
        self._watch: MarketWatchSnapshot | None = None
        self._scanner: ScannerVM | None = None
        self._rest_status: str | None = None
        self._stream_status: str | None = None
        self._evidence: tuple[SentimentEvidence, ...] = ()
        layout = QtWidgets.QVBoxLayout(self)

        controls = QtWidgets.QHBoxLayout()
        self.market_label = QtWidgets.QLabel()
        self.market_combo = QtWidgets.QComboBox()
        self.market_label.setBuddy(self.market_combo)
        for market in CanonicalUnderlyingId:
            self.market_combo.addItem("", market.value)
        self.horizon_label = QtWidgets.QLabel()
        self.horizon_combo = QtWidgets.QComboBox()
        self.horizon_label.setBuddy(self.horizon_combo)
        for horizon in SentimentHorizon:
            self.horizon_combo.addItem("", horizon.value)
        self.timestamp = _label("muted")
        self.example_button = QtWidgets.QPushButton()
        self.example_button.setCheckable(True)
        controls.addWidget(self.market_label)
        controls.addWidget(self.market_combo)
        controls.addSpacing(10)
        controls.addWidget(self.horizon_label)
        controls.addWidget(self.horizon_combo)
        controls.addStretch(1)
        controls.addWidget(self.timestamp)
        controls.addWidget(self.example_button)
        layout.addLayout(controls)

        self.example = QtWidgets.QFrame()
        self.example.setProperty("role", "accountMetric")
        example_layout = QtWidgets.QVBoxLayout(self.example)
        example_layout.setContentsMargins(10, 7, 10, 8)
        self.example_title = _label("metricTitle")
        self.example_body = _label()
        self.example_body.setWordWrap(True)
        example_layout.addWidget(self.example_title)
        example_layout.addWidget(self.example_body)
        self.example.hide()
        self.example_button.toggled.connect(self.example.setVisible)
        layout.addWidget(self.example)

        metrics = QtWidgets.QHBoxLayout()
        self._metrics = {key: _Metric() for key in _METRICS}
        for metric in self._metrics.values():
            metrics.addWidget(metric, 1)
        layout.addLayout(metrics)

        self.background_card = QtWidgets.QFrame()
        self.background_card.setProperty("role", "accountMetric")
        background_layout = QtWidgets.QHBoxLayout(self.background_card)
        background_layout.setContentsMargins(10, 7, 10, 8)
        background_text = QtWidgets.QVBoxLayout()
        background_text.setSpacing(3)
        self.background_title = _label("metricTitle")
        self.background_detail = _label("secondary")
        self.background_detail.setWordWrap(True)
        background_text.addWidget(self.background_title)
        background_text.addWidget(self.background_detail)
        background_layout.addLayout(background_text, 1)
        self.background_action = QtWidgets.QPushButton()
        self._background_url: QtCore.QUrl | None = None
        self.background_action.clicked.connect(self._open_background)
        background_layout.addWidget(self.background_action)
        layout.addWidget(self.background_card)

        event_card = QtWidgets.QFrame()
        event_card.setProperty("role", "accountMetric")
        event_layout = QtWidgets.QVBoxLayout(event_card)
        event_layout.setContentsMargins(10, 7, 10, 8)
        event_layout.setSpacing(3)
        self.risk = _label("metricTitle")
        self.timing = _label()
        self.timing.setWordWrap(True)
        self.next_event = _label("secondary")
        self.next_event.setWordWrap(True)
        event_layout.addWidget(self.risk)
        event_layout.addWidget(self.timing)
        self.open_event_source = QtWidgets.QPushButton()
        self._event_url: QtCore.QUrl | None = None
        self.open_event_source.clicked.connect(self._open_event_source)
        event_row = QtWidgets.QHBoxLayout()
        event_row.addWidget(self.next_event, 1)
        event_row.addWidget(self.open_event_source)
        event_layout.addLayout(event_row)
        self.calendar_coverage = _label("muted")
        self.calendar_coverage.setWordWrap(True)
        event_layout.addWidget(self.calendar_coverage)
        layout.addWidget(event_card)

        heading = QtWidgets.QHBoxLayout()
        self.evidence_label = QtWidgets.QLabel()
        self.open_source = QtWidgets.QPushButton()
        self.open_source.clicked.connect(self._open_selected_source)
        heading.addWidget(self.evidence_label)
        heading.addStretch(1)
        heading.addWidget(self.open_source)
        layout.addLayout(heading)

        self.evidence_table = QtWidgets.QTableWidget(0, len(_COLUMNS))
        self.evidence_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.evidence_table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.evidence_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.evidence_table.setAlternatingRowColors(True)
        self.evidence_table.setWordWrap(False)
        self.evidence_table.verticalHeader().hide()
        header = self.evidence_table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Interactive)
        header.resizeSection(1, 135)
        header.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        self.evidence_table.itemSelectionChanged.connect(self._render_selection)
        self.evidence_table.cellDoubleClicked.connect(self._open_selected_source)
        layout.addWidget(self.evidence_table, 1)

        self.detail = _label("secondary")
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.advisory = _label("muted")
        self.advisory.setWordWrap(True)
        layout.addWidget(self.advisory)
        self.empty_space = QtWidgets.QWidget()
        layout.addWidget(self.empty_space, 1)

        self.market_combo.currentIndexChanged.connect(self._render)
        self.horizon_combo.currentIndexChanged.connect(self._render)
        self.retranslate_ui()

    @QtCore.pyqtSlot(object)
    def set_watch_snapshot(self, snapshot: MarketWatchSnapshot) -> None:
        self._watch = snapshot
        self._render()

    def set_scanner_snapshot(self, snapshot: ScannerVM) -> None:
        self._scanner = snapshot
        self._render_technical(self.market_combo.currentData())

    def set_market_data_status(self, *, rest_status: str, stream_status: str) -> None:
        if (rest_status, stream_status) != (self._rest_status, self._stream_status):
            self._rest_status = rest_status
            self._stream_status = stream_status
            self._render_technical(self.market_combo.currentData())

    def retranslate_ui(self) -> None:
        text = self._language.text
        self.market_label.setText(text("sentiment.market"))
        self.horizon_label.setText(text("sentiment.horizon"))
        self.market_combo.setAccessibleName(text("sentiment.market"))
        self.horizon_combo.setAccessibleName(text("sentiment.horizon"))
        for index in range(self.market_combo.count()):
            value = self.market_combo.itemData(index).lower()
            self.market_combo.setItemText(index, text(f"watch.market.{value}"))
        for index in range(self.horizon_combo.count()):
            value = self.horizon_combo.itemData(index)
            self.horizon_combo.setItemText(index, text(f"sentiment.horizon.{value}"))
        for key, metric in self._metrics.items():
            metric.title.setText(text(f"sentiment.metric.{key}"))
            metric.setToolTip(text(f"sentiment.tooltip.{key}"))
        self.evidence_label.setText(text("sentiment.evidence"))
        self.evidence_table.setAccessibleName(text("sentiment.evidence"))
        self.evidence_table.setHorizontalHeaderLabels(
            [text(f"sentiment.column.{key}") for key in _COLUMNS]
        )
        self.open_source.setText(text("watch.open_link"))
        self.open_event_source.setText(text("sentiment.open_event_source"))
        self.example_button.setText(text("sentiment.example.button"))
        self.example_title.setText(text("sentiment.example.title"))
        self.example_body.setText(text("sentiment.example.body"))
        self.advisory.setText(text("sentiment.advisory"))
        self._render()

    def _render(self) -> None:
        market = self.market_combo.currentData()
        horizon = self.horizon_combo.currentData()
        sentiments = self._watch.sentiments if self._watch is not None else ()
        assessment = next(
            (item for item in sentiments if item.market == market and item.horizon == horizon),
            None,
        )
        self._render_technical(market)
        self._render_assessment(assessment)
        self._render_background(market, assessment.background if assessment is not None else None)
        self._render_evidence(assessment.evidence if assessment is not None else ())

    def _render_technical(self, market: str) -> None:
        text = self._language.text
        snapshot = self._scanner
        row = (
            next((row for row in snapshot.rows if row.underlying_id == market), None)
            if snapshot
            else None
        )
        metric = self._metrics["technical"]
        if (
            row is None
            or row.technical_score is None
            or self._rest_status in {"disconnected", "connecting"}
        ):
            metric.set_value(text("sentiment.level.unknown"), self._technical_detail(row))
            return
        separator = QtCore.QLocale(self._language.locale).decimalPoint()
        score = format(row.technical_score, "f").replace(".", separator)
        value = text("sentiment.on_100").format(score=score)
        metric.set_value(value, self._technical_detail(row))

    def _technical_detail(self, row: ScannerMarketRowVM | None) -> str:
        text = self._language.text
        if self._rest_status == "disconnected":
            return text("sentiment.technical.disconnected")
        if self._rest_status == "connecting":
            return text("sentiment.technical.connecting")
        if self._rest_status == "connected" and self._stream_status != "live":
            return text("sentiment.technical.no_stream")
        if row is None:
            return text("sentiment.technical.unavailable")
        if self._scanner is not None and self._scanner.paused:
            return text("sentiment.technical.paused")
        if row.technical_score is None:
            if row.observed_candles < row.required_candles:
                return text("sentiment.technical.warming").format(
                    observed=row.observed_candles, required=row.required_candles
                )
            return text("sentiment.technical.unavailable")
        direction = text(f"sentiment.bias.{row.signal_direction}")
        if row.quote_provenance.availability in (
            Availability.STALE,
            Availability.DATA_GAP,
            Availability.UNAVAILABLE,
        ) or (self._scanner and self._scanner.availability is not Availability.READY):
            return text("sentiment.technical.stale").format(direction=direction)
        return f"{direction} · {_stamp(row.evaluated_at_utc)}"

    def _render_assessment(self, assessment: MarketSentiment | None) -> None:
        text = self._language.text
        self.timestamp.setText(
            text("sentiment.as_of").format(stamp=_stamp(assessment.as_of_utc))
            if assessment is not None
            else ""
        )
        score = assessment.score if assessment is not None else None
        bias = assessment.bias.value if assessment is not None else "unknown"
        sentiment_value = (
            text("sentiment.on_100").format(score=_signed(score))
            if score is not None
            else text("sentiment.level.unknown")
        )
        sentiment_detail = (
            text(f"sentiment.bias.{bias}") if score is not None else text("sentiment.no_direction")
        )
        self._metrics["sentiment"].set_value(sentiment_value, sentiment_detail)
        impact = assessment.impact if assessment is not None else "unknown"
        self._metrics["impact"].set_value(text(f"sentiment.level.{impact}"))
        confidence = assessment.confidence if assessment is not None else "unknown"
        disagreement = (
            text("sentiment.discordant")
            if assessment is not None and assessment.contradictory
            else ""
        )
        self._metrics["confidence"].set_value(
            text(f"sentiment.confidence.{confidence}"), disagreement
        )

        risk = assessment.event_risk.value if assessment is not None else "unknown"
        self.risk.setText(text("sentiment.risk").format(level=text(f"sentiment.level.{risk}")))
        timing = assessment.timing if assessment is not None else "unknown"
        until = assessment.hold_until_utc if assessment is not None else None
        self.timing.setText(text(f"sentiment.timing.{timing}").format(until=_stamp(until)))
        event = assessment.next_event if assessment is not None else None
        if event is not None:
            date_label = (
                event.scheduled_date.isoformat()
                if event.scheduled_date is not None
                else _stamp(event.scheduled_at_utc)
            )
            self.next_event.setText(
                text("sentiment.next_event").format(
                    title=event.title, date=date_label, source=event.source
                )
            )
        else:
            self.next_event.clear()
        self.next_event.setVisible(event is not None)
        self._event_url = _https_url(event.source_url if event is not None else None)
        self.open_event_source.setVisible(self._event_url is not None)
        self.calendar_coverage.setText(text("sentiment.calendar_partial"))
        self.calendar_coverage.setVisible(
            assessment is not None and not assessment.calendar_covered and timing != "unknown"
        )
        self.advisory.setToolTip(
            text("sentiment.policy").format(version=assessment.policy_version)
            if assessment is not None
            else ""
        )

    def _render_background(self, market: str, proof: SentimentEvidence | None) -> None:
        self.background_card.setVisible(market == CanonicalUnderlyingId.FRANCE_40)
        text = self._language.text
        title = text("sentiment.background.title")
        item = proof.item if proof is not None else None
        release = item.gdp_release if item is not None else None
        if proof is None or proof.contribution is None or item is None or release is None:
            self._background_url = None
            self.background_title.setText(f"{title} · {text('sentiment.level.unknown')}")
            detail = text("sentiment.background.unknown")
        else:
            score = text("sentiment.on_100").format(score=_signed(proof.contribution))
            self.background_title.setText(f"{title} · {score}")
            separator = QtCore.QLocale(self._language.locale).decimalPoint()
            change = format(release.change_pct, "+f").replace(".", separator)
            detail = text("sentiment.background.release").format(
                quarter=release.quarter,
                year=release.year,
                change=change,
                source=item.source,
            )
            if item.updated_at_utc is not None:
                detail += " · " + text("sentiment.background.updated").format(
                    stamp=_stamp(item.updated_at_utc)
                )
            self._background_url = _https_url(item.source_url)
        self.background_detail.setText(detail)
        self.background_action.setText(
            text("sentiment.background.open_source" if self._background_url else "watch.tab")
        )
        self.background_card.setToolTip(text("sentiment.background.tooltip"))

    def _render_evidence(self, evidence: tuple[SentimentEvidence, ...]) -> None:
        text = self._language.text
        selected = self._selected_evidence()
        selected_key = (selected.item.item_id, selected.reason_code) if selected else None
        self._evidence = evidence
        target_row = 0
        with QtCore.QSignalBlocker(self.evidence_table):
            self.evidence_table.clearSelection()
            self.evidence_table.setRowCount(len(evidence))
            for row, proof in enumerate(evidence):
                item = proof.item
                points = _signed(proof.contribution) if proof.contribution is not None else "—"
                reason = self._reason(proof.reason_code)
                values = (item.title, item.source, _stamp(item.observed_at_utc), points, reason)
                for col, value in enumerate(values):
                    cell = QtWidgets.QTableWidgetItem(value)
                    cell.setToolTip(f"<qt>{escape(value)}</qt>")
                    if col == 3:
                        cell.setTextAlignment(QtCore.Qt.AlignCenter)
                    self.evidence_table.setItem(row, col, cell)
                if (item.item_id, proof.reason_code) == selected_key:
                    target_row = row
            if evidence:
                self.evidence_table.selectRow(target_row)
        points = [proof.contribution for proof in evidence if proof.contribution is not None]
        evidence_summary = (
            text("sentiment.point_summary").format(total=_signed(sum(points))) if points else ""
        )
        self.evidence_label.setText(
            text("sentiment.evidence") + (f" · {evidence_summary}" if evidence_summary else "")
        )
        self.evidence_table.setVisible(bool(evidence))
        self.open_source.setVisible(bool(evidence))
        self.empty_space.setVisible(not evidence)
        self._render_selection()

    def _reason(self, code: str) -> str:
        return self._language.text(f"sentiment.reason.{code.lower()}")

    def _selected_evidence(self) -> SentimentEvidence | None:
        rows = self.evidence_table.selectionModel().selectedRows()
        return next(
            (self._evidence[row.row()] for row in rows if row.row() < len(self._evidence)), None
        )

    def _selected_url(self) -> QtCore.QUrl | None:
        proof = self._selected_evidence()
        return _https_url(proof.item.source_url if proof is not None else None)

    def _render_selection(self) -> None:
        text = self._language.text
        proof = self._selected_evidence()
        if proof is None:
            self.detail.setText(text("sentiment.no_evidence") if not self._evidence else "")
        else:
            item = proof.item
            attribution = text(f"watch.verification.{item.verification}")
            reason = self._reason(proof.reason_code)
            description = f"{attribution} · {reason}"
            if proof.valid_until_utc is not None:
                description += " · " + text("sentiment.valid_until").format(
                    stamp=_stamp(proof.valid_until_utc)
                )
            self.detail.setText(description)
        self.open_source.setEnabled(self._selected_url() is not None)

    def _open_background(self) -> None:
        if self._background_url is None:
            self.watch_requested.emit()
        else:
            QtGui.QDesktopServices.openUrl(self._background_url)

    def _open_event_source(self) -> None:
        if self._event_url is not None:
            QtGui.QDesktopServices.openUrl(self._event_url)

    def _open_selected_source(self, *_args: object) -> None:
        url = self._selected_url()
        if url is not None:
            QtGui.QDesktopServices.openUrl(url)


class _Metric(QtWidgets.QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "accountMetric")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 7)
        layout.setSpacing(3)
        self.title = _label("metricTitle")
        self.value = _label("metricValue")
        self.detail = _label("muted")
        self.detail.setWordWrap(True)
        layout.addWidget(self.title)
        layout.addWidget(self.value)
        layout.addWidget(self.detail)

    def set_value(self, value: str, detail: str = "") -> None:
        self.value.setText(value)
        self.detail.setText(detail)


def _label(role: str | None = None) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel()
    label.setTextFormat(QtCore.Qt.PlainText)
    if role is not None:
        label.setProperty("role", role)
    return label


def _https_url(value: str | None) -> QtCore.QUrl | None:
    if value is not None:
        url = QtCore.QUrl(value, QtCore.QUrl.StrictMode)
        if url.isValid() and url.scheme() == "https" and url.host() and not url.userInfo():
            return url
    return None


def _stamp(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M UTC") if value is not None else "—"


def _signed(value: int) -> str:
    return str(value) if value <= 0 else f"+{value}"
