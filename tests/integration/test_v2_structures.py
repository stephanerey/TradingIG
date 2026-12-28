"""Structures publiques, réponses synthétiques et journal local sur horloge contrôlée."""

import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D

import pytest
import test_v2_delivery as wire

from tests.fixtures.v2_france import EPIC, FRANCE, NOW, envelope, inputs_for_case, selection_for
from trading_ig_assistant.adapters.openai_session_packet import check_fields
from trading_ig_assistant.services.session_history import build_history
from trading_ig_assistant.v2.analysis import Condition, parse_response
from trading_ig_assistant.v2.analysis_book import AnalysisBook
from trading_ig_assistant.v2.analysis_packet import make_payload, verify_packet
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.level_review import resolve_request
from trading_ig_assistant.v2.trigger import Event, Watch


def request(sell=False, *, at=NOW, previous=None, rebound=False, **kw):
    d, inputs = inputs_for_case(sell=sell)
    d["as_of_utc"] = at.isoformat()
    value = inputs[FRANCE]
    if rebound:
        bars = [b for b in value.history.bars if b.minutes in (1, 60)]
        i = next(
            i
            for i, b in enumerate(bars)
            if b.start == NOW - timedelta(minutes=25) and b.minutes == 1
        )
        bars[i] = replace(bars[i], high=D("8307"), low=D("8301.5"))
        if sell:
            bars[i] = replace(bars[i], high=D("8336.5"), low=D(8331))
        j = next(
            j for j, b in enumerate(bars) if b.start == NOW - timedelta(hours=1) and b.minutes == 60
        )
        bars[j] = (
            replace(bars[j], low=D(8331), high=D("8336.5"))
            if sell
            else replace(bars[j], low=D("8301.5"), high=D(8307))
        )
        price = D(8333 if sell else 8305)
        value = replace(
            value, history=build_history(EPIC, "-", bars, NOW), bid=price, ask=price + D(".25")
        )
    inputs[FRANCE] = replace(value, observed_utc=at, received_utc=at)
    data = make_payload({}, d, inputs, {}, None, at, previous=previous, **kw)
    packet = verify_packet(json.dumps(data).encode())
    return packet, data["text"]["format"]["schema"]


def selected(*, sell=False, scenario="breakout"):
    packet, schema = request(sell, rebound=scenario == "rebound")
    reply = selection_for(packet, sell=sell, scenario=scenario)
    check_fields(reply, schema)
    return packet, envelope(reply), NOW


def case(tmp_path, monkeypatch, *, sell=False):
    monkeypatch.setattr(wire, "france_case", selected)
    c = wire.Case(tmp_path, mode=Mode.SIM, sell=sell)
    book = AnalysisBook()
    book.apply(c.result)
    book.update_active(c.desk.cards.values())
    return c, book


@pytest.mark.parametrize("sell", [False, True])
@pytest.mark.parametrize(
    "op", ["KEEP", "REPLACE", "CANCEL", "SUSPEND", "ABSENT", "STALE", "PAUSE", "VETO"]
)
def test_review_does_not_create_rights_or_erase_current_confirmations(
    tmp_path, monkeypatch, sell, op
):
    c, book = case(tmp_path, monkeypatch, sell=sell)
    try:
        prior = book.prior()
        first = c.desk.watches[EPIC]
        assert "0/2" in prior[FRANCE]["active_plan"]["progress"]
        at = NOW + timedelta(seconds=270)
        packet, spec = request(sell, at=at, previous=prior)
        reply = selection_for(
            packet, sell=sell, scenario="retest" if op == "REPLACE" else "breakout"
        )
        row = reply["markets"][0]
        if op != "REPLACE":
            row["plan"] = None
            row["observations"][1]["value"] = "WAIT"
        if op != "ABSENT":
            row["manage"] = {
                "operation": op if op not in ("STALE", "PAUSE", "VETO") else "KEEP",
                "revision": "obsolete" if op == "STALE" else first.plan.revision,
            }
        check_fields(reply, spec)
        c.send(5, 8322 if sell else 8316)
        c.send(5, 8322 if sell else 8316)
        assert "1/2" in first.progress
        if op == "PAUSE":
            c.desk.control(EPIC, first.plan.revision, "pause")
        if op == "VETO":
            c.desk.suspend(
                FRANCE, first.plan.direction, "Alerte majeure", until=c.time + timedelta(hours=1)
            )
        c.time = NOW + timedelta(seconds=330)
        result = book.apply(parse_response(packet, envelope(reply), received_at=c.time))
        c.desk.ingest(result)
        w = c.desk.watches[EPIC]
        if op == "REPLACE":
            assert w.plan.scenario == "retest" and w.plan.revision != first.plan.revision
            assert not w.counts and not w.m5
            assert w.plan.plan_id == first.plan.plan_id
        elif op == "CANCEL":
            assert w.ended and w.plan.plan_id in c.desk.retired
        elif op in ("SUSPEND", "PAUSE", "VETO"):
            assert w.suspended and not w.counts
        elif op in ("ABSENT", "STALE"):
            assert result.errors and not result.reviews and not result.plans
            assert w is first and not w.ended
        else:
            assert not result.errors
            assert w is first and "1/2" in w.progress and w.armed == NOW
            assert w.plan.expires_at == NOW + timedelta(minutes=120)
            c.send(10, 8321 if sell else 8318)
            assert "2/2" in w.progress and not c.desk.simulated
            card = c.send(10, "8319" if sell else "8317.5", seconds=1, frame="TICK")
            assert (card.ticket.net, card.ticket.risk) == (30, 15) and EPIC in c.desk.simulated
        assert not c.http.writes
    finally:
        c.view.close()
        c.risk.close()
        c.health.close()


@pytest.mark.parametrize("sell", [True, False])
@pytest.mark.parametrize("kind", ["rebound", "retest"])
def test_symmetric_zones_wait_for_tick_then_new_m5(sell, kind):
    packet, reply, at = selected(sell=sell, scenario=kind)
    result = parse_response(packet, reply, received_at=at)
    assert not result.errors
    p = result.plans[0]
    w = Watch(p, at)
    confirm = p.steps[-1].threshold + (D("-.1") if sell else D(".1"))
    touch = p.steps[-2].threshold

    def advance(second, price, frame):
        t = NOW + timedelta(seconds=second)
        return w.advance(Event(EPIC, t, t, price, price + D(".05"), frame), t)

    advance(0, confirm, "M5")
    advance(60, confirm, "M1")
    advance(300, confirm, "M5")
    assert w.index == int(kind == "retest")
    advance(301, touch, "TICK")
    assert w.index == len(p.steps) - 1 and not w.completed
    advance(600, confirm, "M5")
    assert w.completed and not advance(600, confirm, "TICK")
    assert advance(601, confirm, "TICK")


def test_touch_never_completes_an_order_and_families_filter_is_explicit():
    p, r, t = selected()
    plan = parse_response(p, r, received_at=t).plans[0]
    w = Watch(replace(plan, steps=(Condition("TOUCH", "BID", ">", D(8315), timeframe="TICK"),)), t)
    for sec in (1, 2, 300):
        at = t + timedelta(seconds=sec)
        assert not w.advance(
            Event(EPIC, at, at, D(8316), D(8317), "M5" if sec == 300 else "TICK"), at
        )
    assert w.state == "Alerte" and not w.completed and not w.m5
    p, _ = request(previous={FRANCE: {"families": []}})
    assert p["dossier"]["markets"][0]["session"]["ideas"] == []
    p, _ = request(idea_families=("breakout",))
    assert {i["scenario"] for i in p["dossier"]["markets"][0]["session"]["ideas"]} == {"breakout"}


def test_level_beyond_first_sixteen_and_timed_provenance():
    p, _ = request()
    h = p["dossier"]["markets"][0]["session"]
    zone = next(z for z in h["levels"] if z["id"].startswith("upper_rejection:M15"))
    near = h["other_levels"]
    near.append(
        ["previous_high:H1@20261220T0200Z", "resistance", "8328", "8329", NOW.isoformat(), 60]
    )
    near.append(
        ["future", "resistance", "8319", "8320", (NOW + timedelta(seconds=1)).isoformat(), 60]
    )
    assert len(h["levels"]) == 16
    outcome = resolve_request(h, "NEXT_RESISTANCE", [zone["id"]])
    assert outcome["price"] == "8328"
    assert (
        resolve_request(h, "NEXT_RESISTANCE", [zone["id"]], as_of=NOW - timedelta(days=6))["status"]
        == "MISSING_ANCHOR"
    )


@pytest.mark.parametrize("field", ["entry", "size", "risk", "idea_id"])
def test_only_listed_scenarios_can_be_selected(field):
    p, spec = request()
    r = selection_for(p)
    r["markets"][0]["plan"][field] = "999"
    got = parse_response(p, r, received_at=NOW)
    assert not got.plans and got.errors
    if field != "idea_id":
        with pytest.raises(ValueError):
            check_fields(r, spec)


@pytest.mark.parametrize("operation", ["NEXT_SUPPORT", "VERIFY_STRUCTURE"])
def test_requested_structure_beyond_detailed_zones_is_qualified_on_next_review(operation):
    packet, _ = request(maximum=22000)
    row = packet["dossier"]["markets"][0]
    h = row["session"]
    zone = next(z for z in h["levels"] if z["id"].startswith("upper_rejection:M15"))
    reply = selection_for(packet)
    market = reply["markets"][0]
    market["plan"] = None
    obs = market["observations"]
    obs[1]["value"] = "REQUEST_LEVEL"
    anchor = zone["origin"][0] if operation == "VERIFY_STRUCTURE" else zone["id"]
    obs.append(dict(obs[1], field="calculation", value=operation, evidence=[anchor]))
    book = AnalysisBook()
    got = book.apply(parse_response(packet, envelope(reply), received_at=NOW))
    assert not got.plans and not got.errors
    key = book.level_requests[FRANCE]["result"]["id"]
    if operation == "NEXT_SUPPORT":
        assert key not in {z["id"] for z in h["levels"]}
        assert key in {z[0] for z in h["other_levels"]}
    follow, _ = request(previous=book.prior(), at=NOW + timedelta(minutes=1))
    row = follow["dossier"]["markets"][0]
    current = row["previous"]["level_request"]["current"]
    assert current["id"] == key
    expanded = next(z for z in row["session"]["levels"] if z["id"] == key)
    assert set(expanded["origin"]) == {b[0] for b in current["proof"]}


@pytest.mark.parametrize("sell", [True, False])
def test_confirmation_expired_or_reentered_does_not_authorise_a_ticket(sell):
    p, r, t = selected(sell=sell)
    plan = parse_response(p, r, received_at=t).plans[0]
    watch = Watch(plan, t)
    price = D(8321 if sell else 8317)
    for minute in [5, 10]:
        at = t + timedelta(minutes=minute)
        assert not watch.advance(Event(EPIC, at, at, price, price + D("1.5"), "M5"), at)
    assert watch.completed
    lost = plan.steps[-1].threshold
    at += timedelta(seconds=1)
    assert not watch.advance(Event(EPIC, at, at, lost, lost + D("1.5")), at)
    assert not watch.completed and not watch.counts
    close = t + timedelta(minutes=15)
    now = close + timedelta(minutes=5)
    assert not watch.advance(Event(EPIC, close, now, price, price + D("1.5"), "M5"), now)
    assert not watch.counts and "tardive" in watch.reason
