"""Present market, contract and execution evidence in the same consultative view."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_plans import (
    ContractAssessment,
    MarketHorizon,
    MarketPlan,
    MarketSnapshot,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType
from trading_ig_assistant.services.market_plan_service import compare_contracts
from trading_ig_assistant.ui.pages.market_plans_panel import MarketPlanRow, MarketPlansPanel
from trading_ig_assistant.ui.pages.trading_workspace import StatusPart

_NAMES = {
    CanonicalUnderlyingId.US_TECH_100: "US Tech 100",
    CanonicalUnderlyingId.FRANCE_40: "France 40",
    CanonicalUnderlyingId.GERMANY_40: "Allemagne 40",
    CanonicalUnderlyingId.SPOT_GOLD: "Or Spot",
    CanonicalUnderlyingId.US_CRUDE: "Pétrole US",
}
_DECISIONS = {
    "ACTIVE": "Actif",
    "CONDITIONAL": "Conditionnel",
    "WAIT": "Attendre",
    "REJECT_AT_PRICE": "Écarté au prix",
    "DISCARDED": "Écarté",
    "UNAVAILABLE": "Indisponible",
}
_DECISION_TONES = {
    "ACTIVE": "ready",
    "CONDITIONAL": "waiting",
    "WAIT": "waiting",
    "REJECT_AT_PRICE": "blocked",
    "DISCARDED": "blocked",
    "UNAVAILABLE": "blocked",
}
_CONTEXT_TONES = {
    "WATCH_CALM": "ready",
    "WATCH_DIRECTIONAL": "ready",
    "WATCH_DIRECTION_UNKNOWN": "waiting",
    "WATCH_CONTRADICTORY": "waiting",
}
_RISK_STATUS = {
    EventRisk.LOW: StatusPart("Faible · calendrier suivi", "ready"),
    EventRisk.MEDIUM: StatusPart("Modéré · annonce à surveiller", "waiting"),
    EventRisk.HIGH: StatusPart("Élevé · réévaluation requise", "blocked"),
    EventRisk.UNKNOWN: StatusPart("Inconnu · preuves insuffisantes", "blocked"),
}
_SCENARIOS = {
    "BREAKOUT_RETEST": "Cassure et retest",
    "STRUCTURE_REBOUND": "Rebond sur un niveau",
    "OBSERVATION": "Observation",
}
_TRIGGERS = {
    "RETEST_M1": "Retest confirmé par une clôture M1",
    "AT_OR_ABOVE": "Cotation au niveau ou au-dessus",
    "AT_OR_BELOW": "Cotation au niveau ou en dessous",
    "ENTER_ZONE": "Entrée de la cotation dans la zone",
    "CLOSE_AT_OR_ABOVE": "Clôture M1 au niveau ou au-dessus",
    "CLOSE_AT_OR_BELOW": "Clôture M1 au niveau ou en dessous",
}
_REASONS = {
    "BARRIER_STOP_ESTIMATE_FIXED_KO_SPREAD_BEFORE_FEES": (
        "Stop projeté à KO et spread constants, hors frais et glissement"
    ),
    "BARRIER_QUOTES_NOT_SYNCHRONIZED": "Référence et Barrière à coter au même instant",
    "BARRIER_STOP_AT_OR_BEYOND_KO": "Stop situé au niveau du KO ou au-delà",
    "BARRIER_STOP_PREMIUM_OUTSIDE_QUOTE_MODEL": "Prime projetée au stop hors du modèle",
    "BARRIER_TARGET_PRICE_UNAVAILABLE": "Gain à la cible indéterminé",
    "STRUCTURE_REVISED": "Plan remplacé par la nouvelle structure",
    "AWAIT_TRIGGER": "Déclencheur à surveiller",
    "AWAIT_M1_CONFIRMATION": "Attendre une clôture M1 de confirmation",
    "AWAIT_PRICE_TRIGGER": "Attendre le franchissement du niveau",
    "AWAIT_RETEST": "Attendre le retour dans la zone",
    "AWAIT_NEW_QUOTE": "Attendre une cotation après la décision",
    "FRESH_REFERENCE_UNAVAILABLE": "Attendre des prix et bougies récents",
    "CLOSED_STRUCTURE_UNAVAILABLE": "Structure M5 indisponible",
    "CONFIRMED_IN_ZONE": "Déclencheur confirmé dans la zone",
    "SCHEDULED_EVENT_WAIT": "Annonce majeure · réévaluer après la fenêtre",
    "EVENT_REASSESSMENT_REQUIRED": "Recalculer après la publication",
    "INSUFFICIENT_REWARD_AT_EXECUTABLE_PRICE": "Gain trop faible au prix exécutable",
    "OPPOSING_HYPOTHESIS_CONFIRMED": "L’autre scénario est confirmé",
    "PLAN_EXPIRED": "Plan expiré · attendre une nouvelle structure",
    "STRUCTURE_INVALIDATED": "Niveau d’invalidation franchi",
    "MOVE_CONSUMED": "Le marché a déjà atteint la cible",
    "MARKET_QUOTE_UNAVAILABLE": "Cours exécutable indisponible",
    "REFERENCE_HISTORY_STALE": "Historique de référence périmé",
    "REFERENCE_QUOTE_UNAVAILABLE": "Cotation simultanée Bid et Ask indisponible",
    "WATCH_CALM": "Veille calme",
    "WATCH_DIRECTIONAL": "Fait directionnel observé",
    "WATCH_DIRECTION_UNKNOWN": "Biais d’actualité indéterminé",
    "WATCH_UNAVAILABLE": "Veille non disponible",
    "WATCH_CONTRADICTORY": "Faits contradictoires",
    "BREAK_BELOW_SUPPORT": "Rupture du support",
    "BREAK_ABOVE_RESISTANCE": "Rupture de la résistance",
    "REFERENCE_PRICE_IN_ZONE": "Retour du prix de référence dans la zone",
    "M1_CONFIRMS": "Clôture M1 de confirmation",
    "PRICE_TRIGGER": "Franchissement du niveau",
    "NEW_STRUCTURE": "Nouvelle structure",
    "FRESH_REFERENCE": "Cotation fraîche",
    "SPREAD_NARROWS_IN_ZONE": "Spread resserré dans la zone",
    "NEW_CONFIRMED_PULLBACK": "Nouveau repli confirmé",
    "FRESH_CONTINUOUS_M5": "Série M5 clôturée et continue",
    "INVALIDATION_OR_TARGET": "Stop ou cible",
    "EXACT_QUOTE_UNAVAILABLE": "Cours du contrat absent ou périmé",
    "CONTRACT_TERMS_UNKNOWN": "Conditions du contrat incomplètes",
    "TRADING_COSTS_UNKNOWN": "Coûts complets indisponibles",
    "PRODUCT_UNAVAILABLE": "Contrat fermé ou indisponible",
    "PRICE_SCALE_UNVERIFIED": "Échelle du prix à vérifier",
    "PRODUCT_ACCESS_UNVERIFIED": "Accès au contrat à vérifier",
    "DERIVATIVE_DIRECTION": "Sens incompatible ou non attesté",
    "OPTION_TARGET_PREMIUM_UNKNOWN": "Prime à la cible indéterminée",
    "STOP_AND_TARGET_PREMIUM_MODEL_UNAVAILABLE": "Primes au stop et à la cible indéterminées",
    "CONTRACT_VALUES_UNKNOWN": "Taille, devise ou valeur du point indisponible",
    "KO_PREMIUM_BEFORE_FEES": "Prime à risque au KO, hors frais",
    "KNOCK_OUT_UNKNOWN": "Niveau de knock-out indisponible",
    "OPTION_TERMS_UNKNOWN": "Strike ou échéance indisponible",
    "CURRENCY_CONVERSION_UNKNOWN": "Taux de change indisponible",
    "PLAN_NOT_CURRENT": "Plan indisponible ou expiré",
    "MARKET_LINK_UNVERIFIED": "Correspondance avec le marché à vérifier",
    "COMPARABLE_AT_MINIMUM_SIZE": "Comparé à la taille minimale",
    "EVENT_REASSESSMENT": "Réexaminer à la fin de la fenêtre",
    "FRESH_POST_EVENT_STRUCTURE": "Nouvelle structure après l’annonce",
    "MATERIAL_CONTEXT_CHANGED": "Nouvelle information importante",
}
_CONTRACT_LABELS = {
    "COMPARABLE": "Comparable",
    "REJECT_AT_PRICE": "Écarté au prix",
    "INCOMPATIBLE": "Incompatible",
    "UNAVAILABLE": "Comparaison indisponible",
}
_PRIORITY = {
    decision: index
    for index, decision in enumerate(
        (
            "ACTIVE",
            "CONDITIONAL",
            "REJECT_AT_PRICE",
            "WAIT",
            "DISCARDED",
            "UNAVAILABLE",
        )
    )
}


def render_market_plans(panel: MarketPlansPanel, controller: MarketPlansController) -> None:
    analysis = controller.analysis
    markets = {item.market: item for item in analysis.plans} if analysis else {}
    terms = controller.terms()
    rows = []
    for market, _epic in controller.references:
        name = _NAMES[market]
        snapshot = controller.snapshots.get(market)
        research = markets.get(market.value)
        planned = (*controller.assisted.get(market, ()), *controller.plans.get(market, ()))
        primary = min(planned, key=lambda item: _PRIORITY[item.decision], default=None)
        if snapshot is None or primary is None:
            rows.append(
                MarketPlanRow(
                    market.value,
                    name,
                    "Indisponible",
                    "—",
                    "—",
                    "En attente des données IG",
                    "—",
                    "Première cotation et bougies clôturées",
                    controller.access_label,
                    decision_tone="preparing",
                    motivation_tone="preparing",
                )
            )
            continue
        quote = snapshot.quote
        basis = snapshot.price_basis.value.upper()
        quote_line = (
            "Bid / Ask "
            + _price(quote.bid)
            + " / "
            + _price(quote.ask)
            + f" · {_at(quote.observed_at_utc)} · {quote.source}"
            + ("" if quote.is_fresh_at(snapshot.as_of_utc) else " · Archive / cours périmé")
            if quote is not None
            else "Bid et Ask simultanés en attente"
        )
        data_health = tuple(_reason(item) for item in snapshot.missing
                            if not item.startswith("HISTORY_"))
        gaps = tuple(
            f"{h.timeframe} après coupure" for h in snapshot.horizons if h.excluded_pre_gap
        )
        lines = [
            f"{name} · {controller.access_label}",
            "Statut ordre · Lecture seule dans cette vue",
            "",
        ]
        for plan in planned:
            lines.extend(_plan_lines(plan, basis))
        if research is not None and analysis is not None:
            lines.extend(("Recherche OpenAI · " + research.narrative, ""))
            for scenario in research.scenarios:
                disposition = _DECISIONS.get(scenario.decision, scenario.decision)
                lines.extend(
                    (
                        f"{disposition} · {scenario.scenario} · {scenario.horizon_minutes} min",
                        f"Scénario contraire · {scenario.counter_case}",
                    )
                )
                if scenario.fact:
                    lines.append("Fait ou hypothèse · " + scenario.fact)
                if scenario.event_status in ("CONFIRMED", "MATERIAL_SCHEDULED"):
                    lines.append("Événement sourcé dans l’analyse")
                if scenario.review_when:
                    lines.append("Réexaminer si · " + " / ".join(scenario.review_when))
                if scenario.contract_id:
                    lines.append("Contrat proposé par l’IA · " + scenario.contract_id)
            lines.append("")
        lines.append("Contrats IG · prix et montants évalués à la taille minimale")
        comparisons = compare_contracts(
            primary, terms.get(market, ()), as_of_utc=snapshot.as_of_utc,
            reference_quote=snapshot.quote,
        )
        if comparisons:
            lines.extend(_contract(item) for item in comparisons)
        else:
            lines.append("Contrats comparables indisponibles pour ce scénario")
        if data_health or gaps:
            lines.extend(("", "Données · " + " · ".join((*data_health, *gaps))))
        if outcomes := controller.outcomes.get(market):
            lines.extend(("", "Dernières issues observées"))
            lines.extend(f"{_at(at)} · {_reason(outcome)}" for at, outcome in outcomes)
        if snapshot.next_event and snapshot.next_event.source_url:
            sources = [(snapshot.next_event.title, snapshot.next_event.source_url)]
        else:
            sources = []
        if research is not None and analysis is not None:
            ids = {identity for item in research.scenarios for identity in item.source_ids}
            ids.update(
                identity for item in research.scenarios for identity in item.event_source_ids
            )
            sources.extend(
                (item.title, item.url) for item in analysis.sources if item.source_id in ids
            )
        annotations = tuple(
            (label, float(value), color)
            for label, value, color in (
                ("Zone basse", primary.zone_low, "#63aef8"),
                ("Zone haute", primary.zone_high, "#63aef8"),
                ("Invalidation", primary.invalidation, "#ff7d82"),
                ("Cible", primary.target, "#52d5ae"),
            )
            if value is not None
        )
        interval = snapshot.horizon("M5")
        if not interval.candles:
            interval = snapshot.horizon("M1")
        horizon_minutes = int(
            (primary.expires_at_utc - primary.created_at_utc).total_seconds() // 60
        )
        next_event = snapshot.next_event
        upcoming = f"{next_event.title} · {_at(next_event.scheduled_at_utc)}" if next_event else "—"
        review = (
            _at(primary.next_review_at_utc)
            if primary.next_review_at_utc
            else _reason(primary.review_when[0])
            if primary.review_when
            else _reason(primary.reason)
        )
        decision, motivation = _DECISIONS[primary.decision], _reason(primary.reason)
        decision_tone = motivation_tone = _DECISION_TONES[primary.decision]
        if primary.reason == "CLOSED_STRUCTURE_UNAVAILABLE":
            m5 = snapshot.horizon("M5")
            if m5.remaining_candles:
                motivation = _candle_progress(m5)
                decision_tone = motivation_tone = "preparing"
            elif "REFERENCE_HISTORY_STALE" in snapshot.missing:
                motivation = "Historique de référence périmé"
        if snapshot.event_risk is EventRisk.HIGH and next_event:
            motivation = f"{next_event.title} · {motivation}"
        elif research and research.scenarios:
            scenario = research.scenarios[0]
            if scenario.decision in ("WAIT", "REJECT_AT_PRICE") and scenario.event_status in (
                "CONFIRMED",
                "MATERIAL_SCHEDULED",
            ):
                fact = scenario.fact or "Événement sourcé"
                motivation = f"IA · {_DECISIONS[scenario.decision]} · {fact}"
                motivation_tone = _DECISION_TONES[scenario.decision]
        rows.append(
            MarketPlanRow(
                market.value,
                name,
                decision,
                _side(primary),
                f"{horizon_minutes} min" if primary.side is not SignalSide.FLAT else "—",
                motivation,
                upcoming,
                review,
                "\n".join(lines),
                tuple(
                    (c.timestamp.timestamp() + interval.interval_seconds, float(c.close))
                    for c in interval.candles[-48:]
                ),
                annotations,
                tuple(dict.fromkeys(sources)),
                f"{name} · Clôtures {interval.timeframe} · {basis}" if interval.candles else "",
                decision_tone=decision_tone,
                motivation_tone=motivation_tone,
                status_lines=_status_lines(snapshot, quote_line),
            )
        )
    if (
        analysis
        and analysis.priority_market
        and any(row.market == analysis.priority_market for row in rows)
    ):
        rows.sort(key=lambda row: row.market != analysis.priority_market)
    else:
        order = {_DECISIONS[key]: rank for key, rank in _PRIORITY.items()}
        rows.sort(key=lambda row: order[row.decision])
    focus = rows[0] if rows else None
    priority = "Analyse de marché · lecture seule"
    if focus and focus.decision != "Indisponible":
        priority = f"À surveiller · {focus.name} · {focus.motivation}"
    if not controller.enabled:
        rows, priority = [], "Plans de marché désactivés dans les paramètres"
    last_attempt = next((
        item for item in controller.openai_activity
        if item.kind in {"plans_web", "plans_structured"}
    ), None)
    status = (
        " · ".join(
            filter(
                None,
                (
                    controller.analysis_status,
                    f"Dernière tentative IA {_at(last_attempt.started_at_utc)}"
                    if last_attempt else "",
                    f"Dernier succès {_at(controller.last_success)}"
                    if controller.last_success
                    else "",
                    f"Prochaine vérification {_at(controller.next_automatic)}"
                    if controller.next_automatic
                    else "",
                    controller.journal_status,
                ),
            )
        )
        if controller.enabled
        else ""
    )
    panel.set_view(
        tuple(rows), priority=priority, status=status, can_analyze=controller.can_analyze
    )


def _status_lines(snapshot: MarketSnapshot, quote_line: str) -> tuple[tuple[StatusPart, ...], ...]:
    quote = snapshot.quote
    if quote is not None and quote.is_fresh_at(snapshot.as_of_utc):
        quote_status = StatusPart(quote_line, "ready")
    elif quote is not None:
        quote_status = StatusPart(quote_line, "waiting")
    else:
        quote_status = StatusPart(quote_line, "blocked")
    if "REFERENCE_HISTORY_STALE" in snapshot.missing:
        structure = StatusPart("Historique de référence périmé", "blocked")
    elif snapshot.horizon("M5").remaining_candles:
        structure = StatusPart("Préparation M5", "preparing")
    else:
        structure = StatusPart("Structure M5 disponible", "ready")
    counts = tuple(StatusPart(_candle_progress(item),
                              "preparing" if item.remaining_candles else "ready")
                   for item in snapshot.horizons)
    return (
        (StatusPart("Technique · Bougies clôturées consécutives"), structure, *counts),
        (StatusPart("Cotation"), quote_status),
        (StatusPart("Contexte"), StatusPart(_reason(snapshot.context_reason),
                                           _CONTEXT_TONES.get(snapshot.context_reason, "blocked"))),
        (StatusPart("Risque événementiel"), _RISK_STATUS[snapshot.event_risk]),
    )


def _plan_lines(plan: MarketPlan, basis: str) -> list[str]:
    source = "Analyse IA" if plan.origin == "ai" else "Structure technique"
    operation = {SignalSide.BUY: "Achat", SignalSide.SELL: "Vente"}.get(plan.side)
    lines = [
        " · ".join(
            filter(
                None,
                (
                    source,
                    operation,
                    _SCENARIOS[plan.scenario],
                    _DECISIONS[plan.decision],
                    _reason(plan.reason),
                ),
            )
        )
    ]
    if plan.zone_low is not None and plan.zone_high is not None:
        lines.extend(
            (
                f"Zone {basis} {_price(plan.zone_low)}–{_price(plan.zone_high)}"
                f" · invalidation {_price(plan.invalidation)} · cible {_price(plan.target)}"
                f" · expire {_at(plan.expires_at_utc)}",
            )
        )
    if plan.trigger is not None:
        lines.append(
            f"Déclencheur {'constaté' if plan.trigger_confirmed else 'à surveiller'}"
            f" · {_TRIGGERS[plan.trigger_operator]} · seuil {_price(plan.trigger)} {basis}",
        )
        if plan.counter_case:
            lines.append(f"Hypothèse contraire · {_reason(plan.counter_case)}")
    if plan.economics is not None:
        value = plan.economics
        entry_side = "Ask" if plan.side is SignalSide.BUY else "Bid"
        lines.append(
            f"Entrée {entry_side} {_price(value.entry)} · gain {_price(value.reward_points)} points"
            f" · perte {_price(value.risk_points)} points · {_price(value.reward_risk)} R",
        )
        lines.append(
            f"Prix limite économique {_price(value.economic_limit)}"
            f" · spread {_price(value.quoted_spread)}"
            " · hors frais et glissement",
        )
    return [*lines, ""]


def _contract(item: ContractAssessment) -> str:
    term = item.terms
    product = {
        ProductType.CASH_OR_DFB: "CFD",
        ProductType.BARRIER: "Barrière",
        ProductType.OPTION: "Option",
    }.get(term.product_type, term.product_type.value)
    pieces = [term.epic, product, _CONTRACT_LABELS[item.status]]
    if term.direction is not ProductDirection.UNKNOWN:
        pieces.append(term.direction.value.title())
    if term.quote is not None:
        pieces.append(
            f"{_price(term.quote.bid)} / {_price(term.quote.ask)}"
            f" · spread {_price(term.quote.spread)}"
        )
    if term.minimum_size is not None:
        pieces.append(f"min. {_price(term.minimum_size)}")
    if term.knock_out is not None:
        pieces.append(f"KO {_price(term.knock_out)}")
    if term.strike is not None:
        pieces.append(f"strike {_price(term.strike)}")
    if term.expiry:
        pieces.append(f"échéance {term.expiry}")
    if term.point_value is not None:
        pieces.append(f"{_price(term.point_value)} {term.currency or ''}/point")
    if item.stop_risk is not None:
        pieces.append(f"perte au stop {_price(item.stop_risk)} {item.currency or ''}")
    if item.premium_at_risk is not None:
        label = "Risque au KO" if term.product_type is ProductType.BARRIER else "Prime exposée"
        pieces.append(f"{label} {_price(item.premium_at_risk)} {item.currency or ''}")
    if item.target_gain is not None:
        pieces.append(f"gain net estimé {_price(item.target_gain)} {item.currency or ''}")
    if item.additional_cost_amount is not None:
        pieces.append(
            f"coûts hors spread {_price(item.additional_cost_amount)} {item.currency or ''}"
        )
    if item.risk_gap:
        pieces.append("risque de saut au stop")
    return " · ".join((*pieces, *(_reason(reason) for reason in item.reasons)))


def _side(plan: MarketPlan) -> str:
    return {SignalSide.BUY: "Haussier", SignalSide.SELL: "Baissier"}.get(plan.side, "—")


def _at(value: datetime | None) -> str:
    return value.strftime("%d/%m %H:%M:%S UTC") if value else "—"


def _candle_progress(horizon: MarketHorizon) -> str:
    count = f"{horizon.timeframe} {len(horizon.candles)}/{horizon.required_candles}"
    remaining = horizon.remaining_candles
    return f"{count} ({remaining} à recevoir)" if remaining else count


def _price(value: Decimal | None) -> str:
    return format(value, ".2f").replace(".", ",") if value is not None else "—"


def _reason(code: str) -> str:
    return _REASONS.get(code, code.replace("_", " ").lower())
