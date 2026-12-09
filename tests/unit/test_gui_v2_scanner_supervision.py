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
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.dashboard_page import DashboardPage
from trading_ig_assistant.ui.shell.page_router import PageRouter

FRANCE_40 = CanonicalUnderlyingId.FRANCE_40.value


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
        assert not panel.findChildren(QtWidgets.QPushButton)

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
        assert "contrôle le prix et le risque" in panel.scanner_status.text()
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
