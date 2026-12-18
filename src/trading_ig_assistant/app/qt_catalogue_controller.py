"""Qt worker controller for explicit bounded IG catalogue searches."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from PyQt5 import QtCore

from trading_ig_assistant.adapters.ig_manual_demo import cash_cfd_terms_from_market_details
from trading_ig_assistant.adapters.ig_rest import IGAPIError, IGHTTPError, IGMarketResponseError
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.barrier_demo import build_demo_barrier_observation
from trading_ig_assistant.app.projections.catalogue import (
    CatalogueVM,
    ProductRowVM,
    build_catalogue_projection,
    merge_catalogue_product_details,
    merge_catalogue_snapshots,
)
from trading_ig_assistant.app.projections.cfd_fx_quote import fx_pair
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.instruments import MarketDetails, MarketSummary
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import (
    initial_ig_reference_epics,
    resolve_ig_display_reference,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.services.cfd_catalogue_evidence import catalogue_evidence
from trading_ig_assistant.services.product_discovery_service import (
    ProductDiscoveryService,
    read_discovery_report,
)

LOGGER = logging.getLogger(__name__)
_FOLLOWED_BATCH_LIMIT = 50
_FOLLOWED_INDIVIDUAL_LIMIT = 8
_DETAILS_SOURCE = "ig-rest-market-details"
_FOLLOWED_SEARCH_TERMS = {
    CanonicalUnderlyingId.US_TECH_100: "US Tech 100",
    CanonicalUnderlyingId.FRANCE_40: "France 40",
    CanonicalUnderlyingId.GERMANY_40: "Germany 40",
    CanonicalUnderlyingId.SPOT_GOLD: "Spot Gold",
    CanonicalUnderlyingId.US_CRUDE: "US Crude",
}
_MARKET_REQUEST_CODES = frozenset({
    "error.public-api.epic-not-found", "invalid.input", "invalid.url",
})


def _account_currency(connection: ActiveIGConnection) -> str | None:
    accounts = [
        account for account in getattr(connection, "accounts", ())
        if account.account_id == connection.current_account_id and account.account_type == "CFD"
    ]
    return accounts[0].currency if len(accounts) == 1 else None


class _CatalogueSearchWorker(QtCore.QObject):
    succeeded = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)
    finished = QtCore.pyqtSignal()

    def __init__(self, runtime: TradingRuntime, query: str) -> None:
        super().__init__()
        self._runtime = runtime
        self._query = query

    @QtCore.pyqtSlot()
    def run(self) -> None:
        try:
            connection = self._runtime.active_ig_connection
            if connection is None:
                raise RuntimeError("catalogue.not_connected")
            generation_id = self._runtime.generation_id
            result = ProductDiscoveryService(connection.adapter).search_product_summaries(
                self._query
            )
            snapshot = build_catalogue_projection(
                generation_id=generation_id,
                query=self._query,
                products=tuple(result.products),
                generated_at_utc=datetime.now(UTC),
                error_count=len(result.errors),
            )
            current = self._runtime.read_catalogue()
            if current.rows:
                snapshot = merge_catalogue_snapshots(current, snapshot)
            if not self._runtime.publish_catalogue(snapshot):
                raise RuntimeError("catalogue.context_changed")
            self.succeeded.emit(snapshot)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()


class _CatalogueDetailsWorker(QtCore.QObject):
    failed = QtCore.pyqtSignal(str)
    finished = QtCore.pyqtSignal()

    def __init__(self, runtime: TradingRuntime, row: ProductRowVM) -> None:
        super().__init__()
        self._runtime = runtime
        self._row = row
        self._connection = runtime.active_ig_connection
        self._generation = runtime.generation_id
        self._account = self._connection.current_account_id if self._connection else None

    @QtCore.pyqtSlot()
    def run(self) -> None:
        try:
            connection = self._connection
            if (
                connection is None or self._runtime.active_ig_connection is not connection
                or connection.current_account_id != self._account
                or self._runtime.generation_id != self._generation
            ):
                raise RuntimeError("catalogue.context_changed")
            service = ProductDiscoveryService(connection.adapter)
            details = connection.adapter.get_market_details(self._row.epic)
            received_at = datetime.now(UTC)
            if details.epic != self._row.epic:
                raise RuntimeError("catalogue.product_changed")
            product = service.classify_product(
                MarketSummary(
                    epic=self._row.epic,
                    instrument_name=self._row.name,
                    market_status=self._row.status,
                ),
                details,
            )
            barrier = (
                build_demo_barrier_observation(
                    details, expected_epic=self._row.epic, direction=product.direction,
                    received_at=received_at,
                    account_ref=opaque_ig_account_ref(connection.current_account_id),
                    environment=connection.environment,
                )
                if connection.current_account_id
                else None
            )
            def merge(current: CatalogueVM) -> CatalogueVM | None:
                if (
                    self._runtime.active_ig_connection is not connection
                    or connection.current_account_id != self._account
                ):
                    return None
                return merge_catalogue_product_details(
                    current, product=product, demo_barrier=barrier,
                    exact_product_identity=_has_exact_product_identity(details),
                    account_currency=_account_currency(connection),
                    environment=connection.environment,
                    market_status=_reported_status(details),
                    status_received_at_utc=received_at,
                )

            if not self._runtime.update_catalogue(self._generation, merge):
                raise RuntimeError("catalogue.context_changed")
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()


class _FollowedDetailsJob(QtCore.QThread):
    def __init__(
        self, owner: CatalogueSearchController, connection: ActiveIGConnection,
        generation: int, epics: tuple[str, ...], *, selection: bool = False,
    ) -> None:
        super().__init__(owner)
        self._runtime = owner._runtime
        self.connection = connection
        self.account_id = connection.current_account_id
        self.session = getattr(connection.adapter, "session", None)
        self.generation = generation
        self.selection = selection
        self._evidence_journal = owner._evidence_journal
        self.fx_only = False
        self.fx_requested_pair: tuple[str, str] | None = None
        self.fx_blocker = "CFD_FX_PAIR_NOT_FOUND"
        self.fx_search: tuple[str, str] | None = None
        self.followed = frozenset(owner._followed_epics)
        self.individual_reads: set[str] = set()
        self.retryable: set[str] = set()
        self.epics = epics
        self.details: dict[str, MarketDetails] = {}
        self.summaries: dict[str, MarketSummary] = {}
        self.received_at: datetime | None = None
        self.blocked = False

    def run(self) -> None:
        if not self._may_continue():
            return
        try:
            if self.fx_search:
                self._discover_pair(self.fx_search)
            if self.epics and self._may_continue():
                self._read_products()
        finally:
            self.received_at = datetime.now(UTC)
            LOGGER.info(
                "Automatic IG catalogue requested=%d details=%d summaries=%d blocked=%s",
                len(self.epics), len(self.details), len(self.summaries), self.blocked,
            )

    def _may_continue(self) -> bool:
        return (
            not self.isInterruptionRequested()
            and not self.blocked
            and self._runtime.generation_id == self.generation
            and self._runtime.active_ig_connection is self.connection
            and self.connection.current_account_id == self.account_id
            and getattr(self.connection.adapter, "session", None) is self.session
        )

    def _discover_pair(self, pair: tuple[str, str]) -> None:
        # Discovery never supplies a price or a valuation. Before subscribing,
        # verify one exact cash pair via its independent market details.
        for base, counter in (pair, pair[::-1]):
            if not self._may_continue():
                return
            try:
                results = self.connection.adapter.search_markets(f"{base}/{counter}")
            except (IGAPIError, OSError, ValueError) as exc:
                self.fx_blocker = "CFD_FX_QUOTE_MISSING"
                self._record_failure(exc, "fx_search")
                return
            for row in results:
                if (
                    fx_pair(row.epic) in (pair, pair[::-1])
                    and row.instrument_type == "CURRENCIES" and row.expiry in ("-", "DFB", None)
                    and row.market_status in ("TRADEABLE", None)
                ):
                    self.epics = (row.epic,)
                    return

    def _capture(self, details: MarketDetails, source: str) -> None:
        if (
            self._evidence_journal is None or self.connection.environment is not IGEnvironment.DEMO
            or not self._may_continue()
        ):
            return
        try:
            event = catalogue_evidence(
                self.connection.environment, details.epic, details.raw,
                source=source, observed_at=datetime.now(UTC),
                conversion=bool(fx_pair(details.epic)),
            )
            if event is not None:
                self._evidence_journal.append(event)
        except Exception as exc:
            # A local diagnostic failure cannot interrupt normal catalogue loading.
            LOGGER.warning("DEMO catalogue evidence unavailable (%s)", type(exc).__name__)

    def _read_products(self) -> None:
        adapter = self.connection.adapter
        expected = set(self.epics)
        batch_internal_error = False
        try:
            batch = () if self.selection else adapter.get_markets_details(self.epics)
            for details in batch:
                if details.epic in expected and _is_exact_market_details(details, details.epic):
                    self._capture(details, "batch_v2")
                    self.details[details.epic] = details
        except (IGAPIError, OSError, ValueError) as exc:
            batch_internal_error = _is_http_500(exc)
            self._record_failure(exc, "batch")

        missing = tuple(epic for epic in self.epics if epic not in self.details)
        if batch_internal_error:
            # Prioritize the Scanner references when the batch cannot supply any contracts.
            references = tuple(epic for epic in initial_ig_reference_epics() if epic in missing)
            missing = (*references, *(epic for epic in missing if epic not in references))
        allow_individual_500 = batch_internal_error or self.fx_only
        # /markets v2 can carry the exact identity without the units, dealing
        # rules or point value needed for execution. Try /markets/{epic} v3 once
        # within the same bounded budget, prioritising genuinely missing EPICs.
        currency = _account_currency(self.connection)
        environment = self.connection.environment
        incomplete = tuple(
            epic for epic, details in self.details.items()
            if currency and epic in self.followed
            and _needs_cfd_detail(details, currency, environment)
        )
        for epic in (*missing, *incomplete)[:_FOLLOWED_INDIVIDUAL_LIMIT]:
            if not self._may_continue():
                return
            self.individual_reads.add(epic)
            try:
                details = adapter.get_market_details(epic)
            except (IGAPIError, OSError, ValueError) as exc:
                if self.fx_only and not (isinstance(exc, IGHTTPError) and exc.status_code == 404):
                    self.fx_blocker = "CFD_FX_QUOTE_MISSING"
                isolated_500 = allow_individual_500 and _is_http_500(exc)
                transient = (self.selection or epic in incomplete) and (
                    isinstance(exc, OSError)
                    or isinstance(exc, IGHTTPError) and exc.status_code in {404, 500, 502, 503, 504}
                )
                if transient:
                    self.retryable.add(epic)
                self._record_failure(exc, "details", recoverable=isolated_500 or transient)
                if isolated_500:
                    allow_individual_500 = False
                continue
            if self.fx_only and not _is_exact_market_details(details, epic):
                self.fx_blocker = "CFD_FX_INCOMPATIBLE"
            if _is_exact_market_details(details, epic):
                self._capture(details, "detail_v3")
                if (
                    epic not in incomplete
                    or _has_terms(details, currency, environment)
                    or _has_terms(details, None, environment)
                    # Preserve a usable native contract from the batch. Otherwise keep
                    # the exact v3 evidence, including why its price unit was rejected.
                    or not _has_terms(self.details[epic], None, environment)
                ):
                    self.details[epic] = details

        if self.selection:
            return
        terms: dict[str, set[str]] = {}
        for epic in missing:
            if epic not in self.details and (reference := resolve_ig_display_reference(epic, ())):
                terms.setdefault(_FOLLOWED_SEARCH_TERMS[reference.market], set()).add(epic)
        for term, requested_epics in terms.items():
            if not self._may_continue():
                return
            try:
                for summary in adapter.search_markets(term):
                    if summary.epic in requested_epics:
                        self.summaries[summary.epic] = summary
            except (IGAPIError, OSError, ValueError) as exc:
                self._record_failure(exc, "search")

    def _record_failure(self, exc: Exception, step: str, *, recoverable: bool = False) -> None:
        self.blocked = not (recoverable or _may_fallback_catalogue_read(exc, batch=step == "batch"))
        LOGGER.warning(
            "Automatic IG catalogue step=%s error=%s status=%s blocked=%s",
            step, type(exc).__name__, exc.status_code if isinstance(exc, IGHTTPError) else None,
            self.blocked,
        )


def _has_terms(
    details: MarketDetails, currency: str | None, environment: IGEnvironment,
) -> bool:
    return cash_cfd_terms_from_market_details(
        details.raw, expected_epic=details.epic, currency=currency, environment=environment,
    ) is not None


def _needs_cfd_detail(
    details: MarketDetails, currency: str, environment: IGEnvironment,
) -> bool:
    instrument = details.raw["instrument"]
    kind = str(instrument.get("type") or "").upper()
    return (
        not kind.startswith(("OPT_", "KNOCKOUTS_", "OPTION"))
        # Dated CFD terms are also broker-verified. Don't prefilter them as cash.
        and not _has_terms(details, currency, environment)
    )


def _is_exact_market_details(details: MarketDetails, epic: str) -> bool:
    instrument = details.raw.get("instrument")
    return (
        details.epic == epic and isinstance(instrument, dict) and instrument.get("epic") == epic
        and details.raw.get("epic") in (None, epic)
    )


def _has_exact_product_identity(details: MarketDetails) -> bool:
    if not _is_exact_market_details(details, details.epic):
        return False
    instrument_type = details.raw["instrument"].get("type")
    return isinstance(instrument_type, str) and bool(instrument_type.strip())


def _is_http_500(exc: Exception) -> bool:
    return isinstance(exc, IGHTTPError) and exc.status_code == 500


def _may_fallback_catalogue_read(exc: Exception, *, batch: bool) -> bool:
    if isinstance(exc, (IGMarketResponseError, ValueError)):
        return True
    if not isinstance(exc, IGHTTPError):
        return False
    if exc.status_code == 500:
        return batch
    if exc.status_code == 403:
        return batch and exc.error_code == "endpoint.unavailable.for.api-key"
    if batch and exc.status_code == 400 and exc.error_code == "error.public-api.too-many-epics":
        return True
    return exc.status_code in {404, 405, 422} or (
        exc.status_code == 400 and exc.error_code in _MARKET_REQUEST_CODES
    )


class CatalogueSearchController(QtCore.QObject):
    busy_changed = QtCore.pyqtSignal(bool)
    details_busy_changed = QtCore.pyqtSignal(bool)
    error = QtCore.pyqtSignal(str)
    followed_details_idle = QtCore.pyqtSignal()

    def __init__(
        self,
        runtime: TradingRuntime,
        *,
        cache_path_provider: Callable[[IGEnvironment], Path] | None = None,
        evidence_journal: JournalEventRepository | None = None,
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._evidence_journal = evidence_journal
        self._cache_path_provider = cache_path_provider or default_discovery_cache_path
        self._thread: QtCore.QThread | None = None
        self._worker: _CatalogueSearchWorker | None = None
        self._details_thread: QtCore.QThread | None = None
        self._details_worker: _CatalogueDetailsWorker | None = None
        self._followed_job: _FollowedDetailsJob | None = None
        self._followed_connection: ActiveIGConnection | None = None
        self._followed_generation = -1
        self._followed_session = None
        self._followed_epics: tuple[str, ...] = ()
        self._followed_requested: set[str] = set()
        self._fx_searched: set[tuple[str, str]] = set()
        self._focused_epic = ""
        self._watchlist_enabled = False
        self._individual_reads: set[str] = set()
        self._retryable: set[str] = set()
        self._followed_blocked = False
        self._closing_followed = False

    def load_followed_details(self, epics: tuple[str, ...]) -> None:
        """Read followed contracts and Scanner references once for this connection."""
        self._followed_epics = epics
        self._watchlist_enabled = True
        self._start_followed_details()

    @QtCore.pyqtSlot(str)
    def focus_contract(self, epic: str) -> None:
        """Enrich a selected CFD, including search results outside the watchlist."""
        if epic and epic != self._focused_epic:
            # A user selection can retry a transient failure once. Timer ticks,
            # catalogue changes and repeated notifications cannot start a retry.
            pairs = self._runtime.cfd_fx_requests((), epic)
            self._individual_reads.difference_update(
                self._retryable.intersection((epic, *pairs.values()))
            )
            self._fx_searched.difference_update(pairs)
        self._focused_epic = epic
        if epic:
            self._start_followed_details()

    def close_followed_details(self) -> bool:
        self._closing_followed = True
        if self._followed_job is None:
            return True
        self._followed_job.requestInterruption()
        return False

    def _start_followed_details(self) -> None:
        connection = self._runtime.active_ig_connection
        if self._closing_followed or self._followed_job is not None or connection is None:
            return
        generation = self._runtime.generation_id
        session = getattr(connection.adapter, "session", None)
        if (
            connection is not self._followed_connection or generation != self._followed_generation
            or session is not self._followed_session
        ):
            self._followed_session = session
            self._followed_connection = connection
            self._followed_generation = generation
            self._followed_requested.clear()
            self._fx_searched.clear()
            self._individual_reads.clear()
            self._retryable.clear()
            self._followed_blocked = False
        if self._followed_blocked:
            return
        references = initial_ig_reference_epics() if self._watchlist_enabled else ()
        epics = tuple(dict.fromkeys((*self._followed_epics, *references)))
        scoped = tuple(epic for epic in epics if epic not in self._followed_requested)
        if scoped:
            batch = scoped[:_FOLLOWED_BATCH_LIMIT]
            self._followed_requested.update(batch)
            job = _FollowedDetailsJob(self, connection, generation, batch)
        else:
            epic = self._focused_epic
            row = next((r for r in self._runtime.read_catalogue().rows if r.epic == epic), None)
            if (
                epic and epic not in self._individual_reads and _account_currency(connection)
                and row is not None and (row.cfd_terms is None or epic in self._retryable)
                and row.product_type in (ProductType.CASH_OR_DFB, ProductType.UNKNOWN)
            ):
                job = _FollowedDetailsJob(self, connection, generation, (epic,), selection=True)
            else:
                pairs = self._runtime.cfd_fx_requests(self._followed_epics, epic)
                for pair, candidate in pairs.items():
                    if candidate in self._individual_reads or (
                        not candidate and pair in self._fx_searched
                    ):
                        continue
                    job = _FollowedDetailsJob(
                        self, connection, generation, (candidate,) if candidate else (),
                        selection=True,
                    )
                    job.fx_only = True
                    job.fx_requested_pair = pair
                    self._runtime.record_cfd_fx_discovery(generation, connection, pair)
                    if not candidate:
                        job.fx_search = pair
                        self._fx_searched.add(pair)
                    break
                else:
                    return
        self._followed_job = job
        job.finished.connect(self._finish_followed_details, type=QtCore.Qt.QueuedConnection)
        job.start()

    def _finish_followed_details(self) -> None:
        job = self._followed_job
        assert job is not None
        self._followed_job = None
        if (
            not self._closing_followed and job.received_at is not None
            and self._runtime.active_ig_connection is job.connection
            and self._runtime.generation_id == job.generation
            and job.account_id == job.connection.current_account_id
            and job.session is getattr(job.connection.adapter, "session", None)
        ):
            self._individual_reads.update(job.individual_reads)
            self._retryable.difference_update(job.individual_reads)
            self._retryable.update(job.retryable)
            self._followed_blocked = job.blocked
            if job.fx_requested_pair and not job.details:
                self._runtime.record_cfd_fx_discovery(
                    job.generation, job.connection, job.fx_requested_pair, job.fx_blocker,
                )
            for epic in job.individual_reads.intersection(job.details):
                if not fx_pair(epic):
                    continue
                if not self._runtime.publish_cfd_fx_details(
                    job.generation, job.connection, job.details[epic],
                ):
                    self._retryable.add(epic)
                elif job.fx_only and job.fx_search:
                    # Invalidate the PRICE scope without adding the conversion
                    # instrument to the user's watchlist or Scanner.
                    self._runtime.update_catalogue(job.generation, lambda current: current)
            if not job.fx_only and (job.details or job.summaries):
                self._runtime.update_catalogue(
                    job.generation, lambda current: _merge_followed_details(current, job),
                )
        job.deleteLater()
        if self._closing_followed:
            self.followed_details_idle.emit()
        else:
            self._start_followed_details()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    @property
    def details_busy(self) -> bool:
        return self._details_thread is not None

    @QtCore.pyqtSlot(str)
    def search(self, query: str) -> None:
        normalized = query.strip()
        if self.busy:
            self.error.emit("catalogue.busy")
            return
        if self._runtime.active_ig_connection is None:
            self.error.emit("catalogue.not_connected")
            return
        if not 3 <= len(normalized) <= 100:
            self.error.emit("catalogue.invalid_query")
            return
        thread = QtCore.QThread(self)
        worker = _CatalogueSearchWorker(self._runtime, normalized)
        self._thread, self._worker = thread, worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.failed.connect(self.error)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_worker)
        self.busy_changed.emit(True)
        thread.start()

    @QtCore.pyqtSlot(object)
    def resolve_product_details(self, value: object) -> None:
        """Fetch one explicitly selected product's read-only metadata, never a bulk crawl."""

        if not isinstance(value, ProductRowVM):
            return
        if self.details_busy:
            self.error.emit("catalogue.details_busy")
            return
        if self._runtime.active_ig_connection is None:
            self.error.emit("catalogue.not_connected")
            return
        thread = QtCore.QThread(self)
        worker = _CatalogueDetailsWorker(self._runtime, value)
        self._details_thread, self._details_worker = thread, worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.failed.connect(self.error)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_details_worker)
        self.details_busy_changed.emit(True)
        thread.start()

    def load_cached_inventory(self, environment: IGEnvironment) -> bool:
        path = self._cache_path_provider(environment)
        try:
            results = read_discovery_report(path)
        except (OSError, ValueError):
            self.error.emit("catalogue.cache_invalid")
            return False
        by_epic = {
            product.epic: product
            for result in results
            for product in result.products
            if product.epic
        }
        if not by_epic:
            return False
        snapshot = build_catalogue_projection(
            generation_id=self._runtime.generation_id,
            query=None,
            products=tuple(by_epic.values()),
            generated_at_utc=datetime.fromtimestamp(path.stat().st_mtime, tz=UTC),
            error_count=sum(len(result.errors) for result in results),
            kind="inventory",
            source="local-discovery-cache",
        )
        return self._runtime.publish_catalogue(snapshot)

    @QtCore.pyqtSlot()
    def _clear_worker(self) -> None:
        self._thread = None
        self._worker = None
        self.busy_changed.emit(False)

    @QtCore.pyqtSlot()
    def _clear_details_worker(self) -> None:
        self._details_thread = None
        self._details_worker = None
        self.details_busy_changed.emit(False)


def default_discovery_cache_path(environment: IGEnvironment) -> Path:
    return Path.home() / ".trading_ig_assistant" / f"product_discovery_{environment.value}.json"


def _reported_status(details: MarketDetails) -> str | None:
    snapshot = details.raw.get("snapshot")
    status = snapshot.get("marketStatus") if isinstance(snapshot, dict) else None
    return status if isinstance(status, str) else None


def _merge_followed_details(current: CatalogueVM, job: _FollowedDetailsJob) -> CatalogueVM:
    assert job.received_at is not None
    service = ProductDiscoveryService(job.connection.adapter)
    for details in job.details.values():
        previous = next((row for row in current.rows if row.epic == details.epic), None)
        market_status = _reported_status(details)
        product = service.classify_product(
            MarketSummary(
                epic=details.epic,
                instrument_name=details.instrument_name or (previous.name if previous else ""),
                market_status=market_status,
            ),
            details,
        )
        addition = build_catalogue_projection(
            generation_id=job.generation, query=None, products=(product,),
            generated_at_utc=job.received_at, source=_DETAILS_SOURCE,
        )
        (row,) = addition.rows
        indicative = replace(
            row, provenance=replace(
                row.provenance, availability=Availability.STALE,
                reason_codes=("BROKER_SNAPSHOT", "NO_QUOTE_TIMESTAMP"),
            ),
        )
        if previous is None:
            current = merge_catalogue_snapshots(current, replace(addition, rows=(indicative,)))
        elif (
            previous.provenance.source != "ig-lightstreamer"
            and indicative.bid is not None and indicative.offer is not None
        ):
            current = replace(current, rows=tuple(
                replace(
                    item, bid=indicative.bid, offer=indicative.offer,
                    net_change=indicative.net_change, percent_change=indicative.percent_change,
                    provenance=indicative.provenance,
                ) if item.epic == details.epic else item
                for item in current.rows
            ))
        barrier = build_demo_barrier_observation(
            details, expected_epic=details.epic, direction=product.direction,
            received_at=job.received_at,
            account_ref=opaque_ig_account_ref(job.connection.current_account_id),
            environment=job.connection.environment,
        ) if job.connection.current_account_id else None
        existing_barrier = previous.demo_barrier if previous is not None else None
        current = merge_catalogue_product_details(
            current, product=product,
            demo_barrier=barrier if barrier is not None else existing_barrier,
            exact_product_identity=_has_exact_product_identity(details),
            account_currency=_account_currency(job.connection),
            environment=job.connection.environment,
            market_status=market_status, status_received_at_utc=job.received_at,
        ) or current
    if not job.summaries:
        return current
    summaries = build_catalogue_projection(
        generation_id=job.generation, query="",
        products=tuple(
            service.classify_product(summary, None) for summary in job.summaries.values()
        ),
        generated_at_utc=job.received_at,
    )
    indicative_rows = tuple(
        replace(
            row, status_provenance=None, provenance=replace(
                row.provenance, availability=Availability.STALE,
                reason_codes=("SUMMARY_ONLY", "BROKER_SNAPSHOT", "NO_QUOTE_TIMESTAMP"),
            ),
        )
        for row in summaries.rows
    )
    summary_by_epic = {row.epic: row for row in indicative_rows}
    refreshed = []
    for row in current.rows:
        summary = summary_by_epic.get(row.epic)
        if (
            summary is not None and row.bid is None and row.offer is None
            and row.provenance.source != "ig-lightstreamer"
            and summary.bid is not None and summary.offer is not None
        ):
            row = replace(
                row, bid=summary.bid, offer=summary.offer, net_change=summary.net_change,
                percent_change=summary.percent_change, provenance=summary.provenance,
            )
        refreshed.append(row)
    return merge_catalogue_snapshots(
        replace(current, rows=tuple(refreshed)), replace(summaries, rows=indicative_rows),
    )
