"""Rejeu local du convertisseur. Aucune API, aucune base, aucun ordre."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlanAnalysis,
    MarketPlansAnalysis,
    _market_references,
    _parse_scenario,
)
from trading_ig_assistant.app.projections.market_plan_inputs import dossier_market
from trading_ig_assistant.app.projections.market_plan_recommendation import research_hypotheses
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_plans import ContractTerms, MarketPlanDecision, MarketQuote
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
    update_market_plan,
)

T = datetime(2026, 12, 17, 14, 0, tzinfo=UTC)
EPIC = "IX.D.CAC.IMF.IP"
MARKET = CanonicalUnderlyingId.FRANCE_40


def snap(when):
    end = when.replace(second=0)
    bars = []
    for i in range(120, 0, -1):
        ts = end - timedelta(minutes=i)
        wide = ts == T - timedelta(minutes=40)
        bars.append(Candle(ts, D(100), D(105 if wide else 101), D(97 if wide else 99), D(100)))
    quote = MarketQuote(EPIC, D("97.3"), D("97.4"), when, when, "fixture")
    view = build_market_snapshot(
        market=MARKET, reference_epic=EPIC, as_of_utc=when, m1_candles=tuple(bars),
        quote=quote, market_status="TRADEABLE",
    )
    return replace(view, event_risk=EventRisk.LOW)


def buy(plans):
    return next(p for p in plans if p.side is SignalSide.BUY)


def _packet(delta):
    source = buy(build_market_plans(snap(T)))
    sent = T + timedelta(seconds=delta)
    received = sent + timedelta(seconds=36)
    start = snap(sent)
    old = buy(build_market_plans(start, (source,)))
    assert old.plan_id == source.plan_id
    term = ContractTerms(EPIC, ProductType.CASH_OR_DFB, currency="EUR", source_market=MARKET)
    packet = {
        "as_of_utc": sent.isoformat(),
        "markets": [dossier_market(start, (old,), (term,), ())],
    }
    refs = _market_references(packet)[MARKET.value]
    k = source.plan_id
    if k + ":zone" not in refs.levels:
        assert delta >= 900
        assert all(not ref.startswith(k) for ref in refs.levels)
        assert not packet["markets"][0]["plans"]
        return None
    raw = dict(
        decision="CONDITIONAL", bias="LONG", scenario="Test local", trigger_basis="BID",
        trigger_operator="ENTER_ZONE", trigger_ref=None, zone_ref=k + ":zone",
        invalidation_ref=k + ":invalidation", target_ref=k + ":target",
        horizon_minutes=30, review_when=["Revoir sur nouveau cours"],
        counter_case="Support rompu", fact=None, source_ids=[], contract_id=None,
        event_status="NONE", event_source_ids=[], fact_published_at_utc=None,
        fact_available_at_utc=None,
    )
    parsed = _parse_scenario(raw, refs, {}, sent)
    analysis = MarketPlansAnalysis(
        "fixture", "v1", "Test", None,
        (MarketPlanAnalysis(MARKET.value, "Test", (parsed,)),), (),
    )
    current = snap(received)
    return packet, analysis, current, received, old, term


def test_expired_before_request_has_no_selectable_levels():
    assert _packet(910) is None


@pytest.mark.parametrize("delay", [890, 864])
def test_expired_before_or_exactly_on_receipt_is_ineligible(delay):
    packet, analysis, current, received, old, _ = _packet(delay)
    refusals = {}
    out = research_hypotheses(analysis, packet, {MARKET: current}, received, refusals)
    assert not out[MARKET]
    assert refusals[MARKET] == ["PLAN_EXPIRED"]
    assert update_market_plan(old, current).decision is MarketPlanDecision.DISCARDED


def test_valid_zone_requires_new_quote_and_cannot_outlast_its_origin():
    packet, analysis, current, received, old, _ = _packet(600)
    (created,) = research_hypotheses(analysis, packet, {MARKET: current}, received)[MARKET]
    assert not created.alert_armed and created.decision is MarketPlanDecision.WAIT
    assert created.entry_until_utc == created.expires_at_utc == old.entry_until_utc
    active = update_market_plan(created, snap(received + timedelta(seconds=1)))
    assert active.decision is MarketPlanDecision.ACTIVE
    end = update_market_plan(active, snap(old.entry_until_utc))
    assert end.decision is MarketPlanDecision.DISCARDED
    assert end.reason == "PLAN_EXPIRED" and not end.alert_armed


def test_crossing_and_reentry_or_replacement_during_research_never_revives_zone():
    packet, analysis, current, received, old, _ = _packet(600)
    drop = snap(received - timedelta(seconds=2))
    breach = replace(drop, quote=replace(drop.quote, bid=D(90), ask=D("90.1")))
    invalid = update_market_plan(old, breach)
    assert invalid.reason == "STRUCTURE_INVALIDATED"
    returned = update_market_plan(invalid, current)
    assert not dossier_market(current, (returned,), (), ())["plans"]
    for local, reason in (
        (returned, "STRUCTURE_INVALIDATED"),
        (replace(old, plan_id="replacement"), "STRUCTURE_REVISED"),
        (replace(old, revision=old.revision + 1, target=D(108)), "STRUCTURE_REVISED"),
        (replace(old, reference_epic="IX.D.NASDAQ.IEN.IP"), "STRUCTURE_REVISED"),
    ):
        refusals = {}
        out = research_hypotheses(analysis, packet, {MARKET: current}, received, refusals,
                                  current_plans={MARKET: (local,)})
        assert not out[MARKET]
        assert refusals[MARKET] == [reason]


def test_contract_and_direction_are_verified_again_without_rejecting_price_changes():
    packet, analysis, current, received, old, term = _packet(600)
    idea = replace(analysis.plans[0].scenarios[0], contract_id=term.epic)

    def convert(scenario, replacement):
        result = replace(analysis, plans=(replace(analysis.plans[0], scenarios=(scenario,)),))
        return research_hypotheses(
            result, packet, {MARKET: current}, received, current_plans={MARKET: (old,)},
            current_terms={MARKET: (replacement,)},
        )[MARKET]

    assert convert(idea, replace(term, quote=current.quote))
    assert not convert(idea, replace(term, currency="USD"))
    assert not convert(idea, replace(term, epic="IX.D.NASDAQ.IEN.IP"))
    assert not convert(idea, replace(term, direction=ProductDirection.SELL))
    assert not convert(replace(idea, bias="SHORT"), term)
