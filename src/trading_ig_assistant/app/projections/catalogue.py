"""Immutable product-catalogue projection for GUI V2."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal

from trading_ig_assistant.adapters.ig_manual_demo import (
    CfdQualification,
    VerifiedCfdContract,
    inspect_cfd_details,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.barrier_demo import (
    DemoBarrierObservation,
    ig_contract_point_value,
    merge_demo_barrier_quote,
)
from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.market_navigation import SPOT_GOLD_REFERENCE_EPIC
from trading_ig_assistant.domain.products import ProductType, TradableProduct


@dataclass(frozen=True)
class MarketStatusEvidence:
    status: str
    source: str
    received_at_utc: datetime


@dataclass(frozen=True)
class ProductRowVM:
    epic: str
    name: str
    product_type: str
    direction: str
    asset_class: str
    status: str | None
    currency: str | None
    bid: Decimal | None
    offer: Decimal | None
    net_change: Decimal | None
    percent_change: Decimal | None
    provenance: DataProvenance
    min_size: Decimal | None = None
    max_size: Decimal | None = None
    lot_size: Decimal | None = None
    ko_level: Decimal | None = None
    strike: Decimal | None = None
    metadata_source: str | None = None
    demo_barrier: DemoBarrierObservation | None = None
    status_provenance: MarketStatusEvidence | None = None
    expiry: str | None = None
    point_value: Decimal | None = None
    exact_identity: bool = False
    cfd_terms: VerifiedCfdContract | None = None
    cfd_issue: str | None = None
    fx_lookup_currency: str | None = None
    instrument_type: str | None = None
    cfd_account: CfdQualification | None = None
    cfd_native: CfdQualification | None = None
    cfd_min_distance: Decimal | None = None
    cfd_margin_percent: Decimal | None = None
    cfd_verified_at_utc: datetime | None = None

    @property
    def cfd_field(self) -> str | None:
        if self.cfd_terms is not None:
            return None
        failed = self.cfd_native or self.cfd_account
        return failed.field if failed else None


@dataclass(frozen=True)
class CatalogueVM:
    generation_id: int
    query: str | None
    rows: tuple[ProductRowVM, ...]
    availability: Availability
    generated_at_utc: datetime
    error_count: int = 0
    kind: str = "search"

    def __post_init__(self) -> None:
        if self.generation_id < 0:
            raise ValueError("catalogue generation must be non-negative")
        if self.generated_at_utc.tzinfo is None or (
            self.generated_at_utc.utcoffset() != UTC.utcoffset(self.generated_at_utc)
        ):
            raise ValueError("catalogue timestamp must use UTC")


def build_catalogue_projection(
    *,
    generation_id: int,
    query: str,
    products: tuple[TradableProduct, ...],
    generated_at_utc: datetime,
    error_count: int = 0,
    kind: str = "search",
    source: str = "ig-rest-search-markets",
) -> CatalogueVM:
    scope = f"ig-search:{query}"
    return CatalogueVM(
        generation_id=generation_id,
        query=query,
        rows=tuple(
            ProductRowVM(
                epic=product.epic,
                name=product.name or product.epic,
                product_type=product.product_type.value,
                direction=product.direction.value,
                asset_class=product.asset_class.value,
                status=product.status,
                currency=product.currency,
                bid=_decimal(product.bid),
                offer=_decimal(product.offer),
                net_change=_decimal(product.net_change),
                percent_change=_decimal(product.percent_change),
                provenance=DataProvenance(
                    source=source,
                    observed_at_utc=None,
                    received_at_utc=generated_at_utc,
                    scope=scope,
                    availability=Availability.READY,
                    reason_codes=(
                        "CACHED_INVENTORY" if source == "local-discovery-cache" else "SUMMARY_ONLY",
                    ),
                ),
                min_size=_decimal(product.min_size),
                max_size=_decimal(product.max_size),
                lot_size=_decimal(product.lot_size),
                ko_level=_decimal(product.ko_level),
                strike=_decimal(product.strike),
                expiry=product.expiry,
                metadata_source=source,
                status_provenance=(
                    MarketStatusEvidence(product.status, source, generated_at_utc)
                    if product.status and source == "ig-rest-search-markets" else None
                ),
            )
            for product in products
        ),
        availability=Availability.READY,
        generated_at_utc=generated_at_utc,
        error_count=error_count,
        kind=kind,
    )


def empty_catalogue_projection(generation_id: int, now: datetime) -> CatalogueVM:
    return CatalogueVM(
        generation_id=generation_id,
        query=None,
        rows=(),
        availability=Availability.UNAVAILABLE,
        generated_at_utc=now,
        kind="empty",
    )


def merge_catalogue_snapshots(
    current: CatalogueVM,
    additions: CatalogueVM,
) -> CatalogueVM:
    """Append newly discovered products without replacing live rows already observed."""

    rows = list(current.rows)
    known_epics = {row.epic for row in rows}
    rows.extend(row for row in additions.rows if row.epic not in known_epics)
    return replace(
        current,
        rows=tuple(rows),
        availability=Availability.READY,
        error_count=current.error_count + additions.error_count,
        kind="inventory" if current.rows else additions.kind,
    )


def _lookup_currency(instrument: dict, account_currency: str | None) -> str | None:
    # Pair discovery only. This must never stand in for the execution terms.
    currencies = instrument.get("currencies")
    if not isinstance(currencies, list) or not all(isinstance(c, dict) for c in currencies):
        return None
    defaults = [c for c in currencies if c.get("isDefault") is True]
    if len(currencies) == 1 and "isDefault" not in currencies[0]:
        defaults = currencies
    candidates = defaults if len(defaults) == 1 else currencies
    codes = [item.get("code") for item in candidates]
    if not all(
        isinstance(code, str) and len(code) == 3 and code.isascii() and code.isalpha()
        and code.isupper() for code in codes
    ):
        return None
    # One explicit foreign code is enough to observe that pair even if the
    # broker's default flags are unusable. It cannot certify the contract.
    foreign = set(codes) - {account_currency}
    return next(iter(foreign)) if len(foreign) == 1 else None


def _explicit_margin_percent(instrument: dict) -> Decimal | None:
    """Only unambiguous percentage schedules. Never treat a cash amount as a rate."""
    if instrument.get("marginFactorUnit") != "PERCENTAGE":
        return None
    bands = instrument.get("marginDepositBands") or []
    if not isinstance(bands, list) or not all(isinstance(b, dict) for b in bands):
        return None
    try:
        values = [Decimal(str(instrument.get("marginFactor")))]
        for band in bands:
            if band.get("unit", "PERCENTAGE") != "PERCENTAGE":
                return None
            values.append(Decimal(str(band.get("margin"))))
        if all(v.is_finite() and 0 < v <= 100 for v in values):
            return max(values)
    except ArithmeticError:
        pass
    return None


def merge_catalogue_product_details(
    snapshot: CatalogueVM,
    *,
    product: TradableProduct,
    demo_barrier: DemoBarrierObservation | None = None,
    exact_product_identity: bool = False,
    account_currency: str | None = None,
    environment: IGEnvironment | None = None,
    market_status: str | None = None,
    status_received_at_utc: datetime | None = None,
) -> CatalogueVM | None:
    """Merge one explicit REST details lookup without replacing live quote evidence."""

    classified_exactly = exact_product_identity and product.product_type is not ProductType.UNKNOWN
    details = product.raw.get("details")
    cfd_terms = None
    cfd_issue = None
    account = native = None
    if (
        classified_exactly and product.product_type is ProductType.CASH_OR_DFB
        and isinstance(details, dict)
    ):
        if account_currency:
            account = inspect_cfd_details(
                details, expected_epic=product.epic, currency=account_currency,
                environment=environment,
            )
        native = inspect_cfd_details(details, expected_epic=product.epic, environment=environment)
        selected = account if account and account.terms else native
        cfd_terms, cfd_issue = selected.terms, selected.issue
    instrument = details.get("instrument") if isinstance(details, dict) else None
    quote_details = details.get("snapshot") if isinstance(details, dict) else None
    distance = margin = None
    if cfd_terms and cfd_terms.expiry == product.expiry and isinstance(instrument, dict):
        # The exact-contract validator has already checked units and positivity.
        rule = details["dealingRules"]["minNormalStopOrLimitDistance"]
        if rule["unit"] == "POINTS":
            distance = Decimal(str(rule["value"]))
        margin = _explicit_margin_percent(instrument)
    point_value = ig_contract_point_value(instrument, quote_details) if (
        classified_exactly and isinstance(instrument, dict) and isinstance(quote_details, dict)
    ) else None
    if classified_exactly and product.product_type is not ProductType.BARRIER:
        demo_barrier = None
    rows: list[ProductRowVM] = []
    matched = False
    for row in snapshot.rows:
        if row.epic != product.epic:
            rows.append(row)
            continue
        matched = True
        status_evidence = row.status_provenance
        if market_status and status_received_at_utc is not None and (
            status_evidence is None or status_received_at_utc >= status_evidence.received_at_utc
        ):
            status_evidence = MarketStatusEvidence(
                market_status, "ig-rest-market-details", status_received_at_utc,
            )
        product_type = row.product_type
        if demo_barrier is not None:
            product_type = ProductType.BARRIER.value
        elif classified_exactly or product_type == ProductType.UNKNOWN:
            product_type = product.product_type.value
        rows.append(
            replace(
                row,
                name=product.name or row.name,
                product_type=product_type,
                direction=(
                    product.direction.value if classified_exactly or row.direction == "unknown"
                    else row.direction
                ),
                asset_class=(
                    product.asset_class.value
                    if row.asset_class == "other" or (
                        classified_exactly and product.epic == SPOT_GOLD_REFERENCE_EPIC
                    ) else row.asset_class
                ),
                status=(
                    market_status if status_evidence is not row.status_provenance
                    else row.status or product.status
                ),
                currency=cfd_terms.currency if cfd_terms else product.currency or row.currency,
                min_size=cfd_terms.minimum_size if cfd_terms else _decimal(product.min_size),
                max_size=cfd_terms.max_size if cfd_terms else _decimal(product.max_size),
                lot_size=cfd_terms.lot_size if cfd_terms else _decimal(product.lot_size),
                ko_level=_decimal(product.ko_level),
                strike=_decimal(product.strike),
                expiry=product.expiry or row.expiry,
                point_value=cfd_terms.point_value if cfd_terms else point_value,
                exact_identity=classified_exactly,
                cfd_terms=cfd_terms, cfd_issue=cfd_issue,
                cfd_account=account, cfd_native=native,
                cfd_min_distance=distance, cfd_margin_percent=margin,
                cfd_verified_at_utc=status_received_at_utc if cfd_terms else None,
                fx_lookup_currency=(
                    _lookup_currency(instrument, account_currency)
                    if cfd_issue in ("CFD_PRICE_UNIT_UNVERIFIED", "CFD_CURRENCY_UNVERIFIED",
                                     "CFD_DETAILS_INVALID") and isinstance(instrument, dict)
                    and instrument.get("epic") == product.epic
                    and details.get("epic") in (None, product.epic) else None
                ),
                instrument_type=product.instrument_type if classified_exactly else None,
                metadata_source="ig-rest-market-details",
                demo_barrier=demo_barrier,
                status_provenance=status_evidence,
            )
        )
    return replace(snapshot, rows=tuple(rows)) if matched else None


def mark_stream_rows_stale(
    snapshot: CatalogueVM,
    *,
    epics: frozenset[str],
    received_at_utc: datetime,
    reason_code: str,
) -> CatalogueVM | None:
    rows: list[ProductRowVM] = []
    changed = False
    for row in snapshot.rows:
        if row.epic not in epics or row.provenance.source != "ig-lightstreamer":
            rows.append(row)
            continue
        changed = True
        barrier = row.demo_barrier
        rows.append(
            replace(
                row,
                demo_barrier=(
                    replace(barrier, undelayed=False)
                    if barrier is not None and barrier.quote_source == "stream" else barrier
                ),
                provenance=replace(
                    row.provenance,
                    received_at_utc=received_at_utc,
                    availability=Availability.STALE,
                    reason_codes=tuple(dict.fromkeys((*row.provenance.reason_codes, reason_code))),
                ),
                status_provenance=(
                    None if (
                        row.status_provenance and row.status_provenance.source == "ig-lightstreamer"
                    )
                    else row.status_provenance
                ),
            )
        )
    return replace(snapshot, rows=tuple(rows)) if changed else None


def _stream_market_status(quote: Quote) -> str | None:
    # PRICE uses padded dealing flags, MARKET and the REST instrument use marketStatus.
    # A restrictive status takes precedence if both feeds are represented in one update.
    status = None
    for raw in (quote.market_state, quote.raw.get("DLG_FLAG")):
        if not isinstance(raw, str) or not (value := raw.strip().upper()):
            continue
        if value not in ("DEAL", "TRADEABLE"):
            return "SUSPENDED" if value == "SUSPEND" else value
        status = "TRADEABLE"
    return status


def merge_live_quote(
    snapshot: CatalogueVM,
    *,
    quote: Quote,
    received_at_utc: datetime,
) -> CatalogueVM | None:
    """Merge one observed Lightstreamer quote into its catalogue row.

    The function never invents a row: an explicit REST catalogue search must have
    exposed the EPIC before it can receive a live update in GUI V2.
    """

    observed_at = _quote_observed_at_utc(quote.timestamp_ms)
    reason_codes = ("LIVE_QUOTE",)
    availability = Availability.STALE if quote.delayed is True else Availability.READY
    if quote.delayed is True:
        reason_codes += ("BROKER_DELAYED",)
    market_state = _stream_market_status(quote) if quote.delayed is not True else None
    rows: list[ProductRowVM] = []
    matched = False
    for row in snapshot.rows:
        if row.epic != quote.epic:
            rows.append(row)
            continue
        matched = True
        rows.append(
            replace(
                row,
                bid=_decimal(quote.bid) if quote.bid is not None else row.bid,
                offer=_decimal(quote.offer) if quote.offer is not None else row.offer,
                net_change=(
                    _decimal(quote.net_change)
                    if quote.net_change is not None
                    else row.net_change
                ),
                percent_change=(
                    _decimal(quote.percent_change)
                    if quote.percent_change is not None
                    else row.percent_change
                ),
                status=market_state or row.status,
                status_provenance=(
                    MarketStatusEvidence(market_state, "ig-lightstreamer", received_at_utc)
                    if market_state else row.status_provenance
                ),
                demo_barrier=merge_demo_barrier_quote(
                    row.demo_barrier,
                    quote=(
                        replace(quote, market_state=market_state)
                        if row.demo_barrier is not None else quote
                    ),
                    quoted_at=observed_at,
                    received_at=received_at_utc,
                ),
                provenance=DataProvenance(
                    source="ig-lightstreamer",
                    observed_at_utc=observed_at,
                    received_at_utc=received_at_utc,
                    scope=f"ig-stream:{quote.epic}",
                    availability=availability,
                    reason_codes=reason_codes,
                ),
            )
        )
    if not matched:
        return None
    return replace(
        snapshot,
        rows=tuple(rows),
        availability=availability,
    )


def _decimal(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _quote_observed_at_utc(timestamp_ms: int | None) -> datetime | None:
    if timestamp_ms is None or timestamp_ms < 100_000_000_000:
        return None
    try:
        return datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
    except (OSError, OverflowError, ValueError):
        return None
