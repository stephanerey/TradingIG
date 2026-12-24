"""Collect bounded canonical reference candles for GUI V2 scanner analysis."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from typing import Protocol

from PyQt5 import QtCore

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_CURRENCY,
    PILOT_EPIC,
    demo_commodity_fee_kind,
)
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    DEMO_ASSISTED_NEWS_PROVENANCE,
    demo_news_by_market,
    demo_news_scope,
    has_unresolved_ai_direction,
    neutral_coverage_gaps,
)
from trading_ig_assistant.app.projections.scanner_context import scanner_watch_evidence
from trading_ig_assistant.app.projections.scanner_exact_cfd import exact_cfd_context
from trading_ig_assistant.app.qt_market_watch_controller import AutomaticMarketNewsResult
from trading_ig_assistant.app.qt_scan_queue import ScanQueue
from trading_ig_assistant.app.qt_scanner_history import ScannerHistoryQueue
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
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
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId, ExactCfdMarket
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
from trading_ig_assistant.services.cfd_commission import resolve_cash_cfd_fee
from trading_ig_assistant.services.cfd_fx import cfd_fx_rate
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
    MarketNavigationCatalogError,
)
from trading_ig_assistant.services.multi_market_session_candle_service import (
    MultiMarketSessionCandleService,
)
from trading_ig_assistant.services.scanner_preview_service import (
    closed_continuous_candles,
    required_closed_candles,
)
from trading_ig_assistant.services.scanner_profile_resolver import (
    resolve_scanner_profiles_from_catalog,
)
from trading_ig_assistant.services.scanner_runtime_batch_service import (
    ScannerInputAudit,
    ScannerNewsReading,
    ScannerRuntimeBatchResult,
    ScannerRuntimeBatchService,
)
from trading_ig_assistant.services.technical_research_journal import TechnicalResearchJournalError

# Observed IG watchlist contracts. Their own PRICE series supplies levels.
_WATCHED_CFD_MARKETS = {
    "IX.D.NASDAQ.IEN.IP": CanonicalUnderlyingId.US_TECH_100,
    "CC.D.CL.UME.IP": CanonicalUnderlyingId.US_CRUDE,
    "EN.D.CL.FWE3.IP": CanonicalUnderlyingId.US_CRUDE,
}


class ScannerResearchRecorder(Protocol):
    def record(
        self, result: ScannerRuntimeBatchResult, *,
        environment: IGEnvironment, account_id: str | None,
    ) -> object: ...


@dataclass(eq=False)
class _ChartBatch:
    connection: ActiveIGConnection
    generation: int
    environment: IGEnvironment
    account_id: str | None
    minute: int
    references: set[str] = field(default_factory=set)

    def current(self, runtime: TradingRuntime) -> bool:
        return (
            self.connection is runtime.active_ig_connection
            and self.generation == runtime.generation_id
            and self.connection.environment == self.environment
            and self.connection.current_account_id == self.account_id
        )


class ScannerSessionController(QtCore.QObject):
    """Publish scanner progress on Qt without waiting for the desktop M1 archive."""

    error = QtCore.pyqtSignal(str)
    _chart_batch_ready = QtCore.pyqtSignal(object)
    contract_minutes = QtCore.pyqtSignal(int, str, object)

    def __init__(
        self,
        runtime: TradingRuntime,
        binding_registry: IGProductMarketBindingRegistry,
        config: AppConfig,
        *,
        reference_epics: tuple[str, ...],
        now_provider: Callable[[], datetime] | None = None,
        research_recorder: ScannerResearchRecorder | None = None,
        scan_queue: ScanQueue | None = None,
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
        self._scan_queue = scan_queue
        self._market_candle_repository = market_candle_repository
        self._market_data_event_repository = market_data_event_repository
        self.history_queue = (
            ScannerHistoryQueue(runtime, self._new_candle_history_service, self._on_series)
            if scan_queue is not None and market_candle_repository is not None else None
        )
        self._reference_history = self._new_candle_history_service()
        self._candles = MultiMarketSessionCandleService(
            self._bindings,
            candle_history_service=self._reference_history,
            reference_epics=reference_epics,
        )
        self._scanner = ScannerRuntimeBatchService(self._bindings, self._candles)
        self._pending_chart: _ChartBatch | None = None
        self._chart_batch_ready.connect(self._flush_chart_batch, type=QtCore.Qt.QueuedConnection)
        self._price_history = self._new_candle_history_service()
        self._bind_followed_prices(())
        self._unavailable_reference_epics: set[str] = set()
        self._candle_progress: dict[
            tuple[IGEnvironment, str | None, str, bool], tuple[datetime | None, int]
        ] = {}
        self._market_watch_snapshot: MarketWatchSnapshot | None = None
        self._automatic_news: tuple[AutomaticMarketNewsResult, ...] = ()

    @QtCore.pyqtSlot(object)
    def set_market_watch_snapshot(self, snapshot: object) -> None:
        self._market_watch_snapshot = (
            snapshot if isinstance(snapshot, MarketWatchSnapshot) else None
        )

    def set_automatic_news(self, results: tuple[AutomaticMarketNewsResult, ...]) -> None:
        self._automatic_news = results

    @QtCore.pyqtSlot()
    def reset_context(self) -> None:
        """Forget account-specific entitlement decisions and session candles."""

        self._pending_chart = None
        if self._scan_queue is not None:
            self._scan_queue.reset()
        if self.history_queue is not None:
            self.history_queue.reset()
        self._reference_history = self._new_candle_history_service()
        self._candles = MultiMarketSessionCandleService(
            self._bindings,
            candle_history_service=self._reference_history,
            reference_epics=tuple(self._reference_epics),
        )
        self._scanner = ScannerRuntimeBatchService(self._bindings, self._candles)
        self._price_history = self._new_candle_history_service()
        self._bind_followed_prices(())
        self._unavailable_reference_epics.clear()
        self._candle_progress.clear()
        self._automatic_news = ()

    def _bind_followed_prices(self, epics: tuple[str, ...]) -> None:
        # Keep the existing price history when adding a favourite mid-session.
        self._followed_prices = epics
        self._product_fallback_bindings = _exact_product_analysis_registry(self._bindings, epics)
        self._product_fallback_candles = MultiMarketSessionCandleService(
            self._product_fallback_bindings, candle_history_service=self._price_history,
        )
        self._product_fallback_scanner = ScannerRuntimeBatchService(
            self._product_fallback_bindings, self._product_fallback_candles,
        )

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

    def _on_series(
        self, update: ChartCandleUpdate, series: ChartCandleSeries, product: bool,
    ) -> None:
        if product:
            self._product_update(update, series)
        else:
            self._chart_update(update, series)

    @QtCore.pyqtSlot(object)
    def ingest_chart_update(self, value: object) -> None:
        self._chart_update(value, None)

    def _chart_update(self, value: object, series: ChartCandleSeries | None) -> None:
        if not isinstance(value, ChartCandleUpdate) or value.epic not in self._reference_epics:
            return
        connection = self._runtime.active_ig_connection
        if connection is None:
            return
        if series is None and self.history_queue is not None:
            self.history_queue.submit(value, product=False)
            return
        generation = self._runtime.generation_id
        environment = connection.environment
        account_id = connection.current_account_id
        minute = value.timestamp_ms // 60_000 if value.timestamp_ms is not None else None
        pending = self._pending_chart
        if pending is not None:
            if not pending.current(self._runtime):
                self._pending_chart = None
            elif minute is not None and minute > pending.minute:
                # Never consume a later M1 close before scoring the previous one.
                self._flush_chart_batch(pending)
                if not pending.current(self._runtime):
                    return
        if series is not None:
            self._reference_history.adopt_scanner_series(
                series, environment=connection.environment,
                account_id=connection.current_account_id,
            )
        else:
            try:
                self._candles.ingest_m1_update(
                    environment=environment,
                    account_id=account_id,
                    chart_update=value,
                    resolution_seconds=60,
                    price_basis=ChartPriceBasis.BID,
                )
                series = self._candles.reference_series(
                    environment=environment,
                    account_id=account_id,
                    reference_epic=value.epic,
                    resolution_seconds=60,
                    price_basis=ChartPriceBasis.BID,
                )
            except (MarketNavigationCatalogError, ValueError) as exc:
                self.error.emit(str(exc))
                return
        observed = self._changed_closed_candle_count(
            series, value, environment, account_id,
            product_fallback=False,
        )
        if observed is None:
            return
        required = self._required_closed_candles(
            value.epic,
            account_id,
        )
        self._runtime.publish_scanner_candle_progress(
            generation_id=generation,
            reference_epic=value.epic,
            observed_candles=observed,
            required_candles=required,
            generated_at_utc=self._now_provider(),
        )
        if (
            observed < 2 or minute is None or connection is not self._runtime.active_ig_connection
            or generation != self._runtime.generation_id or connection.environment != environment
            or connection.current_account_id != account_id
        ):
            return
        batch = self._pending_chart
        if batch is None:
            batch = _ChartBatch(connection, generation, environment, account_id, minute)
            self._pending_chart = batch
        first = not batch.references
        batch.references.add(value.epic)
        if batch.references == self._reference_epics or QtCore.QCoreApplication.instance() is None:
            self._flush_chart_batch(batch)
        elif first:
            # One queued turn, never a debounce period restarted by incoming ticks.
            self._chart_batch_ready.emit(batch)

    def flush_pending_analysis(self) -> None:
        """Publish the last observed closes before stopping the stream and its recorder."""
        if self._pending_chart is not None:
            self._flush_chart_batch(self._pending_chart)

    @QtCore.pyqtSlot(object)
    def _flush_chart_batch(self, batch: _ChartBatch) -> None:
        if self._pending_chart is not batch:
            return
        self._pending_chart = None
        if not batch.current(self._runtime):
            return
        bindings = self._bindings.bindings()
        if all(item.reference_epic in batch.references for item in bindings):
            self._run_analysis(binding_registry=self._bindings)
            return
        # A late reference shouldn't re-run all other markets and their journal writes.
        registry = IGProductMarketBindingRegistry(tuple(
            item for item in bindings if item.reference_epic in batch.references
        ))
        self._run_analysis(
            scanner=ScannerRuntimeBatchService(registry, self._candles),
            binding_registry=registry,
        )

    @QtCore.pyqtSlot(object)
    def ingest_product_chart_update(self, value: object) -> None:
        """Keep levels on the followed CFD's own series, with a fallback for denied CHARTs."""
        self._product_update(value, None)

    def _product_update(self, value: object, series: ChartCandleSeries | None) -> None:
        if not isinstance(value, ChartCandleUpdate):
            return
        connection = self._runtime.active_ig_connection
        if connection is None:
            return
        followed = self._config.followed_epics_for(
            connection.environment, connection.current_account_id,
        )
        if followed != self._followed_prices:
            self._bind_followed_prices(followed)
        try:
            exact_binding = self._product_fallback_bindings.resolve(value.epic)
        except MarketNavigationCatalogError:
            return
        market = exact_binding.canonical_underlying_id
        reference_epic = dict(INITIAL_IG_REFERENCE_EPICS).get(market)
        try:
            reference_epic = self._configured_bindings.resolve(value.epic).reference_epic
        except MarketNavigationCatalogError:
            pass
        fallback = (
            reference_epic is not None and reference_epic in self._unavailable_reference_epics
        )
        exact_variant = (
            value.epic != reference_epic and value.epic in followed
            and any(
                row.epic == value.epic and row.product_type == ProductType.CASH_OR_DFB.value
                and (
                    isinstance(market, CanonicalUnderlyingId)
                    or (row.exact_identity and row.cfd_terms and row.cfd_terms.epic == value.epic)
                )
                for row in self._runtime.read_catalogue().rows
            )
        )
        if not (fallback or exact_variant):
            return
        if series is None and self.history_queue is not None:
            self.history_queue.submit(value, product=True)
            return
        if series is not None:
            self._price_history.adopt_scanner_series(
                series, environment=connection.environment,
                account_id=connection.current_account_id,
            )
        else:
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
        if exact_variant:
            self.contract_minutes.emit(
                self._runtime.generation_id, value.epic, closed_continuous_candles(series),
            )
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
            exact_epic=value.epic, update_market_rows=fallback,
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

        observed = len(closed_continuous_candles(series))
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
        update_market_rows: bool = True,
    ) -> None:
        connection = self._runtime.active_ig_connection
        if connection is None:
            return
        generation = self._runtime.generation_id
        now = self._now_provider()
        catalogue = self._runtime.read_catalogue().rows
        if not catalogue:
            return
        if exact_epic is not None:
            catalogue = tuple(row for row in catalogue if row.epic == exact_epic)
        elif binding_registry is not None:
            selected = {item.product_epic for item in binding_registry.bindings()}
            catalogue = tuple(row for row in catalogue if row.epic in selected)
        products = tuple(_product_from_row(row) for row in catalogue)
        if not products and exact_epic is not None:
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
        account = self._runtime.read_account_header()
        account_currency = (
            account.equity.currency if account.generation_id == generation
            and account.account_id == connection.current_account_id
            and account.ig_environment == connection.environment.value
            and account.product_account_type == "CFD" and account.equity is not None else None
        )
        followed = self._config.followed_epics_for(
            connection.environment, connection.current_account_id,
        )
        cost_issues: dict[str, list[str]] = {}
        fee_sources = {}
        point_values = {}
        fx_rates = {}
        observed_rates = {}
        simultaneous_spreads = {}
        for row, product in zip(catalogue, products, strict=True):
            if product.product_type is not ProductType.CASH_OR_DFB:
                continue
            contract = row.cfd_terms
            asset_class = (
                _enum_or_default(AssetClass, contract.instrument_type.lower(), AssetClass.OTHER)
                if contract is not None else product.asset_class
            )
            currency = contract.currency if contract is not None else product.currency
            pilot = (
                product.epic == PILOT_EPIC and currency == PILOT_CURRENCY
                and asset_class is AssetClass.INDICES
            )
            point_value = contract.point_value if contract is not None else (
                row.point_value if row.exact_identity else None
            )
            if point_value is None and pilot:
                # The exact manual pilot already fixes the value of one point.
                point_value = Decimal(1)
            point_values[row.epic] = point_value
            quote = None
            if row.epic in followed and account_currency and currency:
                quote = self._runtime.read_scanner_cfd_quote(
                    generation, connection, row.epic, currency,
                )
            if quote is None and pilot and connection.environment is IGEnvironment.DEMO:
                quote = self._runtime.read_manual_demo_quote(generation)
            exact_spread = quote.spread_at(now) if quote is not None else None
            simultaneous_spreads[row.epic] = exact_spread
            if (pilot and connection.environment is IGEnvironment.DEMO) or row.epic in followed:
                spreads[row.epic] = exact_spread
            configured = self._config.scanner_execution_costs.fee_for_product_type(
                product.product_type,
            )
            issues = cost_issues[row.epic] = []
            if row.epic in followed:
                if contract is None and not pilot:
                    issues.append(row.cfd_issue or "CFD_TERMS_UNVERIFIED")
                if point_value is None:
                    issues.append("CFD_POINT_VALUE_MISSING")
                if exact_spread is None:
                    issues.append("CFD_SPREAD_MISSING")
                if not account_currency or not currency:
                    issues.append("CFD_CURRENCY_UNVERIFIED")
            if configured is None and not demo_commodity_fee_kind(contract, connection.environment):
                if row.epic not in followed:
                    issues.append("CFD_REFERENCE_NOT_FOLLOWED")
                elif (contract.expiry if contract else row.expiry) not in (None, "-", "DFB"):
                    issues.append("CFD_COMMISSION_DATED")
                elif (
                    contract.instrument_type if contract else row.instrument_type
                ) == "CURRENCIES":
                    issues.append("CFD_COMMISSION_CURRENCIES")
            fx = None
            # A public menu can identify a useful pair even when the first row
            # uses the account currency. It never certifies a dealing currency.
            lookup = (
                row.fx_lookup_currency if contract is None and row.cfd_issue and not pilot
                else currency
            )
            if row.epic in followed and account_currency and lookup != account_currency:
                if not lookup:
                    if row.cfd_issue == "CFD_CURRENCY_UNVERIFIED":
                        issues.append("CFD_FX_NOT_REQUESTED")
                    fees[row.epic] = None
                    continue
                fx_quote = self._runtime.read_cfd_fx_quote(
                    generation, connection, account_currency, lookup,
                )
                fx = cfd_fx_rate(account_currency, lookup, fx_quote, now)
                if fx is None:
                    blocker = self._runtime.cfd_fx_blocker(
                        generation, connection, account_currency, lookup,
                    )
                    if fx_quote and fx_quote.spread_at(now) is None:
                        blocker = "CFD_FX_QUOTE_STALE"
                    issues.append(blocker or "CFD_FX_INCOMPATIBLE")
                    fees[row.epic] = None
                    continue
                observed_rates[row.epic] = fx
                if row.cfd_issue and contract is None and not pilot:
                    issues.append("CFD_FX_RATE_ONLY")
                else:
                    fx_rates[row.epic] = fx
            if (configured and point_value is None) or (
                row.epic in followed and not pilot and row.cfd_issue and contract is None
            ):
                # A watch-only price pair can never validate incomplete IG metadata.
                fees[row.epic] = None
                continue
            fee = resolve_cash_cfd_fee(
                configured, environment=connection.environment,
                account_currency=account_currency, contract_currency=currency,
                asset_class=asset_class, expiry=contract.expiry if contract is not None else None,
                exact_followed_contract=contract is not None and row.epic in followed,
                size=contract.minimum_size if contract is not None else None,
                point_value=point_value, fx_rate=fx, contract=contract,
                prices=((quote.bid, quote.offer) if quote is not None and exact_spread is not None
                        else ()),
            )
            fees[row.epic] = fee.per_unit_per_side if fee is not None else None
            if fee is not None:
                fee_sources[row.epic] = fee.source
            elif not issues or "CFD_REFERENCE_NOT_FOLLOWED" in issues:
                issues.append("CFD_COMMISSION_UNVERIFIED")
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
        demo_neutral_watch = {}
        preferences = self._config.trading_preferences
        assessments = None
        account_scope = demo_news_scope(self._runtime.read_account_header())
        if (
            connection.environment is IGEnvironment.DEMO and preferences.public_watch
            and account_scope and watch is not None and watch.running and not watch.error
        ):
            assessments = {
                entry.state.market: entry.state.assessment for entry in self._automatic_news
                if preferences.ai_daily_limit > 0 and entry.account_scope == account_scope
                and entry.state.status == "ready" and entry.state.assessment is not None
            }
            for market, assisted in demo_news_by_market(watch, assessments, now=now).items():
                evidence = scanner_watch_evidence(assisted.sentiment, now)
                if evidence is None:
                    continue
                evidence = replace(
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
                if market is CanonicalUnderlyingId.FRANCE_40:
                    demo_assisted_watch = evidence
                if assisted.neutral_sources:
                    demo_neutral_watch[market] = evidence
        if exact_epic in followed and binding_registry is not None and preferences.public_watch:
            market = binding_registry.resolve(exact_epic).canonical_underlying_id
            if isinstance(market, ExactCfdMarket):
                scoped = exact_cfd_context(
                    exact_epic, watch, ai_snapshot, now=now, demo_assessments=assessments,
                )
                if scoped is not None:
                    watch_by_market[market] = scoped.evidence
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
        evaluator = scanner or self._scanner
        if self._scan_queue is not None:
            evaluator = evaluator.snapshot_for_scan()
        scan = partial(
            evaluator.scan,
            products=products,
            environment=connection.environment,
            account_id=connection.current_account_id,
            resolution_seconds=60,
            price_basis=ChartPriceBasis.BID,
            macro_state=macro,
            ai_snapshot=ai_snapshot,
            evaluated_at_utc=now,
            profile_catalog=self._config.scanner_profiles,
            exact_epic=exact_epic,
            product_spreads=spreads,
            fee_per_unit_per_side=fees,
            fee_source_by_epic=fee_sources,
            cost_issues_by_epic={
                epic: tuple(dict.fromkeys(issues)) for epic, issues in cost_issues.items() if issues
            },
            product_point_values=point_values, fx_by_epic=fx_rates,
            component_weights=weights,
            candidate_threshold=scoring.candidate_threshold,
            watch_threshold=scoring.watch_threshold,
            watch_by_market=watch_by_market,
            demo_assisted_watch=demo_assisted_watch,
            demo_neutral_watch=demo_neutral_watch,
        )
        # Freeze only public facts now, before the queued analysis can outlive
        # a catalogue or news refresh. Never feed the comparison back into scan().
        input_audit = []
        if self._research_recorder is not None:
            rows = {row.epic: row for row in catalogue}
            intraday = {
                entry.market: entry for entry in sentiments
                if entry.horizon is SentimentHorizon.INTRADAY
            }
            for binding in (binding_registry or self._bindings).bindings():
                epic = binding.product_epic
                row = rows.get(epic)
                if row is None:
                    continue
                market = binding.canonical_underlying_id
                deterministic = intraday.get(market)
                comparison = assessments.get(market) if assessments else None
                policy = "NO_COMPARISON"
                if comparison:
                    policy = "COMPARISON_ONLY"
                    if (
                        market is CanonicalUnderlyingId.FRANCE_40 and demo_assisted_watch
                        and not demo_assisted_watch.neutral_coverage
                    ):
                        policy = "DEMO_PILOT_DIRECTION_ELIGIBLE"
                    elif has_unresolved_ai_direction(comparison, market, now):
                        policy = "NEUTRAL_WITHHELD"
                input_audit.append((epic, ScannerInputAudit(
                    market=market.value,
                    reference_epic=dict(INITIAL_IG_REFERENCE_EPICS).get(
                        market, binding.reference_epic,
                    ),
                    series_epic=binding.reference_epic,
                    followed=epic in followed, exact_series=binding.reference_epic == epic,
                    deterministic=ScannerNewsReading(
                        deterministic.score, deterministic.bias.value, deterministic.confidence,
                        deterministic.contradictory, deterministic.as_of_utc,
                        calendar_covered=deterministic.calendar_covered,
                    ) if deterministic else None,
                    comparison=ScannerNewsReading(
                        comparison.score, comparison.bias.value, comparison.confidence,
                        comparison.contradictory, comparison.as_of_utc, comparison.expires_at_utc,
                        evaluated_at_utc=comparison.evaluated_at_utc,
                    ) if comparison else None,
                    assisted_policy=policy,
                    missing_neutral_sources=(
                        neutral_coverage_gaps(watch, market, now=now)
                        if assessments is not None and isinstance(market, CanonicalUnderlyingId)
                        else None
                    ),
                    verified_type=row.cfd_terms.instrument_type if row.cfd_terms else None,
                    verified_expiry=row.cfd_terms.expiry if row.cfd_terms else None,
                    verified_unit=row.cfd_terms.unit if row.cfd_terms else None,
                    verified_scaling_factor=row.cfd_terms.scaling_factor if row.cfd_terms else None,
                    account_issue=row.cfd_account.issue if row.cfd_account else None,
                    account_detail=row.cfd_account.detail if row.cfd_account else None,
                    account_field=row.cfd_account.field if row.cfd_account else None,
                    native_issue=row.cfd_native.issue if row.cfd_native else None,
                    native_detail=row.cfd_native.detail if row.cfd_native else None,
                    native_field=row.cfd_native.field if row.cfd_native else None,
                    fx_lookup_currency=row.fx_lookup_currency, fx_rate=observed_rates.get(epic),
                    fee_source=fee_sources.get(epic), fee_per_unit_per_side=fees.get(epic),
                    point_value=row.cfd_terms.point_value if row.cfd_terms else None,
                    simultaneous_spread=simultaneous_spreads.get(epic),
                    cost_issues=tuple(dict.fromkeys(cost_issues.get(epic, ()))),
                )))
        publish = partial(
            self._publish_analysis, generation=generation, connection=connection,
            input_audit=tuple(input_audit),
            account_id=connection.current_account_id, environment=connection.environment,
            binding_registry=binding_registry or self._bindings, now=now,
            provenance_marker=provenance_marker, update_market_rows=update_market_rows,
        )
        if self._scan_queue is not None:
            self._scan_queue.submit(scan, publish)
            return
        try:
            result = scan()
        except ValueError as exc:
            self.error.emit(str(exc))
            return
        publish(result)

    def _publish_analysis(
        self, result: ScannerRuntimeBatchResult, *, generation: int, connection: ActiveIGConnection,
        environment: IGEnvironment, account_id: str | None,
        binding_registry: IGProductMarketBindingRegistry, now: datetime,
        provenance_marker: str | None, update_market_rows: bool,
        input_audit: tuple[tuple[str, ScannerInputAudit], ...] = (),
    ) -> None:
        if (
            self._runtime.active_ig_connection is not connection
            or generation != self._runtime.generation_id
            or account_id != connection.current_account_id
            or environment != connection.environment
        ):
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
        published = self._runtime.publish_scanner_analysis(
            generation_id=generation,
            result=result,
            binding_registry=binding_registry,
            generated_at_utc=now,
            update_market_rows=update_market_rows,
        )
        if published and self._research_recorder is not None:
            try:
                self._research_recorder.record(
                    replace(result, input_audit=input_audit),
                    environment=environment,
                    account_id=account_id,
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
        expiry=row.expiry,
        instrument_type=row.cfd_terms.instrument_type if row.cfd_terms else row.instrument_type,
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
    followed: tuple[str, ...],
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
    for epic in followed:
        if epic not in by_product:
            by_product[epic] = IGProductMarketBinding(
                product_epic=epic, canonical_underlying_id=ExactCfdMarket(epic),
                reference_epic=epic, provenance=("gui-v2:followed-cfd-price-candles",),
            )
    return IGProductMarketBindingRegistry(tuple(by_product.values()))


def _enum_or_default(enum_type: object, value: str, default: object) -> object:
    try:
        return enum_type(value)
    except ValueError:
        return default
