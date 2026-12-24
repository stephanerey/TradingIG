"""Thread-safe owner of immutable GUI read models.

It composes the read-only IG session owner and delegates the explicitly scoped
manual pilot sessions.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import RLock

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_CURRENCY,
    PILOT_EPIC,
    IGManualDemoAdapter,
    IGManualLiveAdapter,
)
from trading_ig_assistant.adapters.ig_rest import IGSession
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.account_projection import (
    build_account_header_projection,
    build_runtime_health_projection,
    merge_stream_account_metrics,
)
from trading_ig_assistant.app.projections.catalogue import (
    CatalogueVM,
    empty_catalogue_projection,
    mark_stream_rows_stale,
    merge_live_quote,
)
from trading_ig_assistant.app.projections.cfd_fx_quote import (
    EUR_USD_EPIC,
    FxScale,
    fx_pair,
    fx_scale,
)
from trading_ig_assistant.app.projections.dashboard import (
    DashboardVM,
    empty_dashboard_projection,
)
from trading_ig_assistant.app.projections.dashboard_projection import (
    merge_account_metrics_into_dashboard,
)
from trading_ig_assistant.app.projections.health import HealthServiceVM
from trading_ig_assistant.app.projections.macro import MacroVM, empty_macro_projection
from trading_ig_assistant.app.projections.optimization import (
    OptimizationReviewVM,
    empty_optimization_review,
)
from trading_ig_assistant.app.projections.paper_history import (
    PaperHistoryVM,
    empty_paper_history_projection,
)
from trading_ig_assistant.app.projections.scanner import ScannerVM
from trading_ig_assistant.app.projections.scanner_projection import (
    build_scanner_projection,
    empty_scanner_projection,
    merge_scanner_analysis,
    merge_scanner_candle_progress,
    merge_scanner_reference_quote,
)
from trading_ig_assistant.app.runtime.ig_session_runtime import (
    ActiveIGConnection,
    AdapterFactory,
    ReadOnlyIGSessionRuntime,
)
from trading_ig_assistant.domain.ai_context import MarketContextSnapshot
from trading_ig_assistant.domain.instruments import MarketDetails
from trading_ig_assistant.domain.market_data import AccountMetricsUpdate, Quote
from trading_ig_assistant.domain.products import ProductType
from trading_ig_assistant.services.ig_connection_service import IGConnectionRequest
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.scanner_runtime_batch_service import ScannerRuntimeBatchResult

SnapshotCallback = Callable[[object], None]


class RuntimeSubscription:
    def __init__(self, release: Callable[[], None]) -> None:
        self._release = release
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._release()


@dataclass(frozen=True, repr=False)
class _ContractPrice:
    owner: ActiveIGConnection
    session: IGSession | None
    account_id: str
    environment: IGEnvironment
    currency: str | None
    expiry: str | None
    quote: DemoQuote

    def belongs_to(self, connection: ActiveIGConnection) -> bool:
        return (
            self.owner is connection and self.environment is connection.environment
            and self.account_id == connection.current_account_id
            and self.session is getattr(connection.adapter, "session", None)
            and (self.session is None or self.session.current_account_id == self.account_id)
        )


@dataclass(repr=False)
class _FxEvidence:
    owner: ActiveIGConnection
    session: IGSession
    environment: IGEnvironment
    account_currency: str
    scale: FxScale
    quote: DemoQuote | None = None
    blocker: str = "CFD_FX_QUOTE_MISSING"

    def belongs_to(self, connection: ActiveIGConnection) -> bool:
        return (
            self.owner is connection and self.session is connection.adapter.session
            and self.environment is connection.environment
            and self.session.current_account_id == connection.current_account_id
            and self.account_currency == _cfd_currency(connection)
        )


def _demo_fx_delay_omitted(evidence: _FxEvidence, quote: Quote) -> bool:
    # On the decimal DEMO EUR/USD item, PRICE emits DELAY=null even on live
    # updates. Its exact REST profile already requires delayTime=0. Require a
    # dealing USD tick as well. Timestamp, freshness and scale are checked below.
    return (
        evidence.environment is IGEnvironment.DEMO
        and evidence.account_currency == "EUR"
        and evidence.scale.demo_decimal_eur_usd
        and quote.epic == EUR_USD_EPIC
        and quote.raw.get("DELAY") is None
        and quote.raw.get("MARKET_DELAY") is None
        and quote.raw.get("CURRENCY0") == "USD"
        and str(quote.raw.get("DLG_FLAG")).strip() == "DEAL"
    )


def _cfd_currency(connection: ActiveIGConnection) -> str | None:
    matches = [
        item for item in connection.accounts
        if item.account_id == connection.current_account_id and item.account_type == "CFD"
    ]
    return matches[0].currency if len(matches) == 1 else None


class TradingRuntime:
    """Own current read projections and reject stale runtime generations."""

    def __init__(
        self,
        *,
        now_provider: Callable[[], datetime] | None = None,
        ig_adapter_factory: AdapterFactory | None = None,
        manual_live_enabled: bool = False,
    ) -> None:
        self._now_provider = now_provider or (lambda: datetime.now(UTC))
        self._generation_id = 0
        self._lock = RLock()
        self._subscribers: dict[str, list[SnapshotCallback]] = {
            "account_header": [],
            "catalogue": [],
            "dashboard": [],
            "health": [],
            "macro": [],
            "optimization": [],
            "paper_history": [],
            "scanner": [],
        }
        self._account_header = self._empty_account_header()
        self._catalogue = self._empty_catalogue()
        self._manual_demo_quote: DemoQuote | None = None
        self._manual_live_quote: tuple[ActiveIGConnection, str, DemoQuote] | None = None
        self._scanner_cfd_quotes: dict[str, _ContractPrice] = {}
        self._fx: dict[str, _FxEvidence] = {}
        self._fx_discovery: dict[
            tuple[str, str], tuple[ActiveIGConnection, IGSession, str]
        ] = {}
        self._dashboard = self._empty_dashboard()
        self._health: tuple[HealthServiceVM, ...] = ()
        self._macro = self._empty_macro()
        self._market_context: MarketContextSnapshot | None = None
        self._optimization = self._empty_optimization()
        self._paper_history = self._empty_paper_history()
        self._scanner = self._empty_scanner()
        self._ig_session = ReadOnlyIGSessionRuntime(
            ig_adapter_factory, manual_live_enabled=manual_live_enabled
        )

    @property
    def manual_live_enabled(self) -> bool:
        return self._ig_session.manual_live_enabled

    @property
    def active_ig_connection(self) -> ActiveIGConnection | None:
        return self._ig_session.active_connection

    def connect_ig_read_only(self, request: IGConnectionRequest) -> ActiveIGConnection:
        return self._ig_session.connect(request)

    def switch_ig_account(self, account_id: str) -> ActiveIGConnection:
        return self._ig_session.switch_account(account_id)

    def disconnect_ig(self) -> None:
        self._ig_session.disconnect()

    def manual_demo_session(
        self, expected: ActiveIGConnection, account_id: str
    ) -> AbstractContextManager[IGManualDemoAdapter]:
        return self._ig_session.manual_demo_session(expected, account_id)

    def manual_live_session(
        self, expected: ActiveIGConnection, account_id: str
    ) -> AbstractContextManager[IGManualLiveAdapter]:
        return self._ig_session.manual_live_session(expected, account_id)

    def replace_ig_connection_for_legacy_migration(
        self,
        connection: ActiveIGConnection | None,
    ) -> None:
        self._ig_session.replace_for_legacy_migration(connection)

    @property
    def generation_id(self) -> int:
        with self._lock:
            return self._generation_id

    def begin_generation(self) -> int:
        with self._lock:
            self._generation_id += 1
            self._account_header = self._empty_account_header()
            self._catalogue = self._empty_catalogue()
            self._manual_demo_quote = None
            self._manual_live_quote = None
            self._scanner_cfd_quotes.clear()
            self._fx.clear()
            self._fx_discovery.clear()
            self._dashboard = self._empty_dashboard()
            self._health = ()
            self._macro = self._empty_macro()
            self._market_context = None
            self._optimization = self._empty_optimization()
            self._paper_history = self._empty_paper_history()
            self._scanner = self._empty_scanner()
            generation_id = self._generation_id
        self._notify("account_header", self._account_header)
        self._notify("catalogue", self._catalogue)
        self._notify("dashboard", self._dashboard)
        self._notify("health", self._health)
        self._notify("macro", self._macro)
        self._notify("optimization", self._optimization)
        self._notify("paper_history", self._paper_history)
        self._notify("scanner", self._scanner)
        return generation_id

    def read_account_header(self) -> AccountHeaderVM:
        with self._lock:
            return self._account_header

    def refresh_demo_account(
        self, generation_id: int, expected: ActiveIGConnection, account_id: str,
    ) -> bool:
        """Read a quiet DEMO account on the session worker, never on a GUI callback."""

        def matches(header: AccountHeaderVM) -> bool:
            return (
                self._generation_id == generation_id == header.generation_id
                and self.active_ig_connection is expected
                and expected.environment is IGEnvironment.DEMO
                and header.ig_environment == IGEnvironment.DEMO.value
                and header.account_id == expected.current_account_id == account_id
                and header.product_account_type == "CFD"
                and _cfd_currency(expected) == "EUR"
                and header.ig_rest_status == "connected"
                and header.ig_stream_status == "live"
            )

        with self._lock:
            original = self._account_header
            if not matches(original):
                return False
        # Pin the authenticated DEMO session for this single GET. No projection
        # lock is held during the request. A concurrent ACCOUNT tick takes priority.
        with self.manual_demo_session(expected, account_id) as broker:
            started = self._now_provider()
            rows = [a for a in broker.accounts() if a.account_id == account_id]
            received = self._now_provider()
            if len(rows) != 1 or not timedelta(0) <= received - started < timedelta(minutes=1):
                return False
            account = rows[0]
            if (
                account.account_type != "CFD" or account.currency != "EUR"
                or account.raw.get("status") != "ENABLED"
                or None in (account.balance, account.profit_loss, account.available)
            ):
                return False
            fresh = build_account_header_projection(
                generation_id=generation_id,
                account=account,
                environment=original.ig_environment,
                execution_mode=original.execution_mode,
                open_positions_count=original.open_positions_count,
                rest_status=original.ig_rest_status,
                stream_status=original.ig_stream_status,
                ai_status=original.ai_status,
                generated_at_utc=received,
            )
            balance, latent = fresh.account_balance, fresh.account_profit_loss
            if not balance or not latent or balance.value is None or latent.value is None:
                return False
            # Derive from the same complete response, never from available margin.
            equity = replace(
                balance, value=balance.value + latent.value,
                provenance=replace(
                    balance.provenance, reason_codes=("IG_ACCOUNT_BALANCE_PLUS_PNL_REST",),
                ),
            )
            with self._lock:
                current = self._account_header
                fields = ("equity", "available_funds", "account_balance", "account_profit_loss",
                          "margin_deposit")
                if not matches(current) or any(
                    getattr(current, key) is not getattr(original, key) for key in fields
                ):
                    return False
                header = replace(
                    current, equity=equity, available_funds=fresh.available_funds,
                    account_balance=balance, account_profit_loss=latent,
                    margin_deposit=fresh.margin_deposit,
                    generated_at_utc=max(received, current.generated_at_utc),
                )
                dashboard = merge_account_metrics_into_dashboard(self._dashboard, header)
                self._account_header = header
                self._dashboard = dashboard
        self._notify("account_header", header)
        self._notify("dashboard", dashboard)
        return True

    def read_health(self) -> tuple[HealthServiceVM, ...]:
        with self._lock:
            return self._health

    def read_dashboard(self) -> DashboardVM:
        with self._lock:
            return self._dashboard

    def read_paper_history(self) -> PaperHistoryVM:
        with self._lock:
            return self._paper_history

    def read_macro(self) -> MacroVM:
        with self._lock:
            return self._macro

    def read_market_context(self) -> MarketContextSnapshot | None:
        """Return the latest immutable advisory context for scanner projection."""

        with self._lock:
            return self._market_context

    def read_optimization(self) -> OptimizationReviewVM:
        with self._lock:
            return self._optimization

    def read_catalogue(self) -> CatalogueVM:
        with self._lock:
            return self._catalogue

    def read_manual_demo_quote(self, generation_id: int) -> DemoQuote | None:
        with self._lock:
            return self._manual_demo_quote if generation_id == self._generation_id else None

    def publish_manual_demo_price(
        self, generation_id: int, quote: Quote, received_at_utc: datetime
    ) -> None:
        """Keep exact top-of-book PRICE observations for the active DEMO generation."""

        if quote.epic != PILOT_EPIC:
            return
        with self._lock:
            if generation_id == self._generation_id:
                self._manual_demo_quote = _manual_price_evidence(quote, received_at_utc)

    def read_manual_live_quote(self, generation_id: int) -> DemoQuote | None:
        connection = self.active_ig_connection
        with self._lock:
            if generation_id != self._generation_id or self._manual_live_quote is None:
                return None
            owner, account_id, evidence = self._manual_live_quote
            if (
                connection is owner
                and connection.environment is IGEnvironment.LIVE
                and connection.current_account_id == account_id
            ):
                return evidence
            return None

    def publish_manual_live_price(
        self, generation_id: int, quote: Quote, received_at_utc: datetime, *,
        expected: ActiveIGConnection | None = None,
    ) -> None:
        connection = self.active_ig_connection
        if (
            not self.manual_live_enabled or quote.epic != PILOT_EPIC or connection is None
            or (expected is not None and connection is not expected)
            or connection.environment is not IGEnvironment.LIVE
            or not connection.current_account_id
        ):
            return
        account_id = connection.current_account_id
        evidence = _manual_price_evidence(quote, received_at_utc)
        with self._lock:
            if generation_id == self._generation_id:
                self._manual_live_quote = (connection, account_id, evidence) if evidence else None

    def read_scanner(self) -> ScannerVM:
        with self._lock:
            return self._scanner

    def cfd_fx_requests(
        self, followed: tuple[str, ...], focused: str,
    ) -> dict[tuple[str, str], str | None]:
        """Resolve only required direct pairs. An EPIC is a candidate until verified by IG."""
        with self._lock:
            connection = self.active_ig_connection
            if connection is None or not (account := _cfd_currency(connection)):
                return {}
            wanted = dict.fromkeys((focused, *followed))
            denominations = {}
            for row in self._catalogue.rows:
                if row.epic not in wanted or row.product_type != ProductType.CASH_OR_DFB:
                    continue
                # Resolve the FX feed independently of the contract price unit.
                # This enables discovery only. Execution still requires verified terms.
                currency = row.cfd_terms.currency if row.cfd_terms else (
                    row.fx_lookup_currency if row.exact_identity else None
                )
                if currency and currency != account:
                    denominations[row.epic] = currency
            if not denominations:
                return {}
            known = {frozenset(("EUR", "USD")): EUR_USD_EPIC}
            for epic, evidence in self._fx.items():
                if evidence.belongs_to(connection):
                    known[frozenset((evidence.scale.base, evidence.scale.counter))] = epic
            for row in self._catalogue.rows:
                if pair := fx_pair(row.epic):
                    known.setdefault(frozenset(pair), row.epic)
            return {
                (account, native): known.get(frozenset((account, native)))
                for epic in wanted if (native := denominations.get(epic))
            }

    def record_cfd_fx_discovery(
        self, generation_id: int, expected: ActiveIGConnection, pair: tuple[str, str],
        blocker: str = "CFD_FX_QUOTE_MISSING",
    ) -> None:
        """Track the bounded catalogue request, separately from certified FX evidence."""
        with self._lock:
            session = getattr(expected.adapter, "session", None)
            if (
                generation_id == self._generation_id and self.active_ig_connection is expected
                and session is not None
                and session.current_account_id == expected.current_account_id
                and pair[0] == _cfd_currency(expected)
                and blocker in ("CFD_FX_QUOTE_MISSING", "CFD_FX_PAIR_NOT_FOUND",
                                "CFD_FX_INCOMPATIBLE")
            ):
                self._fx_discovery[pair] = (expected, session, blocker)

    def publish_cfd_fx_details(
        self, generation_id: int, expected: ActiveIGConnection, details: MarketDetails,
    ) -> bool:
        """Register the dealer's pair and units. REST prices never become conversion quotes."""
        with self._lock:
            if generation_id != self._generation_id or self.active_ig_connection is not expected:
                return False
            self._fx.pop(details.epic, None)
            session = getattr(expected.adapter, "session", None)
            currency = _cfd_currency(expected)
            scale = fx_scale(details, environment=expected.environment)
            pair = fx_pair(details.epic)
            if scale is None and pair and currency in pair:
                selected = pair if currency == pair[0] else pair[::-1]
                self.record_cfd_fx_discovery(
                    generation_id, expected, selected, "CFD_FX_INCOMPATIBLE",
                )
            if (
                scale is not None and session is not None and expected.current_account_id
                and session.current_account_id == expected.current_account_id
                and currency in (scale.base, scale.counter)
            ):
                # Keep one verified stream per pair. A replacement must
                # receive its own PRICE tick before any amount is converted.
                for epic, evidence in tuple(self._fx.items()):
                    if {evidence.scale.base, evidence.scale.counter} == {scale.base, scale.counter}:
                        del self._fx[epic]
                self._fx[details.epic] = _FxEvidence(
                    expected, session, expected.environment, currency, scale,
                )
                return True
            return False

    def publish_cfd_fx_price(
        self, generation_id: int, expected: ActiveIGConnection, quote: Quote,
        received_at_utc: datetime,
    ) -> None:
        with self._lock:
            evidence = self._fx.get(quote.epic)
            if (
                generation_id != self._generation_id
                or self.active_ig_connection is not expected or evidence is None
                or not evidence.belongs_to(expected)
            ):
                return
            price = _manual_price_evidence(quote, received_at_utc, currency=evidence.scale.counter)
            if (
                price is None
                or (quote.delayed is not False and not _demo_fx_delay_omitted(evidence, quote))
                or any(
                    state is not None
                    # IG PRICE uses a padded DEAL flag, REST uses TRADEABLE.
                    and str(state).strip().upper() not in ("", "DEAL", "TRADEABLE", "OPEN")
                    for state in (quote.market_state, quote.raw.get("DLG_FLAG"))
                )
            ):
                evidence.quote = None
                evidence.blocker = "CFD_FX_INCOMPATIBLE"
            elif price.spread_at(received_at_utc) is None:
                evidence.quote = None
                evidence.blocker = (
                    "CFD_FX_QUOTE_STALE" if price.observed_at_utc < received_at_utc
                    and replace(price, received_at_utc=price.observed_at_utc).spread_at(
                        price.observed_at_utc,
                    ) is not None else "CFD_FX_INCOMPATIBLE"
                )
            elif evidence.quote is None or price.observed_at_utc >= evidence.quote.observed_at_utc:
                evidence.quote = evidence.scale.normalized(price)
                evidence.blocker = (
                    "CFD_FX_INCOMPATIBLE" if evidence.quote is None else "CFD_FX_QUOTE_MISSING"
                )

    def cfd_fx_blocker(
        self, generation_id: int, expected: ActiveIGConnection,
        account_currency: str, contract_currency: str,
    ) -> str | None:
        """Explain a missing rate without weakening the fresh PRICE requirement."""
        with self._lock:
            if generation_id != self._generation_id or self.active_ig_connection is not expected:
                return "CFD_FX_INCOMPATIBLE"
            if account_currency != _cfd_currency(expected):
                return "CFD_FX_INCOMPATIBLE"
            if account_currency == contract_currency:
                return None
            pair = (account_currency, contract_currency)
            for item in self._fx.values():
                if item.belongs_to(expected) and {item.scale.base, item.scale.counter} == set(pair):
                    if item.account_currency != account_currency:
                        return "CFD_FX_INCOMPATIBLE"
                    if item.quote is None:
                        return item.blocker
                    if item.quote.spread_at(self._now_provider()) is None:
                        return "CFD_FX_QUOTE_STALE"
                    if self._account_header.ig_stream_status != "live":
                        return "CFD_FX_QUOTE_MISSING"
                    return None
            record = self._fx_discovery.get(pair)
            if record and record[0] is expected and record[1] is expected.adapter.session:
                return record[2]
            return "CFD_FX_NOT_REQUESTED"

    def read_cfd_fx_quote(
        self, generation_id: int, expected: ActiveIGConnection,
        account_currency: str, contract_currency: str,
    ) -> DemoQuote | None:
        """Return units of contract currency for one unit of account currency."""
        with self._lock:
            evidence = next((
                item for item in self._fx.values() if item.belongs_to(expected)
                and {item.scale.base, item.scale.counter} == {account_currency, contract_currency}
            ), None)
            if (
                generation_id != self._generation_id or self.active_ig_connection is not expected
                or self._account_header.ig_stream_status != "live" or evidence is None
                or not evidence.belongs_to(expected)
                or account_currency != evidence.account_currency
                or evidence.quote is None or evidence.quote.spread_at(self._now_provider()) is None
            ):
                return None
            quote = evidence.quote
            if account_currency == evidence.scale.base:
                return quote
            return replace(quote, bid=1 / quote.offer, offer=1 / quote.bid)

    def read_position_quote(
        self, generation_id: int, expected: ActiveIGConnection, epic: str, currency: str,
        expiry: str,
    ) -> DemoQuote | None:
        """Display only, for one broker position. Never substitute a reference market."""
        with self._lock:
            price = self._scanner_cfd_quotes.get(epic)
            if (
                generation_id != self._generation_id or self.active_ig_connection is not expected
                or self._account_header.ig_stream_status != "live" or price is None
                or not price.belongs_to(expected) or not currency or not expiry
                or price.currency not in (None, currency) or price.expiry != expiry
            ):
                return None
            return price.quote

    def read_scanner_cfd_quote(
        self, generation_id: int, expected: ActiveIGConnection, epic: str, currency: str,
    ) -> DemoQuote | None:
        # Scanner contracts are independently verified again by their execution adapter.
        return self._contract_price(generation_id, expected, epic, currency, manual=False)

    def read_manual_cfd_quote(
        self, generation_id: int, expected: ActiveIGConnection, epic: str, currency: str,
    ) -> DemoQuote | None:
        """Read a fresh two-sided PRICE for the exact contract shown in the ticket."""
        return self._contract_price(generation_id, expected, epic, currency, manual=True)

    def _contract_price(
        self, generation_id: int, expected: ActiveIGConnection, epic: str, currency: str,
        *, manual: bool,
    ) -> DemoQuote | None:
        with self._lock:
            price = self._scanner_cfd_quotes.get(epic)
            if (
                generation_id != self._generation_id or self.active_ig_connection is not expected
                or self._account_header.ig_stream_status != "live" or price is None
                or not price.belongs_to(expected) or not currency
                or price.currency not in (None, currency)
            ):
                return None
            row = next((item for item in self._catalogue.rows if item.epic == epic), None)
            if (
                row is None or row.product_type != ProductType.CASH_OR_DFB
                or price.expiry != row.expiry or row.currency not in (None, currency)
            ):
                return None
            terms = row.cfd_terms
            if terms is not None and (
                terms.epic != epic or terms.currency != currency or terms.expiry != row.expiry
            ):
                return None
            if manual and (
                not row.exact_identity or terms is None or price.session is None
                or price.quote.spread_at(self._now_provider()) is None
            ):
                return None
            return price.quote

    def publish_account_header(self, snapshot: AccountHeaderVM) -> bool:
        with self._lock:
            if snapshot.generation_id != self._generation_id:
                return False
            self._account_header = snapshot
        self._notify("account_header", snapshot)
        return True

    def publish_dashboard(self, snapshot: DashboardVM) -> bool:
        with self._lock:
            if snapshot.generation_id != self._generation_id:
                return False
            self._dashboard = snapshot
        self._notify("dashboard", snapshot)
        return True

    def publish_paper_history(self, snapshot: PaperHistoryVM) -> bool:
        with self._lock:
            if snapshot.generation_id != self._generation_id:
                return False
            self._paper_history = snapshot
        self._notify("paper_history", snapshot)
        return True

    def publish_macro(self, snapshot: MacroVM) -> bool:
        with self._lock:
            if snapshot.generation_id != self._generation_id:
                return False
            self._macro = snapshot
        self._notify("macro", snapshot)
        return True

    def publish_market_context(
        self,
        *,
        generation_id: int,
        snapshot: MarketContextSnapshot | None,
    ) -> bool:
        """Publish advisory context without exposing a broker command surface."""

        with self._lock:
            if generation_id != self._generation_id:
                return False
            self._market_context = snapshot
        return True

    def publish_optimization(self, snapshot: OptimizationReviewVM) -> bool:
        with self._lock:
            if snapshot.generation_id != self._generation_id:
                return False
            self._optimization = snapshot
        self._notify("optimization", snapshot)
        return True

    def publish_catalogue(self, snapshot: CatalogueVM) -> bool:
        return self.update_catalogue(snapshot.generation_id, lambda _current: snapshot)

    def update_catalogue(
        self, generation_id: int, transform: Callable[[CatalogueVM], CatalogueVM | None],
    ) -> bool:
        """Merge a scoped catalogue update without losing intervening quote updates."""
        with self._lock:
            if generation_id != self._generation_id:
                return False
            snapshot = transform(self._catalogue)
            if snapshot is None or snapshot.generation_id != generation_id:
                return False
            self._catalogue = snapshot
            scanner = build_scanner_projection(
                generation_id=self._generation_id,
                catalogue=snapshot,
                generated_at_utc=snapshot.generated_at_utc,
                previous=self._scanner,
            )
            self._scanner = scanner
        self._notify("catalogue", snapshot)
        self._notify("scanner", scanner)
        return True

    def publish_live_catalogue_quote(
        self,
        *,
        generation_id: int,
        quote: Quote,
        received_at_utc: datetime,
        expected: ActiveIGConnection | None = None,
    ) -> bool:
        with self._lock:
            connection = self.active_ig_connection
            if generation_id != self._generation_id or (
                expected is not None and connection is not expected
            ):
                return False
            snapshot = merge_live_quote(
                self._catalogue,
                quote=quote,
                received_at_utc=received_at_utc,
            )
            if snapshot is None:
                return False
            if connection is not None and connection.current_account_id:
                evidence = _manual_price_evidence(quote, received_at_utc, currency=None)
                previous = self._scanner_cfd_quotes.get(quote.epic)
                raw_currency = quote.raw.get("CURRENCY0")
                if evidence is None or (
                    raw_currency is not None and not isinstance(raw_currency, str)
                ):
                    # Catalogue rows merge partial fields for display. Execution must
                    # never pair a new bid with an ask retained from an older update.
                    self._scanner_cfd_quotes.pop(quote.epic, None)
                elif (
                    previous is None or not previous.belongs_to(connection)
                    or evidence.observed_at_utc >= previous.quote.observed_at_utc
                ):
                    row = next(item for item in snapshot.rows if item.epic == quote.epic)
                    self._scanner_cfd_quotes[quote.epic] = _ContractPrice(
                        connection, getattr(connection.adapter, "session", None),
                        connection.current_account_id, connection.environment,
                        (raw_currency or "").strip() or None, row.expiry, evidence,
                    )
            self._catalogue = snapshot
            scanner = build_scanner_projection(
                generation_id=generation_id,
                catalogue=snapshot,
                generated_at_utc=received_at_utc,
                previous=self._scanner,
            )
            self._scanner = scanner
        self._notify("catalogue", snapshot)
        self._notify("scanner", scanner)
        return True

    def publish_scanner_candle_progress(
        self,
        *,
        generation_id: int,
        reference_epic: str,
        observed_candles: int,
        required_candles: int,
        generated_at_utc: datetime,
    ) -> bool:
        with self._lock:
            if generation_id != self._generation_id:
                return False
            scanner = merge_scanner_candle_progress(
                self._scanner,
                reference_epic=reference_epic,
                observed_candles=observed_candles,
                required_candles=required_candles,
                generated_at_utc=generated_at_utc,
            )
            if scanner is None:
                return True
            self._scanner = scanner
        self._notify("scanner", scanner)
        return True

    def publish_scanner_reference_quote(
        self,
        *,
        generation_id: int,
        quote: Quote,
        received_at_utc: datetime,
    ) -> bool:
        with self._lock:
            if generation_id != self._generation_id:
                return False
            scanner = merge_scanner_reference_quote(
                self._scanner,
                quote=quote,
                received_at_utc=received_at_utc,
            )
            if scanner is None:
                return False
            self._scanner = scanner
        self._notify("scanner", scanner)
        return True

    def publish_scanner_analysis(
        self,
        *,
        generation_id: int,
        result: ScannerRuntimeBatchResult,
        binding_registry: IGProductMarketBindingRegistry,
        generated_at_utc: datetime,
        update_market_rows: bool = True,
    ) -> bool:
        with self._lock:
            if generation_id != self._generation_id:
                return False
            scanner = merge_scanner_analysis(
                self._scanner,
                result=result,
                binding_registry=binding_registry,
                generated_at_utc=generated_at_utc,
                catalogue=self._catalogue,
                update_market_rows=update_market_rows,
            )
            self._scanner = scanner
        self._notify("scanner", scanner)
        return True

    def publish_account_metrics_update(
        self,
        *,
        generation_id: int,
        update: AccountMetricsUpdate,
        received_at_utc: datetime,
    ) -> bool:
        with self._lock:
            if generation_id != self._generation_id:
                return False
            try:
                header = merge_stream_account_metrics(
                    self._account_header,
                    update,
                    received_at_utc=received_at_utc,
                )
            except ValueError:
                return False
            dashboard = merge_account_metrics_into_dashboard(self._dashboard, header)
            health = _merge_health(
                self._health,
                build_runtime_health_projection(
                    generation_id=generation_id,
                    rest_status=header.ig_rest_status,
                    stream_status="live",
                    ai_status=header.ai_status,
                    observed_at_utc=received_at_utc,
                ),
            )
            self._account_header = header
            self._dashboard = dashboard
            self._health = health
        self._notify("account_header", header)
        self._notify("dashboard", dashboard)
        self._notify("health", health)
        return True

    def publish_ai_status(
        self,
        *,
        generation_id: int,
        status: str,
        observed_at_utc: datetime,
    ) -> bool:
        """Update the header's observed AI lifecycle without changing account data."""

        if status not in {"not_configured", "configured", "running", "ready", "stale"}:
            raise ValueError("unsupported AI runtime status")
        with self._lock:
            if generation_id != self._generation_id:
                return False
            header = replace(
                self._account_header,
                ai_status=status,
                generated_at_utc=observed_at_utc,
            )
            self._account_header = header
        self._notify("account_header", header)
        return True

    def mark_catalogue_stream_stale(
        self,
        *,
        generation_id: int,
        epics: frozenset[str],
        received_at_utc: datetime,
        reason_code: str,
    ) -> bool:
        if not epics:
            return True
        with self._lock:
            if generation_id != self._generation_id:
                return False
            for epic in self._fx.keys() & epics:
                self._fx[epic].quote = None
                self._fx[epic].blocker = "CFD_FX_QUOTE_STALE"
            for epic in epics:
                self._scanner_cfd_quotes.pop(epic, None)
            snapshot = mark_stream_rows_stale(
                self._catalogue,
                epics=epics,
                received_at_utc=received_at_utc,
                reason_code=reason_code,
            )
            if snapshot is None:
                return True
            self._catalogue = snapshot
            scanner = build_scanner_projection(
                generation_id=generation_id,
                catalogue=snapshot,
                generated_at_utc=received_at_utc,
                previous=self._scanner,
            )
            self._scanner = scanner
        self._notify("catalogue", snapshot)
        self._notify("scanner", scanner)
        return True

    def publish_stream_status(
        self,
        *,
        generation_id: int,
        status: str,
        observed_at_utc: datetime,
    ) -> bool:
        with self._lock:
            if generation_id != self._generation_id:
                return False
            if status != "live":
                self._manual_demo_quote = None
                self._manual_live_quote = None
                self._scanner_cfd_quotes.clear()
                for evidence in self._fx.values():
                    evidence.quote = None
            header = replace(
                self._account_header,
                ig_stream_status=status,
                generated_at_utc=observed_at_utc,
            )
            health = _merge_health(
                self._health,
                build_runtime_health_projection(
                    generation_id=generation_id,
                    rest_status=header.ig_rest_status,
                    stream_status=status,
                    ai_status=header.ai_status,
                    observed_at_utc=observed_at_utc,
                ),
            )
            self._account_header = header
            self._health = health
        self._notify("account_header", header)
        self._notify("health", health)
        return True

    def publish_health(
        self,
        snapshots: tuple[HealthServiceVM, ...],
        *,
        generation_id: int,
    ) -> bool:
        if any(snapshot.generation_id != generation_id for snapshot in snapshots):
            raise ValueError("health snapshots must share the published generation")
        with self._lock:
            if generation_id != self._generation_id:
                return False
            merged = _merge_health(self._health, snapshots)
            self._health = merged
        self._notify("health", merged)
        return True

    def publish_health_service(self, snapshot: HealthServiceVM) -> bool:
        """Upsert one observed service without discarding unrelated health state."""

        with self._lock:
            if snapshot.generation_id != self._generation_id:
                return False
            merged = _merge_health(self._health, (snapshot,))
            self._health = merged
        self._notify("health", merged)
        return True

    def subscribe(self, kind: str, callback: SnapshotCallback) -> RuntimeSubscription:
        with self._lock:
            if kind not in self._subscribers:
                raise ValueError(f"unsupported runtime subscription kind: {kind}")
            self._subscribers[kind].append(callback)

        def release() -> None:
            with self._lock:
                subscribers = self._subscribers[kind]
                if callback in subscribers:
                    subscribers.remove(callback)

        return RuntimeSubscription(release)

    def _notify(self, kind: str, snapshot: object) -> None:
        with self._lock:
            callbacks = tuple(self._subscribers[kind])
        for callback in callbacks:
            callback(snapshot)

    def _empty_account_header(self) -> AccountHeaderVM:
        return AccountHeaderVM(
            generation_id=self._generation_id,
            account_id=None,
            ig_environment=None,
            product_account_type=None,
            execution_mode="ANALYSIS",
            equity=None,
            available_funds=None,
            day_pnl=None,
            week_pnl=None,
            month_pnl=None,
            open_positions_count=None,
            ig_rest_status="disconnected",
            ig_stream_status="disconnected",
            ai_status="not_configured",
            generated_at_utc=self._now_provider(),
        )

    def _empty_dashboard(self) -> DashboardVM:
        return empty_dashboard_projection(self._generation_id, self._now_provider())

    def _empty_catalogue(self) -> CatalogueVM:
        return empty_catalogue_projection(self._generation_id, self._now_provider())

    def _empty_scanner(self) -> ScannerVM:
        return empty_scanner_projection(self._generation_id, self._now_provider())

    def _empty_paper_history(self) -> PaperHistoryVM:
        return empty_paper_history_projection(self._generation_id, self._now_provider())

    def _empty_macro(self) -> MacroVM:
        return empty_macro_projection(self._generation_id, self._now_provider())

    def _empty_optimization(self) -> OptimizationReviewVM:
        return empty_optimization_review(self._generation_id, self._now_provider())


def _merge_health(
    existing: tuple[HealthServiceVM, ...],
    updates: tuple[HealthServiceVM, ...],
) -> tuple[HealthServiceVM, ...]:
    """Keep stable service ordering while replacing only observed service IDs."""

    update_by_id = {snapshot.service_id: snapshot for snapshot in updates}
    merged = tuple(
        update_by_id.pop(snapshot.service_id, snapshot) for snapshot in existing
    )
    return (*merged, *update_by_id.values())


def _manual_price_evidence(
    quote: Quote, received_at_utc: datetime, *, currency: str | None = PILOT_CURRENCY,
) -> DemoQuote | None:
    # Exact PRICE ticks can omit DELAY. The execution preflight separately checks
    # the zero-delay market snapshot and the age of the server timestamp.
    delay_is_acceptable = all(
        value is None or str(value).strip().lower() in {"", "0", "false"}
        for value in (quote.raw.get("DELAY"), quote.raw.get("MARKET_DELAY"))
    )
    if (
        not quote.snapshot and delay_is_acceptable
        and (
            currency is None or quote.raw.get("CURRENCY0") is None
            or str(quote.raw.get("CURRENCY0")).strip() in ("", currency)
        )
        and quote.timestamp_ms is not None and quote.timestamp_ms >= 100_000_000_000
        and quote.bid is not None and quote.offer is not None
        and (observed_at := _timestamp_from_epoch_ms(quote.timestamp_ms)) is not None
    ):
        return DemoQuote(
            Decimal(str(quote.bid)), Decimal(str(quote.offer)), observed_at, received_at_utc
        )
    return None


def _timestamp_from_epoch_ms(value: int) -> datetime | None:
    try:
        return datetime.fromtimestamp(value / 1_000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
