"""Passive context for intraday simulations. No API, execution or clock dependency."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from trading_ig_assistant.domain.market_advice import QualifiedAdvice


def _utc(value: datetime) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == UTC.utcoffset(value)


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


@dataclass(frozen=True)
class Bias:
    """A dated market bias, never an order, a suspension or an exit instruction."""

    epic: str
    side: int
    as_of: datetime
    received: datetime
    expires: datetime
    horizon: int
    sources: tuple[str, ...]
    fact: str
    invalidation: str
    status: str

    def _supported(self) -> bool:
        return bool(
            self.status == "QUALIFIED"
            and _text(self.epic)
            and type(self.side) is int
            and self.side in (-1, 1)
            and _text(self.fact)
            and _text(self.invalidation)
            and isinstance(self.sources, tuple)
            and self.sources
            and all(_text(s) for s in self.sources)
            and len(set(self.sources)) == len(self.sources)
            and all(_utc(t) for t in (self.as_of, self.received, self.expires))
            and type(self.horizon) is int
            and 1 <= self.horizon <= 360
            and self.as_of <= self.received < self.expires
            and self.expires - self.as_of <= timedelta(minutes=self.horizon)
        )

    def valid(self, epic: str, now: datetime) -> bool:
        return (
            self.epic == epic
            and _utc(now)
            and self._supported()
            and self.received <= now < self.expires
        )

    def label(self, epic: str, now: datetime) -> str:
        if self.epic != epic:
            return "Avis hors contrat"
        if not _utc(now) or not _utc(self.received) or not _utc(self.expires):
            return "Horodatage IA invalide"
        if now < self.received:
            return "Avis non reçu"
        if self.status == "EXPIRED" or now >= self.expires:
            return "Avis expiré"
        if self.status in {"NO_EDGE", "WAIT"}:
            return "Sans préférence directionnelle"
        if not self.valid(epic, now):
            return "Avis non qualifié"
        side = "Haussier" if self.side > 0 else "Baissier"
        return f"{side} · {self.horizon} min · jusqu’au {self.expires:%d/%m %H:%M:%S} UTC"


def adapt(advice: QualifiedAdvice | None, account_ref: str, epic: str) -> Bias | None:
    """Read the scoped, locally checked observation without changing its lifetime."""
    if (
        advice is None
        or not account_ref
        or advice.environment != "demo"
        or advice.account_ref != account_ref
        or advice.epic != epic
    ):
        return None
    status = advice.status
    side = {"FAVOR_LONG": 1, "FAVOR_SHORT": -1}.get(advice.view, 0)
    if status == "QUALIFIED":
        if advice.view in ("WAIT", "NO_EDGE"):
            status = advice.view
        elif (
            not side
            or advice.strength not in ("MEDIUM", "HIGH")
            or advice.impact not in ("MATERIAL", "CRITICAL")
            or advice.bias != advice.view.removeprefix("FAVOR_")
            or not _text(advice.reason)
            or not all(
                _utc(t)
                for t in (advice.published_at_utc, advice.available_at_utc, advice.as_of_utc)
            )
            or not advice.published_at_utc <= advice.available_at_utc <= advice.as_of_utc
        ):
            status = "UNVERIFIED"
    return Bias(
        epic,
        side,
        advice.as_of_utc,
        advice.received_at_utc,
        advice.expires_at_utc,
        advice.horizon_minutes,
        advice.source_ids,
        advice.fact or "",
        advice.counter_case,
        status,
    )


def _unique(items):
    body = dict(items)
    if len(body) != len(items):
        raise ValueError("Clé JSON dupliquée")
    return body


def parse_bias(raw: str, received: datetime, known_sources: tuple[str, ...]) -> Bias:
    """Strict synthetic fixture only. Production input goes through adapt.

    The caller owns receipt time and the set of proved sources. Neither is
    entrusted to the content. The interval ends at the exact stated expiry.
    """
    fields = {
        "epic",
        "side",
        "as_of_utc",
        "expires_at_utc",
        "horizon_minutes",
        "sources",
        "fact",
        "invalidation",
    }
    if not isinstance(raw, str) or not _utc(received):
        raise ValueError("Réception UTC et texte JSON requis")
    body = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(body, dict) or set(body) != fields:
        raise ValueError("Structure de l’avis intraday invalide")
    if not all(_text(body[k]) for k in fields - {"sources", "horizon_minutes"}):
        raise ValueError("Champ obligatoire vide ou non textuel")
    if body["side"] not in ("LONG", "SHORT"):
        raise ValueError("Biais directionnel explicite requis")
    sources = body["sources"]
    if (
        not isinstance(known_sources, tuple)
        or not isinstance(sources, list)
        or not all(_text(s) and s in known_sources for s in sources)
    ):
        raise ValueError("Sources inconnues ou invalides")
    note = Bias(
        body["epic"],
        1 if body["side"] == "LONG" else -1,
        datetime.fromisoformat(body["as_of_utc"]),
        received,
        datetime.fromisoformat(body["expires_at_utc"]),
        body["horizon_minutes"],
        tuple(sources),
        body["fact"],
        body["invalidation"],
        "QUALIFIED",
    )
    if not note._supported():
        raise ValueError("Chronologie, sources ou horizon intraday invalides")
    return note
