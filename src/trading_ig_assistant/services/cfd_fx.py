"""Account estimates for CFD trades whose settlement currency differs.

Rates are in units of contract currency per unit of account currency. The price
feed is responsible for authenticating both sides, the pair, scale and session.
The IG France standard fee is an estimate, never an assertion of the actual
conversion time or of a customer-specific tariff.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from trading_ig_assistant.services.manual_demo_execution import DemoQuote


IG_FR_CONVERSION_SOURCE = "https://www.ig.com/fr/frais-et-commissions"
IG_FR_STANDARD_CONVERSION_RATE = Decimal("0.008")


def _currency_code(code: str) -> bool:
    return (
        isinstance(code, str) and len(code) == 3 and code.isascii()
        and code.isalpha() and code.isupper()
    )


@dataclass(frozen=True)
class CfdFxRate:
    account_currency: str
    contract_currency: str
    bid: Decimal
    offer: Decimal
    fee_rate: Decimal

    def __post_init__(self) -> None:
        if not _currency_code(self.account_currency) or not _currency_code(self.contract_currency):
            raise ValueError("Invalid FX denomination")
        if not all(
            isinstance(value, Decimal) and value.is_finite() and value > 0
            for value in (self.bid, self.offer)
        ) or self.bid > self.offer:
            raise ValueError("Invalid FX price")
        if self.account_currency == self.contract_currency:
            if self.bid != 1 or self.offer != 1 or self.fee_rate != 0:
                raise ValueError("Unexpected FX conversion")
        elif self.fee_rate != IG_FR_STANDARD_CONVERSION_RATE:
            raise ValueError("Unverified conversion terms")

    def loss(self, amount: Decimal) -> Decimal:
        """Reserve the adverse side of conversion and the standard FX fee."""
        return (amount / self.bid) * (1 + self.fee_rate)

    def gain(self, amount: Decimal) -> Decimal:
        return (amount / self.offer) * (1 - self.fee_rate)

    def notional(self, amount: Decimal) -> Decimal:
        return amount / self.bid

    def minimum_notional(self, amount: Decimal) -> Decimal:
        return amount / self.offer


def cfd_fx_rate(
    account_currency: str, contract_currency: str, quote: DemoQuote | None, now: datetime,
) -> CfdFxRate | None:
    if not _currency_code(account_currency) or not _currency_code(contract_currency):
        return None
    if account_currency == contract_currency:
        return CfdFxRate(account_currency, contract_currency, Decimal(1), Decimal(1), Decimal(0))
    if quote is None or quote.spread_at(now) is None:
        return None
    return CfdFxRate(
        account_currency, contract_currency, quote.bid, quote.offer, IG_FR_STANDARD_CONVERSION_RATE,
    )
