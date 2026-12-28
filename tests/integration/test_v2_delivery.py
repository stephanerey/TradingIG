"""Recette V2 sur HTTP IG factice. Les prix de cette fiction n'ont aucune valeur de marché."""

from __future__ import annotations

import json
import socket
from contextlib import nullcontext
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from PyQt5 import QtWidgets

from tests.fixtures.v2_france import EPIC, NOW, france_case
from tests.unit.test_ig_manual_demo import ACCOUNT, DEAL, _market_body, _position_body, _rest
from trading_ig_assistant.adapters.ig_manual_demo import IGManualDemoAdapter
from trading_ig_assistant.adapters.ig_rest import HttpResponse
from trading_ig_assistant.ui.pages.session_v2 import PlanPanel
from trading_ig_assistant.v2.analysis import parse_response
from trading_ig_assistant.v2.dealing import Desk, Mode, Snapshot
from trading_ig_assistant.v2.health import HealthJournal
from trading_ig_assistant.v2.ledger import Ledger
from trading_ig_assistant.v2.risk import Account, RiskBook, Terms
from trading_ig_assistant.v2.trigger import Event


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("Réseau interdit")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")


class Http:
    """Transport only. The production IG adapter does every scope check and conversion."""

    def __init__(self):
        self.writes = []
        self.before = None
        self.drop = False
        self.rows = []
        self.orders = []
        self.confirms = {}
        self.history = []

    def request(self, method, url, *, headers, json_body, timeout):
        path = url.split("/deal")[-1]
        if path == "/accounts":
            result = {
                "accounts": [
                    dict(
                        accountId=ACCOUNT,
                        accountName="Fictif",
                        accountType="CFD",
                        preferred=True,
                        status="ENABLED",
                        currency="EUR",
                        balance=dict(balance=3200, profitLoss=0, deposit=0, available=3200),
                    )
                ]
            }
        elif path.startswith("/markets/"):
            result = _market_body()
            result["instrument"].update(epic=EPIC, unit="CONTRACTS")
            result["snapshot"].update(bid=8317.5, offer=8319, decimalPlacesFactor=2)
        elif path == "/session":
            if self.before:
                self.before()
            result = dict(accountId=ACCOUNT, currency="EUR")
        elif path.startswith("/history/transactions?"):
            from tests.unit.test_ig_manual_demo import _transaction_body

            result = _transaction_body(*self.history)
        elif path == "/positions":
            result = dict(positions=self.rows)
        elif path == "/workingorders":
            result = dict(workingOrders=self.orders)
        elif path.startswith("/confirms/"):
            result = self.confirms[path.split("/")[-1]]
        elif path == "/positions/otc" and method == "POST":
            body = json.loads(json.dumps(json_body, allow_nan=False))
            self.writes.append(body)
            assert body["epic"] == EPIC
            ref = body["dealReference"]
            fields = dict(
                level=8319,
                dealReference=ref,
                stopLevel=body["stopLevel"],
                limitLevel=body["limitLevel"],
                size=body["size"],
            )
            row = _position_body(body["direction"], **fields)
            row["market"]["epic"] = EPIC
            self.rows.append(row)
            self.confirms[ref] = dict(
                **fields,
                dealStatus="ACCEPTED",
                status="OPEN",
                direction=body["direction"],
                epic=EPIC,
                dealId=DEAL,
                affectedDeals=[dict(dealId=DEAL, status="OPENED")],
            )
            if self.drop:
                raise TimeoutError
            result = dict(dealReference=ref)
        else:
            pytest.fail(f"Appel imprévu {method} {path}")
        return HttpResponse(200, {}, result)


class Case:
    def __init__(self, tmp_path, mode=Mode.AUTO, capital=3200, sell=False):
        self.tmp = tmp_path
        self.http = Http()
        self.adapter = IGManualDemoAdapter(_rest(self.http), ACCOUNT)
        self.time = NOW
        self.log = Ledger(tmp_path / "events.sqlite")
        self.risk = RiskBook(tmp_path / "protection.sqlite")
        self.health = HealthJournal(tmp_path / "health.sqlite")
        self.account = Account("test", "DEMO", "EUR", *(D(capital) for _ in range(5)))
        self.terms = Terms(
            EPIC,
            *map(D, ("1", "1", ".5", ".5", ".01", "4", "4", "100", "1", "0", "0", "0", "0", "0")),
        )
        self.quote = Event(EPIC, NOW, NOW, D(8310), D("8311.5"))
        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        self.view = PlanPanel()
        self.view.resize(665, 710)
        self.view.show()
        self.restart()
        self.desk.activate(mode, self.account.scope)
        packet, response, at = france_case(sell=sell)
        self.result = parse_response(packet, response, received_at=at)
        assert len(self.result.plans) == 1, self.result.errors
        self.desk.ingest(self.result)
        self.display()

    def restart(self):
        def preparation():
            # Standalone Desk fixture. The Qt suite exercises the Session supplier.
            self.terms.checked("BUY", self.account, self.time)
            b = self.risk.observe(self.account, self.time)
            return SimpleNamespace(can_activate=b.ok, auto_blockers=b.reasons)

        self.desk = Desk(
            self.log,
            self.risk,
            self.account,
            lambda: self.time,
            lambda p: Snapshot(self.account, self.terms, self.quote, "EUR"),
            lambda: nullcontext(self.adapter),
            self.health,
            preparation=preparation,
        )
        assert self.desk.mode == Mode.OBSERVE
        assert self.desk.sync(self.adapter)

    def display(self):
        card = self.desk.cards[EPIC]
        self.view.render(card, now=self.time)
        self.app.processEvents()
        return card

    def send(self, minutes, bid, ask=None, seconds=0, frame="M5"):
        self.time = NOW + timedelta(minutes=minutes, seconds=seconds)
        event = Event(
            EPIC,
            self.time,
            self.time,
            D(str(bid)),
            D(str(ask)) if ask is not None else D(str(bid)) + D("1.50"),
            frame,
        )
        if frame == "TICK":
            self.quote = event
        self.desk.process(event)
        return self.display()

    def confirm_bars(self):
        self.send(5, 8312)
        assert "0/2" in self.view.info.toPlainText()
        self.send(10, 8316)
        self.send(10, 8316)
        assert "1/2" in self.view.info.toPlainText()
        self.send(15, 8318)
        assert "2/2" in self.view.info.toPlainText()
        assert not self.http.writes

    def tick(self, ask=8319, seconds=1):
        return self.send(15, D(str(ask)) - D("1.5"), ask, seconds, "TICK")


def test_auto_without_preparation_supplier_is_refused(tmp_path):
    c = Case(tmp_path, mode=Mode.OBSERVE)
    desk = Desk(c.log, c.risk, c.account, lambda: c.time, c.desk.latest)
    assert desk.sync(c.adapter)
    with pytest.raises(ValueError, match="préparation indisponible"):
        desk.activate(Mode.AUTO, c.account.scope)
    assert desk.mode == Mode.OBSERVE and not c.http.writes


def test_france(tmp_path):
    c = Case(tmp_path)
    assert "0/2" in c.view.info.toPlainText()
    assert c.desk.cards[EPIC].ticket.entry == 8319
    c.confirm_bars()
    card = c.tick()
    assert len(c.http.writes) == 1, (card, c.log.rows(c.account.scope, limit=3))
    assert "protections confirmées" in card.reason
    t = card.ticket
    assert (
        t.entry,
        t.size,
        t.gross,
        t.spread_cost,
        t.slippage_cost,
        t.cost,
        t.cost_fraction,
        t.net,
        t.risk,
        t.ratio,
    ) == tuple(map(D, ("8319", ".5", "31.25", ".75", ".5", "1.25", ".04", "30", "15", "2")))
    assert round(t.break_even * 100, 2) == D("33.33")
    body = c.http.writes[0]
    assert (body["stopLevel"], body["limitLevel"], body["direction"], body["size"]) == (
        8290,
        8380,
        "BUY",
        0.5,
    )
    c.tick()
    c.restart()
    c.desk.ingest(c.result)
    c.tick(seconds=3)
    assert len(c.http.writes) == len(c.http.rows) == 1
    assert c.desk.cards[EPIC].ended
    assert "2/2" in c.desk.cards[EPIC].progress
    assert c.desk.cards[EPIC].ticket.net == D(30)
    assert not c.desk.cards[EPIC].approval
    print("France 40 · 0/2 → 0/2 → 1/2 → doublon 1/2 → 2/2 → 1 ouverture factice")
    print(c.view.info.toPlainText())


@pytest.mark.parametrize("price", ["8319.01", "8320", "8321"])
def test_ceiling(tmp_path, price):
    c = Case(tmp_path)
    c.confirm_bars()
    t = c.tick(price).ticket
    if price == "8320":
        assert t.net == D("29.50") and t.risk == D("15.50")
        assert "Ratio net insuffisant · ASK maximal admissible 8 319" in c.view.info.toPlainText()
    if price == "8319.01":
        assert t.ratio < 2 and round(t.ratio, 2) == 2
    c.tick(seconds=2)
    assert not c.http.writes


def test_symmetry(tmp_path):
    c = Case(tmp_path, sell=True)
    c.send(10, 8322)
    c.send(15, 8321)
    t = c.tick("8320.50").ticket
    assert (t.net, t.risk, t.ratio) == (30, 15, 2)
    assert c.http.writes[0]["direction"] == "SELL"


@pytest.mark.parametrize("mode", [Mode.MANUAL, Mode.SIM, Mode.OBSERVE])
def test_modes(tmp_path, mode):
    c = Case(tmp_path, mode)
    c.confirm_bars()
    card = c.tick()
    assert card.ticket.net == 30 and not c.http.writes
    if mode == Mode.MANUAL:
        c.desk.confirm(EPIC, card.approval)
        assert len(c.http.writes) == 1
    if mode == Mode.SIM:
        assert EPIC in c.desk.simulated
        c.tick("8382", 5)
        assert not c.desk.simulated and not c.http.writes


def test_uncertain(tmp_path):
    c = Case(tmp_path)
    c.http.drop = True
    c.confirm_bars()
    assert "incertaine" in c.tick().reason
    assert not c.desk.ready
    c.restart()
    assert c.desk.ready
    c.tick(seconds=2)
    assert len(c.http.writes) == 1


@pytest.mark.parametrize("change", ["fx", "account", "suspend", "revision", "time", "mode"])
def test_guard(tmp_path, change):
    c = Case(tmp_path)
    c.confirm_bars()

    def change_it():
        if change == "fx":
            c.terms = replace(c.terms, fx=D(2))
        if change == "account":
            c.account = replace(c.account, account_id="autre")
        if change == "suspend":
            c.desk.suspend("FRANCE_40", "BUY", "Alerte majeure")
        if change == "revision":
            c.desk.arm(replace(c.result.plans[0], revision="nouvelle"), c.time)
        if change == "time":
            c.time += timedelta(hours=5)
        if change == "mode":
            c.desk.deactivate()

    c.http.before = change_it
    c.tick()
    assert not c.http.writes


def test_capital_and_partial_exit(tmp_path):
    c = Case(tmp_path, capital=6400)
    c.confirm_bars()
    assert c.tick().ticket.size == 1
    key = c.http.writes[0]["dealReference"]
    for i in range(2):
        args = (
            key,
            "sortie" + str(i),
            c.time + timedelta(hours=i + 1),
            D(".5"),
            D(8349),
            D(15),
            D(0),
        )
        assert c.desk.close_fill(*args)
        assert not c.desk.close_fill(*args)
    assert len(c.log.rows(c.account.scope, ["soldé"])) == 1
    assert len(c.log.rows(c.account.scope, ["sortie"])) == 2
    assert not c.desk.pending


def test_small(tmp_path):
    c = Case(tmp_path, capital=400)
    c.confirm_bars()
    t = c.tick().ticket
    assert t.minimum_risk == 15 and t.budget == 2 and not c.http.writes


def test_gap_and_failure(tmp_path):
    c = Case(tmp_path)
    c.send(5, 8316)
    c.send(10, 8315)
    c.send(15, 8316)
    assert "1/2" in c.send(25, 8316).progress
    assert c.send(30, 8296).ended
    c.send(35, 8320)
    assert not c.http.writes


def test_retest_from_raw_response(tmp_path):
    from tests.fixtures.v2_france import answer_for, envelope

    c = Case(tmp_path)
    packet, _, now = france_case()
    answer = answer_for(packet)
    idea = answer["markets"][0]["plan"]
    step = idea["steps"][0] | {"count": 1}
    zone = step | dict(
        kind="ZONE", timeframe="TICK", operator="BETWEEN", threshold="8310", upper="8315"
    )
    idea.update(scenario="retest", steps=[step, zone, step])
    result = parse_response(packet, envelope(answer), received_at=now)
    assert result.plans, result.errors
    # Une révision neuve ne reprend aucune confirmation de la précédente.
    c.desk.arm(result.plans[0], now)
    c.send(5, 8316)
    c.send(10, 8317)
    assert c.desk.watches[EPIC].index == 1
    c.send(10, 8314, seconds=1, frame="TICK")
    c.send(10, 8317, seconds=2, frame="TICK")
    assert not c.http.writes and c.desk.watches[EPIC].index == 2
    c.send(15, 8317)
    c.tick()
    assert len(c.http.writes) == 1


def test_obsolete_revision_and_wait_cannot_rearm(tmp_path):
    c = Case(tmp_path)
    original = c.result.plans[0]
    c.send(5, 8316)
    o = next(x for x in c.result.observations if x.field == "action")
    waiting = replace(o, value="WAIT", revision="wait", as_of=c.time, received_at=c.time)
    c.desk.ingest(
        replace(c.result, observations=(waiting,), plans=(), as_of=c.time, received_at=c.time)
    )
    c.restart()
    c.desk.activate(Mode.AUTO, c.account.scope)
    c.desk.ingest(c.result)
    c.desk.control(EPIC, original.revision, "resume")
    assert c.desk.watches[EPIC].ended
    c.send(10, 8316)
    c.send(15, 8318)
    c.tick()
    assert not c.http.writes


def test_reformulation_after_invalidation_and_restart(tmp_path):
    c = Case(tmp_path)
    c.send(5, 8296)
    c.restart()
    c.desk.activate(Mode.AUTO, c.account.scope)
    p = replace(c.result.plans[0], revision="reformulation", received_at=c.time)
    c.desk.ingest(replace(c.result, as_of=c.time, received_at=c.time, plans=(p,)))
    assert c.desk.watches[EPIC].ended
    assert not c.http.writes


def test_simulated_restart(tmp_path):
    c = Case(tmp_path, Mode.SIM)
    c.confirm_bars()
    c.tick()
    c.restart()
    assert EPIC in c.desk.simulated
    c.tick(8382, 2)
    assert not c.desk.simulated and not c.http.writes
    c.restart()
    assert not c.desk.simulated and len(c.log.rows(c.account.scope, ["sortie simulée"])) == 1


def test_rejected_then_return_without_confirmation(tmp_path):
    c = Case(tmp_path)
    c.confirm_bars()
    c.tick(8321, 1)
    c.tick(8319, 2)
    assert not c.http.writes
    assert "0/2" in c.display().progress


def test_replay_dec22_short_and_m1(tmp_path):
    c = Case(tmp_path, sell=True)
    p = c.result.plans[0]
    close = replace(p.steps[0], threshold=D("8270"))
    c.desk.arm(
        replace(p, entry=D("8267.60"), stop=D("8300"), target=D("8200"), steps=(close,)), c.time
    )
    c.send(1, "8262.50", frame="M1")
    assert c.desk.watches[EPIC].counts == {}
    c.send(5, 8269)
    c.send(10, 8268)
    shown = c.send(10, "8262.50", seconds=1, frame="TICK")
    assert "8267.60" in shown.reason and not c.http.writes


def test_manual_plan_is_local_and_requires_confirmation(tmp_path):
    from trading_ig_assistant.v2.manual_plan import prepare

    c = Case(tmp_path, Mode.MANUAL)
    plan = prepare(
        "FRANCE_40",
        EPIC,
        "-",
        NOW,
        dict(
            side="BUY",
            scenario="breakout",
            count=2,
            minutes=120,
            threshold=8315,
            entry=8320,
            stop=8290,
            target=8380,
            invalid=8298,
        ),
    )
    c.desk.arm(plan, NOW, manual=True)
    c.confirm_bars()
    shown = c.tick()
    assert shown.approval and not c.http.writes
    c.desk.confirm(EPIC, shown.approval)
    assert len(c.http.writes) == 1


def test_history_through_rest_and_restart(tmp_path):
    import os
    from pathlib import Path

    from tests.unit.test_ig_manual_demo import _transaction

    c = Case(tmp_path, capital=6400)
    c.confirm_bars()
    opened = c.tick()
    assert opened.ticket.size == 1
    entry = c.time
    key = c.http.writes[0]["dealReference"]
    for i in range(2):
        c.time += timedelta(minutes=30)
        c.http.history.append(
            _transaction(
                reference=DEAL,
                dateUtc=c.time.isoformat(),
                openDateUtc=entry.isoformat(),
                instrumentName="CFD fictif",
                profitAndLoss="+15.00",
                openLevel="8319",
                closeLevel="8349",
                size="+0.5",
            )
        )
        if i == 0:
            c.http.rows[0]["position"]["size"] = 0.5
        else:
            c.http.rows.clear()
        assert c.desk.sync(c.adapter)
        assert c.desk.sync(c.adapter)
        assert (key in c.desk.pending) == (i == 0)
        c.restart()
    assert len(c.http.writes) == 1
    rows = c.log.rows(c.account.scope)
    assert sum(r["stage"] == "soldé" for r in rows) == 1
    exits = [r for r in rows if r["stage"] == "sortie"]
    assert len(exits) == 2 and sum(D(r["payload"]["net"]) for r in exits) == 30
    if root := os.getenv("TRADINGIG_PROOF_V2"):
        path = Path(root) / "trace-clotures.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(list(reversed(rows)), ensure_ascii=False, indent=2), encoding="utf-8"
        )


def test_shock_expiry_is_not_a_signal(tmp_path):
    c = Case(tmp_path)
    c.send(5, 8317)
    expires = c.time + timedelta(minutes=1)
    c.desk.suspend("FRANCE_40", "BUY", "Alerte majeure", until=expires)
    c.send(10, 8317)
    c.desk.control(EPIC, c.result.plans[0].revision, "resume")
    assert c.desk.watches[EPIC].suspended
    c.send(15, 8317)
    c.tick()
    assert not c.http.writes
    p = replace(c.result.plans[0], revision="revue", received_at=c.time)
    c.desk.ingest(replace(c.result, as_of=c.time, received_at=c.time, plans=(p,)))
    c.send(20, 8316)
    assert not c.http.writes
    c.send(25, 8317)
    c.send(25, "8317.5", 8319, seconds=1, frame="TICK")
    assert len(c.http.writes) == 1


def test_local_layers_simultaneous_and_day_without_trigger(tmp_path):
    c = Case(tmp_path)
    p = c.result.plans[0]
    cond = replace(p.steps[0], count=1, group=1)
    guard = replace(cond, side="ASK", operator="<=", threshold=D("8320"))
    c.desk.arm(replace(p, steps=(cond, guard)), c.time)
    c.send(5, 8316, 8321)
    c.send(10, 8313, 8314)
    assert not c.desk.watches[EPIC].completed
    c.send(15, 8317, 8319)
    assert c.desk.watches[EPIC].completed
    c.send(24 * 60, 8317, 8319, frame="TICK")
    assert c.desk.watches[EPIC].ended and not c.http.writes
