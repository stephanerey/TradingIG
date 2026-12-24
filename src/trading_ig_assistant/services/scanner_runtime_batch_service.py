"""Assemble the manual Scanner batch from exact bindings and session candles."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.ai_context import MarketContextSnapshot
from trading_ig_assistant.domain.analysis import ScoreComponentName
from trading_ig_assistant.domain.macro_context import MacroRibbonState
from trading_ig_assistant.domain.market_data import ChartPriceBasis, opaque_ig_account_ref
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId, ExactCfdMarket
from trading_ig_assistant.domain.products import AssetClass, ProductType, TradableProduct
from trading_ig_assistant.domain.scanner_profiles import ScannerProfileCatalog
from trading_ig_assistant.services.cfd_fx import CfdFxRate
from trading_ig_assistant.services.demo_decision import Frame
from trading_ig_assistant.services.demo_technical import build_frame
from trading_ig_assistant.services.macro_context_service import MacroContextService
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_scanner_service import (
    MarketScannerBatch,
    MarketScannerFailure,
    MarketScannerService,
)
from trading_ig_assistant.services.multi_market_session_candle_service import (
    MultiMarketSessionCandleService,
)
from trading_ig_assistant.services.product_context_projection_service import (
    ProductContextProjection,
)
from trading_ig_assistant.services.scanner_component_service import ScannerWatchEvidence
from trading_ig_assistant.services.scanner_market_input_service import (
    ScannerMarketInputService,
)


@dataclass(frozen=True)
class ScannerNewsReading:
    score: int | None
    bias: str
    confidence: str
    contradictory: bool
    as_of_utc: datetime
    expires_at_utc: datetime | None = None
    calendar_covered: bool | None = None
    evaluated_at_utc: datetime | None = None


@dataclass(frozen=True)
class ScannerInputAudit:
    """Only public readings taken before queueing. No permissions or broker commands."""

    market: str
    reference_epic: str
    followed: bool
    exact_series: bool
    deterministic: ScannerNewsReading | None
    comparison: ScannerNewsReading | None
    assisted_policy: str
    series_epic: str | None = None
    missing_neutral_sources: tuple[str, ...] | None = None
    verified_type: str | None = None
    verified_expiry: str | None = None
    verified_unit: str | None = None
    verified_scaling_factor: Decimal | None = None
    account_issue: str | None = None
    account_detail: str | None = None
    account_field: str | None = None
    native_issue: str | None = None
    native_detail: str | None = None
    native_field: str | None = None
    fx_lookup_currency: str | None = None
    fx_rate: CfdFxRate | None = None
    fee_source: str | None = None
    fee_per_unit_per_side: Decimal | None = None
    point_value: Decimal | None = None
    simultaneous_spread: Decimal | None = None
    cost_issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScannerRuntimeBatchResult:
    """Scanner batch plus the exact context projection used for each prepared product."""

    batch: MarketScannerBatch
    contexts: tuple[tuple[str, ProductContextProjection], ...]
    configured_product_epics: tuple[str, ...]
    input_audit: tuple[tuple[str, ScannerInputAudit], ...] = ()

    demo_frames: tuple[Frame, ...] = ()

    def context_for(
        self, product_epic: str, signal_id: str | None = None,
    ) -> ProductContextProjection:
        try:
            base = dict(self.contexts)[product_epic]
        except KeyError as exc:
            raise KeyError(f"Scanner context is unavailable for {product_epic}") from exc
        if signal_id is not None:
            for item in self.batch.items:
                if item.product.epic == product_epic:
                    return dict(item.signal_contexts).get(signal_id, base)
        return base


class ScannerRuntimeBatchService:
    """Join read-only runtime state without inferring products or scheduling refreshes."""

    def __init__(
        self,
        binding_registry: IGProductMarketBindingRegistry,
        session_candles: MultiMarketSessionCandleService,
        *,
        input_service: ScannerMarketInputService | None = None,
        scanner_service: MarketScannerService | None = None,
    ) -> None:
        self._bindings = binding_registry
        self._session_candles = session_candles
        self._inputs = input_service or ScannerMarketInputService(binding_registry)
        self._scanner = scanner_service or MarketScannerService()

    def snapshot_for_scan(self) -> ScannerRuntimeBatchService:
        return ScannerRuntimeBatchService(
            self._bindings, self._session_candles.snapshot_for_scan(),
            input_service=self._inputs, scanner_service=self._scanner,
        )

    def scan(
        self,
        *,
        products: tuple[TradableProduct, ...],
        environment: IGEnvironment,
        account_id: str | None,
        resolution_seconds: int,
        price_basis: ChartPriceBasis,
        macro_state: MacroRibbonState,
        evaluated_at_utc: datetime,
        profile_catalog: ScannerProfileCatalog,
        exact_epic: str | None = None,
        ai_snapshot: MarketContextSnapshot | None = None,
        product_spreads: Mapping[str, Decimal | None] | None = None,
        fee_per_unit_per_side: Mapping[str, Decimal | None] | None = None,
        fee_source_by_epic: Mapping[str, str] | None = None,
        cost_issues_by_epic: Mapping[str, tuple[str, ...]] | None = None,
        product_point_values: Mapping[str, Decimal | None] | None = None,
        fx_by_epic: Mapping[str, CfdFxRate] | None = None,
        component_weights: Mapping[ScoreComponentName, Decimal] | None = None,
        candidate_threshold: Decimal = Decimal("75"),
        watch_threshold: Decimal = Decimal("60"),
        watch_by_market: Mapping[
            CanonicalUnderlyingId | ExactCfdMarket, ScannerWatchEvidence
        ] | None = None,
        demo_assisted_watch: ScannerWatchEvidence | None = None,
        demo_neutral_watch: Mapping[CanonicalUnderlyingId, ScannerWatchEvidence] | None = None,
    ) -> ScannerRuntimeBatchResult:
        macro_state = MacroContextService().revalidate_state(macro_state, evaluated_at_utc)
        product_by_epic = _index_products(products)
        spreads = product_spreads or {}
        fees = fee_per_unit_per_side or {}
        fee_sources = fee_source_by_epic or {}
        point_values = product_point_values or {}
        rates = fx_by_epic or {}
        watch = watch_by_market or {}
        inputs = []
        contexts: list[tuple[str, ProductContextProjection]] = []
        preparation_failures: list[MarketScannerFailure] = []
        bindings = (
            self._bindings.bindings() if exact_epic is None
            else (self._bindings.resolve(exact_epic),)
        )

        for binding in bindings:
            product = product_by_epic.get(binding.product_epic)
            if product is None:
                preparation_failures.append(
                    MarketScannerFailure(
                        product_epic=binding.product_epic,
                        reason="configured Scanner product is absent from product discovery",
                    )
                )
                continue
            try:
                bound_series = self._session_candles.series_for_product(
                    environment=environment,
                    account_id=account_id,
                    product_epic=product.epic,
                    resolution_seconds=resolution_seconds,
                    price_basis=price_basis,
                )
                prepared = self._inputs.prepare(
                    product=product,
                    candle_series=bound_series.series,
                    macro_state=macro_state,
                    evaluated_at_utc=evaluated_at_utc,
                    profile_catalog=profile_catalog,
                    account_id=account_id,
                    ai_snapshot=ai_snapshot,
                    product_spread=spreads.get(product.epic),
                    fee_per_unit_per_side=fees.get(product.epic),
                )
            except ValueError as exc:
                preparation_failures.append(
                    MarketScannerFailure(product_epic=product.epic, reason=str(exc))
                )
                continue
            watch_evidence = watch.get(binding.canonical_underlying_id)
            if (
                demo_assisted_watch is not None and environment is IGEnvironment.DEMO
                and account_id and product.epic == binding.reference_epic
                and product.currency
                and product.product_type is ProductType.CASH_OR_DFB
                and product.asset_class is AssetClass.INDICES
                and binding.canonical_underlying_id is CanonicalUnderlyingId.FRANCE_40
            ):
                watch_evidence = demo_assisted_watch
            elif (
                demo_neutral_watch and environment is IGEnvironment.DEMO and account_id
                and product.epic == binding.reference_epic and product.currency
                and product.product_type is ProductType.CASH_OR_DFB
                and product.asset_class in (AssetClass.INDICES, AssetClass.COMMODITIES)
                and (neutral := demo_neutral_watch.get(binding.canonical_underlying_id)) is not None
                and neutral.neutral_coverage and neutral.news_score == 0
            ):
                watch_evidence = neutral
            inputs.append(replace(
                prepared.scanner_input, watch_evidence=watch_evidence,
                fee_source=fee_sources.get(product.epic, "manual_fee_per_unit_per_side"),
                cost_issues=(cost_issues_by_epic or {}).get(product.epic, ()),
                product_point_value=point_values.get(product.epic),
                fx_rate=rates.get(product.epic),
            ))
            contexts.append((product.epic, prepared.context))

        batch = self._scanner.scan(
            tuple(inputs),
            evaluated_at_utc=evaluated_at_utc,
            macro_state=macro_state,
            component_weights=component_weights,
            candidate_threshold=candidate_threshold,
            watch_threshold=watch_threshold,
        )
        combined_failures = tuple(
            sorted(
                (*preparation_failures, *batch.failures),
                key=lambda failure: (failure.product_epic, failure.reason),
            )
        )
        return ScannerRuntimeBatchResult(
            batch=MarketScannerBatch(
                items=batch.items,
                ranked_results=batch.ranked_results,
                failures=combined_failures,
                evaluated_at_utc=batch.evaluated_at_utc,
            ),
            demo_frames=tuple(
                replace(frame, account_ref=opaque_ig_account_ref(account_id))
                for item in inputs if environment is IGEnvironment.DEMO and account_id
                and item.product.product_type is ProductType.CASH_OR_DFB
                and (frame := build_frame(
                    item.candle_series, tuple(p.profile for p in item.resolved_strategy_profiles),
                    evaluated_at_utc,
                )) is not None
            ),
            contexts=tuple(sorted(contexts, key=lambda item: item[0])),
            configured_product_epics=tuple(binding.product_epic for binding in bindings),
        )


def _index_products(
    products: tuple[TradableProduct, ...],
) -> dict[str, TradableProduct]:
    indexed: dict[str, TradableProduct] = {}
    for product in products:
        previous = indexed.get(product.epic)
        if previous is not None and previous != product:
            raise ValueError(f"conflicting duplicate product identity: {product.epic}")
        indexed[product.epic] = product
    return indexed
