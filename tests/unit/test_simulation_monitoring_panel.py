from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.projections.dashboard_projection import (
    build_paper_dashboard_projection,
)
from trading_ig_assistant.app.projections.research_dashboard import (
    PositionReviewVM,
    ProposalWatchVM,
    RecentDecisionVM,
    ResearchDashboardVM,
)
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.positions import PaperPosition
from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit
from trading_ig_assistant.domain.risk import RiskExposureFacts
from trading_ig_assistant.services.paper_session import LOCAL_PAPER_ACCOUNT, PaperPositionSnapshot
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.models.scanner_ticket_status import ScannerTicketStatus
from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
FRANCE = "IX.D.CAC.IMF.IP"
GERMANY = "IX.D.DAX.IMF.IP"


@pytest.fixture
def monitoring():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    page = DashboardPage(language)
    panel = page.simulation_monitoring
    page.tabs.setCurrentWidget(panel)
    page.resize(1020, 700)
    page.show()
    app.processEvents()
    yield page, panel, language
    page.close()
    language.close()
    app.processEvents()


def _proposal(
    proposal_id: str,
    *,
    created: datetime = NOW - timedelta(minutes=10),
    instrument: str = FRANCE,
    strategy: str = "breakout",
    state: str = "detected",
) -> ProposalWatchVM:
    return ProposalWatchVM(
        proposal_id=proposal_id,
        instrument_id=instrument,
        strategy_id=strategy,
        state=state,
        created_at_utc=created,
        updated_at_utc=created,
        expires_at_utc=created + timedelta(minutes=15),
        reason_codes=("PROPOSAL_DETECTED",),
    )


def _decision(
    proposal: ProposalWatchVM,
    state: str,
    reason: str,
    *,
    occurred: datetime | None = None,
) -> RecentDecisionVM:
    return RecentDecisionVM(
        decision_id=f"{proposal.proposal_id}:{state}",
        proposal_id=proposal.proposal_id,
        decision=state,
        occurred_at_utc=occurred or proposal.created_at_utc,
        reason_codes=(reason,),
    )


def _ids(table: QtWidgets.QTableView) -> list[str]:
    model = table.model()
    return [model.data(model.index(row, 0), QtCore.Qt.UserRole) for row in range(model.rowCount())]


def _cell_texts(table: QtWidgets.QTableView, row: int) -> list[str]:
    model = table.model()
    return [str(model.data(model.index(row, column))) for column in range(model.columnCount())]


def _select(table: QtWidgets.QTableView, row: int) -> None:
    table.setCurrentIndex(table.model().index(row, 0))
    table.selectRow(row)


def test_prepared_tickets_show_four_rows_and_preserve_selection_by_contract(monitoring):
    page, panel, _ = monitoring
    ready = ScannerTicketStatus(
        FRANCE, "France", "buy", "ready", "", None, NOW + timedelta(minutes=5), False,
    )
    blocked = replace(ready, epic="BLOCKED", instrument="Blocked", state="blocked")
    waiting = replace(
        ready, epic="WAITING", instrument="Early", state="waiting",
        hold_until_utc=NOW + timedelta(minutes=10),
    )
    later = replace(
        waiting, epic="LATER", instrument="Late", hold_until_utc=NOW + timedelta(minutes=30),
    )
    unknown = replace(waiting, epic="UNKNOWN", instrument="Unknown", hold_until_utc=None)
    page.set_scanner_tickets((blocked, later, waiting, ready, unknown))
    table = panel.scanner_ticket_table
    assert _ids(table) == [FRANCE, "WAITING", "LATER", "UNKNOWN", "BLOCKED"]
    assert table.height() == (
        table.horizontalHeader().height() + 4 * table.verticalHeader().defaultSectionSize() + 2
    )
    _select(table, 2)
    page.set_scanner_tickets((
        blocked, replace(later, hold_until_utc=NOW + timedelta(minutes=1)),
        waiting, ready, unknown,
    ))
    assert _ids(table) == [FRANCE, "LATER", "WAITING", "UNKNOWN", "BLOCKED"]
    assert table.currentIndex().data(QtCore.Qt.UserRole) == "LATER"


def test_linked_scanner_proposal_shows_its_actual_risk_review_and_source(monitoring):
    page, panel, language = monitoring
    proposal = replace(
        _proposal("local-proposal-linked", state="blocked"),
        signal_id="scanner-breakout-001",
        scanner_origin=True,
    )
    audit = ProposalRiskAudit(
        currency="EUR",
        budget=Decimal("15"),
        estimated_loss=Decimal("3.5"),
        exposure=RiskExposureFacts(2, 2, 0, 1),
    )
    blocked = replace(
        _decision(proposal, "blocked", "global_exposure_limit"), risk_audit=audit
    )
    detected = _decision(proposal, "detected", "LOCAL_SIMULATION_PROPOSAL_DETECTED")
    snapshot = ResearchDashboardVM(NOW, (proposal,), (), (blocked, detected))
    page.set_research_snapshot(snapshot)

    detail = panel.detail_text.toPlainText()
    assert "Signal d’origine scanner-breakout-001" in detail
    assert "Plafond global atteint" in detail
    assert "Perte estimée 3,50 EUR · Budget 15,00 EUR" in detail
    assert "Positions au contrôle 2/2 · Marché 0/1" in detail

    language.set_locale("en_US")
    page.retranslate_ui()
    assert "Source signal scanner-breakout-001" in panel.detail_text.toPlainText()
    assert "Positions at review 2/2" in panel.detail_text.toPlainText()


def test_monitoring_tracks_the_same_proposal_with_complete_history_and_translates(monitoring):
    page, panel, language = monitoring
    original = _proposal("local-proposal-refused")
    detected = _decision(original, "detected", "PROPOSAL_DETECTED")
    snapshot = ResearchDashboardVM(NOW, (original,), (), (detected,))
    page.set_research_snapshot(snapshot)
    assert _ids(panel.proposal_table) == [original.proposal_id]

    _select(panel.proposal_table, 0)
    assert "Détectée" in panel.detail_text.toPlainText()
    waiting = _decision(original, "watching", "WAITING_CONFIRMATION")
    qualified = _decision(original, "qualified", "PROPOSAL_QUALIFIED")
    blocked = replace(
        original,
        state="blocked",
        updated_at_utc=NOW - timedelta(minutes=9),
        reason_codes=("global_exposure_limit",),
    )
    refused = _decision(
        blocked, "blocked", "global_exposure_limit", occurred=blocked.updated_at_utc
    )
    other = _proposal(
        "local-proposal-expired", state="expired", instrument=GERMANY, strategy="pullback"
    )
    page.set_research_snapshot(
        replace(
            snapshot,
            proposals=(other, blocked),
            decisions=(refused, qualified, waiting, detected),
        )
    )

    table = panel.proposal_table
    assert _ids(table).count(original.proposal_id) == 1
    assert table.currentIndex().data(QtCore.Qt.UserRole) == original.proposal_id
    detail = panel.detail_text.toPlainText()
    assert detail.index("Détectée") < detail.index("Plafond global atteint")
    assert "WAITING_CONFIRMATION" in detail
    assert "PROPOSAL_QUALIFIED" in detail
    assert "global_exposure_limit" in detail
    assert "2/2" not in detail
    assert "Qualifiées 1" in panel.summary_label.text()

    language.set_locale("en_US")
    page.retranslate_ui()
    assert page.tabs.tabText(page.tabs.currentIndex()) == "Simulation monitoring"
    assert "Global position limit reached" in panel.detail_text.toPlainText()

    panel.status_filter.setCurrentIndex(panel.status_filter.findData("refused"))
    assert _ids(table) == [original.proposal_id]
    panel.status_filter.setCurrentIndex(panel.status_filter.findData("all"))
    panel.instrument_filter.setCurrentIndex(panel.instrument_filter.findData(GERMANY))
    assert _ids(table) == [other.proposal_id]
    panel.strategy_filter.setCurrentIndex(panel.strategy_filter.findData("breakout"))
    assert _ids(table) == []

    page.set_research_snapshot(None)
    assert _ids(table) == []
    assert "global_exposure_limit" not in panel.detail_text.toPlainText()
    assert not panel.findChildren(QtWidgets.QPushButton)


def _paper_position(position_id: str, *, price: str) -> PaperPositionSnapshot:
    position = PaperPosition(
        position_id=position_id,
        intent_id=f"order-{position_id}",
        account=LOCAL_PAPER_ACCOUNT,
        product_id=FRANCE,
        underlying_id="FRANCE_40",
        direction=OrderDirection.BUY,
        quantity=Decimal("0.5"),
        entry_price=Decimal(price),
        current_stop=Decimal("7900"),
        target=Decimal("9000"),
        knockout=None,
        opened_at_utc=NOW - timedelta(minutes=8),
        opening_fee=Decimal("0.20"),
        entry_slippage=Decimal("0.1"),
        currency="EUR",
        price_provenance="fixture",
        fill_model_version="paper-fill-v1",
    )
    return PaperPositionSnapshot(position, Decimal(price), Decimal("0.37"))


def test_monitoring_links_position_by_id_and_filters_proposals_by_period(monitoring):
    page, panel, _language = monitoring
    execution = _proposal("local-proposal-executed", state="executed")
    old = _proposal("local-proposal-old", created=NOW - timedelta(days=8), state="expired")
    correlated = PositionReviewVM(
        "position-linked",
        execution.proposal_id,
        FRANCE,
        "executed",
        NOW,
        order_intent_id="order-position-linked",
    )
    fill = replace(
        _decision(execution, "executed", "SIMULATION_EXECUTED"),
        position_id=correlated.position_id,
    )
    page.set_research_snapshot(ResearchDashboardVM(NOW, (execution, old), (correlated,), (fill,)))
    page.set_snapshot(
        build_paper_dashboard_projection(
            generation_id=0,
            positions=(
                _paper_position("position-same-epic", price="8111"),
                _paper_position(correlated.position_id, price="8421"),
            ),
            events=(),
            generated_at_utc=NOW,
        )
    )

    table = panel.position_table
    linked_row = _ids(table).index(correlated.position_id)
    values = " ".join(_cell_texts(table, linked_row))
    assert "8421" in values
    assert "8111" not in values
    _select(table, linked_row)
    assert panel.proposal_table.currentIndex().data(QtCore.Qt.UserRole) == execution.proposal_id
    assert "SIMULATION_EXECUTED" in panel.detail_text.toPlainText()

    page.set_research_snapshot(
        ResearchDashboardVM(
            NOW,
            (execution, old),
            (replace(correlated, order_intent_id="order-other"),),
            (fill,),
        )
    )
    linked_row = _ids(table).index(correlated.position_id)
    assert "8421" not in " ".join(_cell_texts(table, linked_row))

    assert set(_ids(panel.proposal_table)) == {execution.proposal_id, old.proposal_id}
    panel.period_filter.setCurrentIndex(panel.period_filter.findData("7d"))
    assert _ids(panel.proposal_table) == [execution.proposal_id]
