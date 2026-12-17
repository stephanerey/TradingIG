"""Reproduce the price-to-draft path from closed minutes, with no prequalified signal."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from trading_ig_assistant.app.config import AppConfig, IGEnvironment, ScannerExecutionCostConfig
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.market_plan_inputs import terms_by_market
from trading_ig_assistant.app.qt_catalogue_controller import _merge_followed_details
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.instruments import MarketDetails
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_plans import MarketPlanDecision, MarketQuote
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.risk import ExposureState, RiskRejectionReason
from trading_ig_assistant.domain.trading_preferences import PlanCostEstimate, TradingPreferences
from trading_ig_assistant.persistence.paper_session_codec import _decode_ticket, _encode_ticket
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
)
from trading_ig_assistant.services.market_plan_simulation import simulate_plan, simulation_portfolio
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

T0 = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
MARKET = CanonicalUnderlyingId.FRANCE_40
PORTFOLIO = simulation_portfolio(D(10000), "EUR")
ESTIMATE = PlanCostEstimate(D("0.1"), D("0.25"))


def _scenario(market=MARKET, sign=1):
    epic = dict(INITIAL_IG_REFERENCE_EPICS)[market]
    candles = []
    for i in range(245):
        opening = D(8000 if sign == 1 else 8050) + sign * (i % 40 if i < 240 else i - 200)
        candles.append(Candle(
            T0 + (i - 245) * MINUTE, opening, opening + D("1.5"), opening - D("1.5"),
            opening + sign * D("0.5"),
        ))

    def observe(now):
        bid = candles[-1].close
        return build_market_snapshot(
            market=market, reference_epic=epic, as_of_utc=now, m1_candles=tuple(candles),
            quote=MarketQuote(epic, bid, bid + 1, now, now, "synthetic"),
            sentiment=score_market_sentiment(market, (), as_of_utc=now, calendar_covered=True),
            news_coverage_current=True, market_status="TRADEABLE",
        )

    initial = build_market_plans(observe(T0))
    values = (
        ("8044.5", "8045", "8040", "8040.6") if sign == 1
        else ("8005.5", "8010", "8005", "8009.4")
    )
    candles.append(Candle(T0, *map(D, values)))
    snapshot = observe(T0 + MINUTE)
    active, = (
        plan for plan in build_market_plans(snapshot, initial)
        if plan.decision is MarketPlanDecision.ACTIVE
    )
    assert active.side == (SignalSide.BUY if sign == 1 else SignalSide.SELL)
    return active, snapshot


def _terms(
    snapshot, *, size=D(1), point=D(1), fee=None, costs=ESTIMATE, currency="EUR",
    followed=True, identity=True, status="TRADEABLE", environment=IGEnvironment.DEMO,
    account="CFD", account_currency="EUR", epic=None, pip="1 Point", scale=1, currencies=None,
):
    epic = epic or snapshot.reference_epic
    now = snapshot.as_of_utc
    instrument = "COMMODITIES" if epic.startswith(("CC.", "CS.")) else "INDICES"
    raw = {
        "instrument": {
            "epic": epic if identity else "OTHER", "type": instrument, "expiry": "-",
            "unit": "CONTRACTS", "currencies": currencies or [{"code": currency}], "lotSize": 1,
            "contractSize": "1", "onePipMeans": pip, "valueOfOnePip": str(point),
            "forceOpenAllowed": True, "stopsLimitsAllowed": True,
        },
        "snapshot": {
            "marketStatus": status, "delayTime": 0, "bid": float(snapshot.quote.bid),
            "offer": float(snapshot.quote.ask), "scalingFactor": scale, "decimalPlacesFactor": 2,
        },
        "dealingRules": {
            "marketOrderPreference": "AVAILABLE_DEFAULT_OFF",
            "minDealSize": {"unit": "POINTS", "value": float(size)},
            "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": 4},
            "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 75},
        },
    }
    job = SimpleNamespace(
        generation=1, received_at=now, summaries=(),
        connection=SimpleNamespace(
            adapter=None, environment=environment, current_account_id="synthetic",
        ),
        details={epic: MarketDetails(epic, "Synthetic", raw)},
    )
    catalogue = _merge_followed_details(CatalogueVM(1, None, (), Availability.READY, now), job)
    config = AppConfig(
        scanner_execution_costs=ScannerExecutionCostConfig(cash_or_dfb_fee_per_unit_per_side=fee),
        trading_preferences=TradingPreferences(
            plan_estimates=((snapshot.market, costs),) if costs else (),
        ),
    )
    return terms_by_market(
        config, catalogue.rows, {snapshot.reference_epic: snapshot.quote}, account_currency,
        environment=environment, followed=(epic,) if followed else (), account_type=account,
    )[snapshot.market]


def _run(plan, snapshot, portfolio=PORTFOLIO, **kwargs):
    return simulate_plan(
        plan, snapshot, _terms(snapshot, **kwargs),
        portfolio=portfolio, as_of_utc=snapshot.as_of_utc,
    )


@pytest.mark.parametrize("market", list(CanonicalUnderlyingId))
@pytest.mark.parametrize("sign", [1, -1])
def test_closed_minutes_retest_contract_costs_risk_to_isolated_draft(market, sign):
    plan, snapshot = _scenario(market, sign)
    result = _run(plan, snapshot)
    assert result.reason == "SIMULATION_READY", result
    draft = result.ticket
    assert draft.intent.product_id == snapshot.reference_epic
    assert draft.intent.account.environment == "paper"
    assert draft.intent.expires_at_utc == plan.entry_until_utc
    assert draft.intent.signal_id == plan.plan_id
    assert result.assessment.terms.commission_source.startswith("ig_fr_cash_")
    assert result.assessment.terms.fee_minimum_notional == 300
    assert draft.fee_estimate == 0
    assert draft.spread_cost == 1 and draft.slippage_estimate == D("0.2")
    assert draft.financing_cost == D("0.25")
    assert draft.estimated_gain == result.assessment.target_gain
    assert draft.estimated_loss == result.assessment.stop_risk
    assert draft.estimated_loss == result.risk.estimated_loss_reference
    assert result.risk.approved and result.risk.budget_reference == 100
    assert "aucun envoi à IG" in result.detail
    other = _run(replace(plan, suggested_contract="SYNTHETIC.BARRIER"), snapshot)
    assert other.reason == "DIFFERENT_CONTRACT" and other.ticket is None
    unknown = _run(plan, snapshot, costs=None)
    assert unknown.reason == "TRADING_COSTS_UNKNOWN" and unknown.ticket is None
    assert "glissement" in unknown.detail and "financement" in unknown.detail


@pytest.mark.parametrize("sign", [1, -1])
def test_costs_native_units_spread_once_and_exit_basis(sign):
    plan, snapshot = _scenario(sign=sign)
    result = _run(plan, snapshot, size=D("0.5"), point=D(4), fee=D("0.35"))
    draft = result.ticket
    assert draft.intent.quantity == D("0.5")
    assert draft.point_value == 4 and draft.spread_cost == 2
    assert draft.financing_cost == D("0.125") and draft.fee_estimate == D("0.35")
    assert draft.slippage_estimate == D("0.4")
    bid = snapshot.quote.bid
    expected_loss = (abs(bid - plan.invalidation) + 1) * 2 + D("0.875")
    expected_gain = (abs(bid - plan.target) - 1) * 2 - D("0.875")
    assert draft.estimated_loss == result.risk.estimated_loss_reference == expected_loss
    assert draft.estimated_gain == expected_gain == result.assessment.target_gain
    assert draft.reward_risk_ratio == result.assessment.economics.reward_risk
    assert _decode_ticket(_encode_ticket(draft)) == draft


def test_native_default_currency_not_first_displayed_and_scaled_pip():
    plan, snapshot = _scenario(CanonicalUnderlyingId.SPOT_GOLD)
    options = dict(
        currencies=[{"code": "EUR", "isDefault": False}, {"code": "USD", "isDefault": True}],
        pip="0.01 Point", scale=100, fee=D("0.15"),
    )
    assert _run(plan, snapshot, **options).reason == "CURRENCY_MISMATCH"
    result = _run(
        plan, snapshot, account_currency="USD",
        portfolio=simulation_portfolio(D(10000), "USD"), **options,
    )
    assert result.assessment.terms.currency == "USD"
    assert result.ticket.fee_estimate == D("0.30")


@pytest.mark.parametrize(("options", "reason"), [
    (dict(identity=False), "CFD_UNVERIFIED"),
    (dict(pip="0.01 Point"), "CFD_UNVERIFIED"),
    (dict(account="OTHER"), "CFD_UNVERIFIED"),
    (dict(followed=False), "REFERENCE_NOT_FOLLOWED"),
    (dict(currency="USD"), "CURRENCY_MISMATCH"),
    (dict(environment=IGEnvironment.LIVE), "TRADING_COSTS_UNKNOWN"),
    (dict(status="CLOSED"), "PRODUCT_UNAVAILABLE"),
    (dict(fee=D(20)), "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE"),
])
def test_refusals_do_not_generate_drafts(options, reason):
    plan, snapshot = _scenario()
    result = _run(plan, snapshot, **options)
    assert result.reason == reason and result.ticket is None


def test_no_aliases_or_stale_quote_and_no_disappearing_calendar_or_watch():
    plan, snapshot = _scenario(CanonicalUnderlyingId.US_TECH_100)
    assert _run(plan, snapshot, epic="IX.D.NASDAQ.IEN.IP").reason == "REFERENCE_NOT_FOLLOWED"
    assert _run(plan, replace(snapshot, event_risk=EventRisk.UNKNOWN)).reason == "EVENT_RISK"
    assert _run(plan, replace(snapshot, context_reason="WATCH_UNAVAILABLE")).ticket is None
    for at, reason in (
        (snapshot.as_of_utc + MINUTE, "FRESH_REFERENCE_UNAVAILABLE"),
        (plan.entry_until_utc, "PLAN_EXPIRED"),
    ):
        result = simulate_plan(plan, snapshot, _terms(snapshot), portfolio=PORTFOLIO, as_of_utc=at)
        assert result.reason == reason and result.ticket is None


def test_published_commission_minimum_applies_at_stop_too():
    plan, snapshot = _scenario()
    size = D("0.03734")
    assert snapshot.quote.bid * size >= 300 > plan.invalidation * size
    result = _run(plan, snapshot, size=size)
    assert result.ticket is None and result.reason == "TRADING_COSTS_UNKNOWN"
    assert "barème" in result.detail.lower()


def test_portfolio_controls_apply_to_the_simulated_ticket():
    plan, snapshot = _scenario()
    assert _run(plan, snapshot, portfolio=simulation_portfolio(None, "EUR")).ticket is None
    small = _run(plan, snapshot, portfolio=simulation_portfolio(D(500), "EUR"))
    assert small.ticket is None and RiskRejectionReason.PER_TRADE_LIMIT in small.risk.reasons
    assert "supérieur au budget" in small.detail
    exposure = ExposureState("test", PORTFOLIO.accounts[0].account, MARKET.value)
    occupied = _run(plan, snapshot, portfolio=replace(PORTFOLIO, open_exposures=(exposure,)))
    assert occupied.ticket is None
    assert RiskRejectionReason.GLOBAL_EXPOSURE_LIMIT in occupied.risk.reasons


def test_spread_rejection_keeps_the_actual_plan_reason():
    plan, snapshot = _scenario()
    wide = replace(snapshot.quote, ask=snapshot.quote.bid + 20)
    snapshot = replace(snapshot, quote=wide)
    rechecked = _run(plan, snapshot)
    assert rechecked.ticket is None and "prix exécutable" in rechecked.detail
    assert rechecked.reason == "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE"
    rejected = next(
        p for p in build_market_plans(snapshot, (plan,)) if p.plan_id == plan.plan_id
    )
    assert _run(rejected, snapshot) == rechecked
