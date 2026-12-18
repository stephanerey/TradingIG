"""GUI-only, scoped views of the existing watch feed and confirmed plan revisions."""

from dataclasses import replace
from datetime import timedelta
from os import getenv
from pathlib import Path

from PyQt5 import QtCore, QtWidgets
from test_gui_v2_market_watch import NOW, FakeWatchController

from scripts.replay_market_plans import france_40_replay_case
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.market_plans import MarketPlanDecision
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.macro_page import MacroPage
from trading_ig_assistant.ui.pages.market_plans_panel import MarketPlanRow, MarketPlansPanel
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager


def test_daily_feed_has_two_views_on_one_subscription_and_preserves_a_market_filter():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager()
    controller = FakeWatchController()
    gold = CanonicalUnderlyingId.SPOT_GOLD
    news, fomc, *other = controller.snapshot.events
    fomc = replace(
        fomc, title="FOMC Meeting", markets=(gold,), scheduled_at_utc=NOW + timedelta(minutes=5),
        tags=("fomc", "us"), source_url="https://www.federalreserve.gov/newsevents/calendar.htm",
    )
    risk = score_market_sentiment(gold, (fomc,), as_of_utc=NOW, calendar_covered=True)
    assert risk.next_event == fomc and risk.timing == "hold"
    initial = replace(
        controller.snapshot, events=(news, fomc, *other), sentiments=(risk,), running=True,
    )
    publications = []
    controller.snapshot_changed.connect(publications.append)
    page = MacroPage(language)
    page.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    if getenv("TRADINGIG_PROOF_DIR"):
        ThemeManager().apply(app)
    try:
        page.attach_market_watch(controller, initial_snapshot=initial)
        page.set_background_only()
        page.set_selected_market(gold.value)
        page.resize(1020, 700)
        page.show()
        app.processEvents()
        assert not publications and not controller.calls
        assert page.tabs.count() == 2 and page.tabs.tabText(1) == "Calendrier économique"
        panel = page.market_watch_panel
        assert panel.events_table.rowCount() == 3
        assert panel.events_table.item(0, 0).text() == news.title
        assert "UTC" in panel.events_table.item(0, 3).toolTip()
        assert panel.source_details is page.source_details and not page.source_details.isVisible()
        panel.market_filter.setCurrentIndex(1)
        assert panel.events_table.rowCount() == 1
        page.tabs.setCurrentIndex(1)
        assert panel.events_table.rowCount() == 1
        assert panel.events_table.item(0, 0).text() == fomc.title
        assert "Or Spot" in panel.events_table.item(0, 7).text()
        if path := getenv("TRADINGIG_PROOF_DIR"):
            Path(path).mkdir(exist_ok=True, parents=True)
            assert page.grab().save(str(Path(path) / "calendrier.png"))
        page.show_assessment()
        assert page.sentiment_panel.isVisible()
        assert page.sentiment_panel.market_combo.currentData() == gold.value
        assert page.sentiment_panel._watch == initial
        page.tabs.setCurrentIndex(0)
        assert not page.sentiment_panel.isVisible() and panel.isVisible()
        page.set_selected_market(CanonicalUnderlyingId.GERMANY_40.value)
        assert panel.events_table.rowCount() == 0
        panel.market_filter.setCurrentIndex(0)
        assert panel.events_table.rowCount() == 3
        language.set_locale("en_US")
        page.retranslate_ui()
        assert page.tabs.tabText(0) == "News" and page.tabs.tabText(1) == "Economic calendar"
        assert panel.market_filter.currentText() == "All markets"
        requested = []
        page.diagnostics_requested.connect(lambda: requested.append(True))
        page.diagnostic_button.click()
        assert requested == [True] and not controller.calls and not publications
        assert controller.receivers(controller.snapshot_changed) == 3  # observer plus both views
    finally:
        page.close()
        language.close()
        app.processEvents()


def test_daily_alerts_are_tied_to_a_revision_and_never_appear_under_another_market():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager()
    panel = MarketPlansPanel()
    toolbar = panel.integrate(language)
    alerts = panel.alerts_page
    opened = []
    alerts.analysis_requested.connect(opened.append)
    snapshot, plan = france_40_replay_case(SignalSide.SELL)
    at = snapshot.as_of_utc
    record = replace(
        plan, market=CanonicalUnderlyingId.SPOT_GOLD, reference_epic="GOLD.REPLAY",
        decision=MarketPlanDecision.ACTIVE, trigger_confirmed=True, revision=3,
        reason="CONFIRMED_IN_ZONE", evaluated_at_utc=at,
    )
    scope = 1, "demo", "offline"
    gold = MarketPlanRow("SPOT_GOLD", "Or Spot", "Actif", "—", "15 min", "Vente", "—",
                         "Stop", "Note locale", reference_epic=record.reference_epic)
    nasdaq = replace(
        gold, market="US_TECH_100", name="US Tech 100", reference_epic="TECH.REPLAY",
        motivation="Attendre", decision="Attendre",
    )
    try:
        alerts.update_alerts(scope, (record,), at)
        panel.select_market(nasdaq.market, nasdaq.reference_epic)
        key = alerts.active[0].scenario_key
        gold = replace(gold, scenario_key=key)
        panel.set_view((gold, nasdaq), priority="", status="", can_analyze=False)
        panel.set_alert("SPOT_GOLD · Vente")
        assert not panel.alert.text()
        assert "US Tech 100" in panel.detail.toPlainText()
        panel.select_market(gold.market, "OTHER.EXACT")
        # A reference alert must not be attributed to a different contract.
        assert not panel.alert.text()
        assert "OTHER.EXACT" in panel.detail.toPlainText()
        assert "GOLD.REPLAY" in panel.detail.toPlainText()
        panel.select_market(gold.market, gold.reference_epic)
        assert "Or Spot" in panel.alert.text() and "Vente" in panel.alert.text()
        for other in ((), (*key[:-1], "ai"), (*key[:3], at, *key[4:])):
            stale = replace(gold, scenario_key=other)
            panel.set_view((stale, nasdaq), priority="", status="", can_analyze=False)
            assert not panel.alert.text()
        panel.set_view((gold, nasdaq), priority="", status="", can_analyze=False)
        assert "Or Spot" in panel.alert.text()
        panel.select_market(nasdaq.market, nasdaq.reference_epic)
        assert not panel.alert.text()
        alerts.table.selectRow(0)
        alerts.open_button.click()
        assert opened == ["SPOT_GOLD"]
        refreshed = replace(record, evaluated_at_utc=at + timedelta(seconds=1))
        alerts.update_alerts(scope, (refreshed,), at + timedelta(seconds=1))
        assert alerts.active[0].at == at and alerts.table.rowCount() == 1
        revised = replace(refreshed, revision=4)
        alerts.update_alerts(scope, (revised,), at + timedelta(seconds=1))
        assert len(alerts.active) == 1 and alerts.active[0].revision == 4
        assert alerts.table.item(1, 3).text() == "Remplacée"
        rejected = replace(revised, revision=5, decision=MarketPlanDecision.DISCARDED,
                           reason="STRUCTURE_INVALIDATED")
        alerts.update_alerts(scope, (rejected,), at + timedelta(seconds=2))
        assert not alerts.active and alerts.table.item(0, 3).text() == "Invalidée"
        newer = replace(record, plan_id="different-plan")
        alerts.update_alerts(scope, (newer,), at + timedelta(seconds=3))
        alerts.update_alerts(scope, (newer,), newer.entry_until_utc)
        assert not alerts.active and alerts.table.item(0, 3).text() == "Expirée"
        panel.select_market(gold.market)
        assert not panel.alert.text()
        alerts.update_alerts((2, "demo", "offline"), (), newer.entry_until_utc)
        assert alerts.table.rowCount() == 0
        assert not alerts.open_button.isEnabled()
        panel.clear_observations()
        assert not panel.rows and not panel.analyze.isEnabled()
    finally:
        panel.close()
        toolbar.close()
        language.close()
        app.processEvents()

