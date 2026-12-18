import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlanAnalysis,
    MarketPlansAnalysis,
    MarketPlanScenario,
)
from trading_ig_assistant.app.projections.market_plan_inputs import (
    dossier_market,
    material_news_ids,
    source_entry,
    watch_inputs,
)
from trading_ig_assistant.app.projections.market_plan_recommendation import research_hypotheses
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_plans import (
    ContractTerms,
    MarketPlanDecision,
    MarketQuote,
)
from trading_ig_assistant.domain.market_plans import MarketPlanScenario as LocalScenario
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchConsensus,
    WatchItem,
    WatchSourceState,
    WatchValue,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.services.market_plan_service import (
    build_level_plan,
    build_market_snapshot,
    update_market_plan,
)

NOW = datetime(2026, 12, 16, 19, tzinfo=UTC)
FRANCE = CanonicalUnderlyingId.FRANCE_40
NASDAQ = CanonicalUnderlyingId.US_TECH_100


def _sentiment(market, *, last_hold=None):
    return MarketSentiment(
        market,
        NOW,
        SentimentHorizon.INTRADAY,
        None,
        DirectionalBias.UNKNOWN,
        "unknown",
        "unknown",
        EventRisk.UNKNOWN,
        "date_only",
        None,
        None,
        False,
        (),
        calendar_covered=True,
        last_hold_end_utc=last_hold,
    )


def _watch(*events, sources=(), sentiments=()):
    return MarketWatchSnapshot(True, False, False, events, sources, sentiments=sentiments)


def test_watch_health_and_material_calendar_depend_on_market_and_schedule():
    vacancy = WatchItem(
        "jobs",
        "Job vacancy",
        "Eurostat",
        "https://ec.europa.eu/jobs",
        ContextCategory.GROWTH,
        NOW,
        scheduled_date=NOW.date(),
        markets=(FRANCE,),
    )
    fed = WatchItem(
        "fed",
        "FOMC Meeting",
        "Federal Reserve Board",
        "https://www.federalreserve.gov/newsevents/calendar.htm",
        ContextCategory.CENTRAL_BANK,
        NOW,
        scheduled_at_utc=NOW + timedelta(minutes=5),
        markets=(NASDAQ,),
    )
    source = WatchSourceState(
        "eurostat-euro-indicators-atom",
        "Eurostat",
        "official",
        300,
        "available",
        last_success_at_utc=NOW,
        observed_items=10,
        useful_items=0,
    )
    before = NOW - timedelta(minutes=3)
    watch = _watch(
        vacancy,
        fed,
        sources=(source,),
        sentiments=(_sentiment(FRANCE, last_hold=before), _sentiment(NASDAQ)),
    )
    france, quiet, items = watch_inputs(watch, FRANCE, NOW)
    nasdaq, _, _ = watch_inputs(watch, NASDAQ, NOW)
    assert quiet and france.event_risk is EventRisk.LOW and items == (vacancy,)
    assert france.last_hold_end_utc == before
    assert nasdaq.event_risk is EventRisk.HIGH and nasdaq.next_event == fed
    assert nasdaq.hold_until_utc == NOW + timedelta(minutes=20)
    assert material_news_ids(watch, NOW) == {source_entry(fed)["source_id"]}
    assert watch_inputs(replace(watch, error="offline"), FRANCE, NOW) == (None, False, ())
    later = watch_inputs(watch, NASDAQ, NOW + timedelta(minutes=20))[0]
    assert later.last_hold_end_utc == NOW + timedelta(minutes=20)
    assert later.timing == "clear"


def test_release_carries_actual_consensus_dates_and_a_sanitized_link():
    value = WatchValue("us_real_gdp_annualized_qoq_pct", Decimal("2.8"), 2026, 4, True)
    consensus = WatchConsensus(
        replace(value, change_pct=Decimal("2.1"), advance_estimate=False),
        "https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/spf-q4-2026",
        NOW.date() - timedelta(days=1),
        NOW - timedelta(hours=25),
    )
    item = WatchItem(
        "gdp",
        "Gross domestic product advance estimate",
        "BEA",
        "https://www.bea.gov/news/release?account_id=private&api_key=secret&lang=en#token",
        ContextCategory.GROWTH,
        NOW,
        published_at_utc=NOW - timedelta(minutes=1),
        evidence_received_at_utc=NOW + timedelta(minutes=1),
        published_value=value,
        consensus=consensus,
        markets=(NASDAQ,),
    )
    evidence = source_entry(item)
    assert evidence["url"] == "https://www.bea.gov/news/release?lang=en"
    assert evidence["value"]["change_pct"] == "2.8"
    assert evidence["consensus"]["value"]["change_pct"] == "2.1"
    assert evidence["consensus"]["received_at_utc"] < evidence["published_at_utc"]
    assert evidence["published_at_utc"] < evidence["first_received_at_utc"]
    assert evidence["version_received_at_utc"] == (NOW + timedelta(minutes=1)).isoformat()


def test_material_revision_with_same_article_id_triggers_new_research():
    report = WatchItem(
        "same-id",
        "New tariffs on imports",
        "Official source",
        "https://example.test/announcement",
        ContextCategory.GEOPOLITICAL,
        NOW,
        markets=(FRANCE,),
    )
    then = NOW + timedelta(seconds=5)
    correction = replace(report, title="Government denies report", evidence_received_at_utc=then)
    old = material_news_ids(_watch(report), NOW)
    new = material_news_ids(_watch(correction), then)
    assert len(old) == len(new) == 1 and old != new
    assert material_news_ids(_watch(correction), NOW) == frozenset()


def _snapshot(market=FRANCE):
    epic = "IX.D.CAC.IMF.IP"
    candle = Candle(
        NOW - timedelta(minutes=1), Decimal("100"), Decimal("101"), Decimal("99"), Decimal("100.5")
    )
    return build_market_snapshot(
        market=market,
        reference_epic=epic,
        as_of_utc=NOW,
        m1_candles=(candle,),
        quote=MarketQuote(epic, Decimal("100.5"), Decimal("100.6"), NOW, NOW, "test:stream"),
    )


def test_five_market_packet_stays_inside_request_limit_and_links_shared_sources():
    records, rows = [], []
    for market in CanonicalUnderlyingId:
        snapshot = _snapshot(market)
        candle = snapshot.horizon("M1").candles[0]
        snapshot = replace(
            snapshot,
            horizons=tuple(
                replace(horizon, candles=(candle,) * 8) for horizon in snapshot.horizons
            ),
        )
        terms = tuple(
            ContractTerms(
                f"IX.{index}.{'A' * 110}",
                ProductType.CASH_OR_DFB,
                minimum_size=Decimal("1.234567890"),
                point_value=Decimal("1.23"),
                expiry="X" * 48,
            )
            for index in range(8)
        )
        events = tuple(
            source_entry(
                WatchItem(
                    f"{market}:{index}",
                    "Économie " * 100,
                    "Actualités générales " * 8,
                    f"https://example.test/{'x' * 345}/{market}/{index}",
                    ContextCategory.OTHER,
                    NOW,
                    published_at_utc=NOW - timedelta(minutes=1),
                    markets=(market,),
                )
            )
            for index in range(8)
        )
        assert all(events)
        records.extend(events)
        rows.append(dossier_market(snapshot, (), terms, events))
    packet = {"as_of_utc": NOW.isoformat(), "markets": rows, "sources": records}
    assert len(json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()) < 64_000
    assert len(records) == 40
    assert all(len(row["events"]) == 8 for row in rows)
    assert all(set(event) == {"source_id"} for row in rows for event in row["events"])


def test_research_waits_for_new_quote_and_scheduled_story_does_not_arm():
    snapshot = _snapshot()
    local = build_level_plan(
        snapshot, side=SignalSide.BUY, scenario=LocalScenario.STRUCTURE_REBOUND,
        zone_low=Decimal("100"), zone_high=Decimal("101"), invalidation=Decimal("97"),
        target=Decimal("106"), trigger=Decimal("100"),
    )
    sent = dossier_market(snapshot, (local,), (), ())
    scenario = MarketPlanScenario(
        "ACTIVE",
        "LONG",
        "Repli",
        "BID",
        "ENTER_ZONE",
        None,
        f"{local.plan_id}:zone",
        f"{local.plan_id}:invalidation",
        f"{local.plan_id}:target",
        15,
        ("Nouvelle cotation",),
        "Cassure du support",
        None,
        (),
        None,
    )
    analysis = MarketPlansAnalysis(
        "test",
        "v1",
        "Contexte",
        None,
        (MarketPlanAnalysis(FRANCE.value, "Détail", (scenario,)),),
        (),
    )
    received_at = NOW + timedelta(seconds=1)
    dossier = {"markets": [sent], "sources": []}
    assert not research_hypotheses(analysis, dossier, {FRANCE: snapshot}, received_at)[FRANCE]
    (plan,) = research_hypotheses(
        analysis, dossier, {FRANCE: snapshot}, received_at, current_plans={FRANCE: (local,)},
    )[FRANCE]
    assert plan.decision is MarketPlanDecision.WAIT and not plan.alert_armed
    assert plan.origin == "ai" and plan.created_at_utc == received_at
    quote_at = received_at + timedelta(seconds=1)
    fresh = replace(snapshot.quote, observed_at_utc=quote_at, received_at_utc=quote_at)
    current = update_market_plan(plan, replace(snapshot, as_of_utc=quote_at, quote=fresh))
    assert current.decision is MarketPlanDecision.ACTIVE and current.trigger_confirmed

    far = {"source_id": "future", "scheduled_at_utc": (NOW + timedelta(days=2)).isoformat()}
    for status in ("MATERIAL_SCHEDULED", "CONFIRMED"):
        scheduled = replace(scenario, event_status=status, event_source_ids=("future",))
        market_analysis = replace(analysis.plans[0], scenarios=(scheduled,))
        distant = research_hypotheses(
            replace(analysis, plans=(market_analysis,)),
            {**dossier, "sources": [far]},
            {FRANCE: snapshot},
            received_at,
            current_plans={FRANCE: (local,)},
        )
        assert distant[FRANCE] == ()
