"""Observed service health for GUI V2 without active probing."""

from __future__ import annotations

from datetime import datetime

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.health import HealthServiceVM
from trading_ig_assistant.app.projections.research_diagnostics import (
    MarketSeriesHealthVM,
    ResearchExperimentVM,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPEC_BY_KEY
from trading_ig_assistant.utils.money import format_money


class DiagnosticsPage(QtWidgets.QWidget):
    def __init__(self, language: LanguageManager) -> None:
        super().__init__()
        self._language = language
        self._health: tuple[HealthServiceVM, ...] = ()
        self._series_health: tuple[MarketSeriesHealthVM, ...] = ()
        self._research: tuple[ResearchExperimentVM, ...] = ()
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        self.title = QtWidgets.QLabel()
        font = self.title.font()
        font.setPointSize(16)
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)
        self.tabs = QtWidgets.QTabWidget()
        health_panel = QtWidgets.QWidget()
        health_layout = QtWidgets.QVBoxLayout(health_panel)
        self.health_table = QtWidgets.QTableWidget(0, 5)
        self.health_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.health_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.health_table.horizontalHeader().setStretchLastSection(True)
        health_layout.addWidget(self.health_table)
        self.tabs.addTab(health_panel, "")
        quality_panel = QtWidgets.QWidget()
        quality_layout = QtWidgets.QVBoxLayout(quality_panel)
        self.quality_summary = QtWidgets.QLabel()
        self.quality_summary.setWordWrap(True)
        quality_layout.addWidget(self.quality_summary)
        self.quality_table = QtWidgets.QTableWidget(0, 9)
        self.quality_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.quality_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.quality_table.horizontalHeader().setStretchLastSection(True)
        quality_layout.addWidget(self.quality_table)
        self.tabs.addTab(quality_panel, "")
        research_panel = QtWidgets.QWidget()
        research_layout = QtWidgets.QVBoxLayout(research_panel)
        self.research_summary = QtWidgets.QLabel()
        self.research_summary.setWordWrap(True)
        research_layout.addWidget(self.research_summary)
        self.research_table = QtWidgets.QTableWidget(0, 10)
        self.research_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.research_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.research_table.horizontalHeader().setStretchLastSection(True)
        research_layout.addWidget(self.research_table)
        self.tabs.addTab(research_panel, "")
        incident_panel = QtWidgets.QWidget()
        incident_layout = QtWidgets.QVBoxLayout(incident_panel)
        self.incident_message = QtWidgets.QLabel()
        self.incident_message.setAlignment(QtCore.Qt.AlignCenter)
        self.incident_message.setWordWrap(True)
        incident_layout.addWidget(self.incident_message)
        self.tabs.addTab(incident_panel, "")
        layout.addWidget(self.tabs, stretch=1)
        self.retranslate_ui()

    def set_health(self, snapshots: tuple[HealthServiceVM, ...]) -> None:
        self._health = snapshots
        self._refresh()

    def set_data_quality(self, snapshots: tuple[MarketSeriesHealthVM, ...]) -> None:
        self._series_health = snapshots
        self._refresh_data_quality()

    def set_research(self, snapshots: tuple[ResearchExperimentVM, ...]) -> None:
        self._research = snapshots
        self._refresh_research()

    def retranslate_ui(self) -> None:
        self.title.setText(self._language.text("nav.diagnostics"))
        spec = PAGE_SPEC_BY_KEY["diagnostics"]
        for index, key in enumerate(spec.tab_keys):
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
            (
                "Marché",
                "EPIC source",
                "UT",
                "Bougies",
                "Première",
                "Dernière",
                "Âge",
                "Gaps",
                "État / raisons",
            )
        )
        self.research_table.setHorizontalHeaderLabels(
            (
                "Expérience",
                "Stratégie",
                "Dataset",
                "Rejeu",
                "Partition",
                "Statut",
                "Trades",
                "Esp. R",
                "PF",
                "DD / incertitudes",
            )
        )
        self.incident_message.setText(self._language.text("diagnostics.no_active_probe"))
        self._refresh()
        self._refresh_data_quality()
        self._refresh_research()

    def _refresh(self) -> None:
        self.health_table.setRowCount(len(self._health))
        for row_index, snapshot in enumerate(self._health):
            values = (
                self._service_name(snapshot.service_id),
                self._language.text(f"diagnostics.status.{snapshot.status.value}"),
                self._summary(snapshot.summary),
                (
                    snapshot.observed_at_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
                    if snapshot.observed_at_utc is not None
                    else "N/A"
                ),
                ", ".join(snapshot.reason_codes) or "N/A",
            )
            for column, value in enumerate(values):
                self.health_table.setItem(row_index, column, QtWidgets.QTableWidgetItem(value))

    def _refresh_data_quality(self) -> None:
        degraded = sum(item.status.value != "ready" for item in self._series_health)
        self.quality_summary.setText(
            f"{len(self._series_health)} série(s) attestée(s) · {degraded} dégradée(s). "
            "Aucune fermeture de marché ni bougie manquante n'est inventée."
        )
        self.quality_table.setRowCount(len(self._series_health))
        for row, snapshot in enumerate(self._series_health):
            values = (
                snapshot.instrument_id,
                snapshot.source_epic,
                snapshot.timeframe,
                str(snapshot.candle_count),
                _utc_text(snapshot.first_candle_at_utc),
                _utc_text(snapshot.last_candle_at_utc),
                (
                    f"{snapshot.freshness_seconds}s"
                    if snapshot.freshness_seconds is not None
                    else "N/A"
                ),
                str(snapshot.gap_count),
                f"{snapshot.status.value.upper()} · {', '.join(snapshot.reason_codes) or 'N/A'}",
            )
            for column, value in enumerate(values):
                self.quality_table.setItem(row, column, QtWidgets.QTableWidgetItem(value))

    def _refresh_research(self) -> None:
        self.research_summary.setText(
            f"{len(self._research)} résultat(s) de recherche en lecture seule. "
            "Ces résultats ne peuvent ni modifier une stratégie active ni envoyer un ordre."
        )
        self.research_table.setRowCount(len(self._research))
        for row, snapshot in enumerate(self._research):
            values = (
                snapshot.experiment_id,
                snapshot.strategy_id,
                snapshot.dataset_version,
                snapshot.replay_mode,
                snapshot.partition_label,
                snapshot.candidate_status,
                str(snapshot.trade_count),
                format(snapshot.expectancy_r, "f"),
                (
                    format(snapshot.profit_factor, "f")
                    if snapshot.profit_factor is not None
                    else "N/A"
                ),
                f"{format_money(snapshot.max_drawdown)} · "
                f"{', '.join(snapshot.uncertainty_codes) or 'aucune'}",
            )
            for column, value in enumerate(values):
                self.research_table.setItem(row, column, QtWidgets.QTableWidgetItem(value))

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
    return value.strftime("%Y-%m-%d %H:%M UTC")
