"""Read-only evidence for an exact Barrière contract, without an order payload."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.instruments import MarketDetails
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.products import ProductDirection

_KNOCKOUT_TYPES = frozenset({
    "KNOCKOUTS_COMMODITIES",
    "KNOCKOUTS_CURRENCIES",
    "KNOCKOUTS_INDICES",
    "KNOCKOUTS_SHARES",
})
_KO_FIELDS = ("koLevel", "knockoutLevel", "knockOutLevel")
_MAX_QUOTE_AGE = timedelta(seconds=30)


@dataclass(frozen=True)
class DemoBarrierObservation:
    epic: str
    account_ref: str
    exposure: str | None
    exposure_from_label: bool
    expiry: str | None
    status: str | None
    knockout: Decimal | None
    currency: str | None
    value_per_point: Decimal | None
    offer: Decimal | None
    received_at_utc: datetime
    quoted_at_utc: datetime | None
    undelayed: bool
    quote_source: str = "rest"
    environment: IGEnvironment = IGEnvironment.DEMO

    def estimate(
        self, *, quantity: Decimal, target: Decimal | None, now: datetime,
    ) -> tuple[Decimal, Decimal | None] | None:
        if (
            self.offer is None or self.currency is None or self.value_per_point is None
            or not self.has_fresh_quote(now) or not quantity.is_finite() or quantity <= 0
        ):
            return None
        multiplier = quantity * self.value_per_point
        return (
            self.offer * multiplier,
            (target - self.offer) * multiplier
            if target is not None and target.is_finite() and target > 0 else None,
        )

    def has_fresh_quote(self, now: datetime) -> bool:
        return (
            self.undelayed and self.status == "TRADEABLE" and self.quoted_at_utc is not None
            and timedelta(0) <= now - self.quoted_at_utc <= _MAX_QUOTE_AGE
            and timedelta(0) <= now - self.received_at_utc <= _MAX_QUOTE_AGE
        )

    @property
    def quote_expires_at_utc(self) -> datetime | None:
        if self.quoted_at_utc is None:
            return None
        return min(self.quoted_at_utc, self.received_at_utc) + _MAX_QUOTE_AGE


def build_demo_barrier_observation(
    details: MarketDetails,
    *,
    expected_epic: str,
    direction: ProductDirection,
    received_at: datetime,
    account_ref: str,
    environment: IGEnvironment = IGEnvironment.DEMO,
) -> DemoBarrierObservation | None:
    instrument = details.raw.get("instrument")
    if (
        not isinstance(instrument, dict) or details.epic != expected_epic
        or instrument.get("epic") != expected_epic
        or _clean_text(instrument.get("type")) not in _KNOCKOUT_TYPES
    ):
        return None
    snapshot = details.raw.get("snapshot")
    if not isinstance(snapshot, dict):
        snapshot = {}
    exposure = _clean_text(instrument.get("optionType"))
    explicit_exposure = exposure in {"CALL", "PUT"}
    if not explicit_exposure:
        exposure = {
            ProductDirection.BUY: "CALL", ProductDirection.CALL: "CALL",
            ProductDirection.SELL: "PUT", ProductDirection.PUT: "PUT",
        }.get(direction)
    declared_levels = tuple(_positive(instrument[key]) for key in _KO_FIELDS if key in instrument)
    knockout = (
        declared_levels[0] if declared_levels and len(set(declared_levels)) == 1 else None
    )
    return DemoBarrierObservation(
        epic=expected_epic,
        account_ref=account_ref,
        exposure=exposure,
        exposure_from_label=exposure is not None and not explicit_exposure,
        expiry=_clean_text(instrument.get("expiry")),
        status=_clean_text(snapshot.get("marketStatus")),
        knockout=knockout,
        currency=_contract_currency(instrument),
        value_per_point=ig_contract_point_value(instrument, snapshot),
        # A family-level quote without a fixed KO does not identify a Barrière premium.
        offer=_positive(snapshot.get("offer")) if knockout is not None else None,
        received_at_utc=received_at,
        quoted_at_utc=(
            _timestamp_utc(snapshot.get("updateTimestampUTC"))
            or _absolute_quote_time(snapshot.get("updateTimeUTC"))
        ),
        undelayed=type(snapshot.get("delayTime")) is int and snapshot["delayTime"] == 0,
        environment=environment,
    )


def merge_demo_barrier_quote(
    observation: DemoBarrierObservation | None,
    *,
    quote: Quote,
    quoted_at: datetime | None,
    received_at: datetime,
) -> DemoBarrierObservation | None:
    if observation is None or observation.epic != quote.epic or observation.knockout is None:
        return observation
    # Reuse the selected instrument's PRICE update, never a cached or reference-market offer.
    offer = _positive(quote.offer)
    if offer is None and quote.delayed is None and quote.market_state is None:
        return observation
    return replace(
        observation,
        status=quote.market_state,
        offer=offer,
        quoted_at_utc=quoted_at,
        received_at_utc=received_at,
        undelayed=quote.delayed is False,
        quote_source="stream",
    )


def ig_contract_point_value(instrument: dict, snapshot: dict) -> Decimal | None:
    """Interpret a broker-reported pip value only on one-point contract scales."""
    one_pip = _clean_text(instrument.get("onePipMeans"))
    if (
        instrument.get("unit") != "CONTRACTS"
        or one_pip not in {"1", "1.0", "1.00", "1 Index Point", "1 Point", "1 point"}
        or _positive(snapshot.get("scalingFactor")) != Decimal(1)
    ):
        return None
    return _positive(instrument.get("valueOfOnePip"))


def _contract_currency(instrument: dict) -> str | None:
    currencies = instrument.get("currencies")
    if not isinstance(currencies, list) or not all(isinstance(row, dict) for row in currencies):
        return None
    selected = currencies if len(currencies) == 1 else [
        row for row in currencies if row.get("isDefault") is True
    ]
    if len(selected) != 1:
        return None
    code = _clean_text(selected[0].get("code"))
    if code and len(code) == 3 and code.isascii() and code.isalpha() and code.isupper():
        return code
    return None


def _positive(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() and 0 < result <= Decimal("1e12") else None


def _clean_text(value: object) -> str | None:
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        return None
    text = value.strip()
    return text if text and text.isprintable() else None


def _absolute_quote_time(value: object) -> datetime | None:
    text = _clean_text(value)
    if text is None:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if len(text) < 16:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _timestamp_utc(value: object) -> datetime | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value, tz=UTC)
    except (OSError, OverflowError, ValueError):
        return None
