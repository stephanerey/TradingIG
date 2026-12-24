"""French daily-workspace read model. It has no authorization or broker dependency."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from trading_ig_assistant.app.projections.demo_workspace import Review
from trading_ig_assistant.services.manual_demo_execution import (
    CONFIRMATION_LIFETIME,
    ManualDemoTicket,
)
from trading_ig_assistant.services.trading_workflow import WorkflowSnapshot
from trading_ig_assistant.utils.money import format_money as _number


def format_money(value):
    return _number(value, decimal_point=",") if value is not None else "—"


_VIEWS = {
    "FAVOR_LONG": "Achat", "FAVOR_SHORT": "Vente", "WAIT": "Attendre",
    "NO_EDGE": "Sans avantage", "ABSENT": "Absent", "ERROR": "Erreur réseau",
    "REVISED": "À réviser", "WEAK": "Faible", "QUOTA": "Quota épuisé",
    "UNCONFIRMED": "À vérifier", "UNVERIFIED": "Non vérifié", "LATE": "Tardif",
    "TIMEOUT": "Délai dépassé", "UNCITED": "Sans citation", "EXPIRED": "Expiré",
    "REFUSED": "Refusé", "INVALID": "Invalide", "OUT_OF_SCOPE": "Hors périmètre",
}
_REASONS = {
    "STALE_M1": "Nouvelle clôture M1 attendue", "STALE_QUOTE": "Cotation fraîche attendue",
    "SUSPENDED_ACCOUNT": "Ouvertures suspendues", "CFD_IDENTITY_UNVERIFIED": "Contrat à vérifier",
    "MISSING_EXECUTION_COST": "Coûts indisponibles", "CFD_FX_QUOTE_MISSING": "Change manquant",
    "CFD_FX_QUOTE_STALE": "Change périmé", "CFD_FX_NOT_REQUESTED": "Change indisponible",
    "CFD_COMMISSION_UNVERIFIED": "Commission à vérifier",
    "CFD_CURRENCY_UNVERIFIED": "Devise du contrat à vérifier",
    "CFD_PRICE_UNIT_UNVERIFIED": "Unité de cotation non confirmée",
    "CFD_PRODUCT_UNSUPPORTED": "Type de contrat non pris en charge",
    "CFD_DETAILS_INVALID": "Fiche du contrat invalide",
    "CFD_TERMS_UNVERIFIED": "Conditions du contrat à vérifier",
    "CFD_POINT_VALUE_MISSING": "Valeur du point absente",
    "CFD_FX_PAIR_UNVERIFIED": "Paire de conversion à vérifier",
    "CFD_FX_PAIR_NOT_FOUND": "Paire de conversion introuvable",
    "CFD_FX_INCOMPATIBLE": "Paire de conversion incompatible",
    "CFD_FX_RATE_ONLY": "Taux de conversion indicatif seulement",
    "CFD_REFERENCE_NOT_FOLLOWED": "Contrat à ajouter aux favoris",
    "CFD_COMMISSION_DATED": "Commission du contrat à échéance à vérifier",
    "CFD_COMMISSION_CURRENCIES": "Commission de change à vérifier",
    "CFD_SPREAD_MISSING": "Écart achat/vente indisponible",
}
_STRATEGY = {"breakout": "cassure", "trend_follow": "tendance", "pullback": "repli"}
_SIDE = {"buy": "Achat", "sell": "Vente", "flat": "Neutre", "unknown": "En cours"}


@dataclass(frozen=True)
class Card:
    signal_id: str
    direction: str
    opinion: str
    summary: str
    tone: str
    detail: str
    strength: str


def levels(ticket: ManualDemoTicket):
    if ticket.demo_revision and ticket.quote_price is not None:
        sign = 1 if ticket.direction.value == "BUY" else -1
        return (ticket.quote_price - sign * ticket.stop_distance,
                ticket.quote_price + sign * ticket.limit_distance)
    return ticket.scanner_levels or (None, None)


def ticket_text(t: ManualDemoTicket) -> str:
    stop, target = levels(t)
    currency = t.account_currency or ""
    fx = f" · Change {t.fx_rate.bid} / {t.fx_rate.offer}" if t.fx_rate else ""
    return (
        f"{'Achat' if t.direction.value == 'BUY' else 'Vente'} × {t.size} · "
        f"Entrée indicative {format_money(t.quote_price)} · Stop {format_money(stop)} · "
        f"Limite {format_money(target)}\n"
        f"Perte au stop {format_money(t.estimated_loss_at_stop)} {currency} · "
        f"Gain net {format_money(t.estimated_net_target_gain)} {currency} · "
        f"Ratio {format_money(t.estimated_net_ratio)}\n"
        f"Risque réservé {format_money(t.estimated_loss)} {currency} · "
        f"Spread {format_money(t.entry_ask - t.entry_bid)} pts · "
        f"Réserves spread / glissement {format_money(t.spread_reserve)} / "
        f"{format_money(t.slippage_reserve)} {currency} · "
        f"Commission aller-retour {format_money(t.commission_cost)} {currency}{fx}\n"
        "Financement nocturne hors estimation · Couverture IG non fournie"
    )


def card(review: Review, snapshot: WorkflowSnapshot, now: datetime, translate) -> Card:
    a, e = review.assessment, review.evidence
    d, s = a.decision, a.signal
    side = _SIDE[s.side] if s else ""
    technical = f"{side} M1 BID · {_STRATEGY[s.strategy]}" if s else d.reason
    opinion = _VIEWS.get(a.advice, "Indisponible")
    summary = _REASONS.get(d.reason, d.reason)
    tone = "waiting"
    if d.state == "NO_SIGNAL" and "Stratégies non autorisées" in d.details:
        summary = "Aucun déclenchement d’une stratégie autorisée"
    elif d.state == "SUSPENDED":
        summary = "Suspendu · " + (d.fact or d.reason)
        tone = "blocked"
    elif d.state == "BLOCKED":
        summary = "Ordre impossible · " + summary
        tone = "blocked"
    elif d.state == "DISPLAY_ONLY":
        summary = "Lecture seule · " + summary
    elif d.eligible:
        tone = "ready"
        if summary == "Technique seule":
            summary += " · " + e.coverage.lower()
    ticket = "Aucun ordre préparé"
    if d.eligible:
        current = next((p for p in (*snapshot.opportunities, *snapshot.history)
                        if p.idea.demo_revision == d.revision and p.idea.epic == e.epic), None)
        prior = next((p for p in snapshot.history if s and p.idea.demo_revision
                      and p.idea.epic == e.epic and p.idea.side == s.side
                      and (p.idea.episode_until or p.idea.valid_until) > now), None)
        if current is None and prior:
            current = prior
        if current and current.idea.state in ("blocked", "rejected", "reconcile", "missed"):
            summary = "Ordre impossible · " + translate(current.idea.reason)
            ticket, tone = summary, "blocked"
        elif current and current.idea.state == "sent":
            ticket = summary = "Ouverture confirmée en DÉMO"
        elif snapshot.pending:
            summary = ticket = "Réconciliation avec IG en attente"
            tone = "blocked"
        elif current and current.ticket and (
            current.ticket.created_at_utc <= now
            < current.ticket.created_at_utc + CONFIRMATION_LIFETIME
        ):
            ticket = ticket_text(current.ticket)
            summary = "À confirmer" if e.mode == "MANUAL_DEMO" else "Ticket préparé"
        else:
            ticket = "Contrôles du ticket en attente"
    fast, slow, slope = e.frame.periods
    trends = " · ".join(f"{'H1' if m == 60 else 'M' + str(m)} {_SIDE[v]}"
                        for m, v in e.frame.trends)
    explanation = e.advice.reason if e.advice and a.advice not in ("OUT_OF_SCOPE", "LATE") else ""
    mode = {"AUTO_DEMO": "DÉMO automatique", "MANUAL_DEMO": "Confirmation manuelle",
            "READ_ONLY": "Lecture seule"}[e.mode]
    when = f" · {d.next_review:%H:%M:%S} UTC" if d.next_review else ""
    alert = next((p for p in e.holds if p.title == d.fact and p.start <= now < p.end), None)
    delay = ""
    if alert:
        delay = f"Reçu à {alert.received:%H:%M:%S} UTC"
        if alert.published and alert.kind == "CRITICAL":
            lag = (alert.received - alert.published).total_seconds()
            delay += f" · {lag:.1f} s après publication"
        delay += f" · Réexamen à {alert.end:%H:%M:%S} UTC"
    review_text = d.review.replace("Deuxième M1,", "Même signal sur deux clôtures M1,")
    detail = "\n".join(filter(None, (
        f"Signal technique · {technical} · {e.frame.closed:%H:%M} UTC",
        f"Avis GPT · {opinion} · {e.coverage}",
        f"Décision TradingIG · {summary}",
        f"Ticket d’ordre · {ticket}",
        f"{mode} · {review_text}{when}",
        delay, " · ".join(
            "Même signal sur deux clôtures M1" if item == "Deux clôtures M1" else item
            for item in a.confirmations
        ), explanation,
        f"Hypothèse contraire · {e.advice.counter_case}" if explanation else "",
        f"Réexamen GPT · {e.advice.review_when}" if explanation else "",
        d.fact if d.fact and d.fact not in summary else "",
        trends, f"Tendance BID · EMA {fast}/{slow} et pente de l’EMA {slow} sur {slope} bougies",
    )))
    strength = format_money(review.strength) + "/100" if review.strength is not None else "—"
    return Card(s.uid if s else "", side, opinion, summary, tone, detail, strength)
