"""Gestion d’une position DÉMO sur adaptateur IG réel et HTTP fictif uniquement."""

from datetime import timedelta
from decimal import Decimal as D

import pytest
import test_v2_recette_watch as fixture
from PyQt5 import QtWidgets

from tests.fixtures.v2_france import EPIC
from tests.unit.test_ig_manual_demo import DEAL, _transaction
from trading_ig_assistant.adapters.ig_rest import HttpResponse
from trading_ig_assistant.v2.dealing import Mode


class Position(fixture.Replay):
    """The broker's confirmation, inventory and fills evolve independently."""

    def __init__(self, path, scenario, app):
        super().__init__(path, scenario, app)
        self.original = self.http.request
        self.http.request = self.wire
        self.management = []
        self.reply = "REJECTED"
        self.offline = False
        self.fail_read = ""
        self.market_seen = False
        self.delay = False
        self.status = "CLOSED"

    def wire(self, method, url, *, headers, json_body, timeout):
        path = url.split("/deal")[-1]
        if self.offline:
            raise TimeoutError("Réseau fictif coupé")
        if self.fail_read and path.startswith("/markets/"):
            self.market_seen = True
        if self.fail_read and self.market_seen and path.startswith(self.fail_read):
            self.fail_read = ""
            raise TimeoutError("Lecture interrompue")
        if path.startswith("/confirms/SORTIE") and self.delay:
            raise TimeoutError("Confirmation fictive retardée")
        tighter = method == "PUT" and path == "/positions/otc/" + DEAL
        close = method == "POST" and path == "/positions/otc" and "dealId" in json_body
        if not (close or tighter):
            return self.original(method, url, headers=headers, json_body=json_body, timeout=timeout)
        if close:
            assert headers.get("_method") == "DELETE"
            assert json_body["dealId"] == DEAL
            assert json_body["direction"] == ("BUY" if self.sell else "SELL")
        self.management.append(json_body)
        if self.reply == "LOST":
            raise TimeoutError("Retour perdu")
        ref = f"SORTIE{len(self.management)}"
        result = dict(dealReference=ref, dealStatus=self.reply, epic=EPIC)
        if self.reply == "ACCEPTED":
            status = "AMENDED" if tighter else self.status
            effect = "FULLY_CLOSED" if status == "CLOSED" else status
            result.update(
                dealId=DEAL,
                status=status,
                affectedDeals=[dict(dealId=DEAL, status=effect)],
            )
        self.http.confirms[ref] = result
        return HttpResponse(200, {}, {"dealReference": ref})

    def enter(self):
        self.start()
        self.close_m5(8322 if self.sell else 8316)
        self.close_m5(8321 if self.sell else 8318)
        self.now += timedelta(seconds=1)
        self.quote(D(8319) if self.sell else D("8317.5"))
        self.poll()
        self.opened = self.now
        assert len(self.http.writes) == len(self.http.rows) == 1
        self.key = self.http.writes[0]["dealReference"]
        assert self.session.desk.pending[self.key]["protected"]

    def advance(self, seconds=1, bid=8320, *commands):
        self.now += timedelta(seconds=seconds)
        self.quote(D(bid))
        self.poll(*commands)

    def closing_fill(self, qty="0.5"):
        self.http.history.append(
            _transaction(
                reference=DEAL,
                dateUtc=self.now.isoformat(),
                openDateUtc=self.opened.isoformat(),
                instrumentName="CFD fictif",
                profitAndLoss="+1.00",
                openLevel="8319",
                closeLevel="8320",
                size=("-" if self.sell else "+") + qty,
            )
        )
        position = self.http.rows[0]["position"]
        position["size"] -= float(qty)
        if not position["size"]:
            self.http.rows.clear()

    def statuses(self):
        return [
            row["payload"]["status"]
            for row in reversed(
                self.session.log.rows(self.session.desk.scope, ["gestion de position"])
            )
        ]


@pytest.fixture
def position(tmp_path, monkeypatch, request):
    def forbidden(*args, **kwargs):
        pytest.fail("Réseau interdit")

    monkeypatch.setattr(fixture.socket.socket, "connect", forbidden)
    monkeypatch.setattr(fixture.socket, "getaddrinfo", forbidden)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    case = Position(tmp_path, getattr(request, "param", "achat"), app)
    try:
        case.enter()
        yield case
    finally:
        case.close()


@pytest.mark.parametrize("position", ["achat", "vente"], indirect=True)
def test_rejected_then_reconsidered(position):
    c = position
    c.advance(7201)
    assert c.statuses() == ["émission possible", "en attente", "REJECTED"], c.session.notice
    assert c.key in c.session.exits
    c.advance()
    assert c.statuses()[-1] == "rejet rapproché"
    assert c.key not in c.session.exits and c.key in c.session.desk.pending
    assert c.session.desk.pending[c.key]["protected"]
    c.advance(29)
    assert len(c.management) == 1
    c.advance(1)
    assert len(c.management) == 2
    assert len(c.session.log.rows(c.session.desk.scope, ["réexamen de gestion"])) == 1


@pytest.mark.parametrize("position", ["achat", "vente"], indirect=True)
def test_pause_entries_then_close_and_book_once(position):
    c = position
    c.advance(1, 8320, ("pause_entries",))
    assert c.session.desk.protect_only and c.session.desk.mode == Mode.OBSERVE
    c.reply = "ACCEPTED"
    c.advance(7201)
    assert len(c.management) == 1 and c.statuses()[-1] == "ACCEPTED"
    c.advance()
    assert c.key in c.session.exits
    c.closing_fill()
    c.advance(31)
    assert c.statuses()[-1] == "rapprochée"
    assert not c.session.exits and not c.session.desk.pending
    assert c.session.risk.commitment(c.key).state == "CLOSED"
    c.advance(40)
    assert len(c.session.log.rows(c.session.desk.scope, ["sortie"])) == 1


def test_revoke_cannot_recreate_authority(position):
    c = position
    c.advance(1, 8320, ("pause_entries",))
    c.advance(1, 8320, ("pause_all",))
    c.advance(7201, 8320, ("pause_entries",))
    assert not c.session.desk.protect_only and c.session.desk.mode == Mode.OBSERVE
    assert not c.management and not c.statuses()
    assert c.session.desk.pending[c.key]["stop"] == 8290


def test_guard_exception_before_request(position):
    c = position
    c.http.before = lambda: c.session.action(("pause_all",))
    c.advance(7201)
    assert "abandonnée avant émission" in c.statuses()
    assert not c.management and not c.session.exits


def test_lost_response_restart_and_network(position):
    c = position
    c.reply = "LOST"
    c.advance(7201)
    assert c.statuses()[-1] == "incertaine"
    c.offline = True
    c.advance(1)
    assert not c.session.desk.ready and len(c.management) == 1
    c.offline = False
    c.connect()
    assert c.session.desk.mode == Mode.OBSERVE and not c.session.desk.protect_only
    assert c.key in c.session.exits
    c.advance(31, 8320, ("mode", Mode.AUTO, c.session.desk.scope))
    assert len(c.management) == 1 and c.key in c.session.exits
    c.closing_fill()
    c.advance(31)
    assert c.statuses()[-1] == "rapprochée"
    assert not c.session.desk.pending and not c.session.exits


def test_delayed_confirmation_then_partial(position):
    c = position
    c.reply = "ACCEPTED"
    c.status = "PARTIALLY_CLOSED"
    c.delay = True
    c.advance(7201)
    c.advance(31)
    assert c.key in c.session.exits and len(c.management) == 1
    c.delay = False
    c.closing_fill("0.25")
    c.advance(31)
    assert c.statuses()[-1] == "rapprochée"
    assert c.session.desk.pending[c.key]["left"] == D(".25")
    c.advance(31)
    assert len(c.management) == 2 and c.management[1]["size"] == 0.25


@pytest.mark.parametrize("position", ["achat", "vente"], indirect=True)
def test_tighter_stop_not_retried_until_readback(position):
    c = position
    c.session.settings[EPIC]["breakeven"] = D(5)
    c.reply = "ACCEPTED"
    mark = 8305 if c.sell else 8330
    c.advance(1, mark)
    assert c.management[0]["stopLevel"] == 8319
    assert c.management[0]["limitLevel"] == (8258 if c.sell else 8380)
    c.advance(31, mark)
    assert c.key in c.session.exits and len(c.management) == 1
    c.http.rows[0]["position"]["stopLevel"] = 8319
    c.advance(31, mark)
    assert not c.session.exits and len(c.management) == 1
    assert c.session.desk.pending[c.key]["stop"] == 8319


def test_paris_day_change_preserves_protection(position):
    c = position
    c.reply = "ACCEPTED"
    c.advance(15 * 3600)
    assert c.session.desk.mode == Mode.OBSERVE
    assert c.session.desk.protect_only
    assert len(c.management) == 1


@pytest.mark.parametrize("route", ["/markets/", "/positions"])
def test_read_interruption_before_submission(position, route):
    c = position
    c.fail_read = route
    c.advance(7201)
    assert not c.session.exits and not c.management
    assert c.statuses()[-1] == "lecture impossible"
    assert not c.session.desk.ready and c.session.desk.pending[c.key]["protected"]
    c.advance(29)
    assert not c.management and c.session.desk.ready
    c.advance(1)
    assert len(c.management) == 1


def test_refusal_delay_survives_reconnection(position):
    c = position
    c.advance(7201)
    c.advance()
    assert c.statuses()[-1] == "rejet rapproché"
    due = c.session.review_after[c.key]
    c.connect()
    assert c.session.review_after[c.key] == due
    c.advance(1, 8320, ("mode", Mode.AUTO, c.session.desk.scope))
    assert c.session.desk.mode == Mode.OBSERVE and len(c.management) == 1
    assert "Engagements simultanés" in c.session.desk.transition[1]
    c.poll(("protection_only", c.session.desk.scope))
    assert c.session.desk.protect_only and c.session.desk.mode == Mode.OBSERVE
    c.advance(29)
    assert len(c.management) == 2
