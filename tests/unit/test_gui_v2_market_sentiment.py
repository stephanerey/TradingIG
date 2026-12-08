from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from PyQt5 import QtGui, QtWidgets

from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerVM
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.market_sentiment_panel import MarketSentimentPanel

NOW = datetime(2026, 12, 8, 18, 40, tzinfo=UTC)
GOLD = CanonicalUnderlyingId.SPOT_GOLD
FRANCE = CanonicalUnderlyingId.FRANCE_40
FED_URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary-example.htm"
CALENDAR_URL = "https://www.federalreserve.gov/newsevents/calendar.htm"


def _watch() -> MarketWatchSnapshot:
    items = (
        WatchItem(
            "official",
            "Federal Reserve lowers the target range for the federal funds rate",
            "Federal Reserve",
            FED_URL,
            ContextCategory.CENTRAL_BANK,
            NOW,
            published_at_utc=NOW - timedelta(hours=1),
            markets=(GOLD,),
        ),
        WatchItem(
            "conference",
            "FOMC Press Conference",
            "Federal Reserve",
            CALENDAR_URL,
            ContextCategory.CENTRAL_BANK,
            NOW - timedelta(minutes=5),
            scheduled_at_utc=NOW + timedelta(minutes=20),
            tags=("fomc",),
            markets=(GOLD,),
        ),
        WatchItem(
            "rumor",
            "A rumor claims a change in Fed policy",
            "Unconfirmed",
            None,
            ContextCategory.CENTRAL_BANK,
            NOW,
            markets=(GOLD,),
            verification="unconfirmed",
        ),
        WatchItem(
            "eurostat",
            "Eurostat HICP",
            "Eurostat",
            "https://ec.europa.eu/eurostat/calendar",
            ContextCategory.INFLATION,
            NOW,
            markets=(FRANCE,),
            scheduled_date=NOW.date() + timedelta(days=1),
        ),
    )
    assessments = tuple(
        score_market_sentiment(market, items, as_of_utc=NOW, horizon=horizon)
        for market in CanonicalUnderlyingId
        for horizon in SentimentHorizon
    )
    return MarketWatchSnapshot(True, False, False, items, (), sentiments=assessments)


def _scanner() -> ScannerVM:
    quote = DataProvenance("Demo", NOW, NOW, "reference", Availability.READY)
    row = ScannerMarketRowVM(
        underlying_id=GOLD.value,
        reference_epic="GOLD",
        name="Or Spot",
        asset_class="commodity",
        bid=Decimal("1000"),
        offer=Decimal("1001"),
        net_change=None,
        percent_change=None,
        quote_provenance=quote,
        technical_score=Decimal("58.2"),
        context_score=None,
        signal_direction="bullish",
        recommendation="watch",
        observed_candles=95,
        required_candles=60,
        reason_codes=(),
        evaluated_at_utc=NOW,
    )
    return ScannerVM(1, (row,), Availability.READY, NOW)


def test_market_assessment_exposes_score_timing_and_linked_evidence(monkeypatch) -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    panel.set_watch_snapshot(_watch())
    panel.set_scanner_snapshot(_scanner())
    opened = []
    monkeypatch.setattr(
        QtGui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString())
    )
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(GOLD.value))

    assert panel._metrics["technical"].value.text() == "58,2 / 100"
    assert panel._metrics["technical"].detail.text().startswith("Haussier")
    assert panel._metrics["sentiment"].value.text() == "+29 / 100"
    assert panel._metrics["sentiment"].detail.text() == "Haussier"
    assert panel._metrics["impact"].value.text() == "Modéré"
    assert panel._metrics["confidence"].value.text() == "Modérée"
    assert panel.risk.text() == "Risque événementiel · Élevé"
    assert panel.timing.text() == "Temporiser jusqu’au 2026-12-08 19:15 UTC."
    assert "FOMC Press Conference · 2026-12-08 19:00 UTC" in panel.next_event.text()
    assert "partielle" in panel.calendar_coverage.text()
    panel.open_event_source.click()
    panel.open_source.click()
    assert opened == [CALENDAR_URL, FED_URL]
    assert panel.evidence_table.rowCount() == 2
    assert panel.evidence_table.item(0, 3).text() == "+29"
    assert "Baisse des taux" in panel.evidence_table.item(0, 4).text()
    assert panel.evidence_table.item(1, 3).text() == "—"
    assert "Source non confirmée" in panel.evidence_table.item(1, 4).text()
    panel.evidence_table.selectRow(1)
    assert not panel.open_source.isEnabled()

    panel.horizon_combo.setCurrentIndex(panel.horizon_combo.findData(SentimentHorizon.DAY.value))
    assert panel._metrics["sentiment"].value.text() == "+34 / 100"
    assert panel.evidence_table.selectionModel().selectedRows()[0].row() == 1

    evidence_cell = panel.evidence_table.item(0, 0)
    scanner = _scanner()
    stale_scanner = replace(scanner, availability=Availability.STALE)
    panel.set_scanner_snapshot(stale_scanner)
    assert panel._metrics["technical"].detail.text() == "Haussier · Données périmées"
    assert panel.evidence_table.item(0, 0) is evidence_cell
    panel.set_scanner_snapshot(replace(scanner, paused=True))
    assert panel._metrics["technical"].detail.text() == "Scanner en pause"
    language.set_locale("en_US")
    panel.retranslate_ui()
    assert panel.market_combo.currentText() == "Spot Gold"
    assert panel._metrics["technical"].value.text() == "58.2 / 100"
    assert panel._metrics["sentiment"].detail.text() == "Bullish"

    panel.close()
    language.close()
    app.processEvents()


def test_market_assessment_keeps_unknown_date_only_and_neutral_distinct() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    watch = _watch()
    gold = next(item for item in watch.sentiments if item.market is GOLD)
    hike = replace(
        watch.events[0],
        item_id="fed-hike",
        title="Federal Reserve raises the target range for the federal funds rate",
        source_url="https://www.federalreserve.gov/newsevents/pressreleases/monetary-hike.htm",
    )
    neutral = score_market_sentiment(GOLD, (*watch.events, hike), as_of_utc=NOW)
    watch = replace(
        watch, sentiments=tuple(neutral if item is gold else item for item in watch.sentiments)
    )
    panel.set_watch_snapshot(watch)
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(FRANCE.value))

    assert panel._metrics["sentiment"].value.text() == "Inconnu"
    assert (
        "preuves directionnelles insuffisantes" in panel._metrics["sentiment"].detail.text().lower()
    )
    assert panel.timing.text() == "Échéance sans heure officielle. Fenêtre d’attente inconnue."
    assert "Eurostat HICP · 2026-12-09 · Eurostat" in panel.next_event.text()
    assert "00:00" not in panel.next_event.text()
    assert not panel.open_source.isEnabled()

    panel.example_button.click()
    assert not panel.example.isHidden()
    assert "fictif" in panel.example_title.text()
    assert "+35 × 5 ÷ 6 = +29" in panel.example_body.text()
    assert "15 minutes" in panel.example_body.text()
    panel.example_button.click()
    assert panel.example.isHidden()
    assert panel._metrics["sentiment"].value.text() == "Inconnu"

    panel.market_combo.setCurrentIndex(panel.market_combo.findData(GOLD.value))
    assert panel._metrics["sentiment"].value.text() == "0 / 100"
    assert panel._metrics["sentiment"].detail.text() == "Neutre"
    assert panel._metrics["confidence"].detail.text() == "Preuves contradictoires"

    panel.close()
    language.close()
    app.processEvents()
