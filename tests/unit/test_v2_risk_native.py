"""V2 manual risk through the V1 service and real adapter, only in-memory HTTP fixtures."""

from contextlib import closing, nullcontext
from dataclasses import replace
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from PyQt5 import QtWidgets

from tests.integration.test_manual_demo_working_orders import (
    ACCOUNT,
    EXPIRY,
    MARKET,
    NOW,
    _WorkingOrdersTransport,
)
from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    IGClosedTrade,
    IGManualDemoAdapter,
)
from trading_ig_assistant.adapters.ig_rest import IGRestAdapter, IGSession
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.trading_preferences import TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import (
    DemoQuote,
    ManualDemoError,
    ManualDemoExecution,
    ManualDemoNotSentError,
)
from trading_ig_assistant.v2.dealing import Desk, Mode
from trading_ig_assistant.v2.native import ManualFacts, ManualGuard
from trading_ig_assistant.v2.risk import Account, RiskBook, Terms
from trading_ig_assistant.v2.runtime import Session


@pytest.fixture()
def demo(tmp_path):
    # Reuse the repository's offline transport and strict request contract.
    class Transport(_WorkingOrdersTransport):
        fill_during_cancel = False
        positions = ()
        lost = False

        def _mutate(self, method, path, version, body):
            if path == "/positions/otc":
                assert method == "POST" and self.session_attested
                self.session_attested = False
                key = body["dealReference"]
                pos = {
                    "dealId": "SIMULATED-MARKET",
                    "dealReference": key,
                    "direction": body["direction"],
                    "size": body["size"],
                    "currency": "EUR",
                    "level": 8001,
                    "stopLevel": 8001 - body["stopDistance"],
                    "limitLevel": 8001 + body["limitDistance"],
                    "controlledRisk": False,
                    "contractSize": 1,
                }
                self.positions = (
                    {"position": pos, "market": MARKET | {"marketStatus": "TRADEABLE"}},
                )
                self.confirmations[key] = pos | {
                    "dealStatus": "ACCEPTED",
                    "status": "OPEN",
                    "epic": PILOT_EPIC,
                    "affectedDeals": [{"dealId": pos["dealId"], "status": "OPENED"}],
                }
                return {"dealReference": key}
            prior = self.order
            acknowledgement = super()._mutate(method, path, version, body)
            if method == "POST":
                self.key = body["dealReference"]
            if method == "DELETE" and self.fill_during_cancel:
                self.positions = (
                    {
                        "position": {
                            "dealId": "SIMULATED-POSITION",
                            "dealReference": self.key,
                            "direction": prior["direction"],
                            "size": prior["orderSize"],
                            "currency": "EUR",
                            "level": prior["orderLevel"],
                            "stopLevel": prior["orderLevel"] - prior["stopDistance"],
                            "limitLevel": prior["orderLevel"] + prior["limitDistance"],
                            "controlledRisk": False,
                            "contractSize": 1,
                        },
                        "market": MARKET | {"marketStatus": "TRADEABLE"},
                    },
                )
            if self.lost:
                raise TimeoutError("transport fictif")
            return acknowledgement

        def _read(self, path, version):
            if path == "/positions":
                return {"positions": list(self.positions)}
            return super()._read(path, version)

    transport = Transport()
    rest = IGRestAdapter(IGEnvironment.DEMO, http_client=transport)
    rest._session = IGSession("synthetic-token", "synthetic-security-token", ACCOUNT)
    broker = IGManualDemoAdapter(rest, ACCOUNT)
    store = SQLiteStore(tmp_path / "demo.db")
    store.initialize()
    journal = JournalEventRepository(store)
    execution = ManualDemoExecution(
        broker,
        ACCOUNT,
        journal,
        lambda: DemoQuote(D(8000), D(8001), NOW, NOW),
        now=lambda: NOW,
        sleep=lambda _: None,
    )
    a = Account(opaque_ig_account_ref(ACCOUNT), "DEMO", "EUR", *(D(10000) for _ in range(5)))
    terms = Terms(PILOT_EPIC, 1, 1, D(".5"), D(".5"), D(".1"), 4, 4, 50, 1, 0, 0, 0, 0, 0)
    facts = ManualFacts(a, terms, "FR", D(8000), D(8001))
    path = tmp_path / "protect.sqlite"
    with closing(RiskBook(path)) as b:
        guard = ManualGuard(b, lambda _: facts, lambda: NOW)
        ticket = execution.prepare_pending(
            PILOT_EPIC, "BUY", "0,5", "STOP", "8010", "8", "24", EXPIRY
        )
        yield SimpleNamespace(
            guard=guard,
            execution=execution,
            ticket=ticket,
            transport=transport,
            b=b,
            broker=broker,
            account=a,
            journal=journal,
            now=NOW,
            path=path,
            facts=facts,
        )


def test_order_edit_reconnect_cancel_under_financial_lock(demo):
    d = demo
    q = d.guard.preview(d.ticket)
    assert q.ok and (q.risk, q.entry) == (D("4.5"), 8010)
    d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    assert d.b.observe(d.account, d.now).reserved_risk == D("4.5")
    (order,) = d.execution.working_orders()
    assert d.guard.managed(d.account, order)
    edit = d.execution.prepare_pending_edit(order.deal_id, "8012", "7")
    assert d.guard.preview(edit).ok
    d.guard.submit(d.execution, edit, openings_blocked=False)
    assert d.b.observe(d.account, d.now).reserved_risk == 4
    with closing(RiskBook(d.path)) as second:

        def disarmed(_):
            raise AssertionError("Une annulation ne doit pas nécessiter d’autorisation d’entrée")

        guard = ManualGuard(second, disarmed, lambda: d.now)
        working = d.execution.working_orders()
        assert not guard.sync(d.account, (), working, journal=d.journal)
        assert not guard.cancel_candidates(d.account, working)
        second.observe(replace(d.account, equity=9800), d.now)
        assert guard.cancel_candidates(d.account, working) == working
        cancel = d.execution.prepare_pending_cancel(order.deal_id)
        guard.submit(d.execution, cancel, openings_blocked=True)
        s = second.observe(d.account, d.now)
        assert s.openings == 0 and s.reserved_risk == 0 and "Jour" in s.locks
    writes = [r for r in d.transport.calls if r[0] != "GET"]
    assert [r[0] for r in writes] == ["POST", "PUT", "DELETE"]
    assert writes[0][3]["dealReference"] == d.ticket.ticket_id
    assert (writes[1][3]["level"], writes[1][3]["stopDistance"]) == (8012, 7)


def test_fill_while_cancelling_becomes_open_without_second_order(demo):
    d = demo
    d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    (order,) = d.execution.working_orders()
    cancel = d.execution.prepare_pending_cancel(order.deal_id)
    d.transport.fill_during_cancel = True
    positions = d.guard.submit(d.execution, cancel, openings_blocked=True)
    s = d.b.observe(d.account, d.now)
    assert s.openings == 1 and s.reserved_risk == 0 and s.open_risk == D("4.5")
    assert not d.guard.sync(d.account, positions, (), journal=d.journal)
    assert d.guard.sync(d.account, (), (), journal=d.journal)
    closed = IGClosedTrade(
        positions[0].deal_id,
        d.now,
        "synthetic",
        "EUR",
        D(-4),
        D(8010),
        D(8002),
        signed_size=D(".5"),
    )
    assert not d.guard.sync(d.account, (), (), journal=d.journal, closed=(closed,))
    assert not d.guard.sync(d.account, (), (), journal=d.journal, closed=(closed,))
    s = d.b.observe(d.account, d.now)
    assert (s.losses, s.openings, s.open_risk) == (1, 1, 0)
    assert [r[0] for r in d.transport.calls if r[0] != "GET"] == ["POST", "DELETE"]


def test_local_watch_and_last_moment_veto(demo):
    d = demo
    duplicate = replace(d.facts, idea="same", local_active=True)
    d.guard.facts = lambda _: duplicate
    assert not d.guard.preview(d.ticket).ok
    with pytest.raises(ManualDemoNotSentError):
        d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    d.guard.facts = lambda _: d.facts
    assert d.guard.preview(d.ticket).ok
    facts = iter([d.facts, duplicate])
    d.guard.facts = lambda _: next(facts)
    with pytest.raises(ManualDemoNotSentError):
        d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    assert all(r[0] == "GET" for r in d.transport.calls)
    assert d.b.observe(d.account, d.now).reserved_risk == 0
    assert d.b.commitment(d.ticket.ticket_id).state == "RELEASED"
    assert not d.execution.reconciliation_required()


def test_unknown_http_result_never_allows_automatic_resend(demo):
    d = demo
    d.transport.lost = True
    with pytest.raises((ManualDemoError, TimeoutError)):
        d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    s = d.b.observe(d.account, d.now)
    assert not s.ok and s.reserved_risk == D("4.5")
    d.transport.lost = False
    assert d.execution.reconcile()
    with closing(RiskBook(d.path)) as second:
        guard = ManualGuard(second, lambda _: d.facts, lambda: d.now)
        assert not guard.sync(d.account, (), d.execution.working_orders(), journal=d.journal)
        assert second.commitment(d.ticket.ticket_id).state == "PENDING"
        with pytest.raises(ManualDemoNotSentError):
            guard.submit(d.execution, d.ticket, openings_blocked=False)
    assert [r[0] for r in d.transport.calls if r[0] != "GET"] == ["POST"]


@pytest.fixture()
def session(demo, tmp_path):
    d = demo
    connection = SimpleNamespace(current_account_id=ACCOUNT, environment=IGEnvironment.DEMO)
    terms = d.broker.for_manual_cfd(PILOT_EPIC, currency="EUR").cfd_contract
    catalog = SimpleNamespace(
        generation_id=1,
        rows=[SimpleNamespace(epic=PILOT_EPIC, expiry="-", exact_identity=True, cfd_terms=terms)],
    )
    funds = SimpleNamespace(
        value=D(10000),
        currency="EUR",
        estimate=False,
        provenance=SimpleNamespace(received_at_utc=NOW),
    )
    header = SimpleNamespace(
        account_id=ACCOUNT,
        ig_rest_status="connected",
        ig_stream_status="live",
        generation_id=1,
        product_account_type="CFD",
        equity=funds,
        available_funds=funds,
    )
    prefs = SimpleNamespace(
        mode=TradingMode.AUTOMATIC,
        limit_kind=SimpleNamespace(value="positions"),
        max_positions=1,
    )
    config = SimpleNamespace(trading_preferences=SimpleNamespace(account=lambda *_: prefs))
    runtime = SimpleNamespace(
        active_ig_connection=connection,
        generation_id=1,
        read_account_header=lambda: header,
        read_catalogue=lambda: catalog,
        read_manual_cfd_quote=lambda *_: DemoQuote(D(8005), D(8006), NOW, NOW),
        manual_demo_session=lambda *_: nullcontext(d.broker),
    )
    s = Session(tmp_path / "session", runtime, config, None, clock=lambda: NOW)
    s.risk.close()
    s.identity = (1, "demo", opaque_ig_account_ref(ACCOUNT))
    s.connection = connection
    s.manual = d.guard
    s.risk = d.b
    s.journal = d.journal
    s.market = {PILOT_EPIC: "FR"}
    s.valid = True
    s.settings[""] = dict(day_start=D(10000), week_start=D(10000), peak=D(10000))
    s.settings[PILOT_EPIC] = dict(
        day="2026-12-10", commission_close=1, slippage=1, financing=0, conversion=0, other=0
    )
    def preparation():
        assessment = d.guard.preview(d.ticket)
        return SimpleNamespace(can_activate=assessment.ok, auto_blockers=assessment.reasons)

    s.desk = Desk(s.log, d.b, d.account, s.clock, s.snapshot, preparation=preparation)
    try:
        yield s
    finally:
        s.health.close()


def test_runtime_cannot_cancel_without_explicit_demo_activation(demo, session):
    d, s = demo, session
    d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    assert s.desk.sync(d.broker)
    s._sync_manual(d.broker)
    s._cancel_entries(s.account())
    assert len(d.execution.working_orders()) == 1
    assert [r[0] for r in d.transport.calls if r[0] != "GET"] == ["POST"]


def test_protection_only_requires_confirmed_demo_account_and_owned_exposure(demo, session):
    s = session
    assert s.desk.sync(demo.broker)
    command = ("protection_only", s.desk.scope)
    with pytest.raises(ValueError, match="Protection non confirmée"):
        s.action(command)
    s.desk.pending["owned"] = {"protected": True, "mode": "AUTO"}
    s.runtime.generation_id += 1
    assert not s.account().confirmed
    with pytest.raises(ValueError, match="Protection non confirmée"):
        s.action(command)
    assert not s.desk.protect_only
    s.runtime.generation_id -= 1
    assert s.account().confirmed
    s.action(command)
    assert s.desk.protect_only and s.desk.mode == Mode.OBSERVE
    assert not [r for r in demo.transport.calls if r[0] != "GET"]


def test_runtime_only_cancels_owned_entries_after_explicit_demo_activation(demo, session):
    d, s = demo, session
    assert s.desk.sync(d.broker)
    s._cancel_entries(s.account())
    assert not [r for r in d.transport.calls if r[0] != "GET"]
    s.action(("mode", Mode.AUTO, s.desk.scope))
    assert s.desk.mode == Mode.AUTO
    d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    assert s.desk.sync(d.broker)
    s._sync_manual(d.broker)
    assert s.desk.ready and not s.account().additional_blocks
    d.b.observe(replace(d.account, equity=9800), NOW)
    assert d.b.observe(s.account(), NOW).locks
    assert len(d.execution.working_orders()) == 1
    extra = replace(s.desk.orders[0], deal_id="EXTERNAL")
    s.desk.orders += (extra,)
    assert s.account().additional_blocks
    assert not d.guard.managed(s.account(), extra)
    assert s.desk.sync(d.broker)
    s._cancel_entries(s.account())
    assert d.execution.working_orders() == (), s.desk.reason
    assert [r[0] for r in d.transport.calls if r[0] != "GET"] == ["POST", "DELETE"]
    assert d.b.observe(s.account(), NOW).reserved_risk == 0


def test_runtime_marks_managed_and_external_positions_without_adopting_them(demo, session):
    d, s = demo, session
    t = d.execution.prepare_open(PILOT_EPIC, "BUY", "0,5", "8", "24")
    assert d.guard.preview(t).ok
    positions = d.guard.submit(d.execution, t, openings_blocked=False)
    assert s.desk.sync(d.broker)
    s._sync_manual(d.broker)
    a = s.account()
    assert not a.additional_blocks and a.exposures[0].key == t.ticket_id
    assert d.b.observe(a, NOW).open_risk == 7  # (8005 - 7993 + 1 slippage + 1 closing) * .5
    foreign = replace(positions[0], deal_id="EXTERNAL", deal_reference="MANUAL")
    s.desk.positions += (foreign,)
    a = s.account()
    assert a.exposures[1].key == "" and "externe" in a.additional_blocks[0]
    assert d.b.observe(a, NOW).open_risk == 14
    assert len(d.b.commitments(a)) == 1
    s.desk.positions = (replace(foreign, stop_level=None),)
    assert not d.b.observe(s.account(), NOW).ok
    s.desk.positions = ()
    closed = IGClosedTrade(
        positions[0].deal_id,
        NOW,
        "synthetic",
        "EUR",
        D(6),
        D(8001),
        D(8013),
        signed_size=D(".5"),
    )
    s._sync_manual(
        SimpleNamespace(closed_trades=lambda **_: SimpleNamespace(rows=(closed,), truncated=False))
    )
    assert not d.b.commitments(s.account())
    assert d.b.commitment(t.ticket_id).net == 6


def test_confirmation_projects_the_actual_budget_and_refuses_a_revised_profile(demo):
    from trading_ig_assistant.app.qt_manual_demo_controller import _confirmation
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.manual_demo_panel import ManualDemoPanel

    d = demo
    q = d.guard.preview(d.ticket)
    scope = SimpleNamespace(connection=SimpleNamespace(environment=IGEnvironment.DEMO))
    confirmation = _confirmation(d.ticket, scope, q)
    assert confirmation.estimated_loss_at_stop == q.risk
    assert confirmation.estimated_net_target_gain == q.net
    assert confirmation.budget == q.budget and confirmation.economics == q
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    panel = ManualDemoPanel(language)
    panel.set_context("synthetic")
    panel.show()
    application.processEvents()
    try:
        panel.show_ticket(confirmation)
        dialog = panel._confirmation
        assert dialog.defaultButton() == dialog.button(QtWidgets.QMessageBox.No)
        assert "Gain / risque net" in dialog.text()
        assert q.profile_version[:10] in dialog.detailedText()
        dialog.button(QtWidgets.QMessageBox.No).click()
    finally:
        panel.close()
        language.close()
        application.processEvents()
    old = d.b.get_profile(d.account)
    d.b.save_profile(d.account, replace(old, max_openings_daily=3), NOW)
    with pytest.raises(ManualDemoNotSentError):
        d.guard.submit(d.execution, d.ticket, openings_blocked=False)
    assert d.b.observe(d.account, NOW).reserved_risk == 0
    assert all(r[0] == "GET" for r in d.transport.calls)
