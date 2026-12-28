"""Projection des événements d'avis. Lire le journal ne réarme jamais un plan."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import datetime

from .analysis import AnalysisResult, Observation, digest, packet_digest, plan_error_code
from .analysis_packet import LEGACY, VERSION
from .level_review import level_reports


class AnalysisBook:
    def __init__(self):
        self.history: list[AnalysisResult] = []
        self.active: dict[str, dict] = {}
        self.latest: dict[tuple[str, ...], Observation] = {}
        self.previous: dict[tuple[str, ...], Observation] = {}
        self.last_errors: dict[str, tuple[datetime, tuple[str, ...]]] = {}
        self._seen: set[str] = set()
        self.level_requests: dict[str, dict] = {}
        self._reference: dict[str, datetime] = {}
        self._previous_bias: dict[str, Observation] = {}
        self._bias_at: datetime | None = None

    def update_active(self, cards):
        """Copie publique de la progression. Ne jamais transmettre un ticket ni un compte."""
        active = {}
        for card in cards:
            p = card.plan
            if card.ended or not p.scenario_id or getattr(card, "manual", False):
                continue
            active[p.market] = dict(
                epic=p.epic,
                expiry=p.expiry,
                basis=p.invalidation.side,
                revision=p.revision,
                idea_id=p.scenario_id,
                direction=p.direction,
                scenario=p.scenario,
                zone_id=p.zone_id,
                entry=str(p.entry),
                stop=str(p.stop),
                target=str(p.target),
                threshold=str(p.steps[-1].threshold),
                invalidation=str(p.invalidation.threshold),
                progress=card.progress,
                suspended=card.state == "Suspendu",
                until=min(p.advice_until, p.thesis_until, p.expires_at).isoformat(),
            )
        self.active = active

    def get(self, market, field, *, epic="", horizon="INTRADAY", previous=False):
        table = self.previous if previous else self.latest
        return table.get((market, epic, field, horizon))

    def apply(self, result: AnalysisResult, *, applicable=True) -> AnalysisResult:
        """Retourne seulement le delta admissible, sans dupliquer les alertes."""
        if not applicable:
            return replace(
                result,
                observations=(),
                plans=(),
                reviews=(),
                errors=(*result.errors, "Hors session ou réponse tardive"),
            )
        seen = digest([result.dossier_id, result.response, result.errors])
        if seen in self._seen:
            return replace(
                result,
                observations=(),
                plans=(),
                reviews=(),
                errors=(*result.errors, "Réponse déjà traitée"),
            )
        self._seen.add(seen)
        accepted = []
        errors = list(result.errors)
        new = set()
        prior = {o.market: o for o in self.latest.values() if o.field == "bias"}
        for o in result.observations:
            key = o.market, o.epic, o.field, o.horizon
            current = self.latest.get(key)
            reference = self._reference.get(o.market)
            if reference and reference > o.as_of:
                errors.append(f"{o.market} · réponse antérieure")
                continue
            if current and current.as_of >= o.as_of:
                if current.revision != o.revision:
                    errors.append(f"{o.market} · révision contradictoire")
                continue
            if current:
                self.previous[key] = current
            self.latest[key] = o
            self._reference[o.market] = o.as_of
            new.add(o.market)
            accepted.append(o)
        if any(o.field == "bias" for o in accepted):
            self._previous_bias = prior
            self._bias_at = result.received_at
        valid_actions = {o.revision for o in accepted if o.field == "action"}
        plans = tuple(p for p in result.plans if p.revision in valid_actions)
        markets = set(r["market"] for r in result.packet["dossier"]["markets"]) | new
        for market in markets:
            if market in new:
                self.last_errors.pop(market, None)
            issues = tuple(e for e in errors if e.startswith(market + " · ") or " · " not in e)
            if issues:
                self.last_errors[market] = result.received_at, tuple(dict.fromkeys(issues))
        delta = replace(
            result,
            observations=tuple(accepted),
            plans=plans,
            errors=tuple(dict.fromkeys(errors)),
            reviews=tuple(r for r in result.reviews if r.revision in valid_actions),
        )
        for o in accepted:
            if o.field == "action":
                self.level_requests.pop(o.market, None)
        self.level_requests.update(level_reports(delta))
        self.history.append(delta)
        self.history = self.history[-128:]
        return delta

    def coverage(self, markets, now, *, previous=False):
        result = Counter()
        current = {market: self.get(market, "bias") for market in dict.fromkeys(markets)}
        reference = current
        if previous and self._bias_at:
            # A targeted rejection leaves the prior valid line in BOTH distributions.
            # An expiry compares with the latest accepted snapshot before that expiry.
            if not any(o and self._bias_at < o.expires_at <= now for o in current.values()):
                reference = self._previous_bias
            now = self._bias_at
        for market in current:
            item = reference.get(market)
            if item and item.valid(now):
                result[item.value] += 1
            else:
                result["UNKNOWN"] += 1
        return result

    def level_status(self, market, now):
        request = self.level_requests.get(market)
        if not request:
            return ""
        if now >= datetime.fromisoformat(request["until"]):
            return "Demande de niveau expirée · attendre une nouvelle analyse"
        reply = request["result"]
        return f"{reply['reason']} · {reply['review']}"

    def prior(self):
        result = {}
        for o in self.latest.values():
            if o.field in {"bias", "action", "risk", "scenario", "trend"} and not o.epic:
                result.setdefault(o.market, {})[o.field] = {
                    "value": o.value,
                    "as_of": o.as_of.isoformat(),
                    "until": o.expires_at.isoformat(),
                }
        for market, plan in self.active.items():
            result.setdefault(market, {})["active_plan"] = plan.copy()
        for market, request in self.level_requests.items():
            result[market]["level_request"] = request
        for item in self.history:
            for o in item.observations:
                if o.field != "action" or o.value != "WATCH" or self.get(o.market, "action") != o:
                    continue
                if reason := item.plan_rejection(o.market):
                    h = next(
                        row["session"]
                        for row in item.packet["dossier"]["markets"]
                        if row["market"] == o.market
                    )
                    result[o.market]["plan_issue"] = {
                        "code": plan_error_code(reason),
                        "epic": h["epic"],
                        "expiry": h["expiry"],
                        "basis": h["basis"],
                    }
            for plan in item.plans:
                action = self.get(plan.market, "action")
                if plan.event_key and action and action.revision == plan.revision:
                    result[plan.market]["event_plan"] = {
                        "revision": plan.revision,
                        "event_key": plan.event_key,
                        "event_at_utc": plan.event_at_utc,
                        "epic": plan.epic,
                        "direction": plan.direction,
                        "rationale": plan.rationale,
                        "until": min(plan.expires_at, plan.advice_until).isoformat(),
                    }
        return result

    @classmethod
    def restore(cls, events, now):
        result = cls()
        for event in reversed(events):
            record = event.payload
            if event.timestamp_utc > now or not record.get("applied"):
                continue
            packet = record["packet"]
            if (
                packet["prompt_version"] not in (VERSION, LEGACY)
                or packet_digest(packet) != event.correlation_id
            ):
                raise ValueError("Dossier d'avis incohérent")
            observations = []
            for fields in record["observations"]:
                values = {**fields, "evidence": tuple(fields["evidence"])}
                for field in ("as_of", "received_at", "expires_at"):
                    values[field] = datetime.fromisoformat(fields[field])
                if values["received_at"] != event.timestamp_utc:
                    raise ValueError("Réception d'avis incohérente")
                observations.append(Observation(**values))
            result.apply(
                AnalysisResult(
                    event.correlation_id,
                    datetime.fromisoformat(packet["dossier"]["as_of_utc"]),
                    event.timestamp_utc,
                    tuple(observations),
                    (),
                    tuple(record["errors"]),
                    packet,
                    record["response"],
                    tuple(map(tuple, record["links"])),
                )
            )
        return result
