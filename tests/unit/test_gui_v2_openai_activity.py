from dataclasses import replace
from datetime import UTC, datetime, timedelta

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.services.openai_activity import OpenAIRequestActivity
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.diagnostics_page import DiagnosticsPage
from trading_ig_assistant.ui.shell.page_router import PageRouter
from trading_ig_assistant.ui.theme.tokens import DARK_THEME_TOKENS


def test_diagnostics_openai_activity_loads_history_and_updates_payloads_in_place():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    previous_locale = QtCore.QLocale()
    language = LanguageManager()
    stack = QtWidgets.QStackedWidget()
    router = PageRouter(stack, language)
    at = datetime(2026, 12, 16, 8, 27, tzinfo=UTC)
    started = OpenAIRequestActivity(
        "b",
        "plans_web",
        "gpt-test",
        ("FRANCE_40", "SPOT_GOLD"),
        at,
        request_text='{"input": "<marché de test>"}',
    )
    history = OpenAIRequestActivity(
        "a",
        "watch_automatic",
        "",
        (),
        at - timedelta(minutes=5),
        finished_at_utc=at - timedelta(minutes=4),
        status="failed",
        detail="http_429",
    )
    try:
        router.set_openai_activity((history, started))
        assert stack.count() == 0
        router.open_page("diagnostics")
        page = stack.currentWidget()
        assert isinstance(page, DiagnosticsPage)
        assert page.tabs.tabText(4) == "Requêtes IA"
        page.tabs.setCurrentIndex(4)
        table = page.openai_activity_table
        assert table.rowCount() == 2
        assert table.item(0, 0).text() == "Plans de marché · recherche Web"
        assert table.item(0, 1).text() == at.astimezone().strftime("%d/%m/%Y %H:%M:%S")
        assert table.item(0, 2).text() == "En attente"
        assert (
            table.item(0, 3).foreground().color().name()
            == DARK_THEME_TOKENS.semantic_warning.lower()
        )
        assert table.item(0, 4).text() == "gpt-test"
        assert table.item(0, 5).text() == "France 40, Or Spot"
        assert table.item(1, 3).text() == "Échec réseau ou HTTP"
        assert table.item(1, 6).text() == "http_429"
        assert page.openai_request_text.isReadOnly() and page.openai_response_text.isReadOnly()
        assert page.openai_request_text.toPlainText() == started.request_text
        assert page.openai_response_text.placeholderText() == "En attente du retour réseau."

        completed = replace(
            started,
            status="response",
            finished_at_utc=at + timedelta(seconds=2),
            response_text='{"output_text": "Résultat de test"}',
        )
        router.set_openai_activity((history, completed))
        assert table.currentRow() == 0
        assert table.item(0, 3).text() == "Réponse réseau reçue"
        assert (
            table.item(0, 3).foreground().color().name()
            == DARK_THEME_TOKENS.semantic_profit.lower()
        )
        assert page.openai_response_text.toPlainText() == completed.response_text

        table.setCurrentCell(1, 0)
        assert table.item(1, 4).text() == "Non renseigné"
        assert not page.openai_request_text.toPlainText()
        assert (
            page.openai_request_text.placeholderText() == "Contenu indisponible pour cette requête."
        )
        newer = replace(
            started,
            request_id="c", origin=AnalysisOrigin.MANUAL, cycle_id="run_12",
            delivery="sending", timeout_seconds=60.,
            kind="plans_structured",
            started_at_utc=at + timedelta(seconds=3),
        )
        router.set_openai_activity((newer, history, completed))
        assert table.currentRow() == 2
        assert table.item(0, 0).text() == "Plans de marché · analyse structurée"

        table.setCurrentCell(0, 0)
        assert "Manuel" in page.openai_attempt_detail.text()
        assert "run_12" in page.openai_attempt_detail.text()
        assert "Envoi en cours" in page.openai_attempt_detail.text()
        router.set_openai_activity((replace(
            newer, delivery="received", status="response", scenario_count=2, validation="VALID",
            duration_seconds=20., provider_request_id="req_abc",
        ),))
        summary = page.openai_attempt_detail.text()
        assert "20.00 s / 60.00 s" in summary and "req_abc" in summary
        assert "Scénarios validés · 2" in summary
        language.set_locale("en_US")
        router.retranslate_ui()
        assert page.tabs.tabText(4) == "AI requests"
        router.set_openai_activity(())
        assert table.rowCount() == 0
        assert page.openai_activity_summary.text() == "No OpenAI request attempts recorded."
    finally:
        stack.close()
        language.close()
        QtCore.QLocale.setDefault(previous_locale)
        app.processEvents()
