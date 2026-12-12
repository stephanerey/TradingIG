from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from time import monotonic

from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.projections.research_diagnostics import (
    DataQualityStatus,
    MarketSeriesHealthVM,
)
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import MarketCandleRepository, MarketCandleScope
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_sentiment_replay_service import (
    MAX_SENTIMENT_REPLAY_CANDLES,
)
from trading_ig_assistant.services.strategy_lab_dataset_service import StrategyLabDatasetService
from trading_ig_assistant.services.strategy_lab_runner import StrategyLabRunner
from trading_ig_assistant.ui.pages.history_page import HistoryPage
from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2


def _wait_for(predicate) -> None:
    deadline = monotonic() + 10
    while not predicate() and monotonic() < deadline:
        QtTest.QTest.qWait(20)
    assert predicate()


def test_gui_strategy_lab_runs_and_exports_synthetic_comparison(monkeypatch, tmp_path: Path):
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = MainWindowV2(strategy_lab_runner=StrategyLabRunner())
    try:
        window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        window.show()
        window.router.open_page("history")
        history = window.findChild(HistoryPage)
        assert history is not None and history.strategy_lab is not None
        lab = history.strategy_lab
        history.tabs.setCurrentIndex(history.tabs.count() - 1)
        assert lab.cash_point.text() == "1,00"
        window.set_locale("en_US")
        assert lab.cash_point.text() == "1.00"
        window.set_locale("fr_FR")
        assert lab.cash_point.text() == "1,00"
        lab.profile.setCurrentIndex(lab.profile.findData("comparison"))
        lab.walk_forward.setChecked(True)
        lab.run_button.click()
        _wait_for(lambda: lab.run_button.isEnabled() and lab.result_table.rowCount() == 27)
        assert "Données fictives" in lab.status.text()
        assert "Couverture constatée · 126 bougies" in lab.status.text()
        assert "3 fenêtre(s) de test" in lab.status.text()
        assert "Calendrier couvert" in lab.detail.text()
        lab.result_table.setCurrentCell(3, 0)
        assert "Test 2" in lab.detail.text()
        lab.result_table.setCurrentCell(0, 0)
        assert lab.export_button.isEnabled()
        export = tmp_path / "post-mortem.csv"
        monkeypatch.setattr(
            QtWidgets.QFileDialog, "getSaveFileName", lambda *_args: (str(export), "*.csv"),
        )
        lab.export_button.click()
        with export.open(encoding="utf-8-sig", newline="") as stream:
            first = next(csv.DictReader(stream, delimiter=";"))
        assert first["variant"] == "technical_only"
        assert first["synthetic"] == "1"

        lab.mode.setCurrentIndex(lab.mode.findData("capacity_fixture"))
        lab.run_button.click()
        _wait_for(lambda: lab.run_button.isEnabled() and lab.result_table.rowCount() == 3)
        assert [lab.result_table.item(row, 0).text() for row in range(3)] == ["1", "2", "3"]
        assert "Risque ouvert maximal" in lab.detail.text()
        assert not lab.export_button.isEnabled()

        lab.mode.setCurrentIndex(lab.mode.findData("archive"))
        lab.run_button.click()
        assert "Aucun compte d’origine" in lab.status.text()
    finally:
        window.close()
        application.processEvents()


def test_lab_prefills_exact_scoped_archive_with_a_bounded_window_without_running():
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = MainWindowV2(strategy_lab_runner=StrategyLabRunner())
    try:
        window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        window.show()
        window.router.open_page("history")
        history = window.findChild(HistoryPage)
        lab = history.strategy_lab
        account = "ig-account:archive"
        epic = dict(INITIAL_IG_REFERENCE_EPICS)[CanonicalUnderlyingId.FRANCE_40]
        scope = MarketCandleScope("demo", account, epic, ChartPriceBasis.ASK)
        first = datetime(2026, 12, 1, tzinfo=UTC)
        last = first + timedelta(days=7)
        assert not lab.prefill_archive(scope, first, last)
        lab.set_account_refs({"demo": account}, "demo")
        previous_start = lab.start_at.dateTime()
        lab.suggest_dates((MarketSeriesHealthVM(
            instrument_id=epic, source_epic=epic, timeframe="60s", candle_count=2_010,
            first_candle_at_utc=first, last_candle_at_utc=last, freshness_seconds=0,
            gap_count=0, status=DataQualityStatus.READY, reason_codes=(), scope=scope,
        ),))
        assert lab.start_at.dateTime() == previous_start  # ASK cannot fill a MID suggestion.

        assert lab.prefill_archive(scope, first, last)
        assert lab.mode.currentData() == "archive"
        assert lab.environment.currentData() == "demo"
        assert lab.market.currentData() == CanonicalUnderlyingId.FRANCE_40.value
        assert lab.price_basis.currentData() is ChartPriceBasis.ASK
        end = last + timedelta(minutes=1)
        start = end - timedelta(minutes=MAX_SENTIMENT_REPLAY_CANDLES)
        assert lab.start_at.dateTime().toMSecsSinceEpoch() == int(start.timestamp() * 1000)
        assert lab.end_at.dateTime().toMSecsSinceEpoch() == int(end.timestamp() * 1000)
        assert lab.result_table.rowCount() == 0
        assert lab.run_button.isEnabled()
        assert "Période préremplie" in lab.status.text()
    finally:
        window.close()
        application.processEvents()


def test_gui_strategy_lab_replays_separate_archives_and_opens_coverage(tmp_path):
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    first = datetime(2026, 11, 23, 8, tzinfo=UTC)
    minute = timedelta(minutes=1)
    last = first + 239 * minute
    epic = dict(INITIAL_IG_REFERENCE_EPICS)[CanonicalUnderlyingId.FRANCE_40]
    scope = MarketCandleScope("demo", "ig-account:archive", epic, ChartPriceBasis.MID)
    store = SQLiteStore(tmp_path / "strategy-lab-windows.sqlite")
    store.initialize()
    repository = MarketCandleRepository(store)
    for offset in (*range(80), *range(160, 240)):
        at = first + offset * minute
        price = Decimal(100 + offset)
        repository.append_closed(
            scope, Candle(at, price, price + 1, price - 1, price), ingested_at_utc=at + minute,
        )
    runner = StrategyLabRunner(StrategyLabDatasetService(
        repository, now_provider=lambda: last + 2 * minute,
    ))
    window = MainWindowV2(strategy_lab_runner=runner)
    try:
        window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        window.show()
        window.router.open_page("history")
        history = window.findChild(HistoryPage)
        lab = history.strategy_lab
        history.tabs.setCurrentIndex(history.tabs.count() - 1)
        lab.set_account_refs({"demo": scope.account_ref}, "demo")
        assert lab.prefill_archive(scope, first, last)
        lab.mode.setCurrentIndex(lab.mode.findData("archive_windows"))
        lab.run_button.click()
        _wait_for(lambda: lab.run_button.isEnabled() and lab.result_table.rowCount() == 6)
        assert lab.result_table.item(3, 2).text().startswith("Archive 2")
        lab.coverage_button.click()
        dialog = lab.findChild(QtWidgets.QDialog)
        assert dialog.windowTitle() == "Détails de l’analyse"
        detail = dialog.findChild(QtWidgets.QPlainTextEdit)
        assert "Interruption non qualifiée" in detail.toPlainText()
        assert "Fenêtre 2" in detail.toPlainText()
        dialog.close()
    finally:
        window.close()
        application.processEvents()
