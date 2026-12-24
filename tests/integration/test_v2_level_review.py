"""Réexamens documentaires sans ordre, horloge et transports entièrement fictifs."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt5 import QtWidgets
from test_market_plans_cycle import wait_until
from test_v2_analysis import Review, _prepare, _prices
from test_v2_delivery import Case

from tests.fixtures.v2_france import EPIC, FRANCE, NOW, answer_for, envelope, inputs_for_case
from trading_ig_assistant.adapters.openai_market_context import OpenAIHttpResponse
from trading_ig_assistant.app.qt_market_plans_controller import _journal_scope
from trading_ig_assistant.app.qt_session_feed import SessionFeed
from trading_ig_assistant.ui.pages.indicators_v2 import IndicatorsV2
from trading_ig_assistant.v2.analysis import parse_response
from trading_ig_assistant.v2.analysis_book import AnalysisBook
from trading_ig_assistant.v2.analysis_packet import make_payload
from trading_ig_assistant.v2.level_review import resolve_request


def _reply(packet, code="NEXT_RESISTANCE", prefix="upper_rejection:M15"):
    row = next(r for r in packet["dossier"]["markets"] if r["market"] == FRANCE)
    answer = answer_for({**packet, "dossier": {**packet["dossier"], "markets": [row]}})
    level = next(z["id"] for z in row["session"]["levels"] if z["id"].startswith(prefix))
    market = answer["markets"][0]
    market["plan"] = None
    original = market["observations"][1]
    market["observations"] = [
        dict(original, field="action", value="REQUEST_LEVEL"),
        dict(original, field="calculation", value=code, evidence=[level]),
    ]
    return envelope(answer)


def _request(now, **kw):
    d, inputs = inputs_for_case()
    packet = json.loads(make_payload({}, d, inputs, {}, None, NOW)["input"])
    return parse_response(packet, _reply(packet, **kw), received_at=now)


class LevelReplay(Review):
    def send(self, url, headers, body, timeout, size):
        payload = json.loads(body)
        if "tools" in payload:
            return super().send(url, headers, body, timeout, size)
        self.calls.append(("synthesis", timeout, headers["X-Client-Request-Id"]))
        self.packets.append(payload)
        assert "AVANT le mouvement" in payload["instructions"]
        assert "Hors de contracts, un EPIC n'est jamais une preuve" in payload["instructions"]
        return OpenAIHttpResponse(
            json.dumps(_reply(json.loads(payload["input"]))).encode(), url, "application/json"
        )


def test_local_level_journal_next_packet_and_no_extra_cycle(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = LevelReplay(tmp_path / "market.sqlite", automatic=True, limit=100)
    c = replay.controller
    view = IndicatorsV2(c)
    results = []
    c.v2_result.connect(results.append)
    try:
        epics = _prepare(replay)
        _prices(replay, epics)
        c._tick()
        wait_until(lambda: c._research is None)
        assert len(results) == 1 and not results[0].plans, c.status
        assert not c.assisted
        assert "8380" in c.v2_book.level_status(FRANCE, NOW)
        assert "Réexamen local sans ordre" in view.detail.toPlainText()
        budget = c._allowance.remaining
        for _ in range(10):
            c._tick()
        additional_calls = len(replay.calls) - 2
        assert additional_calls == 0 and c._allowance.remaining == budget
        wait_until(lambda: c._archive is None)
        records = c._journal.recent_indicators(_journal_scope(c._session))
        saved = records[0].payload["level_requests"][FRANCE]
        assert saved["result"]["price"] == "8380"
        restored = AnalysisBook.restore(records, NOW)
        assert restored.level_requests[FRANCE] == saved
        assert not restored.apply(results[0]).observations
        assert all(not r.plans for r in restored.history)
        # Reprise sur événement indépendant du calcul, après le délai minimal autorisé.
        c.request_v2_review(epics[FRANCE], "invalidation")
        due = c.next_automatic
        assert due == NOW + timedelta(minutes=5)
        replay.elapsed += 300
        _prices(replay, epics)
        c._tick()
        wait_until(lambda: c._research is None)
        assert len(results) == 2 and not results[1].plans
        new = json.loads(replay.packets[-1]["input"])["dossier"]["markets"]
        previous = next(m for m in new if m["market"] == FRANCE)["previous"]
        response = previous["level_request"]
        assert response["request_id"] == saved["request_id"]
        assert response["current"]["price"] == "8380"
        assert not response["expired"]
        wait_until(lambda: c._archive is None)
        c._tick()
        wait_until(lambda: c._archive is None)
        events = [
            e.payload for e in replay.journal.list_events() if e.event_type == "market_plan_cycle"
        ]
        assert len(events) == 2
        event = next(e for e in events if "invalidation" in e["trigger"])
        assert event["scheduled_at_utc"] == due.isoformat()
        assert event["ended_at_utc"] == event["started_at_utc"]
        assert event["duration_seconds"] == 0
        assert event["next_due_utc"] > event["ended_at_utc"]
        if folder := os.getenv("TRADINGIG_RECETTE_PROOF"):
            output = Path(folder)
            output.mkdir(exist_ok=True, parents=True)
            keys = (
                "trigger",
                "scheduled_at_utc",
                "started_at_utc",
                "ended_at_utc",
                "next_due_utc",
                "duration_seconds",
                "sent",
                "retained",
            )
            proof = {
                "fixture": "France 40 fictif · horloge contrôlée · transports remplacés",
                "initial_local_result": saved,
                "next_packet": response,
                "additional_calls_after_10_ticks": additional_calls,
                "cycles": [
                    {k: e[k] for k in keys}
                    for e in sorted(events, key=lambda e: e["started_at_utc"])
                ],
            }
            (output / "trace_niveau.json").write_text(
                json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    finally:
        view.close()
        replay.close()
        app.processEvents()


@pytest.mark.parametrize("manual", [False, True])
def test_request_cancels_old_automatic_watch_but_not_manual_after_restart(tmp_path, manual):
    c = Case(tmp_path)
    try:
        if manual:
            c.desk.arm(c.result.plans[0], NOW, manual=True)
        c.send(5, 8316)
        response = _request(c.time)
        assert not response.plans
        c.desk.ingest(response)
        c.desk.ingest(response)
        rows = c.log.rows(c.account.scope, ("niveau demandé",))
        assert len(rows) == 1
        assert rows[0]["payload"]["level_request"]["result"]["status"] == "FOUND"
        assert c.desk.watches[EPIC].ended == (not manual)
        c.restart()
        assert c.desk.watches[EPIC].ended == (not manual)
        c.desk.ingest(c.result)
        c.send(10, 8316)
        c.send(15, 8318)
        c.tick()
        assert not c.http.writes
    finally:
        c.view.close()


def test_non_coded_request_or_unknown_obstacle_is_not_a_signal():
    book = AnalysisBook()
    reply = book.apply(_request(NOW, code="Chercher plus haut que 8318,6"))
    assert not reply.plans
    assert "non codé" in book.level_status(FRANCE, NOW)
    assert "8318" not in str(book.level_requests)
    assert "expirée" in book.level_status(FRANCE, NOW + timedelta(days=1))
    missing = AnalysisBook()
    missing.apply(_request(NOW, prefix="week_high"))
    answer = missing.level_requests[FRANCE]["result"]
    assert answer["status"] == "NO_LEVEL" and "M5" in answer["review"]
    h = reply.packet["dossier"]["markets"][0]["session"]
    assert resolve_request(h, "NEXT_SUPPORT", ("inconnue",))["status"] == "MISSING_ANCHOR"
    resistance = next(z for z in h["levels"] if z["kind"] == "week_high")
    support = resolve_request(h, "NEXT_SUPPORT", [resistance["id"]])
    assert support["status"] == "FOUND" and support["price"] == "8302"
    d, inputs = inputs_for_case(epic="SECOND.CFD")
    packet = json.loads(
        make_payload({}, d, inputs, {}, None, NOW, previous=missing.prior())["input"]
    )
    assert "level_request" not in packet["dossier"]["markets"][0]["previous"]


def test_epic_as_sole_evidence_is_never_an_action_even_when_waiting():
    d, inputs = inputs_for_case()
    packet = json.loads(make_payload({}, d, inputs, {}, None, NOW)["input"])
    answer = answer_for(packet)
    market = answer["markets"][0]
    market["plan"] = None
    market["observations"] = [dict(market["observations"][1], value="WAIT", evidence=[EPIC])]
    result = parse_response(packet, envelope(answer), received_at=NOW)
    assert not result.plans and not result.observations
    assert "FRANCE_40 · action · source inconnue" in result.errors


def test_standard_paris_review_spacing_and_material_event():
    # 08 h Paris + deux unités utilisées sur 100 pour le premier cycle complet.
    start = datetime(2026, 12, 23, 7, 0, 1, tzinfo=UTC)
    controller = SimpleNamespace(
        _stream_live=True,
        quotes={EPIC: SimpleNamespace(is_fresh_at=lambda _: True)},
        catalogue=[SimpleNamespace(epic=EPIC, status="TRADEABLE")],
        _new_leads=lambda _: False,
        _research_reason="cycle",
        _last_request=start,
        _allowance=SimpleNamespace(remaining=98),
        _preferences=SimpleNamespace(ai_daily_limit=100, plan_priority=()),
    )
    feed = SimpleNamespace(
        owner=controller,
        engaged=True,
        has_data=True,
        views={},
        _pending={},
        market_states={},
        _loaded={
            EPIC: SimpleNamespace(epic=EPIC, sessions=[SimpleNamespace(current=True, start=start)])
        },
    )
    now = start + timedelta(seconds=114)
    due = SessionFeed.schedule(feed, now)
    assert round((due - start).total_seconds()) == 1029  # 17 min 09 s arrondies
    assert due == start + (start.replace(hour=21, second=0) - start) / 49
    controller._research_reason = "événement · invalidation"
    assert SessionFeed.schedule(feed, now) == now
    for night in [start.replace(hour=21), start.replace(hour=23), start.replace(hour=0)]:
        expected = night.replace(hour=7, second=0) + timedelta(days=int(night.hour >= 21))
        assert SessionFeed.schedule(feed, night) == expected
    # Une configuration horaire explicite laisse le budget UTC choisir son créneau.
    controller._preferences.plan_priority = (21,)
    assert SessionFeed.schedule(feed, night) == night
