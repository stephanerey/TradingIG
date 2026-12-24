"""Structured commentary, independent evidence, local scope and expiry under a fake clock."""

import json
import os
from dataclasses import asdict, replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from test_market_plan_inputs import NOW, _snapshot
from test_openai_market_plans import (
    _dossier,
    _message,
    _neutral_advice,
    _plans,
    _response,
    _scenario,
)
from test_qt_market_plans_controller import _NOW, _analysis, _flush, _header, _recorded, _wait
from test_qt_market_plans_controller import workspace as workspace

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.openai_market_context import OpenAIContextProviderError
from trading_ig_assistant.adapters.openai_market_plans import (
    MARKET_PLANS_PROMPT_VERSION,
    MarketPlanSource,
    _advice_schema,
    _research_focus,
    analyze_market_plans,
    archived_market_commentary,
)
from trading_ig_assistant.app.projections.market_plan_inputs import dossier_market, source_entry
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_advice import MarketAdvice
from trading_ig_assistant.domain.market_data import Candle, opaque_ig_account_ref
from trading_ig_assistant.domain.market_plans import ContractTerms
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.services.market_plan_advice import qualify_advice
from trading_ig_assistant.services.market_plan_history_packet import (
    add_reactions,
    summarize_history,
)
from trading_ig_assistant.services.openai_web_research import WebResearchResult
from trading_ig_assistant.services.price_minute_archive import PriceMinute

_IEN = "IX.D.NASDAQ.IEN.IP"
_IFD = "IX.D.NASDAQ.IFD.IP"
_FR = "IX.D.CAC.IMF.IP"
_HEADLINE = "FOMC cuts federal funds rate"
_FED = "https://www.federalreserve.gov/releases/"
_TECH = Market.US_TECH_100


def _item(title=_HEADLINE, url=_FED, market=_TECH):
    return WatchItem(
        title, title, "Fixture", url, ContextCategory.CENTRAL_BANK, _NOW,
        published_at_utc=_NOW - timedelta(minutes=2), markets=(market,),
    )


def _opinion(source, **changes):
    return replace(MarketAdvice(
        "LONG", "FAVOR_LONG", "MEDIUM", 5, "CONFIRMED", "MATERIAL", source["title"],
        (source["source_id"],), source["published_at_utc"], None, source["source_id"],
        "Détente monétaire vérifiée", "Impulsion déjà épuisée", "Prochaine clôture M1",
    ), **changes)


def _judge(*, item=None, conditions=None, **changes):
    source = source_entry(item or _item())
    dossier = {
        "as_of_utc": _NOW.isoformat(),
        "sources": [source],
        "markets": [{
            "market": _TECH.value, "reference_epic": _IFD,
            "exact_history": [{"epic": _IEN}], "events": [{"source_id": source["source_id"]}],
        }],
    }
    parameters = dict(
        advice=_opinion(source, **changes), session=(4, "demo", "local-fixture"),
        market=_TECH.value, epic=_IEN, received_at_utc=_NOW + timedelta(seconds=2),
        model="fixture", prompt_version=MARKET_PLANS_PROMPT_VERSION, revision=3, dossier=dossier,
    )
    parameters.update(conditions or {})
    return qualify_advice(**parameters)


def test_strict_advice_schema_versioned_and_legacy_safe():
    assert MARKET_PLANS_PROMPT_VERSION == "market-plans:v4"
    assert set(_advice_schema()["required"]) == set(_neutral_advice())
    assert _advice_schema()["additionalProperties"] is False
    legacy = _plans(france=_scenario())
    for plan in legacy["plans"]:
        del plan["advice"]
    report = archived_market_commentary(
        dict(legacy, model="fixture", prompt_version="market-plans:v3"),
    )
    assert all(row.advice is None for row in report.plans)
    assert report.priority_market is None


@pytest.mark.parametrize("bad", [
    {"quantity": 1}, {"view": "SUBMIT_ORDER"}, {"horizon_minutes": 0},
    {"horizon_minutes": True}, {"horizon_minutes": 361}, {"reason": " "},
    {"view": "FAVOR_SHORT", "bias": "LONG"}, {"source_ids": ["unknown"]},
    {"published_at_utc": "2026-12-15T07:27:01Z", "fact": "Future"},
    {"published_at_utc": "2026-12-15T07:26:00+01:00", "fact": "Local"},
    {"event_id": "invented"}, None,
])
def test_bad_advice_is_a_format_error_with_no_retry(bad):
    response = _plans(france=_scenario())
    market = response["plans"][0]
    if bad is None:
        del market["advice"]
    else:
        market["advice"].update(bad)
    bodies = []

    def fixture(_url, _headers, body, *_args):
        bodies.append(body)
        return _response([_message(json.dumps(response))])

    with pytest.raises(OpenAIContextProviderError) as err:
        analyze_market_plans(
            _dossier(), api_key=SecretValue("fixture"), model="fixture",
            transport=fixture, allow_web_search=False,
        )
    assert err.value.reason_code == "AI_PLAN_INVALID"
    assert len(bodies) == 1


@pytest.mark.parametrize(("changes", "status"), [
    ({}, "QUALIFIED"), ({"view": "WAIT"}, "QUALIFIED"),
    ({"strength": "LOW"}, "WEAK"), ({"event_status": "UNCONFIRMED"}, "UNCONFIRMED"),
    ({"event_status": "MATERIAL_SCHEDULED"}, "UNVERIFIED"),
    ({"source_ids": ()}, "UNCITED"), ({"event_id": "invented"}, "UNVERIFIED"),
    ({"view": "NO_EDGE"}, "NO_EDGE"),
    ({"fact": "FOMC raises federal funds rate"}, "UNVERIFIED"),
    ({"published_at_utc": (_NOW - timedelta(minutes=1)).isoformat()}, "UNVERIFIED"),
    ({"available_at_utc": (_NOW - timedelta(seconds=4)).isoformat()}, "UNVERIFIED"),
])
def test_proof_qualification_and_inclusive_receipt_exclusive_expiry(changes, status):
    result = _judge(**changes)
    assert result.status == status
    expected_view = changes.get("view", "FAVOR_LONG") if status == "QUALIFIED" else "NO_EDGE"
    assert result.view == expected_view
    assert result.current_at(result.received_at_utc)
    assert not result.current_at(result.received_at_utc - timedelta(microseconds=1))
    assert result.expires_at_utc == _NOW + timedelta(minutes=5)
    assert not result.current_at(result.expires_at_utc)


def test_qualification_requires_market_eligibility_and_an_independent_fact():
    for conditions in ({"epic": _FR}, {"session": (4, "live", "local-fixture")}):
        assert _judge(conditions=conditions).status == "UNVERIFIED"
    assert _judge(item=_item(title="FOMC holds press conference")).view == "NO_EDGE"
    for text in ("FOMC may raise rates", "FOMC denies cuts", _HEADLINE + "?"):
        assert _judge(item=_item(title=text)).view == "NO_EDGE"
    for url in ("https://federalreserve.gov.example/", "https://x.com/1", "https://reuters.com/"):
        assert _judge(item=_item(url=url)).status == "UNVERIFIED"
    assert _judge(item=replace(_item(), verification="unconfirmed")).status == "UNVERIFIED"
    assert _judge(conditions={"received_at_utc": _NOW + timedelta(minutes=5)}).status == "EXPIRED"
    old = replace(_item(), published_at_utc=_NOW - timedelta(hours=8))
    assert _judge(item=old).status == "UNVERIFIED"


def test_actionable_advice_without_a_plan_and_transport_failure_preserves_it(workspace):
    new, now, journal, _ = workspace
    source = _item()
    attempts = []

    def answer(dossier, **kw):
        attempts.append(dossier)
        if len(attempts) > 1:
            raise TimeoutError("offline")
        response = _analysis(dossier, **kw)
        item = next(p for p in response.plans if p.market == _TECH.value)
        assert not next(m for m in dossier["markets"] if m["market"] == _TECH.value)["levels"]
        row = dossier["sources"][0]
        source = MarketPlanSource(row["source_id"], row["title"], row["url"])
        return replace(response, sources=(source,), plans=(
            replace(item, scenarios=(), advice=_opinion(row, view="WAIT")),
        ))

    controller = new(answer, automatic=True, allowance=0)
    controller.set_followed((_IEN,))
    assert controller.advice_issue == "QUOTA"
    controller.set_watch(MarketWatchSnapshot(True, False, False, (source,), ()))
    receipts = []
    controller.advice_changed.connect(receipts.append)
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    note, = controller.decision_advice
    assert note.status == "QUALIFIED" and note.view == "WAIT" and note.epic == _IEN
    assert receipts[-1] == (note,)
    feed = MarketWatchSnapshot(True, False, False, (source,), ())
    controller.set_watch(replace(feed, error="offline", events=()))
    controller.set_watch(feed)
    controller.set_watch(replace(feed, events=(source, _rumour())))
    assert controller.decision_advice == (note,)
    assert controller._revision == note.revision
    assert not controller.assisted.get(_TECH)
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    assert controller.advice_issue == "TIMEOUT"
    assert controller.decision_advice == (note,)
    _flush(controller)
    archived, = _recorded(journal, "market_plan_analysis")
    assert archived.payload["advice"][0]["fingerprint"] == note.fingerprint
    assert archived.payload["advice"][0]["status"] == "QUALIFIED"
    assert "account_ref" not in archived.payload["advice"][0]
    assert archived_market_commentary(archived.payload["result"]).plans[0].advice.view == "WAIT"
    assert not _recorded(journal, "market_watch_openai_reservation")
    now[0] += timedelta(seconds=5)
    correction = replace(
        source, title="FOMC denies cuts", evidence_received_at_utc=now[0],
    )
    controller.set_watch(MarketWatchSnapshot(True, False, False, (correction,), ()))
    assert controller.decision_advice[0].view == "NO_EDGE"
    assert controller.decision_advice[0].status == "REVISED"
    controller.set_session(_header(generation=2))
    assert controller.decision_advice == ()


def test_one_market_two_sides_and_corroboration():
    first = source_entry(_item(title=_HEADLINE + ".", url="https://reuters.com/1"))
    second = source_entry(_item(title=_HEADLINE + ".", url="https://apnews.com/2"))
    advice = _opinion(first, source_ids=(first["source_id"], second["source_id"]))
    dossier = {
        "as_of_utc": _NOW.isoformat(), "sources": [first, second],
        "markets": [{"market": _TECH.value, "reference_epic": _IFD,
                     "exact_history": [{"epic": _IEN}],
                     "events": [{"source_id": s} for s in advice.source_ids]}],
    }
    assert _judge(conditions={"dossier": dossier, "advice": advice}).status == "UNVERIFIED"
    second["title"] += " – Reuters"
    assert _judge(conditions={"dossier": dossier, "advice": advice}).status == "UNVERIFIED"
    second["title"] = _HEADLINE + ". Dollar declines against the euro."
    assert _judge(conditions={"dossier": dossier, "advice": advice}).status == "QUALIFIED"
    second["url"] = "https://www.reuters.com/2"
    assert _judge(conditions={"dossier": dossier, "advice": advice}).status == "UNVERIFIED"


def _bar(at, price):
    value = Decimal(price)
    return Candle(at, value, value + 1, value - 1, value)


def test_partial_utc_windows_exact_indicators_and_reaction_require_continuity():
    candles = tuple(
        _bar(_NOW + timedelta(minutes=m), 20_000 + m)
        for m in range(-5 * 1440 - 20, 1) if m != -4 * 1440
    )
    packet = summarize_history(_IEN, candles, _NOW, source="PRICE_M1")
    windows = packet["utc_windows"]
    assert len(windows) == 6 and windows[1]["missing_utc_minutes"] == 1
    assert windows[-1]["last"] == "09:59" and windows[-1]["minutes"] == 600
    assert windows[-1]["ohlc"][-1] == "19999"
    assert packet["since_previous_observed_close_pct"] is not None
    assert packet["range_position_pct"] is not None and packet["to_high"] == "1"
    for frame in packet["frames"].values():
        assert frame["ema9"] and frame["ema21"] and len(frame["macd_12_26_9"]) == 3
        assert frame["rsi14"] == "100" and frame["atr14"]
        assert frame["support20"][1] < frame["resistance20"][1] < frame["last_open_utc"]
    source = source_entry(_item())
    add_reactions(packet, candles, [source])
    assert packet["observed_reactions"] == [{
        "source_id": source["source_id"], "base_close_utc": source["published_at_utc"],
        "change_pct": "0.0100015",
    }]
    missing = candles[:-3] + candles[-2:]
    packet = summarize_history(_IEN, missing, _NOW, source="PRICE_M1")
    add_reactions(packet, missing, [source])
    assert "observed_reactions" not in packet
    assert packet["frames"]["M5"] == {"bars": 0}
    assert packet["frames"]["M1"]["bars"] == 1


@pytest.mark.parametrize("automatic", [False, True])
def test_five_market_wire_utf8_real_worker_24_citations_and_exact_variants(workspace, automatic):
    new, _now, journal, _ = workspace
    captured = []
    sizes = []

    def fixture(_url, _headers, body, *_args):
        assert "Authorization" in _headers
        sizes.append(len(body))
        request = json.loads(body)
        captured.append(request)
        if "tools" in request:
            return _response([
                {"type": "web_search_call", "status": "completed"},
                _message("Événements publiés. " * 200, annotations=[{
                    "type": "url_citation", "url": f"https://example.org/{i}/" + "a" * 1950,
                    "title": f"Édition {i} " + "é" * 280,
                } for i in range(24)]),
            ])
        dossier = json.loads(request["input"])["dossier"]
        analysis = {
            "summary": "Comparaison des cinq marchés", "priority_market": None,
            "plans": [{
                "market": row["market"], "narrative": "Surveillance", "scenarios": [_scenario()],
                "advice": (
                    asdict(_opinion(dossier["sources"][0]))
                    if row["market"] == _TECH.value else _neutral_advice()
                ),
            } for row in dossier["markets"]],
        }
        return _response([_message(json.dumps(analysis))])

    def analyze(dossier, **kw):
        return analyze_market_plans(dossier, transport=fixture, **kw)

    controller = new(analyze, automatic=automatic, allowance=2)
    account = opaque_ig_account_ref(_header().account_id)
    other = opaque_ig_account_ref("SECOND-FIXTURE")
    assert controller._session == (_header().generation_id, "demo", account)
    model = controller.config.trading_preferences.market_plans_model
    oil = "EN.D.CL.FWE3.IP"
    epics = (_IEN, _FR, "CS.D.CFEGOLD.CEF.IP", oil)
    controller.set_followed(epics)
    events = []
    for epic, base in ((_IEN, 26000), (oil, 8000)):
        for i in range(1, 21):
            t = _NOW - timedelta(minutes=i)
            minute = PriceMinute(
                account, epic, "USD", "-", "0" * 32,
                _bar(t, base + i), _bar(t, base + i + 2), t, t + timedelta(seconds=57), 3,
                t + timedelta(minutes=1),
            )
            events.extend([minute._event(), replace(
                minute, account_ref=other, bid=_bar(t, 88000 + i), ask=_bar(t, 88002 + i),
            )._event()])
    journal.append_many(tuple(events))
    controller.set_watch(MarketWatchSnapshot(True, False, False, (_item(),), ()))
    if automatic:
        controller._tick()
    else:
        controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    assert len(captured) == 2, controller.status
    assert max(sizes) <= 96_000
    for request in captured:
        assert request["store"] is False
        assert request["model"] == model
        for private in (account, other, "ADVISORY-ONLY-FIXTURE", "SECOND-FIXTURE",
                        "test-key-not-real", "quantity", "88001"):
            assert private not in request["input"]
    packet = json.loads(captured[1]["input"])
    citations = [s for s in packet["sources"] if s["source_id"].startswith("web_")]
    assert len(citations) == 24
    dossier = packet["dossier"]
    rows = {r["market"]: r for r in dossier["markets"]}
    assert len(rows) == 5
    for market, ref, epic, close in (
        (_TECH, _IFD, _IEN, "26001"), (Market.US_CRUDE, "CC.D.CL.UEF.IP", oil, "8001"),
    ):
        row = rows[market.value]
        assert row["reference_epic"] == ref
        history, = row["exact_history"]
        assert history["epic"] == epic and history["source"] == "PRICE_M1"
        assert history["frames"]["M1"]["close"] == close
        assert history["executable_quote"] is None
        assert history["utc_windows"][0]["minutes"] == 20
    notes = {n.epic: n for n in controller.decision_advice}
    assert notes.keys() == set(epics), controller.status
    assert notes[_IEN].view == "FAVOR_LONG"
    assert all(
        (n.generation, n.environment, n.account_ref) == controller._session and n.model == model
        for n in notes.values()
    )
    assert all(n.view == "NO_EDGE" for epic, n in notes.items() if epic != _IEN)
    _flush(controller)
    archived, = _recorded(journal, "market_plan_analysis")
    recovered = archived_market_commentary(archived.payload["result"])
    assert recovered.model == model
    assert len(recovered.sources) == 25
    assert len(recovered.plans) == 5
    reservations = _recorded(journal, "market_watch_openai_reservation")
    assert len(reservations) == (2 if automatic else 0)
    _now[0] += timedelta(minutes=5)
    controller._tick()
    note = next(n for n in controller.decision_advice if n.epic == _IEN)
    assert note.status == "EXPIRED" and note.view == "NO_EDGE"
    assert controller._cached and controller._cached[1].model == model
    controller.set_session(replace(_header(), account_id="SECOND-FIXTURE"))
    assert controller._session == (_header().generation_id, "demo", other)
    assert not controller.decision_advice and controller._cached is None
    if proof_dir := os.environ.get("TRADINGIG_PROOF_DIR"):
        filename = "gpt-auto.json" if automatic else "gpt-manuel.json"
        (Path(proof_dir) / filename).write_text(json.dumps({
            "automatic": automatic, "auto_budget_reservations": len(reservations),
            "expired_at_five_minutes": note.status == "EXPIRED",
            "model_shared_across_phases": model,
            "other_account_minutes_excluded": 40,
            "scope_checked": ["generation", "demo", "opaque_ig_account_ref"],
            "cache_cleared_on_account_change": controller._cached is None,
            "synthetic": True, "as_of_utc": _NOW.isoformat(),
            "prompt": MARKET_PLANS_PROMPT_VERSION,
            "markets": sorted(rows), "request_bytes_utf8": sizes,
            "web_citations": len(citations),
            "proof_count_in_archive": len(recovered.sources),
            "recommendations": {
                epic: [note.status, note.view] for epic, note in notes.items()
            },
            "prices": {
                m: {h["epic"]: h["frames"]["M1"].get("close") for h in row["exact_history"]}
                for m, row in rows.items()
            },
        }, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def test_maximal_five_dossiers_keep_dates_and_links_inside_both_limits():
    records, rows = [], []
    for market in Market:
        snapshot = _snapshot(market)
        candles = tuple(
            _bar(NOW - timedelta(minutes=m), 24000 + m)
            for m in range(8300, 0, -1)
        )
        snapshot = replace(
            snapshot, horizons=tuple(
                replace(horizon, candles=candles[-8:]) for horizon in snapshot.horizons
            ),
        )
        terms = tuple(
            ContractTerms(
                f"IX.{idx}.{'A' * 110}", ProductType.CASH_OR_DFB,
                minimum_size=Decimal("1.234567890"), point_value=Decimal("1.23"), expiry="X" * 48,
            ) for idx in range(8)
        )
        events = tuple(source_entry(
            WatchItem(
                f"{market}:{idx}", "Économie " * 100, "Actualités générales " * 8,
                f"https://example.test/{'x' * 345}/{market}/{idx}", ContextCategory.OTHER, NOW,
                published_at_utc=NOW - timedelta(minutes=1), markets=(market,),
            )
        ) for idx in range(8))
        records.extend(events)
        row = dossier_market(snapshot, (), terms, events)
        histories = [summarize_history(snapshot.reference_epic, candles, NOW, source="CHART_M1")]
        for item in histories:
            add_reactions(item, candles, events)
        row["exact_history"] = histories
        rows.append(row)
    sent = {"as_of_utc": NOW.isoformat(), "markets": rows, "sources": records}
    model = "fixture"
    research = WebResearchResult("markets", model, "Éléments en français " * 200, tuple(
        (f"https://example.org/{i}/" + "a" * 1950, f"Édition {i} " + "é" * 280)
        for i in range(24)
    ))
    bodies = []

    def fixture(_url, _headers, body, *_args):
        bodies.append(body)
        analysis = {
            "summary": "Comparaison des cinq marchés", "priority_market": None,
            "plans": [{
                "market": row["market"], "narrative": "Surveillance", "scenarios": [_scenario()],
                "advice": _neutral_advice(),
            } for row in rows],
        }
        return _response([_message(json.dumps(analysis))])

    answer = analyze_market_plans(
        sent, api_key=SecretValue("fixture"), model=model, transport=fixture, research=research,
    )
    assert len(bodies) == 1 and len(bodies[0]) <= 96_000
    packet = json.loads(json.loads(bodies[0])["input"])
    wire = packet["dossier"]
    assert len(json.dumps(wire, ensure_ascii=False, separators=(",", ":")).encode()) <= 64_000
    assert len(wire["markets"]) == 5
    assert len(packet["sources"]) == 24
    assert len(wire["sources"]) == 40
    assert all(len(r["exact_history"][0]["utc_windows"]) == 6 for r in wire["markets"])
    assert all(r["published_at_utc"] and r["first_received_at_utc"] for r in wire["sources"])
    assert len(answer.sources) == 64
    assert len(answer.sources[-1].url) > 1950
    assert len(answer.sources[0].url) > 345
    if proof_dir := os.environ.get("TRADINGIG_PROOF_DIR"):
        (Path(proof_dir) / "gpt-stress.json").write_text(json.dumps({
            "synthetic": True, "markets": len(rows), "local_sources": len(wire["sources"]),
            "web_citations": len(packet["sources"]), "request_bytes_utf8": len(bodies[0]),
            "wire_dossier_bytes_utf8": len(json.dumps(
                wire, ensure_ascii=False, separators=(",", ":"),
            ).encode()),
        }, indent=2) + "\n", encoding="utf-8")


def _rumour():
    return replace(
        _item("Rumour of a new tariff from @SocialAuthor", "https://x.com/SocialAuthor/status/1"),
        verification="unconfirmed",
    )


@pytest.mark.parametrize(("automatic", "limit", "expected"), [
    (True, 4, 1), (False, 4, 0), (True, 0, 0), (True, 1, 0),
])
def test_unconfirmed_story_prompts_one_budgeted_verification_only(
    workspace, automatic, limit, expected,
):
    new, now, journal, _ = workspace
    searches = []

    def fixture(dossier, **kw):
        searches.append((_research_focus(dossier), dossier["sources"], kw["origin"]))
        kw["on_dispatch"]("plans_web")
        kw["on_dispatch"]("plans_structured")
        return _analysis(dossier, **kw)

    controller = new(fixture, automatic=automatic, allowance=limit)
    controller.quotes.clear()
    controller.set_followed((_IEN,))
    revision = controller._revision
    rumour = _rumour()
    feed = MarketWatchSnapshot(True, False, False, (rumour,), ())
    controller.set_watch(feed)
    controller._tick()
    _wait(lambda: controller.can_analyze)
    assert len(searches) == expected
    assert controller._revision == revision
    assert controller.decision_advice == ()
    if expected:
        first, = searches
        prompt, evidence, origin = first
        assert origin == "automatic" and evidence == []
        assert "UNCONFIRMED" in prompt and "Droits de douane" in prompt
        assert "SocialAuthor" not in prompt and "x.com" not in prompt
        assert not controller._new_leads(now[0])
    now[0] += timedelta(minutes=16)
    duplicate = replace(rumour, item_id="repost", source_url="https://example.net/reprint")
    controller.set_watch(replace(feed, events=(duplicate,)))
    controller._tick()
    _wait(lambda: controller.can_analyze)
    _flush(controller)
    assert len(searches) == expected
    assert len(_recorded(journal, "market_watch_openai_reservation")) == 2 * expected
    assert not _recorded(journal, "demo_decision_v1")


@pytest.mark.parametrize(("code", "issue"), [
    ("AI_PROVIDER_REFUSED", "REFUSED"), ("TIMEOUT", "TIMEOUT"), ("AI_PLAN_INVALID", "INVALID"),
    ("CONNECTION_REFUSED", "ERROR"), ("INVALID_JSON", "INVALID"),
])
def test_provider_failures_are_distinguishable(workspace, code, issue):
    new, _now, _journal, _ = workspace

    def analyze(_dossier, **_kw):
        raise OpenAIContextProviderError("offline", reason_code=code)

    controller = new(analyze)
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    assert controller.advice_issue == issue
    assert controller.decision_advice == ()


def test_model_change_cancels_the_previous_answer_while_in_flight(workspace):
    new, _now, _journal, unblock = workspace
    dispatched = []

    def fixture(dossier, **kw):
        dispatched.append(kw["model"])
        assert unblock.wait(3)
        response = _analysis(dossier, **kw)
        item = next(p for p in response.plans if p.market == _TECH.value)
        return replace(response, plans=(
            replace(item, scenarios=(), advice=_opinion(dossier["sources"][0])),
        ))

    controller = new(fixture)
    controller.set_followed((_IEN,))
    controller.set_watch(MarketWatchSnapshot(True, False, False, (_item(),), ()))
    controller.analyze_now()
    _wait(lambda: bool(dispatched))
    settings = controller.config.trading_preferences
    controller.config.trading_preferences = replace(settings, market_plans_model="model-2")
    controller.set_preferences()
    unblock.set()
    _wait(lambda: controller.can_analyze)
    assert controller.decision_advice == ()
    assert controller._cached is None
    assert dispatched == [settings.market_plans_model]
