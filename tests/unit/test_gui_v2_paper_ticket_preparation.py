from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.paper_ticket import build_paper_ticket_preparation
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerSignalVM
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import IGProductMarketBinding
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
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
    market: ScannerMarketRowVM, *, now: datetime, epic: str, signal_id: str, side: str = "buy"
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
        valid_until_utc=now + timedelta(minutes=5),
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
        watchlist.set_market_sentiments((replace(
            score_market_sentiment(
                CanonicalUnderlyingId.FRANCE_40, (), as_of_utc=now, calendar_covered=True,
            ),
            score=0, bias=DirectionalBias.NEUTRAL,
        ),))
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
    controller = PaperSessionController(
        runtime=runtime, database_path=tmp_path / "scanner-paper.sqlite", now_provider=now,
    )
    window = MainWindowV2(
        config=AppConfig(product_market_bindings=(binding,)),
        facade=RuntimeUIFacade(runtime),
        paper_session_controller=controller,
    )
    router = window.router

    def catalogue():
        quote = _product(received_at=now())
        product = replace(
            quote, epic=epic, name="Or Spot", asset_class="commodities",
            provenance=replace(quote.provenance, scope=f"ig-stream:{epic}"),
        )
        router.set_catalogue_snapshot(CatalogueVM(
            generation_id=generation, query=None, rows=(product,),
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
        router.open_page("watchlist")
        watchlist = window.findChild(WatchlistPage)
        assert watchlist is not None
        monkeypatch.setattr(watchlist, "_now", now)
        preparation = watchlist.paper_ticket_preparation
        draft = preparation.draft
        monkeypatch.setattr(draft, "_now_provider", now)
        watchlist.set_market_context("DEMO", "GUI-V2-TEST-ACCOUNT")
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
        QtTest.QTest.qWait(20)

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

        draft.execute_button.click()
        assert answers == [QtWidgets.QMessageBox.No]
        assert controller.session.position_snapshots() == ()

        def contrary_on_yes(*_args, **_kwargs):
            answers.append(QtWidgets.QMessageBox.Yes)
            router.set_market_watch_snapshot(_fomc_watch(now(), conference, favorable=False))
            return QtWidgets.QMessageBox.Yes

        monkeypatch.setattr(QtWidgets.QMessageBox, "question", contrary_on_yes)
        draft.execute_button.click()
        assert answers[-1] == QtWidgets.QMessageBox.Yes
        assert controller.session.position_snapshots() == ()

        router.set_market_watch_snapshot(_fomc_watch(now(), conference))
        QtTest.QTest.qWait(20)
        assert draft.execute_button.isEnabled()
        assert controller.session.position_snapshots() == ()
        monkeypatch.setattr(
            QtWidgets.QMessageBox, "question", lambda *_args: QtWidgets.QMessageBox.Yes,
        )
        draft.execute_button.click()
        positions = controller.session.position_snapshots()
        assert len(positions) == 1
        assert positions[0].position.product_id == epic
    finally:
        window.close()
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
