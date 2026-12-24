"""Check the DEMO decision in the integrated workspace, using the same offline replay."""
from __future__ import annotations

import os
from pathlib import Path

from PyQt5 import QtCore
from test_demo_decision_path import IEN, NOW, opinion, replay, shock
from test_scanner_exact_cfd import Clock

from trading_ig_assistant.app.qt_scanner_session_controller import ScannerSessionController
from trading_ig_assistant.domain.market_data import ChartPriceBasis
from trading_ig_assistant.domain.trading_preferences import TradingMode
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
from trading_ig_assistant.ui.pages.demo_review import card
from trading_ig_assistant.ui.pages.trading_workspace_presenter import workflow_status
from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
from trading_ig_assistant.ui.shell import trading_workspace_binding as binding
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager


def test_chart_demo_review_and_manual_ticket_before_and_after_shock(tmp_path, monkeypatch):
    # Replay the very same market data in the chart and the Scanner, with no external I/O.
    received = []
    ingest = ScannerSessionController.ingest_product_chart_update

    def track(session, update):
        received.append(update)
        ingest(session, update)

    monkeypatch.setattr(ScannerSessionController, "ingest_product_chart_update", track)
    run = replay(tmp_path, monkeypatch, epic=IEN, sign=-1, pattern="first", mode=TradingMode.MANUAL)
    assert len(received) == 31
    header = run.runtime.read_account_header()
    run.config.trading_preferences = run.config.trading_preferences.with_account(
        "demo", header.account_id, run.controller._scope.preferences,
    )
    monkeypatch.setattr(binding, "datetime", Clock)
    app = run.app
    old_palette, old_sheet = app.palette(), app.styleSheet()
    ThemeManager().apply(app)
    language = LanguageManager("fr_FR")
    desk = DailyWorkspace(language, run.config)
    desk.setObjectName("AppShell")
    desk.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    desk.resize(1100, 847)
    page = WatchlistPage(language, "DEMO", now_provider=lambda: NOW)
    desk.install_chart(page)
    desk.split.setSizes([625, 475])

    def display(snapshot):
        decision = card(run.review(), snapshot, NOW, lambda value: workflow_status(
            value, language=language, environment="demo",
        ))
        run.controller.snapshot = snapshot
        presenter._render()
        app.processEvents()
        detail = desk.scanner_info.toPlainText()
        assert desk.scanner_info.isVisible()
        assert decision.detail in detail
        assert decision.summary in desk.summary.text()
        model = desk.followed_table.model()
        assert model.index(0, 5).data() == decision.opinion
        assert model.index(0, 6).data() == decision.summary
        if decision.signal_id:
            assert page.signal_overlay_combo.currentData() == decision.signal_id
            assert model.index(0, 4).data().startswith("Vente · ")
        assert not run.broker.writes and not run.captured
        return detail

    def capture(name):
        if os.environ.get("TRADINGIG_CHART_PROOF") == "decision":
            path = Path("docs/codex/tasks/2026-12-18_reprise/graphique")
            path.mkdir(parents=True, exist_ok=True)
            assert desk.grab().save(str(path / f"{name}.png"))

    try:
        desk.set_session(header)
        desk.set_catalogue(run.runtime.read_catalogue())
        presenter = binding.TradingWorkspaceBinding(
            desk, run.controller, run.runtime, run.config, language, watch=None,
            save=lambda _: None,
        )
        presenter.set_followed((IEN,))
        presenter._render()
        page.set_scanner_status(generation_id=header.generation_id, rest_status="connected",
                                stream_status="live")
        page.set_scanner_snapshot(run.runtime.read_scanner())
        page.chart.resolution_combo.setCurrentIndex(page.chart.resolution_combo.findData(60))
        basis = page.chart.price_basis_combo
        basis.setCurrentIndex(basis.findData(ChartPriceBasis.BID))
        for candle in received:
            page.apply_chart_update(candle)
        page._flush_chart_update()
        desk.show()
        assert run.review().assessment.decision.state == "WAIT_CONFIRMATION"
        waiting = display(run.controller.snapshot)
        assert not desk.proposals.isEnabled()
        assert "Avis GPT · Absent" in waiting and "Aucun ordre préparé" in waiting
        assert "Signal technique · Vente M1 BID" in waiting
        run.controller.set_decision_advice((opinion(run, -1),))
        assert run.review().assessment.decision.state == "PREVIEW"
        preview = run.run()
        assert len(preview.opportunities) == 1 and preview.opportunities[0].ticket
        ready = display(preview)
        assert desk.proposals.isEnabled() and len(desk._opportunities) == 1
        for label in (
            "Signal technique · Vente M1 BID", "Avis GPT · Vente",
            "Décision TradingIG · À confirmer", "Ticket d’ordre · Vente ×",
            "Entrée indicative", "Stop", "Limite", "Perte au stop", "Gain net",
            "Commission aller-retour", "Risque réservé", "EUR", "Change",
        ):
            assert label in ready
        assert "Knock-out" not in ready
        assert "Entrée indicative 7999,00" in ready and "Stop 8007,90" in ready
        assert "Limite 7983,90" in ready
        assert "Perte au stop 4,34 EUR" in ready and "Gain net 7,24 EUR" in ready
        assert "Ratio 1,67" in ready and "Risque réservé 5,26 EUR" in ready
        capture("decision")
        run.controller.demo_guard.receive((shock(),), NOW)
        assert run.review().assessment.decision.state == "SUSPENDED"
        blocked = display(preview)  # previous ticket still exists in the stale worker result
        assert not desk.proposals.isEnabled() and not desk._opportunities
        assert "Décision TradingIG · Suspendu" in blocked
        assert "Avis GPT · À réviser" in blocked and "Trading halted on Nasdaq" in blocked
        assert "Réexamen à 10:05:00 UTC" in blocked
        assert "Ticket d’ordre · Aucun ordre préparé" in blocked
        assert "Entrée indicative" not in blocked and "Gain net" not in blocked
        capture("suspension")
        assert not run.broker.writes and not run.captured
    finally:
        desk.close()
        app.setStyleSheet(old_sheet)
        app.setPalette(old_palette)
