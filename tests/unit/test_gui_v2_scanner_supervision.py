from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic

from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.research_dashboard import ResearchDashboardVM
from trading_ig_assistant.app.projections.scanner import ScannerSignalVM, ScannerVM
from trading_ig_assistant.app.projections.scanner_projection import (
    empty_scanner_projection,
    merge_scanner_candle_progress,
)
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchResult,
    WatchSource,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
from trading_ig_assistant.ui.shell.page_router import PageRouter

FRANCE_40 = CanonicalUnderlyingId.FRANCE_40.value
GOLD = CanonicalUnderlyingId.SPOT_GOLD


def _scanner_signal(
    snapshot: ScannerVM,
    underlying_id: str,
    *,
    evaluated_at: datetime,
    valid_until: datetime,
    side: str = "buy",
    recommendation: str = "candidate",
    reason: str = "TREND_CONFIRMED",
    score: str = "78",
) -> ScannerVM:
    row = next(item for item in snapshot.rows if item.underlying_id == underlying_id)
    directional = side != "flat"
    stop, target = ("8298", "8272") if side == "sell" else ("8272", "8298")
    signal = ScannerSignalVM(
        signal_id=f"fixture-{underlying_id}-{side}",
        product_epic=row.reference_epic,
        strategy_id="trend_follow",
        side=side,
        data_state="ready",
        entry_low=Decimal("8280") if directional else None,
        entry_high=Decimal("8282") if directional else None,
        invalidation=Decimal(stop) if directional else None,
        target=Decimal(target) if directional else None,
        confidence=Decimal("0.7"),
        data_quality=Decimal("0.9"),
        features=(("rsi", Decimal("54.5")),),
        reason_codes=(reason,),
        provenance=("chart:STREAM", "timeframe:M1"),
        generated_at_utc=evaluated_at - timedelta(seconds=1),
        valid_until_utc=valid_until,
    )
    ready = replace(
        row,
        observed_candles=row.required_candles,
        technical_score=Decimal(score),
        signal_direction={"buy": "bullish", "sell": "bearish", "flat": "neutral"}[side],
        recommendation=recommendation,
        reason_codes=(reason,),
        evaluated_at_utc=evaluated_at,
        strategy_signals=(signal,),
        selected_signal_id=signal.signal_id,
    )
    return replace(
        snapshot,
        rows=tuple(ready if item is row else item for item in snapshot.rows),
        availability=Availability.READY,
        generated_at_utc=evaluated_at,
    )


def _market_cells(
    model: QtCore.QAbstractItemModel, name: str, role: int = QtCore.Qt.DisplayRole
) -> tuple[str, ...]:
    for row in range(model.rowCount()):
        if model.index(row, 0).data() == name:
            return tuple(
                str(model.index(row, column).data(role)) for column in range(model.columnCount())
            )
    return ()


def _wait_for(check: Callable[[], bool], *, timeout: float = 4) -> None:
    deadline = monotonic() + timeout
    while not check() and monotonic() < deadline:
        QtTest.QTest.qWait(20)
    assert check()


def _fed_events(now: datetime) -> tuple[WatchItem, WatchItem]:
    publication = WatchItem(
        "fixture:fed-release",
        "Federal Reserve lowers the target range for the federal funds rate",
        "Federal Reserve",
        "https://www.federalreserve.gov/newsevents/pressreleases/monetary-example.htm",
        ContextCategory.CENTRAL_BANK,
        now,
        published_at_utc=now - timedelta(hours=1),
        markets=(GOLD,),
    )
    conference = WatchItem(
        "fixture:fed-conference",
        "FOMC Press Conference",
        "Federal Reserve",
        "https://www.federalreserve.gov/newsevents/calendar.htm",
        ContextCategory.CENTRAL_BANK,
        now,
        scheduled_at_utc=now.replace(second=0, microsecond=0) + timedelta(minutes=20),
        tags=("fomc",),
        markets=(GOLD,),
    )
    return publication, conference


def _fed_watch(now: datetime, *events: WatchItem) -> MarketWatchSnapshot:
    coverage = WatchSourceState(
        "fed-fomc-calendar",
        "Federal Reserve",
        "calendar",
        interval_seconds=3600,
        status="available",
        last_attempt_at_utc=now,
        last_success_at_utc=now,
        next_due_at_utc=now + timedelta(hours=1),
    )
    sentiment = score_market_sentiment(
        GOLD,
        events,
        as_of_utc=now,
        horizon=SentimentHorizon.INTRADAY,
        calendar_covered=True,
    )
    return MarketWatchSnapshot(False, False, False, events, (coverage,), sentiments=(sentiment,))


def test_scanner_supervision_shows_fed_wait_before_favorable_news_and_preserves_signal():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    stack = QtWidgets.QStackedWidget()
    stack.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    language = LanguageManager("fr_FR")
    router = PageRouter(stack, language)
    now = datetime.now(UTC)
    snapshot = empty_scanner_projection(11, now)
    gold = next(row for row in snapshot.rows if row.underlying_id == GOLD.value)
    france = next(row for row in snapshot.rows if row.underlying_id == FRANCE_40)
    for market in (gold, france):
        snapshot = _scanner_signal(
            snapshot,
            market.underlying_id,
            evaluated_at=now,
            valid_until=now + timedelta(minutes=5),
        )
    publication, conference = _fed_events(now)
    assert conference.scheduled_at_utc is not None
    hold_until = conference.scheduled_at_utc + timedelta(minutes=15)
    emitted = []
    router.paper_submission_requested.connect(emitted.append)

    try:
        router.set_market_watch_snapshot(_fed_watch(now, publication, conference))
        router.set_market_data_status(
            rest_status="connected", stream_status="live", generation_id=11
        )
        router.set_scanner_snapshot(snapshot)
        router.open_page("dashboard")
        page = stack.currentWidget()
        assert isinstance(page, DashboardPage)
        panel = page.simulation_monitoring
        page.tabs.setCurrentWidget(panel)
        stack.resize(1020, 720)
        stack.show()
        app.processEvents()
        model = panel.scanner_table.model()
        _wait_for(lambda: bool(_market_cells(model, gold.name)))

        def select(name: str) -> None:
            index = next(
                model.index(row, 0) for row in range(model.rowCount())
                if model.index(row, 0).data() == name
            )
            panel.scanner_table.setCurrentIndex(index)

        select(gold.name)
        _wait_for(lambda: "FOMC Press Conference" in panel.scanner_status.text())
        assert "En attente" in panel.scanner_status.text()
        assert "Federal Reserve" in panel.scanner_status.text()
        assert hold_until.strftime("%H:%M") in panel.scanner_status.text()
        assert "+29" in panel.scanner_status.text()
        cells = _market_cells(model, gold.name)
        assert "Achat à examiner" in cells[1]
        assert cells[2] == "78/100"

        select(france.name)
        assert "FOMC Press Conference" not in panel.scanner_status.text()
        assert "+29" not in panel.scanner_status.text()

        select(gold.name)
        router.set_market_watch_snapshot(_fed_watch(now, publication))
        _wait_for(lambda: "Actualité alignée" in panel.scanner_status.text())
        assert "FOMC Press Conference" not in panel.scanner_status.text()
        assert "+29" in panel.scanner_status.text()

        contrary = replace(
            publication,
            title="Federal Reserve raises the target range for the federal funds rate",
        )
        router.set_market_watch_snapshot(_fed_watch(now, contrary))
        _wait_for(lambda: "-29" in panel.scanner_status.text())
        assert "En attente" in panel.scanner_status.text()

        future = now + timedelta(minutes=10)
        router.set_market_watch_snapshot(
            _fed_watch(future, replace(publication, observed_at_utc=future))
        )
        _wait_for(lambda: "-29" not in panel.scanner_status.text())
        assert "+29" not in panel.scanner_status.text()
        assert panel.proposal_table.model().rowCount() == 0
        assert emitted == []
    finally:
        stack.close()
        language.close()
        app.processEvents()


def test_scanner_supervision_loads_cached_watch_before_macro_without_polling(tmp_path):
    from trading_ig_assistant.app.qt_market_watch_controller import MarketWatchController
    from trading_ig_assistant.persistence.repositories import JournalEventRepository
    from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
    from trading_ig_assistant.services.market_watch_service import MarketWatchService
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    now = datetime.now(UTC)
    _, conference = _fed_events(now)
    polls = []

    def fake_poll(at: datetime) -> WatchResult:
        polls.append(at)
        return WatchResult((conference,))

    store = SQLiteStore(tmp_path / "scanner-watch.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    source = WatchSource("fed-fomc-calendar", "Federal Reserve", "calendar", 3600, fake_poll)
    capture = MarketWatchService((source,), journal, now=lambda: now)
    capture.collect(discovery_enabled=False, cancelled=lambda: False)
    assert polls == [now]
    polls.clear()

    reader = MarketWatchService((source,), journal, now=lambda: now)
    controller = MarketWatchController(reader)
    snapshots = []
    controller.snapshot_changed.connect(snapshots.append)
    window = MainWindowV2(market_watch_controller=controller)
    try:
        _wait_for(lambda: bool(snapshots and snapshots[-1].events))
        assert snapshots[-1].events[0].title == conference.title
        assert window.router.current_key == "dashboard"
        assert polls == []
    finally:
        window.close()
        app.processEvents()


def test_scanner_supervision_follows_the_matching_feed_and_retires_an_expired_signal() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    stack = QtWidgets.QStackedWidget()
    stack.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    language = LanguageManager("fr_FR")
    router = PageRouter(stack, language)
    now = datetime.now(UTC)
    snapshot = empty_scanner_projection(11, now)
    france = next(row for row in snapshot.rows if row.underlying_id == FRANCE_40)
    warmup = merge_scanner_candle_progress(
        snapshot,
        reference_epic=france.reference_epic,
        observed_candles=5,
        required_candles=24,
        generated_at_utc=now,
    )
    assert warmup is not None

    try:
        router.set_market_data_status(
            rest_status="connected", stream_status="live", generation_id=11
        )
        router.set_scanner_snapshot(warmup)
        router.set_research_dashboard_snapshot(ResearchDashboardVM(now, (), (), ()))
        router.open_page("dashboard")
        page = stack.currentWidget()
        assert isinstance(page, DashboardPage)
        panel = page.simulation_monitoring
        page.tabs.setCurrentWidget(panel)
        stack.resize(1020, 720)
        stack.show()
        app.processEvents()

        model = panel.scanner_table.model()
        assert model.rowCount() == 5

        def cell(column: int) -> str:
            market = _market_cells(model, france.name)
            return market[column] if market else ""

        assert "Préchauffage" in cell(1)
        assert "5/24" in cell(-1)
        assert panel.proposal_table.model().rowCount() == 0
        assert panel.open_scanner_ticket_button.isHidden()
        assert not [
            button for button in panel.findChildren(QtWidgets.QPushButton)
            if button.isVisible() and button.text()
        ]

        now = datetime.now(UTC)
        active = _scanner_signal(
            warmup, FRANCE_40, evaluated_at=now, valid_until=now + timedelta(seconds=1)
        )
        router.set_scanner_snapshot(active)
        _wait_for(lambda: "Achat à examiner" in cell(1))
        assert "78" in cell(2)
        france_index = next(
            model.index(index, 0)
            for index in range(model.rowCount())
            if model.index(index, 0).data() == france.name
        )
        panel.scanner_table.setCurrentIndex(france_index)
        assert "Valeurs suivies → Analyse technique" in panel.scanner_status.text()
        assert "réévaluation dans le ticket" in panel.scanner_status.text()
        details = _market_cells(model, france.name, QtCore.Qt.ToolTipRole)[0]
        assert france.reference_epic in details and "trend_follow" in details and "UTC" in details
        assert panel.proposal_table.model().rowCount() == 0
        _wait_for(lambda: "Expiré" in cell(1))
        assert "78" not in cell(2)

        now = datetime.now(UTC)
        active = _scanner_signal(
            warmup, FRANCE_40, evaluated_at=now, valid_until=now + timedelta(minutes=5)
        )
        router.set_scanner_snapshot(active)
        _wait_for(lambda: "Achat à examiner" in cell(1))
        router.set_market_data_status(
            rest_status="connected", stream_status="stale", generation_id=11
        )
        _wait_for(lambda: "Achat à examiner" not in cell(1))
        assert "78" not in cell(2)
        router.set_market_data_status(
            rest_status="connected", stream_status="live", generation_id=11
        )
        router.set_scanner_snapshot(active)
        _wait_for(lambda: "Achat à examiner" in cell(1))

        blocked = replace(
            active,
            rows=tuple(
                replace(row, recommendation="no_trade", reason_codes=("MISSING_CONTEXT",))
                if row.underlying_id == FRANCE_40
                else row
                for row in active.rows
            ),
        )
        router.set_scanner_snapshot(blocked)
        _wait_for(lambda: "Contexte du marché indisponible" in cell(-1))
        assert "Signal écarté au stade du Scanner" in panel.scanner_status.text()
        assert "Achat à examiner" not in cell(1)
        router.set_scanner_snapshot(active)
        _wait_for(lambda: "Achat à examiner" in cell(1))

        router.set_market_data_status(
            rest_status="connected", stream_status="live", generation_id=12
        )
        router.set_scanner_snapshot(active)
        app.processEvents()
        assert "Achat à examiner" not in cell(1)
        router.set_scanner_snapshot(replace(warmup, generation_id=12, generated_at_utc=now))
        _wait_for(lambda: "Préchauffage" in cell(1))
        router.set_scanner_snapshot(active)
        QtTest.QTest.qWait(20)
        assert "Préchauffage" in cell(1)

        language.set_locale("en_US")
        router.retranslate_ui()
        assert page.tabs.tabText(page.tabs.currentIndex()) == "Simulation monitoring"
        assert "Warming up" in cell(1)
    finally:
        stack.close()
        language.close()
        app.processEvents()
