from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.app.projections.catalogue import (
    build_catalogue_projection,
    mark_stream_rows_stale,
    merge_catalogue_product_details,
    merge_live_quote,
)
from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
from trading_ig_assistant.app.projections.scanner_projection import (
    build_scanner_projection,
    merge_scanner_candle_progress,
    merge_scanner_reference_quote,
)
from trading_ig_assistant.app.projections.workspace_scanner_readiness import (
    project_scanner_readiness,
)
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS, Quote
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductType, TradableProduct
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

_NOW = datetime(2026, 12, 13, 0, 5, tzinfo=UTC)
_FRANCE_40 = dict(INITIAL_IG_REFERENCE_EPICS)[CanonicalUnderlyingId.FRANCE_40]
_MISSING_EVIDENCE = (
    "EXECUTION_COST_INPUT_MISSING", "MISSING_EXECUTION_COST", "MISSING_CONTEXT",
    "MARKET_RISK_UNKNOWN",
)


def _product(epic: str = _FRANCE_40) -> TradableProduct:
    return TradableProduct(
        epic, "France 40", ProductType.CASH_OR_DFB, status="CLOSED", bid=8000, offer=8002,
    )


def _catalogue(*products: TradableProduct, source: str = "local-discovery-cache"):
    return build_catalogue_projection(
        generation_id=0, query=None, products=products, generated_at_utc=_NOW, source=source,
    )


def _readiness(catalogue, *, at=_NOW, header=None, scanner=None, sentiments=()):
    if scanner is None:
        scanner = build_scanner_projection(
            generation_id=catalogue.generation_id, catalogue=catalogue, generated_at_utc=_NOW,
        )
    if header is None:
        header = replace(
            TradingRuntime(now_provider=lambda: at).read_account_header(),
            ig_rest_status="connected", ig_stream_status="live",
        )
    return project_scanner_readiness(scanner, catalogue, header, now_utc=at, sentiments=sentiments)


def _france_40(rows):
    return next(row for row in rows if row.name == "France 40")


def _scanner_with_reference_quote(catalogue, *, observed_candles=24):
    scanner = build_scanner_projection(
        generation_id=0, catalogue=catalogue, generated_at_utc=_NOW,
    )
    tick = Quote(_FRANCE_40, 8000, 8002, timestamp_ms=int(_NOW.timestamp() * 1000))
    with_quote = merge_scanner_reference_quote(scanner, quote=tick, received_at_utc=_NOW)
    assert with_quote is not None
    progress = merge_scanner_candle_progress(
        with_quote, reference_epic=_FRANCE_40, observed_candles=observed_candles,
        required_candles=24, generated_at_utc=_NOW,
    )
    assert progress is not None
    return progress


def _scanner_with_evaluation(catalogue, *, side="buy", expires_at=None, reasons=_MISSING_EVIDENCE):
    scanner = _scanner_with_reference_quote(catalogue)
    signal = ScannerSignalVM(
        signal_id="directional-signal", product_epic=_FRANCE_40, strategy_id="trend",
        side=side, data_state="ready", entry_low=None, entry_high=None, invalidation=None,
        target=None, confidence=None, data_quality=None, features=(), reason_codes=(),
        provenance=(), generated_at_utc=_NOW - timedelta(minutes=1),
        valid_until_utc=expires_at if expires_at is not None else _NOW + timedelta(minutes=5),
    )
    return replace(scanner, rows=tuple(
        replace(
            row, evaluated_at_utc=_NOW, selected_signal_id=signal.signal_id,
            recommendation="no_trade", strategy_signals=(signal,),
            reason_codes=reasons,
        ) if row.reference_epic == _FRANCE_40 else row
        for row in scanner.rows
    ))


def test_sunday_connection_exposes_reference_coverage_without_inventing_closed_status():
    rows = _readiness(_catalogue(_product("OTHER-EPIC")))
    assert len(rows) == len(INITIAL_IG_REFERENCE_EPICS)
    assert all(row.state == "await_quote" for row in rows)
    assert all(row.observed_candles == 0 < row.required_candles for row in rows)

    stale_orphan = _france_40(_readiness(_catalogue(_product())))
    assert stale_orphan.state == "quote_unverified" and stale_orphan.status_at_utc is None


def test_exact_broker_attestation_is_reported_with_its_own_receipt_and_expires():
    product = _product()
    initial = _catalogue(product)
    observed = merge_catalogue_product_details(
        initial, product=product, market_status="CLOSED", status_received_at_utc=_NOW,
    )
    assert observed is not None
    active = _france_40(_readiness(observed))
    assert active.state == "market_closed" and active.status_at_utc == _NOW

    later = _NOW + timedelta(minutes=5)
    tick = Quote(_FRANCE_40, bid=8000, offer=8002, timestamp_ms=int(_NOW.timestamp() * 1000))
    after_quote_only = merge_live_quote(observed, quote=tick, received_at_utc=later)
    assert after_quote_only is not None
    expired = _france_40(_readiness(after_quote_only, at=later))
    assert expired.state == "quote_stale" and expired.status_at_utc == _NOW


def test_price_dealing_flag_can_attest_a_closure_and_is_cleared_on_stream_reset():
    initial = _catalogue(_product())
    flag = Quote(_FRANCE_40, raw={"DLG_FLAG": "CLOSED ", "DELAY": 0})
    streamed = merge_live_quote(initial, quote=flag, received_at_utc=_NOW)
    assert streamed is not None
    assert _france_40(_readiness(streamed)).state == "market_closed"

    reconnected = mark_stream_rows_stale(
        streamed, epics=frozenset({_FRANCE_40}), received_at_utc=_NOW,
        reason_code="STREAM_SCOPE_RELEASED",
    )
    assert reconnected is not None
    assert _france_40(_readiness(reconnected)).status_at_utc is None


def test_active_reference_price_reveals_bar_progress_and_other_scope_is_rejected():
    initial = _catalogue(_product())
    tick = Quote(_FRANCE_40, 8000, 8002, timestamp_ms=int(_NOW.timestamp() * 1000))
    active = merge_live_quote(initial, quote=tick, received_at_utc=_NOW)
    assert active is not None
    snapshot = build_scanner_projection(
        generation_id=0, catalogue=active, generated_at_utc=_NOW,
    )
    progress = merge_scanner_candle_progress(
        snapshot, reference_epic=_FRANCE_40, observed_candles=3, required_candles=24,
        generated_at_utc=_NOW,
    )
    assert progress is not None
    france = _france_40(_readiness(active, scanner=progress))
    assert (france.state, france.observed_candles, france.required_candles) == ("warming_up", 3, 24)

    header = TradingRuntime(now_provider=lambda: _NOW).read_account_header()
    assert _france_40(_readiness(active, scanner=progress, header=header)).state == "disconnected"
    assert _readiness(active, scanner=progress, header=replace(header, generation_id=1)) == ()


def test_current_technical_direction_shows_verified_blockers_and_keeps_data_gap_state():
    catalogue = _catalogue(_product())
    evaluation = _scanner_with_evaluation(catalogue)
    row = _france_40(_readiness(catalogue, scanner=evaluation))
    assert row.state == "restricted"
    assert row.side is SignalSide.BUY
    assert row.blockers == (
        "execution_cost_input_missing", "missing_context", "missing_market_risk",
    )

    gap = _scanner_with_evaluation(catalogue, reasons=(*_MISSING_EVIDENCE, "DATA_DISCONTINUOUS"))
    row_with_gap = _france_40(_readiness(catalogue, scanner=gap))
    assert row_with_gap.state == "data_discontinuous"
    assert row_with_gap.blockers == row.blockers


def test_unqualified_signal_retains_cost_and_the_current_date_only_event():
    catalogue = _catalogue(_product())
    evaluation = _scanner_with_evaluation(catalogue, reasons=(
        "MISSING_CONTEXT", "MISSING_MARKET_RISK", "EXECUTION_COST_PERCENT:46.04",
    ))
    market = CanonicalUnderlyingId.FRANCE_40
    event = WatchItem(
        "unknown-hour", "Inflation (HICP)", "Eurostat",
        "https://ec.europa.eu/eurostat/web/main/news/release-calendar",
        ContextCategory.INFLATION, _NOW, scheduled_date=_NOW.date(), markets=(market,),
    )
    sentiment = score_market_sentiment(market, (event,), as_of_utc=_NOW, calendar_covered=True)
    row = _france_40(_readiness(catalogue, scanner=evaluation, sentiments=(sentiment,)))
    assert row.ranking_score is None and row.execution_cost_percent == Decimal("46.04")
    assert row.calendar_event == event and row.calendar_hold_until_utc is None
    expired = _france_40(_readiness(
        catalogue, scanner=evaluation, at=_NOW + timedelta(seconds=30), sentiments=(sentiment,),
    ))
    assert expired.calendar_event is None


@pytest.mark.parametrize(
    ("score_reason", "blocker"),
    [("BELOW_WATCH_THRESHOLD", "below_watch_threshold"), ("COMPONENT_VETO", "component_veto")],
)
def test_readiness_distinguishes_a_rejected_directional_signal_from_a_flat_market(
    score_reason, blocker,
):
    catalogue = _catalogue(_product())
    evaluation = _scanner_with_evaluation(catalogue, side="sell", reasons=(score_reason,))
    row = _france_40(_readiness(catalogue, scanner=evaluation))
    assert row.state == "restricted"
    assert row.side is SignalSide.SELL
    assert row.blockers == (blocker,)


def test_diagnostics_respect_closure_freshness_and_signal_scope():
    product = _product()
    catalogue = _catalogue(product)
    evaluation = _scanner_with_evaluation(catalogue)
    closed = merge_catalogue_product_details(
        catalogue, product=product, market_status="CLOSED", status_received_at_utc=_NOW,
    )
    assert closed is not None
    late = _NOW + timedelta(seconds=QUOTE_FRESHNESS_SECONDS + 1)
    expired = _scanner_with_evaluation(catalogue, expires_at=_NOW)
    flat = _scanner_with_evaluation(catalogue, side="flat")
    for row, state in (
        (_france_40(_readiness(closed, scanner=evaluation)), "market_closed"),
        (_france_40(_readiness(catalogue, scanner=expired)), "expired"),
        (_france_40(_readiness(catalogue, scanner=flat)), "wait"),
    ):
        assert row.state == state
        assert row.blockers == ()
        assert row.side is None

    active = _france_40(_readiness(catalogue, at=late, scanner=evaluation))
    assert active.state == "restricted" and active.price_state is None
    assert active.quote_at_utc is None and active.reference_received_at_utc == _NOW
    stale_reference = _france_40(_readiness(
        catalogue, at=_NOW + timedelta(minutes=2, seconds=1), scanner=evaluation,
    ))
    assert stale_reference.state == "restricted"
    assert stale_reference.price_state == "reference_reception_stale"
    assert stale_reference.blockers == active.blockers

    header = TradingRuntime(now_provider=lambda: _NOW).read_account_header()
    assert _readiness(catalogue, scanner=evaluation, header=replace(header, generation_id=1)) == ()


def test_current_reference_receipt_does_not_make_an_exact_broker_price_fresh():
    stale_observation = int((_NOW - timedelta(seconds=31)).timestamp() * 1000)
    catalogue = merge_live_quote(
        _catalogue(_product()), quote=Quote(_FRANCE_40, 8000, 8002, timestamp_ms=stale_observation),
        received_at_utc=_NOW,
    )
    assert catalogue is not None
    evaluation = _scanner_with_evaluation(catalogue)
    row = _france_40(_readiness(catalogue, scanner=evaluation))
    assert row.state == "restricted" and row.price_state == "quote_stale"
    assert row.quote_at_utc == _NOW - timedelta(seconds=31)
    assert row.reference_received_at_utc == _NOW


def test_old_reference_and_snapshot_cannot_qualify_the_reference_reception():
    catalogue = _catalogue(_product())
    fresh = Quote(_FRANCE_40, 8000, 8002, timestamp_ms=int(_NOW.timestamp() * 1000))
    scanner = build_scanner_projection(
        generation_id=catalogue.generation_id, catalogue=catalogue, generated_at_utc=_NOW,
    )
    baseline = _france_40(_readiness(catalogue, scanner=scanner))
    assert merge_scanner_reference_quote(
        scanner, quote=replace(fresh, snapshot=True), received_at_utc=_NOW,
    ) is None
    assert baseline.reference_received_at_utc is None

    old = _NOW - timedelta(minutes=3)
    chart = merge_scanner_reference_quote(
        scanner, quote=replace(fresh, timestamp_ms=int(old.timestamp() * 1000)),
        received_at_utc=_NOW,
    )
    assert chart is not None
    status = _france_40(_readiness(catalogue, scanner=chart))
    assert status.state == "reference_reception_stale"
    assert status.quote_at_utc is None


def test_reference_fiche_requires_ready_candles_and_same_generation_catalogue():
    catalogue = _catalogue(_product("OTHER-EPIC"))
    ready = _scanner_with_reference_quote(catalogue)
    assert _france_40(_readiness(catalogue, scanner=ready)).state == "reference_missing"
    assert _france_40(_readiness(_catalogue(_product()), scanner=ready)).state == "evaluating"
    other_scope = replace(catalogue, generation_id=1)
    assert _france_40(_readiness(other_scope, scanner=ready)).state == "evaluating"

    warming = _scanner_with_reference_quote(catalogue, observed_candles=23)
    assert _france_40(_readiness(catalogue, scanner=warming)).state == "warming_up"


def test_daily_desk_shows_current_execution_blocker_before_advisory_status():
    from PyQt5 import QtCore, QtWidgets

    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
    from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
    from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow
    from trading_ig_assistant.ui.pages.trading_workspace_presenter import render_scanner_readiness

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    catalogue = _catalogue(_product())
    header = replace(
        TradingRuntime(now_provider=lambda: _NOW).read_account_header(),
        ig_rest_status="connected", ig_stream_status="live", ig_environment="DEMO",
        account_id="FAKE", product_account_type="CFD",
    )
    scanner = _scanner_with_evaluation(catalogue)
    exact = replace(
        _france_40(scanner.rows),
        reason_codes=("MISSING_EXECUTION_COST", "CFD_FX_QUOTE_MISSING", "MISSING_CONTEXT"),
    )
    language = LanguageManager()
    desk = DailyWorkspace(language, AppConfig())
    desk.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    desk.split.addWidget(desk.right)
    try:
        desk.set_session(header)
        desk.set_market(followed=(FollowedMarketRow(_FRANCE_40, "France 40"),))
        desk.set_catalogue(catalogue)
        for row in (exact, replace(exact, reason_codes=(), ranking_score=Decimal("72.06"))):
            render_scanner_readiness(
                desk, replace(scanner, execution_rows=(row,)), catalogue, header,
                language=language, now=_NOW, followed_epics=frozenset({_FRANCE_40}),
                candidate_threshold=Decimal(75),
            )
            app.processEvents()
            cell = desk.followed_table.model().index(0, 6)
            if row.ranking_score is None:
                assert "Scanner bloqué · Cours de change" in cell.data()
                assert "Contexte du marché" in desk.scanner_info.toPlainText()
                assert cell.data(QtCore.Qt.ForegroundRole).name() == "#ff9da1"
                desk.list_filter.setCurrentIndex(1)
                assert desk.followed_table.model().rowCount() == 0
                desk.list_filter.setCurrentIndex(0)
            else:
                assert "72,06 < 75,00" in cell.data()
                assert cell.data(QtCore.Qt.ForegroundRole).name() == "#f8cb82"
        desk.set_session(replace(header, generation_id=1))
        assert not desk._scanner_summaries and not desk._scanner_blocked
    finally:
        desk.close()
