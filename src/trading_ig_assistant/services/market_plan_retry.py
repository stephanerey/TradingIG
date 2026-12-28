"""Provider limits are independent from automatic reservations and market news."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from random import uniform

from .openai_activity import ProviderFailure

_LABEL = {
    "rate_limit": "Débit temporairement limité",
    "spending_limit": "Plafond de dépenses du fournisseur",
    "usage_limit": "Plafond d’usage du fournisseur",
    "quota": "Quota fournisseur épuisé",
    "unknown_429": "Cause non précisée par le fournisseur",
}


@dataclass(frozen=True)
class ProviderPause:
    failure: ProviderFailure
    phase: str
    attempt: int
    until: datetime
    delay: str
    stop: str = ""

    @classmethod
    def after(cls, failure, now, phase, previous, *, cache_until=None):
        # urllib posts exactly once per phase. Count actual 429s, including manual
        # attempts. A successful response ends the episode, a new quote does not.
        n = previous.attempt + 1 if previous else 1
        stop = ""
        if failure.category != "rate_limit":
            stop = "automatique suspendu · vérifier le fournisseur avant un essai manuel"
        elif n > 2:
            stop = "deux reprises épuisées · vérification manuelle nécessaire"
        until = failure.deadline(now)
        delay = failure.delay_source
        if not until or until <= now:
            delay = "backoff"
            base = min(300, 30 * 2 ** min(n - 1, 4))
            until = now + timedelta(seconds=uniform(base * 0.8, base))
        if not stop and phase == "Synthèse" and (not cache_until or until >= cache_until):
            stop = "recherche Web non réutilisable · reprise annulée"
        return cls(failure, phase, n, until, delay, stop)

    def label(self, now):
        deadline = f" · attendre le {self.until:%d/%m %H:%M:%S UTC}" if now < self.until else ""
        suffix = " · " + self.stop if self.stop else ""
        return f"{self.phase} · HTTP 429 · {_LABEL[self.failure.category]}{deadline}{suffix}"

    def diagnostic(self, now):
        return {
            "category": self.failure.category,
            "http_status": self.failure.status,
            "code": self.failure.code,
            "type": self.failure.error_type,
            "attempt": self.attempt,
            "delay_source": self.delay,
            "delay_ms": round((self.until - now).total_seconds() * 1000),
            "not_before_utc": self.until,
            "stop": self.stop,
        }
