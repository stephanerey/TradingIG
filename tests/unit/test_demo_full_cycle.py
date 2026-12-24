"""A single deterministic chain from collection and closed prices to fake confirmation."""
import json
from dataclasses import asdict, replace
from datetime import timedelta
from decimal import Decimal

import pytest
from test_demo_decision_path import IEN, NOW, replay, trace
from test_market_advice import _opinion
from test_openai_market_plans import _message, _neutral_advice, _response, _scenario
from test_qt_market_plans_controller import _flush, _wait

from trading_ig_assistant.adapters.openai_market_plans import analyze_market_plans
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_watch import WatchItem, WatchResult, WatchSource
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.persistence.repositories import MarketCandleRepository
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.price_minute_archive import PriceMinute


@pytest.mark.parametrize("automatic", [False, True])
def test_watch_to_plans_to_ticket(tmp_path, monkeypatch, automatic):
    run = replay(tmp_path, monkeypatch, pattern="first")
    desk, journal = run.controller, run.journal
    assert run.review().assessment.decision.state == "WAIT_CONFIRMATION"
    calls = []

    def fixture(_url, _headers, body, *_args):
        request = json.loads(body)
        if "tools" in request:
            calls.append("web")
            return _response([
                {"type": "web_search_call", "status": "completed"},
                _message("Recherche fictive", annotations=[{
                    "type": "url_citation", "url": "https://example.org/a", "title": "Test",
                }]),
            ])
        calls.append("synthesis")
        dossier = json.loads(request["input"])["dossier"]
        tech = next(r for r in dossier["markets"] if r["market"] == Market.US_TECH_100.value)
        assert tech["exact_history"][0]["epic"] == IEN
        assert tech["exact_history"][0]["frames"]["M1"]["close"] == "8001"
        source = next(s for s in dossier["sources"] if s["title"] == fact.title)
        result = {
            "summary": "Scénario fictif", "priority_market": None, "plans": [{
                "market": row["market"], "narrative": "Observation", "scenarios": [_scenario()],
                "advice": asdict(_opinion(source)) if row is tech else _neutral_advice(),
            } for row in dossier["markets"]],
        }
        return _response([_message(json.dumps(result))])

    run.config.trading_preferences = replace(
        run.config.trading_preferences, market_plans_automatic=automatic, ai_daily_limit=2,
    )
    plans = MarketPlansController(
        run.config, MarketCandleRepository(journal._store), journal,
        key_reader=lambda: "offline", now=lambda: NOW,
        analyzer=lambda dossier, **kw: analyze_market_plans(dossier, transport=fixture, **kw),
    )
    plans._timer.stop()
    try:
        plans.advice_changed.connect(desk.set_decision_advice)
        header = run.runtime.read_account_header()
        plans.set_session(header)
        plans.set_followed((IEN,))
        rows = []
        for n in range(30, 0, -1):
            t = NOW - timedelta(minutes=n)
            value = Decimal(8001 if n == 1 else 8000)
            bid = Candle(t, value, value + 4, value - 4, value)
            ask = Decimal("0.9") + value
            rows.append(PriceMinute(
                plans._session[2], IEN, "USD", "-", "0" * 32,
                bid, Candle(t, ask, ask + 4, ask - 4, ask), t, t + timedelta(seconds=58),
                4, t + timedelta(minutes=1),
            )._event())
        journal.append_many(tuple(rows))
        fact = WatchItem(
            "fed", "FOMC cuts federal funds rate", "Fed",
            "https://www.federalreserve.gov/releases/", ContextCategory.CENTRAL_BANK,
            NOW - timedelta(seconds=15), published_at_utc=NOW - timedelta(seconds=30),
            markets=(Market.US_TECH_100,),
        )
        source = WatchSource(
            "federal-reserve-monetary-rss", "Fed", "official", 180, lambda _: WatchResult((fact,)),
        )
        service = MarketWatchService((source,), journal, now=lambda: NOW - timedelta(seconds=15),
                                     on_facts=desk.demo_guard.receive)
        service.collect(discovery_enabled=False, cancelled=lambda: False)
        watch = service.snapshot(running=True, busy=False, discovery_enabled=False)
        desk.set_evidence(header, run.runtime.read_scanner(), watch.sentiments, market_watch=watch)
        plans.set_watch(watch)
        plans._tick()
        _wait(lambda: len(plans.snapshots) == 5)
        if automatic:
            plans._tick()
        else:
            plans.analyze_now()
        _wait(lambda: plans.can_analyze)
        assert calls == ["web", "synthesis"], plans.status
        assert len(plans.decision_advice) == 1, plans.status
        assert not run.broker.writes
        analysis = run.review()
        assert analysis.without_advice == "WAIT_CONFIRMATION"
        assert analysis.assessment.advice == "FAVOR_LONG", analysis
        assert analysis.assessment.decision.state == "DEMO_ELIGIBLE"
        _flush(plans)
        assert not run.broker.writes
        result = run.run()
        assert result.status == "confirmed"
        assert len(run.broker.writes) == 1
        trace(run, result, "cycle-auto" if automatic else "cycle-manuel")
    finally:
        _wait(plans.close)
