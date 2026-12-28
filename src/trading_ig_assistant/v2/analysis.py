"""Décodage des avis sur les seuls éléments présents dans le dossier transmis."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from urllib.parse import urlsplit

from trading_ig_assistant.services.session_advice import _context, _price, utc


@dataclass(frozen=True, slots=True)
class Condition:
    kind: str
    side: str
    operator: str
    threshold: Decimal
    count: int = 1
    upper: Decimal | None = None
    timeframe: str = "M5"
    event_id: str = ""
    group: int = 0


@dataclass(frozen=True, slots=True)
class Plan:
    plan_id: str
    revision: str
    market: str
    epic: str
    direction: str
    entry: Decimal
    stop: Decimal
    target: Decimal
    steps: tuple[Condition, ...]
    invalidation: Condition
    valid_from: datetime
    expires_at: datetime
    advice_until: datetime
    thesis_until: datetime
    review_at: datetime
    horizon_minutes: int
    reconfirm: bool
    rationale: str
    scenario: str
    evidence: tuple[str, ...]
    dossier_id: str
    received_at: datetime
    expiry: str = "-"
    zone_id: str = ""
    event_key: str = ""
    event_at_utc: str = ""
    scenario_id: str = ""


@dataclass(frozen=True, slots=True)
class Review:
    market: str
    epic: str
    operation: str
    active_revision: str
    revision: str
    until: datetime


@dataclass(frozen=True, slots=True)
class Observation:
    market: str
    epic: str
    field: str
    value: str
    reason: str
    evidence: tuple[str, ...]
    horizon: str
    dossier_id: str
    as_of: datetime
    received_at: datetime
    expires_at: datetime
    quality: str
    revision: str

    def valid(self, now: datetime) -> bool:
        return self.received_at <= now < self.expires_at


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    dossier_id: str
    as_of: datetime
    received_at: datetime
    observations: tuple[Observation, ...]
    plans: tuple[Plan, ...]
    errors: tuple[str, ...]
    packet: dict
    response: dict
    links: tuple[tuple[str, str], ...] = ()
    reviews: tuple[Review, ...] = ()

    def plan_rejection(self, market: str) -> str:
        """Premier refus de plan du marché, distinct d'un avis secondaire rejeté."""
        if any(p.market == market for p in self.plans):
            return ""
        if not any(
            o.market == market and not o.epic and o.field == "action" and o.value == "WATCH"
            for o in self.observations
        ):
            return ""
        prefix = market + " · "
        for error in self.errors:
            if not error.startswith(prefix):
                continue
            reason = error[len(prefix) :]
            head, sep, _ = reason.partition(" · ")
            if head in {
                "contrat inconnu ou dupliqué",
                "liste de contrats invalide",
                "réponse antérieure",
                "révision contradictoire",
            }:
                continue
            if not sep or head in _PLAN_ERRORS:
                return reason
        return ""

    @property
    def suspensions(self) -> tuple[Observation, ...]:
        return tuple(o for o in self.observations if o.field == "suspend")


# Ne transmettre au modèle que des codes locaux, jamais le texte d'une erreur.
_PLAN_ERRORS = {
    "dernière clôture périmée": "STALE_CLOSE",
    "structure partielle": "MISSING_FRAME",
    "paire de prix indisponible": "MISSING_QUOTE",
    "base de prix": "BASIS",
    "géométrie du ticket": "PRICE_ORDER",
    "ordre des étapes": "STEPS",
    "seuil distinct de la zone": "TRIGGER",
    "sens de l’invalidation": "INVALIDATION",
    "ticket absent": "NO_PLAN",
}


def plan_error_code(reason: str) -> str:
    return _PLAN_ERRORS.get(reason.partition(" · ")[0], "INVALID_PLAN")


def digest(value: object) -> str:
    text = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return sha256(text.encode()).hexdigest()[:24]


def packet_digest(packet: dict) -> str:
    return digest({k: v for k, v in packet.items() if k != "dossier_id"})


def reviewed_publication(plan: Plan, result: AnalysisResult) -> str:
    """Relie deux éditions de la même annonce à une révision explicitement maintenue."""
    if not (plan.steps and plan.steps[0].kind == "EVENT" and plan.event_key and plan.event_at_utc):
        return ""
    try:
        scheduled = utc(plan.event_at_utc)
        if not (
            plan.received_at < scheduled <= result.as_of <= result.received_at
            and plan.valid_from
            <= result.received_at
            < min(plan.advice_until, plan.expires_at, plan.thesis_until)
            and plan.dossier_id != result.dossier_id == packet_digest(result.packet)
        ):
            return ""
        dossier = result.packet["dossier"]
        row = next(r for r in dossier["markets"] if r["market"] == plan.market)
        if (row["session"]["epic"], row["session"]["expiry"]) != (plan.epic, plan.expiry):
            return ""
        # Une opposition, une ambiguïté ou un remplacement du plan interdisent sa reprise.
        if any(e.startswith(plan.market + " · ") or " · " not in e for e in result.errors):
            return ""
        current = [o for o in result.observations if o.market == plan.market]
        if any(o.field in ("action", "suspend") for o in current):
            return ""
        (note,) = [o for o in current if o.field == "publication"]
        if not (
            note.value == plan.revision
            and note.dossier_id == result.dossier_id
            and note.received_at == result.received_at
            and note.as_of == result.as_of
            and note.valid(result.received_at)
        ):
            return ""
        event_ids = {e["source_id"] for e in row["events"]}
        (cited,) = [
            s
            for s in dossier["sources"]
            if s["source_id"] in event_ids
            and s["source_id"] == note.evidence[0]
            and s.get("event_key", s["source_id"]) == plan.event_key
        ]
        # Revérifier la preuve locale et le domaine de publication, même pour un résultat relu.
        verified = parse_response(
            result.packet, result.response, received_at=result.received_at, links=dict(result.links)
        )
        if (
            note in verified.observations
            and scheduled <= utc(cited["published_at_utc"]) <= result.as_of
        ):
            return plan.steps[0].event_id
    except (*_INVALID, StopIteration, IndexError):
        return ""
    return ""


class Rejection(ValueError):
    """Code local issu d'une liste fermée, sans recopier de texte reçu."""


_INVALID = (KeyError, ValueError, TypeError, ArithmeticError, OverflowError)


def _require(ok, reason: str) -> None:
    if not ok:
        raise Rejection(reason)


def _fields(obj, prototype):
    from trading_ig_assistant.adapters.openai_session_packet import check_fields

    check_fields(obj, prototype)


def _references(ids, bars, levels, sources):
    _require(len(ids) == len(set(ids)), "preuve dupliquée")
    for key in ids:
        if key not in bars and key not in levels and key not in sources:
            code = (
                "bougie inconnue"
                if key.startswith(("M5@", "M15@", "H1@", "H4@"))
                else "niveau inconnu"
                if "@" in key
                else "source inconnue"
            )
            raise Rejection(code)


def _condition(raw, session, prices, events):
    kind = raw["kind"]
    value = _price(raw["threshold"])
    upper = _price(raw["upper"]) if raw["upper"] is not None else None
    operator = raw["operator"]
    event = raw["event_id"]
    _require(value in prices and (upper is None or upper in prices), "seuil sans preuve")
    _require(
        raw["side"] == session["basis"],
        f"base de prix · {kind} en {raw['side']} au lieu de {session['basis']} · "
        "la borne d’entrée relève du champ entry",
    )
    _require(
        (operator == "BETWEEN") == (upper is not None) == (kind == "ZONE")
        and (upper is None or upper > value),
        "bornes",
    )
    frame = {"CLOSE": "M5", "EVENT": "EVENT"}.get(kind, "TICK")
    _require(
        raw["timeframe"] == frame and (kind == "CLOSE" or raw["count"] == 1),
        "unité ou nombre de clôtures",
    )
    _require(
        (kind == "EVENT" and event in events) or (kind != "EVENT" and event is None), "calendrier"
    )
    return Condition(
        kind, raw["side"], operator, value, raw["count"], upper, frame, event or "", raw["group"]
    )


def plan_blocker(h: dict, as_of: datetime) -> str:
    """Même contrôle sur les données effectivement envoyées et sur la réponse."""
    quote = h["quote"]
    if not quote or quote["fresh"] is not True:
        return "paire de prix indisponible"
    missing = [k for k in ("H4", "H1", "M15", "M5") if not h["bars"][k]]
    if missing:
        return "structure partielle · " + ", ".join(missing)
    for frame, minutes in (("M5", 5), ("M15", 15), ("H1", 60)):
        date = h["bars"][frame][-1][0].split("@")[1]
        stamp = datetime.strptime(date, "%Y%m%dT%H%MZ").replace(tzinfo=UTC)
        close = stamp + timedelta(minutes=minutes)
        if not close <= as_of < close + timedelta(minutes=minutes):
            return f"dernière clôture périmée · {frame} du {close:%d/%m à %H:%M} UTC"
    return ""


def _plan(raw, row, refs, observations, dossier_id, revision, as_of, received, *, selected=""):
    h = row["session"]
    market = row["market"]
    quote = h["quote"]
    if blocker := plan_blocker(h, as_of):
        raise Rejection(blocker)
    bias = observations.get("bias")
    action = observations.get("action")
    _require(bias and action and action.value == "WATCH", "biais ou action non validé")
    trends = [h["indicators"][f]["trend"] for f in ("H4", "H1")]
    _require(set(trends) != {"↑", "↓"} or "divergence" in observations, "divergence H4/H1")
    levels, bars, sources = refs
    evidence = raw["evidence"]
    _references(evidence, bars, levels, sources)
    _require(
        all(
            any(k in bars and k.startswith(frame + "@") for k in evidence)
            for frame in ("H4", "H1", "M15")
        ),
        "preuves H4/H1/M15 manquantes",
    )
    zone_id = raw["zone_id"]
    _require(zone_id in levels and zone_id in evidence, "zone inconnue")
    zone = levels[zone_id]
    _require(utc(zone["observed_utc"]) <= as_of, "zone future")
    prices = {_price(p) for key in evidence if key in bars for p in bars[key].split()}
    prices.update(_price(levels[k][p]) for k in evidence if k in levels for p in ("low", "high"))
    events = {
        key
        for key, source in sources.items()
        if key in evidence
        and source.get("scheduled_at_utc")
        and source.get("material") is True
        and source.get("verification") == "official"
        and utc(source.get("version_received_at_utc") or source["first_received_at_utc"]) <= as_of
        and utc(source["scheduled_at_utc"]) > received
    }
    steps = tuple(_condition(x, h, prices, events) for x in raw["steps"])
    invalid = _condition(raw["invalidation"], h, prices, events)
    direction = raw["direction"]
    buy = direction == "BUY"
    sign = 1 if buy else -1
    expected = (">", ">=") if buy else ("<", "<=")
    opposite = ("<", "<=") if buy else (">", ">=")
    _require(
        invalid.kind == "CLOSE"
        and invalid.count == 1
        and invalid.operator in opposite
        and invalid.group == 0,
        "sens de l’invalidation",
    )
    entry, stop, target = (_price(raw[k]) for k in ("entry", "stop", "target"))
    # Seule une borne recalculée par structures.unpack peut être absente des OHLC.
    _require({stop, target} <= prices and (selected or entry in prices), "prix sans preuve")
    scenario = raw["scenario"]
    reversal = scenario in {"rebound", "pullback", "reversal", "range"}
    role = "resistance" if buy != reversal else "support"
    _require(zone["role"] == role, "sens ou zone incompatible")
    trigger = _price(zone["high" if buy else "low"])
    _require(
        sign * stop < sign * invalid.threshold,
        "géométrie du ticket · stop identique au seuil d’invalidation"
        if stop == invalid.threshold
        else "géométrie du ticket · stop du mauvais côté de l’invalidation",
    )
    _require(
        sign * invalid.threshold < sign * trigger < sign * entry < sign * target,
        "géométrie du ticket · ordre incorrect entre invalidation, seuil, entrée et cible",
    )
    for item in levels.values():
        if item["role"] == ("resistance" if buy else "support"):
            obstacle = _price(item["low" if buy else "high"])
            _require(not (sign * trigger < sign * obstacle < sign * target), "obstacle avant cible")
    current = _price(quote[h["basis"].lower()])
    exit_price = _price(quote["bid" if buy else "ask"])
    _require(
        sign * current > sign * invalid.threshold and sign * exit_price < sign * target,
        "invalidation ou cible déjà atteinte",
    )
    for step in steps:
        if step.kind in {"CLOSE", "TOUCH", "NOW"}:
            _require(step.operator in expected, "sens du déclencheur")
        if step.kind == "ZONE":
            _require(step.threshold <= trigger <= step.upper, "retour hors zone")
    groups = {c.group for c in steps if c.group}
    for group in groups:
        indexes = [i for i, c in enumerate(steps) if c.group == group]
        _require(
            len(indexes) == indexes[-1] - indexes[0] + 1
            and len({steps[i].timeframe for i in indexes}) == 1,
            "étapes simultanées",
        )
    kinds = tuple(c.kind for c in steps)
    patterns = {
        "retest": ("CLOSE", "ZONE", "CLOSE"),
        "rebound": ("ZONE", "CLOSE"),
        "pullback": ("ZONE", "CLOSE"),
        "reversal": ("ZONE", "CLOSE"),
        "range": ("ZONE", "CLOSE"),
        "trend": ("CLOSE",),
        "event": ("EVENT", "CLOSE"),
        "immediate": ("NOW",),
    }
    if scenario == "breakout":
        _require(set(kinds) <= {"TOUCH", "CLOSE"}, "séquence de cassure")
        _require(kinds[-1] == "CLOSE", "contact seul · alerte informative, clôture M5 requise")
        last_close = _price(h["bars"]["M5"][-1][1].split()[-1])
        _require(max(sign * current, sign * last_close) <= sign * trigger, "cassure déjà passée")
    else:
        _require(
            kinds == patterns[scenario],
            "ordre des étapes · attendu " + " → ".join(patterns[scenario]),
        )
    _require(
        steps[-1].threshold == trigger and (scenario != "retest" or steps[0].threshold == trigger),
        "seuil distinct de la zone",
    )
    if scenario == "immediate":
        last = h["bars"]["M5"][-1]
        _require(
            last[0] in evidence
            and h["bars"]["M15"][-1][0] in evidence
            and sign * _price(last[1].split()[-1]) > sign * trigger,
            "confirmation M5 non attestée",
        )
    valid, end, advice, thesis, review = (
        utc(raw[k])
        for k in ("valid_from", "expires_at", "advice_until", "thesis_until", "review_at")
    )
    minimum = sum(s.count for s in steps if s.kind == "CLOSE" and not s.group)
    minimum += sum(
        max(s.count for s in steps if s.group == g and s.kind == "CLOSE")
        for g in groups
        if any(s.group == g and s.kind == "CLOSE" for s in steps)
    )
    event = sources[steps[0].event_id] if scenario == "event" else {}
    earliest = max(valid, received, utc(event["scheduled_at_utc"]) if event else received)
    _require(
        as_of <= valid
        and max(valid, received) < min(advice, end)
        and end <= thesis
        and received < review <= thesis
        and earliest + timedelta(minutes=minimum * 5) < min(advice, end)
        and advice <= min(action.expires_at, bias.expires_at),
        "fenêtre de validité",
    )
    # Même structure, y compris si le contrat ou la formulation diffèrent.
    identity = digest([market, direction, zone_id.partition(":")[2]])
    return Plan(
        identity,
        revision,
        market,
        h["epic"],
        direction,
        entry,
        stop,
        target,
        steps,
        invalid,
        valid,
        end,
        advice,
        thesis,
        review,
        raw["horizon_minutes"],
        raw["reconfirm"],
        raw["rationale"],
        scenario,
        tuple(evidence),
        dossier_id,
        received,
        h["expiry"],
        zone_id,
        event.get("event_key", steps[0].event_id),
        event.get("scheduled_at_utc", ""),
        selected,
    )


def _observation(raw, context, refs, *, market, epic, partial, revision):
    as_of, received, dossier_id, cached = context
    field, value, ids = raw["field"], raw["value"], raw["evidence"]
    levels, bars, sources = refs
    _references(ids, bars, levels, sources)
    until = utc(raw["expires_at"])
    _require(until > received, "avis expiré")
    choices = {
        "bias": ("LONG", "SHORT", "NEUTRAL"),
        "action": ("WATCH", "WAIT", "REQUEST_LEVEL"),
        "suspend": ("BUY", "SELL", "BOTH"),
    }
    if field in choices:
        _require(value in choices[field], "valeur non admise")
    quality = "partielle" if partial else "documentée"
    cited = {key: sources[key] for key in ids if key in sources}
    if field in {"macro", "geopolitics", "suspend", "event", "publication"} or market == "GLOBAL":
        _require(cited, "source requise")
    if field in {"bias", "trend"}:
        _require(any(k in levels or k in bars for k in ids), "structure absente")
    for key, source in cited.items():
        timestamp = source.get("version_received_at_utc") or source.get("first_received_at_utc")
        if timestamp:
            _require(utc(timestamp) <= as_of, "source future")
        if field == "event":
            _require(
                key == value
                and timestamp
                and source.get("scheduled_at_utc")
                and utc(source["scheduled_at_utc"]) > as_of,
                "annonce sans heure",
            )
            until = min(until, utc(source["scheduled_at_utc"]))
        elif source.get("scheduled_at_utc") or source.get("scheduled_date"):
            _require(field in {"risk", "catalyst", "counter", "action"}, "prévision sans résultat")
        elif source.get("published_at_utc"):
            stamp = utc(source["published_at_utc"])
            _require(timestamp and stamp <= utc(timestamp), "date de publication")
            until = min(until, stamp + timedelta(hours=6))
        else:
            _require(field not in {"climate", "suspend"}, "source non datée")
            quality = "partielle"
    if field in {"suspend", "publication"}:
        _require(ids[0] in cited, "source majeure requise")
        proof = {
            "fact_id": ids[0],
            "action": "suspend" if field == "suspend" else "favor",
            "reason": raw["reason"],
            "counter_case": raw["reason"],
            "before": raw["reason"],
            "context_minutes": min(360, max(1, int((until - as_of).total_seconds() / 60))),
        }
        _, limit, *_ = _context(proof, cited, as_of, cached)
        until = min(until, limit)
    _require(until > received, "preuve périmée")
    return Observation(
        market,
        epic,
        field,
        value,
        raw["reason"],
        tuple(ids),
        "INTRADAY",
        dossier_id,
        as_of,
        received,
        until,
        quality,
        revision,
    )


def _duplicates(rows, key):
    return {
        k
        for k, count in Counter(
            r.get(key) for r in rows if isinstance(r, dict) and isinstance(r.get(key), str)
        ).items()
        if count > 1
    }


def _reason(exc):
    if isinstance(exc, Rejection):
        return str(exc)
    if str(exc).startswith("SESSION_") and str(exc).replace("_", "").isalpha():
        return str(exc)
    return "format ou date"


def _review(row, source, spec, obs, revision, received):
    active = source.get("previous", {}).get("active_plan")
    instruction = row.get("manage")
    if not active:
        _require(instruction is None, "aucun plan actif à réviser")
        return None
    _require(instruction is not None, "gestion du plan actif manquante")
    _fields(instruction, spec["manage"])
    action = obs.get("action")
    _require(action and active["revision"] == instruction["revision"], "révision active inconnue")
    op = instruction["operation"]
    _require(
        (op == "REPLACE") == (action.value == "WATCH") == (row.get("plan") is not None),
        "gestion incompatible avec l’action",
    )
    _require(received < utc(active["until"]), "révision active expirée")
    return Review(
        row["market"],
        row["epic"],
        op,
        active["revision"],
        revision,
        min(utc(active["until"]), action.expires_at),
    )


def parse_response(packet: dict, response: dict, *, received_at: datetime, links=None):
    """Accepte l'enveloppe Responses ou le JSON déjà extrait par le transport épinglé."""
    from trading_ig_assistant.adapters.openai_market_context import (
        OPENAI_RESPONSES_URL,
        OpenAIContextProviderError,
        OpenAIHttpResponse,
        _parse_response,
    )
    from trading_ig_assistant.v2.analysis_packet import LEGACY, VERSION, private_data, schema
    from trading_ig_assistant.v2.structures import catalogue, unpack

    dossier = packet["dossier"]
    rows = {r["market"]: r for r in dossier["markets"]}
    selection = packet.get("prompt_version") == VERSION
    spec = schema(tuple(rows), selection_only=selection)["properties"]
    dossier_id = packet["dossier_id"]
    as_of = utc(dossier["as_of_utc"])
    accepted, plans, errors, reviews = [], [], [], []
    cached = (
        utc(dossier["reused_research_at_utc"]) if dossier.get("reused_research_at_utc") else None
    )
    context = as_of, received_at, dossier_id, cached
    records = dossier["sources"] + packet["sources"]
    sources = {r["source_id"]: dict(r, url="") for r in records}
    try:
        _require(
            utc(received_at.isoformat()) >= as_of and (not cached or cached <= as_of),
            "chronologie incohérente",
        )
        _require(
            dossier_id == packet_digest(packet) and packet["prompt_version"] in (VERSION, LEGACY),
            "dossier altéré",
        )
        for key, link in (links or {}).items():
            if key not in sources:
                continue
            url = urlsplit(link)
            _require(
                url.scheme == "https"
                and url.hostname == sources[key]["host"]
                and not url.username
                and not url.password,
                "source non conforme",
            )
            sources[key]["url"] = url._replace(query="", fragment="").geturl()
        links = {k: v["url"] for k, v in sources.items() if v["url"]}
        _require(len(sources) == len(dossier["sources"] + packet["sources"]), "source dupliquée")
        if "output" in response:
            response = dict(
                _parse_response(
                    OpenAIHttpResponse(
                        json.dumps(response).encode(),
                        OPENAI_RESPONSES_URL,
                        "application/json",
                    ),
                    256_000,
                )
            )
        _require(isinstance(response, dict) and not private_data(response), "contenu privé rejeté")
        json.dumps(response, allow_nan=False)
        _require(response.keys() <= spec.keys(), "champ inattendu")
        _require(response["dossier_id"] == dossier_id, "révision inconnue")
        for key in ("version", "horizon", "summary", "priority_market"):
            _fields(response[key], spec[key])
        _require(isinstance(response["markets"], list), "liste de marchés")
    except (*_INVALID, OpenAIContextProviderError) as exc:
        return AnalysisResult(dossier_id, as_of, received_at, (), (), (_reason(exc),), packet, {})
    row_spec = spec["markets"]["items"]["properties"]

    def consume(raws, prototype, market, refs, partial, revision, epic=""):
        if not isinstance(raws, list):
            errors.append(f"{market} · observations non structurées")
            return {}
        duplicates = _duplicates(raws, "field")
        items = {}
        for raw in raws:
            field = "observation"
            try:
                if (
                    isinstance(raw, dict)
                    and raw.get("field") in prototype["properties"]["field"]["enum"]
                ):
                    field = raw["field"]
                _require(field not in duplicates, "doublon contradictoire")
                _fields(raw, prototype)
                item = _observation(
                    raw, context, refs, market=market, epic=epic, partial=partial, revision=revision
                )
                if item.field == "publication":
                    previous = rows[market].get("previous", {}).get("event_plan")
                    fact = refs[2][item.evidence[0]]
                    _require(
                        previous
                        and previous["revision"] == item.value
                        and previous["epic"] == rows[market]["session"]["epic"]
                        and previous["event_key"] == fact.get("event_key", fact["source_id"])
                        and utc(previous["event_at_utc"]) <= utc(fact["published_at_utc"])
                        and received_at < utc(previous["until"]),
                        "publication sans correspondance",
                    )
                accepted.append(item)
                items[field] = item
            except _INVALID as exc:
                errors.append(f"{market} · {field} · {_reason(exc)}")
        return items

    if response.get("global") is not None:
        consume(
            response["global"],
            spec["global"]["anyOf"][0]["items"],
            "GLOBAL",
            ({}, {}, sources),
            False,
            digest([dossier_id, response["global"]]),
        )
    duplicates = _duplicates(response["markets"], "market")
    for row in response["markets"]:
        key = "Inconnu"
        try:
            _require(isinstance(row, dict) and row.get("market") in rows, "marché inattendu")
            key = row["market"]
            _require(key not in duplicates, "marché dupliqué")
            _require(row.keys() <= row_spec.keys(), "champ marché inattendu")
            source = rows[key]
            h = source["session"]
            _require((h["epic"], h["expiry"]) == (row["epic"], row["expiry"]), "EPIC ou échéance")
            local = {r["source_id"] for r in source["events"]}
            refs = (
                catalogue(h) if selection else {z["id"]: z for z in h["levels"]},
                {bar[0]: bar[1] for group in h["bars"].values() for bar in group},
                {k: v for k, v in sources.items() if k in local or k.startswith("web_")},
            )
            revision = digest([dossier_id, row])
            obs = consume(
                row.get("observations"),
                row_spec["observations"]["items"],
                key,
                refs,
                h["partial"],
                revision,
            )
            contracts = row.get("contracts", [])
            known = {c["contract_id"] for c in source["contracts"]}
            if not isinstance(contracts, list):
                errors.append(f"{key} · liste de contrats invalide")
                contracts = []
            for contract in contracts:
                epic = contract.get("epic") if isinstance(contract, dict) else None
                if (
                    not isinstance(epic, str)
                    or epic not in known
                    or epic in _duplicates(contracts, "epic")
                    or contract.keys() != {"epic", "observations"}
                ):
                    errors.append(f"{key} · contrat inconnu ou dupliqué")
                    continue
                prototype = row_spec["contracts"]["items"]["properties"]["observations"]["items"]
                levels, bars, sources_by_market = refs
                own = epic == h["epic"]
                contract_refs = (
                    {**(levels if own else {}), epic: {}},
                    bars if own else {},
                    sources_by_market,
                )
                consume(
                    contract.get("observations"),
                    prototype,
                    key,
                    contract_refs,
                    h["partial"],
                    revision,
                    epic,
                )
            review = (
                _review(row, source, row_spec, obs, revision, received_at) if selection else None
            )
            idea = row.get("plan")
            if idea is not None:
                _require(
                    not any(e.startswith(key + " · suspend · ") for e in errors),
                    "suspension à clarifier",
                )
                _fields(idea, row_spec["plan"])
                selected = ""
                if selection:
                    _require(
                        row.keys() == row_spec.keys() and response.keys() == spec.keys(),
                        "sélection incomplète",
                    )
                    selected = idea["idea_id"]
                    _references(idea["evidence"], refs[1], refs[0], refs[2])
                    idea = unpack(h, idea, obs, as_of)

                plans.append(
                    _plan(
                        idea,
                        source,
                        refs,
                        obs,
                        dossier_id,
                        revision,
                        as_of,
                        received_at,
                        selected=selected,
                    )
                )
            elif "action" in obs and obs["action"].value == "WATCH":
                errors.append(f"{key} · ticket absent")
            if review:
                reviews.append(review)
        except _INVALID as exc:
            errors.append(f"{key} · {_reason(exc)}")
    if not response["markets"] and not accepted:
        errors.append("Aucun champ exploitable")
    return AnalysisResult(
        dossier_id,
        as_of,
        received_at,
        tuple(accepted),
        tuple(plans),
        tuple(dict.fromkeys(errors)),
        packet,
        response,
        tuple(links.items()),
        tuple(reviews),
    )
