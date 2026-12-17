"""Deterministic builders for the human-approved scanner score bands."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from trading_ig_assistant.domain.analysis import (
    ConsensusStatus,
    DataState,
    ScannerResult,
    ScoreBand,
    ScoreComponent,
    ScoreComponentName,
    SignalSide,
    StrategyConsensus,
    StrategySignal,
)
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk, MacroRibbonState
from trading_ig_assistant.services.cfd_fx import CfdFxRate
from trading_ig_assistant.services.product_context_projection_service import (
    ProductContextLevel,
    ProductContextProjection,
)
from trading_ig_assistant.services.setup_scoring_service import (
    SetupScoringService,
    build_banded_score_component,
)


class MarketRiskState(StrEnum):
    VERY_LOW = "very_low"
    NORMAL = "normal"
    ELEVATED = "elevated"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


_EVENT_RISK_STATES = {
    EventRisk.HIGH: MarketRiskState.CRITICAL,
    EventRisk.MEDIUM: MarketRiskState.ELEVATED,
    EventRisk.LOW: MarketRiskState.NORMAL,
    EventRisk.UNKNOWN: MarketRiskState.UNKNOWN,
}


@dataclass(frozen=True)
class ScannerWatchEvidence:
    observed_at_utc: datetime
    news_score: int | None
    news_confidence: str
    news_provenance: tuple[str, ...]
    event_risk: EventRisk
    calendar_provenance: tuple[str, ...]
    neutral_coverage: bool = False
    # A scoped macro analysis may carry direction without a numeric sentiment score.
    directional_bias: DirectionalBias = DirectionalBias.UNKNOWN


class ScannerComponentService:
    """Build score components without calculating a broker command or probability."""

    def technical(self, consensus: StrategyConsensus) -> ScoreComponent:
        signals = consensus.signals
        provenance = _signal_provenance(signals)
        if consensus.status is ConsensusStatus.DIVERGENT:
            return _component(
                ScoreComponentName.TECHNICAL,
                ScoreBand.UNFAVORABLE,
                ("TECHNICAL_CONSENSUS_DIVERGENT", *consensus.reason_codes),
                provenance,
                veto=True,
            )
        if any(signal.data_state is DataState.INVALID for signal in signals):
            return _component(
                ScoreComponentName.TECHNICAL,
                ScoreBand.UNKNOWN,
                ("TECHNICAL_INPUT_INVALID",),
                provenance,
            )
        actionable = tuple(
            signal
            for signal in signals
            if signal.data_state is DataState.READY and signal.side is not SignalSide.FLAT
        )
        if len(actionable) >= 2 and all(signal.side is actionable[0].side for signal in actionable):
            return _component(
                ScoreComponentName.TECHNICAL,
                ScoreBand.EXCEPTIONAL,
                ("TECHNICAL_MULTI_STRATEGY_ALIGNED",),
                provenance,
            )
        if len(actionable) == 1 and all(signal.data_state is DataState.READY for signal in signals):
            return _component(
                ScoreComponentName.TECHNICAL,
                ScoreBand.FAVORABLE,
                ("TECHNICAL_SINGLE_ACTIONABLE_SIGNAL",),
                provenance,
            )
        if actionable:
            return _component(
                ScoreComponentName.TECHNICAL,
                ScoreBand.CAUTION,
                ("TECHNICAL_SIGNAL_WITH_INCOMPLETE_CONFIRMATION",),
                provenance,
            )
        if signals and all(signal.data_state is DataState.READY for signal in signals):
            return _component(
                ScoreComponentName.TECHNICAL,
                ScoreBand.CAUTION,
                ("TECHNICAL_NO_ACTIONABLE_SETUP",),
                provenance,
            )
        return _component(
            ScoreComponentName.TECHNICAL,
            ScoreBand.UNKNOWN,
            ("TECHNICAL_WARMING_UP",),
            provenance,
        )

    def reward_risk(self, signal: StrategySignal) -> ScoreComponent:
        provenance = signal.provenance
        if signal.entry_zone is None or signal.invalidation is None or signal.target is None:
            return _component(
                ScoreComponentName.REWARD_RISK,
                ScoreBand.UNKNOWN,
                ("REWARD_RISK_LEVELS_MISSING",),
                provenance,
            )
        entry = _conservative_entry(signal)
        if signal.side is SignalSide.BUY:
            risk = entry - signal.invalidation
            reward = signal.target - entry
        elif signal.side is SignalSide.SELL:
            risk = signal.invalidation - entry
            reward = entry - signal.target
        else:
            return _component(
                ScoreComponentName.REWARD_RISK,
                ScoreBand.UNKNOWN,
                ("REWARD_RISK_FLAT_SIGNAL",),
                provenance,
            )
        if risk <= 0 or reward <= 0:
            return _component(
                ScoreComponentName.REWARD_RISK,
                ScoreBand.UNFAVORABLE,
                ("REWARD_RISK_INVALID_GEOMETRY",),
                provenance,
                veto=True,
            )
        ratio = reward / risk
        if ratio >= Decimal("3"):
            band = ScoreBand.EXCEPTIONAL
        elif ratio >= Decimal("2"):
            band = ScoreBand.FAVORABLE
        elif ratio >= Decimal("1"):
            band = ScoreBand.CAUTION
        else:
            band = ScoreBand.UNFAVORABLE
        return _component(
            ScoreComponentName.REWARD_RISK,
            band,
            (f"REWARD_RISK_RATIO:{ratio.quantize(Decimal('0.0001'))}",),
            (*provenance, f"reward_risk_ratio:{ratio}"),
        )

    def execution_cost(
        self,
        *,
        estimated_cost: Decimal | None,
        potential_gross_gain: Decimal | None,
        provenance: tuple[str, ...] = (),
    ) -> ScoreComponent:
        if estimated_cost is None or potential_gross_gain is None:
            return _component(
                ScoreComponentName.EXECUTION_COST,
                ScoreBand.UNKNOWN,
                ("EXECUTION_COST_INPUT_MISSING",),
                provenance,
            )
        if estimated_cost < 0:
            raise ValueError("estimated execution cost must not be negative")
        if potential_gross_gain <= 0:
            return _component(
                ScoreComponentName.EXECUTION_COST,
                ScoreBand.UNFAVORABLE,
                ("EXECUTION_GAIN_NOT_POSITIVE",),
                provenance,
                veto=True,
            )
        ratio_percent = estimated_cost / potential_gross_gain * Decimal("100")
        if ratio_percent <= Decimal("5"):
            band = ScoreBand.EXCEPTIONAL
        elif ratio_percent <= Decimal("10"):
            band = ScoreBand.FAVORABLE
        elif ratio_percent <= Decimal("20"):
            band = ScoreBand.CAUTION
        else:
            band = ScoreBand.UNFAVORABLE
        return _component(
            ScoreComponentName.EXECUTION_COST,
            band,
            (f"EXECUTION_COST_PERCENT:{ratio_percent.quantize(Decimal('0.01'))}",),
            (*provenance, f"execution_cost_percent:{ratio_percent}"),
        )

    def data_quality(
        self,
        *,
        state: DataState,
        quality: Decimal | None,
        fresh: bool | None,
        continuous: bool | None,
        provenance: tuple[str, ...] = (),
    ) -> ScoreComponent:
        if state is DataState.INVALID or fresh is False or continuous is False:
            reasons = ["DATA_QUALITY_INVALID"]
            if fresh is False:
                reasons.append("DATA_STALE")
            if continuous is False:
                reasons.append("DATA_DISCONTINUOUS")
            return _component(
                ScoreComponentName.DATA_QUALITY,
                ScoreBand.UNFAVORABLE,
                tuple(reasons),
                provenance,
                veto=True,
            )
        if state is DataState.WARMING_UP or quality is None or fresh is None or continuous is None:
            return _component(
                ScoreComponentName.DATA_QUALITY,
                ScoreBand.UNKNOWN,
                ("DATA_QUALITY_INSUFFICIENT",),
                provenance,
            )
        if not Decimal("0") <= quality <= Decimal("1"):
            raise ValueError("data quality must be between zero and one")
        if quality >= Decimal("0.95"):
            band = ScoreBand.EXCEPTIONAL
        elif quality >= Decimal("0.80"):
            band = ScoreBand.FAVORABLE
        elif quality >= Decimal("0.50"):
            band = ScoreBand.CAUTION
        else:
            band = ScoreBand.UNFAVORABLE
        return _component(
            ScoreComponentName.DATA_QUALITY,
            band,
            (f"DATA_QUALITY_RATIO:{quality}",),
            (*provenance, f"data_quality:{quality}"),
            veto=band is ScoreBand.UNFAVORABLE,
        )

    def market_risk(
        self,
        risk_state: MarketRiskState,
        *,
        observed_at_utc: datetime | None = None,
        provenance: tuple[str, ...] = (),
    ) -> ScoreComponent:
        band = {
            MarketRiskState.VERY_LOW: ScoreBand.EXCEPTIONAL,
            MarketRiskState.NORMAL: ScoreBand.FAVORABLE,
            MarketRiskState.ELEVATED: ScoreBand.CAUTION,
            MarketRiskState.CRITICAL: ScoreBand.UNFAVORABLE,
            MarketRiskState.UNKNOWN: ScoreBand.UNKNOWN,
        }[risk_state]
        timestamp_provenance = (
            (f"market_risk_observed_at:{observed_at_utc.isoformat()}",)
            if observed_at_utc is not None
            else ()
        )
        return _component(
            ScoreComponentName.MARKET_RISK,
            band,
            (f"MARKET_RISK_{risk_state.value.upper()}",),
            (*provenance, *timestamp_provenance),
            veto=risk_state is MarketRiskState.CRITICAL,
        )

    def market_risk_from_macro(
        self,
        state: MacroRibbonState | None,
    ) -> ScoreComponent:
        """Project the validated event-risk proxy without conflating direction and safety."""

        if state is None:
            return self.market_risk(
                MarketRiskState.UNKNOWN,
                provenance=("macro_state:unavailable",),
            )
        return self.market_risk(
            _EVENT_RISK_STATES[state.event_risk],
            observed_at_utc=state.generated_at_utc,
            provenance=(
                "market_risk_proxy:event_risk",
                f"macro_event_risk:{state.event_risk.value}",
                *state.provenance,
            ),
        )

    def market_risk_with_watch(
        self, macro_risk: ScoreComponent, watch: ScannerWatchEvidence | None,
    ) -> ScoreComponent:
        if watch is None or watch.event_risk is EventRisk.UNKNOWN:
            return macro_risk
        watch_risk = self.market_risk(
            _EVENT_RISK_STATES[watch.event_risk], observed_at_utc=watch.observed_at_utc,
            provenance=watch.calendar_provenance,
        )
        if macro_risk.score is not None and (
            watch_risk.score is None or macro_risk.score <= watch_risk.score
        ):
            return macro_risk
        return watch_risk

    def context_from_watch(
        self, signal: StrategySignal, context: ScoreComponent, risk: ScoreComponent,
        watch: ScannerWatchEvidence,
    ) -> ProductContextProjection | None:
        score = watch.news_score
        if signal.side is SignalSide.FLAT or context.veto:
            return None
        if score is None and watch.directional_bias not in (
            DirectionalBias.BULLISH, DirectionalBias.BEARISH,
        ):
            return None
        if score == 0:
            if (
                not watch.neutral_coverage or context.band is ScoreBand.UNFAVORABLE
                or watch.event_risk not in (EventRisk.LOW, EventRisk.MEDIUM)
            ):
                return None
            return ProductContextProjection(
                level=ProductContextLevel.CAUTION,
                components=("Veille à jour, sans signal directionnel",),
                reason_codes=("NEWS_NEUTRAL",),
                provenance=watch.news_provenance,
            )
        bullish = (
            score > 0 if score is not None else watch.directional_bias is DirectionalBias.BULLISH
        )
        aligned = bullish == (signal.side is SignalSide.BUY)
        if aligned and context.score is not None:
            return None
        if not aligned:
            level = ProductContextLevel.UNFAVORABLE
            reason = "NEWS_OPPOSES_TECHNICAL"
        elif (
            risk.band not in (ScoreBand.FAVORABLE, ScoreBand.EXCEPTIONAL)
            or watch.news_confidence not in {"medium", "high"}
        ):
            level = ProductContextLevel.CAUTION
            reason = "NEWS_CONFIRMS_TECHNICAL_CAUTION"
        else:
            level = ProductContextLevel.ALIGNED
            reason = "NEWS_CONFIRMS_TECHNICAL"
        return ProductContextProjection(
            level=level,
            components=(
                f"veille: {score:+d}/100 ({watch.news_confidence})" if score is not None
                else f"macro: {watch.directional_bias.value}",
            ),
            reason_codes=(reason,),
            provenance=watch.news_provenance,
        )

    def score_signals(
        self,
        consensus: StrategyConsensus,
        context_component: ScoreComponent,
        *,
        fresh: bool,
        continuous: bool,
        market_risk_state: MarketRiskState = MarketRiskState.UNKNOWN,
        market_risk_component: ScoreComponent | None = None,
        product_spread: Decimal | None = None,
        fee_per_unit_per_side: Decimal | None = None,
        fee_source: str = "manual_fee_per_unit_per_side",
        cost_issues: tuple[str, ...] = (),
        product_point_value: Decimal | None = None,
        fx_rate: CfdFxRate | None = None,
        execution_price_scale_verified: bool = False,
        component_weights: Mapping[ScoreComponentName, Decimal] | None = None,
        candidate_threshold: Decimal = Decimal("75"),
        watch_threshold: Decimal = Decimal("60"),
        context_by_signal: Mapping[str, ScoreComponent] | None = None,
    ) -> tuple[ScannerResult, ...]:
        """Build honest per-signal results; unavailable components keep totals unavailable."""

        if context_component.name is not ScoreComponentName.CONTEXT:
            raise ValueError("context_component must be the context score component")
        technical = self.technical(consensus)
        if (
            market_risk_component is not None
            and market_risk_component.name is not ScoreComponentName.MARKET_RISK
        ):
            raise ValueError("market_risk_component must be the market-risk score component")
        market_risk = market_risk_component or self.market_risk(market_risk_state)
        scoring = SetupScoringService(
            candidate_threshold=candidate_threshold,
            watch_threshold=watch_threshold,
        )
        results = []
        selected_contexts = context_by_signal or {}
        for signal in consensus.signals:
            context = selected_contexts.get(signal.signal_id, context_component)
            execution_cost = self._signal_execution_cost(
                signal,
                product_spread=product_spread,
                fee_per_unit_per_side=fee_per_unit_per_side,
                fee_source=fee_source,
                product_point_value=product_point_value, fx_rate=fx_rate,
                price_scale_verified=execution_price_scale_verified,
            )
            if execution_cost.score is None and cost_issues:
                execution_cost = replace(
                    execution_cost, reason_codes=(*execution_cost.reason_codes, *cost_issues),
                )
            data_quality = self.data_quality(
                state=signal.data_state,
                quality=signal.data_quality,
                fresh=fresh,
                continuous=continuous,
                provenance=signal.provenance,
            )
            components = (
                technical,
                context,
                self.reward_risk(signal),
                market_risk,
                execution_cost,
                data_quality,
            )
            if component_weights is not None:
                components = tuple(
                    replace(
                        component,
                        weight=component_weights.get(component.name, component.weight),
                    )
                    for component in components
                )
            if "NEWS_NEUTRAL" in context.reason_codes:
                weighted_setup = tuple(
                    replace(component, weight=Decimal(0))
                    if component.name is ScoreComponentName.CONTEXT else component
                    for component in components
                )
                if any(component.weight for component in weighted_setup):
                    components = weighted_setup
                else:
                    components = tuple(
                        replace(
                            component, veto=True,
                            reason_codes=(*component.reason_codes, "NEUTRAL_WITHOUT_SETUP_WEIGHT"),
                        ) if component.name is ScoreComponentName.CONTEXT else component
                        for component in components
                    )
            results.append(scoring.score(signal, components))
        return tuple(results)

    def _signal_execution_cost(
        self,
        signal: StrategySignal,
        *,
        product_spread: Decimal | None,
        fee_per_unit_per_side: Decimal | None,
        fee_source: str,
        product_point_value: Decimal | None,
        fx_rate: CfdFxRate | None,
        price_scale_verified: bool,
    ) -> ScoreComponent:
        if not price_scale_verified:
            return self.execution_cost(
                estimated_cost=None,
                potential_gross_gain=None,
                provenance=("execution_price_scale:unverified",),
            )
        if product_spread is not None and product_spread < 0:
            raise ValueError("product spread must not be negative")
        if fee_per_unit_per_side is not None and fee_per_unit_per_side < 0:
            raise ValueError("fee per unit per side must not be negative")
        if product_point_value is not None and (
            not product_point_value.is_finite() or product_point_value <= 0
        ):
            raise ValueError("a product point value must be positive and finite")
        fees_in_points = (
            fee_per_unit_per_side * Decimal(2) / (product_point_value or Decimal(1))
            if fee_per_unit_per_side is not None else None
        )
        estimated_cost = (
            product_spread + fees_in_points
            if product_spread is not None and fees_in_points is not None
            else None
        )
        potential_gross_gain = _potential_gross_gain(signal)
        if (
            fx_rate is not None and estimated_cost is not None
            and potential_gross_gain is not None and potential_gross_gain > 0
        ):
            # Both point amounts share the same multiplier (size × point value).
            # Price costs at the adverse side and charge conversion once on the target.
            potential_gross_gain /= fx_rate.offer
            estimated_cost = fx_rate.loss(estimated_cost) + potential_gross_gain * fx_rate.fee_rate
        provenance = tuple(
            item
            for item in (
                "execution_price_scale:verified",
                f"conversion_fee_rate:{fx_rate.fee_rate}" if fx_rate else None,
                f"conversion_bid_offer:{fx_rate.bid}/{fx_rate.offer}" if fx_rate else None,
                f"product_spread:{product_spread}" if product_spread is not None else None,
                (
                    f"{fee_source}:{fee_per_unit_per_side}"
                    if fee_per_unit_per_side is not None
                    else None
                ),
                "round_trip_fee_sides:2" if fee_per_unit_per_side is not None else None,
                f"product_point_value:{product_point_value}"
                if product_point_value is not None else None,
                f"round_trip_fee_points:{fees_in_points}"
                if fees_in_points is not None and product_point_value is not None else None,
            )
            if item is not None
        )
        return self.execution_cost(
            estimated_cost=estimated_cost,
            potential_gross_gain=potential_gross_gain,
            provenance=provenance,
        )


def _conservative_entry(signal: StrategySignal) -> Decimal:
    assert signal.entry_zone is not None
    if signal.side is SignalSide.BUY:
        return signal.entry_zone[1]
    return signal.entry_zone[0]


def _potential_gross_gain(signal: StrategySignal) -> Decimal | None:
    if signal.entry_zone is None or signal.target is None:
        return None
    entry = _conservative_entry(signal)
    if signal.side is SignalSide.BUY:
        return signal.target - entry
    if signal.side is SignalSide.SELL:
        return entry - signal.target
    return None


def _signal_provenance(signals: tuple[StrategySignal, ...]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            item
            for signal in signals
            for item in (
                f"signal:{signal.signal_id}",
                f"strategy:{signal.strategy_id}",
                *signal.provenance,
            )
        )
    )


def _component(
    name: ScoreComponentName,
    band: ScoreBand,
    reasons: tuple[str, ...],
    provenance: tuple[str, ...],
    *,
    veto: bool = False,
) -> ScoreComponent:
    return build_banded_score_component(
        name,
        band,
        reason_codes=tuple(dict.fromkeys(reasons)),
        provenance=tuple(dict.fromkeys(provenance)),
        veto=veto,
    )
