"""Exercise the actual UTF-8 transport boundary. No keys, network or broker are used."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from test_openai_market_plans import _message, _response

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.openai_market_context import OpenAIContextProviderError
from trading_ig_assistant.adapters.openai_market_plans import (
    analyze_market_plans,
    archived_market_commentary,
)
from trading_ig_assistant.adapters.openai_session_packet import SESSION_PROMPT_VERSION
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.openai_web_research import WebResearchResult
from trading_ig_assistant.services.session_advice import SessionInput
from trading_ig_assistant.services.session_history import Bar, build_history
from trading_ig_assistant.services.session_watch import Thesis

NOW = datetime(2026, 12, 21, 9, tzinfo=UTC)
EPIC = "TEST.FR40.CFD"
FR = "FRANCE_40"
MODEL = "fixture"


def _at(minutes=0):
    return (NOW + timedelta(minutes=minutes)).isoformat()


def _case(*, sell=False, wide=False, obstruction=False):
    key = "lower_rejection" if sell else "upper_rejection"
    side = "SELL" if sell else "BUY"

    def price(value):
        return Decimal(16620 - value if sell else value)

    def bar(t, frame, o, h, low, c):
        prices = (price(o), price(low if sell else h), price(h if sell else low), price(c))
        return Bar(t, t + timedelta(minutes=frame), frame, *prices, run="PRIVATE_RUN")

    bars = []
    for day in (14, 15, 16, 17, 18):
        for hour in (range(23) if wide else range(7, 15)):
            t = NOW.replace(day=day, hour=hour)
            bars.append(bar(t, 60, 8305, 8310, 8301, 8306))
    bars[0] = bar(bars[0].start, 60, 8320 if obstruction else 8380, 8380, 8290, 8298)
    bars[1] = bar(bars[1].start, 60, 8298, 8320, 8298, 8320)
    for i in range(120, 0, -1):
        bars.append(bar(NOW - timedelta(minutes=i), 1, 8304, 8307, 8302, 8305))
    bars[-10] = bar(bars[-10].start, 1, 8304, 8315, 8302, 8305)
    history = build_history(EPIC, "-", bars, NOW)
    zone = next(z for z in history.levels if z.kind == key and z.minutes == 5)
    data = SessionInput(history, Decimal(8310), Decimal(8312), NOW, NOW)
    dossier = {
        "as_of_utc": _at(), "markets": [{
            "market": FR, "reference_epic": EPIC, "contracts": [{"contract_id": EPIC,
                                                                   "expiry": "-"}],
            "events": [{"source_id": "watch_future"}],
        }],
        "sources": [{
            "source_id": "watch_future", "title": "Calendrier fictif de démonstration",
            "url": "https://example.org/fictif", "scheduled_at_utc": _at(75),
            "first_received_at_utc": _at(-5),
        }],
    }
    idea = {
        "side": side, "basis": "BID", "kind": "breakout", "zone_id": zone.id,
        "operator": "<" if sell else ">", "trigger": str(price(8315)),
        "cap": str(price(8320)), "invalidation": str(price(8298)),
        "stop": str(price(8290)), "target": str(price(8380)), "minutes": 5,
        "required": 2, "retest": False, "allow_return": True, "entry_minutes": 5,
        "hold_minutes": 60, "expires_utc": _at(90), "rationale": "Rejet, marge et extrême H1.",
    }
    row = {
        "market": FR, "epic": EPIC, "expiry": "-", "bias": "NEUTRAL",
        "decision": "WATCH", "narrative": "Consolidation sous une zone testée.",
        "level_ids": [zone.id], "bar_ids": [bars[0].id, bars[1].id, zone.origin[0]],
        "calculation": None,
        "source_ids": [], "fact_id": None, "reaction": "Non mesurée.",
        "hypothesis": "Cassure à confirmer.", "missing": "Veille partielle.",
        "counter_case": "Faux départ.", "event_id": "watch_future", "before": "Attendre.",
        "after": "Vérifier la publication.", "action": "neutral", "context_minutes": 30,
        "reason": "Aucun fait établi.", "review_utc": _at(30), "idea": idea,
        "conclusion": "Surveiller deux clôtures.",
    }
    return dossier, {FR: data}, {"summary": "Cas fictif", "priority_market": FR, "plans": [row]}


def _run(case, *, bodies=None, receipt=None, **kw):
    dossier, inputs, answer = case

    def transport(_url, _headers, body, *_args):
        if bodies is not None:
            bodies.append(body)
        return _response([_message(json.dumps(answer))])

    return analyze_market_plans(
        dossier, api_key=SecretValue("OFFLINE_DUMMY"), model=MODEL,
        transport=transport, allow_web_search=False, session_inputs=lambda: inputs,
        on_transmission=receipt.update if receipt is not None else None, **kw,
    )


@pytest.mark.parametrize("sell", [False, True])
def test_session_wire_and_neutral_conditional(sell):
    case = _case(sell=sell)
    bodies, receipts = [], {}
    report = _run(case, bodies=bodies, receipt=receipts)
    body, = bodies
    assert b"PRIVATE_RUN" not in body and b"OFFLINE_DUMMY" not in body
    payload = json.loads(body)
    assert payload["store"] is False and "tools" not in payload
    assert payload["text"]["format"]["strict"] is True
    packet = json.loads(payload["input"])["dossier"]
    history = packet["markets"][0]["session"]
    plan, = report.plans
    assert report.priority_market == FR and report.prompt_version == SESSION_PROMPT_VERSION
    assert plan.advice is None and not plan.scenarios and not plan.rejections
    note = plan.session
    assert note.bias == "NEUTRAL" and note.idea.side == ("SELL" if sell else "BUY")
    assert note.action == "absent" and not note.fact and note.event_utc > NOW
    assert note.source_ids == ("watch_future",)
    thesis = Thesis("v1", note.epic, **asdict(note.idea), created=NOW, review=note.review,
                    expiry=note.expiry, origin="GPT")
    assert thesis.expires > NOW + timedelta(minutes=15)
    assert thesis.operator == ("<" if sell else ">")
    proof = plan.transmission
    assert proof == receipts[FR]
    assert proof.request_bytes == len(body) and proof.digest == sha256(body).hexdigest()
    assert proof.dossier_bytes == len(json.dumps(packet, ensure_ascii=False,
                                                  separators=(",", ":")).encode())
    assert proof.sessions == 6 and proof.partial
    assert proof.sent["H1"] == 42 and proof.sent == history["sent"]
    assert set(note.level_ids) <= set(proof.level_ids)
    assert set(note.bar_ids) <= set(proof.bar_ids)
    assert archived_market_commentary(asdict(report)).plans[0].session is None
    if not sell and (root := os.getenv("TRADINGIG_PROOF_DIR")):
        (Path(root) / "dossier_gpt.json").write_bytes(body)


@pytest.mark.parametrize("fields, changes", [
    ({"epic": "ANOTHER"}, {}), ({"expiry": "JAN-27"}, {}),
    ({"bar_ids": ["unknown"]}, {}), ({"level_ids": ["invented"]}, {}),
    ({"decision": "WAIT"}, {}), ({"review_utc": _at(-1)}, {}),
    ({"source_ids": ["absent"]}, {}), ({"event_id": "invented"}, {}),
    ({"fact_id": "watch_future", "source_ids": ["watch_future"]}, {}),
    ({"action": "suspend"}, {}), ({"quantity": 10}, {}), ({}, {"required": True}),
    ({}, {"operator": "<"}), ({}, {"side": "SELL"}), ({}, {"basis": "ASK"}),
    ({}, {"trigger": "8314"}), ({}, {"cap": "8321"}), ({}, {"stop": "NaN"}),
    ({}, {"target": "8298"}), ({}, {"expires_utc": _at(20)}),
    ({}, {"stop": "8298", "invalidation": "8290"}), ({}, {"order": "BUY"}),
])
def test_untrusted_or_unverifiable_response_rejected(fields, changes):
    case = _case()
    answer = case[2]["plans"][0]
    answer.update(fields)
    answer["idea"].update(changes)
    report = _run(case)
    plan, = report.plans
    assert plan.session is None and plan.rejections and plan.transmission
    assert report.priority_market is None and plan.advice is None and not plan.scenarios


def test_request_for_non_catalogued_zone_is_inert_and_bar_scoped():
    case = _case()
    case[2]["plans"][0].update(
        decision="REQUEST_LEVEL", calculation="Confirmer le rejet H1", idea=None, level_ids=[],
    )
    plan, = _run(case).plans
    assert plan.session.calculation and plan.session.idea is None
    case[2]["plans"][0]["bar_ids"] = []
    assert _run(case).plans[0].session is None


def test_stale_price_or_incomplete_candle_cannot_be_used():
    dossier, inputs, answer = _case()
    old = NOW - timedelta(minutes=2)
    data = inputs[FR]
    inputs[FR] = replace(data, observed_utc=old, received_utc=old)
    assert _run((dossier, inputs, answer)).plans[0].session is None
    future = replace(data.history.bars[-1], ready=NOW + timedelta(seconds=1))
    inputs[FR] = replace(data, history=replace(data.history, bars=(future,)))
    bodies = []
    with pytest.raises(ValueError, match="SESSION_UNCLOSED_BAR"):
        _run((dossier, inputs, answer), bodies=bodies)
    assert not bodies


def test_major_material_fact_must_be_verified_and_received_by_cutoff():
    case = _case()
    fact = {
        "source_id": "watch_test", "title": "ECB raises interest rates",
        "url": "https://www.ecb.europa.eu/example", "material": True, "title_complete": True,
        "verification": "official", "published_at_utc": _at(-5), "first_received_at_utc": _at(-3),
    }
    case[0]["markets"][0]["events"].append({"source_id": "watch_test"})
    case[0]["sources"].append(fact)
    row = case[2]["plans"][0]
    row.update(action="suspend", source_ids=["watch_test"], fact_id="watch_test")
    bodies = []
    note = _run(case, bodies=bodies).plans[0].session
    sent = json.loads(json.loads(bodies[0])["input"])["dossier"]["markets"][0]
    reaction, = sent["observed_reactions"]
    assert reaction["source_id"] == "watch_test" and reaction["base_close_utc"] == _at(-5)
    assert note.action == "suspend" and note.until == NOW + timedelta(minutes=30)
    assert "watch_test" in note.source and "watch_future" not in note.source
    assert note.published_utc < note.received_utc <= NOW < note.event_utc
    for changes in ({"material": False}, {"title": "ECB denies rate increase"},
                    {"verification": "social"}, {"published_at_utc": _at(2)},
                    {"first_received_at_utc": _at(1)}):
        case[0]["sources"][-1] = {**fact, **changes}
        assert _run(case).plans[0].session is None


def test_measurement_available_on_invalid_envelope_and_late_response_cannot_watch():
    case = _case()
    receipts, bodies = {}, []
    invalid = (*case[:2], {"extra": "denied"})
    with pytest.raises(OpenAIContextProviderError):
        _run(invalid, receipt=receipts, bodies=bodies)
    assert receipts[FR].request_bytes == len(bodies[0])
    now = [0]
    late = []

    def advance(_):
        now[0] = 1000

    with pytest.raises(OpenAIContextProviderError):
        _run(case, monotonic=lambda: now[0], on_late=late.append, on_dispatch=advance)
    assert len(late) == 1 and late[0].plans[0].session is None and late[0].priority_market is None


def test_five_favorites_share_research_and_fall_back_to_explicit_summaries():
    dossier, inputs, answer = _case(wide=True)
    data = inputs[FR]
    rows = []
    answer["plans"] = []
    for market in CanonicalUnderlyingId:
        name = market.value
        epic = "TEST." + name
        histories = replace(data.history, epic=epic)
        inputs[name] = replace(data, history=histories)
        events = [{"source_id": "watch_future"}]
        for n in range(7):
            key = f"watch_{name}_{n}"
            events.append({"source_id": key})
            dossier["sources"].append({
                "source_id": key, "title": f"Économie {n} " + "é" * 200,
                "url": f"https://example.org/{name}/{n}",
                "published_at_utc": _at(-30), "first_received_at_utc": _at(-25),
            })
        rows.append({"market": name, "reference_epic": epic, "events": events})
        reply = _case()[2]["plans"][0]
        reply.update(
            market=name, epic=epic, decision="WAIT", idea=None, bar_ids=[], level_ids=[],
        )
        answer["plans"].append(reply)
    dossier["markets"] = rows
    research = WebResearchResult("markets", MODEL, "Éléments publics " * 200, tuple(
        ("https://example.org/" + "a" * 1900 + str(n), f"Titre {n} " + "é" * 250)
        for n in range(24)
    ))
    bodies = []
    report = _run((dossier, inputs, answer), bodies=bodies, research=research)
    assert len(bodies) == 1 and len(bodies[0]) <= 96_000
    assert len(report.sources) == 60 and len(report.plans) == 5
    for plan in report.plans:
        proof = plan.transmission
        assert proof.dossier_bytes <= 64_000 and proof.degraded
        assert proof.sessions == 6 and proof.sent["H1"] == 0
        assert plan.session.decision == "WAIT" and plan.session.idea is None


def test_web_shared_once_price_refreshed_afterwards_and_no_authority_for_web_only():
    dossier, inputs, answer = _case()
    phases = []

    def refresh():
        assert phases == ["web"]
        phases.append("refresh")
        return {**dossier, "as_of_utc": _at(1)}

    def samples():
        assert phases == ["web", "refresh"]
        fresh = NOW + timedelta(minutes=1)
        return {FR: replace(inputs[FR], observed_utc=fresh, received_utc=fresh)}

    def transport(_url, _headers, body, *_args):
        request = json.loads(body)
        if "tools" in request:
            phases.append("web")
            assert "8310" not in request["input"] and EPIC not in request["input"]
            return _response([
                {"type": "web_search_call", "status": "completed"},
                _message("Piste à confirmer", annotations=[{
                    "type": "url_citation", "url": "https://example.org/about", "title": "Titre",
                }]),
            ])
        phases.append("structured")
        packet = json.loads(request["input"])
        assert packet["dossier"]["as_of_utc"] == _at(1)
        assert packet["dossier"]["markets"][0]["session"]["quote"]["observed_utc"] == _at(1)
        source = packet["sources"][0]["source_id"]
        answer["plans"][0].update(action="suspend", source_ids=[source], fact_id=source)
        return _response([_message(json.dumps(answer))])

    report = analyze_market_plans(
        dossier, model=MODEL, api_key=SecretValue("OFFLINE_DUMMY"),
        transport=transport, session_inputs=samples, refresh_dossier=refresh,
    )
    assert phases == ["web", "refresh", "structured"]
    assert report.plans[0].rejections == ("SESSION_NOT_PUBLISHED",)


def test_close_already_beyond_threshold_requires_retest_and_cannot_skip_obstacle():
    dossier, inputs, answer = _case()
    data = inputs[FR]
    inputs[FR] = replace(data, bid=Decimal(8316), ask=Decimal(8318))
    assert _run((dossier, inputs, answer)).plans[0].rejections == ("SESSION_ALREADY_BROKEN",)
    answer["plans"][0]["idea"].update(kind="retest", retest=True)
    assert _run((dossier, inputs, answer)).plans[0].session.idea.retest
    assert _run(_case(obstruction=True)).plans[0].rejections == ("SESSION_OBSTACLE",)


def test_market_isolation_and_an_unrelated_source_are_checked_per_row():
    dossier, inputs, answer = _case()
    other = "GERMANY_40"
    base = inputs[FR]
    inputs[other] = replace(base, history=replace(base.history, epic="TEST.DE40.CFD"))
    dossier["markets"].append({"market": other, "reference_epic": "TEST.DE40.CFD"})
    answer["plans"].append({
        **answer["plans"][0], "market": other, "epic": "TEST.DE40.CFD",
        "event_id": None, "source_ids": ["watch_future"],
    })
    report = _run((dossier, inputs, answer))
    france, germany = report.plans
    assert france.session and report.priority_market == FR
    assert germany.session is None and germany.rejections == ("SESSION_REFERENCE",)
    assert france.transmission.digest == germany.transmission.digest


def test_private_fields_and_mismatched_expiry_rejected_before_structured_transport():
    dossier, inputs, answer = _case()
    bodies = []
    dossier["markets"][0]["contracts"][0]["expiry"] = "JAN-27"
    with pytest.raises(ValueError, match="SESSION_EXPIRY"):
        _run((dossier, inputs, answer), bodies=bodies)
    dossier["markets"][0]["contracts"][0]["expiry"] = "-"
    for field in ("accountRef", "portfolio", "api_key", "quantity", "risk_budget"):
        dossier["related"] = {field: "EXCLUDED"}
        with pytest.raises(ValueError, match="private field"):
            _run((dossier, inputs, answer), bodies=bodies)
    assert not bodies
