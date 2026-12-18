"""Verify an IG cash FX instrument before normalizing its two-sided PRICE levels."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.app.config import IGEnvironment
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
    demo_decimal_eur_usd: bool = field(default=False, kw_only=True)

    def normalized(self, quote: DemoQuote) -> DemoQuote | None:
        # A feed returning display points instead of the attested REST units
        # would shift the decimal place by two or four orders of magnitude.
        if any(
            not value.is_finite() or value <= 0
            or abs(value.adjusted() - self.observed_exponent) > 1
            or self.demo_decimal_eur_usd and not _decimal_eur_usd_price(value)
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


def _decimal_eur_usd_price(value: Decimal) -> bool:
    return value.adjusted() in (-1, 0) and value == value.quantize(Decimal("0.00001"))


def _demo_decimal_eur_usd(instrument: dict, snapshot: dict) -> bool:
    # IG DEMO can report the pip multiplier together with unscaled EUR/USD levels.
    # Require explicit USD/EUR units and independent evidence of the pip value.
    currencies = instrument.get("currencies")
    if (
        type(snapshot.get("decimalPlacesFactor")) is not int
        or snapshot["decimalPlacesFactor"] != 5
        or instrument.get("unit") != "CONTRACTS"
        or not isinstance(currencies, list) or len(currencies) != 1
        or not isinstance(currencies[0], dict) or currencies[0].get("code") != "USD"
        or not re.fullmatch(
            r"0\.00010*\s*USD\s*(?:per|par|/)\s*EUR",
            str(instrument.get("onePipMeans")).strip(), re.I | re.ASCII,
        )
    ):
        return False
    try:
        size = Decimal(str(instrument["contractSize"]))
        pip_value = Decimal(str(instrument["valueOfOnePip"]))
    except (InvalidOperation, KeyError):
        return False
    return size.is_finite() and pip_value.is_finite() and size == 100000 and pip_value == 10


def fx_scale(
    details: MarketDetails, *, environment: IGEnvironment | None = None,
) -> FxScale | None:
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
    if (
        not all(value.is_finite() for value in (factor, bid, ask))
        or factor not in (1, 1 / pip) or not 0 < bid <= ask
    ):
        return None
    if (
        environment is IGEnvironment.DEMO and details.epic == EUR_USD_EPIC and factor == 1 / pip
        and all(_decimal_eur_usd_price(value) for value in (bid, ask))
        and _demo_decimal_eur_usd(instrument, snapshot)
    ):
        # PRICE must independently confirm the decimal quote convention.
        return FxScale(Decimal(1), bid.adjusted(), base, counter, demo_decimal_eur_usd=True)
    unit_exponent = 2 if counter == "JPY" else -2 if base == "JPY" else 0
    if any(abs(v.adjusted() - factor.adjusted() - unit_exponent) > 1 for v in (bid, ask)):
        return None
    return FxScale(factor, bid.adjusted(), base, counter)


@dataclass(frozen=True)
class EurUsdScale(FxScale):
    base: str = "EUR"
    counter: str = "USD"


def eur_usd_scale(
    details: MarketDetails, *, environment: IGEnvironment | None = None,
) -> EurUsdScale | None:
    """Keep the original single-EPIC API exact for callers that request EUR/USD."""
    scale = fx_scale(details, environment=environment) if details.epic == EUR_USD_EPIC else None
    if scale is None:
        return None
    return EurUsdScale(
        scale.factor, scale.observed_exponent, demo_decimal_eur_usd=scale.demo_decimal_eur_usd,
    )
