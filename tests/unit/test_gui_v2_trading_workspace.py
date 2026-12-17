from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.workspace_scanner_readiness import ScannerReadiness
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.trading_workspace import (
    FollowedMarketRow,
    LedgerRow,
    OpportunityRow,
    TradingWorkspace,
)
from trading_ig_assistant.ui.pages.trading_workspace_presenter import (
    _scanner_reason,
    _scanner_status,
    render_scanner_readiness,
)


@pytest.fixture
def workspace():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    page = TradingWorkspace(language)
    page.resize(1040, 620)
    page.show()
    app.processEvents()
    try:
        yield page, language
    finally:
        page.close()
        language.close()
        app.processEvents()


def _opportunity(key: str = "first", *, ready: bool = True) -> OpportunityRow:
    return OpportunityRow(
        key, "France 40", "BUY", "Prêt" if ready else "Bloqué", "Les critères sont remplis",
        followed=ready, ready=ready, quantity=Decimal("0.5"), stop=Decimal("7990"),
        limit=Decimal("8060"), risk=Decimal("5.1"), risk_percent=Decimal("0.08"),
        gain=Decimal("30"), currency="EUR", technical="75/100", news="+12/100",
        provenance="Règles de la veille · 6 h", detail="Actualité favorable",
    )


def test_manual_selection_stays_tied_to_current_account_and_terms(workspace):
    page, _language = workspace
    requests = []
    page.submit_requested.connect(requests.append)
    proposal = _opportunity()
    blocked = _opportunity("second", ready=False)
    page.set_status(account="IG DEMO", mode="manual", scope="demo-1")
    page.set_opportunities((proposal, blocked))
    model = page.opportunities_table.model()
    first = model.index(0, 0)
    assert model.flags(first) & QtCore.Qt.ItemIsUserCheckable
    assert not model.flags(model.index(1, 0)) & QtCore.Qt.ItemIsUserCheckable
    assert model.index(0, 5).data() == "5,10 EUR · 0,08 %"
    assert model.index(0, 6).data() == "30,00 EUR"
    model.setData(first, QtCore.Qt.Checked, QtCore.Qt.CheckStateRole)
    page.set_opportunities((replace(proposal, risk=Decimal("6.0")), blocked))
    assert not page.submit_button.isEnabled()

    model.setData(first, QtCore.Qt.Checked, QtCore.Qt.CheckStateRole)
    page.set_status(account="IG DEMO", mode="manual", scope="demo-2")
    assert not page.submit_button.isEnabled()
    assert model.rowCount() == 0
    page.set_opportunities((proposal,))
    first = model.index(0, 0)
    model.setData(first, QtCore.Qt.Checked, QtCore.Qt.CheckStateRole)
    page.set_submission_busy(True)
    assert not page.submit_button.isEnabled()
    page.submit_button.click()
    assert not requests
    page.set_submission_busy(False)
    assert page.submit_button.isEnabled()
    page.submit_button.click()
    assert requests == [("first",)]
    assert model.index(0, 0).data(QtCore.Qt.CheckStateRole) == QtCore.Qt.Unchecked


def test_auto_hides_order_selection_and_emits_pause_intent(workspace):
    page, _language = workspace
    events = []
    page.submit_requested.connect(events.append)
    page.pause_requested.connect(lambda: events.append("pause"))
    page.set_status(account="IG DEMO", mode="automatic")
    page.set_opportunities((_opportunity(), _opportunity("second", ready=False)))
    assert page.opportunities_table.isColumnHidden(0)
    assert page.submit_button.isHidden()
    page.set_submission_busy(True)
    assert not page.pause_button.isHidden()
    page.submit_button.click()
    page.pause_button.click()
    assert events == ["pause"]
    page.opportunity_filter.setCurrentIndex(1)
    assert page.opportunities_table.model().rowCount() == 1
    page.set_status(account="IG DEMO", mode="automatic", paused=True)
    assert page.pause_button.isHidden()


def test_readiness_remains_visible_with_opportunities_and_clears_at_account_change(workspace):
    page, _language = workspace
    page.set_status(account="IG DEMO", mode="read_only", scope="demo-1")
    page.set_scanner_readiness((
        "France 40 · Cotation de référence périmée · 0/24 bougies M1 clôturées",
        "US Tech 100 · En attente d’une cotation de référence · 3/24 bougies M1 clôturées",
    ))
    body = page.findChild(QtWidgets.QLabel, "workspaceScannerReadiness")
    assert body.isVisible() and "3/24 bougies M1 clôturées" in body.text()
    assert page.opportunities_table.isHidden()
    assert page._scanner_read_only.isVisible()

    page.set_opportunities((_opportunity(),))
    assert body.isVisible()
    assert page.opportunities_table.isVisible()

    page.set_status(account="IG DEMO", mode="read_only", scope="demo-2")
    assert not body.isVisible() and not body.text()


def test_followed_prices_and_scores_keep_their_width_during_refresh(workspace):
    page, _language = workspace
    followed = FollowedMarketRow("fr", "France 40", "Réf. 8000.00", "75.00/100", "Non notée")
    sections = (1, 2, 3)
    table = page.followed_table
    page.set_market(followed=(followed,))
    QtWidgets.QApplication.processEvents()
    widths = tuple(table.columnWidth(section) for section in sections)

    page.set_scanner_readiness(("France 40 · Évaluation en cours",))
    page.set_market(followed=(replace(
        followed, quote="≈ 100000.00 / 100001.00", technical="100.00/100 · recalcul M1",
        news="+100/100 · 24 h",
    ),))
    QtWidgets.QApplication.processEvents()
    assert tuple(table.columnWidth(section) for section in sections) == widths

    table.setColumnWidth(3, widths[2] + 30)
    page.set_market(followed=(followed,))
    QtWidgets.QApplication.processEvents()
    assert table.columnWidth(3) == widths[2] + 30


def test_connected_empty_scanner_presenter_explains_missing_data(workspace):
    page, language = workspace
    now = datetime(2026, 12, 13, 0, 5, tzinfo=UTC)
    runtime = TradingRuntime(now_provider=lambda: now)
    header = replace(
        runtime.read_account_header(), ig_rest_status="connected", ig_stream_status="live",
    )
    scanner, catalogue = runtime.read_scanner(), runtime.read_catalogue()
    render_scanner_readiness(page, scanner, catalogue, header, language=language, now=now)
    body = page.findChild(QtWidgets.QLabel, "workspaceScannerReadiness")
    assert body.isVisible()
    lines = body.text().splitlines()
    assert len(lines) == len(scanner.rows)
    assert all("cotation de référence" in line and "bougies M1 clôturées" in line for line in lines)


def test_scanner_readiness_distinguishes_chart_reception_from_quote_freshness(workspace):
    _page, language = workspace
    now = datetime(2026, 12, 14, 12, 15, tzinfo=UTC)
    row = ScannerReadiness(
        "US Tech 100", "restricted", None, 25, 24,
        blockers=("execution_cost_input_missing",),
        price_state="reference_reception_stale", reference_received_at_utc=now,
    )
    label = _scanner_reason(row, language)
    assert "Graphique de référence sans mise à jour" in label
    assert "Dernière réception du graphique" in label
    assert "Coûts d’exécution indisponibles" in label
    assert "Cotation de référence périmée" not in label


def test_scanner_readiness_translates_multiple_blockers_with_the_main_state(workspace):
    _page, language = workspace
    evaluated = ScannerReadiness(
        "France 40", "data_discontinuous", None, 25, 24,
        blockers=("execution_cost_input_missing", "missing_context", "missing_market_risk"),
        side=SignalSide.SELL,
    )
    reference = ScannerReadiness("US Tech 100", "reference_missing", None, 25, 24)
    assert _scanner_reason(evaluated, language).split(" · ") == [
        "France 40", "Signal de vente détecté", "Bougies manquantes dans la série",
        "Coûts d’exécution indisponibles",
        "Contexte du marché indisponible", "Risque de marché non évalué",
    ]
    assert "Fiche de référence absente du catalogue chargé" in _scanner_reason(reference, language)
    language.set_locale("en_US")
    assert "Market risk unavailable" in _scanner_reason(evaluated, language)
    assert "Buy signal detected" in _scanner_reason(
        replace(evaluated, side=SignalSide.BUY), language,
    )
    assert "Reference market missing from the loaded catalogue" in _scanner_reason(
        reference, language,
    )


def test_scanner_readiness_colors_each_check_and_escapes_market_text(workspace):
    page, language = workspace
    restricted = ScannerReadiness(
        "Or <Spot>", "restricted", None, 36, 24,
        blockers=("execution_cost_input_missing", "missing_context", "missing_market_risk"),
        price_state="quote_stale", side=SignalSide.BUY, ranking_score=Decimal("67.65"),
    )
    warming = ScannerReadiness("France 40", "warming_up", None, 5, 24)
    lines = tuple(
        _scanner_status(row, language, candidate_threshold=Decimal(75))
        for row in (restricted, warming)
    )
    page.set_scanner_readiness(lines)
    html = page.findChild(QtWidgets.QLabel, "workspaceScannerReadiness").text()
    assert "Or &lt;Spot&gt;" in html and "Or <Spot>" not in html
    assert 'color:#7be0b6">Signal d’achat détecté' in html
    assert 'color:#f8cb82">Cotation de référence périmée' in html
    for label in ("Coûts d’exécution indisponibles", "Contexte du marché indisponible",
                  "Risque de marché non évalué"):
        assert f'color:#ff9da1">{label}' in html
    assert "#93caff" in html and "5/24 bougies M1 clôturées" in html
    assert "seuil" in html and "67" in html and "75" in html


def test_ledger_keeps_missed_candidates_and_closed_trades_separate(workspace):
    page, language = workspace
    page.set_status(account="IG DEMO", mode="manual")
    page.set_market(
        tendency="Mixte", upcoming="FOMC · 20 h 00", coverage="7/10 sources",
        followed=(FollowedMarketRow("fr", "France 40", "8000", "75/100", "+12/100",
                                    "Actualité alignée", "Provenance du signal"),),
    )
    page.set_ledger((
        LedgerRow("open", "France 40", "open", "Ouverte", pnl=Decimal("18"), currency="EUR"),
        LedgerRow("closed", "France 40", "closed", "Clôturée",
                  pnl=Decimal("-5.1"), currency="EUR"),
        LedgerRow("missed", "Or Spot", "missed", "Expirée", detail="Validité dépassée"),
    ), summary="Réalisé -5,10 EUR")
    index = page.followed_table.model().index(0, 0)
    page.followed_table.clicked.emit(index)
    assert "Provenance du signal" in page.findChild(
        QtWidgets.QPlainTextEdit, "workspaceDetail"
    ).toPlainText()
    page.show_ledger()
    model = page.ledger_table.model()
    assert model.rowCount() == 1
    assert model.index(0, 5).data() == "+18,00 EUR"
    page.findChild(QtWidgets.QPushButton, "workspaceLedgerClosed").click()
    assert model.index(0, 5).data() == "-5,10 EUR"
    page.findChild(QtWidgets.QPushButton, "workspaceLedgerMissed").click()
    assert model.index(0, 0).data() == "Or Spot"
    assert page.ledger_table.isColumnHidden(5)
    page.ledger_table.clicked.emit(model.index(0, 0))
    assert "Validité dépassée" in page.findChild(
        QtWidgets.QPlainTextEdit, "workspaceDetail"
    ).toPlainText()
    language.set_locale("en_US")
    assert page.tabs.tabText(0) == "Opportunities"
