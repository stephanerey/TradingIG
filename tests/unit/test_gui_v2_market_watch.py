from dataclasses import replace
from datetime import UTC, datetime, timedelta

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.macro_page import MacroPage

NOW = datetime(2026, 12, 8, 16, tzinfo=UTC)


class FakeWatchController(QtCore.QObject):
    snapshot_changed = QtCore.pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self.snapshot = MarketWatchSnapshot(False, False, False, _events(), _sources())
        self.calls: list[tuple[str, bool | None]] = []

    def publish_current(self) -> None:
        self.snapshot_changed.emit(self.snapshot)

    def set_running(self, running: bool) -> None:
        self.calls.append(("running", running))
        self.snapshot = replace(self.snapshot, running=running)
        self.publish_current()

    def set_discovery_enabled(self, enabled: bool) -> None:
        self.calls.append(("tavily", enabled))
        self.snapshot = replace(self.snapshot, discovery_enabled=enabled)
        self.publish_current()

    def set_auto_start_public(self, enabled: bool) -> None:
        self.calls.append(("auto_start", enabled))
        self.snapshot = replace(self.snapshot, auto_start_public=enabled, running=enabled)
        self.publish_current()

    def refresh(self) -> None:
        self.calls.append(("refresh", None))
        self.snapshot = replace(self.snapshot, busy=True)
        self.publish_current()


def _events() -> tuple[WatchItem, ...]:
    return (
        WatchItem(
            "fed-statement", "Nouveau communiqué de politique monétaire", "Federal Reserve",
            "https://www.federalreserve.gov/newsevents.htm", ContextCategory.CENTRAL_BANK, NOW,
            published_at_utc=NOW - timedelta(minutes=3),
            evidence_received_at_utc=NOW + timedelta(minutes=1),
            markets=(
                CanonicalUnderlyingId.US_TECH_100,
                CanonicalUnderlyingId.FRANCE_40,
                CanonicalUnderlyingId.SPOT_GOLD,
            ),
        ),
        WatchItem(
            "fed-calendar", "Décision FOMC attendue", "Calendrier FOMC",
            "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
            ContextCategory.CENTRAL_BANK, NOW, scheduled_at_utc=NOW + timedelta(days=1, hours=3),
        ),
        WatchItem(
            "updated", "Dernière mise à jour", "Source officielle", None,
            ContextCategory.OTHER, NOW, updated_at_utc=NOW - timedelta(minutes=2),
        ),
        WatchItem(
            "unconfirmed", "Article à vérifier", "Tavily", None,
            ContextCategory.GEOPOLITICAL, NOW, verification="unconfirmed",
        ),
        WatchItem(
            "eurostat", "Publication Eurostat", "Eurostat", None,
            ContextCategory.INFLATION, NOW, scheduled_date=NOW.date() + timedelta(days=1),
            updated_at_utc=NOW - timedelta(days=1),
        ),
    )


def _sources() -> tuple[WatchSourceState, ...]:
    return (
        WatchSourceState(
            "fed", "Federal Reserve", "official", 300, "available",
            NOW, NOW, NOW + timedelta(minutes=5),
            observed_items=3, useful_items=1, useful_markets=(CanonicalUnderlyingId.SPOT_GOLD,),
            publication_delay_seconds=45, publication_delay_samples=2,
            publication_delay_measured_at_utc=NOW,
        ),
        WatchSourceState(
            "fomc", "Calendrier FOMC", "calendar", 3600, "partial",
            NOW, NOW - timedelta(hours=2), NOW + timedelta(hours=1), gap_seconds=3600,
        ),
        WatchSourceState(
            "tavily", "Tavily", "tavily", 1800, "quota", NOW,
            credits=2, gap_seconds=120, detail="INTERNAL_PROVIDER_DETAIL",
        ),
    )


def test_world_watch_tab_distinguishes_publication_receipt_and_scheduled_times() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    controller = FakeWatchController()
    page = MacroPage(language)
    assert page.tabs.count() == 4
    page.attach_market_watch(controller)
    page.attach_market_watch(controller)
    panel = page.market_watch_panel
    assert panel is not None
    assert page.tabs.count() == 6
    assert page.tabs.tabText(5) == "Note par marché"
    assert page.sentiment_panel is not None
    assert page.sentiment_panel.timing.text() == "Couverture du calendrier insuffisante."
    assert page.tabs.tabText(4) == "Veille mondiale"
    assert panel.events_table.rowCount() == 5
    assert panel.events_table.item(0, 2).text() == "US Tech 100, France 40 +1"
    assert panel.events_table.item(0, 2).toolTip() == "US Tech 100\nFrance 40\nOr Spot"
    assert panel.events_table.item(0, 3).text() == "Publié · 2026-12-08 15:57"
    assert panel.events_table.item(0, 4).text() == "2026-12-08 16:01"
    receipt = panel.events_table.item(0, 4).toolTip()
    assert "Réception de cette version · 2026-12-08 16:01:00 UTC" in receipt
    assert "Première réception · 2026-12-08 16:00:00 UTC" in receipt
    assert panel.events_table.item(0, 5).text() == "4 min"
    assert panel.events_table.item(1, 3).text() == "Échéance · 2026-12-09 19:00"
    assert panel.events_table.item(1, 5).text() == "—"
    assert panel.events_table.item(2, 3).text() == "Mis à jour · 2026-12-08 15:58"
    assert panel.events_table.item(2, 5).text() == "—"
    assert panel.events_table.item(3, 3).text() == "Heure inconnue"
    assert panel.events_table.item(3, 6).text() == "Non confirmée"
    assert panel.events_table.item(4, 3).text() == "Échéance · 2026-12-09"
    assert "Heure de publication non annoncée" in panel.events_table.item(4, 3).toolTip()
    assert panel.events_table.item(4, 5).text() == "—"

    panel.events_table.selectRow(0)
    assert panel.open_link_button.isEnabled()
    panel.event_filter.setCurrentIndex(panel.event_filter.findData("scheduled"))
    assert panel.events_table.rowCount() == 2
    assert panel.events_table.item(0, 0).text() == "Décision FOMC attendue"
    assert panel.events_table.item(1, 0).text() == "Publication Eurostat"
    assert not panel.open_link_button.isEnabled()

    page.close()
    language.close()
    app.processEvents()


def test_world_watch_shows_coverage_and_can_pause_during_collection() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    controller = FakeWatchController()
    page = MacroPage(language)
    page.attach_market_watch(controller)
    panel = page.market_watch_panel
    assert panel is not None
    assert "1/3" in panel.summary.text()
    assert "Sources partielles : 1" in panel.summary.text()
    assert "Veille suspendue" in panel.summary.text()
    assert panel.sources_table.item(0, 2).text() == "5 min"
    assert panel.sources_table.item(0, 4).text() == "2026-12-08 16:05"
    assert panel.sources_table.item(1, 6).text() == "1 h"
    assert panel.sources_table.item(2, 1).text() == "Quota atteint"
    assert panel.sources_table.item(2, 5).text() == "2"
    assert "INTERNAL_PROVIDER_DETAIL" not in panel.sources_table.item(2, 1).toolTip()
    assert panel.sources_table.item(0, 7).text() == "1/3"
    assert "Or Spot" in panel.sources_table.item(0, 7).toolTip()
    assert panel.sources_table.item(0, 8).text() == "45 s"
    assert "2 · 2026-12-08 16:00:00 UTC" in panel.sources_table.item(0, 8).toolTip()
    assert panel.sources_table.item(2, 8).text() == "—"

    assert not panel.discovery_checkbox.isChecked()
    assert not panel.auto_start_checkbox.isChecked()
    panel.discovery_checkbox.click()
    panel.auto_start_checkbox.click()
    assert panel.auto_start_checkbox.isChecked()
    assert panel.refresh_button.isHidden()
    assert not panel.refresh_button.isEnabled()
    controller.snapshot = replace(controller.snapshot, busy=True)
    controller.publish_current()
    assert "Collecte en cours" in panel.summary.text()
    assert panel.run_button.isEnabled()
    panel.run_button.click()
    controller.snapshot = replace(controller.snapshot, busy=False)
    controller.publish_current()
    assert not panel.refresh_button.isHidden()
    panel.refresh_button.click()
    assert controller.calls == [
        ("tavily", True), ("auto_start", True), ("running", False), ("refresh", None),
    ]

    language.set_locale("en_US")
    page.retranslate_ui()
    assert page.tabs.tabText(4) == "World watch"
    assert page.tabs.tabText(5) == "Market assessment"
    assert panel.sources_table.item(2, 1).text() == "Quota reached"

    page.close()
    language.close()
    app.processEvents()
