"""Production order-entry projections with no network or order dispatch."""

import os
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets
from test_manual_demo_execution import Clock, FakeDemoBroker
from test_manual_demo_panel import _active_account
from test_manual_multi_contract import _ACCOUNT, _NOW, _Gateway
from test_workspace_cfd_price_scope import (
    FAVOURITES,
    GOLD,
    _conversion_tick,
    _restore,
    _tick,
    feed,
)

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    IGManualDemoAdapter,
    IGManualLiveAdapter,
    VerifiedCfdContract,
    cash_cfd_terms_from_market_details,
)
from trading_ig_assistant.app import qt_manual_demo_controller
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.barrier_demo import DemoBarrierObservation
from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.order_ticket import manual_contract, preview_order
from trading_ig_assistant.app.qt_manual_demo_controller import (
    ManualDemoConfirmation,
    ManualDemoController,
    ManualDemoSubmissionStatus,
)
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_plans import MarketQuote
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import (
    DemoQuote,
    ManualDemoExecution,
    preview_pilot_cfd_amount,
)
from trading_ig_assistant.services.portfolio_exposure import pilot_notional
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
from trading_ig_assistant.ui.pages.order_ticket import OrderTicket
from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager

cfd_feed = feed
NOW = datetime(2026, 12, 17, 7, 42, tzinfo=UTC)
QUOTE = DemoQuote(D("8099.4"), D("8100.5"), NOW, NOW)
BARRIER = DemoBarrierObservation(
    "FIXTURE.KO", "fixture", "CALL", False, "MAR-27", "TRADEABLE",
    D("7900"), "EUR", D(1), D(153), NOW, NOW, True,
)


def test_characterize_existing_ticket_services_and_price_ages():
    assert PILOT_EPIC == "IX.D.CAC.IMF.IP"
    assert preview_pilot_cfd_amount("0,5", "30") == D("15")
    assert preview_pilot_cfd_amount("0.50", "60.25") == D("30.125")
    assert preview_pilot_cfd_amount("0.6", "30") is None
    assert preview_pilot_cfd_amount("0.5", "") is None
    assert pilot_notional(D("0.5"), QUOTE.offer) == D("4050.25")
    assert QUOTE.spread_at(NOW) == D("1.1")
    assert QUOTE.spread_at(NOW + timedelta(seconds=31)) is None


@pytest.mark.parametrize("side", ("CALL", "PUT"))
def test_characterize_existing_barrier_purchase(side):
    observation = replace(BARRIER, exposure=side)
    assert observation.estimate(quantity=D(2), target=D(193), now=NOW) == (D(306), D(80))
    assert observation.estimate(
        quantity=D(2), target=D(193), now=NOW + timedelta(seconds=31)
    ) is None

ROW = ProductRowVM(
    PILOT_EPIC, "France 40 au comptant", "cash_or_dfb", "unknown", "indices", "TRADEABLE",
    "EUR", QUOTE.bid, QUOTE.offer, None, None,
    DataProvenance("ig-lightstreamer", NOW, NOW, "fixture", Availability.READY),
    expiry="-", exact_identity=True, min_size=D("0.5"), point_value=D(1),
)


class _Manual(ManualDemoController):
    """No adapter or broker, even when testing the confirmation signal."""

    def __init__(self):
        QtCore.QObject.__init__(self)
        self.calls = []
        self.prepared = []
        self.cancellations = []
        self.confirmations = []
        self.enabled = True

    @property
    def workspace_managed(self):
        return True

    def publish_current(self):
        self.context_changed.emit("fixture" if self.enabled else None)
        self.environment_changed.emit(IGEnvironment.DEMO)
        self.openings_blocked_changed.emit(not self.enabled)
        self.reconciliation_required_changed.emit(not self.enabled)
        self.busy_changed.emit(False)

    def refresh_if_unchecked(self):
        self.calls.append("check")

    def prepare_open(self, *args):
        self.prepared.append(("market", *args))

    def prepare_pending(self, *args):
        self.prepared.append(("pending", *args))

    def confirm(self, ticket_id):
        self.confirmations.append(ticket_id)

    def cancel_confirmation(self, ticket_id):
        self.cancellations.append(ticket_id)


def _select(panel, row=ROW, *, generation=1, **kwargs):
    panel.set_contract(
        row, generation=generation, environment="DEMO", account_ref="fixture",
        account_label="TE…ST", order_account_ref="fixture-order", pilot_quote=QUOTE,
        **kwargs,
    )


@pytest.fixture
def ui():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager()
    manual = _Manual()
    ticket = OrderTicket(language, manual, lambda: NOW)
    ticket.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    palette, stylesheet = app.palette(), app.styleSheet()
    ThemeManager().apply(app)
    ticket.resize(442, 628)
    ticket.show()
    app.processEvents()
    yield app, manual, ticket
    ticket.close()
    ticket.deleteLater()
    language.close()
    app.processEvents()
    app.setStyleSheet(stylesheet)
    app.setPalette(palette)
    assert manual.confirmations == []


def _capture(app, ticket, name):
    app.processEvents()
    app.processEvents()
    assert ticket.scroll.horizontalScrollBar().maximum() == 0
    if ticket.form.isVisible():
        assert ticket.tabs.isVisible()
        for index in range(ticket.tabs.count()):
            if ticket.tabs.isTabVisible(index):
                assert ticket.tabs.rect().contains(ticket.tabs.tabRect(index))
    if output := os.getenv("TRADINGIG_TICKET_PROOF"):
        assert ticket.grab().save(str(Path(output) / name))


@pytest.mark.parametrize(
    ("direction", "order_type", "level", "expected_stop", "expected_target"),
    (
        ("BUY", None, "", "8070.5", "8160.5"),
        ("SELL", None, "", "8129.4", "8039.4"),
        ("BUY", "LIMIT", "8095,5", "8065.5", "8155.5"),
        ("SELL", "LIMIT", "8101", "8131", "8041"),
        ("BUY", "STOP", "8102", "8072", "8162"),
        ("SELL", "STOP", "8097", "8127", "8037"),
    ),
)
def test_projection_matches_manual_distances(direction, order_type, level,
                                             expected_stop, expected_target):
    values = preview_order(
        ROW, QUOTE, NOW, direction=direction, order_type=order_type, level=level,
        size="0,5", stop="30", limit="60",
    )
    assert values.reason is None
    assert values.gross_loss == preview_pilot_cfd_amount("0,5", "30")
    assert values.gross_gain == preview_pilot_cfd_amount("0,5", "60")
    assert values.reward_risk == 2
    assert values.stop_level == D(expected_stop)
    assert values.limit_level == D(expected_target)
    assert values.spread_cost == D("0.55")
    assert values.slippage_reserve == D("0.50")


def test_outdated_preview_keeps_only_distance_based_numbers():
    values = preview_order(
        ROW, QUOTE, NOW + timedelta(seconds=31), direction="SELL",
        size="0,5", stop="30", limit="",
    )
    assert values.reason == "quote"
    assert values.gross_loss == D("15")
    assert values.gross_gain is values.entry is values.spread_cost is values.stop_level is None
    assert values.notional is values.reward_risk is None


def test_workspace_cfd_draft_uses_pilot_only_and_null_fees(ui):
    app, manual, ticket = ui
    changes = []
    ticket.manual_tool_open.connect(changes.append)
    _select(ticket)
    assert manual.calls == changes == []
    ticket.prepare_ticket.click()
    assert not ticket.dirty and changes == [True]
    assert manual.calls == ["check"] and not ticket.review.isEnabled()
    ticket.buy.click()
    ticket.quantity.setText("0,5")
    assert ticket.dirty and not ticket.review.isEnabled()
    ticket.stop.setText("30")
    assert ticket.review.isEnabled() and "Gain brut à la limite —" in ticket.outcome.text()
    assert "15,00 EUR" in ticket.outcome.text()
    ticket.limit.setText("60")
    assert "30,00 EUR" in ticket.outcome.text()
    assert "8070,5" in ticket.levels.text()
    assert "8160,5" in ticket.levels.text()
    assert "non chiffrés" in ticket.costs.text() and "net" not in ticket.outcome.text()
    assert "knock" not in ticket.costs.text().lower()
    assert manual.prepared == []
    _capture(app, ticket, "ticket-cfd.png")
    _select(ticket)
    assert ticket.stop.text() == "30" and ticket.limit.text() == "60"
    ticket.review.click()
    assert manual.prepared == [("market", PILOT_EPIC, "BUY", "0,5", "30", "60")]
    ticket.hide()
    assert changes == [True, False]


def test_pending_switch_separates_trigger_from_optional_target(ui):
    app, manual, ticket = ui
    _select(ticket)
    ticket.prepare_ticket.click()
    ticket.tabs.setCurrentIndex(1)
    ticket.sell.click()
    ticket.stop.setText("30")
    ticket.level.setText("8080")
    assert not ticket.review.isEnabled()
    ticket.order_type.setCurrentIndex(1)
    assert ticket.review.isEnabled()
    ticket.expiry_enabled.setChecked(True)
    _capture(app, ticket, "ticket-differe.png")
    ticket.review.click()
    assert manual.prepared == [
        ("pending", "SELL", "0,5", "STOP", "8080", "30", "", NOW + timedelta(hours=1), PILOT_EPIC),
    ]
    ticket.tabs.setCurrentIndex(0)
    ticket.review.click()
    assert manual.prepared[-1] == ("market", PILOT_EPIC, "SELL", "0,5", "30", "")


@pytest.mark.parametrize("side", ("CALL", "PUT"))
def test_simulation_never_uses_an_underlying_price_as_premium(ui, side):
    app, manual, ticket = ui
    row = replace(
        ROW, epic=BARRIER.epic, name="France 40 Barrière", product_type="barrier",
        demo_barrier=replace(BARRIER, exposure=side), expiry=BARRIER.expiry,
    )
    _select(ticket, row, reference=ROW)
    ticket.prepare_ticket.click()
    assert not ticket.review.isVisible() and not ticket.form.isVisible()
    assert "Simulation uniquement" in ticket.barrier.title()
    ticket.barrier.quantity.setValue(2)
    ticket.barrier.target.setValue(193)
    assert ticket.dirty and "306,00 EUR" in ticket.barrier.status.text()
    assert "-306,00 EUR" in ticket.barrier.status.text()
    assert "80,00 EUR" in ticket.barrier.status.text()
    assert "153 points" in ticket.barrier.quote.text()
    assert "8100,5" in ticket.reference.text()
    if side == "CALL":
        _capture(app, ticket, "ticket-barriere.png")
    ticket.suspend_contract()
    assert ticket.dirty and not ticket.barrier.isVisible()
    _select(ticket, row, reference=ROW)
    assert ticket.dirty and ticket.barrier.isVisible() and ticket.barrier.quantity.value() == 2
    ticket.discard()
    _select(ticket, replace(row, epic="OTHER.KO"))
    assert not ticket.dirty
    ticket.prepare_ticket.click()
    assert "non attestés" in ticket.barrier.status.text()
    assert not ticket.barrier.quantity.isEnabled()
    assert manual.calls == manual.prepared == []


@pytest.mark.parametrize("change", (
    {"currency": "USD"}, {"product_type": "option"}, {"expiry": "MAR-27"},
    {"epic": "OTHER.CFD"}, {"min_size": D(1)},
))
def test_no_implicit_pilot_substitution(ui, change):
    _, manual, ticket = ui
    row = replace(ROW, **change)
    assert not manual_contract(row)
    _select(ticket, row)
    assert not ticket.prepare_ticket.isVisible()
    assert not ticket.review.isVisible()
    assert manual.prepared == []


def _confirmation():
    return ManualDemoConfirmation(
        "fake-id", "open", "fixture-order", PILOT_EPIC, "BUY", D("0.5"), QUOTE.offer,
        D(30), None, None, D("16.05"), D(80),
    )


@pytest.mark.parametrize("reason", ("account", "disconnect", "contract", "edit", "locked"))
def test_context_change_cancels_the_prepared_ig_confirmation(ui, reason):
    app, manual, ticket = ui
    _select(ticket)
    ticket.prepare_ticket.click()
    ticket.buy.click()
    ticket.stop.setText("30")
    ticket.review.click()
    manual.confirmation_ready.emit(_confirmation())
    app.processEvents()
    dialog = ticket._confirmation
    assert dialog and dialog.defaultButton() == dialog.button(QtWidgets.QMessageBox.No)
    assert dialog.button(QtWidgets.QMessageBox.Yes).text() == "Placer un ordre"
    if reason == "account":
        _select(ticket, generation=2)
        _select(ticket, generation=1)
        assert not ticket.dirty and ticket._identity[0] == 2
    elif reason == "disconnect":
        manual.context_changed.emit(None)
        manual.context_changed.emit("next")
        assert not ticket.dirty and not ticket.review.isVisible()
    elif reason == "contract":
        _select(ticket, replace(ROW, epic="OTHER.CFD"))
    elif reason == "locked":
        manual.reconciliation_required_changed.emit(True)
    else:
        ticket.stop.setText("40")
    assert manual.cancellations == ["fake-id"]


def test_cannot_present_stale_or_unauthorized_confirmation(ui):
    _, manual, ticket = ui
    _select(ticket)
    ticket.prepare_ticket.click()
    ticket.buy.click()
    ticket.stop.setText("30")
    ticket.review.click()
    manual.confirmation_ready.emit(replace(_confirmation(), account_ref="other"))
    assert ticket._confirmation is None and manual.cancellations == ["fake-id"]
    ticket.review.click()
    _select(ticket, generation=2)
    manual.confirmation_ready.emit(_confirmation())
    assert ticket._confirmation is None and manual.cancellations == ["fake-id"] * 2
    manual.enabled = False
    manual.publish_current()
    ticket.prepare_ticket.click()
    assert not ticket.review.isVisible()
    assert manual.calls == ["check"]



def test_catalogue_loss_suspends_confirmation_without_erasing_or_rebinding_the_draft(ui):
    _, manual, ticket = ui
    _select(ticket)
    ticket.prepare_ticket.click()
    ticket.buy.click()
    ticket.stop.setText("30")
    ticket.review.click()
    manual.confirmation_ready.emit(_confirmation())
    assert ticket._confirmation is not None
    ticket.suspend_contract()
    assert manual.cancellations == ["fake-id"] and ticket._confirmation is None
    assert ticket.dirty and not ticket.review.isEnabled()
    _select(ticket, replace(ROW, expiry="MAR-27"))
    assert not ticket.review.isVisible() and ticket.dirty
    _select(ticket)
    assert ticket.stop.text() == "30" and ticket.buy.isChecked()
    assert ticket.dirty and ticket.review.isEnabled()
    assert ticket._confirmation is None and len(manual.prepared) == 1


def test_without_verified_account_currency_only_native_estimates_are_available(ui):
    _, manual, ticket = ui
    terms = VerifiedCfdContract("OTHER.CFD", "-", "INDICES", "USD", D("0.1"), D(2), D(1))
    row = replace(
        ROW, epic=terms.epic, currency="USD", cfd_terms=terms, point_value=D(2), min_size=D("0.1"),
    )
    price = MarketQuote(row.epic, D("422.1"), D("422.6"), NOW, NOW, "fixture")
    _select(ticket, row, contract_quote=price)
    ticket.prepare_ticket.click()
    ticket.sell.click()
    ticket.stop.setText("10")
    ticket.limit.setText("20")
    assert "2,00 USD" in ticket.outcome.text() and "4,00 USD" in ticket.outcome.text()
    assert "432,1" in ticket.levels.text() and "402,1" in ticket.levels.text()
    assert "EUR" not in ticket.costs.text()
    assert not ticket.tabs.isTabVisible(1) and not ticket.review.isVisible()
    _select(ticket, row, contract_quote=replace(price, epic="OTHER.EPIC"))
    assert "432,1" not in ticket.levels.text() and "2,00 USD" in ticket.outcome.text()
    ticket.review.click()
    assert manual.calls == manual.prepared == []



def test_replayed_submission_status_leaves_new_draft_intact(ui):
    _, manual, ticket = ui
    manual.submission_status_changed.emit(ManualDemoSubmissionStatus("manual_demo.submitted"))
    _select(ticket)
    ticket.prepare_ticket.click()
    ticket.sell.click()
    ticket.stop.setText("25")
    manual.publish_current()
    manual.submission_status_changed.emit(ManualDemoSubmissionStatus("manual_demo.submitted"))
    assert ticket.dirty and ticket.review.isEnabled()
    assert ticket.stop.text() == "25"


@pytest.mark.parametrize("pending", (False, True))
def test_controller_risk_review_to_default_cancel_without_writes(tmp_path, monkeypatch, pending):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store = SQLiteStore(tmp_path / "draft.sqlite3")
    store.initialize()
    journal = JournalEventRepository(store)
    broker = FakeDemoBroker(journal.list_events)
    ref = opaque_ig_account_ref(broker.account.account_id)
    active = _active_account(IGEnvironment.DEMO, broker.account.account_id)
    clock = Clock()
    runtime = SimpleNamespace(
        generation_id=1,
        active_ig_connection=active,
        manual_demo_session=lambda *_: nullcontext(broker),
        read_manual_demo_quote=lambda _: clock.quote(),
    )
    monkeypatch.setattr(
        qt_manual_demo_controller, "ManualDemoExecution",
        partial(ManualDemoExecution, now=lambda: clock.now),
    )
    controller = ManualDemoController(
        runtime, journal,
        workspace_preferences=lambda *_: AccountTradingPreferences(mode=TradingMode.MANUAL),
    )
    controller.sync_context()
    language = LanguageManager()
    panel = OrderTicket(language, controller, lambda: clock.now)
    panel.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    panel.show()

    def wait():
        for _ in range(500):
            QtTest.QTest.qWait(5)
            if not controller.busy:
                return
        raise AssertionError("manual controller still busy")

    try:
        panel.set_contract(
            ROW, generation=1, environment="DEMO", account_ref=ref,
            account_label="TE…MO", order_account_ref=ref, pilot_quote=clock.quote(),
        )
        panel.prepare_ticket.click()
        wait()
        panel.buy.click()
        panel.stop.setText("15")
        panel.limit.setText("25")
        if pending:
            panel.tabs.setCurrentIndex(1)
            panel.level.setText("7990")
        assert panel.review.isEnabled(), panel.status.text()
        panel.review.click()
        wait()
        dialog = panel._confirmation
        assert dialog, panel.status.text()
        assert "8,50 EUR" in dialog.text() and "12,50 EUR" in dialog.text()
        assert broker.account.account_id not in dialog.text()
        assert "TE…MO" in dialog.text() and ref not in dialog.text()
        assert dialog.defaultButton() == dialog.button(QtWidgets.QMessageBox.No)
        dialog.defaultButton().click()
        app.processEvents()
        assert controller._pending is None
        assert not broker.writes and not journal.list_events()
    finally:
        panel.close()
        wait()
        controller.close()
        language.close()
        app.processEvents()



def test_switch_page_keeps_draft_but_revokes_pending_and_visible_confirmation(ui):
    app, manual, ticket = ui
    stack = QtWidgets.QStackedWidget()
    stack.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    stack.addWidget(ticket)
    stack.addWidget(QtWidgets.QWidget())
    changes = []
    ticket.manual_tool_open.connect(changes.append)
    stack.show()
    try:
        _select(ticket)
        ticket.prepare_ticket.click()
        ticket.sell.click()
        ticket.stop.setText("25")
        ticket.review.click()
        old = replace(_confirmation(), direction="SELL", stop_distance=D(25))
        stack.setCurrentIndex(1)
        stack.setCurrentIndex(0)
        manual.confirmation_ready.emit(old)
        app.processEvents()
        assert ticket.dirty and ticket.sell.isChecked() and ticket.stop.text() == "25"
        assert ticket._confirmation is None and manual.cancellations == ["fake-id"]
        assert changes == [True, False]
        ticket.review.click()
        manual.confirmation_ready.emit(replace(old, ticket_id="new-id"))
        assert ticket._confirmation is not None
        stack.setCurrentIndex(1)
        stack.setCurrentIndex(0)
        app.processEvents()
        assert ticket._confirmation is None and manual.cancellations == ["fake-id", "new-id"]
        assert changes == [True, False, True, False]
        assert ticket.dirty and ticket.stop.text() == "25" and ticket.review.isEnabled()
        manual.enabled = False
        manual.publish_current()
        assert not ticket.review.isVisible() and not ticket.dirty
    finally:
        stack.removeWidget(ticket)
        ticket.setParent(None)
        stack.close()
        app.processEvents()


@pytest.mark.parametrize(("environment", "currency", "mode", "action"), [
    (IGEnvironment.DEMO, "EUR", TradingMode.AUTOMATIC, "buy"),
    (IGEnvironment.DEMO, "EUR", TradingMode.AUTOMATIC, "busy_once"),
    (IGEnvironment.LIVE, "EUR", TradingMode.AUTOMATIC, "busy_timeout"),
    (IGEnvironment.DEMO, "USD", TradingMode.AUTOMATIC, "fx"),
    (IGEnvironment.LIVE, "USD", TradingMode.AUTOMATIC, "fx_lost"),
    (IGEnvironment.LIVE, "USD", TradingMode.AUTOMATIC, "sell"),
    (IGEnvironment.DEMO, "USD", TradingMode.MANUAL, "pending"),
    (IGEnvironment.LIVE, "EUR", TradingMode.AUTOMATIC, "pending"),
    (IGEnvironment.DEMO, "EUR", TradingMode.AUTOMATIC, "revoke"),
    (IGEnvironment.LIVE, "EUR", TradingMode.MANUAL, "terms_changed"),
    (IGEnvironment.DEMO, "EUR", TradingMode.AUTOMATIC, "cancel"),
])
def test_multicontract_qt_to_in_memory_gateway(
    tmp_path, monkeypatch, environment, currency, mode, action,
):
    """Qt + session + review + real adapter, only the HTTP transport is simulated."""
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ig = _Gateway(tmp_path, environment, currency=currency, epic="CS.D.CFEGOLD.CEF.IP")
    terms = cash_cfd_terms_from_market_details(ig.market, expected_epic=ig.epic, currency=currency)
    row = replace(
        ROW, epic=ig.epic, expiry=terms.expiry, name="Or · scénario simulé", currency=currency,
        bid=ig.bid, offer=ig.offer, cfd_terms=terms, min_size=terms.minimum_size,
        point_value=terms.point_value, max_size=terms.max_size,
    )
    cross = action.startswith("fx")
    if cross:
        ig.currency = "EUR"  # account and session, market terms remain in USD
    fx = [DemoQuote(D("1.2"), D("1.201"), _NOW, _NOW)]

    def read_fx(generation, owner, account, native):
        assert generation == 11 and owner is active
        assert cross and (account, native) == ("EUR", "USD")
        return fx[0]

    active = _active_account(environment, _ACCOUNT)
    active.accounts[0] = replace(active.accounts[0], currency=ig.currency)
    active.adapter = ig.rest
    def quote(generation, owner, epic, denomination):
        assert generation == 11 and owner is active
        assert (epic, denomination) == (ig.epic, currency)
        return ig.quote()
    busy = []
    def session(owner, account):
        assert owner is active and account == _ACCOUNT
        if busy:
            busy.pop()
            raise RuntimeError("manual_demo.error.busy")
        if environment is IGEnvironment.LIVE:
            return nullcontext(IGManualLiveAdapter(ig.rest, account, authorize=lambda: True))
        return nullcontext(IGManualDemoAdapter(ig.rest, account))

    runtime = SimpleNamespace(
        generation_id=11, active_ig_connection=active, manual_live_enabled=True,
        manual_demo_session=session, manual_live_session=session, read_manual_cfd_quote=quote,
        read_cfd_fx_quote=read_fx,
        read_manual_live_quote=lambda _: None, read_manual_demo_quote=lambda _: None,
    )
    monkeypatch.setattr(
        qt_manual_demo_controller, "ManualDemoExecution",
        partial(ManualDemoExecution, now=lambda: _NOW, sleep=lambda _delay: None),
    )
    settings = [AccountTradingPreferences(mode=mode, approved_strategies=("breakout",))]
    manual = ManualDemoController(
        runtime, ig.journal, workspace_preferences=lambda *_: settings[0],
        cfd_fee_reader=lambda: None if action == "fx" else D("0.10"),
    )
    manual.sync_context()
    manual.set_catalogue(CatalogueVM(11, None, (ROW, row), Availability.READY, _NOW))
    language = LanguageManager()
    panel = OrderTicket(language, manual, lambda: _NOW)
    panel.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    palette, stylesheet = app.palette(), app.styleSheet()
    ThemeManager().apply(app)
    panel.resize(454, 820)
    panel.show()

    def wait():
        for _ in range(500):
            QtTest.QTest.qWait(5)
            if not manual.busy:
                return
        raise AssertionError("manual controller still busy")

    try:
        ref = opaque_ig_account_ref(_ACCOUNT)
        order_ref = opaque_ig_account_ref(
            "live:" + _ACCOUNT if environment is IGEnvironment.LIVE else _ACCOUNT
        )
        panel.set_contract(
            row, generation=11, environment=environment.value.upper(), account_ref=ref,
            account_label="SI…NT", order_account_ref=order_ref, pilot_quote=QUOTE,
            exact_quote=panel.current_quotes(row, 11)[0], fx_quote=panel.current_quotes(row, 11)[1],
        )
        panel.prepare_ticket.click()
        wait()
        assert panel.tabs.isTabVisible(1)
        (panel.sell if action == "sell" else panel.buy).click()
        panel.stop.setText("6")
        panel.limit.setText("10")
        panel.quantity.setText("0,35")
        assert not panel.review.isEnabled()
        panel.quantity.setText("0,50")
        if action == "pending":
            panel.tabs.setCurrentIndex(1)
            panel.level.setText("3600")
        assert panel.review.isVisible() and panel.review.isEnabled(), panel.status.text()
        assert f"7,50 {currency}" in panel.outcome.text()
        if cross:
            assert "6,30 EUR" in panel.outcome.text()
            assert "0,80 %" in panel.outcome.text()
        if action in ("buy", "sell", "pending", "fx"):
            _capture(app, panel, f"manuel-{environment.value}-{action}.png")
        panel.review.click()
        wait()
        dialog = panel._confirmation
        assert dialog, (panel.status.text(), manual._status_key)
        assert ig.epic in dialog.text() and PILOT_EPIC not in dialog.text()
        if cross:
            assert "EUR/USD" in dialog.text() and "0,80 %" in dialog.text()
            assert "EUR" in dialog.text() and "DFB · USD" in dialog.text()
            if action == "fx":
                assert "6,30 EUR" in dialog.text()
                if folder := os.getenv("TRADINGIG_TICKET_PROOF"):
                    assert dialog.grab().save(str(Path(folder) / "confirmation-fx.png"))
        else:
            assert f"12,50 {currency}" in dialog.text()
        assert _ACCOUNT not in dialog.text()
        assert dialog.defaultButton() == dialog.button(QtWidgets.QMessageBox.No)
        assert not ig.writes
        if action == "busy_once":
            busy.append(True)
        if action == "busy_timeout":
            busy.extend([True] * 21)
        if action == "fx_lost":
            fx[0] = None
        if action == "revoke":
            settings[0] = AccountTradingPreferences()
        if action == "terms_changed":
            ig.market["instrument"]["valueOfOnePip"] = f"{currency} 3"
        button = QtWidgets.QMessageBox.No if action == "cancel" else QtWidgets.QMessageBox.Yes
        dialog.button(button).click()
        wait()
        if action == "busy_timeout":
            assert not ig.writes and not ig.journal.list_events()
            assert manual._submission_status.reason_key == "manual_demo.error.busy"
            return
        if action == "fx_lost":
            assert not ig.writes
            assert ig.journal.list_events()[-1].event_type == "ig_live_cancelled"
            assert manual._submission_status.reason_key == "manual_demo.error.fx_unavailable"
            return
        if action in ("revoke", "terms_changed", "cancel"):
            assert not ig.writes and not ig.journal.list_events()
            return
        assert len(ig.writes) == 1, (panel.status.text(), manual._status_key)
        method, path, body = ig.writes[0]
        assert method == "POST"
        assert path == ("/workingorders/otc" if action == "pending" else "/positions/otc")
        assert body["epic"] == ig.epic and body["currencyCode"] == currency
        assert body["size"] == 0.5 and body["direction"] == ("SELL" if action == "sell" else "BUY")
        if action == "pending":
            assert manual._working_orders.rows[0].manageable
        else:
            assert manual._rows()[0].manageable
        assert ig.journal.list_events()[-1].payload["result"] == "confirmed"
    finally:
        panel.close()
        wait()
        manual.close()
        language.close()
        app.processEvents()
        app.setStyleSheet(stylesheet)
        app.setPalette(palette)

def test_actual_favourites_to_manual_review_in_automatic_mode(cfd_feed, tmp_path, monkeypatch):
    """Use the catalogue and PRICE transport, real workspace and review, GET-only fake IG."""
    runtime, owner, stream, details, _adapters, clock = cfd_feed
    owner.adapter._http_client.euro_terms = False
    sink, rows = _restore(cfd_feed)
    store = SQLiteStore(tmp_path / "workspace.db")
    store.initialize()
    journal = JournalEventRepository(store)
    policy = AccountTradingPreferences(
        mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",),
    )
    monkeypatch.setattr(
        qt_manual_demo_controller, "ManualDemoExecution",
        partial(ManualDemoExecution, now=lambda: clock[0], sleep=lambda _: None),
    )
    manual = ManualDemoController(runtime, journal, workspace_preferences=lambda *_: policy)
    manual.sync_context()
    language = LanguageManager()
    app = QtWidgets.QApplication.instance()
    palette, stylesheet = app.palette(), app.styleSheet()
    ThemeManager().apply(app)
    desk = DailyWorkspace(language, AppConfig(), manual)
    desk.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    desk.split.addWidget(desk.right)
    desk.resize(1090, 900)
    panel = OrderTicket(language, manual, lambda: clock[0])
    desk.install_ticket(panel)
    focused = []
    desk.contract_focused.connect(focused.append)
    desk.contract_focused.connect(details.focus_contract)
    desk.contract_focused.connect(stream.focus_contract)
    desk.show()

    def wait():
        for _ in range(500):
            QtTest.QTest.qWait(5)
            if not manual.busy:
                return
        raise AssertionError("manual controller still busy")

    try:
        header = replace(
            runtime.read_account_header(), account_id=owner.current_account_id,
            ig_environment="DEMO", product_account_type="CFD", ig_rest_status="connected",
        )
        desk.set_session(header)
        desk.set_status(account="IG DÉMO · scénario simulé", scope="demo", mode="automatic")
        labels = ("France 40", "Or Spot", "US Tech 100", "Pétrole US")
        desk.set_market(followed=tuple(
            FollowedMarketRow(epic, label)
            for epic, label in zip(FAVOURITES, labels, strict=True)
        ))
        snapshot = runtime.read_catalogue()
        desk.set_catalogue(replace(
            snapshot, rows=tuple(replace(r, expiry=None, cfd_terms=None) for r in snapshot.rows),
        ))
        manual.set_catalogue(snapshot)
        desk.set_catalogue(snapshot)
        for index, epic in enumerate(FAVOURITES):
            tick = _tick(epic, (8100, 3600, 26000, 7700)[index])
            sink.on_quote(replace(tick, raw={**tick.raw, "CURRENCY0": rows[epic].currency}))
        for index, epic in enumerate(FAVOURITES):
            desk.followed_table.selectRow(index)
            app.processEvents()
            assert focused[-1] == epic
            assert desk.selection.epic == epic
            assert desk.selection.expiry == rows[epic].expiry
            desk.details.setCurrentWidget(panel)
            desk.set_catalogue(runtime.read_catalogue())
            assert panel.prepare_ticket.isVisible(), panel.explanation.text()
            panel.prepare_ticket.click()
            wait()
            panel.buy.click()
            panel.stop.setText("6")
            panel.limit.setText("10")
            if epic == GOLD:
                assert not panel.review.isEnabled()
                assert "change IG" in panel.status.text()
                sink.on_quote(_conversion_tick())
                desk.set_pilot_quote(None, header.generation_id)
                app.processEvents()
                QtTest.QTest.qWait(20)
                if folder := os.getenv("TRADINGIG_TICKET_PROOF"):
                    assert desk.grab().save(str(Path(folder) / "favoris-automatique.png"))
            assert panel.review.isEnabled(), (epic, panel.status.text(), panel.explanation.text())
            panel.review.click()
            wait()
            dialog = panel._confirmation
            assert dialog is not None, (epic, manual._status_key, panel.status.text())
            assert epic in dialog.text()
            if rows[epic].currency == "USD":
                assert "EUR/USD" in dialog.text()
            dialog.defaultButton().click()
            app.processEvents()
            panel.discard()
        assert tuple(focused) == FAVOURITES
        desk.set_session(replace(header, account_id=None, ig_rest_status="disconnected"))
        assert focused[-1] == ""
        assert set(owner.adapter._http_client.methods) == {"GET"}
        assert not journal.list_events()
    finally:
        panel.discard()
        desk.close()
        wait()
        manual.close()
        language.close()
        app.processEvents()
        app.setStyleSheet(stylesheet)
        app.setPalette(palette)
