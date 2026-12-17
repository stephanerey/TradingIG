"""Explain the watch assessment for the selected market and horizon."""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from typing import TYPE_CHECKING

from PyQt5 import QtCore, QtGui, QtWidgets

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerVM
from trading_ig_assistant.app.projections.trading_market_brief import (
    ArchivedTechnicalNote,
    qualified_news_score,
)
from trading_ig_assistant.domain.market_sentiment import (
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager

if TYPE_CHECKING:
    from trading_ig_assistant.domain.market_sentiment import MarketNewsAnalysisState
    from trading_ig_assistant.services.market_news_analysis import (
        MarketNewsAnalysisRequest,
        MarketNewsAssessment,
        MarketNewsEvidence,
    )


_METRICS = ("technical", "sentiment", "impact", "confidence")
_COLUMNS = ("evidence", "source", "received", "weight", "reason")


class MarketSentimentPanel(QtWidgets.QWidget):
    watch_requested = QtCore.pyqtSignal()
    news_analysis_requested = QtCore.pyqtSignal(str, str, str)
    news_analysis_confirmed = QtCore.pyqtSignal(object)
    news_analysis_discarded = QtCore.pyqtSignal(object)

    def __init__(self, language: LanguageManager) -> None:
        super().__init__()
        self._language = language
        self._watch: MarketWatchSnapshot | None = None
        self._scanner: ScannerVM | None = None
        self._archived_technical: tuple[ArchivedTechnicalNote, ...] = ()
        self._rest_status: str | None = None
        self._stream_status: str | None = None
        self._evidence: tuple[SentimentEvidence | MarketNewsEvidence, ...] = ()
        self._news_states: dict[tuple[str, str], MarketNewsAnalysisState] = {}
        self._news_preview: QtWidgets.QDialog | None = None
        self._active_news: MarketNewsAssessment | None = None
        self._background_only = False
        self._automatic_news_busy = False
        self._evidence_from_news = False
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

        self.news_analysis_bar = QtWidgets.QWidget()
        news_layout = QtWidgets.QHBoxLayout(self.news_analysis_bar)
        news_layout.setContentsMargins(0, 0, 0, 0)
        self.news_analysis_status = _label("secondary")
        self.news_analysis_status.setWordWrap(True)
        self.news_analysis_button = QtWidgets.QPushButton()
        self.news_analysis_button.clicked.connect(self._request_news_analysis)
        news_layout.addWidget(self.news_analysis_status, 1)
        news_layout.addWidget(self.news_analysis_button)
        self.news_analysis_bar.hide()
        layout.addWidget(self.news_analysis_bar)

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

    def enable_news_analysis(self) -> None:
        self.news_analysis_bar.show()
        self._render()

    @QtCore.pyqtSlot(bool)
    def set_automatic_news_busy(self, busy: bool) -> None:
        self._automatic_news_busy = busy
        self._render()

    def set_background_only(self) -> None:
        self._background_only = True
        self.news_analysis_button.hide()
        self._render()

    @QtCore.pyqtSlot(object)
    def set_news_analysis_state(self, state: MarketNewsAnalysisState) -> None:
        self._news_states[state.market, state.horizon] = state
        self._render()

    @QtCore.pyqtSlot(object)
    def set_news_analysis_preview(self, request: MarketNewsAnalysisRequest) -> None:
        if (
            self._background_only or (request.market, request.horizon) != self._selection()
            or not self.isVisible()
        ):
            self.news_analysis_discarded.emit(request)
            return
        if self._news_preview is not None:
            self._news_preview.reject()
        dialog = _NewsAnalysisPreview(self._language, request, self)
        self._news_preview = dialog
        dialog.finished.connect(lambda code: self._finish_news_preview(dialog, request, code))
        dialog.open()
        self._render()

    @QtCore.pyqtSlot()
    def _request_news_analysis(self) -> None:
        market, horizon = self._selection()
        self.news_analysis_requested.emit(market, horizon, self._language.locale)

    def _finish_news_preview(
        self, dialog: QtWidgets.QDialog, request: MarketNewsAnalysisRequest, code: int
    ) -> None:
        if self._news_preview is dialog:
            self._news_preview = None
        if (
            code == QtWidgets.QDialog.Accepted
            and (request.market, request.horizon) == self._selection()
        ):
            self.news_analysis_confirmed.emit(request)
        else:
            self.news_analysis_discarded.emit(request)
        self._render()
        dialog.deleteLater()

    def _selection(self) -> tuple[str, str]:
        return self.market_combo.currentData(), self.horizon_combo.currentData()

    def set_scanner_snapshot(self, snapshot: ScannerVM) -> None:
        self._scanner = snapshot
        self._render_technical(self.market_combo.currentData())

    def set_archived_technical(self, notes: tuple[ArchivedTechnicalNote, ...]) -> None:
        self._archived_technical = notes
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
        self.news_analysis_button.setText(text("sentiment.news.action"))
        self.news_analysis_button.setToolTip(
            text("sentiment.news.action_hint") + " " + text("sentiment.news.preview.notice")
        )
        self.example_button.setText(text("sentiment.example.button"))
        self.example_title.setText(text("sentiment.example.title"))
        self.example_body.setText(text("sentiment.example.body"))
        self.advisory.setText(text("sentiment.advisory"))
        self._render()

    def _render(self) -> None:
        market, horizon = self._selection()
        sentiments = self._watch.sentiments if self._watch is not None else ()
        assessment = next(
            (item for item in sentiments if item.market == market and item.horizon == horizon),
            None,
        )
        self._active_news = self._render_news_status(market, horizon, assessment)
        self._render_technical(market)
        self._render_assessment(assessment, news_hint=self._longer_horizon_hint(market, horizon))
        self._render_background(market, assessment.background if assessment is not None else None)
        if self._active_news is not None and self._active_news.evidence:
            self._render_evidence(self._active_news.evidence, from_news=True)
        else:
            self._render_evidence(assessment.evidence if assessment is not None else ())

    def _render_news_status(
        self, market: str, horizon: str, local: MarketSentiment | None
    ) -> MarketNewsAssessment | None:
        text = self._language.text
        state = self._news_states.get((market, horizon))
        self.news_analysis_button.setEnabled(
            self._news_preview is None and not self._automatic_news_busy
            and not any(state.status == "busy" for state in self._news_states.values())
        )
        status = state.status if state is not None else "idle"
        news = state.assessment if status == "ready" and state is not None else None
        if news is not None:
            now = local.as_of_utc if local is not None else datetime.now(UTC)
            if (news.market, news.horizon) != (market, horizon):
                status, news = "failed", None
            elif news.expires_at_utc <= now:
                status, news = "expired", None
        details = text(f"sentiment.news.status.{status}")
        if news is not None:
            if news.score is None:
                key = "conflicting" if news.contradictory else "inconclusive"
                details = text(f"sentiment.news.status.{key}")
            details = details.format(
                count=sum(proof.fact_excerpt is not None for proof in news.evidence),
                model=news.model,
                until=_stamp(news.expires_at_utc),
            )
            if local is not None and local.score is not None:
                details += " · " + text("sentiment.news.local_score").format(
                    score=_signed(local.score)
                )
        if self._background_only:
            self.news_analysis_bar.setVisible(news is not None)
        if self._automatic_news_busy:
            details = (
                "Veille automatique en cours…"
                if self._language.locale.startswith("fr") else "Automatic review in progress…"
            )
        self.news_analysis_status.setText(details)
        return news

    def _render_technical(self, market: str) -> None:
        text = self._language.text
        snapshot = self._scanner
        row = (
            next((row for row in snapshot.rows if row.underlying_id == market), None)
            if snapshot
            else None
        )
        metric = self._metrics["technical"]
        separator = QtCore.QLocale(self._language.locale).decimalPoint()
        if (
            row is None
            or row.technical_score is None
            or self._rest_status in {"disconnected", "connecting"}
        ):
            now = datetime.now(UTC)
            archived = max(
                (note for note in self._archived_technical
                 if note.market == market and note.available_for_display(now)),
                key=lambda note: note.evaluated_at_utc,
                default=None,
            )
            reason = self._technical_detail(row)
            if archived is None:
                metric.set_value(text("sentiment.level.unknown"), reason)
                return
            score = format(archived.score, "f").replace(".", separator)
            label = text(
                "sentiment.technical.reconstructed" if archived.origin == "reconstructed"
                else "sentiment.technical.archived"
            ).format(
                stamp=_stamp(archived.evaluated_at_utc),
            )
            metric.set_value(
                text("sentiment.on_100").format(score=score), f"{label}\n{reason}",
            )
            return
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

    def _longer_horizon_hint(self, market: str, horizon: str) -> str:
        if horizon != SentimentHorizon.INTRADAY or self._watch is None or self._watch.error:
            return ""
        now = datetime.now(UTC)
        longer = next(
            (scope for scope in (SentimentHorizon.DAY, SentimentHorizon.WEEK)
             if any(item.market == market and item.horizon == scope
                    and qualified_news_score(item, now) is not None
                    for item in self._watch.sentiments)),
            None,
        )
        if longer is None:
            return ""
        text = self._language.text
        return text("sentiment.longer_horizon").format(
            horizon=text(f"sentiment.horizon.{longer.value}")
        )

    def _render_assessment(self, assessment: MarketSentiment | None, *, news_hint: str) -> None:
        text = self._language.text
        selected_news = self._active_news
        from_news = selected_news is not None
        evaluated_at = (
            selected_news.evaluated_at_utc
            if selected_news is not None
            else assessment.as_of_utc
            if assessment is not None
            else None
        )
        self.timestamp.setText(
            text("sentiment.as_of").format(stamp=_stamp(evaluated_at)) if evaluated_at else ""
        )
        directional = selected_news if from_news else assessment
        self._metrics["sentiment"].title.setText(
            text("sentiment.news.metric" if from_news else "sentiment.metric.sentiment")
        )
        score = directional.score if directional is not None else None
        bias = directional.bias.value if directional is not None else "unknown"
        sentiment_value = (
            text("sentiment.on_100").format(score=_signed(score))
            if score is not None
            else text("sentiment.level.unknown")
        )
        sentiment_detail = (
            text(f"sentiment.bias.{bias}") if score is not None else text("sentiment.no_direction")
        )
        if score is None and news_hint:
            sentiment_detail += f"\n{news_hint}"
        self._metrics["sentiment"].set_value(sentiment_value, sentiment_detail)
        impact = directional.impact if directional is not None else "unknown"
        self._metrics["impact"].set_value(text(f"sentiment.level.{impact}"))
        confidence = directional.confidence if directional is not None else "unknown"
        disagreement = (
            text("sentiment.discordant")
            if directional is not None and directional.contradictory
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

    def _render_evidence(
        self,
        evidence: tuple[SentimentEvidence | MarketNewsEvidence, ...],
        *,
        from_news: bool = False,
    ) -> None:
        text = self._language.text
        selected = self._selected_evidence()
        selected_key = (selected.item.item_id, selected.reason_code) if selected else None
        self._evidence = evidence
        self._evidence_from_news = from_news
        target_row = 0
        with QtCore.QSignalBlocker(self.evidence_table):
            self.evidence_table.clearSelection()
            self.evidence_table.setRowCount(len(evidence))
            for row, proof in enumerate(evidence):
                item = proof.item
                points = _signed(proof.contribution) if proof.contribution is not None else "—"
                reason = self._evidence_reason(proof)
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
            text("sentiment.point_summary").format(total=_signed(sum(points)))
            if points and not from_news
            else ""
        )
        self.evidence_label.setText(
            text("sentiment.news.evidence" if from_news else "sentiment.evidence")
            + (f" · {evidence_summary}" if evidence_summary else "")
        )
        self.evidence_table.setVisible(bool(evidence))
        self.open_source.setVisible(bool(evidence))
        self.empty_space.setVisible(not evidence)
        self._render_selection()

    def _evidence_reason(self, proof: SentimentEvidence | MarketNewsEvidence) -> str:
        group = "sentiment.news.reason" if self._evidence_from_news else "sentiment.reason"
        return self._language.text(f"{group}.{proof.reason_code.lower()}")

    def _selected_evidence(self) -> SentimentEvidence | MarketNewsEvidence | None:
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
        self.detail.setToolTip("")
        if proof is None:
            self.detail.setText(text("sentiment.no_evidence") if not self._evidence else "")
        else:
            item = proof.item
            attribution = text(f"watch.verification.{item.verification}")
            description = f"{attribution} · {self._evidence_reason(proof)}"
            if item.published_value is not None:
                figure = item.published_value
                decimal_separator = QtCore.QLocale(self._language.locale).decimalPoint()
                value = format(figure.change_pct, "+f").replace(".", decimal_separator)
                description += " · " + text(f"sentiment.value.{figure.metric}").format(value=value)
                if item.consensus is not None:
                    survey = item.consensus
                    estimate = format(survey.value.change_pct, "+f").replace(".", decimal_separator)
                    surprise = format(figure.change_pct - survey.value.change_pct, "+f").replace(
                        ".", decimal_separator
                    )
                    description += " · " + text("sentiment.consensus.survey_gap").format(
                        estimate=estimate, gap=surprise,
                    )
                    self.detail.setToolTip(text("sentiment.consensus.survey_evidence").format(
                        day=survey.published_date.isoformat(),
                        received=_stamp(survey.received_at_utc),
                        source=survey.source_url,
                    ))
            if self._evidence_from_news:
                if proof.fact_excerpt:
                    description += " · " + text("sentiment.news.fact").format(
                        fact=proof.fact_excerpt
                    )
            elif proof.valid_until_utc is not None:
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


class _NewsAnalysisPreview(QtWidgets.QDialog):
    def __init__(
        self,
        language: LanguageManager,
        request: MarketNewsAnalysisRequest,
        parent: QtWidgets.QWidget,
    ) -> None:
        super().__init__(parent)
        text = language.text
        self.setWindowTitle(text("sentiment.news.preview.title"))
        self.resize(640, 430)
        layout = QtWidgets.QVBoxLayout(self)

        context = _label("secondary")
        context.setWordWrap(True)
        context.setText(
            text("sentiment.news.preview.context").format(
                market=text(f"watch.market.{request.market.value.lower()}"),
                horizon=text(f"sentiment.horizon.{request.horizon.value}"),
                model=request.model,
                estimate=request.estimated_input_tokens,
                maximum=request.max_output_tokens,
                stamp=_stamp(request.as_of_utc),
            )
        )
        layout.addWidget(context)
        self.facts = QtWidgets.QPlainTextEdit()
        self.facts.setReadOnly(True)
        self.facts.setAccessibleName(text("sentiment.news.preview.facts"))
        self.facts.setPlainText(
            "\n\n".join(
                text("sentiment.news.preview.headline").format(
                    number=number,
                    title=item.title,
                    source=item.source,
                    published=_stamp(item.published_at_utc),
                    received=_stamp(item.observed_at_utc),
                )
                for number, item in enumerate(request.items, start=1)
            )
        )
        layout.addWidget(self.facts, 1)
        notice = _label("secondary")
        notice.setWordWrap(True)
        notice.setText(text("sentiment.news.preview.notice"))
        layout.addWidget(notice)
        buttons = QtWidgets.QDialogButtonBox()
        self.confirm_button = buttons.addButton(
            text("sentiment.news.preview.send"), QtWidgets.QDialogButtonBox.AcceptRole
        )
        self.cancel_button = buttons.addButton(
            text("sentiment.news.preview.cancel"), QtWidgets.QDialogButtonBox.RejectRole
        )
        self.confirm_button.setAutoDefault(False)
        self.cancel_button.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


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
