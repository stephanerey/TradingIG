"""Stable business identifiers for the initially approved market universe."""

from dataclasses import dataclass
from enum import StrEnum


class CanonicalUnderlyingId(StrEnum):
    """Provider-independent underlyings approved for initial Scanner profiles."""

    US_TECH_100 = "US_TECH_100"
    FRANCE_40 = "FRANCE_40"
    GERMANY_40 = "GERMANY_40"
    SPOT_GOLD = "SPOT_GOLD"
    US_CRUDE = "US_CRUDE"


@dataclass(frozen=True)
class ExactCfdMarket:
    """An individual CFD price series with no attested relationship to a market family."""

    epic: str

    def __post_init__(self) -> None:
        if not self.epic.strip() or self.epic != self.epic.strip():
            raise ValueError("exact CFD requires a contract EPIC")

    @property
    def value(self) -> str:
        # Keep separate namespaces for contract identities and canonical markets.
        return f"IG_CFD:{self.epic}"
