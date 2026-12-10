from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.paper_ticket import build_paper_ticket_preparation
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerSignalVM
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import IGProductMarketBinding
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.proposal_risk_audit import ProposalRiskAudit
from trading_ig_assistant.domain.risk import RiskRejectionReason
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

NOW = datetime(2026, 11, 9, 18, 0, tzinfo=UTC)
ACCOUNT_REF = opaque_ig_account_ref("GUI-V2-TEST-ACCOUNT")
GOLD = CanonicalUnderlyingId.SPOT_GOLD


def _application() -> QtWidgets.QApplication:
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _product(*, live: bool = True, received_at: datetime = NOW) -> ProductRowVM:
    return ProductRowVM(
        epic="CS.D.FRANCE40.CFD.IP",
        name="France 40 CFD",
        product_type="cash_or_dfb",
        direction="unknown",
        asset_class="indices",
        status="TRADEABLE",
        currency="EUR",
        bid=Decimal("8120.0"),
        offer=Decimal("8121.0"),
        net_change=Decimal("10"),
        percent_change=Decimal("0.12"),
        provenance=DataProvenance(
            source="ig-lightstreamer" if live else "local-discovery-cache",
            observed_at_utc=received_at,
            received_at_utc=received_at,
            scope="ig-stream:CS.D.FRANCE40.CFD.IP",
            availability=Availability.READY,
            reason_codes=("LIVE_QUOTE",) if live else ("CACHED_INVENTORY",),
        ),
    )


def _binding() -> IGProductMarketBinding:
    return IGProductMarketBinding(
        product_epic="CS.D.FRANCE40.CFD.IP",
        canonical_underlying_id=CanonicalUnderlyingId.FRANCE_40,
        reference_epic="IX.D.CAC.IMF.IP",
        provenance=("human-approved-test-binding",),
    )


def _scanner_candidate(
    market: ScannerMarketRowVM,
    *,
    now: datetime,
    epic: str,
    signal_id: str,
    side: str = "buy",
    valid_for: timedelta = timedelta(minutes=5),
) -> ScannerMarketRowVM:
    stop, target = ("8118", "8130") if side == "buy" else ("8124", "8112")
    signal = ScannerSignalVM(
        signal_id=signal_id,
        product_epic=epic,
        strategy_id="breakout",
        side=side,
        data_state="ready",
        entry_low=Decimal("8120"),
        entry_high=Decimal("8122"),
        invalidation=Decimal(stop),
        target=Decimal(target),
        confidence=None,
        data_quality=None,
        features=(),
        reason_codes=("TREND_CONFIRMED",),
        provenance=("test:closed-candle",),
        generated_at_utc=now,
        valid_until_utc=now + valid_for,
    )
    return replace(
        market,
        recommendation="candidate",
        strategy_signals=(signal,),
        selected_signal_id=signal.signal_id,
        evaluated_at_utc=now,
        observed_candles=24,
        reason_codes=("TREND_CONFIRMED",),
    )


def _fomc_watch(
    now: datetime, conference_time: datetime, *, favorable: bool = True
) -> MarketWatchSnapshot:
    conference = WatchItem(
        "fixture:fomc-conference",
        "FOMC Press Conference",
        "Federal Reserve",
        "https://www.federalreserve.gov/newsevents/calendar.htm",
        ContextCategory.CENTRAL_BANK,
        conference_time - timedelta(days=1),
        scheduled_at_utc=conference_time,
        tags=("fomc",),
        markets=(GOLD,),
    )
    verb = "lowers" if favorable else "raises"
    publication = WatchItem(
        "fixture:fed-release",
        f"Federal Reserve {verb} the target range for the federal funds rate",
        "Federal Reserve",
        "https://www.federalreserve.gov/newsevents/pressreleases/monetary-example.htm",
        ContextCategory.CENTRAL_BANK,
        conference_time - timedelta(hours=1),
        published_at_utc=conference_time - timedelta(hours=1),
        markets=(GOLD,),
    )
    events = (conference, publication)
    context = score_market_sentiment(GOLD, events, as_of_utc=now, calendar_covered=True)
    return MarketWatchSnapshot(False, False, False, events, (), sentiments=(context,))


def _neutral_france(now: datetime) -> MarketSentiment:
    return replace(
        score_market_sentiment(
            CanonicalUnderlyingId.FRANCE_40, (), as_of_utc=now, calendar_covered=True,
        ),
        score=0, bias=DirectionalBias.NEUTRAL,
    )


def _gold_product(epic: str, received_at: datetime) -> ProductRowVM:
    quote = _product(received_at=received_at)
    return replace(
        quote, epic=epic, name="Or Spot", asset_class="commodities",
        provenance=replace(quote.provenance, scope=f"ig-stream:{epic}"),
    )


def test_paper_ticket_preparation_requires_exact_binding_without_name_inference() -> None:
    snapshot = build_paper_ticket_preparation(
        product=_product(),
        binding=None,
        evaluated_at_utc=NOW,
        environment="DEMO",
        account_ref=ACCOUNT_REF,
    )

    assert snapshot.availability is Availability.NOT_APPLICABLE
    assert snapshot.canonical_underlying_id is None
    assert snapshot.reference_epic is None
    assert snapshot.reason_codes == ("EXACT_PRODUCT_BINDING_REQUIRED",)


def test_paper_ticket_preparation_requires_fresh_live_quote() -> None:
    ready = build_paper_ticket_preparation(
        product=_product(),
        binding=_binding(),
        evaluated_at_utc=NOW,
        environment="DEMO",
        account_ref=ACCOUNT_REF,
    )
    stale = build_paper_ticket_preparation(
        product=_product(received_at=NOW - timedelta(minutes=1)),
        binding=_binding(),
        evaluated_at_utc=NOW,
        environment="DEMO",
        account_ref=ACCOUNT_REF,
    )

    assert ready.availability is Availability.READY
    assert ready.canonical_underlying_id == "FRANCE_40"
    assert ready.reference_epic == "IX.D.CAC.IMF.IP"
    assert stale.availability is Availability.STALE
    assert "LIVE_QUOTE_STALE" in stale.reason_codes


def test_catalogue_double_click_opens_read_only_ticket_draft() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.scanner_page import ScannerPage
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    language = LanguageManager("fr_FR")
    scanner = ScannerPage(language)
    watchlist = WatchlistPage(language)
    watchlist.set_market_context(environment="DEMO", account_id="GUI-V2-TEST-ACCOUNT")
    product = _product(received_at=datetime.now(UTC))
    scanner.set_snapshot(
        CatalogueVM(
            generation_id=0,
            query=None,
            rows=(product,),
            availability=Availability.READY,
            generated_at_utc=NOW,
            kind="inventory",
        )
    )
    opened: list[ProductRowVM] = []
    scanner.product_open_requested.connect(opened.append)
    scanner._open_product(scanner.proxy.index(0, 1))
    assert opened == [product]

    watchlist.select_catalogue_product(product, _binding())
    app.processEvents()
    assert watchlist.tabs.currentIndex() == 3
    assert "PRÊT POUR PRÉPARATION" in watchlist.paper_ticket_preparation.status.text()
    assert watchlist.paper_ticket_preparation.table.rowCount() == 12
    preparation = watchlist.paper_ticket_preparation
    assert preparation.prepare_button.isEnabled()
    preparation.prepare_button.click()
    app.processEvents()
    assert not preparation.draft.isHidden()
    assert not preparation.draft.execute_button.isHidden()

    preparation.draft.evaluate_proposal()
    assert preparation.draft.last_submission is not None
    assert preparation.draft.last_submission.ticket.intent.product_id == product.epic
    assert preparation.draft.last_submission.ticket.intent.underlying_id == "FRANCE_40"
    assert "EXACT_PRODUCT_BINDING_VERIFIED" in preparation.draft.summary.toPlainText()
    updated_product = replace(product, bid=Decimal("8122.0"), offer=Decimal("8123.0"))
    preparation.set_snapshot(
        build_paper_ticket_preparation(
            product=updated_product,
            binding=_binding(),
            evaluated_at_utc=datetime.now(UTC),
            environment="DEMO",
            account_ref=ACCOUNT_REF,
        )
    )
    preparation.draft.evaluate_proposal()
    assert preparation.draft.execute_button.isEnabled()
    emitted: list[object] = []
    preparation.paper_submission_requested.connect(emitted.append)
    preparation.draft.request_paper_execution()
    assert len(emitted) == 1
    assert emitted[0].ticket.intent.product_id == product.epic
    assert emitted[0].ticket.entry_price == Decimal("8123.0")
    assert not preparation.draft.execute_button.isEnabled()

    language.set_locale("en_US")
    watchlist.retranslate_ui()
    assert "READY FOR PREPARATION" in watchlist.paper_ticket_preparation.status.text()
    assert preparation.back_button.text() == "Back to checks"
    scanner.close()
    watchlist.close()
    language.close()
    app.processEvents()


def test_product_role_remains_exact_epic_for_stream_scope() -> None:
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.models.product_table_model import ProductTableModel

    language = LanguageManager("fr_FR")
    model = ProductTableModel(language)
    model.set_rows((_product(),))

    assert model.data(model.index(0, 0), QtCore.Qt.UserRole) == "CS.D.FRANCE40.CFD.IP"
    assert model.row_at(0) == _product()
    language.close()


def test_watchlist_adopts_exact_scanner_candidate_and_rechecks_entry_and_scope() -> None:
    from trading_ig_assistant.app.projections.scanner_projection import empty_scanner_projection
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage

    app = _application()
    language = LanguageManager("fr_FR")
    watchlist = WatchlistPage(language, product_market_bindings=(_binding(),))
    now = datetime.now(UTC)
    product = _product(received_at=now)
    signal = ScannerSignalVM(
        "breakout:exact", product.epic, "breakout", "buy", "ready",
        Decimal("8120"), Decimal("8122"), Decimal("8118"), Decimal("8130"),
        None, None, (), ("TREND_CONFIRMED",), ("test:closed-candle",),
        now, now + timedelta(minutes=5),
    )
    scanner = empty_scanner_projection(1, now)
    market = next(row for row in scanner.rows if row.reference_epic == _binding().reference_epic)
    candidate = replace(
        market, recommendation="candidate", strategy_signals=(signal,),
        selected_signal_id=signal.signal_id, evaluated_at_utc=now,
        observed_candles=24, reason_codes=("TREND_CONFIRMED",),
    )
    try:
        watchlist.set_market_context("DEMO", "GUI-V2-TEST-ACCOUNT")
        watchlist.set_tracked_products((product,))
        watchlist.set_scanner_status(generation_id=1, rest_status="connected", stream_status="live")
        watchlist.set_market_sentiments((_neutral_france(now),))
        watchlist.set_scanner_snapshot(replace(scanner, rows=(candidate,)))
        preparation = watchlist.paper_ticket_preparation
        emitted = []
        preparation.paper_submission_requested.connect(emitted.append)
        watchlist.technical_table.cellDoubleClicked.emit(0, 0)
        draft = preparation.draft
        assert watchlist.tabs.currentWidget() is watchlist.trade_plan_panel
        assert not emitted
        first = draft.last_submission
        assert draft.last_outcome_approved and first is not None
        assert first.scanner_strategy_id == "breakout"
        assert first.ticket.intent.signal_id == signal.signal_id
        assert first.ticket.intent.expires_at_utc == signal.valid_until_utc
        assert first.ticket.intent.requested_stop == Decimal("8118")
        assert "Budget risque en EUR: 10.00" in draft.summary.toPlainText()
        draft.request_paper_execution()
        assert len(emitted) == 1
        assert emitted[0].ticket.intent.intent_id == first.ticket.intent.intent_id
        assert watchlist.confirms_scanner_origin(emitted[0])

        preparation.set_snapshot(build_paper_ticket_preparation(
            product=replace(product, bid=Decimal("8123"), offer=Decimal("8124")),
            binding=_binding(), evaluated_at_utc=datetime.now(UTC),
            environment="DEMO", account_ref=ACCOUNT_REF,
        ))
        draft.evaluate_proposal()
        assert "hors de la zone du signal" in draft.summary.toPlainText()
        assert not draft.execute_button.isEnabled()
        watchlist.set_scanner_status(generation_id=2, rest_status="connected", stream_status="live")
        assert not watchlist.confirms_scanner_origin(emitted[0])
    finally:
        watchlist.close()
        language.close()
        app.processEvents()


def test_scanner_ticket_waits_for_fed_then_rechecks_before_manual_opening(monkeypatch, tmp_path):
    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.app.projections.scanner_projection import empty_scanner_projection
    from trading_ig_assistant.app.qt_paper_session_controller import PaperSessionController
    from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
    from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
    from trading_ig_assistant.persistence.paper_session_codec import (
        decode_paper_session_state,
        encode_paper_session_state,
    )
    from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
    from trading_ig_assistant.services.research_read_model_service import ResearchReadModelService
    from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    app = _application()
    conference = NOW + timedelta(minutes=20)
    cutoff = conference + timedelta(minutes=15)
    clock = [NOW]

    def now():
        return clock[0]

    runtime = TradingRuntime(now_provider=now)
    generation = runtime.generation_id
    scanner = empty_scanner_projection(generation, now())
    market = next(row for row in scanner.rows if row.underlying_id == GOLD)
    epic = market.reference_epic
    binding = IGProductMarketBinding(epic, GOLD, epic, provenance=("test:exact-binding",))
    database_path = tmp_path / "scanner-paper.sqlite"
    account_id = "GUI-V2-TEST-ACCOUNT"
    runtime.publish_account_header(replace(
        runtime.read_account_header(), account_id=account_id, ig_environment="demo",
        ig_rest_status="connected", ig_stream_status="live",
    ))
    controller = PaperSessionController(
        runtime=runtime, database_path=database_path, now_provider=now,
    )
    window = MainWindowV2(
        config=AppConfig(product_market_bindings=(binding,)),
        facade=RuntimeUIFacade(runtime),
        paper_session_controller=controller,
        research_read_model_service=ResearchReadModelService(SQLiteStore(database_path)),
    )
    router = window.router

    def reopen_journal(account=account_id, environment="demo"):
        return ResearchReadModelService(SQLiteStore(database_path)).dashboard(
            environment=environment, account_id=account, generated_at_utc=now(),
        )

    def catalogue():
        router.set_catalogue_snapshot(CatalogueVM(
            generation_id=generation, query=None, rows=(_gold_product(epic, now()),),
            availability=Availability.READY, generated_at_utc=now(), kind="inventory",
        ))

    def publish_candidate(signal_id, *, at=None, product_epic=epic, side="buy"):
        row = _scanner_candidate(
            market, now=at or now(), epic=product_epic, signal_id=signal_id, side=side,
        )
        router.set_scanner_snapshot(replace(scanner, rows=(row,), generated_at_utc=now()))

    answers = []

    def choose_no(*_args, **_kwargs):
        answers.append(QtWidgets.QMessageBox.No)
        return QtWidgets.QMessageBox.No

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", choose_no)
    try:
        window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        window.show()
        window._activate_watchlist_context("DEMO", account_id)
        router.open_page("watchlist")
        watchlist = window.findChild(WatchlistPage)
        assert watchlist is not None
        monkeypatch.setattr(watchlist, "_now", now)
        preparation = watchlist.paper_ticket_preparation
        draft = preparation.draft
        monkeypatch.setattr(draft, "_now_provider", now)
        catalogue()
        router.set_followed_product_epics((epic,))
        router.set_market_data_status(
            rest_status="connected", stream_status="live", generation_id=generation,
        )
        router.set_market_watch_snapshot(_fomc_watch(now(), conference))
        publish_candidate("breakout:gold:before")
        preparation.prepare_button.click()
        draft.evaluate_proposal()
        assert draft.last_submission is not None
        assert draft.last_submission.scanner_strategy_id is None
        assert draft.execute_button.isEnabled()
        preparation.back_button.click()

        watchlist.technical_table.cellDoubleClicked.emit(0, 0)
        deadline = monotonic() + 5
        while not reopen_journal().scanner_draft_observations and monotonic() < deadline:
            QtTest.QTest.qWait(20)
        (observed_preparation,) = reopen_journal().scanner_draft_observations

        assert watchlist.tabs.currentWidget() is watchlist.trade_plan_panel
        assert "FOMC" in draft.scanner_status.text()
        assert cutoff.strftime("%H:%M") in draft.scanner_status.text()
        assert not draft.execute_button.isEnabled()
        draft.quantity.setValue(0.75)
        draft.fee_per_unit.setValue(0.15)
        draft.request_paper_execution()
        assert controller.session.position_snapshots() == ()
        assert not answers

        clock[0] = cutoff - timedelta(milliseconds=200)
        router.set_market_watch_snapshot(_fomc_watch(now(), conference))
        QtTest.QTest.qWait(20)
        assert cutoff.strftime("%H:%M") in draft.scanner_status.text()
        clock[0] = cutoff + timedelta(seconds=2)
        QtTest.QTest.qWait(250)
        assert cutoff.strftime("%H:%M") not in draft.scanner_status.text()
        assert not draft.execute_button.isEnabled()

        publish_candidate("breakout:gold:too-early", at=cutoff - timedelta(seconds=20))
        QtTest.QTest.qWait(20)
        assert not draft.execute_button.isEnabled()
        publish_candidate("breakout:gold:wrong-epic", product_epic="OTHER.GOLD.CFD")
        QtTest.QTest.qWait(20)
        assert not draft.execute_button.isEnabled()
        publish_candidate("breakout:gold:reversal", side="sell")
        QtTest.QTest.qWait(20)
        assert not draft.execute_button.isEnabled()

        publish_candidate("breakout:gold:after")
        QtTest.QTest.qWait(20)
        assert not draft.execute_button.isEnabled()
        router.set_market_watch_snapshot(_fomc_watch(now(), conference))
        QtTest.QTest.qWait(20)
        assert not draft.execute_button.isEnabled()
        catalogue()
        QtTest.QTest.qWait(20)
        assert draft.execute_button.isEnabled()
        assert draft.last_submission is not None
        assert draft.last_submission.ticket.intent.signal_id == "breakout:gold:after"
        assert draft.last_submission.ticket.intent.quantity == Decimal("0.75")
        assert draft.fee_per_unit.value() == 0.15
        assert controller.session.position_snapshots() == ()
        assert not answers
        assert reopen_journal().proposals == ()

        draft.execute_button.click()
        assert answers == [QtWidgets.QMessageBox.No]
        assert controller.session.position_snapshots() == ()
        assert reopen_journal().proposals == ()

        def contrary_on_yes(*_args, **_kwargs):
            answers.append(QtWidgets.QMessageBox.Yes)
            router.set_market_watch_snapshot(_fomc_watch(now(), conference, favorable=False))
            return QtWidgets.QMessageBox.Yes

        monkeypatch.setattr(QtWidgets.QMessageBox, "question", contrary_on_yes)
        draft.execute_button.click()
        assert answers[-1] == QtWidgets.QMessageBox.Yes
        assert controller.session.position_snapshots() == ()
        assert reopen_journal().proposals == ()

        router.set_market_watch_snapshot(_fomc_watch(now(), conference))
        QtTest.QTest.qWait(20)
        assert draft.execute_button.isEnabled()
        assert controller.session.position_snapshots() == ()
        ready_decision = draft.last_decision
        assert ready_decision is not None
        ready_risk = ProposalRiskAudit(
            currency="EUR",
            budget=ready_decision.budget_reference,
            estimated_loss=ready_decision.estimated_loss_reference,
            exposure=ready_decision.exposure,
        )
        assert ready_risk.estimated_loss == Decimal("3.225")
        assert ready_risk.budget == Decimal("10")
        requested_at = now()

        def delayed_confirmation(*_args):
            clock[0] += timedelta(milliseconds=500)
            return QtWidgets.QMessageBox.Yes

        monkeypatch.setattr(QtWidgets.QMessageBox, "question", delayed_confirmation)
        draft.execute_button.click()
        positions = controller.session.position_snapshots()
        assert len(positions) == 1
        assert positions[0].position.product_id == epic

        reopened = reopen_journal()
        (proposal,) = reopened.proposals
        assert reopened.scanner_draft_observations == ()
        assert proposal.state == "executed"
        assert proposal.created_at_utc == now() > requested_at
        assert proposal.instrument_id == epic
        assert proposal.scanner_origin and proposal.strategy_id == "breakout"
        assert proposal.signal_id == "breakout:gold:after"
        audit = proposal.scanner_review_audit
        assert audit is not None
        assert audit.draft_id == observed_preparation.proposal_id
        assert audit.initial_signal_id == "breakout:gold:before"
        assert audit.final_signal_id == proposal.signal_id
        first, final = audit.steps[0], audit.steps[-1]
        assert first.at_utc == NOW and first.state == "waiting"
        assert "CALENDAR_HOLD" in first.reason_codes
        assert first.hold_until_utc == cutoff and first.risk_audit is None
        assert final.at_utc == requested_at and final.state == "ready" and final.reevaluated
        assert final.valid_until_utc == proposal.expires_at_utc
        assert final.risk_audit == ready_risk
        assert reopened.positions[0].position_id == positions[0].position.position_id
        assert reopen_journal(account="GUI-V2-OTHER-ACCOUNT").proposals == ()
        assert reopen_journal(environment="live").proposals == ()

        checkpoint = encode_paper_session_state(controller.session.checkpoint_state())
        (saved,) = decode_paper_session_state(checkpoint).orders
        assert saved.submission.scanner_review_audit == audit
        assert saved.submitted_at_utc == now() > saved.submission.quote.observed_at_utc
        del checkpoint["orders"][0]["submission"]["scanner_review_audit"]
        (legacy,) = decode_paper_session_state(checkpoint).orders
        assert legacy.submission.scanner_review_audit is None

        router.set_research_dashboard_snapshot(reopened)
        router.open_page("dashboard")
        dashboard = window.findChild(DashboardPage)
        assert dashboard is not None
        panel = dashboard.simulation_monitoring
        dashboard.tabs.setCurrentWidget(panel)
        model = panel.proposal_table.model()
        assert model.rowCount() == 1
        panel.proposal_table.setCurrentIndex(model.index(0, 0))
        detail = panel.detail_text.toPlainText()
        before_submission = detail.index("Évaluations avant soumission")
        assert before_submission < detail.index("Cycle de la proposition")
        assert detail.index(audit.initial_signal_id) < detail.index(audit.final_signal_id)
        assert "En attente" in detail and "Prêt à confirmer" in detail
        assert "3,22 EUR" in detail and "10,00 EUR" in detail
    finally:
        window.close()
        deadline = monotonic() + 5
        while window.isVisible() and monotonic() < deadline:
            QtTest.QTest.qWait(20)
        app.processEvents()


def test_dashboard_tracks_two_scanner_drafts_until_manual_confirmation(monkeypatch, tmp_path):
    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.app.projections.scanner_projection import empty_scanner_projection
    from trading_ig_assistant.app.qt_paper_session_controller import PaperSessionController
    from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
    from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
    from trading_ig_assistant.ui.pages import dashboard_page
    from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    app = _application()
    conference = NOW + timedelta(minutes=20)
    cutoff = conference + timedelta(minutes=15)
    clock = [NOW]

    def now():
        return clock[0]

    class DashboardClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now().astimezone(tz) if tz is not None else now().replace(tzinfo=None)

    monkeypatch.setattr(dashboard_page, "datetime", DashboardClock)
    runtime = TradingRuntime(now_provider=now)
    generation = runtime.generation_id
    scanner = empty_scanner_projection(generation, now())
    gold_market = next(row for row in scanner.rows if row.underlying_id == GOLD)
    gold = gold_market.reference_epic
    france_binding = _binding()
    france = france_binding.product_epic
    france_market = next(
        row for row in scanner.rows if row.reference_epic == france_binding.reference_epic
    )
    france_candidate = _scanner_candidate(
        france_market, now=now(), epic=france, signal_id="breakout:france:initial",
        valid_for=timedelta(hours=1),
    )
    controller = PaperSessionController(
        runtime=runtime, database_path=tmp_path / "dashboard-tickets.sqlite", now_provider=now,
    )
    window = MainWindowV2(
        config=AppConfig(product_market_bindings=(
            IGProductMarketBinding(gold, GOLD, gold, provenance=("test:exact-binding",)),
            france_binding,
        )),
        facade=RuntimeUIFacade(runtime),
        paper_session_controller=controller,
    )
    router = window.router

    def publish_prices(*, include_gold=True):
        france_quote = _product(received_at=now())
        rows = (_gold_product(gold, now()), france_quote) if include_gold else (france_quote,)
        router.set_catalogue_snapshot(CatalogueVM(
            generation_id=generation, query=None, rows=rows,
            availability=Availability.READY, generated_at_utc=now(), kind="inventory",
        ))

    def publish_context():
        snapshot = _fomc_watch(now(), conference)
        router.set_market_watch_snapshot(replace(
            snapshot, sentiments=(*snapshot.sentiments, _neutral_france(now())),
        ))

    def publish_signals(gold_signal_id):
        gold_candidate = _scanner_candidate(
            gold_market, now=now(), epic=gold, signal_id=gold_signal_id,
        )
        router.set_scanner_snapshot(replace(
            scanner, rows=(gold_candidate, france_candidate), generated_at_utc=now(),
        ))

    confirmations = []
    answer = QtWidgets.QMessageBox.No

    def confirm(*_args, **_kwargs):
        confirmations.append(answer)
        return answer

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", confirm)
    try:
        window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        window.show()
        router.set_market_context("DEMO", "GUI-V2-TEST-ACCOUNT")
        router.open_page("watchlist")
        watchlist = window.findChild(WatchlistPage)
        assert watchlist is not None
        monkeypatch.setattr(watchlist, "_now", now)
        router.set_market_data_status(
            rest_status="connected", stream_status="live", generation_id=generation,
        )
        publish_prices()
        router.set_followed_product_epics((gold, france))
        publish_context()
        publish_signals("breakout:gold:before")
        watchlist.select_reference_epic(gold)
        watchlist.technical_table.cellDoubleClicked.emit(0, 0)
        gold_editor = watchlist.paper_ticket_preparation.draft
        assert not gold_editor.execute_button.isEnabled()
        gold_editor.quantity.setValue(0.75)
        gold_editor.fee_per_unit.setValue(0.15)
        watchlist.select_reference_epic(france)
        watchlist.technical_table.cellDoubleClicked.emit(0, 0)
        france_editor = watchlist.paper_ticket_preparation.draft
        QtTest.QTest.qWait(20)

        def status(epic):
            return next(row for row in watchlist.scanner_ticket_statuses if row.epic == epic)

        first_france_decision = status(france).transitions[-1]
        assert first_france_decision.state == "ready"
        assert first_france_decision.at_utc == NOW
        assert first_france_decision.risk_audit is not None
        assert first_france_decision.risk_audit.estimated_loss < Decimal("10")
        clock[0] += timedelta(seconds=1)
        france_editor.quantity.setValue(50.0)
        QtTest.QTest.qWait(20)
        assert not france_editor.execute_button.isEnabled()
        france_evaluation = france_editor.last_decision
        assert france_evaluation is not None
        assert RiskRejectionReason.PER_TRADE_LIMIT in france_evaluation.reasons
        blocked_france_decision = status(france).transitions[-1]
        blocked_france_audit = blocked_france_decision.risk_audit
        assert blocked_france_decision.state == "blocked"
        assert blocked_france_decision.at_utc == now()
        assert blocked_france_audit is not None
        assert blocked_france_audit.currency == "EUR"
        assert blocked_france_audit.budget == Decimal("10")
        assert blocked_france_audit.estimated_loss > blocked_france_audit.budget
        assert blocked_france_audit.estimated_loss == france_evaluation.estimated_loss_reference
        assert blocked_france_audit.exposure == france_evaluation.exposure
        assert status(france).transitions == (first_france_decision, blocked_france_decision)

        clock[0] += timedelta(seconds=1)
        france_editor.quantity.setValue(45.0)
        QtTest.QTest.qWait(20)
        current_france_audit = status(france).risk_audit
        assert current_france_audit is not None
        assert current_france_audit.budget < current_france_audit.estimated_loss
        assert current_france_audit.estimated_loss < blocked_france_audit.estimated_loss
        assert status(france).transitions == (first_france_decision, blocked_france_decision)
        france_editor.quantity.setValue(50.0)
        QtTest.QTest.qWait(20)

        router.open_page("dashboard")
        dashboard = window.findChild(DashboardPage)
        assert dashboard is not None
        panel = dashboard.simulation_monitoring
        dashboard.tabs.setCurrentWidget(panel)
        tickets = panel.scanner_ticket_table
        history = panel.scanner_ticket_history_table
        risk = panel.scanner_ticket_risk
        QtTest.QTest.qWait(20)

        def find_ticket(epic):
            model = tickets.model()
            return next(
                (
                    index for row in range(model.rowCount())
                    if (index := model.index(row, 0)).data(QtCore.Qt.UserRole) == epic
                ),
                QtCore.QModelIndex(),
            )

        def cells(epic):
            index = find_ticket(epic)
            assert index.isValid()
            return tuple(index.sibling(index.row(), column).data() for column in range(5))

        assert tickets.model().rowCount() == 2
        _, side, state, reason, deadline = cells(gold)
        assert "Achat" in side
        assert state == "En attente"
        assert "FOMC" in reason and cutoff.strftime("%H:%M") in deadline
        (before_conference,) = status(gold).transitions
        assert before_conference.at_utc == NOW
        assert before_conference.state == "waiting"
        assert before_conference.hold_until_utc == cutoff
        assert before_conference.risk_audit is None
        assert cells(france)[2] == "Bloqué"
        assert "Plafond de risque par trade atteint" in cells(france)[3]
        assert controller.session.position_snapshots() == ()

        tickets.setCurrentIndex(find_ticket(france))
        assert history.isVisible() and risk.isVisible()
        assert history.model().rowCount() == 2
        assert history.model().index(0, 1).data() == "Bloqué"
        assert history.model().index(1, 1).data() == "Prêt à confirmer"
        assert "Perte estimée" in risk.text() and "Budget" in risk.text()
        tickets.setCurrentIndex(find_ticket(gold))
        assert history.model().rowCount() == 1
        assert history.model().index(0, 1).data() == "En attente"
        assert risk.isHidden()

        clock[0] = cutoff + timedelta(seconds=2)
        publish_signals("breakout:gold:after")
        publish_context()
        QtTest.QTest.qWait(20)
        assert cells(gold)[2] != "Prêt à confirmer"
        awaiting_price = status(gold).transitions[-1]
        assert awaiting_price.state == "waiting"
        assert awaiting_price.at_utc == now()
        assert awaiting_price.hold_until_utc is None
        assert awaiting_price.risk_audit is None
        assert status(gold).transitions == (before_conference, awaiting_price)
        clock[0] += timedelta(seconds=1)
        publish_prices()
        QtTest.QTest.qWait(20)
        assert router.current_key == "dashboard"
        assert cells(gold)[2] == "Prêt à confirmer"
        assert cells(france)[2] == "Bloqué"
        assert tickets.currentIndex().data(QtCore.Qt.UserRole) == gold
        first_gold_ready = status(gold).transitions[-1]
        assert first_gold_ready.state == "ready"
        assert first_gold_ready.at_utc == now()
        assert first_gold_ready.reevaluated
        assert first_gold_ready.valid_until_utc == cutoff + timedelta(minutes=5, seconds=2)
        assert first_gold_ready.risk_audit == status(gold).risk_audit
        assert first_gold_ready.risk_audit is not None
        assert first_gold_ready.risk_audit.estimated_loss < first_gold_ready.risk_audit.budget
        france_history = status(france).transitions
        assert france_history[:2] == (first_france_decision, blocked_france_decision)

        clock[0] += timedelta(seconds=1)
        publish_prices()
        QtTest.QTest.qWait(20)
        assert status(gold).transitions == (before_conference, awaiting_price, first_gold_ready)
        assert status(france).transitions == france_history

        clock[0] += timedelta(seconds=QUOTE_FRESHNESS_SECONDS, milliseconds=-200)
        publish_context()
        QtTest.QTest.qWait(20)
        assert cells(gold)[2] == "Prêt à confirmer"
        clock[0] += timedelta(milliseconds=400)
        QtTest.QTest.qWait(250)
        assert cells(gold)[2] != "Prêt à confirmer"
        assert "cotation" in cells(gold)[3].casefold()
        expired_quote = status(gold).transitions[-1]
        assert expired_quote.at_utc == now()
        assert expired_quote.state == "waiting"
        assert expired_quote.risk_audit is None
        assert status(gold).risk_audit is None
        assert risk.isHidden()
        assert history.model().index(0, 1).data() == "En attente"
        old_risk_tooltip = history.model().index(1, 1).data(QtCore.Qt.ToolTipRole)
        assert "Budget" in old_risk_tooltip and "Perte estimée" in old_risk_tooltip
        clock[0] += timedelta(milliseconds=100)
        publish_prices()
        QtTest.QTest.qWait(20)
        assert cells(gold)[2] == "Prêt à confirmer"
        recovered_quote = status(gold).transitions[-1]
        assert recovered_quote.state == "ready"
        assert recovered_quote.risk_audit == first_gold_ready.risk_audit
        assert status(gold).transitions == (
            before_conference, awaiting_price, first_gold_ready, expired_quote, recovered_quote,
        )
        clock[0] += timedelta(milliseconds=100)
        publish_prices(include_gold=False)
        QtTest.QTest.qWait(20)
        assert cells(gold)[2] == "En attente"
        assert "cotation" in cells(gold)[3].casefold()
        clock[0] += timedelta(milliseconds=100)
        publish_prices()
        QtTest.QTest.qWait(20)
        assert cells(gold)[2] == "Prêt à confirmer"
        gold_history = status(gold).transitions
        assert [row.state for row in gold_history] == [
            "waiting", "waiting", "ready", "waiting", "ready", "waiting", "ready",
        ]
        assert [row.at_utc for row in gold_history] == sorted({row.at_utc for row in gold_history})
        assert status(france).transitions[:2] == (first_france_decision, blocked_france_decision)
        assert risk.isVisible()
        assert history.model().rowCount() == len(gold_history)
        assert history.model().index(0, 1).data() == "Prêt à confirmer"
        assert tickets.currentIndex().data(QtCore.Qt.UserRole) == gold
        assert not confirmations
        assert controller.session.orders() == ()
        assert controller.session.position_snapshots() == ()

        panel.open_scanner_ticket_button.click()
        assert router.current_key == "watchlist"
        assert watchlist.tabs.currentWidget() is watchlist.trade_plan_panel
        editor = watchlist.paper_ticket_preparation.draft
        assert editor.execute_button.isEnabled()
        assert editor.last_submission is not None
        intent = editor.last_submission.ticket.intent
        assert intent.product_id == gold
        assert intent.signal_id == "breakout:gold:after"
        assert intent.quantity == Decimal("0.75")
        assert editor.fee_per_unit.value() == 0.15
        assert not confirmations

        editor.execute_button.click()
        assert confirmations == [QtWidgets.QMessageBox.No]
        assert controller.session.orders() == ()
        assert controller.session.position_snapshots() == ()
        QtTest.QTest.qWait(20)
        answer = QtWidgets.QMessageBox.Yes
        editor.execute_button.click()
        assert confirmations == [QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.Yes]
        positions = controller.session.position_snapshots()
        assert len(positions) == 1
        assert len(controller.session.orders()) == 1
        assert positions[0].position.product_id == gold

        router.open_page("dashboard")
        QtTest.QTest.qWait(20)
        assert tickets.model().rowCount() == 1
        tickets.doubleClicked.emit(find_ticket(france))
        assert router.current_key == "watchlist"
        editor = watchlist.paper_ticket_preparation.draft
        assert editor.scanner_signal is not None and editor.scanner_signal.product_epic == france
        assert editor.quantity.value() == 50.0
        assert not editor.execute_button.isEnabled()
        assert len(confirmations) == 2
        assert len(controller.session.orders()) == 1

        router.open_page("dashboard")
        router.set_market_context("DEMO", "DIFFERENT-TEST-ACCOUNT")
        assert tickets.model().rowCount() == 0
        assert history.isHidden() and risk.isHidden()
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize("held", (False, True), ids=("expired", "withdrawn-during-calendar-hold"))
def test_scanner_draft_archives_without_an_order(monkeypatch, tmp_path, held):
    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.app.projections.scanner_projection import empty_scanner_projection
    from trading_ig_assistant.app.qt_paper_session_controller import PaperSessionController
    from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
    from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
    from trading_ig_assistant.persistence.repositories import (
        JournalEventRepository,
        TradeProposalRepository,
    )
    from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
    from trading_ig_assistant.services.research_read_model_service import ResearchReadModelService
    from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    app = _application()
    clock = [NOW]
    expires = NOW + timedelta(minutes=5)
    conference = NOW + timedelta(minutes=20)
    account_id = "GUI-V2-TEST-ACCOUNT"
    database_path = tmp_path / "scanner-unsubmitted.sqlite"

    def now():
        return clock[0]

    def journal(account=account_id, environment="demo"):
        return ResearchReadModelService(SQLiteStore(database_path)).dashboard(
            environment=environment, account_id=account, generated_at_utc=now(),
        )

    runtime = TradingRuntime(now_provider=now)
    generation = runtime.generation_id
    runtime.publish_account_header(replace(
        runtime.read_account_header(), account_id=account_id, ig_environment="demo",
        ig_rest_status="connected", ig_stream_status="live",
    ))
    scanner = empty_scanner_projection(generation, now())
    underlying = GOLD if held else CanonicalUnderlyingId.FRANCE_40
    market = next(row for row in scanner.rows if row.underlying_id == underlying)
    binding = (
        IGProductMarketBinding(
            market.reference_epic, GOLD, market.reference_epic, provenance=("test:binding",),
        )
        if held else _binding()
    )
    epic = binding.product_epic
    signal_id = "breakout:gold:archive" if held else "breakout:france:archive"
    controller = PaperSessionController(
        runtime=runtime, database_path=database_path, now_provider=now,
    )
    window = MainWindowV2(
        config=AppConfig(product_market_bindings=(binding,)),
        facade=RuntimeUIFacade(runtime),
        paper_session_controller=controller,
        research_read_model_service=ResearchReadModelService(SQLiteStore(database_path)),
    )
    router = window.router
    requests = []
    router.scanner_draft_archival_requested.connect(requests.append)
    observed = []
    router.scanner_draft_observed.connect(observed.append)

    def publish_prices():
        product = _gold_product(epic, now()) if held else _product(received_at=now())
        router.set_catalogue_snapshot(CatalogueVM(
            generation_id=generation, query=None, rows=(product,),
            availability=Availability.READY, generated_at_utc=now(), kind="inventory",
        ))

    try:
        window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        window.show()
        window._activate_watchlist_context("DEMO", account_id)
        router.open_page("watchlist")
        watchlist = window.findChild(WatchlistPage)
        assert watchlist is not None
        monkeypatch.setattr(watchlist, "_now", now)
        router.set_market_data_status(
            rest_status="connected", stream_status="live", generation_id=generation,
        )
        publish_prices()
        router.set_followed_product_epics((epic,))
        context = (
            _fomc_watch(now(), conference) if held else MarketWatchSnapshot(
                False, False, False, (), (), sentiments=(_neutral_france(now()),),
            )
        )
        router.set_market_watch_snapshot(context)
        row = _scanner_candidate(market, now=now(), epic=epic, signal_id=signal_id)
        router.set_scanner_snapshot(replace(scanner, rows=(row,)))
        watchlist.technical_table.cellDoubleClicked.emit(0, 0)
        deadline = monotonic() + 5
        while not journal().scanner_draft_observations and monotonic() < deadline:
            QtTest.QTest.qWait(20)
        assert journal().proposals == ()
        current = journal()
        (previous_review,) = current.scanner_draft_observations
        assert previous_review.scanner_review_audit is not None
        first_step = previous_review.scanner_review_audit.steps[0]
        assert first_step.state == ("waiting" if held else "ready")
        if held:
            assert first_step.reason_codes == ("CALENDAR_HOLD",)
            assert first_step.calendar_title == "FOMC Press Conference"
            assert first_step.hold_until_utc == conference + timedelta(minutes=15)
        (first_observation,) = observed
        router.scanner_draft_observed.emit(first_observation)
        router.scanner_draft_observed.emit(replace(
            first_observation, generation_id=generation + 1, strategy_id="stale-generation",
        ))
        router.scanner_draft_observed.emit(replace(
            first_observation, account_ref="ig-account:other",
        ))
        QtTest.QTest.qWait(80)
        persisted_events_store = SQLiteStore(database_path)
        persisted_events_store.initialize()
        persisted_events = JournalEventRepository(persisted_events_store)
        assert len(persisted_events.list_events()) == 1
        assert journal(account="DIFFERENT-TEST-ACCOUNT").scanner_draft_observations == ()
        assert journal(environment="live").scanner_draft_observations == ()
        restart = DashboardPage(window.language)
        restart.simulation_monitoring.set_research(current)
        panel = restart.simulation_monitoring
        assert panel.proposal_table.model().rowCount() == 1
        assert "Préparation précédente" in panel.proposal_table.model().index(0, 2).data()
        assert "à partir d’un nouveau signal" in panel.detail_text.toPlainText()
        assert panel.open_scanner_ticket_button.isHidden()
        restart.deleteLater()

        clock[0] += timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
        router.set_market_watch_snapshot(replace(
            context, sentiments=(_neutral_france(now()),),
        ) if not held else _fomc_watch(now(), conference))
        QtTest.QTest.qWait(20)
        assert journal().proposals == ()
        assert len(watchlist.scanner_ticket_statuses) == 1

        # Cross the original technical validity without new data or an operator action.
        clock[0] = expires - timedelta(milliseconds=200)
        publish_prices()
        QtTest.QTest.qWait(20)
        clock[0] = expires + timedelta(milliseconds=100)
        QtTest.QTest.qWait(250)
        if held:
            assert journal().proposals == ()
            assert len(watchlist.scanner_ticket_statuses) == 1
            preparation = watchlist.paper_ticket_preparation
            assert preparation.back_button.text() == "Écarter le ticket"
            insert_transition = TradeProposalRepository._insert_proposal_transition

            def unavailable_on_terminal(connection, transition):
                if transition.to_state.value == "cancelled":
                    raise OSError("test interrupted the write before the final transition")
                insert_transition(connection, transition)

            with monkeypatch.context() as retry:
                retry.setattr(TradeProposalRepository, "_insert_proposal_transition",
                              staticmethod(unavailable_on_terminal))
                preparation.back_button.click()
            assert journal().proposals == ()
            assert len(watchlist.scanner_ticket_statuses) == 1
            assert controller.session.orders() == ()
            requests.clear()
            preparation.back_button.click()
            state, reason, filter_value = "cancelled", "SCANNER_TICKET_WITHDRAWN", "withdrawn"
        else:
            state, reason, filter_value = "expired", "SCANNER_TICKET_EXPIRED", "expired"

        (request,) = requests
        controller.archive_scanner_draft(request)
        QtTest.QTest.qWait(20)
        assert watchlist.scanner_ticket_statuses == ()
        assert controller.session.orders() == () and controller.session.position_snapshots() == ()

        reopened = journal()
        assert reopened.scanner_draft_observations == ()
        (proposal,) = reopened.proposals
        assert proposal.state == state and proposal.reason_codes == (reason,)
        assert proposal.instrument_id == epic and proposal.scanner_unsubmitted
        assert proposal.created_at_utc == NOW and proposal.expires_at_utc == expires
        assert proposal.updated_at_utc == now()
        audit = proposal.scanner_review_audit
        assert audit is not None and audit.initial_signal_id == audit.final_signal_id == signal_id
        assert audit.steps[0].state == ("waiting" if held else "ready")
        assert audit.steps[0].hold_until_utc == (
            conference + timedelta(minutes=15) if held else None
        )
        assert (audit.steps[0].risk_audit is None) == held
        assert reopened.positions == ()
        assert {decision.decision for decision in reopened.decisions} == {"detected", state}
        assert all(not row.order_id and not row.position_id for row in reopened.decisions)
        assert journal(account="DIFFERENT-TEST-ACCOUNT").proposals == ()
        assert journal(environment="live").proposals == ()

        router.set_research_dashboard_snapshot(reopened)
        router.open_page("dashboard")
        dashboard = window.findChild(DashboardPage)
        assert dashboard is not None
        panel = dashboard.simulation_monitoring
        dashboard.tabs.setCurrentWidget(panel)
        panel.status_filter.setCurrentIndex(panel.status_filter.findData(filter_value))
        assert panel.proposal_table.model().rowCount() == 1
        detail = panel.detail_text.toPlainText()
        assert "Évaluations du ticket non soumis" in detail
        assert "Dernier signal examiné" in detail
        assert "Signal confirmé" not in detail
    finally:
        window.close()
        deadline = monotonic() + 5
        while window.isVisible() and monotonic() < deadline:
            QtTest.QTest.qWait(20)
        app.processEvents()


def test_router_requests_details_only_for_an_exact_configured_binding() -> None:
    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.shell.page_router import PageRouter

    app = _application()
    language = LanguageManager("fr_FR")
    router = PageRouter(
        QtWidgets.QStackedWidget(),
        language,
        AppConfig(product_market_bindings=(_binding(),)),
    )
    requested: list[ProductRowVM] = []
    router.catalogue_product_details_requested.connect(requested.append)

    product = _product(received_at=datetime.now(UTC))
    router._open_watchlist_product(product)
    assert requested == [product]

    unbound = ProductRowVM(
        **{**product.__dict__, "epic": "IX.D.FTSE.CFD.IP", "name": "FTSE 100"}
    )
    router._open_watchlist_product(unbound)
    assert requested == [product]
    language.close()
    app.processEvents()


def test_v2_local_paper_opening_requires_explicit_confirmation(monkeypatch, tmp_path) -> None:
    from trading_ig_assistant.app.qt_paper_session_controller import PaperSessionController
    from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
    from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    app = _application()
    language = LanguageManager("fr_FR")
    watchlist = WatchlistPage(language)
    watchlist.set_market_context(environment="DEMO", account_id="GUI-V2-TEST-ACCOUNT")
    product = _product(received_at=datetime.now(UTC))
    watchlist.select_catalogue_product(product, _binding())
    preparation = watchlist.paper_ticket_preparation
    preparation._open_draft()
    preparation.draft.evaluate_proposal()
    submission = preparation.draft.last_submission
    assert submission is not None

    runtime = TradingRuntime(now_provider=lambda: submission.quote.observed_at_utc)
    controller = PaperSessionController(
        runtime=runtime,
        database_path=tmp_path / "paper.sqlite",
        now_provider=lambda: submission.quote.observed_at_utc,
    )
    window = MainWindowV2(
        facade=RuntimeUIFacade(runtime),
        paper_session_controller=controller,
    )
    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *_args, **_kwargs: QtWidgets.QMessageBox.No,
    )
    window._confirm_paper_submission(submission)
    assert controller.session.position_snapshots() == ()

    monkeypatch.setattr(
        QtWidgets.QMessageBox,
        "question",
        lambda *_args, **_kwargs: QtWidgets.QMessageBox.Yes,
    )
    window._confirm_paper_submission(submission)
    assert len(controller.session.position_snapshots()) == 1

    window.close()
    watchlist.close()
    language.close()
    app.processEvents()
