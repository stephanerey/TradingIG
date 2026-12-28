"""Present market, contract and execution evidence in the same consultative view."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.adapters.openai_market_plans import MarketPlanAnalysis
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_plans import (
    ContractAssessment,
    MarketHorizon,
    MarketPlan,
    MarketPlanDecision,
    MarketSnapshot,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType
from trading_ig_assistant.services.market_plan_service import assess_contract, compare_contracts
from trading_ig_assistant.services.market_plan_simulation import PlanSimulation
from trading_ig_assistant.ui.pages.market_plans_panel import MarketPlanRow, MarketPlansPanel
from trading_ig_assistant.ui.pages.plan_alerts_page import local_stamp
from trading_ig_assistant.ui.pages.plan_evidence import (
    charges_text,
    clock,
    number,
    qualification_text,
    scanner_text,
)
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
    "RETEST_M1": "Retest et clôture M1 au seuil",
    "AT_OR_ABOVE": "Cotation au niveau ou au-dessus",
    "AT_OR_BELOW": "Cotation au niveau ou en dessous",
    "ENTER_ZONE": "Entrée de la cotation dans la zone",
    "CLOSE_AT_OR_ABOVE": "Clôture M1 au niveau ou au-dessus",
    "CLOSE_AT_OR_BELOW": "Clôture M1 au niveau ou en dessous",
}
_REASONS = {
    "ZONE_MISSING": "Zone absente ou remplacée",
    "ZONE_DIRECTION_CHANGED": "Sens de la zone modifié",
    "CONTRACT_CHANGED": "Contrat ou conditions modifiés",
    "EXACT_STRUCTURE_REQUIRED": "Structure propre au contrat requise",
    "WAIT": "L’IA conseille d’attendre",
    "REJECT_AT_PRICE": "Prix écarté par l’IA",
    "UNAVAILABLE": "Données insuffisantes",
    "UNCONFIRMED_EVENT": "Fait non confirmé ou simple annonce à venir",
    "SOURCE_UNKNOWN": "Source absente du dossier",
    "LEVEL_UNKNOWN": "Niveau ou contrat absent du dossier",
    "LEVELS_MISSING": "Niveaux incomplets",
    "TRIGGER_MISSING": "Direction ou déclencheur manquant",
    "PRICE_BASIS_MISMATCH": "Base de prix incompatible",
    "INVALID_GEOMETRY": "Zone, stop ou cible incompatibles",
    "UNSOURCED_FACT": "Fait sans source vérifiable",
    "FACT_DATE_INVALID": "Fait non disponible à cette date",
    "INVALID_HORIZON": "Horizon incorrect",
    "SCENARIO_INVALID": "Scénario non conforme",
    "SCENARIOS_MISSING": "Aucun scénario valide",
    "NARRATIVE_INVALID": "Commentaire absent ou trop long",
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
    "WATCH_CALM": "Veille couverte sans fait orienté",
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


def _decide(decision: str, english: bool) -> str:
    if english:
        return decision.replace("_", " ").capitalize()
    return _DECISIONS.get(decision, decision)


def _side(plan: MarketPlan, english: bool) -> str:
    return {
        SignalSide.BUY: "Buy" if english else "Achat",
        SignalSide.SELL: "Sell" if english else "Vente",
    }.get(plan.side, "")


def _opinion(research: MarketPlanAnalysis | None, english: bool) -> str:
    if not research or not research.scenarios:
        return "—"
    # Both cases are hypotheses. Never infer a directional recommendation from their order.
    labels = {
        "LONG": "Bullish" if english else "Haussier",
        "SHORT": "Bearish" if english else "Baissier",
        "NEUTRAL": "Neutral" if english else "Neutre",
        "UNKNOWN": "Unknown" if english else "Indéterminé",
    }
    scenarios = research.scenarios
    if all(s.decision == "WAIT" for s in scenarios):
        return "Wait" if english else "Attendre"
    if all(s.decision == "REJECT_AT_PRICE" for s in scenarios):
        return "Price rejected" if english else "Écarté au prix"
    views = {s.bias for s in scenarios}
    if len(views) > 1:
        return "Multiple views" if english else "Avis multiples"
    return labels.get(next(iter(views)), labels["UNKNOWN"])


# The controller reports its run state in French. Only local status lines use this
# mapping. Source titles, provider narratives, facts and account fields stay verbatim.
_CONTROLLER_TEXT = {
    "prochain créneau réservé aux Plans": "next reserved slot for Plans",
    "reprise au prochain créneau ou fait matériel": "resume at next slot or material event",
    "Attente de cotations récentes ou d’un événement matériel": "Waiting for quotes or news",
    "Échéance": "Next check", "historique consultable": "history available",
    "Analyse suspendue": "Analysis paused",
    "OpenAI indisponible": "OpenAI unavailable",
    "autorisation ou clé absente": "permission or key missing",
    "Automatique différé": "Automatic analysis deferred",
    "Manuel": "Manual", "Automatique": "Automatic",
    "Analyse des plans sur demande": "On-demand plans",
    "Plans automatiques": "Automatic plans", "Quota auto restant": "Auto quota remaining",
    "Clic manuel potentiellement facturé hors quota auto": "Manual API charges outside auto quota",
    "IG déconnecté": "IG disconnected", "analyse consultative": "advisory analysis",
    "En attente de la première analyse": "Waiting for first analysis",
    "En attente des données IG": "Waiting for IG data",
    "Connecter un compte IG pour analyser": "Connect an IG account for analysis",
    "Réglages mis à jour": "Settings updated",
    "préparation des séries IG": "preparing IG series",
    "Information récente": "New information", "scénario à réexaminer": "review scenario",
    "Analyse technique locale": "Local technical analysis",
    "recherche OpenAI disponible sur demande": "OpenAI research available on demand",
    "Recherche Web": "Web search", "Synthèse": "Synthesis",
    "synthèse des cinq marchés": "five-market synthesis",
    "en cours": "in progress", "Cycle expiré": "Cycle expired",
    "Recherche expirée": "Search expired", "Analyse expirée": "Analysis expired",
    "Fenêtre d’entrée expirée": "Entry window closed",
    "thèse conservée pour consultation": "thesis kept for review",
    "Relance disponible": "Retry available", "Reprise disponible": "Resume available",
    "recherche du": "research from", "Couverture Web dégradée": "Limited web coverage",
    "Dernière tentative IA": "Last AI attempt", "Dernier succès": "Last success",
    "Prochaine vérification": "Next check", "Analyse OpenAI validée": "OpenAI result validated",
    "hypothèses retenues à réception": "accepted scenarios at receipt",
    "hypothèse retenue à réception": "accepted scenario at receipt",
    "0 plan exploitable": "0 usable plans",
    "voir les motifs dans chaque fiche": "see individual market details",
    "aucune citation Web, couverture incertaine": "no web citations, coverage uncertain",
    "Réponse tardive archivée": "Late response archived",
    "réexamen nécessaire": "review required",
    "plafond nul": "zero quota", "deux unités nécessaires": "two units required",
    "plafond quotidien atteint": "daily quota reached",
    "intervalle de cinq minutes": "five-minute interval",
    "recherche déjà réservée": "request already reserved", "cycle programmé": "scheduled cycle",
}


def _status_text(text: str, english: bool) -> str:
    if english:
        for original, translated in _CONTROLLER_TEXT.items():
            text = text.replace(original, translated)
    return text


def _simulation_detail(simulated: PlanSimulation, english: bool) -> str:
    if not english:
        return simulated.detail
    if not simulated.ticket:
        return "Simulation blocked · " + _reason(simulated.reason, True)
    ticket = simulated.ticket
    currency = simulated.assessment.currency if simulated.assessment else "—"
    return (
        f"Simulated ticket · {ticket.intent.product_id} · entry {_price(ticket.entry_price)}"
        f" · estimated loss {_price(ticket.estimated_loss)} {currency}"
        f" · estimated net gain {_price(ticket.estimated_gain)} {currency}"
        f" · spread {_price(ticket.spread_cost)} {currency}"
        f" · commission {_price(ticket.fee_estimate)} {currency}"
        f" · slippage {_price(ticket.slippage_estimate)} {currency}"
        f" · financing {_price(ticket.financing_cost)} {currency}"
        " · independent simulation, unguaranteed stop, no order sent"
    )


def _distance(plan: MarketPlan, snapshot: MarketSnapshot, now: datetime) -> Decimal | None:
    quote = snapshot.quote
    if (
        quote is None or quote.epic != plan.reference_epic or not quote.is_fresh_at(now)
        or plan.zone_low is None or plan.zone_high is None
    ):
        return None
    level = quote.price(plan.price_basis)
    return max(Decimal(0), plan.zone_low - level, level - plan.zone_high)


def _preference(plan: MarketPlan, snapshot: MarketSnapshot | None, now: datetime):
    # Closed M1 proximity keeps the same scenario selected during ordinary quote ageing.
    bars = snapshot.horizon("M1").candles if snapshot else ()
    distance = Decimal("Infinity")
    if bars and plan.zone_low is not None and plan.zone_high is not None:
        level = bars[-1].close
        distance = max(Decimal(0), plan.zone_low - level, level - plan.zone_high)
    return (
        _PRIORITY[plan.decision], not plan.trigger_confirmed,
        plan.origin != "ai", distance, plan.plan_id,
    )


def _scenario_lines(plan: MarketPlan, snapshot: MarketSnapshot, now: datetime, english: bool):
    def t(fr, en):
        return en if english else fr

    source = t("IA", "AI") if plan.origin == "ai" else t("Technique", "Technical")
    basis = plan.price_basis.value.upper()
    quote = snapshot.quote
    distance = _distance(plan, snapshot, now)
    trends = " · ".join(f"{h.timeframe} {_trend(h.bias, english)}" for h in snapshot.horizons)
    head = " · ".join(filter(None, (
        source, _side(plan, english), _decide(plan.decision, english),
        _reason(plan.reason, english),
    )))
    lines = [head, trends]
    closed = snapshot.horizon("M5").candles
    if closed:
        bar = closed[-1]
        lines.append(t("Dernière M5", "Last M5") + f" {basis} {number(bar.close, english)}"
                     + t(" · variation ", " · change ") + number(bar.close - bar.open, english))
    if plan.zone_low is None or plan.zone_high is None:
        return lines
    state = t("inconnu", "unknown")
    if distance is not None and quote:
        state = (t("oui", "yes") if distance == 0 else
                 t("non, écart ", "no, gap ") + number(distance, english) + " pt")
        lines.append(f"{basis} {number(quote.price(plan.price_basis), english)}"
                     + " · " + clock(quote.observed_at_utc))
    if plan.decision is MarketPlanDecision.DISCARDED or now >= plan.entry_until_utc:
        return [*lines, t("Ancienne structure écartée", "Retired structure")]
    confirmed = t("confirmé", "confirmed") if plan.trigger_confirmed else t("en attente", "pending")
    label = t(_TRIGGERS[plan.trigger_operator], plan.trigger_operator.replace("_", " ").title())
    lines.extend((
        f"Zone {basis} {number(plan.zone_low, english)}–{number(plan.zone_high, english)}"
        + t(" · en zone ", " · inside ") + state,
        f"{label} {number(plan.trigger, english)} · {confirmed}",
        f"Invalidation {basis} {number(plan.invalidation, english)}"
        + t(" · cible ", " · target ") + f"{basis} {number(plan.target, english)}",
        t("Création ", "Created ") + clock(plan.created_at_utc)
        + t(" · entrée avant ", " · entry before ") + clock(plan.entry_until_utc),
    ))
    if distance is not None and plan.target is not None and quote:
        buy = plan.side is SignalSide.BUY
        gross = (plan.target - quote.price(plan.price_basis)) * (1 if buy else -1)
        lines.append(t("Brut ", "Gross ") + number(gross, english)
                     + t(" − spread constant ", " − constant spread ")
                     + number(quote.spread, english)
                     + " = " + number(gross - quote.spread, english)
                     + t(" pt avant autres coûts", " pts before other costs"))
        lines.append(t("Entrée → sorties ", "Entry → exits ")
                     + ("ASK → BID" if buy else "BID → ASK"))
    return lines


def _report_state(controller, research, english: bool) -> str:
    if research and research.scenarios:
        return _opinion(research, english)
    if getattr(controller, "_research", None) or getattr(controller, "_pending_origin", None):
        return "In progress" if english else "En cours"
    for code in ("TIMEOUT", "OUTPUT_LIMIT", "RATE_LIMIT", "NETWORK", "INVALID_RESPONSE"):
        if code in controller.status:
            return ("Failed" if english else "Échec") + " · " + code
    if "échec" in controller.status.lower() or "indisponible" in controller.status.lower():
        return "Unavailable" if english else "Indisponible"
    report = getattr(controller, "last_report", None)
    if report and not controller.analysis:
        if report.status == "expired":
            return "Expired" if english else "Expiré"
        return "History" if english else "Historique"
    if getattr(controller, "late_report", None):
        return "Late" if english else "Tardif"
    return "Not analysed" if english else "Sans bilan"


def _ai_history(controller, market, now, english, sources):
    def t(fr, en):
        return en if english else fr

    rows = []
    statuses = {
        "ready": t("Dernier bilan", "Last report"),
        "expired": t("Historique expiré", "Expired history"),
        "late": t("Réponse tardive", "Late response"),
        "invalidated": t("Bilan invalidé", "Invalidated report"),
        "historical": t("Historique", "History"),
    }
    for key in ("last_report", "late_report"):
        report = getattr(controller, key, None)
        if not report:
            continue
        result = report.analysis
        item = next((p for p in result.plans if p.market == market.value), None)
        if item is None:
            continue
        age = max(0, int((now - report.received_at_utc).total_seconds() // 60))
        kind = statuses.get(report.status, statuses["historical"])
        rows.append(f"{kind} · {clock(report.received_at_utc)} · {age} min · {result.model}")
        rows.append(f"{_opinion(item, english)} · {item.narrative}")
        ids = {i for s in item.scenarios for i in (*s.source_ids, *s.event_source_ids)}
        citations = [(s.title, s.url) for s in result.sources if s.source_id in ids]
        sources.extend(citations)
        rows.append("Sources · " + (", ".join(title for title, _ in citations)
                                   or t("aucune citation", "no citation")))
    if not rows and not controller.analysis:
        rows.append(t("Aucun bilan IA utilisable", "No usable AI report"))
    labels = {"rates": t("taux", "rates"), "dollar_index": t("indice dollar", "dollar index"),
              "eur_usd": "EUR/USD"}
    missing = getattr(controller, "fact_limits", ())
    if missing:
        rows.append(t("Sans source récente · ", "No recent source · ")
                    + ", ".join(labels.get(key, key) for key in missing))
    return rows


def _variant_states(controller, market, now, english):
    entries = []
    for epic, snapshot in getattr(controller, "contract_snapshots", {}).items():
        if snapshot.market != market:
            continue
        plans = controller.contract_plans.get(epic, ())
        plan = min(plans, key=lambda p: _preference(p, snapshot, now), default=None)
        if plan:
            bias = _trend(snapshot.horizon("M5").bias, english)
            entries.append((epic, (
                _decide(plan.decision, english), _reason(plan.reason, english), bias,
            )))
    return tuple(entries)


def _cached_assessment(controller, plan, term, now, english):
    """Only show a cached draft while its exact pricing inputs still match."""
    result = getattr(controller, "simulations", {}).get(plan.plan_id)
    if plan.decision is not MarketPlanDecision.ACTIVE or now >= plan.entry_until_utc:
        return None
    if not result or not result.ticket:
        return result
    if (
        term is None or not term.followed or not term.quote or not term.quote.is_fresh_at(now)
        or not result.assessment or result.assessment.terms != term
        or result.ticket.intent.product_id != term.epic
    ):
        return PlanSimulation(
            None, "REPRICE_REQUIRED",
            "Recheck price and contract" if english else "Prix et contrat à réévaluer",
        )
    return result


def _episode_lines(controller, market, epic, english):
    records = [e for e in getattr(controller, "receipts", {}).get(market, ())
               if e.payload.get("epic") == epic]
    for event in records[:3]:
        payload = event.payload
        state = payload.get("reason", "—") if english else payload.get("detail", "—")
        if payload.get("draft"):
            state = "historical draft" if english else "brouillon historique"
        yield (f"#{payload.get('episode', '—')} · {clock(event.timestamp_utc)} · "
               f"{payload.get('origin', '—')} · {payload.get('side', '—')} · {state}")


def _contract_cards(controller, market, reference, terms, primary, now, english):
    def t(fr, en):
        return en if english else fr

    cards, drafts = [], []
    for term in terms:
        if not term.followed and term.epic != reference:
            continue
        exact = term.epic == reference
        lines = [t("Contrat · ", "Contract · ") + term.epic]
        if not term.followed:
            lines.append(t("Référence hors favoris", "Reference outside favourites"))
        plan = primary
        snapshot = getattr(controller, "contract_snapshots", {}).get(term.epic)
        if not exact:
            lines.append(t("Niveaux de référence non transposables", "No level transfer"))
            plans = getattr(controller, "contract_plans", {}).get(term.epic, ())
            plan = min(plans, key=lambda p: _preference(p, snapshot, now), default=None)
            if snapshot and plan:
                lines += _scenario_lines(plan, snapshot, now, english)
                lines.append(t("Réexamen · ", "Review · ") + " / ".join(
                    _reason(code, english) for code in plan.review_when
                ))
                m5 = snapshot.horizon("M5")
                if m5.remaining_candles:
                    lines.append(_candle_progress(m5))
            else:
                lines.append(t("Bougies BID du contrat en attente", "Waiting for own BID series"))
        if term.product_type is ProductType.CASH_OR_DFB:
            lines.append(qualification_text(term, english))
        if plan:
            assessment = assess_contract(plan, term, as_of_utc=now)
            lines.append(_contract(assessment, english))
            if assessment.economics:
                lines.append(charges_text(term, english))
            result = _cached_assessment(controller, plan, term, now, english)
            if result:
                lines.append(_simulation_detail(result, english))
                if result.ticket and result.ticket.intent.product_id == term.epic:
                    drafts.append((term.epic, _side(plan, english)))
        scanner = getattr(controller, "scanner_rows", {}).get(term.epic)
        if scanner:
            lines.append(scanner_text(scanner, now, english))
        lines.extend(_episode_lines(controller, market, term.epic, english))
        cards.append((term.epic, "\n".join(filter(None, lines))))
    missing = {reference}
    variants = getattr(controller, "contract_snapshots", {})
    missing.update(epic for epic, snap in variants.items() if snap.market == market)
    for epic in sorted(missing - {epic for epic, _ in cards}):
        lines = [t("Fiche IG absente · ", "No IG contract data · ") + epic]
        if epic in variants:
            snapshot = variants[epic]
            plans = controller.contract_plans.get(epic, ())
            plan = min(plans, key=lambda p: _preference(p, snapshot, now), default=None)
            if plan:
                lines += _scenario_lines(plan, snapshot, now, english)
        lines.append(scanner_text(getattr(controller, "scanner_rows", {}).get(epic), now, english))
        lines.extend(_episode_lines(controller, market, epic, english))
        cards.append((epic, "\n".join(filter(None, lines))))
    return tuple(cards), tuple(drafts)


def render_market_plans(panel: MarketPlansPanel, controller: MarketPlansController) -> None:
    english = panel.english
    now = controller._now()
    if panel.integrated:
        panel.session_feed = getattr(controller, "seance", None)
        active_scope = tuple(
            plan for group in (controller.assisted, controller.plans)
            for market, plans in group.items()
            if controller.enabled and market in controller.snapshots
            for plan in plans
            if plan.market == market
            and (market, plan.reference_epic) in controller.references
            and plan.reference_epic == controller.snapshots[market].reference_epic
        )
        panel.alerts_page.update_alerts(controller._session, active_scope, now)
    analysis = controller.analysis
    markets = {item.market: item for item in analysis.plans} if analysis else {}
    terms = controller.terms()
    rows = []
    feed = getattr(controller, "seance", None)
    tracked = None
    if getattr(feed, "v2_monitoring", False) and hasattr(feed, "_targets"):
        tracked = {market for market, _ in feed._targets.values()}
    for market, epic in controller.references:
        if tracked is not None and market not in tracked:
            continue
        name = _NAMES[market] if not english else {
            CanonicalUnderlyingId.GERMANY_40: "Germany 40",
            CanonicalUnderlyingId.SPOT_GOLD: "Spot Gold",
            CanonicalUnderlyingId.US_CRUDE: "US Crude Oil",
        }.get(market, _NAMES[market])
        snapshot = controller.snapshots.get(market)
        research = markets.get(market.value)
        planned = (*controller.assisted.get(market, ()), *controller.plans.get(market, ()))
        # Only show the current reference. Late frames must not revive an expired entry.
        if panel.integrated:
            planned = tuple(
                replace(
                    plan, decision=MarketPlanDecision.DISCARDED, reason="PLAN_EXPIRED",
                    economics=None, review_when=("NEW_STRUCTURE",), next_review_at_utc=None,
                )
                if plan.decision is MarketPlanDecision.ACTIVE and now >= plan.entry_until_utc
                else plan
                for plan in planned
                if plan.market == market and plan.reference_epic == epic
                and snapshot is not None and snapshot.reference_epic == epic
            )
        planned = tuple(sorted(planned, key=lambda item: _preference(item, snapshot, now)))
        primary = next(iter(planned), None)
        cards, drafts = _contract_cards(
            controller, market, epic, terms.get(market, ()), primary, now, english,
        )
        if snapshot is None or primary is None:
            sources = []
            history = _ai_history(controller, market, now, english, sources)
            rows.append(
                MarketPlanRow(
                    market.value,
                    name,
                    "Unavailable" if english else "Indisponible",
                    "—",
                    "—",
                    "Waiting for IG data" if english else "En attente des données IG",
                    "—",
                    "First price and closed candles" if english
                    else "Première cotation et bougies clôturées",
                    _status_text(controller.access_label, english),
                    reference_epic=epic,
                    contract_details=cards, contract_drafts=drafts,
                    contract_states=_variant_states(controller, market, now, english),
                    ai_detail="\n".join(history), sources=tuple(dict.fromkeys(sources)),
                    opinion=_report_state(controller, research, english),
                    decision_tone="preparing",
                    motivation_tone="preparing",
                )
            )
            continue
        quote = snapshot.quote
        origin_labels = {"technical": "Technical", "ai": "AI"} if english else {
            "technical": "Technique", "ai": "IA",
        }
        basis = snapshot.price_basis.value.upper()
        quote_line = (
            "Bid / Ask "
            + _price(quote.bid)
            + " / "
            + _price(quote.ask)
            + f" · {_at(quote.observed_at_utc)} · {quote.source}"
            + ("" if quote.is_fresh_at(snapshot.as_of_utc) else
               " · Archive / stale" if english else " · Archive / cours périmé")
            if quote is not None
            else "Waiting for simultaneous Bid/Ask" if english
            else "Bid et Ask simultanés en attente"
        )
        data_health = tuple(_reason(item, english) for item in snapshot.missing
                            if not item.startswith("HISTORY_"))
        gaps = tuple(
            h.timeframe + (" after gap" if english else " après coupure")
            for h in snapshot.horizons if h.excluded_pre_gap
        )
        lines = [
            f"{name} · {_status_text(controller.access_label, english)}",
            "Order status · Read only in this view" if english
            else "Statut ordre · Lecture seule dans cette vue",
            ("Reference" if english else "Référence") + " · " + snapshot.reference_epic,
        ]
        price, chart = getattr(controller, "coverage", {}).get(
            snapshot.reference_epic, ("état inconnu", "état inconnu"),
        )
        lines.append(("Subscriptions" if english else "Abonnements")
                     + f" · PRICE {price} · CHART {chart}")
        refused = getattr(controller, "quote_refusals", {}).get(snapshot.reference_epic)
        if refused:
            lines.append(("Last quote rejected · " if english else "Dernière cotation refusée · ")
                         + refused)
        if quote is not None:
            age = (snapshot.as_of_utc - quote.observed_at_utc).total_seconds()
            lines.append(f"Bid/Ask · age {age:.1f} s · received {_at(quote.received_at_utc)}"
                         if english else
                         f"Bid et Ask · âge {age:.1f} s · réception {_at(quote.received_at_utc)}")
        followed = set(getattr(controller, "followed", ()))
        owned = [c.epic for c in terms.get(market, ()) if c.epic in followed]
        lines.append(("Followed contracts · " if english else "Contrats suivis identifiés · ")
                     + (", ".join(owned) or ("none" if english else "aucun")))
        m5 = snapshot.horizon("M5")
        if m5.remaining_candles and m5.recovery_at_utc:
            if m5.first_missing_m1_utc:
                lines.append(("M1 gap · " if english else "Rupture M1 · ")
                             + _at(m5.first_missing_m1_utc))
            lines.append(f"Earliest M5 recovery {_at(m5.recovery_at_utc)} with continuous feed"
                         if english else
                         f"M5 prête au plus tôt {_at(m5.recovery_at_utc)} si le flux reste continu")
        if hasattr(controller, "source_health"):
            health = controller.source_health(market, snapshot.as_of_utc)
            labels = {
                "offline": "veille arrêtée", "unknown": "sans reçu", "current": "à jour",
                "failed": "en panne", "partial": "partielles", "stale": "périmées",
            }
            if english:
                labels = {key: key for key in labels}
            prefix = "Official sources · " if english else "Sources officielles · "
            lines.append(prefix + " · ".join(
                f"{labels[key]} {count}" for key, count in sorted(health.items())
            ))
        if m5.candles:
            change = m5.candles[-1].close - m5.candles[-1].open
            lines.append(("Last M5 close · change " if english else
                          "Dernière M5 clôturée · variation ") + f"{_price(change)} points {basis}")
        if snapshot.hold_until_utc:
            lines.append(("Hold until " if english else "Prudence jusqu’au ")
                         + _at(snapshot.hold_until_utc))
        term = next((t for t in terms.get(market, ()) if t.epic == epic), None)
        simulated = _cached_assessment(controller, primary, term, now, english)
        if simulated is None:
            simulated = PlanSimulation(None, primary.reason, _reason(primary.reason, english))
        origin = origin_labels.get(primary.origin, primary.origin)
        lines.extend(("", f"{origin} · {_simulation_detail(simulated, english)}"))
        reasons = getattr(controller, "refusals", {}).get(market, ())
        if reasons:
            lines.append(("No AI alert · " if english else "Alerte IA non créée · ")
                         + " / ".join(_reason(r, english) for r in reasons))
        lines.append("")
        for plan in planned:
            lines.extend(_plan_lines(plan, basis, english))
        if research is not None and analysis is not None:
            lines.extend((("OpenAI research · " if english else "Recherche OpenAI · ")
                          + research.narrative, ""))
            for scenario in research.scenarios:
                disposition = _decide(scenario.decision, english)
                lines.extend(
                    (
                        f"{disposition} · {scenario.scenario} · {scenario.horizon_minutes} min",
                        ("Counter-case · " if english else "Scénario contraire · ")
                        + scenario.counter_case,
                    )
                )
                opinion = {
                    "LONG": "hausse", "SHORT": "baisse", "NEUTRAL": "neutre",
                    "UNKNOWN": "indéterminé",
                }.get(scenario.bias, "indéterminé")
                lines.append("AI view · " + scenario.bias if english else "Avis IA · " + opinion)
                if scenario.fact:
                    lines.append(("Fact · " if english else "Fait cité · ") + scenario.fact)
                    lines.append(
                        ("Published · " if english else "Publié · ")
                        + str(scenario.fact_published_at_utc or "—")
                        + (" · available · " if english else " · disponible · ")
                        + str(scenario.fact_available_at_utc or "—")
                    )
                if scenario.event_status in ("CONFIRMED", "MATERIAL_SCHEDULED"):
                    lines.append("Sourced event" if english else "Événement sourcé dans l’analyse")
                if scenario.review_when:
                    lines.append(("Review if · " if english else "Réexaminer si · ")
                                 + " / ".join(scenario.review_when))
                if scenario.contract_id:
                    lines.append(("AI contract · " if english else "Contrat proposé par l’IA · ")
                                 + scenario.contract_id)
            lines.append("")
        lines.append("IG contracts · prices and amounts at minimum size" if english else
                     "Contrats IG · prix et montants évalués à la taille minimale")
        comparisons = compare_contracts(
            primary, terms.get(market, ()), as_of_utc=snapshot.as_of_utc,
            reference_quote=snapshot.quote,
        )
        if comparisons:
            lines.extend(_contract(item, english) for item in comparisons)
        else:
            lines.append("No comparable contract available" if english else
                         "Contrats comparables indisponibles pour ce scénario")
        if data_health or gaps:
            lines.extend(("", ("Data · " if english else "Données · ")
                          + " · ".join((*data_health, *gaps))))
        if outcomes := controller.outcomes.get(market):
            lines.extend(("", "Recent outcomes" if english else "Dernières issues observées"))
            lines.extend(f"{_at(at)} · {_reason(outcome, english)}" for at, outcome in outcomes)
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
        history = _ai_history(controller, market, now, english, sources)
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
        if primary.decision is MarketPlanDecision.ACTIVE:
            if simulated.ticket is not None:
                side = "Achat" if primary.side is SignalSide.BUY else "Vente"
                motivation = "Ticket simulé · " + side
            else:
                motivation = simulated.detail
                motivation_tone = "blocked"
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
        opinion = _report_state(controller, research, english)
        condition = motivation
        if panel.integrated:
            motivation = _reason(primary.reason, english)
            decision = _decide(primary.decision, english)
            if primary.decision is MarketPlanDecision.ACTIVE:
                if simulated.ticket is not None:
                    side = _side(primary, english)
                    note = "Simulation only" if english else "Simulation uniquement"
                    condition = f"{note} · {side} · {simulated.ticket.intent.product_id}"
                else:
                    condition = _simulation_detail(simulated, english)
            elif snapshot.market_status == "CLOSED":
                condition = "Market closed" if english else "Marché fermé"
                review = ("Fresh quote after reopening" if english
                          else "Cotation fraîche à la réouverture")
            elif primary.reason == "CLOSED_STRUCTURE_UNAVAILABLE" and m5.remaining_candles:
                count, required = len(m5.candles), m5.required_candles
                condition = (f"{count} of {required} five-minute candles received" if english else
                             f"{count} bougies de 5 min reçues sur {required}")
                if m5.recovery_at_utc:
                    review = (("Uninterrupted feed until " if english else "Flux continu jusqu’au ")
                              + local_stamp(m5.recovery_at_utc))
                else:
                    review = _reason("FRESH_CONTINUOUS_M5", english)
            else:
                condition = motivation
                if primary.next_review_at_utc:
                    review = local_stamp(primary.next_review_at_utc)
                else:
                    review = " / ".join(
                        _reason(code, english) for code in primary.review_when
                    ) or _reason(primary.reason, english)
            if next_event:
                upcoming = next_event.title + " · " + (
                    local_stamp(next_event.scheduled_at_utc) if next_event.scheduled_at_utc
                    else str(next_event.scheduled_date or "—")
                )
            motivation = condition.split("\n", 1)[0]
        rows.append(
            MarketPlanRow(
                market.value,
                name,
                decision,
                _trend(m5.bias, english),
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
                status_lines=_status_lines(snapshot, quote_line, english),
                condition=condition,
                summary="\n".join(_scenario_lines(primary, snapshot, now, english)),
                contract_states=_variant_states(controller, market, now, english),
                contract_details=cards, contract_drafts=drafts,
                ai_detail="\n".join(history),
                reference_epic=snapshot.reference_epic,
                opinion=opinion,
                alert_active=panel.integrated and any(
                    alert.market == market.value for alert in panel.alerts_page.active
                ),
                simulated_epic=simulated.ticket.intent.product_id if simulated.ticket else "",
                direction=_side(primary, english),
                scenario_key=(primary.plan_id, primary.side.value, primary.revision,
                              primary.entry_until_utc, primary.expires_at_utc, primary.origin),
            )
        )
    if (
        analysis
        and analysis.priority_market
        and any(row.market == analysis.priority_market for row in rows)
    ):
        rows.sort(key=lambda row: (row.market != analysis.priority_market, row.market))
    else:
        order = {_decide(key, english): rank for key, rank in _PRIORITY.items()}
        rows.sort(key=lambda row: (order[row.decision], row.market))
    focus = rows[0] if rows else None
    priority = "Analyse de marché · lecture seule"
    if focus and focus.decision not in {"Indisponible", "Unavailable"}:
        priority = f"À surveiller · {focus.name} · {focus.motivation}"
    if analysis and focus:
        priority = (
            f"Priorité IA · {focus.name} · " if analysis.priority_market else "Synthèse IA · "
        ) + analysis.summary[:200]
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
    compact = ""
    if panel.integrated:
        if english:
            priority = "Market analysis · read only"
            if focus and focus.decision != "Unavailable":
                priority = f"Watch · {focus.name} · {focus.motivation}"
            if analysis and focus:
                priority = (
                    f"AI priority · {focus.name} · " if analysis.priority_market
                    else "AI summary · "
                ) + analysis.summary[:200]
            if not controller.enabled:
                priority = "Market plans disabled in settings"
        if controller.enabled:
            coverage = len(markets.keys() & {row.market for row in rows})
            scope = f"{coverage}/{len(rows)}" if analysis else "—"
            if getattr(getattr(controller, "seance", None), "v2_monitoring", False):
                scope = ("Last report " if english else "Dernier bilan ") + scope
            else:
                scope = ("AI coverage " if english else "Portée IA ") + scope
            last = (("Last result " if english else "Dernier résultat ")
                    + local_stamp(controller.last_success)) if controller.last_success else ""
            favorites = len(getattr(controller, "followed", ()))
            counts = (f"{len(rows)} markets · {favorites} favourites" if english
                      else f"{len(rows)} marchés · {favorites} favoris")
            quota = next((part for part in controller.analysis_status.split(" · ")
                          if part.startswith("Quota auto restant")), "")
            compact = " · ".join(filter(None, (counts, _status_text(quota, english),
                _status_text(controller.status, english), scope, last,
                "API fees possible" if english else "Frais API possibles",
            )))
            status = " · ".join(filter(None, (_status_text(status, english), scope, last)))
    feed = getattr(panel, "session_feed", None)
    if feed and (feed.views or feed.issues):
        from trading_ig_assistant.ui.pages.session_detail import at
        from trading_ig_assistant.ui.pages.session_detail import priority as session_priority

        priority = session_priority(feed.views)
        units = "—" if feed.last_units is None else str(feed.last_units)
        due = controller.next_automatic
        cycle = f"Dernier cycle {units} requête(s) · coût en € non fourni"
        if due:
            cycle += f" · prochain contrôle {at(due)} Paris"
        quota = next((p for p in controller.analysis_status.split(" · ")
                      if p.startswith("Quota auto restant")), "")
        compact = " · ".join(filter(None, (quota, cycle, feed.wait_reason, controller.status)))
        status = cycle + " · " + status + " · Limites fournisseur selon la réponse API"
    panel.set_view(
        tuple(rows), priority=priority, status=status, can_analyze=controller.can_analyze,
        compact=compact, retry="Relance disponible" in controller.status,
        resume="Reprise disponible" in controller.status,
    )


def _status_lines(
    snapshot: MarketSnapshot, quote_line: str, english: bool = False,
) -> tuple[tuple[StatusPart, ...], ...]:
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
    if english:
        progress = tuple(
            StatusPart(f"{h.timeframe} {len(h.candles)}/{h.required_candles}", part.tone)
            for h, part in zip(snapshot.horizons, counts, strict=True)
        )
        return (
            (StatusPart("Technical · Consecutive closed candles"), *progress),
            (StatusPart("Quote"), quote_status),
            (StatusPart("Context"), StatusPart(
                _reason(snapshot.context_reason, True),
                _CONTEXT_TONES.get(snapshot.context_reason, "blocked"),
            )),
            (StatusPart("Event risk"), StatusPart(
                snapshot.event_risk.value.title(), _RISK_STATUS[snapshot.event_risk].tone,
            )),
        )
    return (
        (StatusPart("Technique · Bougies clôturées consécutives"), structure, *counts),
        (StatusPart("Cotation"), quote_status),
        (StatusPart("Contexte"), StatusPart(_reason(snapshot.context_reason),
                                           _CONTEXT_TONES.get(snapshot.context_reason, "blocked"))),
        (StatusPart("Risque événementiel"), _RISK_STATUS[snapshot.event_risk]),
    )


def _plan_lines(plan: MarketPlan, basis: str, english: bool = False) -> list[str]:
    def label(fr: str, en: str) -> str:
        return en if english else fr

    source = (label("Analyse IA", "AI analysis") if plan.origin == "ai"
              else label("Structure technique", "Technical structure"))
    operation = _side(plan, english)
    lines = [
        " · ".join(
            filter(
                None,
                (
                    source,
                    operation,
                    f"v{plan.revision} · {_at(plan.evaluated_at_utc or plan.created_at_utc)}",
                    label(_SCENARIOS[plan.scenario], plan.scenario.replace("_", " ").title()),
                    _decide(plan.decision, english),
                    _reason(plan.reason, english),
                ),
            )
        )
    ]
    if plan.zone_low is not None and plan.zone_high is not None:
        lines.extend(
            (
                f"Zone {basis} {_price(plan.zone_low)}–{_price(plan.zone_high)}"
                f" · invalidation {_price(plan.invalidation)}"
                f" · {label('cible', 'target')} {_price(plan.target)}"
                f" · {label('entrée avant', 'entry before')} {_at(plan.entry_until_utc)}",
                f"{label('Thèse jusqu’au', 'Thesis until')} {_at(plan.expires_at_utc)}"
                f" · {label('prochain examen', 'review')} "
                + (_at(plan.next_review_at_utc) if plan.next_review_at_utc else
                   _reason(plan.review_when[0] if plan.review_when else plan.reason, english)),
            )
        )
    if plan.trigger is not None:
        trigger = (
            label("Déclencheur constaté", "Trigger confirmed") if plan.trigger_confirmed
            else label("Déclencheur à surveiller", "Trigger to watch")
        )
        condition = label(
            _TRIGGERS[plan.trigger_operator], plan.trigger_operator.replace("_", " ").title(),
        )
        lines.append(f"{trigger} · {condition} · {label('seuil', 'threshold')} "
                     f"{_price(plan.trigger)} {basis}")
        if plan.counter_case:
            lines.append(label("Hypothèse contraire", "Counter-case")
                         + " · " + _reason(plan.counter_case, english))
    if plan.economics is not None:
        value = plan.economics
        entry_side = "Ask" if plan.side is SignalSide.BUY else "Bid"
        lines.append(
            f"{label('Entrée', 'Entry')} {entry_side} {_price(value.entry)}"
            f" · gain {_price(value.reward_points)} points"
            f" · {label('perte', 'loss')} {_price(value.risk_points)} points"
            f" · {_price(value.reward_risk)} R",
        )
        lines.append(
            f"{label('Prix limite économique', 'Economic limit')} {_price(value.economic_limit)}"
            f" · spread {_price(value.quoted_spread)}"
            f" · {label('hors frais et glissement', 'before fees and slippage')}",
        )
    return [*lines, ""]


def _contract(item: ContractAssessment, english: bool = False) -> str:
    term = item.terms
    product = {
        ProductType.CASH_OR_DFB: "CFD",
        ProductType.BARRIER: "Barrier" if english else "Barrière",
        ProductType.OPTION: "Option",
    }.get(term.product_type, term.product_type.value)
    pieces = [term.epic, product, (_reason(item.status, True) if english
                                  else _CONTRACT_LABELS[item.status])]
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
        pieces.append(("expiry " if english else "échéance ") + term.expiry)
    if term.point_value is not None:
        pieces.append(f"{_price(term.point_value)} {term.currency or ''}/point")
    if item.stop_risk is not None:
        pieces.append(("loss at stop " if english else "perte au stop ")
                      + f"{_price(item.stop_risk)} {item.currency or ''}")
    if item.premium_at_risk is not None:
        label = "Risque au KO" if term.product_type is ProductType.BARRIER else "Prime exposée"
        if english:
            label = "KO loss" if term.product_type is ProductType.BARRIER else "Premium at risk"
        pieces.append(f"{label} {_price(item.premium_at_risk)} {item.currency or ''}")
    if item.target_gain is not None:
        pieces.append(("estimated net gain " if english else "gain net estimé ")
                      + f"{_price(item.target_gain)} {item.currency or ''}")
    if item.additional_cost_amount is not None:
        pieces.append(
            ("costs excluding spread " if english else "coûts hors spread ")
            + f"{_price(item.additional_cost_amount)} {item.currency or ''}"
        )
    if item.risk_gap:
        pieces.append("stop gap risk" if english else "risque de saut au stop")
    return " · ".join((*pieces, *(_reason(reason, english) for reason in item.reasons)))


def _trend(bias: DirectionalBias, english: bool = False) -> str:
    if english:
        return {
            DirectionalBias.BULLISH: "Bullish", DirectionalBias.BEARISH: "Bearish",
            DirectionalBias.NEUTRAL: "Neutral",
        }.get(bias, "—")
    return {
        DirectionalBias.BULLISH: "Haussier", DirectionalBias.BEARISH: "Baissier",
        DirectionalBias.NEUTRAL: "Neutre",
    }.get(bias, "—")


def _at(value: datetime | None) -> str:
    return value.strftime("%d/%m %H:%M:%S UTC") if value else "—"


def _candle_progress(horizon: MarketHorizon) -> str:
    count = f"{horizon.timeframe} {len(horizon.candles)}/{horizon.required_candles}"
    remaining = horizon.remaining_candles
    return f"{count} ({remaining} à recevoir)" if remaining else count


def _price(value: Decimal | None) -> str:
    return format(value, ".2f").replace(".", ",") if value is not None else "—"


def _reason(code: str, english: bool = False) -> str:
    if english:
        return {
            "WAIT": "AI advises waiting",
            "CLOSED_STRUCTURE_UNAVAILABLE": "M5 structure unavailable",
            "FRESH_CONTINUOUS_M5": "Continuous closed M5 series",
            "REFERENCE_PRICE_IN_ZONE": "Reference price back in zone",
            "FRESH_REFERENCE_UNAVAILABLE": "Waiting for recent candles and quotes",
            "AWAIT_NEW_QUOTE": "Waiting for a new quote after the decision",
            "REFERENCE_QUOTE_UNAVAILABLE": "Simultaneous Bid and Ask unavailable",
            "AWAIT_M1_CONFIRMATION": "Waiting for a confirming M1 close",
            "AWAIT_PRICE_TRIGGER": "Waiting for the price trigger",
            "PLAN_EXPIRED": "Expired entry · wait for a new structure",
            "MOVE_CONSUMED": "Price has already reached the target",
        }.get(code, code.replace("_", " ").capitalize())
    return _REASONS.get(code, code.replace("_", " ").lower())
