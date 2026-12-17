"""Reproduce the 08:27 France 40 geometry and its mirrored sell case offline."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_plans import (
    MarketPlan,
    MarketPlanScenario,
    MarketQuote,
    MarketSnapshot,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_plan_service import (
    build_level_plan,
    build_market_snapshot,
    update_market_plan,
)


def france_40_replay_case(side: SignalSide) -> tuple[MarketSnapshot, MarketPlan]:
    now = datetime(2026, 12, 15, 7, 27, tzinfo=UTC)
    epic = "IX.D.CAC.IMF.IP"
    ask = Decimal("8232.60")
    bid = ask - Decimal("2.50")
    level = Decimal("8230.00")
    zone_low, zone_high = Decimal("8229.61"), Decimal("8230.19")
    stop, target = Decimal("8227.04"), Decimal("8235.62")
    open_, high, low, close = Decimal("8229.80"), Decimal("8230.18"), Decimal("8229.65"), bid
    basis = ChartPriceBasis.BID
    if side is SignalSide.SELL:
        pivot = bid + ask
        level, zone_low, zone_high, stop, target = (
            pivot - level, pivot - zone_high, pivot - zone_low, pivot - stop, pivot - target,
        )
        open_, high, low, close = pivot - open_, pivot - low, pivot - high, pivot - close
        basis = ChartPriceBasis.ASK
    snapshot = build_market_snapshot(
        market=CanonicalUnderlyingId.FRANCE_40, reference_epic=epic, as_of_utc=now,
        m1_candles=(Candle(now - timedelta(minutes=1), open_, high, low, close, None),),
        quote=MarketQuote(epic, bid, ask, now, now, "fixture:08h27"), price_basis=basis,
        sources=("fixture:graphic-quote-and-assumed-spread", "fixture:intraminute-confirmation"),
    )
    formation = build_market_snapshot(
        market=snapshot.market, reference_epic=epic, as_of_utc=now - timedelta(seconds=1),
        m1_candles=(), price_basis=basis, sources=("fixture:predefined-levels",),
    )
    plan = build_level_plan(
        formation, side=side, scenario=MarketPlanScenario.BREAKOUT_RETEST,
        zone_low=zone_low, zone_high=zone_high, invalidation=stop, target=target, trigger=level,
    )
    return snapshot, update_market_plan(plan, snapshot)


def main() -> None:
    cases = []
    for side in (SignalSide.BUY, SignalSide.SELL):
        snapshot, plan = france_40_replay_case(side)
        assert snapshot.quote is not None and plan.economics is not None
        assert plan.economics.reward_risk is not None
        cases.append({
            "side": side.value,
            "case": "France 40 reconstructed" if side is SignalSide.BUY else "synthetic mirror",
            "as_of_utc": snapshot.as_of_utc.isoformat(),
            "bid": str(snapshot.quote.bid), "ask": str(snapshot.quote.ask),
            "zone_basis": plan.price_basis.value, "zone": [str(plan.zone_low), str(plan.zone_high)],
            "decision": plan.decision.value, "reason": plan.reason,
            "economic_entry": str(plan.economics.entry),
            "economic_limit": str(plan.economics.economic_limit),
            "risk_points": str(plan.economics.risk_points),
            "reward_points": str(plan.economics.reward_points),
            "reward_risk": str(plan.economics.reward_risk.quantize(Decimal("0.01"))),
            "assumptions": plan.economics.assumptions,
        })
    print(json.dumps(cases, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
