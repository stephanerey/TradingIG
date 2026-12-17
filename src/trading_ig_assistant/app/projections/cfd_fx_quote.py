"""Verify an IG cash FX instrument before normalizing its two-sided PRICE levels."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.domain.instruments import MarketDetails
from trading_ig_assistant.services.manual_demo_execution import DemoQuote

EUR_USD_EPIC = "CS.D.EURUSD.CEF.IP"
_PAIR_EPIC = re.compile(r"CS\.D\.([A-Z]{3})([A-Z]{3})\.[A-Z0-9]+\.IP")
_PAIR_NAME = re.compile(
    r"([A-Z]{3})\s*/?\s*([A-Z]{3})(?:\s*\((?:mini|micro|standard|[\d., $€£¥]+)\))?",
    re.IGNORECASE | re.ASCII,
)
_PIP = re.compile(
    r"(0\.0*10*)"
    r"(?:\s*([A-Z]{3}|US\$|[$€£¥])(?:\s*(?:per|par|/)\s*([A-Z]{3}))?)?",
    re.IGNORECASE | re.ASCII,
)
_CURRENCY_SYMBOLS = {"US$": "USD", "$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}


def fx_pair(epic: str) -> tuple[str, str] | None:
    """Return a catalogue candidate only. Its identity and units still need fx_scale."""
    match = _PAIR_EPIC.fullmatch(epic) if isinstance(epic, str) else None
    if not match or match[1] == match[2]:
        return None
    return match[1], match[2]


@dataclass(frozen=True)
class FxScale:
    factor: Decimal
    observed_exponent: int
    base: str
    counter: str

    def normalized(self, quote: DemoQuote) -> DemoQuote | None:
        # A feed returning display points instead of the attested REST units
        # would shift the decimal place by two or four orders of magnitude.
        if any(
            not value.is_finite() or value <= 0
            or abs(value.adjusted() - self.observed_exponent) > 1
            for value in (quote.bid, quote.offer)
        ) or quote.offer < quote.bid:
            return None
        return replace(quote, bid=quote.bid / self.factor, offer=quote.offer / self.factor)


def _matches_name(name: object, pair: tuple[str, str]) -> bool:
    match = _PAIR_NAME.fullmatch(name.strip()) if isinstance(name, str) else None
    return match is not None and (match[1].upper(), match[2].upper()) == pair


def _matches_pip(value: object, base: str, counter: str, pip: Decimal) -> bool:
    match = _PIP.fullmatch(str(value).strip().upper())
    if not match or Decimal(match[1]) != pip:
        return False
    unit = _CURRENCY_SYMBOLS.get(match[2], match[2])
    return unit in (None, counter) and match[3] in (None, base)


def fx_scale(details: MarketDetails) -> FxScale | None:
    """Attest the pair and PRICE scale from one exact, undelayed IG market response."""
    pair = fx_pair(details.epic)
    body = details.raw
    if pair is None or not isinstance(body, dict) or body.get("epic") not in (None, details.epic):
        return None
    base, counter = pair
    pip = Decimal("0.01") if counter == "JPY" else Decimal("0.0001")
    instrument, snapshot = body.get("instrument"), body.get("snapshot")
    if (
        not isinstance(instrument, dict) or instrument.get("epic") != details.epic
        or instrument.get("type") != "CURRENCIES" or instrument.get("expiry") not in ("-", "DFB")
        or not _matches_name(details.instrument_name, pair)
        or any(
            not _matches_name(instrument[key], pair)
            for key in ("name", "instrumentName") if key in instrument
        )
        or not _matches_pip(instrument.get("onePipMeans"), base, counter, pip)
        or not isinstance(snapshot, dict) or snapshot.get("marketStatus") != "TRADEABLE"
        or type(snapshot.get("delayTime")) is not int or snapshot["delayTime"] != 0
    ):
        return None
    try:
        factor = Decimal(str(snapshot["scalingFactor"]))
        bid = Decimal(str(snapshot["bid"]))
        ask = Decimal(str(snapshot["offer"]))
    except (InvalidOperation, KeyError):
        return None
    # IG can quote the pair in currency units or in pip points. Reject a snapshot
    # with levels on the other scale, even when both sides agree with each other.
    unit_exponent = 2 if counter == "JPY" else -2 if base == "JPY" else 0
    if (
        not all(value.is_finite() for value in (factor, bid, ask))
        or factor not in (1, 1 / pip) or not 0 < bid <= ask
        or any(
            abs(value.adjusted() - factor.adjusted() - unit_exponent) > 1 for value in (bid, ask)
        )
    ):
        return None
    return FxScale(factor, bid.adjusted(), base, counter)


@dataclass(frozen=True)
class EurUsdScale(FxScale):
    base: str = "EUR"
    counter: str = "USD"


def eur_usd_scale(details: MarketDetails) -> EurUsdScale | None:
    """Keep the original single-EPIC API exact for callers that request EUR/USD."""
    scale = fx_scale(details) if details.epic == EUR_USD_EPIC else None
    return EurUsdScale(scale.factor, scale.observed_exponent) if scale is not None else None
