from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerSignalVM
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.app.projections.scanner_projection import (
    empty_scanner_projection,
    merge_scanner_candle_progress,
    merge_scanner_reference_quote,
)
from trading_ig_assistant.domain.market_data import Quote

NOW = datetime(2026, 12, 9, 15, tzinfo=UTC)
DEADLINE = NOW + timedelta(minutes=3)
SNAPSHOT = empty_scanner_projection(1, NOW)
MARKET = next(row for row in SNAPSHOT.rows if row.underlying_id == "FRANCE_40")
SIGNAL = ScannerSignalVM(
    signal_id="signal-france-40",
    product_epic="CONFIGURED.OTHER.FRANCE40.EPIC",
    strategy_id="trend_follow",
    side="buy",
    data_state="ready",
    entry_low=Decimal("8080"),
    entry_high=Decimal("8083"),
    invalidation=Decimal("8070"),
    target=Decimal("8091"),
    confidence=None,
    data_quality=Decimal("1"),
    features=(("rsi", Decimal("55")),),
    reason_codes=("TREND_CONFIRMED",),
    provenance=("timeframe:M1",),
    generated_at_utc=NOW - timedelta(minutes=1),
    valid_until_utc=DEADLINE,
)


def _analyzed(row: ScannerMarketRowVM = MARKET, **changes) -> ScannerMarketRowVM:
    return replace(
        replace(
            row,
            recommendation="candidate",
            technical_score=Decimal("75"),
            evaluated_at_utc=NOW,
            observed_candles=MARKET.required_candles,
            strategy_signals=(SIGNAL,),
            selected_signal_id=SIGNAL.signal_id,
            reason_codes=SIGNAL.reason_codes,
        ),
        **changes,
    )


def _project(
    row: ScannerMarketRowVM,
    *,
    time: datetime = NOW,
    rest: str = "connected",
    stream: str = "live",
    paused: bool = False,
):
    return project_scanner_observations(
        replace(SNAPSHOT, rows=(row,), paused=paused),
        now_utc=time,
        rest_status=rest,
        stream_status=stream,
    )[0]


@pytest.mark.parametrize(
    ("rest", "stream", "paused", "state"),
    (
        ("disconnected", "live", False, ScannerObservationState.DISCONNECTED),
        ("connecting", "disconnected", False, ScannerObservationState.DISCONNECTED),
        ("connected", "stale", False, ScannerObservationState.FEED_UNAVAILABLE),
        ("connected", "live", True, ScannerObservationState.PAUSED),
    ),
)
def test_current_signal_is_suppressed_without_active_scanner_scope(rest, stream, paused, state):
    row = _project(_analyzed(), rest=rest, stream=stream, paused=paused)
    assert row.state is state
    assert row.signal is None
    assert row.technical_score is None
    assert row.next_change_at_utc is None


def test_scanner_progress_distinguishes_warm_up_from_pending_evaluation():
    assert _project(MARKET).state is ScannerObservationState.WARMING_UP
    pending = merge_scanner_candle_progress(
        replace(SNAPSHOT, rows=(_analyzed(),)),
        reference_epic=MARKET.reference_epic,
        observed_candles=MARKET.required_candles + 1,
        required_candles=MARKET.required_candles,
        generated_at_utc=NOW,
    )
    assert pending is not None
    assert pending.rows[0].strategy_signals == (SIGNAL,)
    row = _project(pending.rows[0])
    assert row.state is ScannerObservationState.EVALUATING
    assert row.signal is None


def test_fresh_score_stays_tied_to_its_exact_signal_and_expires_at_deadline():
    row = _project(_analyzed(), time=DEADLINE - timedelta(microseconds=1))
    assert row.state is ScannerObservationState.CANDIDATE
    assert row.reference_epic != SIGNAL.product_epic
    assert row.signal is SIGNAL
    assert row.technical_score == Decimal("75")
    assert row.next_change_at_utc == DEADLINE

    new_quote = merge_scanner_reference_quote(
        replace(SNAPSHOT, rows=(_analyzed(),)),
        quote=Quote(epic=MARKET.reference_epic, bid=8100, offer=8101),
        received_at_utc=DEADLINE,
    )
    assert new_quote is not None and new_quote.availability is Availability.WARMING_UP
    assert new_quote.rows[0].evaluated_at_utc == NOW
    expired = _project(new_quote.rows[0], time=DEADLINE)
    assert expired.state is ScannerObservationState.EXPIRED
    assert expired.signal is None
    assert expired.technical_score is None


def test_contradictory_current_strategies_suppress_direction_until_opposite_signal_expires():
    opposing_deadline = NOW + timedelta(minutes=1)
    opposing = replace(SIGNAL, signal_id="opposing", side="sell", valid_until_utc=opposing_deadline)
    analysis = _analyzed(strategy_signals=(SIGNAL, opposing), recommendation="watch")
    conflict = _project(analysis)
    assert conflict.state is ScannerObservationState.CONFLICT
    assert conflict.signal is None
    assert conflict.next_change_at_utc == opposing_deadline
    watch = _project(analysis, time=opposing_deadline)
    assert watch.state is ScannerObservationState.WATCH
    assert watch.signal is SIGNAL
    assert watch.next_change_at_utc == DEADLINE


def test_context_veto_and_real_flat_evaluation_report_waiting_evidence_until_it_expires():
    restriction = _project(_analyzed(context_safety_veto=True, context_reason_codes=("EVENT",)))
    assert restriction.state is ScannerObservationState.RESTRICTED
    assert restriction.signal is SIGNAL
    assert restriction.reason_codes == ("TREND_CONFIRMED", "EVENT")
    assert restriction.next_change_at_utc == DEADLINE

    flat = replace(SIGNAL, side="flat")
    wait = _project(_analyzed(strategy_signals=(flat,), recommendation="no_trade"))
    assert wait.state is ScannerObservationState.WAIT
    assert wait.signal is flat
    assert wait.next_change_at_utc == DEADLINE


def test_future_unselected_or_stale_evidence_cannot_be_promoted_to_a_fresh_signal():
    future = replace(SIGNAL, generated_at_utc=NOW + timedelta(seconds=1))
    stale_quote = replace(MARKET.quote_provenance, availability=Availability.STALE)
    for analysis in (
        _analyzed(strategy_signals=(future,)),
        _analyzed(selected_signal_id=None),
        _analyzed(quote_provenance=stale_quote),
    ):
        unavailable = _project(analysis)
        assert unavailable.state is ScannerObservationState.UNAVAILABLE
        assert unavailable.signal is None

    alternative = replace(
        SIGNAL, signal_id="alternative", valid_until_utc=DEADLINE + timedelta(minutes=1)
    )
    expired = _project(_analyzed(strategy_signals=(SIGNAL, alternative)), time=DEADLINE)
    assert expired.state is ScannerObservationState.EXPIRED
    assert expired.signal is None
