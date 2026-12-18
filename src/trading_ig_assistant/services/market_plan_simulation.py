"""Recheck an active plan and price a standalone, non-executable simulation."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.domain.adapter_contracts import AccountRef, OrderDirection
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_plans import (
    ContractAssessment,
    ContractAssessmentStatus,
    ContractTerms,
    MarketPlan,
    MarketPlanDecision,
    MarketSnapshot,
    require_plan_utc,
)
from trading_ig_assistant.domain.positions import PaperFillAssumptions, PaperQuote
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.domain.risk import AccountRiskState, PortfolioRiskSnapshot, RiskDecision
from trading_ig_assistant.domain.tickets import TicketDraft
from trading_ig_assistant.services.market_plan_service import (
    assess_contract,
    plan_conversion,
    update_market_plan,
)
from trading_ig_assistant.services.risk_engine import RiskEngine
from trading_ig_assistant.services.ticket_builder import TicketBuilder, TicketValidationError

_LOCAL = AccountRef("paper", "paper", "plans-simulation")

_PLAN_BLOCKERS = {
    "AWAIT_NEW_QUOTE": "Attendre la première cotation après la décision",
    "AWAIT_TRIGGER": "Déclencheur à surveiller",
    "AWAIT_PRICE_TRIGGER": "Seuil de déclenchement non franchi",
    "AWAIT_M1_CONFIRMATION": "Attendre une clôture M1 de confirmation",
    "AWAIT_RETEST": "Attendre le retour dans la zone",
    "SCHEDULED_EVENT_WAIT": "Fenêtre de prudence autour d’une annonce",
    "EVENT_REASSESSMENT_REQUIRED": "Recalculer le plan après l’annonce",
    "FRESH_REFERENCE_UNAVAILABLE": "Prix ou bougies de référence manquants ou périmés",
    "CLOSED_STRUCTURE_UNAVAILABLE": "Structure M5 indisponible",
    "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE": "Ratio gain/risque insuffisant au prix exécutable",
    "PLAN_EXPIRED": "Fenêtre d’entrée expirée",
    "STRUCTURE_REVISED": "Plan remplacé par une nouvelle structure",
    "STRUCTURE_INVALIDATED": "Niveau d’invalidation franchi",
    "MOVE_CONSUMED": "Cible déjà atteinte",
    "OPPOSING_HYPOTHESIS_CONFIRMED": "Scénario opposé confirmé",
}

_RISK_BLOCKERS = {
    "account_unconfirmed": "Compte de simulation non confirmé",
    "account_inactive": "Compte de simulation inactif",
    "invalid_equity": "Capital de simulation non valide",
    "fx_incomplete": "Conversion de devise indisponible",
    "exposure_incomplete": "Exposition non qualifiée",
    "loss_estimate_unknown": "Perte non chiffrée",
    "daily_loss_limit": "Plafond de perte journalière atteint",
    "per_trade_limit": "Risque supérieur au budget par opération",
    "global_exposure_limit": "Plafond de positions atteint",
    "underlying_exposure_limit": "Plafond de positions atteint sur ce marché",
    "duplicate_intent": "Proposition déjà comptabilisée",
}


@dataclass(frozen=True)
class PlanSimulation:
    ticket: TicketDraft | None
    reason: str
    detail: str
    risk: RiskDecision | None = None
    assessment: ContractAssessment | None = None


def simulation_portfolio(
    equity: Decimal | None, currency: str | None,
) -> PortfolioRiskSnapshot | None:
    """One hypothetical trade on a fresh book. No broker account or order permission."""
    if (
        equity is None or not equity.is_finite() or equity <= 0
        or not currency or not currency.strip()
    ):
        return None
    account = AccountRiskState(_LOCAL, currency, equity, equity, Decimal(0), True)
    return PortfolioRiskSnapshot(currency, (account,))


def _blocked(
    reason: str, message: str, assessment: ContractAssessment | None = None,
    risk: RiskDecision | None = None,
) -> PlanSimulation:
    return PlanSimulation(None, reason, f"Simulation bloquée · {message}", risk, assessment)


def _assessment_reason(assessment: ContractAssessment) -> str:
    reason = assessment.reasons[0]
    terms = assessment.terms
    if reason == "TRADING_COSTS_UNKNOWN":
        missing = [
            label for label, amount in (
                ("commission", terms.commission_per_unit_per_side),
                ("glissement", terms.slippage_points_per_side),
                ("financement", terms.financing_cost),
            ) if amount is None or not amount.is_finite() or amount < 0
        ]
        if missing:
            return "Coûts CFD à renseigner dans les paramètres · " + ", ".join(missing)
        return "Barème de commission non vérifié au stop ou à l’objectif"
    return {
        "PRODUCT_ACCESS_UNVERIFIED": "Accès au contrat ou statut du marché non confirmé",
        "PRODUCT_UNAVAILABLE": "Contrat inaccessible ou marché fermé",
        "EXACT_QUOTE_UNAVAILABLE": "Prix Bid/Ask indisponible sur le contrat exact",
        "CONTRACT_VALUES_UNKNOWN": "Taille, devise ou valeur du point non vérifiée",
        "PRICE_SCALE_UNVERIFIED": "Échelle des prix non vérifiée",
        "CURRENCY_CONVERSION_UNKNOWN": "Conversion de devise non vérifiée",
        "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE": "Ratio gain/risque insuffisant après coûts",
    }.get(reason, reason)


def _number(value: Decimal | None) -> str:
    return "—" if value is None else format(value, ".2f").replace(".", ",")


def simulate_plan(
    plan: MarketPlan, snapshot: MarketSnapshot, contracts: tuple[ContractTerms, ...], *,
    portfolio: PortfolioRiskSnapshot | None, as_of_utc: datetime,
) -> PlanSimulation:
    """Validate the reference CFD independently of the Scanner and any execution session."""
    require_plan_utc(as_of_utc)
    if plan.decision is not MarketPlanDecision.ACTIVE:
        return _blocked(plan.reason, _PLAN_BLOCKERS.get(plan.reason, "Plan non actif"))
    if not plan.trigger_confirmed or plan.side is SignalSide.FLAT:
        return _blocked("PLAN_NOT_ACTIVE", "Plan sans déclencheur actif")
    if not plan.created_at_utc <= as_of_utc < plan.entry_until_utc:
        return _blocked("PLAN_EXPIRED", "Fenêtre d’entrée expirée")
    if (
        snapshot.market is not plan.market or snapshot.reference_epic != plan.reference_epic
        or snapshot.price_basis is not plan.price_basis
        or not (plan.evaluated_at_utc or plan.created_at_utc) <= snapshot.as_of_utc <= as_of_utc
    ):
        return _blocked("SNAPSHOT_MISMATCH", "Référence ou chronologie des cours incompatible")
    quote = snapshot.quote
    if quote is None or quote.epic != plan.reference_epic or not quote.is_fresh_at(as_of_utc):
        return _blocked("FRESH_REFERENCE_UNAVAILABLE", "Prix Bid/Ask de référence absent ou périmé")
    if snapshot.market_status != "TRADEABLE":
        return _blocked("MARKET_NOT_TRADEABLE", "Marché fermé ou statut non vérifié")
    if not any(
        h.timeframe == "M5" and h.atr is not None and h.atr > 0
        and h.support is not None and h.resistance is not None
        and h.support.price < h.resistance.price
        for h in snapshot.horizons
    ):
        return _blocked("M5_UNAVAILABLE", "Structure M5 indisponible")
    if snapshot.event_risk not in (EventRisk.LOW, EventRisk.MEDIUM) or (
        snapshot.hold_until_utc is not None and as_of_utc < snapshot.hold_until_utc
    ):
        return _blocked("EVENT_RISK", "Calendrier non qualifié ou fenêtre de prudence active")
    if snapshot.context_reason not in ("WATCH_DIRECTIONAL", "WATCH_CALM"):
        return _blocked(snapshot.context_reason, "Veille insuffisante ou contradictoire")
    current = update_market_plan(plan, snapshot)
    if current.decision is not MarketPlanDecision.ACTIVE:
        return _blocked(current.reason, _PLAN_BLOCKERS.get(current.reason, "Plan à réexaminer"))

    if plan.suggested_contract and plan.suggested_contract != plan.reference_epic:
        return _blocked(
            "DIFFERENT_CONTRACT",
            f"Contrat proposé {plan.suggested_contract} distinct du CFD de référence "
            f"{plan.reference_epic} · aucune substitution",
        )
    matches = tuple(c for c in contracts if c.epic == plan.reference_epic)
    if len(matches) != 1 or not matches[0].followed:
        return _blocked("REFERENCE_NOT_FOLLOWED", f"CFD suivi exact requis · {plan.reference_epic}")
    contract = matches[0]
    if (
        contract.product_type is not ProductType.CASH_OR_DFB or not contract.verified_cfd
        or contract.source_market is not plan.market
    ):
        field = contract.missing_field or contract.qualification_issue
        return _blocked(
            "CFD_UNVERIFIED", "Identité, compte ou conditions du CFD non vérifiés"
            + (f" · {field}" if field else ""),
        )
    if contract.quote != quote:
        return _blocked("QUOTE_MISMATCH", "Le prix du CFD diffère de la cotation analysée")
    account = portfolio.account_state(_LOCAL) if portfolio else None
    if portfolio is None or account is None:
        return _blocked("PORTFOLIO_UNKNOWN", "Capital ou devise de simulation indisponible")
    fx = plan_conversion(contract, as_of_utc)
    if (
        account.currency != portfolio.reference_currency
        or contract.conversion_currency != account.currency
        or (contract.currency == account.currency and contract.conversion_rate != 1)
        or (contract.currency != account.currency and fx is None)
    ):
        return _blocked(
            "CURRENCY_MISMATCH", "Conversion du CFD vers le capital de simulation indisponible",
        )
    assessment = assess_contract(current, contract, as_of_utc=as_of_utc)
    if assessment.status is not ContractAssessmentStatus.COMPARABLE:
        return _blocked(assessment.reasons[0], _assessment_reason(assessment), assessment)

    economics = assessment.economics
    assert economics is not None
    assert contract.minimum_size is not None and contract.point_value is not None
    assert contract.commission_per_unit_per_side is not None
    assert contract.slippage_points_per_side is not None and contract.financing_cost is not None
    buy = plan.side is SignalSide.BUY
    builder = TicketBuilder()
    try:
        draft = builder.build(
            intent_id=f"simulation-{plan.plan_id}-{plan.activation_count}",
            account=_LOCAL, underlying_id=plan.market.value, signal_id=plan.plan_id,
            quote=PaperQuote(
                quote.epic, quote.observed_at_utc, quote.bid, quote.ask, contract.currency,
                provenance=quote.source,
            ),
            direction=OrderDirection.BUY if buy else OrderDirection.SELL,
            quantity=contract.minimum_size, point_value=contract.point_value,
            stop=economics.stop_exit, target=economics.target_exit, knockout=None,
            expires_at_utc=plan.entry_until_utc, financing_cost=contract.financing_cost,
            assumptions=PaperFillAssumptions(
                contract.commission_per_unit_per_side, contract.slippage_points_per_side,
            ),
        )
    except TicketValidationError:
        return _blocked("TICKET_INVALID", "Niveaux incompatibles avec les prix estimés", assessment)
    if fx is not None and draft.estimated_gain is not None:
        # Keep the draft in the risk book's currency. TicketBuilder.risk_request
        # recomputes the stop from its point value, so use the loss side there.
        loss, gain = fx.loss(draft.estimated_loss), fx.gain(draft.estimated_gain)
        draft = replace(
            draft, estimated_loss=loss, estimated_gain=gain,
            reward_risk_ratio=gain / loss if loss > 0 else None,
            spread_cost=fx.loss(draft.spread_cost), fee_estimate=fx.loss(draft.fee_estimate),
            slippage_estimate=fx.loss(draft.slippage_estimate),
            financing_cost=fx.loss(draft.financing_cost), point_value=fx.loss(draft.point_value),
        )
    if (
        draft.estimated_gain is None or draft.estimated_gain <= 0
        or assessment.target_gain is None or assessment.target_gain <= 0
        or assessment.stop_risk is None or draft.estimated_loss is None
        or round(draft.estimated_gain, 2) != round(assessment.target_gain, 2)
        or round(draft.estimated_loss, 2) != round(assessment.stop_risk, 2)
    ):
        return _blocked(
            "NET_RESULT_UNVERIFIED",
            "Gain net non positif ou montants du ticket incohérents", assessment,
        )
    risk = RiskEngine().evaluate(builder.risk_request(draft, maximum_ko_loss=None), portfolio)
    costs = (
        f"Perte estimée {_number(draft.estimated_loss)} {account.currency}"
        f" · budget {_number(risk.budget_reference)} {account.currency}"
    )
    if not risk.approved:
        reason = _RISK_BLOCKERS.get(risk.reasons[0].value, "Risque non validé")
        return _blocked("RISK_REJECTED", f"{reason} · {costs}", assessment, risk)
    fee_source = "barème IG DEMO" if contract.fee_minimum_notional else "paramètres"
    conversion = (
        f"Change EUR/USD {fx.bid} / {fx.offer} · frais estimés "
        f"{_number(fx.fee_rate * 100)} % inclus\n"
        if fx else ""
    )
    fraction = draft.estimated_loss / account.equity_current * 100
    quantity = format(draft.intent.quantity.normalize(), "f").replace(".", ",")
    detail = (
        f"Ticket simulé · {'Achat' if buy else 'Vente'} {quantity} × {quote.epic}"
        f" · entrée {_number(draft.entry_price)} · stop {_number(economics.stop_exit)}"
        f" · limite {_number(economics.target_exit)}\n{costs}"
        f" · risque {_number(fraction)} % du capital"
        f" · gain net estimé {_number(draft.estimated_gain)} {account.currency}\n"
        f"Coûts inclus ({account.currency}) · spread {_number(draft.spread_cost)}"
        f" · commission {_number(draft.fee_estimate)} ({fee_source})"
        f" · glissement {_number(draft.slippage_estimate)}"
        f" · financement {_number(draft.financing_cost)}\n"
        f"{conversion}Entrée {'ASK' if buy else 'BID'} · sorties {'BID' if buy else 'ASK'}"
        " · couverture non renseignée\n"
        "Portefeuille simulé indépendant · stop non garanti · aucun envoi à IG"
    )
    return PlanSimulation(draft, "SIMULATION_READY", detail, risk, assessment)
