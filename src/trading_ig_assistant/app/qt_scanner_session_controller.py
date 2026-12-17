"""Collect bounded canonical reference candles for GUI V2 scanner analysis."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from PyQt5 import QtCore

from trading_ig_assistant.adapters.ig_manual_demo import PILOT_CURRENCY, PILOT_EPIC
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    DEMO_ASSISTED_NEWS_PROVENANCE,
    demo_news_scope,
    select_demo_pilot_news,
)
from trading_ig_assistant.app.projections.scanner_context import scanner_watch_evidence
from trading_ig_assistant.app.qt_market_watch_controller import AutomaticMarketNewsResult
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.analysis import ScoreComponentName
from trading_ig_assistant.domain.macro_context import (
    DirectionalBias,
    EventRisk,
    MacroRibbonState,
    MarketRegime,
)
from trading_ig_assistant.domain.market_data import (
    ChartCandleSeries,
    ChartCandleUpdate,
    ChartPriceBasis,
)
from trading_ig_assistant.domain.market_navigation import (
    INITIAL_IG_REFERENCE_EPICS,
    IGProductMarketBinding,
)
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import (
    AssetClass,
    ProductDirection,
    ProductType,
    TradableProduct,
)
from trading_ig_assistant.persistence.repositories import (
    MarketCandleRepository,
    MarketDataEventRepository,
)
from trading_ig_assistant.services.candle_history_service import CandleHistoryService
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
    MarketNavigationCatalogError,
)
from trading_ig_assistant.services.multi_market_session_candle_service import (
    MultiMarketSessionCandleService,
)
from trading_ig_assistant.services.scanner_preview_service import (
    chart_series_to_closed_indicator_input,
    required_closed_candles,
)
from trading_ig_assistant.services.scanner_profile_resolver import (
    resolve_scanner_profiles_from_catalog,
)
from trading_ig_assistant.services.scanner_runtime_batch_service import ScannerRuntimeBatchService
from trading_ig_assistant.services.technical_research_journal import (
    TechnicalResearchJournalError,
    TechnicalResearchRecorder,
)

# Observed IG watchlist contracts. Their own PRICE series supplies levels.
_WATCHED_CFD_MARKETS = {
    "IX.D.NASDAQ.IEN.IP": CanonicalUnderlyingId.US_TECH_100,
    "CC.D.CL.UME.IP": CanonicalUnderlyingId.US_CRUDE,
    "EN.D.CL.FWE3.IP": CanonicalUnderlyingId.US_CRUDE,
}


class ScannerSessionController(QtCore.QObject):
    """Ingest chart ticks only; never loads history and never creates an order."""

    error = QtCore.pyqtSignal(str)

    def __init__(
        self,
        runtime: TradingRuntime,
        binding_registry: IGProductMarketBindingRegistry,
        config: AppConfig,
        *,
        reference_epics: tuple[str, ...],
        now_provider: Callable[[], datetime] | None = None,
        research_recorder: TechnicalResearchRecorder | None = None,
        market_candle_repository: MarketCandleRepository | None = None,
        market_data_event_repository: MarketDataEventRepository | None = None,
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._configured_bindings = binding_registry
        self._bindings = _reference_analysis_registry(
            binding_registry,
            reference_epics=reference_epics,
        )
        self._config = config
        self._reference_epics = frozenset(reference_epics)
        self._now_provider = now_provider or (lambda: datetime.now(UTC))
        self._research_recorder = research_recorder
        self._market_candle_repository = market_candle_repository
        self._market_data_event_repository = market_data_event_repository
        self._candles = MultiMarketSessionCandleService(
            self._bindings,
            candle_history_service=self._new_candle_history_service(),
            reference_epics=reference_epics,
        )
        self._scanner = ScannerRuntimeBatchService(self._bindings, self._candles)
        self._product_fallback_bindings = _exact_product_analysis_registry(binding_registry)
        self._product_fallback_candles = MultiMarketSessionCandleService(
            self._product_fallback_bindings,
            candle_history_service=self._new_candle_history_service(),
            reference_epics=tuple(
                binding.product_epic
                for binding in self._product_fallback_bindings.bindings()
            ),
        )
        self._product_fallback_scanner = ScannerRuntimeBatchService(
            self._product_fallback_bindings,
            self._product_fallback_candles,
        )
        self._unavailable_reference_epics: set[str] = set()
        self._candle_progress: dict[
            tuple[IGEnvironment, str | None, str, bool], tuple[datetime | None, int]
        ] = {}
        self._market_watch_snapshot: MarketWatchSnapshot | None = None
        self._automatic_news: AutomaticMarketNewsResult | None = None

    @QtCore.pyqtSlot(object)
    def set_market_watch_snapshot(self, snapshot: object) -> None:
        self._market_watch_snapshot = (
            snapshot if isinstance(snapshot, MarketWatchSnapshot) else None
        )

    def set_automatic_news(self, result: AutomaticMarketNewsResult | None) -> None:
        self._automatic_news = result

    @QtCore.pyqtSlot()
    def reset_context(self) -> None:
        """Forget account-specific entitlement decisions and session candles."""

        self._candles = MultiMarketSessionCandleService(
            self._bindings,
            candle_history_service=self._new_candle_history_service(),
            reference_epics=tuple(self._reference_epics),
        )
        self._scanner = ScannerRuntimeBatchService(self._bindings, self._candles)
        self._product_fallback_candles = MultiMarketSessionCandleService(
            self._product_fallback_bindings,
            candle_history_service=self._new_candle_history_service(),
            reference_epics=tuple(
                binding.product_epic
                for binding in self._product_fallback_bindings.bindings()
            ),
        )
        self._product_fallback_scanner = ScannerRuntimeBatchService(
            self._product_fallback_bindings,
            self._product_fallback_candles,
        )
        self._unavailable_reference_epics.clear()
        self._candle_progress.clear()
        self._automatic_news = None

    def _new_candle_history_service(self) -> CandleHistoryService:
        return CandleHistoryService(
            market_candle_repository=self._market_candle_repository,
            market_data_event_repository=self._market_data_event_repository,
            now_provider=self._now_provider,
        )

    @QtCore.pyqtSlot(str)
    def enable_product_quote_fallback(self, reference_epic: str) -> None:
        """Authorize exact-product PRICE candles only for a denied reference CHART."""

        normalized = reference_epic.strip()
        if normalized:
            self._unavailable_reference_epics.add(normalized)

    @QtCore.pyqtSlot(object)
    def ingest_chart_update(self, value: object) -> None:
        if not isinstance(value, ChartCandleUpdate) or value.epic not in self._reference_epics:
            return
        connection = self._runtime.active_ig_connection
        if connection is None:
            return
        try:
            self._candles.ingest_m1_update(
                environment=connection.environment,
                account_id=connection.current_account_id,
                chart_update=value,
                resolution_seconds=60,
                price_basis=ChartPriceBasis.BID,
            )
            series = self._candles.reference_series(
                environment=connection.environment,
                account_id=connection.current_account_id,
                reference_epic=value.epic,
                resolution_seconds=60,
                price_basis=ChartPriceBasis.BID,
            )
        except (MarketNavigationCatalogError, ValueError) as exc:
            self.error.emit(str(exc))
            return
        observed = self._changed_closed_candle_count(
            series, value, connection.environment, connection.current_account_id,
            product_fallback=False,
        )
        if observed is None:
            return
        required = self._required_closed_candles(
            value.epic,
            connection.current_account_id,
        )
        self._runtime.publish_scanner_candle_progress(
            generation_id=self._runtime.generation_id,
            reference_epic=value.epic,
            observed_candles=observed,
            required_candles=required,
            generated_at_utc=self._now_provider(),
        )
        if observed < 2:
            return
        self._run_analysis()

    @QtCore.pyqtSlot(object)
    def ingest_product_chart_update(self, value: object) -> None:
        """Keep levels on the followed CFD's own series, with a fallback for denied CHARTs."""

        if not isinstance(value, ChartCandleUpdate):
            return
        connection = self._runtime.active_ig_connection
        if connection is None:
            return
        try:
            exact_binding = self._product_fallback_bindings.resolve(value.epic)
        except MarketNavigationCatalogError:
            return
        references = dict(INITIAL_IG_REFERENCE_EPICS)
        reference_epic = references[exact_binding.canonical_underlying_id]
        try:
            reference_epic = self._configured_bindings.resolve(value.epic).reference_epic
        except MarketNavigationCatalogError:
            pass
        fallback = reference_epic in self._unavailable_reference_epics
        followed = self._config.followed_epics_for(
            connection.environment, connection.current_account_id,
        )
        exact_variant = (
            value.epic != reference_epic and value.epic in followed
            and any(
                row.epic == value.epic and row.product_type == ProductType.CASH_OR_DFB.value
                for row in self._runtime.read_catalogue().rows
            )
        )
        if not (fallback or exact_variant):
            return
        try:
            self._product_fallback_candles.ingest_m1_update(
                environment=connection.environment,
                account_id=connection.current_account_id,
                chart_update=value,
                resolution_seconds=60,
                price_basis=ChartPriceBasis.BID,
            )
            series = self._product_fallback_candles.reference_series(
                environment=connection.environment,
                account_id=connection.current_account_id,
                reference_epic=value.epic,
                resolution_seconds=60,
                price_basis=ChartPriceBasis.BID,
            )
        except (MarketNavigationCatalogError, ValueError) as exc:
            self.error.emit(str(exc))
            return
        observed = self._changed_closed_candle_count(
            series, value, connection.environment, connection.current_account_id,
            product_fallback=True,
        )
        if observed is None:
            return
        if fallback:
            required = self._required_closed_candles_for_underlying(
                exact_binding.canonical_underlying_id, connection.current_account_id,
            )
            self._runtime.publish_scanner_candle_progress(
                generation_id=self._runtime.generation_id,
                reference_epic=reference_epic,
                observed_candles=observed,
                required_candles=required,
                generated_at_utc=self._now_provider(),
            )
        if observed < 2:
            return
        self._run_analysis(
            scanner=self._product_fallback_scanner,
            binding_registry=self._product_fallback_bindings,
            provenance_marker=(
                "gui-v2:exact-product-price-candle-fallback" if fallback
                else "gui-v2:followed-cfd-price-candles"
            ),
            exact_epic=None if fallback else value.epic,
        )

    def _changed_closed_candle_count(
        self,
        series: ChartCandleSeries,
        update: ChartCandleUpdate,
        environment: IGEnvironment,
        account_id: str | None,
        *,
        product_fallback: bool,
    ) -> int | None:
        key = (environment, account_id, update.epic, product_fallback)
        previous = self._candle_progress.get(key)
        trailing_start = series.candles[-1].timestamp if series.candles else None
        if previous is not None and previous[0] == trailing_start:
            if trailing_start is None or update.timestamp_ms is None:
                return None
            # The trailing M1 remains excluded until a later bucket arrives. Its ticks and
            # explicit close have already been retained by the candle service above.
            if update.timestamp_ms // 60_000 == int(trailing_start.timestamp()) // 60:
                return None

        observed = len(chart_series_to_closed_indicator_input(series).candles)
        self._candle_progress[key] = (trailing_start, observed)
        if previous == (trailing_start, observed):
            return None
        return observed

    def _run_analysis(
        self,
        *,
        scanner: ScannerRuntimeBatchService | None = None,
        binding_registry: IGProductMarketBindingRegistry | None = None,
        provenance_marker: str | None = None,
        exact_epic: str | None = None,
    ) -> None:
        connection = self._runtime.active_ig_connection
        if connection is None:
            return
        generation = self._runtime.generation_id
        now = self._now_provider()
        catalogue = self._runtime.read_catalogue().rows
        if exact_epic is not None:
            catalogue = tuple(row for row in catalogue if row.epic == exact_epic)
        products = tuple(_product_from_row(row) for row in catalogue)
        if not products:
            return
        spreads = {
            row.epic: (
                row.offer - row.bid if row.offer is not None and row.bid is not None else None
            )
            for row in catalogue
        }
        fees = {
            product.epic: (
                None
                if product.asset_class is AssetClass.SHARES
                else self._config.scanner_execution_costs.fee_for_product_type(product.product_type)
            )
            for product in products
        }
        fee_sources = {}
        if connection.environment is IGEnvironment.DEMO and any(
            product.epic == PILOT_EPIC and product.currency == PILOT_CURRENCY
            and product.asset_class is AssetClass.INDICES
            and product.product_type is ProductType.CASH_OR_DFB for product in products
        ):
            # IG France charges the observed spread on the cash index CFD. Keep scope exact.
            quote = self._runtime.read_manual_demo_quote(generation)
            spreads[PILOT_EPIC] = quote.spread_at(now) if quote is not None else None
            if spreads[PILOT_EPIC] is not None and fees[PILOT_EPIC] is None:
                fees[PILOT_EPIC] = Decimal(0)
                fee_sources[PILOT_EPIC] = "ig_fr_cash_index_cfd_fee_per_unit_per_side"
        scoring = self._config.scanner_scoring
        weights = {
            ScoreComponentName(name): weight for name, weight in scoring.component_weights().items()
        }
        ai_snapshot = self._runtime.read_market_context()
        watch = self._market_watch_snapshot
        sentiments = (
            watch.sentiments if watch is not None and watch.running and not watch.error else ()
        )
        watch_by_market = {
            assessment.market: evidence
            for assessment in sentiments
            if (evidence := scanner_watch_evidence(assessment, now)) is not None
        }
        demo_assisted_watch = None
        automatic = self._automatic_news
        preferences = self._config.trading_preferences
        account_scope = demo_news_scope(self._runtime.read_account_header())
        if (
            connection.environment is IGEnvironment.DEMO and preferences.public_watch
            and account_scope and watch is not None and watch.running and not watch.error
        ):
            assessment = (
                automatic.state.assessment
                if automatic is not None and automatic.state.status == "ready"
                and preferences.ai_daily_limit > 0 and automatic.account_scope == account_scope
                else None
            )
            assisted = select_demo_pilot_news(assessment, sentiments, watch, now=now)
            if assisted is not None and (
                evidence := scanner_watch_evidence(assisted.sentiment, now)
            ) is not None:
                demo_assisted_watch = replace(
                    evidence,
                    news_score=assisted.sentiment.score,
                    neutral_coverage=bool(assisted.neutral_sources),
                    news_provenance=(
                        *evidence.news_provenance,
                        f"{DEMO_ASSISTED_NEWS_PROVENANCE}{assisted.proof}",
                        *(f"market_watch_neutral_source:{source}"
                          for source in assisted.neutral_sources),
                    ),
                )
        macro = (
            ai_snapshot.macro_state
            if ai_snapshot is not None
            else MacroRibbonState(
                schema_version=1,
                regime=MarketRegime.UNKNOWN,
                index_bias=DirectionalBias.UNKNOWN,
                gold_bias=DirectionalBias.UNKNOWN,
                event_risk=EventRisk.UNKNOWN,
                signals=(),
                generated_at_utc=now,
                reason_codes=("GUI_V2_MACRO_CONTEXT_UNAVAILABLE",),
                provenance=("gui-v2-session-scanner",),
            )
        )
        try:
            result = (scanner or self._scanner).scan(
                products=products,
                environment=connection.environment,
                account_id=connection.current_account_id,
                resolution_seconds=60,
                price_basis=ChartPriceBasis.BID,
                macro_state=macro,
                ai_snapshot=ai_snapshot,
                evaluated_at_utc=now,
                profile_catalog=self._config.scanner_profiles,
                product_spreads=spreads,
                fee_per_unit_per_side=fees,
                fee_source_by_epic=fee_sources,
                component_weights=weights,
                candidate_threshold=scoring.candidate_threshold,
                watch_threshold=scoring.watch_threshold,
                watch_by_market=watch_by_market,
                demo_assisted_watch=demo_assisted_watch,
            )
        except ValueError as exc:
            self.error.emit(str(exc))
            return
        if provenance_marker:
            result = replace(
                result,
                batch=replace(
                    result.batch,
                    items=tuple(
                        replace(
                            item,
                            preview=replace(
                                item.preview,
                                signals=tuple(
                                    replace(
                                        signal,
                                        provenance=tuple(
                                            dict.fromkeys(
                                                (*signal.provenance, provenance_marker)
                                            )
                                        ),
                                    )
                                    for signal in item.preview.signals
                                ),
                            ),
                        )
                        for item in result.batch.items
                    ),
                ),
            )
        if self._runtime.active_ig_connection is not connection:
            return
        published = self._runtime.publish_scanner_analysis(
            generation_id=generation,
            result=result,
            binding_registry=binding_registry or self._bindings,
            generated_at_utc=now,
            update_market_rows=exact_epic is None,
        )
        if published and self._research_recorder is not None:
            try:
                self._research_recorder.record(
                    result,
                    environment=connection.environment,
                    account_id=connection.current_account_id,
                )
            except TechnicalResearchJournalError as exc:
                self.error.emit(str(exc))

    def _required_closed_candles(
        self,
        reference_epic: str,
        account_id: str | None,
    ) -> int:
        underlying_by_epic = {
            epic: underlying for underlying, epic in INITIAL_IG_REFERENCE_EPICS
        }
        profiles = resolve_scanner_profiles_from_catalog(
            self._config.scanner_profiles,
            canonical_underlying_id=underlying_by_epic[reference_epic],
            account_id=account_id,
        )
        return max(required_closed_candles(item.profile) for item in profiles)

    def _required_closed_candles_for_underlying(
        self,
        canonical_underlying_id: CanonicalUnderlyingId,
        account_id: str | None,
    ) -> int:
        profiles = resolve_scanner_profiles_from_catalog(
            self._config.scanner_profiles,
            canonical_underlying_id=canonical_underlying_id,
            account_id=account_id,
        )
        return max(required_closed_candles(item.profile) for item in profiles)


def _product_from_row(row: object) -> TradableProduct:
    return TradableProduct(
        epic=row.epic,
        name=row.name,
        product_type=_enum_or_default(ProductType, row.product_type, ProductType.UNKNOWN),
        direction=_enum_or_default(ProductDirection, row.direction, ProductDirection.UNKNOWN),
        currency=row.currency,
        status=row.status,
        asset_class=_enum_or_default(AssetClass, row.asset_class, AssetClass.OTHER),
        bid=float(row.bid) if row.bid is not None else None,
        offer=float(row.offer) if row.offer is not None else None,
        percent_change=(float(row.percent_change) if row.percent_change is not None else None),
    )


def _reference_analysis_registry(
    configured: IGProductMarketBindingRegistry,
    *,
    reference_epics: tuple[str, ...],
) -> IGProductMarketBindingRegistry:
    """Add analysis-only self bindings without changing persisted trading bindings."""

    by_product = {binding.product_epic: binding for binding in configured.bindings()}
    underlying_by_epic = {
        epic: underlying for underlying, epic in INITIAL_IG_REFERENCE_EPICS
    }
    for reference_epic in reference_epics:
        if reference_epic in by_product:
            continue
        by_product[reference_epic] = IGProductMarketBinding(
            product_epic=reference_epic,
            canonical_underlying_id=underlying_by_epic[reference_epic],
            reference_epic=reference_epic,
            provenance=("gui-v2:analysis-only-reference-market",),
        )
    return IGProductMarketBindingRegistry(tuple(by_product.values()))


def _exact_product_analysis_registry(
    configured: IGProductMarketBindingRegistry,
) -> IGProductMarketBindingRegistry:
    """Keep exact product identity when M1 candles originate from its PRICE stream."""

    by_product = {
        epic: IGProductMarketBinding(
            product_epic=epic, canonical_underlying_id=market, reference_epic=epic,
            provenance=("local-evidence:ig-followed-cfd-epic",),
        )
        for epic, market in _WATCHED_CFD_MARKETS.items()
    }
    by_product.update(
        (
            binding.product_epic,
            IGProductMarketBinding(
                product_epic=binding.product_epic,
                canonical_underlying_id=binding.canonical_underlying_id,
                reference_epic=binding.product_epic,
                provenance=(
                    *binding.provenance,
                    "gui-v2:exact-product-price-candle-fallback",
                ),
            )
        )
        for binding in configured.bindings()
    )
    return IGProductMarketBindingRegistry(tuple(by_product.values()))


def _enum_or_default(enum_type: object, value: str, default: object) -> object:
    try:
        return enum_type(value)
    except ValueError:
        return default
