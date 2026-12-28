"""Décision de séance unique. Un seul fil de travail par bureau, verrou durable par compte."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

from trading_ig_assistant.adapters.ig_manual_demo import DemoPreflightError
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.adapter_contracts import OrderDirection

from .analysis import AnalysisResult, Condition, Plan
from .assumptions import form_identity
from .capital import Account
from .ledger import digest
from .level_review import level_reports
from .risk import Terms, Ticket
from .trigger import Event, Watch

D = Decimal


class _NewQuote(DemoPreflightError):
    """Raised only inside the guard preceding a possible HTTP write."""

    def __init__(self, snapshot, cause):
        self.snapshot, self.cause = snapshot, cause
        super().__init__(
            {
                "PRICE": "Prix modifié",
                "FX": "Change modifié",
                "PRICE_FX": "Prix et change modifiés",
            }[cause]
        )


def _execution_risk(data, p, pos):
    """Revalue a full fill at the actual stop, with the original cost and FX assumptions."""
    if pos.stop_level is None:
        return None
    sign = 1 if p.direction == "BUY" else -1
    planned = sign * (D(data["entry"]) - p.stop)
    if planned <= 0:
        return None
    distance = max(D(0), sign * (pos.level - pos.stop_level))
    point = D(data["point"]) * D(data["fx"])
    # Foreign CFDs carry a distance-dependent conversion provision on loss.
    conversion = D(data["terms"]["stop_extra"]) / planned if data["currency"] != "EUR" else 0
    return max(D(0), D(data["risk"]) + (distance - planned) * pos.size * (point + conversion))


def _attested_opening(confirm, key, p, size):
    return (
        confirm.deal_reference == key
        and confirm.deal_status == "ACCEPTED"
        and confirm.epic == p.epic
        and confirm.direction == OrderDirection(p.direction)
        and confirm.size == size
        and bool(confirm.deal_id)
        and confirm.status == "OPEN"
        and confirm.affected_deals == ((confirm.deal_id, "OPENED"),)
    )


class Mode(StrEnum):
    OBSERVE = "Observation"
    SIM = "Simulation locale"
    MANUAL = "Manuel"
    AUTO = "Automatique DÉMO"


@dataclass(frozen=True)
class Snapshot:
    account: Account
    terms: Terms
    price: Event
    currency: str
    permission: bool = True
    alert: str = ""
    max_notional: Decimal | None = None
    contract_identity: tuple = ()
    fx_offer: Decimal | None = None


@dataclass(frozen=True)
class Card:
    plan: Plan
    progress: str
    state: str
    reason: str
    ticket: Ticket | None
    mode: Mode
    ended: bool
    approval: str = ""
    price: Event | None = None
    manual: bool = False


def _ticket_copy(data):
    """Lire les chiffres de la réservation sans revaloriser une exécution passée."""
    text_fields = {"profile_version", "currency", "epic", "guaranteed", "terms_version"}
    fields = {}
    for name, value in data.items():
        if name == "reasons":
            fields[name] = tuple(value)
        elif name == "as_of" and value:
            fields[name] = datetime.fromisoformat(value)
        elif name in text_fields or value is None:
            fields[name] = value
        else:
            fields[name] = D(value)
    return Ticket(**fields)


def _restore(data):
    raw = data.copy()

    def condition(row):
        return Condition(
            **(
                row
                | {
                    "threshold": D(row["threshold"]),
                    "upper": D(row["upper"]) if row.get("upper") is not None else None,
                }
            )
        )

    raw["invalidation"] = condition(raw["invalidation"])
    raw["steps"] = tuple(condition(c) for c in raw["steps"])
    raw["evidence"] = tuple(raw["evidence"])
    for key in ("entry", "stop", "target"):
        raw[key] = D(raw[key])
    for key in (
        "valid_from",
        "expires_at",
        "advice_until",
        "thesis_until",
        "review_at",
        "received_at",
    ):
        if isinstance(raw[key], str):
            raw[key] = datetime.fromisoformat(raw[key])
    return Plan(**raw)


def validated(contract, p, source):
    t = source.terms
    if not contract or (
        (
            contract.epic,
            contract.expiry,
            contract.currency,
            contract.point_value,
            contract.minimum_size,
        )
        != (p.epic, p.expiry, source.currency, t.point_value, t.min_size)
        or contract.size_step is not None
        and contract.size_step != t.size_step
        or D(1).scaleb(-contract.decimal_places) != t.price_step
        or (source.contract_identity or t.fixed_minimum is not None)
        and form_identity(contract) != source.contract_identity
    ):
        raise DemoPreflightError("Contrat ou pas IG modifié")


class Desk:
    """All external actions require a volatile activation and a last-moment callback."""

    def __init__(self, ledger, risk, account, clock, latest, broker=None, health=None,
                 *, preparation=None, preflight=None):
        self.preparation = preparation
        self.preflight = preflight
        self.log, self.risk, self.account = ledger, risk, account
        self.clock, self.latest, self.broker, self.health = clock, latest, broker, health
        self.scope = account.scope
        self.mode = Mode.OBSERVE
        self.protect_only = False
        self.ready = False
        self.positions, self.orders = (), ()
        self.connected = False
        self.reason = "Ordres et positions à rapprocher"
        self.watches = {}
        self.cards = {}
        self.as_of = {}
        self.blocks = {}
        self.until = {}
        self.retired = set()
        self.waits = {}
        self.epoch = 0
        self.pending = {}
        self.processed = set()
        self.simulated = {}
        self.last = {}
        self.manual = set()
        self.archived = {}
        self._retry_links = {}
        self._approvals = {}
        self._load()
        self.transition = (self.clock(), "Ouverture de séance en Observation")

    def _load(self):
        simulations = {}
        for row in reversed(self.log.rows(self.scope)):
            key, stage, data = row["attempt"], row["stage"], row["payload"]
            epic = row["epic"]
            if stage == "analyse":
                p = _restore(data["definition"])
                self.as_of[epic] = datetime.fromisoformat(data["as_of"])
                self.watches[epic] = Watch(p, self.clock())
                self.watches[epic].reset(self.clock(), "Reprise · réexamen requis", suspend=True)
                if data.get("manual"):
                    self.manual.add(p.revision)
            elif stage == "suspension":
                lock = tuple(data["side"])
                self.blocks[lock] = data["reason"]
                if data.get("until"):
                    self.until[lock] = datetime.fromisoformat(data["until"])
                else:
                    self.until.pop(lock, None)
            elif stage in ("attente GPT", "niveau demandé"):
                self.waits[data["market"]] = datetime.fromisoformat(data["as_of"])
                for w in self.watches.values():
                    if (
                        w.plan.market == data["market"]
                        and w.plan.revision not in self.manual
                        and not w.plan.scenario_id
                    ):
                        w.stop(data["reason"])
            elif stage == "simulation":
                simulations[key] = data
            elif stage == "validation locale" and key in simulations:
                info = simulations.pop(key)
                p = _restore(info["definition"])
                t = info["planned"]
                filled = self.risk.commitment(key)
                if filled and filled.state not in ("RESERVED", "CLOSED", "RELEASED"):
                    ticket = SimpleNamespace(
                        **{k: D(t[k]) for k in ("entry", "cost", "size", "risk", "spread_cost")}
                    )
                    terms = SimpleNamespace(fx=D(info["fx"]), point_value=D(info["point"]))
                    self.simulated[epic] = (
                        key,
                        p,
                        ticket,
                        SimpleNamespace(terms=terms),
                        datetime.fromisoformat(row["stamp"]),
                    )
                if epic in self.watches:
                    self.watches[epic].stop("Simulation déjà enregistrée")
            elif stage == "sortie simulée":
                self.simulated.pop(epic, None)
            elif stage in {"annulé", "invalidé", "exécuté", "réservé", "expiré", "incertain"}:
                if stage in ("annulé", "invalidé"):
                    self.retired.add(row["idea"])
                w = self.watches.get(epic)
                if w and w.plan.revision == row["revision"]:
                    w.stop(stage)
            if stage in ("envoi", "validation locale") and data.get("ticket"):
                self.archived[epic, row["revision"]] = _ticket_copy(data["ticket"])
                w = self.watches.get(epic)
                if w and w.plan.revision == row["revision"]:
                    # Historical proof of the completed sequence only. No live trigger.
                    w.stop("Transmission enregistrée · à rapprocher")
                    w.counts = {i: c.count for i, c in enumerate(w.plan.steps)}
            if stage == "réservé":
                self.pending[key] = data
            elif stage in ("rejeté", "abandonné", "soldé", "annulation confirmée"):
                self.pending.pop(key, None)
                w = self.watches.get(epic)
                if stage == "soldé" and w and w.plan.revision == row["revision"]:
                    w.stop("Clôture rapprochée")
            elif stage in ("protection", "exécution retrouvée") and key in self.pending:
                self.pending[key].setdefault("opened", row["stamp"])
                self.pending[key].update(data)
            elif stage == "sortie":
                self.processed.add(data["event_id"])
                if key in self.pending:
                    self.pending[key]["left"] = data["left"]
                    if D(data["left"]) == 0:
                        self.pending[key]["last_exit"] = (
                            datetime.fromisoformat(row["stamp"]),
                            data,
                        )
        for w in self.watches.values():
            self._show(w)

    def deactivate(
        self,
        reason="Observation · réarmement explicite",
        *,
        switching=False,
        keep_protection=False,
        suspend_restart=False,
    ):
        self.protect_only = keep_protection and (self.mode == Mode.AUTO or self.protect_only)
        self.epoch += 1
        prior, self.mode = self.mode, Mode.OBSERVE
        if not switching:
            self.transition = (self.clock(), reason)
            self.log.append(
                self.scope,
                self.transition[0],
                "retour en observation",
                prior=prior.value,
                protection=self.protect_only,
                suspend_restart=suspend_restart,
                reason=reason,
                value=self.mode.value,
            )
        for w in self.watches.values():
            w.reset(self.clock(), reason, suspend=True)
            self._show(w)

    def activate(self, mode, scope, *, restarting=False):
        if not isinstance(mode, Mode) or scope != self.scope:
            raise ValueError("Compte ou mode différent")
        if mode in (Mode.AUTO, Mode.MANUAL) and (
            self.account.environment != "DEMO" or not self.ready or not self.connected
        ):
            raise ValueError(self.reason or "Compte non rapproché")
        if mode == Mode.AUTO:
            if self.preparation is None:
                raise ValueError("Évaluation de préparation indisponible")
            decision = self.preparation()
            if not decision.can_activate:
                raise ValueError(" · ".join(decision.auto_blockers))
        self.deactivate(switching=True)
        now = self.clock()
        origin = "Reprise autorisée du compte" if restarting else "Choix volontaire"
        reason = f"{origin} · {mode.value}"
        self.log.append(self.scope, now, "mode", value=mode.value, reason=reason)
        self.mode = mode
        self.transition = (now, reason)
        for w in self.watches.values():
            self._show(w)

    def suspend(self, market, direction, reason, *, until=None):
        k = market, direction
        if until and self.blocks.get(k) and (k not in self.until or self.until[k] >= until):
            return
        if until:
            self.until[k] = until
        else:
            self.until.pop(k, None)
        self.blocks[k] = reason
        self.log.append(
            self.scope,
            self.clock(),
            "suspension",
            side=(market, direction),
            reason=reason,
            until=until,
        )
        self.epoch += 1
        for w in self.watches.values():
            if w.plan.market == market and w.plan.direction == direction:
                w.reset(self.clock(), reason or "Réexamen requis", suspend=True)
                self._show(w)

    def _reviews(self, result, now):
        """Une réponse ne s'applique qu'à la révision effectivement examinée."""
        from .structures import unchanged

        replacements = set()
        for item in result.reviews:
            epic = item.epic
            w = self.watches.get(epic)
            if (
                not w
                or w.ended
                or w.suspended
                or item.until <= now
                or item.active_revision != w.plan.revision
                or item.market != w.plan.market
                or w.plan.revision in self.manual
                or not w.plan.scenario_id
                or w.armed > result.as_of
                or self.as_of[epic] >= result.as_of
                or not w.check_time(now)
            ):
                continue
            row = next(r for r in result.packet["dossier"]["markets"] if r["market"] == item.market)
            op = item.operation
            reason = "Révision et échéances inchangées"
            if op == "KEEP" and not unchanged(w.plan, row, result.as_of):
                op = "SUSPEND"
                reason = "Preuves ou niveaux modifiés · nouveau plan requis"
            if op == "REPLACE":
                replacements.add(item.revision)
                continue
            if op == "CANCEL":
                self.control(epic, w.plan.revision, "cancel")
                reason = "Annulation explicite du plan"
            elif op == "SUSPEND":
                if item.operation == "SUSPEND":
                    reason = "Suspension explicite du plan"
                self.epoch += 1
                w.reset(now, reason, suspend=True)
                self._show(w)
            self.as_of[epic] = result.as_of
            self.log.append(
                self.scope,
                now,
                "réexamen du plan",
                w.plan,
                operation=op,
                reason=reason,
                review=item.revision,
                progress=w.progress,
                dossier_id=result.dossier_id,
                unique=("réexamen", item.revision),
            )
        return replacements

    def ingest(self, result: AnalysisResult):
        now = self.clock()
        if result.received_at > now or result.as_of > result.received_at:
            return
        for w in self.watches.values():
            if (
                not w.ended
                and not w.suspended
                and not w.index
                and w.plan.steps[0].kind == "EVENT"
                and result.as_of > w.armed
            ):
                from .analysis import reviewed_publication

                evidence = reviewed_publication(w.plan, result)
                if evidence:
                    self.process(
                        Event(
                            w.plan.epic,
                            result.received_at,
                            result.received_at,
                            frame="EVENT",
                            published=evidence,
                            reviewed=True,
                        )
                    )
        for o in result.suspensions:
            if not o.valid(now) or not o.evidence:
                continue
            for side in ("BUY", "SELL"):
                if o.value not in (side, "BOTH"):
                    continue
                if any(
                    w.plan.market == o.market and self.as_of[e] > o.as_of
                    for e, w in self.watches.items()
                ):
                    continue
                self.suspend(
                    o.market, side, o.reason or "Opposition documentée", until=o.expires_at
                )
        replacements = self._reviews(result, now)
        for o in result.observations:
            if o.field == "action" and o.value == "WATCH" and not o.epic and o.valid(now):
                if reason := result.plan_rejection(o.market):
                    # Traçabilité uniquement. Un refus ne remplace pas un plan encore valide.
                    self.log.append(
                        self.scope,
                        now,
                        "plan GPT écarté",
                        market=o.market,
                        as_of=o.as_of,
                        reason=reason,
                        dossier_id=o.dossier_id,
                        unique=("refus GPT", o.revision),
                    )
            if o.field == "action" and o.value in ("WAIT", "REQUEST_LEVEL") and o.valid(now):
                if self.waits.get(o.market, o.as_of) > o.as_of or any(
                    w.plan.market == o.market and self.as_of[e] > o.as_of
                    for e, w in self.watches.items()
                ):
                    continue
                self.waits[o.market] = o.as_of
                review = {}
                stage = "attente GPT"
                reason = "Nouvelle attente · " + o.reason
                if o.value == "REQUEST_LEVEL":
                    stage = "niveau demandé"
                    review = level_reports(result)[o.market]
                    outcome = review["result"]
                    reason = f"Niveau demandé · {outcome['reason']} · {outcome['review']}"
                self.log.append(
                    self.scope,
                    now,
                    stage,
                    market=o.market,
                    as_of=o.as_of,
                    reason=reason,
                    unique=("attente", o.revision),
                    **({"level_request": review} if review else {}),
                )
                for epic, w in self.watches.items():
                    if (
                        w.plan.market == o.market
                        and not w.plan.scenario_id
                        and o.as_of >= self.as_of[epic]
                        and w.plan.revision not in self.manual
                    ):
                        self.epoch += 1
                        self.as_of[epic] = o.as_of
                        w.stop(reason)
                        self._show(w)
        for p in result.plans:
            if (
                p.plan_id in self.retired
                or (p.market in self.waits and self.waits[p.market] >= result.as_of)
                or p.dossier_id != result.dossier_id
                or p.received_at != result.received_at
                or p.epic in self.as_of
                and self.as_of[p.epic] >= result.as_of
            ):
                continue
            current = self.watches.get(p.epic)
            if p.scenario_id:
                # Ne réarmer ni sur une réponse antérieure à un changement de séance,
                # ni sur le retour tardif d'une décision visant un autre plan.
                targeted = any(r.revision == p.revision for r in result.reviews)
                if (
                    self.transition[0] > result.as_of
                    or targeted
                    and p.revision not in replacements
                    or current
                    and not current.ended
                    and p.revision not in replacements
                ):
                    continue
                if current and p.revision in replacements:
                    self.log.append(
                        self.scope,
                        now,
                        "réexamen du plan",
                        current.plan,
                        operation="REPLACE",
                        review=p.revision,
                        dossier_id=result.dossier_id,
                        progress=current.progress,
                    )
            k = p.market, p.direction
            if (
                k in self.until
                and result.as_of > self.until[k]
                and p.received_at <= now < min(p.expires_at, p.advice_until, p.thesis_until)
            ):
                self.suspend(*k, "")
            current = self.watches.get(p.epic)
            if current and not current.ended and current.plan.revision in self.manual:
                continue
            self.arm(p, result.as_of)

    def arm(self, p, as_of, *, manual=False):
        now = self.clock()
        if not (
            p.steps
            and p.direction in ("BUY", "SELL")
            and p.received_at <= now
            and p.epic
            and p.market
            and p.revision
            and p.plan_id
        ):
            raise ValueError("Plan incomplet")
        self.epoch += 1
        if manual:
            self.manual.add(p.revision)
        self.log.append(
            self.scope,
            now,
            "analyse",
            p,
            **{"definition": asdict(p), "as_of": as_of, "manual": manual},
        )
        self.as_of[p.epic] = as_of
        w = self.watches[p.epic] = Watch(p, now)
        if self.blocks.get((p.market, p.direction)):
            w.reset(now, self.blocks[p.market, p.direction], suspend=True)
        w.check_time(now)
        return self._show(w)

    def control(self, epic, revision, action):
        w = self.watches[epic]
        if w.plan.revision != revision or w.ended:
            return
        self.epoch += 1
        if action == "cancel":
            self.retired.add(w.plan.plan_id)
            w.stop("Annulé par l’utilisateur")
            self.log.append(self.scope, self.clock(), "annulé", w.plan)
        elif action == "resume" and not self.blocks.get((w.plan.market, w.plan.direction)):
            w.reset(self.clock(), "Nouvelles confirmations requises")
        else:
            w.reset(self.clock(), "Suspension manuelle", suspend=True)
        return self._show(w)

    def _scope(self):
        from .health import Scope

        return Scope(self.account.environment, self.account.account_id, self.mode.name)

    def _health(self, p, stage, **kw):
        if self.health:
            self.health.record(
                self._scope(),
                "decision",
                uuid4().hex,
                self.clock(),
                idea=p.plan_id,
                market=p.market,
                epic=p.epic,
                side=p.direction,
                strategy="intraday",
                version="2.0",
                setup=p.scenario,
                horizon=str(p.horizon_minutes),
                stage=stage,
                revision=p.revision,
                **kw,
            )

    def _show(self, w, quote=None, approval="", ticket=None):
        p = w.plan
        if not approval:
            self._approvals.pop(p.epic, None)
        if w.ended and ticket is None:
            ticket = self.archived.get((p.epic, p.revision))
        if ticket is None and not w.ended:
            s = self.latest(p)
            if s and s.account.scope == self.scope and s.terms.epic == p.epic:
                quote = s.price
                if quote.fresh(self.clock()):
                    ticket = self._quote(p, s, preview=not w.completed)
        card = Card(
            p,
            w.progress,
            w.state,
            w.reason,
            ticket,
            self.mode,
            w.ended,
            approval,
            quote,
            p.revision in self.manual,
        )
        self.cards[p.epic] = card
        stamp = (p.revision, w.state, w.reason, w.progress, ticket.reasons if ticket else ())
        if self.last.get(p.epic) != stamp:
            self.last[p.epic] = stamp
            self.log.append(
                self.scope,
                self.clock(),
                "suivi",
                p,
                state=w.state,
                reason=w.reason,
                progress=w.progress,
                ticket=ticket,
                mode=self.mode.value,
            )
            self._health(
                p,
                "observed" if not w.completed else "triggered",
                reasons=[w.reason, *(ticket.reasons if ticket else ())],
                ticket=asdict(ticket) if ticket else {},
            )
        return card

    def _args(self, p, s):
        a = s.account
        if self.mode == Mode.SIM:
            a = replace(a, environment="SIMULATION")
        return (a, s.terms, p.direction, s.price.bid, s.price.ask, p.stop, p.target, p.entry)

    def _quote(self, p, s, preview=False):
        args = self._args(p, s)
        kw = dict(underlying=p.market, at=self.clock())
        ticket = self.risk.quote(*args, **kw)
        if preview and ticket.max_entry is not None:
            spread = s.price.ask - s.price.bid
            x = ticket.max_entry
            bid, ask = (x - spread, x) if p.direction == "BUY" else (x, x + spread)
            ticket = self.risk.quote(*args[:3], bid, ask, *args[5:], **kw)
        if (
            s.max_notional is not None
            and ticket.size
            and ticket.entry
            and (ticket.size * ticket.entry * s.terms.fx * s.terms.point_value > s.max_notional)
        ):
            ticket = ticket.refused("Plafond nominal du compte dépassé")
        return ticket

    def _block(self, p, s):
        if (
            not s
            or s.account.scope != self.scope
            or s.terms.epic != p.epic
            or s.price.epic != p.epic
        ):
            return "Contrat ou compte non vérifié"
        if not s.price.fresh(self.clock()):
            return "Cotation non négociable ou périmée"
        if s.alert:
            return s.alert
        if self.blocks.get((p.market, p.direction)):
            return "Suspension en vigueur"
        if self.mode == Mode.SIM and p.epic in self.simulated:
            return "Simulation déjà ouverte sur ce contrat"
        if self.mode == Mode.AUTO:
            if p.revision in self.manual:
                return "Révision manuelle · confirmer en mode manuel"
            if not self.watches[p.epic].m5 and p.scenario != "immediate":
                return "Confirmation M5 requise"
            if self.health and self.health.suspended(self._scope(), "intraday"):
                return "Stratégie suspendue"
        if self.mode in (Mode.MANUAL, Mode.AUTO) and (
            not self.ready
            or not self.connected
            or not s.permission
            or s.account.environment != "DEMO"
        ):
            return self.reason or "Autorisation DÉMO absente"
        return ""

    def process(self, e):
        now = self.clock()
        if e.epic in self.simulated and e.fresh(now):
            self._mark(e)
        w = self.watches.get(e.epic)
        if not w or w.ended:
            return self.cards.get(e.epic)
        p = w.plan
        if not w.advance(e, now):
            if w.ended:
                self.retired.add(p.plan_id)
                self.log.append(self.scope, now, "invalidé", p, reason=w.reason)
            return self._show(w)
        s = self.latest(p)
        problem = self._block(p, s)
        if problem or s.price != e:
            w.reason = problem or "Prix remplacé · nouvelle cotation requise"
            return self._show(w)
        t = self._quote(p, s)
        if not t.ok:
            reason = " · ".join(t.reasons)
            if p.reconfirm:
                w.reset(now, reason)
            w.state = "Refusé"
            w.reason = reason
            return self._show(w, e, ticket=t)
        if self.mode == Mode.OBSERVE:
            w.state = "Admissible"
            w.reason = "Observation · aucune transmission"
        elif self.mode == Mode.MANUAL:
            w.state = "À confirmer"
            w.reason = "Confirmation explicite requise"
            self._approvals[p.epic] = s
            return self._show(w, e, uuid4().hex, t)
        else:
            return self._submit(w, s, t)
        return self._show(w, e, ticket=t)

    def confirm(self, epic, approval):
        w = self.watches[epic]
        card = self.cards[epic]
        s = self.latest(w.plan)
        if (
            not approval
            or approval != card.approval
            or self.mode != Mode.MANUAL
            or not w.check_time(self.clock())
            or self._block(w.plan, s)
            or not card.ticket.ok
        ):
            raise ValueError("Aperçu périmé ou différent")
        previous = self._approvals.pop(epic, None)
        if not previous or not w.completed:
            raise ValueError("Confirmation déjà utilisée")
        if previous != s or replace(self._quote(w.plan, s), as_of=card.ticket.as_of) != card.ticket:
            return self._renew(w, s, "Aperçu modifié", previous.price)
        return self._submit(w, s, card.ticket)

    def _renew(self, w, s, cause, prior_price):
        """A new quote never inherits a click or bypasses a trigger reset."""
        p = w.plan
        # IG can publish two distinct pairs at the same market timestamp. Arrival
        # order alone cannot prove that a confirmed breakout is still valid.
        pair_changed = (s.price.bid, s.price.ask) != (prior_price.bid, prior_price.ask)
        if s.price.at < prior_price.at or (
            pair_changed and s.price.at <= w.latest.get("TICK", prior_price.at)
        ):
            w.reset(self.clock(), "Prix modifié sans heure plus récente · reconfirmer le signal")
            return self._show(w)
        if s.price.at > w.latest.get("TICK", w.armed):
            if not w.advance(s.price, self.clock()):
                if w.ended:
                    self.retired.add(p.plan_id)
                    self.log.append(self.scope, self.clock(), "invalidé", p, reason=w.reason)
                return self._show(w)
        if not w.completed or not w.check_time(self.clock()):
            return self._show(w)
        if problem := self._block(p, s):
            w.reset(self.clock(), problem, suspend=True)
            return self._show(w)
        updated = self._quote(p, s)
        self.log.append(
            self.scope,
            self.clock(),
            "réévaluation",
            p,
            self._retry_links.get((p.plan_id, p.revision), ""),
            reason=cause,
            quote=s.price,
            ticket=updated,
            fx=s.terms.fx,
        )
        if not updated.ok:
            reason = cause + " · " + " · ".join(updated.reasons)
            if p.reconfirm:
                w.reset(self.clock(), reason)
            w.state, w.reason = "Refusé", reason
            return self._show(w, s.price, ticket=updated)
        if self.mode == Mode.MANUAL:
            w.state, w.reason = "À confirmer", cause + " · confirmer le nouveau ticket"
            self._approvals[p.epic] = s
            return self._show(w, s.price, uuid4().hex, updated)
        if self.mode == Mode.AUTO:
            return self._submit(w, s, updated)
        return self._show(w)

    def _submit(self, w, s, t):
        p = w.plan
        epoch = self.epoch
        mode = self.mode
        key = "V2" + uuid4().hex[:26]
        now = self.clock()
        start = monotonic()
        steps = []

        def measure(stage, snapshot=s):
            at = self.clock()
            steps.append(
                {
                    "stage": stage,
                    "at": at,
                    "elapsed_ms": round((monotonic() - start) * 1000, 3),
                    "price_age_ms": (at - snapshot.price.at).total_seconds() * 1000,
                    "received_age_ms": (at - snapshot.price.received).total_seconds() * 1000,
                }
            )

        measure("ticket")
        identity = p.plan_id, p.revision
        retry_of = self._retry_links.get(identity, "")
        ticket = self.risk.reserve(
            key,
            p.plan_id,
            *self._args(p, s),
            underlying=p.market,
            at=now,
            size=t.size,
            revision=p.revision,
            retry_of=retry_of,
        )
        if not ticket.ok:
            w.state = "Refusé"
            w.reason = " · ".join(ticket.reasons)
            return self._show(w, s.price, ticket=ticket)
        measure("réservation")
        self._retry_links.pop(identity, None)
        data = dict(
            definition=asdict(p),
            currency=s.currency,
            size=t.size,
            mode=mode.name,
            risk=t.risk,
            entry=t.entry,
            point=s.terms.point_value,
            fx=s.terms.fx,
            terms=asdict(s.terms),
            planned=t,
            retry_of=retry_of,
            quote=s.price,
            contract_identity=s.contract_identity,
            fx_offer=s.fx_offer,
        )
        if mode == Mode.SIM:
            self.log.append(self.scope, now, "simulation", p, key, **data)
        else:
            self.pending[key] = data
            self.log.append(self.scope, now, "réservé", p, key, **data)
        sent = False

        def final():
            nonlocal sent
            latest = self.latest(p)
            at = self.clock()
            if (
                self.epoch != epoch
                or mode != self.mode
                or self.watches.get(p.epic) is not w
                or w.plan != p
                or not w.check_time(at)
                or not w.completed
            ):
                raise DemoPreflightError("Mode, autorisation ou révision modifiés")
            if problem := self._block(p, latest):
                raise DemoPreflightError(problem)
            if mode == Mode.AUTO and self.preflight is not None:
                self.preflight(p, latest, at)
            measure("session", latest)
            if (
                not s.price.fresh(at)
                or monotonic() - start > 5
                or latest.price.at < s.price.at
                or latest.price.received < s.price.received
                or latest.price.at <= w.completed
            ):
                raise DemoPreflightError("Tentative périmée ou cotation antérieure")
            if latest.currency != s.currency or latest.max_notional != s.max_notional:
                raise DemoPreflightError("Devise ou plafond nominal modifié")
            if latest.contract_identity != s.contract_identity:
                raise DemoPreflightError("Fiche du contrat modifiée")
            new_price = (latest.price.bid, latest.price.ask) != (s.price.bid, s.price.ask)
            new_fx = (latest.terms.fx, latest.fx_offer) != (s.terms.fx, s.fx_offer)
            if new_price or new_fx:
                raise _NewQuote(
                    latest,
                    "PRICE_FX" if new_price and new_fx else "FX" if new_fx else "PRICE",
                )
            if latest.terms != s.terms:
                raise DemoPreflightError("Conditions financières modifiées")
            recheck = self.risk.recheck(
                key,
                *self._args(p, latest),
                underlying=p.market,
                at=at,
                size=t.size,
                revision=p.revision,
            )
            if not recheck.ok:
                raise DemoPreflightError(" · ".join(recheck.reasons))
            if replace(recheck, as_of=t.as_of, budget=t.budget) != t:
                raise DemoPreflightError("Révision financière refusée")
            measure("dernier contrôle", latest)
            self.log.append(
                self.scope,
                at,
                "envoi" if mode != Mode.SIM else "validation locale",
                p,
                key,
                quote=latest.price,
                ticket=recheck,
                fx_offer=latest.fx_offer,
                retry_of=retry_of,
                timings=steps,
            )
            self.archived[p.epic, p.revision] = recheck
            sent = True

        def check_market(contract, market):
            measure("compte et contrat")
            validated(contract, p, s)
            if market.min_stop.unit != "POINTS" or market.min_stop.value > min(
                s.terms.min_stop, s.terms.min_limit
            ):
                raise DemoPreflightError("Distances IG modifiées")

        try:
            if mode == Mode.SIM:
                final()
                self.simulated[p.epic] = (key, p, t, s, now)
                self.risk.fill(key, key, t.size, now, price=t.entry)
                self._record_fill(key, data, True, key, now, t.entry, t.size, D(0))
                self.log.append(
                    self.scope, now, "position simulée", p, key, price=t.entry, size=t.size
                )
                w.stop("Ouverture simulée · aucun envoi")
            else:
                with self.broker() as broker:
                    if broker.environment is not IGEnvironment.DEMO:
                        raise DemoPreflightError("Compte hors DÉMO")
                    self._verify_inventory(broker)
                    measure("inventaire")
                    ref = broker.open_session_position(
                        account_currency=s.account.currency,
                        check_market=check_market,
                        epic=p.epic,
                        expiry=p.expiry,
                        currency=s.currency,
                        direction=OrderDirection(p.direction),
                        size=t.size,
                        stop_distance=abs(t.entry - p.stop),
                        limit_distance=abs(t.entry - p.target),
                        deal_reference=key,
                        before_send=final,
                        fixed_levels=(p.stop, p.target),
                    )
                    measure("retour")
                    if not sent or ref != key:
                        sent = True
                        raise ValueError("Référence de transmission divergente")
                    confirm = broker.confirmation(key)
                    measure("confirmation")
                    if confirm.deal_reference != key:
                        raise ValueError("Référence de confirmation divergente")
                    if confirm.deal_status == "REJECTED":
                        if confirm.affected_deals or any(
                            row.deal_reference == key for row in broker.positions()
                        ):
                            raise ValueError("Rejet contradictoire")
                        self.risk.release(key, self.clock())
                        self.pending.pop(key, None)
                        self.log.append(
                            self.scope,
                            self.clock(),
                            "rejeté",
                            p,
                            key,
                            timings=steps,
                        )
                        w.stop("Rejet du courtier · nouvelle décision requise")
                    else:
                        if not _attested_opening(confirm, key, p, t.size):
                            raise ValueError("Confirmation ambiguë")
                        self.log.append(
                            self.scope,
                            self.clock(),
                            "accepté",
                            p,
                            key,
                            link=digest(confirm.deal_id),
                        )
                        positions = broker.positions()
                        match = [v for v in positions if v.deal_id == confirm.deal_id]
                        if (
                            len(match) != 1
                            or (confirm.level is not None and confirm.level != match[0].level)
                            or not self._adopt(key, match[0])
                        ):
                            raise ValueError("Protection à rapprocher")
                        measure("protection")
                        self.positions, self.orders = positions, broker.working_orders()
                        self.inventory = self._signature(self.positions, self.orders)
                        self.reason = f"{len(positions)} position(s) · protections relues"
                        w.stop("Position relue · protections confirmées")
                        self.log.append(
                            self.scope,
                            self.clock(),
                            "exécuté",
                            p,
                            key,
                            timings=steps,
                        )
        except Exception as exc:
            if sent:
                self.ready = False
                self.reason = "Issue incertaine · rapprochement requis"
                self.risk.uncertain(key, self.clock())
                self.log.append(
                    self.scope,
                    self.clock(),
                    "incertain",
                    p,
                    key,
                    error=type(exc).__name__,
                    timings=steps,
                )
                w.stop(self.reason)
                if self.mode in (Mode.AUTO, Mode.MANUAL):
                    self.deactivate(self.reason, keep_protection=True)
            else:
                reason = str(exc) if isinstance(exc, DemoPreflightError) else type(exc).__name__
                renewed = (
                    isinstance(exc, _NewQuote)
                    and not retry_of
                    and mode in (Mode.AUTO, Mode.MANUAL)
                    and self.risk.abandon_quote(key, self.clock(), exc.cause)
                )
                if not renewed:
                    self.risk.release(key, self.clock())
                    if retry_of and isinstance(exc, _NewQuote):
                        reason += " · réévaluation déjà effectuée"
                self.pending.pop(key, None)
                self.log.append(
                    self.scope,
                    self.clock(),
                    "abandonné",
                    p,
                    key,
                    error=type(exc).__name__,
                    reason=reason,
                    timings=steps,
                    renewable=renewed,
                )
                if self.watches.get(p.epic) is not w:
                    return self.cards.get(p.epic)
                if renewed:
                    self._retry_links[identity] = key
                    return self._renew(w, exc.snapshot, reason, s.price)
                if not w.suspended:
                    w.reset(self.clock(), "Contrôle final refusé · " + reason, suspend=True)
        return self._show(w, s.price, ticket=t)

    def _record_fill(self, key, data, opening, event, at, price, qty, fee, net=None):
        if not self.health:
            return
        p = data["definition"]
        from .health import Scope

        self.health.record(
            Scope(self.account.environment, self.account.account_id, data["mode"]),
            "fill",
            event,
            at,
            idea=p["plan_id"],
            market=p["market"],
            epic=p["epic"],
            side=p["direction"],
            strategy="intraday",
            version="2.0",
            setup=p["scenario"],
            horizon=str(p["horizon_minutes"]),
            position=key,
            decision_id=p["plan_id"],
            opening=opening,
            price=price,
            quantity=qty,
            point_value=D(data["point"]),
            fx=D(data["fx"]),
            risk_eur=D(data["risk"]) * qty / D(data["size"]),
            fee=fee,
            final=True,
            net=net,
        )

    def _mark(self, e):
        key, p, t, s, start = self.simulated[e.epic]
        sign = 1 if p.direction == "BUY" else -1
        price = e.bid if sign == 1 else e.ask
        if (
            sign * (price - p.stop) > 0
            and sign * (price - p.target) < 0
            and e.at < start + timedelta(minutes=p.horizon_minutes)
        ):
            return
        net = (price - t.entry) * sign * t.size * s.terms.fx * s.terms.point_value
        fees = t.cost - t.spread_cost
        net -= fees
        self.risk.close_position(key, key + "exit", t.size, net, e.received)
        self.log.append(self.scope, e.received, "sortie simulée", p, key, price=price, net=net)
        data = dict(
            definition=asdict(p),
            point=s.terms.point_value,
            fx=s.terms.fx,
            risk=t.risk,
            size=t.size,
            mode="SIM",
        )
        self._record_fill(key, data, False, key + "exit", e.received, price, t.size, fees, net)
        del self.simulated[e.epic]

    def _adopt(self, key, pos):
        data = self.pending[key]
        p = _restore(data["definition"])
        if (
            (data.get("link") and digest(pos.deal_id) != data["link"])
            or pos.deal_reference != key
            or pos.epic != p.epic
            or pos.expiry != p.expiry
            or pos.currency != data["currency"]
            or pos.direction.value != p.direction
            or pos.size != D(data.get("left", data["size"]))
        ):
            return False
        protected = (
            pos.limit_level == p.target
            and pos.stop_level is not None
            and (pos.stop_level >= p.stop if p.direction == "BUY" else pos.stop_level <= p.stop)
        )
        link = digest(pos.deal_id)
        now = self.clock()
        planned = data.get("planned")
        if isinstance(planned, dict):
            planned = _ticket_copy(planned)
        bound = p.entry
        if planned and planned.max_entry is not None:
            bound = (min if p.direction == "BUY" else max)(bound, planned.max_entry)
        if not data.get("link"):
            actual = _execution_risk(data, p, pos)
            self.risk.fill(
                key,
                link,
                pos.size,
                now,
                protected=protected,
                price=pos.level,
                execution_risk=actual,
            )
            self.log.append(
                self.scope,
                now,
                "position relue",
                p,
                key,
                unique=("position", key),
                price=pos.level,
                size=pos.size,
                stop=pos.stop_level,
                target=pos.limit_level,
                estimated_risk=data["risk"],
                execution_risk=actual,
                fx=data["fx"],
                bound=bound,
                difference=pos.level - D(data["entry"]),
            )
            if actual is not None:
                data["risk"] = actual
            self._record_fill(key, data, True, link, now, pos.level, pos.size, None)
            self._health(p, "opened")
        if (
            protected != data.get("protected")
            or self.risk.commitment(key).state == "UNKNOWN"
            or D(data.get("stop") or 0) != pos.stop_level
        ):
            self.risk.protect(key, now, confirmed=protected)
            self.log.append(
                self.scope,
                now,
                "protection",
                p,
                key,
                link=link,
                protected=protected,
                entry=pos.level,
                risk=data["risk"],
                stop=pos.stop_level,
                target=pos.limit_level,
            )
        data.update(
            link=link,
            entry=pos.level,
            protected=protected,
            stop=pos.stop_level,
            target=pos.limit_level,
        )
        data.setdefault("opened", now.isoformat())
        outside = pos.level > bound if p.direction == "BUY" else pos.level < bound
        if outside:
            self.log.append(
                self.scope,
                now,
                "écart d’exécution",
                p,
                key,
                unique=("hors borne", key),
                price=pos.level,
                bound=bound,
                reason="Prix hors borne · vérifier la position et les protections",
            )
        return protected and not outside

    def close_fill(self, key, event_id, at, quantity, price, net, fee=None, *, reason="IG"):
        if event_id in self.processed:
            return False
        d = self.pending[key]
        remaining = D(d.get("left", d["size"]))
        if net is None or quantity <= 0 or quantity > remaining or not d.get("link"):
            raise ValueError("Clôture non rapprochée")
        self.risk.close_position(key, event_id, quantity, net, at)
        p = _restore(d["definition"])
        d["left"] = remaining - quantity
        self.log.append(
            self.scope,
            at,
            "sortie",
            p,
            key,
            unique=("sortie", event_id),
            event_id=event_id,
            left=d["left"],
            quantity=quantity,
            price=price,
            net=net,
            fee=fee,
            reason=reason,
        )
        self.processed.add(event_id)
        self._record_fill(key, d, False, event_id, at, price, quantity, fee, net)
        if d["left"] == 0:
            self._finish(key, p, at)
        return True

    def _finish(self, key, p, at):
        reason = "Clôture rapprochée"
        self.log.append(self.scope, at, "soldé", p, key, unique=("soldé", key), reason=reason)
        self.pending.pop(key)
        watch = self.watches.get(p.epic)
        if watch and watch.plan.revision == p.revision:
            watch.stop(reason)
            card = self.cards.get(p.epic)
            if card and card.plan.revision == p.revision:
                self.cards[p.epic] = replace(card, reason=reason, ended=True, approval="")

    def _finish_interrupted(self, key, d):
        """A committed final fill may precede both the health event and the closing marker."""
        order = self.risk.commitment(key)
        if (
            not order
            or order.scope != self.scope
            or order.state != "CLOSED"
            or order.filled != order.closed
            or order.closed != D(d["size"])
            or "last_exit" not in d
        ):
            return False
        at, last = d["last_exit"]
        self._record_fill(
            key,
            d,
            False,
            last["event_id"],
            at,
            D(last["price"]),
            D(last["quantity"]),
            D(last["fee"]) if last["fee"] is not None else None,
            D(last["net"]),
        )
        self._finish(key, _restore(d["definition"]), at)
        return True

    def _recover_closed(self, key, d, p, confirmation, records):
        """A confirmed position closed before its first read. Require exact complete fills."""
        link = digest(confirmation.deal_id)
        rows = [r for r in records.rows if digest(r.reference) == link]
        order = self.risk.commitment(key)
        if (
            not order
            or order.scope != self.scope
            or order.state not in ("UNKNOWN", "SENT", "OPEN")
            or order.size != D(d["size"])
            or order.idea != p.plan_id
            or not rows
            or records.truncated
            or confirmation.level is None
        ):
            return False
        opened = rows[0].opened_at_utc
        if (
            not opened
            or opened < datetime.fromisoformat(order.created).replace(microsecond=0)
            or any(
                not r.signed_size
                or (r.signed_size > 0) != (p.direction == "BUY")
                or r.currency != self.account.currency
                or r.entry != confirmation.level
                or r.exit is None
                or r.realized_pnl is None
                or r.opened_at_utc != opened
                or r.closed_at_utc < opened
                for r in rows
            )
            or sum(abs(r.signed_size) for r in rows) != order.size
        ):
            return False
        if order.filled:
            if order.filled != order.size or order.entry != confirmation.level:
                return False
            actual = order.risk
        else:
            actual = _execution_risk(d, p, confirmation)
            self.risk.fill(
                key,
                link,
                order.size,
                opened,
                protected=False,
                price=confirmation.level,
                execution_risk=actual,
            )
        recovered = dict(
            link=link,
            entry=confirmation.level,
            opened=opened.isoformat(),
            risk=actual if actual is not None else d["risk"],
            protected=False,
            reason="Ouverture et clôture attestées par l’historique",
        )
        d.update(recovered)
        self._record_fill(key, d, True, link, opened, confirmation.level, order.size, None)
        self.log.append(
            self.scope,
            self.clock(),
            "exécution retrouvée",
            p,
            key,
            unique=("exécution retrouvée", key),
            **recovered,
        )
        return True

    @staticmethod
    def _signature(positions, orders):
        return frozenset(
            (
                p.deal_id,
                p.epic,
                p.size,
                p.direction,
                p.level,
                getattr(p, "stop_level", None),
                getattr(p, "stop_distance", None),
            )
            for p in (*positions, *orders)
        )

    def _verify_inventory(self, broker):
        if self._signature(broker.positions(), broker.working_orders()) != self.inventory:
            self.ready = False
            raise DemoPreflightError("Inventaire modifié")

    def sync(self, broker):
        self.ready = False
        self.reason = "Rapprochement incomplet"
        self.connected = broker.environment is IGEnvironment.DEMO
        if not self.connected:
            return False
        positions = broker.positions()
        orders = broker.working_orders()
        self.inventory = self._signature(positions, orders)
        self.positions, self.orders = positions, orders
        missing = []
        for key, d in list(self.pending.items()):
            match = [v for v in positions if v.deal_reference == key]
            records = None
            if not match and d.get("link") and D(d.get("left", d["size"])) == 0:
                if not self._finish_interrupted(key, d):
                    missing.append(key)
                continue
            if not d.get("link"):
                # Lost acknowledgement or delayed confirmation. A matching market
                # alone cannot establish that the account owns this execution.
                p = _restore(d["definition"])
                try:
                    confirmation = broker.confirmation(key)
                except Exception as exc:
                    self.log.append(
                        self.scope,
                        self.clock(),
                        "confirmation en attente",
                        p,
                        key,
                        unique=("confirmation en attente", key, type(exc).__name__),
                        error=type(exc).__name__,
                    )
                    missing.append(key)
                    continue
                if (
                    confirmation.deal_reference == key
                    and confirmation.deal_status == "REJECTED"
                    and not confirmation.affected_deals
                    and not match
                ):
                    self.risk.release(key, self.clock())
                    self.log.append(self.scope, self.clock(), "rejeté", p, key, reconciled=True)
                    self.pending.pop(key)
                    continue
                if not _attested_opening(confirmation, key, p, D(d["size"])):
                    missing.append(key)
                    continue
                if not match:
                    now = self.clock()
                    records = broker.closed_trades(
                        starts_at_utc=now - timedelta(days=7),
                        ends_at_utc=now,
                        currency=self.account.currency,
                        position_fills=True,
                    )
                    if not self._recover_closed(key, d, p, confirmation, records):
                        missing.append(key)
                        continue
                elif (
                    len(match) != 1
                    or confirmation.deal_id != match[0].deal_id
                    or confirmation.level is not None
                    and confirmation.level != match[0].level
                ):
                    missing.append(key)
                    continue
                self.log.append(
                    self.scope,
                    self.clock(),
                    "confirmation rapprochée",
                    p,
                    key,
                    unique=("confirmation rapprochée", key),
                    link=digest(confirmation.deal_id),
                )
            if len(match) == 1 and self._adopt(key, match[0]):
                continue
            if d.get("link") and (
                not match or (len(match) == 1 and match[0].size < D(d.get("left", d["size"])))
            ):
                reduced = D(d.get("left", d["size"])) - (match[0].size if match else D(0))
                now = self.clock()
                records = records or broker.closed_trades(
                    starts_at_utc=now - timedelta(days=7),
                    ends_at_utc=now,
                    currency=self.account.currency,
                    position_fills=True,
                )
                if records.truncated:
                    missing.append(key)
                    continue
                for r in sorted(records.rows, key=lambda x: x.closed_at_utc):
                    if (
                        digest(r.reference) != d["link"]
                        or not r.signed_size
                        or r.currency != self.account.currency
                        or r.exit is None
                        or r.entry != D(d["entry"])
                        or (r.signed_size > 0) != (d["definition"]["direction"] == "BUY")
                    ):
                        continue
                    event = digest(f"{d['link']}|{r.closed_at_utc.isoformat()}")
                    if (
                        event in self.processed
                        or r.realized_pnl is None
                        or abs(r.signed_size) > reduced
                    ):
                        continue
                    self.close_fill(
                        key, event, r.closed_at_utc, abs(r.signed_size), r.exit, r.realized_pnl
                    )
                    reduced -= abs(r.signed_size)
                if key not in self.pending or (match and self._adopt(key, match[0])):
                    continue
            missing.append(key)
        self.external = sum(1 for v in positions if v.deal_reference not in self.pending) + len(
            orders
        )
        self.ready = not missing
        self.reason = (
            f"{len(missing)} exécution(s) à rapprocher"
            if missing
            else f"{len(positions)} position(s) · {len(orders)} différé(s) · IG relu"
        )
        return self.ready
