from dataclasses import replace
from decimal import Decimal

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.trading_workspace import (
    FollowedMarketRow,
    LedgerRow,
    OpportunityRow,
    TradingWorkspace,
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
