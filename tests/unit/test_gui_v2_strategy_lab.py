from __future__ import annotations

import csv
from pathlib import Path
from time import monotonic

from PyQt5 import QtCore, QtTest, QtWidgets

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
        lab.profile.setCurrentIndex(lab.profile.findData("comparison"))
        lab.run_button.click()
        _wait_for(lambda: lab.run_button.isEnabled() and lab.result_table.rowCount() == 9)
        assert "Données fictives" in lab.status.text()
        assert "Calendrier couvert" in lab.detail.text()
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
