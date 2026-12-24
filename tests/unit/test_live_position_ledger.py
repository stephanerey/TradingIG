"""Qt checks for open IG positions using local marks only."""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import DemoPosition
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.trading_workflow import WorkspaceLedger
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.positions_page import PositionsPage
from trading_ig_assistant.ui.pages.trading_workspace import LedgerRow, TradingWorkspace
from trading_ig_assistant.ui.pages.trading_workspace_presenter import open_position_rows
from trading_ig_assistant.ui.theme import ThemeManager

NOW = datetime(2026, 12, 18, 14, 12, 8, tzinfo=UTC)


def _gold():
    return LedgerRow(
        "gold", "Or Spot", "open", "Ouverte", side="SELL", quantity=D("0.1"),
        entry=D("3636.86"), stop=D("3639.94"), limit=D("3632.79"), currency="USD",
        is_barrier=False, exit_price=D("3637.96"), pnl=D("-0.11"), pnl_estimate=True,
        observed_utc=NOW, can_manage=True, detail="Vente sur signal de tendance.",
    )


@pytest.fixture
def view():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    old_palette, old_sheet = app.palette(), app.styleSheet()
    ThemeManager().apply(app)
    language = LanguageManager("fr_FR")
    workspace = TradingWorkspace(language)
    workspace.set_status(mode="automatic", account="IG DÉMO", scope="demo")
    page = PositionsPage(language, workspace=workspace)
    page.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    page.setObjectName("AppShell")
    page.resize(1060, 536)
    page.show()
    try:
        yield app, language, workspace, page
    finally:
        page.close()
        workspace.close()
        language.close()
        app.processEvents()
        app.setStyleSheet(old_sheet)
        app.setPalette(old_palette)


def test_open_positions_track_marks_and_preserve_selection_without_actions(view):
    app, _, workspace, page = view
    sent = []
    workspace.close_requested.connect(sent.append)
    workspace.stop_requested.connect(sent.append)
    ledger = page.ledger_open
    position = _gold()
    workspace.set_ledger((position,))
    ledger.table.selectRow(0)
    app.processEvents()
    assert ledger.model.rows[0].values == (
        "Or Spot · USD", "Vente", "0,10", "3636,86", "3637,96 ASK", "≈ -0,11 USD",
        "3639,94", "3632,79", "Sans objet", "15:12:08", "Estimée",
    )
    assert position.detail in ledger.detail.toPlainText()
    assert "≈ -0,11 USD" in ledger.basket.text()
    # Windows offscreen Qt has no font engine. Check actual widths on the native driver.
    if app.platformName() == "windows":
        assert ledger.table.horizontalScrollBar().maximum() == 0
    before = ledger.table.horizontalHeader().saveState()
    loss = ledger.model.index(0, 5).data(QtCore.Qt.ForegroundRole)
    reloads = []
    workspace.ledger_changed.connect(lambda: reloads.append("full refresh"))
    workspace.set_position_marks((replace(
        position, pnl=D("0.102"), exit_price=D("3635.84"), observed_utc=NOW + timedelta(seconds=1),
    ),))
    app.processEvents()
    assert not reloads
    assert ledger.model.index(0, 4).data() == "3635,84 ASK"
    assert ledger.model.index(0, 5).data() == "≈ +0,10 USD"
    assert ledger.model.index(0, 9).data() == "15:12:09"
    assert ledger.model.index(0, 5).data(QtCore.Qt.ForegroundRole) != loss
    assert "≈ +0,10 USD" in ledger.basket.text()
    assert ledger.table.horizontalHeader().saveState() == before
    assert ledger._selected_key() == position.id
    assert ledger.exit_position.isVisible() and ledger.adjust.isVisible()
    workspace.set_position_marks((replace(
        position, pnl=None, exit_price=None, mark_status="Cours périmé",
    ),))
    assert ledger.model.index(0, 5).data() == "—"
    assert "0/1" in ledger.basket.text() and "USD" not in ledger.basket.text()
    assert ledger._selected_key() == position.id
    workspace.set_ledger((), summary="Relevé IG")
    workspace.set_position_marks((position,))  # late quote after the broker reported a closure
    app.processEvents()
    assert ledger.model.rowCount() == 0
    assert ledger._selected_key() is None
    assert not ledger.exit_position.isVisible() and not ledger.adjust.isVisible()
    assert ledger.basket.isHidden() and not ledger.basket.text()
    assert not sent


def test_open_positions_show_partial_totals_per_currency_and_known_knock_out(view):
    app, language, workspace, page = view
    ledger = page.ledger_open
    gold = _gold()
    barrier = replace(
        gold, id="barrier", label="France 40 Barrières", side="BUY", quantity=D("0.5"),
        currency="EUR", entry=D("105.21"), exit_price=D("110.71"), is_barrier=True,
        stop=D("95.60"), limit=D("126"), knock_out=D("7985"), pnl=D("2.75"),
    )
    waiting = replace(
        gold, id="other", label="US Tech 100", exit_price=None, pnl=None,
        observed_utc=None, mark_status="Cours périmé",
    )
    workspace.set_ledger((gold, barrier, waiting, replace(gold, group="closed", id="past")))
    app.processEvents()
    assert ledger.model.rowCount() == 3
    assert ledger.model.index(1, 4).data() == "110,71 BID"
    assert ledger.model.index(1, 8).data() == "7985,00"
    assert ledger.model.index(2, 4).data() == ledger.model.index(2, 5).data() == "—"
    assert ledger.model.index(2, 10).data() == "Cours périmé"
    assert "2/3" in ledger.basket.text() and "partiel" in ledger.basket.text()
    assert "≈ +2,75 EUR" in ledger.basket.text() and "≈ -0,11 USD" in ledger.basket.text()
    if app.platformName() == "windows":
        assert ledger.table.horizontalScrollBar().maximum() == 0
    ledger.table.selectRow(0)
    workspace.set_ledger((replace(barrier, knock_out=None), gold, replace(gold, id="other")))
    assert ledger._selected_key() == gold.id
    assert ledger.model.index(0, 8).data() == "Inconnu"
    assert "≈ -0,22 USD" in ledger.basket.text() and "3/3" in ledger.basket.text()
    language.set_locale("en_US")
    page.retranslate_ui()
    assert ledger.model.index(0, 8).data() == "Unknown"
    assert ledger.model.index(1, 5).data() == "≈ -0.11 USD"
    assert "3/3 positions valued" in ledger.basket.text()


def test_short_gold_mark_uses_current_offer_with_verified_point_value(view):
    app, language, workspace, page = view
    gold = DemoPosition(
        "gold", "test", "CS.D.CFEGOLD.CEF.IP", OrderDirection.SELL, D("0.1"), "USD",
        D("3636.86"), D("3639.94"), D("3632.79"), False, False, "COMMODITIES", D("1"),
        "TRADEABLE",
    )
    ledger = WorkspaceLedger((gold,), (), None, position_point_values=(("gold", D(1)),))

    def marks(now, bid, offer, observed):
        return open_position_rows(
            ledger, None, language, False, now, {},
            {"gold": DemoQuote(D(bid), D(offer), observed, observed)}, None,
        )

    model = page.ledger_open.model
    workspace.set_ledger(marks(NOW, "3636.86", "3637.96", NOW))
    assert "Stop -0,31 USD · Limite +0,41 USD" in model.rows[0].detail
    for delta, bid, offer, result in [
        (0, "3636.86", "3637.96", "≈ -0,11 USD"),
        (1, "3634.74", "3635.84", "≈ +0,10 USD"),
    ]:
        when = NOW + timedelta(seconds=delta)
        workspace.set_position_marks(marks(when, bid, offer, when))
        app.processEvents()
        assert model.index(0, 4).data() == offer.replace(".", ",") + " ASK"
        assert model.index(0, 5).data() == result
        assert result in page.ledger_open.basket.text()
        destination = os.getenv("TRADINGIG_REVIEW_PROOF_DIR")
        if destination and app.platformName() == "windows":
            output = Path(destination)
            output.mkdir(exist_ok=True, parents=True)
            assert page.grab().save(str(output / f"or-tick-{delta}.png"))
    workspace.set_position_marks(marks(NOW + timedelta(minutes=5), "3634.74", "3635.84", NOW))
    assert model.index(0, 4).data() == model.index(0, 5).data() == "—"
    assert model.index(0, 10).data() == "Cours à vérifier"
