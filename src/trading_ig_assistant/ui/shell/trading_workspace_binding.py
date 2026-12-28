"""Connections between the compact workspace and the existing V2 snapshots."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerVM
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    DEMO_ASSISTED_NEWS_PROVENANCE,
    DemoAssistedNews,
    automatic_news_scope,
    demo_news_by_market,
    demo_news_scope,
)
from trading_ig_assistant.app.projections.scanner_observation import project_scanner_observations
from trading_ig_assistant.app.projections.trading_market_brief import (
    TradingMarketNote,
    project_trading_market_brief,
)
from trading_ig_assistant.app.qt_market_watch_controller import (
    AutomaticMarketNewsResult,
    MarketWatchController,
)
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import (
    INITIAL_IG_REFERENCE_EPICS,
    IGDisplayReference,
    resolve_ig_display_reference,
)
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    TradingMode,
    TradingPreferences,
)
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.trading_workflow import WorkspaceLedger
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.demo_review import card, ticket_text
from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow, TradingWorkspace
from trading_ig_assistant.ui.pages.trading_workspace_presenter import (
    open_position_rows,
    render_scanner_readiness,
    render_workflow,
    workflow_status,
)
from trading_ig_assistant.utils.money import format_money
from trading_ig_assistant.utils.redaction import mask_identifier

_PARIS = ZoneInfo("Europe/Paris")
_REFERENCE_EPICS = dict(INITIAL_IG_REFERENCE_EPICS)
_REFERENCE_PRICE_MAX_AGE = timedelta(days=7)
_HORIZON_LABELS = {
    SentimentHorizon.INTRADAY: "6 h",
    SentimentHorizon.DAY: "24 h",
    SentimentHorizon.WEEK: "7 j",
}


class TradingWorkspaceBinding(QtCore.QObject):
    def __init__(
        self, workspace: TradingWorkspace, controller: TradingWorkspaceController,
        runtime: TradingRuntime, config: AppConfig, language: LanguageManager,
        *, watch: MarketWatchController | None, save: Callable[[TradingPreferences], None],
        set_scanner_news: Callable[[tuple[AutomaticMarketNewsResult, ...]], None] | None = None,
    ) -> None:
        super().__init__(workspace)
        self.workspace = workspace
        self.controller = controller
        self.runtime = runtime
        self.config = config
        self.language = language
        self.watch = watch
        self.save = save
        self._set_scanner_news = set_scanner_news
        self._watched: MarketWatchSnapshot | None = None
        self._followed: tuple[str, ...] = ()
        self._account_scope = ""
        self._automatic_news_scope = ""
        self._ai: dict[CanonicalUnderlyingId, AutomaticMarketNewsResult] = {}
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._render)
        # Read the latest in-memory PRICE ticks in a bounded batch. No broker calls,
        # no Scanner evaluation and no order preparation on this path.
        self._mark_timer = QtCore.QTimer(self)
        self._mark_timer.setInterval(250)
        self._mark_timer.timeout.connect(self._refresh_marks)
        self._by_epic = {
            binding.product_epic: binding.canonical_underlying_id
            for binding in config.product_market_bindings
        }
        self._by_epic.update({epic: market for market, epic in INITIAL_IG_REFERENCE_EPICS})
        self._display_references: dict[str, IGDisplayReference] = {}
        workspace.submit_requested.connect(self._confirm)
        workspace.pause_requested.connect(self._suspend)
        workspace.stop_requested.connect(self._ask_stop)
        workspace.close_requested.connect(self._ask_close)
        controller.changed.connect(self._queue_render)
        language.language_changed.connect(self._preferences_changed)
        if watch is not None:
            watch.snapshot_changed.connect(self._set_watch)
            watch.automatic_news_analysis_changed.connect(self._set_ai)
        self.account_changed()

    def account_changed(self) -> None:
        self._mark_timer.stop()
        connection = self.runtime.active_ig_connection
        scope = (
            f"{connection.environment.value}:{opaque_ig_account_ref(connection.current_account_id)}"
            if connection is not None and connection.current_account_id else ""
        )
        news_scope = (
            automatic_news_scope(
                connection.environment, connection.current_account_id, self.runtime.generation_id,
            )
            if connection is not None and connection.environment.value == "demo" else scope
        )
        if self._automatic_news_scope != news_scope:
            self._ai.clear()
            if self._set_scanner_news is not None:
                self._set_scanner_news(())
        self._account_scope = scope
        self._automatic_news_scope = news_scope
        self._preferences_changed()

    def _mode(self) -> AccountTradingPreferences:
        connection = self.runtime.active_ig_connection
        return (
            self.config.trading_preferences.account(
                connection.environment.value, connection.current_account_id,
            ) if connection is not None else self.config.trading_preferences.account("demo", None)
        )

    def _preferences_changed(self, *_args: object) -> None:
        preferences = self.config.trading_preferences
        account = self._mode()
        self._last_order_mode = account.mode
        self.controller.set_scope(account)
        if self.watch is not None:
            self.watch.configure_background(
                public=preferences.public_watch, tavily=preferences.tavily_enabled,
                x=preferences.x_enabled,
            )
            followed = tuple(dict.fromkeys(
                reference.market for reference in self._display_references.values()
            ))
            references = tuple(market for market, _epic in INITIAL_IG_REFERENCE_EPICS)
            markets = tuple(dict.fromkeys((*followed, *references)))
            self.watch.configure_automatic_analysis(
                None if getattr(self.controller, "session_decisions", False)
                else self._automatic_news_scope or None, markets=markets,
                max_requests_per_day=preferences.ai_daily_limit, locale=self.language.locale,
                priority_hours_utc=preferences.plan_priority,
            )
        if not preferences.public_watch or preferences.ai_daily_limit == 0:
            self._ai.clear()
            if self._set_scanner_news is not None:
                self._set_scanner_news(())
        self.update_evidence()

    def set_followed(self, epics: tuple[str, ...]) -> None:
        if epics != self._followed:
            self._followed = epics
            self.controller.set_followed_epics(epics)
            self._display_references = {
                epic: reference for epic in epics
                if (reference := resolve_ig_display_reference(
                    epic, self.config.product_market_bindings,
                )) is not None
            }
            self._preferences_changed()

    def _set_watch(self, value: object) -> None:
        if isinstance(value, MarketWatchSnapshot):
            self._watched = value
            self.update_evidence()

    def _set_ai(self, value: object) -> None:
        if (
            isinstance(value, AutomaticMarketNewsResult)
            and value.account_scope == self._automatic_news_scope
        ):
            self._ai[value.state.market] = value
            if self._set_scanner_news is not None:
                self._set_scanner_news(self._demo_news_results())
            self.update_evidence()

    def _demo_news_results(self) -> tuple[AutomaticMarketNewsResult, ...]:
        preferences = self.config.trading_preferences
        connection = self.runtime.active_ig_connection
        if (
            connection is not None and connection.environment.value == "demo"
            and preferences.public_watch and preferences.ai_daily_limit > 0
        ):
            return tuple(self._ai.values())
        return ()

    def _checked_demo_news(
        self, header: AccountHeaderVM, now: datetime,
    ) -> dict[CanonicalUnderlyingId, DemoAssistedNews]:
        watch = self._watched
        account_scope = demo_news_scope(header)
        if (
            not account_scope or not self.config.trading_preferences.public_watch
            or account_scope != self._automatic_news_scope
            or watch is None or not watch.running or watch.error
        ):
            return {}
        assessments = {
            entry.state.market: entry.state.assessment for entry in self._demo_news_results()
            if entry.account_scope == account_scope and entry.state.status == "ready"
            and entry.state.assessment is not None
        }
        return demo_news_by_market(watch, assessments, now=now)

    def update_evidence(self, *_args: object) -> None:
        watch = self._watched
        self.controller.set_evidence(
            self.runtime.read_account_header(), self.runtime.read_scanner(),
            watch.sentiments if watch is not None and not watch.error else (),
            automatic_news=self._demo_news_results()
            if watch is not None and watch.running and not watch.error else (),
            market_watch=watch if self.config.trading_preferences.public_watch else None,
        )
        self._queue_render()

    def _queue_render(self, *_args: object) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def saved(self, _value: object) -> None:
        # A change to shared AI preferences must not resume a suspended account.
        account = self._mode()
        if account.mode is not self._last_order_mode:
            self.controller.set_scope(account, explicitly_saved=True)
        self._preferences_changed()

    def _position_quotes(
        self, ledger: WorkspaceLedger | None, header: AccountHeaderVM,
    ) -> dict[str, DemoQuote]:
        connection = self.runtime.active_ig_connection
        if (
            not ledger or not ledger.positions or not connection or not header.account_id
            or header.account_id != connection.current_account_id
            or header.ig_rest_status != "connected" or header.ig_stream_status != "live"
        ):
            return {}
        return {
            p.deal_id: quote for p in ledger.positions
            if (quote := self.runtime.read_position_quote(
                header.generation_id, connection, p.epic, p.currency, p.expiry,
            )) is not None
        }

    def _refresh_marks(self) -> None:
        snapshot = self.controller.snapshot
        ledger = snapshot.ledger
        if ledger is None or not ledger.positions:
            self._mark_timer.stop()
            return
        header = self.runtime.read_account_header()
        catalogue = self.runtime.read_catalogue()
        epics = {p.epic for p in ledger.positions}
        self.workspace.set_position_marks(open_position_rows(
            ledger, None, self.language, self._mode().mode is not TradingMode.READ_ONLY,
            datetime.now(UTC),
            {p.reference: p for p in snapshot.history if p.idea.state == "sent"},
            self._position_quotes(ledger, header),
            {r.epic: r for r in catalogue.rows if r.epic in epics}
            if catalogue.generation_id == header.generation_id else {},
        ))

    def _session_evidence(self, epic, market, now, scope):
        """Read-only projection. Neither the connection nor the guard leaves this thread."""
        from trading_ig_assistant.app.projections.intraday_money import money_evidence

        conn = self.runtime.active_ig_connection
        if not conn or (self.runtime.generation_id, conn.environment.value,
                        opaque_ig_account_ref(conn.current_account_id)) != scope:
            return None, None, "Session de cotation modifiée"
        guard = self.controller.demo_guard
        if not guard.lock.acquire(blocking=False):
            return None, None, "Vérification du contexte en cours"
        try:
            protections = guard.context(market, now)[0]
        finally:
            guard.lock.release()
        fee = self.config.scanner_execution_costs.cash_or_dfb_fee_per_unit_per_side
        terms = money_evidence(self.runtime, epic, now, preferences=self._mode(), fee_per_side=fee)
        # Use only an explicit estimate saved for this underlying, never D's fixed reserve.
        estimate = next((p for key, p in self.config.trading_preferences.plan_estimates
                         if key.value == market), None)
        slip = 2 * estimate.slippage_points_per_side if estimate is not None else None
        return replace(terms, slippage_points=slip), protections, ""

    def _render(self) -> None:
        now = datetime.now(UTC)
        header = self.runtime.read_account_header()
        connection = self.runtime.active_ig_connection
        env = header.ig_environment or "—"
        account = (
            f"{env.upper()} · {mask_identifier(header.account_id)}" if header.account_id else "—"
        )
        mode = self._mode().mode
        snapshot = self.controller.snapshot
        self.workspace.set_status(
            account=account, scope=f"{self._account_scope}:{header.generation_id}", mode=mode.value,
            paused=self.controller.paused,
            status=workflow_status(snapshot.status, language=self.language, environment=env),
        )
        scanner, catalogue = self.runtime.read_scanner(), self.runtime.read_catalogue()
        v2 = getattr(self.workspace, "v2_binding", None)
        assisted = {} if v2 else self._checked_demo_news(header, now)
        neutral_markets = frozenset(
            market for market, evidence in assisted.items() if evidence.neutral_sources
        )
        self._render_market(scanner, catalogue, header, now, neutral_markets=neutral_markets)
        quote = None
        if connection is not None:
            read_quote = (
                self.runtime.read_manual_live_quote if env.lower() == "live"
                else self.runtime.read_manual_demo_quote
            )
            quote = read_quote(header.generation_id)
        self.workspace.set_pilot_quote(quote, header.generation_id)
        reviews = self.controller.demo_reviews(now)
        decisions = {epic: card(r, snapshot, now, lambda reason: workflow_status(
            reason, language=self.language, environment=env,
        )) for epic, r in reviews.items()}
        if hasattr(self.workspace, "set_demo_cards"):
            feed = getattr(getattr(self.workspace, "plans", None), "session_feed", None)
            if feed:
                from trading_ig_assistant.ui.pages.session_detail import session_card

                if (not feed.reader and connection and header.account_id
                        and header.account_id == connection.current_account_id
                        and header.generation_id == self.runtime.generation_id):
                    feed.attach(self._session_evidence)
                    feed.changed.connect(self._queue_render)
                same = bool(header.account_id and feed._scope == (
                    header.generation_id, env.lower(), opaque_ig_account_ref(header.account_id),
                ))
                if same and not hasattr(self.workspace, "v2_binding"):
                    decisions.update({
                        key: session_card(view, decisions.get(key))
                        for key, view in feed.views.items() if key not in feed.issues
                    })
                chart = self.workspace.chart_page
                if (chart and hasattr(chart, "set_session_levels")
                        and not hasattr(self.workspace, "v2_binding")):
                    chart.set_session_levels({
                        key: v.watch.thesis for key, v in feed.views.items()
                        if same and key in decisions and v.watch and not v.watch.terminal and
                        not v.data.interrupted and key not in feed.issues
                    })
            self.workspace.set_demo_cards(decisions)
        notes = {}
        for epic, market in self._by_epic.items():
            result = self._ai.get(market)
            assessment = result.state.assessment if result is not None else None
            if assessment is not None and now < assessment.expires_at_utc:
                score = f"{assessment.score:+d}" if assessment.score is not None else "—"
                notes[epic] = f"{score} · {assessment.model}"
        for epic, decision in decisions.items():
            notes[epic] = decision.opinion
        # Hide superseded local tickets immediately, including while a worker is still running.
        if env.lower() == "demo":
            snapshot = replace(snapshot, opportunities=tuple(
                p for p in snapshot.opportunities if not p.idea.demo_revision or (
                    (r := reviews.get(p.idea.epic)) and r.assessment.decision.eligible
                    and r.assessment.decision.revision == p.idea.demo_revision
                )
            ))
        if snapshot.ledger and snapshot.ledger.positions:
            if not self._mark_timer.isActive():
                self._mark_timer.start()
        else:
            self._mark_timer.stop()
        render_workflow(
            self.workspace, snapshot, language=self.language, followed_epics=self._followed,
            position_quotes=self._position_quotes(snapshot.ledger, header),
            position_products={r.epic: r for r in catalogue.rows}
            if snapshot.ledger and snapshot.ledger.positions
            and catalogue.generation_id == header.generation_id else {},
            quote=quote, ai_notes=notes, can_manage=mode is not TradingMode.READ_ONLY,
            environment=env, now=now,
        )
        if v2:
            return
        watch = self._watched
        sentiments = watch.sentiments if watch is not None and not watch.error else ()
        if assisted and scanner.generation_id == header.generation_id:
            active_proofs = {
                proof for row in (*scanner.rows, *scanner.execution_rows)
                for proof in row.context_provenance
                if proof.startswith(DEMO_ASSISTED_NEWS_PROVENANCE)
            }
            sentiments = tuple(
                evidence.sentiment if item.horizon is SentimentHorizon.INTRADAY
                and (evidence := assisted.get(item.market)) is not None
                and f"{DEMO_ASSISTED_NEWS_PROVENANCE}{evidence.proof}" in active_proofs else item
                for item in sentiments
            )
        render_scanner_readiness(
            self.workspace, scanner, catalogue, header, language=self.language, now=now,
            sentiments=sentiments, followed_epics=frozenset(self._followed),
            candidate_threshold=self.config.scanner_scoring.candidate_threshold,
            decisions=decisions,
        )

    def _render_market(
        self, scanner: ScannerVM, catalogue: CatalogueVM, header: AccountHeaderVM, now: datetime,
        *, neutral_markets: frozenset[CanonicalUnderlyingId],
    ) -> None:
        followed = tuple(dict.fromkeys(
            reference.market for reference in self._display_references.values()
        ))
        if hasattr(self.workspace, "v2_binding"):
            products = {p.epic: p for p in catalogue.rows
                        if catalogue.generation_id == header.generation_id}
            targets = self.workspace.v2_binding.plans.seance._targets
            rows = []
            for epic in self._followed:
                ref = self._display_references.get(epic)
                market = targets.get(epic, (ref.market if ref else None,))[0]
                product = products.get(epic)
                rows.append(FollowedMarketRow(
                    epic, product.name if product else epic, market=market.value if market else "",
                    reference_epic=ref.reference_epic if ref else "",
                ))
            self.workspace.set_market(followed=tuple(rows))
            return
        brief = project_trading_market_brief(
            self._watched, scanner if scanner.generation_id == header.generation_id else None,
            now_utc=now, followed_markets=followed,
            archived_technical=self.controller.archived_technical,
            catalogue=catalogue if catalogue.generation_id == header.generation_id else None,
            rest_status=header.ig_rest_status, stream_status=header.ig_stream_status,
        )
        notes = {note.market: note for note in brief.rows}
        products = {
            product.epic: product for product in catalogue.rows
            if catalogue.generation_id == header.generation_id
        }
        reference_rows = {
            row.reference_epic: row for row in scanner.rows
            if scanner.generation_id == header.generation_id
        }
        observed_contracts = project_scanner_observations(
            scanner, now_utc=now, rest_status=header.ig_rest_status,
            stream_status=header.ig_stream_status, exact_contracts=True,
        )
        exact = {row.reference_epic: row for row in observed_contracts
                 if scanner.generation_id == header.generation_id}
        markets = {market.value: market for market in CanonicalUnderlyingId}
        rows = []
        for epic in self._followed:
            reference = self._display_references.get(epic)
            product = products.get(epic)
            contract = exact.get(epic)
            market = (
                markets.get(contract.underlying_id) if contract is not None
                else reference.market if reference is not None else None
            )
            note = notes.get(market)
            label = product.name if product is not None else (
                f"{note.name} · {epic}" if note is not None and reference is not None
                and epic != reference.reference_epic
                else (note.name if note is not None else epic)
            )
            quote = "—"
            details = []
            if product is not None and product.bid is not None and product.offer is not None:
                current_quote = (
                    product.provenance.source == "ig-lightstreamer"
                    and product.provenance.availability is Availability.READY
                    and product.provenance.observed_at_utc is not None
                    and self._fresh_quote(product.provenance.observed_at_utc, now)
                )
                marker = "" if current_quote else "≈ "
                quote = f"{marker}{format_money(product.bid)} / {format_money(product.offer)}"
                if not current_quote:
                    details.append(self._text(
                        "Dernier cours publié du contrat, à titre indicatif.",
                        "Last reported contract price, indicative.",
                    ))
            else:
                details.append(self._text(
                    "Cotation du contrat indisponible.", "Contract quote unavailable.",
                ))
                if reference is not None:
                    price = self._reference_price(
                        reference, reference_rows.get(reference.reference_epic), note, now,
                    )
                    if price is not None:
                        value, observed_at, source = price
                        quote = self._text(
                            f"Réf. {format_money(value)}", f"Ref. {format_money(value)}",
                        )
                        stamp = self._local_time(observed_at)
                        details.append(self._text(
                            f"Prix de référence {reference.reference_epic} · {source} · {stamp}.",
                            f"Reference price {reference.reference_epic} · {source} · {stamp}.",
                        ))
            relation = ""
            if contract is not None and contract.technical_score is not None:
                details.append(self._text(
                    "Indicateurs calculés sur les bougies du contrat suivi.",
                    "Indicators use candles of the followed contract.",
                ))
            elif reference is not None and note is not None:
                if not reference.verified:
                    relation = self._text(
                        f"Référence indicative · {note.name}",
                        f"Indicative reference · {note.name}",
                    )
                elif epic != reference.reference_epic:
                    relation = self._text(
                        f"Marché de référence · {note.name}", f"Reference market · {note.name}",
                    )
                if relation:
                    details.append(f"{relation} ({reference.reference_epic})")
            technical = f"{format_money(note.technical_score)}/100" if (
                note and note.technical_score is not None
            ) else "—"
            if contract is not None and contract.technical_score is not None:
                technical = f"{format_money(contract.technical_score)}/100"
            elif note is not None and note.technical_basis == "archive":
                technical += self._text(" · archive", " · archive")
                if note.technical_at_utc is not None:
                    details.append(self._text(
                        f"Dernière analyse du {self._local_time(note.technical_at_utc)}.",
                        f"Last analysis on {self._local_time(note.technical_at_utc)}.",
                    ))
            elif note is not None and note.technical_basis == "archive_replay":
                technical += self._text(" · recalcul M1", " · M1 replay")
                if note.technical_at_utc is not None:
                    stamp = self._local_time(note.technical_at_utc)
                    details.append(self._text(
                        f"Note recalculée sur des bougies M1 clôturées jusqu’au {stamp}.",
                        f"Score recalculated from M1 candles closed through {stamp}.",
                    ))
            news = self._text("Non notée", "Unrated") if note is not None else "—"
            context_neutral = market in neutral_markets
            if note is not None and note.news_score is not None:
                horizon = _HORIZON_LABELS.get(note.news_horizon, "")
                news = f"{note.news_score:+d}/100 · {horizon}"
            if context_neutral:
                news = self.language.text("workspace.news.neutral_short")
            if note is not None and note.background is not None:
                background = note.background
                if background.contribution is not None:
                    value = f"{background.contribution:+d}/100"
                    if note.news_score is None and not context_neutral:
                        news = self._text(f"Fond {value}", f"Background {value}")
                    details.append(self._text(
                        f"Contexte de fond {value} · {background.item.title}",
                        f"Background {value} · {background.item.title}",
                    ))
            if contract is not None and contract.state == "warming_up":
                counts = f"{contract.observed_candles}/{contract.required_candles}"
                reason = self._text(f"Bougies M1 clôturées {counts}", f"Closed M1 candles {counts}")
            elif note is None and contract is not None:
                reason = self._text("Analyse du contrat exact", "Exact contract analysis")
            elif note is None:
                reason = self._text("Référence non identifiée", "No reference market identified")
            elif note.next_event is not None:
                reason = note.next_event.title
            elif note.technical_status == "warming_up" and note.required_candles > 0:
                counts = f"{note.observed_candles}/{note.required_candles}"
                reason = self._text(f"Bougies M1 clôturées {counts}", f"Closed M1 candles {counts}")
            elif note.technical_score is None:
                reason = self._text("Technique indisponible", "Technical score unavailable")
            elif context_neutral:
                reason = self.language.text("workspace.news.neutral_covered")
            elif note.news_score is None:
                reason = self._text("Actualité directionnelle insuffisante", "Insufficient news")
            else:
                reason = ", ".join(note.sources)
            if note is not None and note.sources:
                details.append(", ".join(note.sources))
            rows.append(FollowedMarketRow(
                epic, label, quote, technical, news,
                " · ".join(filter(None, (relation, reason))), "\n".join(details),
                market.value if market is not None else "",
                reference.reference_epic if reference is not None else "",
            ))
        directions = {
            "bullish": ("Haussière", "Bullish"), "bearish": ("Baissière", "Bearish"),
            "neutral": ("Neutre", "Neutral"), "mixed": ("Mitigée", "Mixed"),
            "unknown": ("Indisponible", "Unavailable"),
        }
        tendency = self._text(*directions.get(brief.global_bias, directions["unknown"]))
        breadth = f"{brief.scored_indices}/{brief.total_indices} indices"
        if brief.global_score is not None:
            if brief.global_basis in ("technical_archive", "technical_archive_replay"):
                basis = (
                    self._text("recalcul M1", "M1 replay") if brief.global_basis.endswith("_replay")
                    else self._text("archive technique", "technical archive")
                )
                if brief.global_at_utc is not None:
                    basis += f" · {self._local_time(brief.global_at_utc)}"
            elif brief.global_basis == "technical":
                basis = self._text("technique", "technical")
            else:
                horizon = _HORIZON_LABELS.get(brief.global_news_horizon, "")
                basis = self._text(f"actualité {horizon}", f"news {horizon}")
            tendency += f" · {brief.global_score:+d}/100 · {basis} · {breadth}"
        elif brief.global_basis == "broker_snapshot":
            changes = ", ".join(
                f"{self._short_market(change.market)} {change.percentage_change:+.2f} %"
                for change in brief.global_changes
            )
            tendency = self._text(
                f"Variations IG indicatives · {changes}", f"Indicative IG changes · {changes}",
            )
            if brief.global_at_utc is not None:
                received = self._local_time(brief.global_at_utc)
                tendency += self._text(f" · relevé {received}", f" · received {received}")
        else:
            tendency = self._text(
                f"Couverture insuffisante · {breadth}", f"Insufficient coverage · {breadth}",
            )
        coverage = self._text(
            f"Veille · {brief.available_sources}/{brief.total_sources} sources",
            f"Watch · {brief.available_sources}/{brief.total_sources} sources",
        )
        if brief.last_received_at_utc is not None:
            coverage += f" · {brief.last_received_at_utc:%H:%M} UTC"
        event = brief.next_event
        upcoming = ""
        if event is not None and event.scheduled_at_utc is not None:
            upcoming = f"{event.title} · {event.scheduled_at_utc.astimezone(_PARIS):%d/%m %H:%M}"
        self.workspace.set_market(
            tendency=tendency, upcoming=upcoming, coverage=coverage, followed=tuple(rows),
        )

    def _reference_price(
        self, reference: IGDisplayReference, row: ScannerMarketRowVM | None,
        note: TradingMarketNote | None, now: datetime,
    ) -> tuple[Decimal, datetime, str] | None:
        price = None
        if row is not None:
            stamp = row.quote_provenance.observed_at_utc
            if (
                stamp is not None and timedelta(0) <= now - stamp <= _REFERENCE_PRICE_MAX_AGE
                and row.bid is not None and row.bid.is_finite() and row.bid > 0
                and row.quote_provenance.scope in (
                    f"ig-chart:{reference.reference_epic}", f"ig-stream:{reference.reference_epic}",
                )
            ):
                price = (
                    row.bid, stamp, self._text("dernier bid IG observé", "last observed IG bid"),
                )
        if (
            note is not None and _REFERENCE_EPICS.get(note.market) == reference.reference_epic
            and note.archived_close is not None and note.archived_close_at_utc is not None
            and (price is None or note.archived_close_at_utc > price[1])
        ):
            price = (
                note.archived_close, note.archived_close_at_utc,
                self._text("clôture M1 archivée (bid)", "archived M1 close (bid)"),
            )
        return price

    @staticmethod
    def _local_time(stamp: datetime) -> str:
        return stamp.astimezone(_PARIS).strftime("%d/%m %H:%M")

    @staticmethod
    def _short_market(market: CanonicalUnderlyingId) -> str:
        return {
            CanonicalUnderlyingId.FRANCE_40: "France 40",
            CanonicalUnderlyingId.GERMANY_40: "Allemagne 40",
            CanonicalUnderlyingId.US_TECH_100: "US Tech 100",
        }[market]

    @staticmethod
    def _fresh_quote(observed: datetime, now: datetime) -> bool:
        return 0 <= (now - observed).total_seconds() <= QUOTE_FRESHNESS_SECONDS

    def _confirm(self, selection: tuple[str, ...]) -> None:
        if not selection or self.controller.busy or self._mode().mode is not TradingMode.MANUAL:
            return
        proposals = tuple(
            proposal for proposal in self.controller.snapshot.opportunities
            if proposal.reference in selection and proposal.ticket is not None
        )
        if len(proposals) != len(selection):
            return
        details = []
        for proposal in proposals:
            ticket = proposal.ticket
            assert ticket is not None
            if ticket.demo_revision:
                review = self.controller.demo_reviews(datetime.now(UTC)).get(ticket.epic)
                if (not review or not review.assessment.decision.eligible
                        or review.assessment.decision.revision != ticket.demo_revision):
                    return
                details.append(proposal.idea.label + "\n" + ticket_text(ticket))
                continue
            currency = (
                ticket.fx_rate.account_currency if ticket.fx_rate else ticket.account_currency
                or (ticket.cfd_contract.currency if ticket.cfd_contract else "EUR")
            )
            risk = self.workspace._cash(ticket.estimated_loss, currency)
            gain = self.workspace._cash(ticket.estimated_target_gain, currency)
            details.append(
                f"{proposal.idea.label} · {ticket.direction.value} {ticket.size}\n"
                f"Stop {proposal.idea.stop} · {self._text('Limite', 'Limit')} "
                f"{proposal.idea.limit}\n"
                f"{self._text('Risque estimé', 'Estimated risk')} {risk} · "
                f"{self._text('Objectif brut', 'Gross target')} {gain}"
            )
        if self._confirmation("\n\n".join(details)) and all(
            proposal in self.controller.snapshot.opportunities for proposal in proposals
        ):
            self.controller.submit(proposals)

    def _suspend(self) -> None:
        self.controller.suspend()
        connection = self.runtime.active_ig_connection
        if connection is None or not connection.current_account_id:
            return
        preferences = self.config.trading_preferences.with_account(
            connection.environment.value, connection.current_account_id,
            replace(self._mode(), mode=TradingMode.READ_ONLY),
        )
        try:
            self.save(preferences)
        except (OSError, ValueError):
            QtWidgets.QMessageBox.warning(
                self.workspace, self._text("Suspendu", "Paused"),
                self._text("Suspension active pour cette session seulement.",
                           "Paused for this session only."),
            )
            return
        self._preferences_changed()

    def _ask_stop(self, deal_id: str) -> None:
        if self.controller.busy:
            return
        before = self.runtime.active_ig_connection
        generation = self.runtime.generation_id
        label = self._text("Nouveau niveau de stop", "New stop level")
        level, accepted = QtWidgets.QInputDialog.getText(self.workspace, label, label)
        if (
            accepted and before is self.runtime.active_ig_connection
            and generation == self.runtime.generation_id
            and self._confirmation(f"{label} · {level}")
            and self._can_manage(deal_id, stop=True)
        ):
            self.controller.manage_position("stop", deal_id, level)

    def _ask_close(self, deal_id: str) -> None:
        if not self.controller.busy and self._confirmation(self._text(
            "Clôturer la position sélectionnée", "Close the selected position",
        )) and self._can_manage(deal_id, stop=False):
            self.controller.manage_position("close", deal_id)

    def _can_manage(self, deal_id: str, *, stop: bool) -> bool:
        rows, _ = self.workspace.ledger_snapshot()
        return any(
            row.id == deal_id and row.group == "open" and row.can_manage
            and (not stop or row.can_edit_stop) for row in rows
        )

    def _confirmation(self, detail: str) -> bool:
        before = self.runtime.active_ig_connection
        header = self.runtime.read_account_header()
        if before is None or not header.account_id:
            return False
        mode = self._mode().mode
        title = f"IG {before.environment.value.upper()} · {mask_identifier(header.account_id)}"
        result = QtWidgets.QMessageBox.question(
            self.workspace, title, f"{title}\n\n{detail}",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.Cancel, QtWidgets.QMessageBox.Cancel,
        )
        current = self.runtime.read_account_header()
        return (
            result == QtWidgets.QMessageBox.Yes and self.runtime.active_ig_connection is before
            and header.generation_id == current.generation_id
            and header.account_id == current.account_id and current.ig_rest_status == "connected"
            and self._mode().mode is mode and mode is not TradingMode.READ_ONLY
            and not self.controller.busy and not self.controller.paused
        )

    def _text(self, french: str, english: str) -> str:
        return english if self.language.locale == "en_US" else french
