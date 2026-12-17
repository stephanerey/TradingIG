"""Stable identities for display. A reference never selects a tradable contract."""
from __future__ import annotations

from dataclasses import dataclass

from trading_ig_assistant.app.projections.catalogue import ProductRowVM
from trading_ig_assistant.domain.market_navigation import (
    IGProductMarketBinding,
    resolve_ig_display_reference,
)


@dataclass(frozen=True)
class MarketSession:
    generation: int = -1
    environment: str = ""
    account_ref: str = ""
    connected: bool = False


@dataclass(frozen=True)
class MarketSelection:
    session: MarketSession
    market: str
    reference: str
    epic: str = ""
    expiry: str = ""

    @property
    def key(self) -> str:
        return self.epic or f"@{self.market}"

    def matches(self, product: ProductRowVM | None) -> bool:
        return bool(
            product and self.epic and product.epic == self.epic
            and (product.expiry or "") == self.expiry
        )

    @classmethod
    def contract(
        cls, session: MarketSession, epic: str, product: ProductRowVM | None,
        bindings: tuple[IGProductMarketBinding, ...],
    ) -> MarketSelection:
        reference = resolve_ig_display_reference(epic, bindings)
        return cls(
            session, reference.market.value if reference else "",
            reference.reference_epic if reference else "", epic,
            product.expiry or "" if product and product.epic == epic else "",
        )

