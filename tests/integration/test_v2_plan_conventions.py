"""Relecture déterministe de quatre refus du Nasdaq et témoins fictifs à deux sens."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.fixtures.v2_france import EPIC, NOW, answer_for, envelope, inputs_for_case
from trading_ig_assistant.adapters.openai_session_packet import check_fields
from trading_ig_assistant.ui.pages.readiness_v2 import stage
from trading_ig_assistant.ui.pages.session_v2 import _absence
from trading_ig_assistant.v2.analysis import parse_response, plan_blocker
from trading_ig_assistant.v2.analysis_book import AnalysisBook
from trading_ig_assistant.v2.analysis_packet import make_payload, verify_packet
from trading_ig_assistant.v2.dealing import Desk, Mode
from trading_ig_assistant.v2.ledger import Ledger

MARKET = "US_TECH_100"
CASES = json.loads(
    (Path(__file__).parents[1] / "fixtures/v2_nasdaq_20261223.json").read_text(encoding="utf-8")
)


def replay(index):
    case = CASES[index]
    return parse_response(
        case["packet"], case["response"], received_at=datetime.fromisoformat(case["received"])
    )


@pytest.mark.parametrize(
    ("i", "text", "code"),
    [
        (0, "H1 du 23/12 à 16:00 UTC", "STALE_CLOSE"),
        (1, "stop identique", "PRICE_ORDER"),
        (2, "stop identique", "PRICE_ORDER"),
        (3, "NOW en ASK au lieu de BID", "BASIS"),
    ],
)
def test_replay_nasdaq_rejections(tmp_path, i, text, code):
    book = AnalysisBook()
    r = book.apply(replay(i))
    h = r.packet["dossier"]["markets"][0]["session"]
    item = SimpleNamespace(market=MARKET, epic=h["epic"], expiry=h["expiry"])
    now = r.received_at
    assert not r.plans and text in r.plan_rejection(MARKET)
    assert book.get(MARKET, "action").value == "WATCH"
    assert book.get(MARKET, "bias").value == "LONG"
    assert bool(plan_blocker(h, r.as_of)) == (i == 0)
    state, detail, _ = stage(SimpleNamespace(v2_book=book), item, None, now)
    assert state == "Plan écarté" and text in detail
    assert text in _absence(book, (MARKET, item.epic, item.expiry), now)
    assert not _absence(book, (MARKET, item.epic, "OTHER"), now)
    assert "Avis expiré" in _absence(
        book, (MARKET, item.epic, item.expiry), now + timedelta(days=1)
    )
    log = Ledger(tmp_path / "events.sqlite")
    desk = Desk(log, None, SimpleNamespace(scope="test"), lambda: now, None)
    desk.ingest(r)
    desk.ingest(r)
    assert not desk.watches and not desk.pending and desk.mode is Mode.OBSERVE
    (record,) = log.rows("test")
    assert record["stage"] == "plan GPT écarté" and text in record["payload"]["reason"]
    prior = book.prior()
    assert prior[MARKET]["plan_issue"] == dict(
        code=code, epic=item.epic, expiry=item.expiry, basis=h["basis"]
    )
    for epic in (item.epic, "AUTRE"):
        d, inputs = inputs_for_case(
            market=MARKET,
            epic=epic,
            now=now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1),
        )
        payload = make_payload(
            {}, d, inputs, {}, None, datetime.fromisoformat(d["as_of_utc"]), previous=prior
        )
        previous = verify_packet(json.dumps(payload).encode())["dossier"]["markets"][0]["previous"]
        assert ("plan_issue" in previous) == (epic == item.epic)


def _retour(sell):
    d, inputs = inputs_for_case(sell=sell)
    payload = make_payload({}, d, inputs, {}, None, NOW, selection_only=False)
    packet = verify_packet(json.dumps(payload).encode())
    assert packet["dossier"]["markets"][0]["session"]["plan_blocker"] is None
    response = answer_for(packet, sell=sell)
    plan = response["markets"][0]["plan"]
    close = dict(plan["steps"][0], count=1)
    zone = dict(
        close,
        kind="ZONE",
        operator="BETWEEN",
        timeframe="TICK",
        threshold="8323" if sell else "8298",
        upper="8340" if sell else "8315",
    )
    plan.update(scenario="retest", steps=[close, zone, close.copy()])
    spec = payload["text"]["format"]["schema"]
    check_fields(response, spec)
    return packet, response, spec


@pytest.mark.parametrize("sell", [True, False])
def test_retest_only_after_return_and_confirmation_in_simulation(sell, tmp_path, monkeypatch):
    import test_v2_delivery as wire

    packet, response, _ = _retour(sell)
    monkeypatch.setattr(wire, "france_case", lambda *, sell: (packet, envelope(response), NOW))
    c = wire.Case(tmp_path, mode=Mode.SIM, sell=sell)
    try:
        assert len(c.result.plans) == 1
        c.send(5, 8322 if sell else 8316)
        c.send(10, 8321 if sell else 8317)
        assert not c.desk.simulated and c.desk.watches[EPIC].index == 1
        c.send(10, 8324 if sell else 8314, seconds=1, frame="TICK")
        assert not c.desk.simulated and c.desk.watches[EPIC].index == 2
        c.send(15, 8321 if sell else 8317)
        assert not c.desk.simulated
        t = c.tick("8320.50" if sell else "8319").ticket
        assert EPIC in c.desk.simulated
        assert (t.risk, t.net, t.ratio) == (15, 30, 2)
        assert not c.http.writes
    finally:
        c.view.close()


@pytest.mark.parametrize("sell", [True, False])
def test_retest_wire_and_parser_agree(sell):
    packet, response, spec = _retour(sell)
    plan = response["markets"][0]["plan"]
    close = plan["steps"][0]

    def parse():
        return parse_response(packet, response, received_at=NOW + timedelta(seconds=30))

    (proposal,) = parse().plans
    assert proposal.direction == ("SELL" if sell else "BUY")
    assert [s.kind for s in proposal.steps] == ["CLOSE", "ZONE", "CLOSE"]
    plan["steps"].append(dict(close, kind="NOW", timeframe="TICK", side="ASK"))
    with pytest.raises(ValueError):
        check_fields(response, spec)
    assert "base de prix" in parse().errors[0]
    plan["steps"][-1]["side"] = "BID"
    assert "ordre des étapes" in parse().errors[0]
    plan["steps"].pop()
    plan["invalidation"]["count"] = 2
    with pytest.raises(ValueError):
        check_fields(response, spec)
    plan["invalidation"]["count"] = 1
    plan["stop"] = plan["invalidation"]["threshold"]
    assert "stop identique" in parse().errors[0]
    plan["stop"] = close["threshold"]
    assert "mauvais côté" in parse().errors[0]


def test_prompt_includes_price_and_freshness_rules():
    d, inputs = inputs_for_case()
    later = NOW + timedelta(hours=1)
    d["as_of_utc"] = later.isoformat()
    payload = make_payload({}, d, inputs, {}, None, later)
    row = verify_packet(json.dumps(payload).encode())["dossier"]["markets"][0]
    assert row["session"]["plan_blocker"] == "paire de prix indisponible"
    assert "stop < invalidation.threshold" in payload["instructions"]
    assert "stop > invalidation.threshold" in payload["instructions"]
    assert "session.basis" in payload["instructions"]
    assert "Aucune bougie ni zone" in payload["instructions"]
    assert "plan null sans WATCH" in payload["instructions"]
