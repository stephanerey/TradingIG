"""Pure versioned DEMO policy. No Qt, order creation, I/O or system clock here."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from trading_ig_assistant.domain.analysis import TECHNICAL_STRATEGY_IDS
from trading_ig_assistant.domain.market_advice import QualifiedAdvice
from trading_ig_assistant.services.demo_calendar import Protection

VERSION = "demo-m1-bid:1"
STRATEGIES = tuple(s.value for s in TECHNICAL_STRATEGY_IDS)


@dataclass(frozen=True)
class DemoProfile:
    version: str = VERSION
    minimum_net_ratio: Decimal = Decimal("1")
    review_interval: timedelta = timedelta(minutes=5)
    max_spread_atr: Decimal = Decimal("0.5")
    max_range_atr: Decimal = Decimal("2")

    def __post_init__(self):
        if not self.minimum_net_ratio.is_finite() or self.minimum_net_ratio < 1:
            raise ValueError("invalid minimum net gain/loss ratio")


PROFILE = DemoProfile()


@dataclass(frozen=True)
class DecisionInput:
    side: str
    technical: str
    advice: str
    local_hold: str
    trade_checks: str
    mode: str
    revision: str
    transmission: str


@dataclass(frozen=True)
class Decision:
    state: str
    reason: str
    review: str
    details: tuple[str, ...] = ()
    fact: str | None = None
    revision: str = ""
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    next_review: datetime | None = None

    @property
    def eligible(self) -> bool:
        return self.state in ("DEMO_ELIGIBLE", "PREVIEW")


def decide(case: DecisionInput, *, now: datetime, since: datetime | None = None,
           until: datetime | None = None, proof: str = "", fact: str | None = None,
           review_at: datetime | None = None, details: tuple[str, ...] = ()) -> Decision:
    """One priority order for the scanner, the final check and chronological replay."""
    if now.utcoffset() != timedelta(0):
        raise ValueError("a UTC decision time is required")

    def result(state, reason, review="Nouvelle clôture M1"):
        return Decision(state, reason, review, details, fact, proof, since, until, review_at)

    if case.mode not in ("MANUAL_DEMO", "AUTO_DEMO", "READ_ONLY"):
        return result("OUT_OF_SCOPE", "Profil réservé à la DÉMO", "Compte DÉMO")
    if case.transmission == "UNCERTAIN":
        return result("RECONCILE", "Réponse du courtier incertaine", "Réconciliation IG")
    if case.transmission == "SENT":
        return result("DUPLICATE", "Épisode déjà transmis", "Nouvel épisode")
    if case.local_hold in ("CRITICAL", "SCHEDULED"):
        return result("SUSPENDED", "Événement critique" if case.local_hold == "CRITICAL"
                      else "Fenêtre de protection", "Fin de protection puis nouveau signal")
    if case.revision != "CURRENT" or since and since > now:
        return result("REASSESS", "Preuves modifiées", "Réévaluer les preuves")
    if case.technical in ("NONE", "EXPIRED") or until and now >= until:
        return result("NO_SIGNAL", "Signal expiré" if case.technical != "NONE"
                      else "Aucun déclencheur prix")
    if case.technical == "PRE_HOLD":
        return result("WAIT_FRESH_SIGNAL", "Signal antérieur à la levée")
    if case.technical == "CONFLICT":
        return result("WAIT_CONFLICT", "Stratégies de sens opposés")
    if case.technical not in ("TRIGGERED", "SELF_CONFIRMED"):
        return result("WAIT_DATA", "Données techniques incomplètes", "Série M1 continue")
    if case.side not in ("BUY", "SELL") or case.transmission != "NOT_SENT":
        return result("BLOCKED", "Sens ou transmission non vérifié", "Vérifier le ticket")
    aligned = "FAVOR_LONG" if case.side == "BUY" else "FAVOR_SHORT"
    if case.advice in ("WAIT", "FAVOR_LONG", "FAVOR_SHORT") and case.advice != aligned:
        return result("WAIT_CONTEXT", "Avis GPT contraire ou attente motivée",
                      "Fin de l’opposition puis nouveau signal")
    confirmed = case.technical == "SELF_CONFIRMED"
    if not confirmed and case.advice != aligned:
        return result("WAIT_CONFIRMATION", "Confirmation attendue",
                      "Deuxième M1, M5 alignée, deuxième stratégie ou fait confirmé")
    if case.trade_checks != "OK" or case.local_hold != "NONE":
        return result("BLOCKED", case.trade_checks, "Recontrôler le contrat et le risque")
    reason = "Technique seule"
    if case.advice == aligned:
        reason = "Technique confortée par GPT" if confirmed else "Confirmation GPT"
    return result({"AUTO_DEMO": "DEMO_ELIGIBLE", "MANUAL_DEMO": "PREVIEW",
                   "READ_ONLY": "DISPLAY_ONLY"}[case.mode], reason,
                  "Prix et risque à vérifier au ticket")


@dataclass(frozen=True)
class Frame:
    epic: str
    closed: datetime
    previous: tuple[tuple[str, str], ...]
    trends: tuple[tuple[int, str], ...]
    periods: tuple[int, int, int]
    continuous: bool
    last_range: Decimal
    atr: Decimal | None
    account_ref: str = ""


@dataclass(frozen=True)
class Evidence:
    account_ref: str
    generation: int
    market: str
    epic: str
    mode: str
    approved: tuple[str, ...]
    frame: Frame
    advice: QualifiedAdvice | None = None
    holds: tuple[Protection, ...] = ()
    coverage: str = "Veille indisponible"
    revision: str = ""
    material_at: datetime | None = None
    lifted: tuple[tuple[str, datetime], ...] = ()
    advisory_status: str = "ABSENT"


@dataclass(frozen=True)
class Candidate:
    uid: str
    strategy: str
    side: str
    start: datetime
    expiry: datetime
    geometry: tuple[Decimal | None, ...]
    ready: bool
    cost_issue: str = ""


@dataclass(frozen=True)
class Assessment:
    decision: Decision
    signal: Candidate | None
    technical: str
    advice: str
    confirmations: tuple[str, ...] = ()


def applicable(e: Evidence, now: datetime) -> str:
    a = e.advice
    if a is None:
        return e.advisory_status if e.advisory_status in {
            "ABSENT", "QUOTA", "TIMEOUT", "LATE", "ERROR", "REFUSED", "INVALID", "UNCITED",
        } else "ABSENT"
    if (a.account_ref, a.generation, a.environment, a.market, a.epic) != (
        e.account_ref, e.generation, "demo", e.market, e.epic,
    ):
        return "OUT_OF_SCOPE"
    if a.status == "REVISED":
        return "REVISED"
    if not a.current_at(now):
        return "EXPIRED" if now >= a.expires_at_utc else "LATE"
    if e.material_at and a.as_of_utc < e.material_at:
        return "REVISED"
    if a.status != "QUALIFIED":
        return a.status if a.status not in ("WAIT", "FAVOR_LONG", "FAVOR_SHORT") else "INVALID"
    if not a.fact or not a.source_ids or a.strength not in ("MEDIUM", "HIGH"):
        return "UNCONFIRMED"
    return a.view


def evaluate(e: Evidence, signals: tuple[Candidate, ...], *, now: datetime,
             checks: str = "OK", expected_revision: str | None = None,
             transmission: str = "NOT_SENT") -> Assessment:
    """Resolve collective vetoes before choosing a single strategy's own geometry."""
    frame = e.frame
    eligible = e.approved if e.mode == "AUTO_DEMO" else STRATEGIES
    valid = tuple(s for s in signals if s.ready and s.start == frame.closed
                  and s.start <= now < s.expiry and s.strategy in STRATEGIES)
    fired = tuple(s for s in valid if s.side in ("buy", "sell"))
    active = tuple(s for s in fired if s.strategy in eligible)
    side = fired[0].side if fired else ""
    m5 = dict(frame.trends).get(5)

    def confirmations(s):
        return tuple(v for v, ok in (
            ("Deux clôtures M1", (s.strategy, s.side) in frame.previous),
            ("Tendance M5", m5 == s.side),
            ("Deux stratégies", any(o.strategy != s.strategy and o.side == s.side
                                    for o in active)),
        ) if ok)

    selected = min(active, key=lambda s: (
        -len(confirmations(s)), eligible.index(s.strategy), s.uid,
    ), default=None)
    evidence = confirmations(selected) if selected else ()
    advice = applicable(e, now)
    relevant = tuple(p for p in e.holds if p.market == e.market
                     and p.received <= now and (not side or side in p.sides))
    hold = max((p for p in relevant if p.start <= now < p.end),
               key=lambda p: (p.kind == "CRITICAL", p.end, p.key), default=None)
    lifted = max([p.end for p in relevant if p.end <= now]
                 + [at for direction, at in e.lifted if direction == side], default=None)
    if (frame.epic != e.epic or not frame.continuous or not signals
            or frame.account_ref and frame.account_ref != e.account_ref):
        technical = "INCOMPLETE"
    elif len({s.side for s in fired}) > 1:
        technical = "CONFLICT"
    elif not active and any(
        not s.ready and s.side in ("buy", "sell") and s.strategy in eligible
        and s.start <= now < s.expiry for s in signals
    ):
        technical = "INCOMPLETE"
    elif not active:
        technical = "NONE" if valid else (
            "EXPIRED" if all(s.expiry <= now for s in signals) else "INCOMPLETE"
        )
    elif lifted and frame.closed <= lifted:
        technical = "PRE_HOLD"
    else:
        technical = "SELF_CONFIRMED" if evidence else "TRIGGERED"
    if selected and checks == "OK":
        checks = selected.cost_issue or (
            "OK" if None not in selected.geometry else "Niveaux absents"
        )
    directional = advice in ("FAVOR_LONG", "FAVOR_SHORT", "WAIT")
    end = selected.expiry if selected else None
    if directional and e.advice and end:
        end = min(end, e.advice.expires_at_utc)
    upcoming = [p.start for p in relevant if p.start > now]
    if upcoming and end:
        end = min(end, *upcoming)
    revisions = (VERSION, frame, e.account_ref, e.generation, e.epic, e.market, e.mode, eligible,
                 selected, technical, evidence, e.revision, hold, lifted, end,
                 (e.advice.fingerprint, e.advice.revision) if directional and e.advice else "",
                 advice if directional else "")
    proof = sha256(repr(revisions).encode()).hexdigest()
    fact = hold.title if hold else e.advice.fact if directional and e.advice else None
    other = (e.coverage, f"GPT {advice}", *(s.strategy for s in fired), *evidence)
    if fired and not active:
        other += ("Stratégies non autorisées",)
    case = DecisionInput(
        side.upper(), technical, advice, hold.kind if hold else "NONE", checks, e.mode,
        "CURRENT" if expected_revision in (None, proof) else "STALE", transmission,
    )
    review_at = hold.end if hold else min(frame.closed + timedelta(minutes=1), end) if end else None
    decision = decide(case, now=now, since=frame.closed, until=end, proof=proof, fact=fact,
                      review_at=review_at, details=other)
    return Assessment(decision, selected, technical, advice, evidence)
