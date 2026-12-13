from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from PyQt5 import QtGui, QtWidgets

from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerVM
from trading_ig_assistant.app.projections.trading_market_brief import ArchivedTechnicalNote
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import MarketNewsAnalysisState, SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    QuarterlyGdpRelease,
    WatchConsensus,
    WatchItem,
    WatchValue,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_news_analysis import (
    MarketNewsAnalysisRequest,
    MarketNewsAssessment,
    MarketNewsEvidence,
)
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


def test_france_market_distinguishes_fundamental_context_from_a_short_term_score(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    watch = _watch()
    panel.set_watch_snapshot(watch)
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(FRANCE.value))
    assert not panel.background_card.isHidden()
    assert "Inconnu" in panel.background_title.text()
    requests = []
    panel.watch_requested.connect(lambda: requests.append("watch"))
    panel.background_action.click()
    assert requests == ["watch"]

    source_url = "https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table"
    release = WatchItem(
        "gdp-fr",
        "France quarterly GDP",
        "Eurostat",
        source_url,
        ContextCategory.GROWTH,
        NOW,
        updated_at_utc=NOW - timedelta(days=1),
        markets=(FRANCE,),
        gdp_release=QuarterlyGdpRelease(2026, 3, Decimal("-0.2")),
    )
    assessments = tuple(
        score_market_sentiment(
            FRANCE, (*watch.events, release), as_of_utc=NOW, horizon=item.horizon
        )
        if item.market is FRANCE
        else item
        for item in watch.sentiments
    )
    panel.set_watch_snapshot(replace(watch, sentiments=assessments))

    assert panel.background_title.text() == "Contexte de fond France · -10 / 100"
    assert "PIB réel T3 2026 · -0,2 % sur le trimestre · Eurostat" in panel.background_detail.text()
    assert "Données mises à jour le 2026-12-07 18:40 UTC" in panel.background_detail.text()
    assert panel._metrics["sentiment"].value.text() == "Inconnu"
    opened = []
    monkeypatch.setattr(
        QtGui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString())
    )
    panel.background_action.click()
    assert opened == [source_url]

    language.set_locale("en_US")
    panel.retranslate_ui()
    assert panel.background_title.text() == "French macro backdrop · -10 / 100"
    assert (
        "Real GDP Q3 2026 · -0.2% quarter on quarter · Eurostat" in panel.background_detail.text()
    )
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(GOLD.value))
    assert panel.background_card.isHidden()
    panel.close()
    language.close()
    app.processEvents()


def test_us_annualized_gdp_is_displayed_independently_of_the_market_score():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    market = CanonicalUnderlyingId.US_TECH_100
    release = WatchItem(
        "bea-gdp",
        "GDP, 3rd Quarter 2026",
        "U.S. Bureau of Economic Analysis",
        "https://www.bea.gov/news/2026/gdp-q3",
        ContextCategory.GROWTH,
        NOW,
        published_at_utc=NOW - timedelta(minutes=45),
        markets=(market,),
        tags=("us", "national-macro-release"),
        published_value=WatchValue("us_real_gdp_annualized_qoq_pct", Decimal("4.3")),
    )
    sentiments = tuple(
        score_market_sentiment(market, (release,), as_of_utc=NOW, horizon=horizon)
        for horizon in SentimentHorizon
    )
    try:
        panel.market_combo.setCurrentIndex(panel.market_combo.findData(market.value))
        panel.set_watch_snapshot(MarketWatchSnapshot(
            True, False, False, (release,), (), sentiments=sentiments
        ))
        assert panel._metrics["sentiment"].value.text() == "Inconnu"
        assert panel.evidence_table.item(0, 3).text() == "—"
        assert "consensus indisponible" in panel.detail.text()
        assert "variation trimestrielle annualisée +4,3 %" in panel.detail.text()

        captured = NOW - timedelta(days=31)
        survey_url = (
            "https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/spf-q3-2026"
        )
        survey = WatchConsensus(
            WatchValue("us_real_gdp_annualized_qoq_pct", Decimal("2.5"), 2026, 3),
            survey_url, (captured - timedelta(days=60)).date(), captured,
        )
        advance = replace(
            release,
            title="GDP (Advance Estimate), 3rd Quarter 2026",
            published_value=WatchValue(
                "us_real_gdp_annualized_qoq_pct", Decimal("4.3"), 2026, 3, advance_estimate=True,
            ),
            consensus=survey,
        )
        comparison = tuple(
            score_market_sentiment(market, (advance,), as_of_utc=NOW, horizon=horizon)
            for horizon in SentimentHorizon
        )
        panel.set_watch_snapshot(MarketWatchSnapshot(
            True, False, False, (advance,), (), sentiments=comparison,
        ))
        assert panel.evidence_table.item(0, 3).text() == "—"
        assert "Médiane enquête SPF +2,5 % · écart +1,8 pts" in panel.detail.text()
        assert "2026-11-07 18:40 UTC" in panel.detail.toolTip()
        assert survey_url in panel.detail.toolTip()
        language.set_locale("en_US")
        panel.retranslate_ui()
        assert "annualized quarterly change +4.3%" in panel.detail.text()
        assert "SPF survey median +2.5% · gap +1.8 pp" in panel.detail.text()
    finally:
        panel.close()
        language.close()
        app.processEvents()


def test_technical_note_uses_transport_status_to_explain_wait_for_candles():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(FRANCE.value))
    scanner = _scanner()
    no_candles = replace(
        scanner.rows[0],
        underlying_id=FRANCE.value,
        observed_candles=0,
        required_candles=24,
        technical_score=None,
    )
    panel.set_scanner_snapshot(replace(scanner, rows=(no_candles,)))
    technical = panel._metrics["technical"]
    panel.set_market_data_status(rest_status="disconnected", stream_status="disconnected")
    assert technical.value.text() == "Inconnu"
    assert "Connectez IG" in technical.detail.text()
    panel.set_market_data_status(rest_status="connecting", stream_status="disconnected")
    assert technical.detail.text() == "Connexion à IG en cours."
    panel.set_market_data_status(
        rest_status="connected", stream_status="subscribed_waiting_first_tick"
    )
    assert technical.detail.text() == "En attente du flux de cotations IG."
    panel.set_market_data_status(rest_status="connected", stream_status="live")
    assert technical.detail.text() == "0/24 bougies clôturées"
    panel.set_scanner_snapshot(replace(scanner, rows=(replace(no_candles, observed_candles=6),)))
    assert technical.detail.text() == "6/24 bougies clôturées"
    panel.close()
    language.close()
    app.processEvents()


def test_archived_technical_score_is_dated_and_replaced_by_a_live_note() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(GOLD.value))
    scanner = _scanner()
    waiting = replace(scanner.rows[0], observed_candles=0, technical_score=None)
    panel.set_scanner_snapshot(replace(scanner, rows=(waiting,)))
    stamp = datetime.now(UTC) - timedelta(days=1)
    archive = ArchivedTechnicalNote(
        GOLD, dict(INITIAL_IG_REFERENCE_EPICS)[GOLD], Decimal("75"), stamp, 75,
    )
    try:
        panel.set_archived_technical((archive,))
        technical = panel._metrics["technical"]
        assert technical.value.text() == "75 / 100"
        assert f"Calcul M1 archivé · {stamp:%Y-%m-%d %H:%M} UTC" in technical.detail.text()
        assert "0/60 bougies clôturées" in technical.detail.text()
        too_old = replace(archive, evaluated_at_utc=stamp - timedelta(days=8))
        panel.set_archived_technical((too_old,))
        assert technical.value.text() == "Inconnu"
        panel.set_archived_technical((archive,))
        panel.set_scanner_snapshot(scanner)
        assert technical.value.text() == "58,2 / 100"
        assert "archivé" not in technical.detail.text()
    finally:
        panel.close()
        language.close()
        app.processEvents()


def test_intraday_screen_points_to_a_qualified_longer_horizon_without_switching_it() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(GOLD.value))
    now = datetime.now(UTC)
    release = replace(
        _watch().events[0], observed_at_utc=now - timedelta(hours=7),
        published_at_utc=now - timedelta(hours=8),
    )
    assessments = tuple(
        score_market_sentiment(GOLD, (release,), as_of_utc=now, horizon=scope)
        for scope in SentimentHorizon
    )
    try:
        panel.enable_news_analysis()
        panel.set_background_only()
        panel.set_watch_snapshot(MarketWatchSnapshot(
            True, False, False, (release,), (), sentiments=assessments,
        ))
        sentiment = panel._metrics["sentiment"]
        assert panel.news_analysis_bar.isHidden()
        assert panel.news_analysis_button.isHidden()
        assert panel.horizon_combo.currentData() == SentimentHorizon.INTRADAY.value
        assert sentiment.value.text() == "Inconnu"
        assert "Note disponible sur « Journée · 24 h »" in sentiment.detail.text()
        panel.horizon_combo.setCurrentIndex(panel.horizon_combo.findData(SentimentHorizon.DAY.value))
        assert sentiment.value.text() != "Inconnu"
        assert "24 h" not in sentiment.detail.text()
    finally:
        panel.close()
        language.close()
        app.processEvents()


def _news_preview() -> MarketNewsAnalysisRequest:
    item = WatchItem(
        "fr-growth",
        "Industrial production in France rose in October",
        "Insee",
        "https://www.insee.fr/fr/statistiques/1234567",
        ContextCategory.GROWTH,
        NOW - timedelta(minutes=5),
        published_at_utc=NOW - timedelta(minutes=10),
        markets=(FRANCE,),
    )
    return MarketNewsAnalysisRequest(
        FRANCE,
        SentimentHorizon.WEEK,
        (item,),
        NOW,
        NOW + timedelta(hours=1),
        "test-model",
        600,
        "fr",
    )


def test_news_preview_requires_consent_for_the_selected_market_and_horizon() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    panel.enable_news_analysis()
    panel.show()
    requested = []
    accepted = []
    discarded = []
    panel.news_analysis_requested.connect(lambda *args: requested.append(args))
    panel.news_analysis_confirmed.connect(accepted.append)
    panel.news_analysis_discarded.connect(discarded.append)
    request = _news_preview()
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(FRANCE.value))
    panel.horizon_combo.setCurrentIndex(panel.horizon_combo.findData(SentimentHorizon.WEEK.value))

    panel.news_analysis_button.click()
    assert requested == [(FRANCE.value, SentimentHorizon.WEEK.value, "fr_FR")]
    assert not accepted
    assert panel.horizon_combo.currentText() == "Contexte récent · 7 j"

    panel.set_news_analysis_preview(request)
    dialog = panel._news_preview
    assert dialog is not None
    assert not panel.news_analysis_button.isEnabled()
    assert request.items[0].title in dialog.facts.toPlainText()
    assert "Publication 2026-12-08 18:30 UTC" in dialog.facts.toPlainText()
    assert "Réception 2026-12-08 18:35 UTC" in dialog.facts.toPlainText()
    assert dialog.cancel_button.isDefault()
    dialog.cancel_button.click()
    assert discarded == [request]
    assert not accepted

    panel.set_news_analysis_preview(request)
    panel._news_preview.confirm_button.click()
    assert accepted == [request]

    panel.market_combo.setCurrentIndex(panel.market_combo.findData(GOLD.value))
    panel.set_news_analysis_preview(request)
    assert panel._news_preview is None
    assert discarded == [request, request]
    assert accepted == [request]
    panel.close()
    language.close()
    app.processEvents()


def test_news_assessment_updates_the_primary_cards_without_leaking_to_another_scope(
    monkeypatch,
) -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = MarketSentimentPanel(language)
    panel.enable_news_analysis()
    watch = _watch()
    panel.set_watch_snapshot(watch)
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(FRANCE.value))
    horizon = SentimentHorizon.WEEK
    panel.horizon_combo.setCurrentIndex(panel.horizon_combo.findData(horizon.value))
    request = _news_preview()
    proof = MarketNewsEvidence(
        item=request.items[0],
        contribution=15,
        reason_code="growth",
        fact_excerpt="Industrial production in France rose",
        bias=DirectionalBias.BULLISH,
    )
    news = MarketNewsAssessment(
        market=FRANCE,
        horizon=horizon,
        score=15,
        bias=DirectionalBias.BULLISH,
        impact="low",
        confidence="medium",
        evidence=(proof,),
        contradictory=False,
        as_of_utc=NOW,
        evaluated_at_utc=NOW + timedelta(seconds=1),
        expires_at_utc=NOW + timedelta(hours=1),
        model=request.model,
    )

    panel.set_news_analysis_state(MarketNewsAnalysisState(FRANCE, horizon, "busy"))
    assert not panel.news_analysis_button.isEnabled()
    assert "OpenAI analyse" in panel.news_analysis_status.text()
    panel.set_news_analysis_state(MarketNewsAnalysisState(FRANCE, horizon, "ready", news))
    assert panel.news_analysis_button.isEnabled()
    assert panel._metrics["sentiment"].title.text() == "Note d’actualité · IA"
    assert panel._metrics["sentiment"].value.text() == "+15 / 100"
    assert panel._metrics["impact"].value.text() == "Faible"
    assert panel._metrics["confidence"].value.text() == "Modérée"
    assert "Faits cités 1" in panel.news_analysis_status.text()
    assert panel.evidence_table.item(0, 3).text() == "+15"
    assert proof.fact_excerpt in panel.detail.text()
    assert "Activité et croissance" in panel.evidence_table.item(0, 4).text()
    panel.set_background_only()
    assert panel.news_analysis_button.isHidden()
    assert not panel.news_analysis_bar.isHidden()
    opened = []
    monkeypatch.setattr(
        QtGui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString())
    )
    panel.open_source.click()
    assert opened == [proof.item.source_url]

    panel.market_combo.setCurrentIndex(panel.market_combo.findData(GOLD.value))
    assert panel.news_analysis_bar.isHidden()
    assert panel._metrics["sentiment"].title.text() == "Note d’actualité"
    assert panel._metrics["sentiment"].value.text() != "+15 / 100"
    panel.market_combo.setCurrentIndex(panel.market_combo.findData(FRANCE.value))
    assert not panel.news_analysis_bar.isHidden()
    assert panel._metrics["sentiment"].value.text() == "+15 / 100"

    contradictory = replace(
        news, score=None, bias=DirectionalBias.UNKNOWN, confidence="low", contradictory=True
    )
    panel.set_news_analysis_state(MarketNewsAnalysisState(FRANCE, horizon, "ready", contradictory))
    assert "se contredisent" in panel.news_analysis_status.text()
    assert panel._metrics["sentiment"].title.text() == "Note d’actualité · IA"
    assert panel._metrics["sentiment"].value.text() == "Inconnu"

    expired = tuple(
        replace(item, as_of_utc=news.expires_at_utc) if item.market is FRANCE else item
        for item in watch.sentiments
    )
    panel.set_watch_snapshot(replace(watch, sentiments=expired))
    assert "périmée" in panel.news_analysis_status.text()
    assert panel._metrics["sentiment"].value.text() == "Inconnu"
    panel.set_news_analysis_state(MarketNewsAnalysisState(FRANCE, horizon, "no_evidence"))
    assert "Aucune actualité qualifiée" in panel.news_analysis_status.text()
    panel.close()
    language.close()
    app.processEvents()
