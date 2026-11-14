"""Read-only eligibility projection for an exact-product Paper ticket."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.app.projections.catalogue import ProductRowVM
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.domain.market_data import (
    QUOTE_FRESHNESS_SECONDS,
    PriceEvidence,
    QuoteIdentity,
)
from trading_ig_assistant.domain.market_navigation import IGProductMarketBinding


@dataclass(frozen=True)
class PaperTicketPreparationVM:
    product_epic: str
    product_name: str
    product_type: str
    product_direction: str
    asset_class: str
    min_size: Decimal | None
    max_size: Decimal | None
    lot_size: Decimal | None
    ko_level: Decimal | None
    strike: Decimal | None
    metadata_source: str | None
    canonical_underlying_id: str | None
    reference_epic: str | None
    binding_provenance: tuple[str, ...]
    currency: str | None
    bid: Decimal | None
    offer: Decimal | None
    market_status: str | None
    quote_source: str
    quote_received_at_utc: datetime
    price_evidence: PriceEvidence | None
    availability: Availability
    reason_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.product_epic.strip() or not self.product_name.strip():
            raise ValueError("Paper ticket preparation requires exact product identity")
        _require_utc(self.quote_received_at_utc)
        if self.availability is Availability.READY:
            if (
                self.canonical_underlying_id is None
                or self.reference_epic is None
                or self.currency is None
                or self.bid is None
                or self.offer is None
                or self.price_evidence is None
            ):
                raise ValueError("ready Paper ticket preparation requires binding and quote")


def build_paper_ticket_preparation(
    *,
    product: ProductRowVM,
    binding: IGProductMarketBinding | None,
    evaluated_at_utc: datetime,
    environment: str,
    account_ref: str,
) -> PaperTicketPreparationVM:
    _require_utc(evaluated_at_utc)
    reasons: list[str] = []
    environment = environment.strip().upper()
    account_ref = account_ref.strip()
    if environment not in {"DEMO", "LIVE"}:
        reasons.append("IG_ENVIRONMENT_REQUIRED")
    if not account_ref or account_ref.endswith(":unknown"):
        reasons.append("IG_ACCOUNT_REQUIRED")
    if binding is None:
        reasons.append("EXACT_PRODUCT_BINDING_REQUIRED")
    if product.product_type == "unknown":
        reasons.append("PRODUCT_TYPE_UNKNOWN")
    if not product.currency:
        reasons.append("PRODUCT_CURRENCY_UNAVAILABLE")
    if product.bid is None or product.offer is None:
        reasons.append("BID_OFFER_UNAVAILABLE")
    elif product.bid <= 0 or product.offer <= 0 or product.offer < product.bid:
        reasons.append("BID_OFFER_INVALID")
    if (product.status or "").upper() != "TRADEABLE":
        reasons.append("MARKET_NOT_CONFIRMED_TRADEABLE")
    received_at_utc = product.provenance.received_at_utc
    age_seconds = (
        (evaluated_at_utc - received_at_utc).total_seconds()
        if received_at_utc is not None
        else float("inf")
    )
    if product.provenance.source != "ig-lightstreamer":
        reasons.append("LIVE_QUOTE_REQUIRED")
    elif not 0 <= age_seconds <= QUOTE_FRESHNESS_SECONDS:
        reasons.append("LIVE_QUOTE_STALE")
    if "BROKER_DELAYED" in product.provenance.reason_codes:
        reasons.append("BROKER_DELAYED")

    evidence: PriceEvidence | None = None
    if (
        not reasons
        and product.bid is not None
        and product.offer is not None
        and received_at_utc is not None
        and product.currency is not None
    ):
        price_scale = max(_decimal_scale(product.bid), _decimal_scale(product.offer))
        identity = QuoteIdentity(
            product_epic=product.epic,
            source_epic=product.epic,
            environment=environment,
            account_ref=account_ref,
            product_type=product.product_type,
            currency=product.currency.upper(),
            price_scale=price_scale,
            rights=("price:bid", "price:ask", "use:simulation-only"),
        )
        evidence = PriceEvidence(
            identity=identity,
            bid=product.bid,
            ask=product.offer,
            mid=(product.bid + product.offer) / Decimal("2"),
            market_timestamp_utc=product.provenance.observed_at_utc,
            received_at_utc=received_at_utc,
            source=product.provenance.source,
            fresh_until_utc=received_at_utc + timedelta(seconds=QUOTE_FRESHNESS_SECONDS),
            market_state=product.status or "UNKNOWN",
            delayed=False,
            provenance=(
                product.provenance.scope,
                *product.provenance.reason_codes,
                *(binding.provenance if binding is not None else ()),
            ),
        )

    if not reasons:
        availability = Availability.READY
    elif binding is None or product.product_type == "unknown":
        availability = Availability.NOT_APPLICABLE
    elif "LIVE_QUOTE_STALE" in reasons or "BROKER_DELAYED" in reasons:
        availability = Availability.STALE
    else:
        availability = Availability.UNAVAILABLE
    return PaperTicketPreparationVM(
        product_epic=product.epic,
        product_name=product.name,
        product_type=product.product_type,
        product_direction=product.direction,
        asset_class=product.asset_class,
        min_size=product.min_size,
        max_size=product.max_size,
        lot_size=product.lot_size,
        ko_level=product.ko_level,
        strike=product.strike,
        metadata_source=product.metadata_source,
        canonical_underlying_id=(
            binding.canonical_underlying_id.value if binding is not None else None
        ),
        reference_epic=binding.reference_epic if binding is not None else None,
        binding_provenance=binding.provenance if binding is not None else (),
        currency=product.currency,
        bid=product.bid,
        offer=product.offer,
        market_status=product.status,
        quote_source=product.provenance.source,
        quote_received_at_utc=received_at_utc or evaluated_at_utc,
        price_evidence=evidence,
        availability=availability,
        reason_codes=tuple(reasons),
    )


def _require_utc(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
        raise ValueError("Paper ticket preparation timestamp must use UTC")


def _decimal_scale(value: Decimal) -> int:
    return max(0, -value.as_tuple().exponent)
