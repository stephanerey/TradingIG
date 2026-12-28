"""Ouvertures de séance réévaluées sur le transport local de la recette France 40."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D

import pytest
import test_v2_delivery as wire

from tests.fixtures.v2_france import EPIC
from tests.unit.test_ig_manual_demo import DEAL, _transaction
from trading_ig_assistant.v2.assumptions import form_identity
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.risk import Profile


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    def blocked(*args):
        pytest.fail("Réseau interdit")

    monkeypatch.setattr(wire.socket.socket, "connect", blocked)
    monkeypatch.setattr(wire.socket, "getaddrinfo", blocked)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")


def move(c, shift="-.10", *, fx=None, repeat=False, delay=0.5):
    def change():
        c.time += timedelta(seconds=delay)
        c.quote = replace(
            c.quote,
            at=c.time,
            received=c.time,
            bid=c.quote.bid + D(shift),
            ask=c.quote.ask + D(shift),
        )
        if fx:
            c.terms = replace(c.terms, fx=D(fx))
        if not repeat:
            c.http.before = None

    c.http.before = change


def rows(c, stage):
    return c.log.rows(c.account.scope, [stage])


def bind_minimum(c, *, changed=False):
    contract = c.adapter.for_manual_cfd(EPIC, currency="EUR").cfd_contract
    if changed:
        contract = replace(contract, max_size=D(10))
    latest = c.desk.latest
    c.desk.latest = lambda p: replace(latest(p), contract_identity=form_identity(contract))
    c.terms = replace(
        c.terms,
        size_step=None,
        fixed_minimum=D(".5"),
        fixed_profile=Profile().version,
        max_size=contract.max_size,
    )


def capture(c):
    request = c.http.request
    calls = []

    def observe(method, url, **kwargs):
        calls.append((method, url.split("/deal")[-1]))
        return request(method, url, **kwargs)

    c.http.request = observe
    return calls


def test_preflight_once(tmp_path):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    calls = capture(c)
    c.tick()
    assert calls[:6] == [
        ("GET", "/positions"),
        ("GET", "/workingorders"),
        ("GET", "/accounts"),
        ("GET", "/markets/" + EPIC),
        ("GET", "/session"),
        ("POST", "/positions/otc"),
    ]
    timings = rows(c, "exécuté")[0]["payload"]["timings"]
    assert timings[-1]["stage"] == "protection"
    assert all(0 <= item["price_age_ms"] <= 5000 for item in timings)
    assert [t["elapsed_ms"] for t in timings] == sorted(t["elapsed_ms"] for t in timings)


@pytest.mark.parametrize("sell", [False, True])
@pytest.mark.parametrize("favourable", [False, True])
def test_price_change_same_idea(tmp_path, sell, favourable):
    c = wire.Case(tmp_path, sell=sell)
    if sell:
        c.send(10, 8322)
        c.send(15, 8321)
    else:
        c.confirm_bars()
    move(c, ".10" if sell == favourable else "-.10")
    shown = c.tick("8320.50" if sell else "8319")
    first = rows(c, "abandonné")[0]
    assert first["payload"]["reason"] == "Prix modifié"
    assert c.risk.commitment(first["attempt"]).released
    assert len({r["idea"] for r in rows(c, "réservé")}) == 1
    if favourable:
        assert len(c.http.writes) == len(c.risk.commitments(c.account)) == 1
        assert shown.ticket.net == D("30.05") and shown.ticket.risk == D("14.95")
        assert rows(c, "envoi")[0]["payload"]["retry_of"] == first["attempt"]
        # The local broker actually fills at 8319 for both sides.
        fill = rows(c, "position relue")[0]["payload"]
        assert D(fill["execution_risk"]) == 15
        assert D(fill["estimated_risk"]) == D("14.95")
        assert c.risk.commitments(c.account)[0].risk == 15
    else:
        assert not c.http.writes and not c.risk.commitments(c.account)
        assert "Ratio net insuffisant" in shown.reason
        assert shown.ticket.net == D("29.95") and shown.ticket.risk == D("15.05")
        assert "0/2" in shown.progress
        c.tick(seconds=2)
        assert not c.http.writes
        c.send(20, 8322 if sell else 8316)
        c.send(25, 8321 if sell else 8318)
        c.send(25, "8319" if sell else "8317.5", seconds=1, frame="TICK")
        assert len(c.http.writes) == 1
        assert rows(c, "envoi")[0]["payload"]["retry_of"] == first["attempt"]


def test_only_one_renewal(tmp_path):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    move(c, repeat=True)
    t = c.tick()
    assert "déjà effectuée" in t.reason
    assert len(rows(c, "abandonné")) == 2 and not c.risk.commitments(c.account)
    assert t.state == "Suspendu" and not c.http.writes
    c.restart()
    c.tick(seconds=4)
    assert not c.http.writes


@pytest.mark.parametrize("mode", [Mode.AUTO, Mode.MANUAL])
@pytest.mark.parametrize("sell", [False, True])
def test_same_market_time_changed_pair_cannot_bypass_trigger(tmp_path, mode, sell):
    c = wire.Case(tmp_path, mode=mode, sell=sell)
    bind_minimum(c)
    plan = replace(c.result.plans[0], scenario_id="cassure-test")
    c.desk.arm(plan, c.time)
    if sell:
        c.send(10, 8322)
        c.send(15, 8321)
    else:
        c.confirm_bars()

    def collision():
        c.http.before = None
        c.time += timedelta(milliseconds=5)
        bid = D("8323.10") if sell else D("8314.90")
        c.quote = replace(c.quote, bid=bid, ask=bid + D("1.5"), received=c.time)

    c.http.before = collision
    shown = c.tick("8320.50" if sell else "8319")
    if mode == Mode.MANUAL:
        collision()
        shown = c.desk.confirm(EPIC, shown.approval)
    assert "sans heure plus récente" in shown.reason
    assert "0/2" in shown.progress and not shown.approval
    assert not c.http.writes and not c.risk.commitments(c.account)


def test_fx_only_can_reprice_on_same_pair(tmp_path):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    move(c, shift="0", fx=".99", delay=0)
    assert c.tick().ticket.risk == D("14.85")
    assert len(c.http.writes) == 1


def test_minimum_contract_must_match_last_read(tmp_path):
    c = wire.Case(tmp_path)
    bind_minimum(c, changed=True)
    c.confirm_bars()
    assert "Contrat ou pas IG modifié" in c.tick().reason
    assert not c.http.writes and not c.risk.commitments(c.account)


def test_offer_only_fx_change_recomputed(tmp_path):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    latest = c.desk.latest
    offers = [D("1.01")]
    c.desk.latest = lambda p: replace(latest(p), fx_offer=offers[0])

    def move_offer():
        offers[0] = D("1.02")
        c.terms = replace(c.terms, target_extra=D(".1"))
        c.http.before = None

    c.http.before = move_offer
    shown = c.tick("8318.9")
    assert rows(c, "abandonné")[0]["payload"]["reason"] == "Change modifié"
    assert len(c.http.writes) == 1 and shown.ticket.net == D("30.00")
    assert D(rows(c, "envoi")[0]["payload"]["fx_offer"]) == D("1.02")


@pytest.mark.parametrize("fx", [".99", "2"])
def test_fx_recomputed(tmp_path, fx):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    move(c, "0", fx=fx)
    card = c.tick()
    assert rows(c, "abandonné")[0]["payload"]["reason"] == "Change modifié"
    if fx == "2":
        assert not c.http.writes and not c.risk.commitments(c.account)
        assert card.ticket.minimum_risk == 30
    else:
        assert len(c.http.writes) == len(c.risk.commitments(c.account)) == 1
        assert card.ticket.risk == D("14.85")
        assert card.ticket.net == D("29.70")


def test_stale_attempt_rejected(tmp_path):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    move(c, delay=6)
    assert "périmée" in c.tick().reason
    assert not c.http.writes and not c.risk.commitments(c.account)


@pytest.mark.parametrize("phase", ["before", "during"])
def test_manual_needs_new_click(tmp_path, phase):
    c = wire.Case(tmp_path, mode=Mode.MANUAL)
    c.confirm_bars()
    first = c.tick()
    move(c)
    if phase == "before":
        c.http.before()
    updated = c.desk.confirm(EPIC, first.approval)
    assert not c.http.writes and not c.risk.commitments(c.account)
    assert updated.approval and updated.approval != first.approval
    assert updated.ticket.net == D("30.05")
    with pytest.raises(ValueError):
        c.desk.confirm(EPIC, first.approval)
    c.desk.confirm(EPIC, updated.approval)
    assert len(c.http.writes) == 1


@pytest.mark.parametrize("incident", ["unavailable", "reference", "deal_id", "partial", "stop"])
def test_unknown_stays_locked(tmp_path, incident):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    c.http.drop = True
    c.tick()
    key = c.http.writes[0]["dealReference"]
    confirmation = c.http.confirms[key]
    if incident == "unavailable":
        del c.http.confirms[key]
    elif incident == "reference":
        confirmation["dealReference"] = "DIVERGENT"
    elif incident == "deal_id":
        confirmation["dealId"] = "DIVERGENT"
    elif incident == "partial":
        confirmation["size"] = c.http.rows[0]["position"]["size"] = 0.25
    else:
        c.http.rows[0]["position"]["stopLevel"] = None
    assert not c.desk.sync(c.adapter)
    assert key in c.desk.pending
    c.tick(seconds=2)
    assert len(c.http.writes) == 1
    assert len(c.risk.commitments(c.account)) == 1


def test_confirmed_rejection_after_unknown(tmp_path):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    c.http.drop = True
    c.tick()
    key = c.http.writes[0]["dealReference"]
    c.http.confirms[key] = dict(dealReference=key, dealStatus="REJECTED")
    c.http.rows.clear()
    c.restart()
    c.tick(seconds=3)
    assert len(c.http.writes) == 1 and not c.desk.pending
    assert not c.risk.commitments(c.account) and rows(c, "rejeté")


def test_slippage_beyond_economic_bound(tmp_path):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    c.http.drop = True
    c.tick()
    key = c.http.writes[0]["dealReference"]
    c.http.confirms[key]["level"] = c.http.rows[0]["position"]["level"] = 8319.2
    assert not c.desk.sync(c.adapter)
    assert c.desk.pending[key]["protected"]
    assert c.risk.commitment(key).risk == D("15.10")
    assert D(rows(c, "écart d’exécution")[0]["payload"]["bound"]) == 8319
    assert len(c.http.writes) == 1


@pytest.mark.parametrize("incident", [None, "direction", "partiel", "date", "prix"])
def test_closed_before_first_read(tmp_path, incident):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    c.http.drop = True
    c.tick()
    opened = c.time
    c.time += timedelta(minutes=5)
    c.http.rows.clear()
    c.http.history.append(
        _transaction(
            reference=DEAL,
            dateUtc=c.time.isoformat(),
            openDateUtc=(opened - timedelta(seconds=int(incident == "date"))).isoformat(),
            instrumentName="CFD fictif",
            profitAndLoss="+15.00",
            openLevel="8300" if incident == "prix" else "8319",
            closeLevel="8349",
            size={"direction": "-0.5", "partiel": "+0.25"}.get(incident, "+0.5"),
        )
    )
    if incident:
        assert not c.desk.sync(c.adapter)
        assert c.desk.pending and not rows(c, "soldé")
    else:
        c.restart()
        c.restart()
        assert not c.desk.pending and not c.risk.commitments(c.account)
        assert len(rows(c, "exécution retrouvée")) == len(rows(c, "soldé")) == 1
        assert D(rows(c, "sortie")[0]["payload"]["net"]) == 15
        assert c.desk.cards[EPIC].reason == "Clôture rapprochée"
    assert len(c.http.writes) == 1


def test_restart_after_exit_record_before_terminal_marker(tmp_path, monkeypatch):
    c = wire.Case(tmp_path)
    c.confirm_bars()
    c.tick()
    key = c.http.writes[0]["dealReference"]
    c.http.rows.clear()

    def crash(*args, **kwargs):
        raise RuntimeError("interruption")

    monkeypatch.setattr(c.desk, "_finish", crash)
    with pytest.raises(RuntimeError, match="interruption"):
        c.desk.close_fill(key, "test", c.time, D(".5"), D(8349), D(15), D(0))
    c.restart()
    c.restart()
    assert not c.desk.pending and len(c.http.writes) == 1
    assert len(rows(c, "soldé")) == len(rows(c, "sortie")) == 1
    assert rows(c, "soldé")[0]["payload"]["reason"] == "Clôture rapprochée"
    assert c.desk.cards[EPIC].reason == "Clôture rapprochée"
