from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trading_ig_assistant.app.projections.catalogue import empty_catalogue_projection
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerSignalVM
from trading_ig_assistant.app.projections.scanner_context import SCANNER_CONTEXT_MAX_AGE
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.app.projections.scanner_projection import (
    build_scanner_projection,
    empty_scanner_projection,
    merge_scanner_candle_progress,
    merge_scanner_reference_quote,
)
from trading_ig_assistant.app.projections.scanner_ticket_review import review_scanner_ticket
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.historical_context_replay_service import ConsultativeDirection
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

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
    sentiments: tuple[MarketSentiment, ...] = (),
):
    return project_scanner_observations(
        replace(SNAPSHOT, rows=(row,), paused=paused),
        now_utc=time,
        rest_status=rest,
        stream_status=stream,
        sentiments=sentiments,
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
    assert new_quote is not None and new_quote.availability is Availability.READY
    assert new_quote.rows[0].evaluated_at_utc == NOW
    expired = _project(new_quote.rows[0], time=DEADLINE)
    assert expired.state is ScannerObservationState.EXPIRED
    assert expired.signal is None
    assert expired.technical_score is None


def test_quote_and_unrelated_warmup_preserve_evaluated_market_until_generation_changes():
    other = next(row for row in SNAPSHOT.rows if row.reference_epic != MARKET.reference_epic)
    scoped = replace(SNAPSHOT, rows=(_analyzed(), other), availability=Availability.READY)
    with_quote = merge_scanner_reference_quote(
        scoped, quote=Quote(MARKET.reference_epic, 8100, 8101), received_at_utc=NOW,
    )
    assert with_quote is not None and with_quote.availability is Availability.READY
    pending = merge_scanner_candle_progress(
        with_quote, reference_epic=other.reference_epic, observed_candles=2,
        required_candles=other.required_candles, generated_at_utc=NOW,
    )
    assert pending is not None and pending.availability is Availability.READY
    current = build_scanner_projection(
        generation_id=1, catalogue=empty_catalogue_projection(1, NOW),
        generated_at_utc=NOW, previous=replace(pending, paused=True),
    )
    assert current.availability is Availability.READY and current.paused
    row = next(row for row in current.rows if row.reference_epic == MARKET.reference_epic)
    assert row.strategy_signals == (SIGNAL,)
    assert row.reference_chart_provenance is not None
    assert _project(row).state is ScannerObservationState.CANDIDATE

    reset = build_scanner_projection(
        generation_id=2, catalogue=empty_catalogue_projection(1, NOW),
        generated_at_utc=NOW, previous=current,
    )
    assert reset.availability is Availability.UNAVAILABLE and not reset.paused
    row = next(row for row in reset.rows if row.reference_epic == MARKET.reference_epic)
    assert not row.strategy_signals
    assert row.reference_chart_provenance is None


def test_a_current_window_drop_invalidates_old_analysis():
    dropped = merge_scanner_candle_progress(
        replace(SNAPSHOT, rows=(_analyzed(),), availability=Availability.READY),
        reference_epic=MARKET.reference_epic, observed_candles=2,
        required_candles=MARKET.required_candles, generated_at_utc=NOW,
    )
    assert dropped is not None and dropped.availability is Availability.WARMING_UP
    assert dropped.rows[0].evaluated_at_utc is None
    assert dropped.rows[0].technical_score is None
    assert _project(dropped.rows[0]).state is ScannerObservationState.WARMING_UP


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


GOLD = CanonicalUnderlyingId.SPOT_GOLD


def _gold_candidate() -> ScannerMarketRowVM:
    market = next(row for row in SNAPSHOT.rows if row.underlying_id == GOLD)
    signal = replace(SIGNAL, signal_id="gold-signal", product_epic=market.reference_epic)
    return _analyzed(market, strategy_signals=(signal,), selected_signal_id=signal.signal_id)


def _meeting(scheduled_at: datetime) -> WatchItem:
    return WatchItem(
        "meeting",
        "FOMC Meeting",
        "Federal Reserve — FOMC",
        "https://www.federalreserve.gov/newsevents/test.htm",
        ContextCategory.CENTRAL_BANK,
        NOW - timedelta(days=1),
        scheduled_at_utc=scheduled_at,
        tags=("fomc",),
        markets=(GOLD,),
    )


def _rates(direction: str = "lowers", published_at: datetime = NOW) -> WatchItem:
    return WatchItem(
        direction,
        f"Federal Reserve {direction} the target range for the federal funds rate",
        "Federal Reserve",
        f"https://www.federalreserve.gov/newsevents/pressreleases/monetary-{direction}.htm",
        ContextCategory.CENTRAL_BANK,
        published_at,
        published_at_utc=published_at,
        markets=(GOLD,),
    )


def _sentiment(*items: WatchItem, at: datetime = NOW) -> MarketSentiment:
    return score_market_sentiment(GOLD, items, as_of_utc=at, calendar_covered=True)


def test_fed_hold_temporizes_a_current_buy_despite_favorable_news():
    meeting = _meeting(NOW + timedelta(minutes=20))
    after_cut = _sentiment(meeting, _rates())
    observed = _project(_gold_candidate(), sentiments=(after_cut,))
    assert observed.state is ScannerObservationState.CANDIDATE
    result = observed.context
    assert result is not None and result.assessment is after_cut
    assert result.technical_direction is ConsultativeDirection.BUY
    assert result.calendar_direction is ConsultativeDirection.WAIT
    assert result.combined_direction is ConsultativeDirection.WAIT
    assert result.calendar_reason == result.news_reason == "CALENDAR_HOLD"
    assert result.assessment.score == 35
    assert result.assessment.next_event is meeting
    assert result.assessment.hold_until_utc == NOW + timedelta(minutes=35)
    assert observed.next_change_at_utc == NOW + SCANNER_CONTEXT_MAX_AGE


@pytest.mark.parametrize(
    ("articles", "expected_reason", "expected_final"),
    [
        ((_rates(),), "NEWS_CONFIRMS_TECHNICAL", ConsultativeDirection.BUY),
        ((_rates("raises"),), "NEWS_OPPOSES_TECHNICAL", ConsultativeDirection.WAIT),
        ((_rates(), _rates("raises")), "NEWS_CONTRADICTORY", ConsultativeDirection.WAIT),
        ((), "NEWS_EVIDENCE_UNKNOWN", ConsultativeDirection.WAIT),
    ],
)
def test_news_gate_runs_after_the_calendar(articles, expected_reason, expected_final):
    row = _project(_gold_candidate(), sentiments=(_sentiment(*articles),))
    assert row.context is not None
    assert row.context.calendar_direction is ConsultativeDirection.BUY
    assert row.context.calendar_reason == "CALENDAR_PASSED"
    assert row.context.news_reason == expected_reason
    assert row.context.combined_direction is expected_final


def test_crossing_a_fed_boundary_requires_a_fresh_calendar_snapshot():
    opening = NOW + timedelta(seconds=20)
    meeting = _meeting(opening + timedelta(minutes=30))
    prior = _sentiment(meeting, _rates())
    current = _project(_gold_candidate(), sentiments=(prior,))
    assert current.next_change_at_utc == opening
    assert current.context is not None and current.context.combined_direction == "buy"

    elapsed = _project(_gold_candidate(), time=opening, sentiments=(prior,)).context
    assert elapsed is not None and elapsed.assessment is not None
    assert elapsed.calendar_reason == "CALENDAR_COVERAGE_UNKNOWN"
    assert elapsed.assessment.score == 35
    refreshed = _sentiment(meeting, _rates(), at=opening)
    assert _project(
        _gold_candidate(), time=opening, sentiments=(refreshed,)
    ).context.calendar_reason == ("CALENDAR_HOLD")

    ending = _meeting(NOW - timedelta(minutes=15))
    before = NOW - timedelta(seconds=1)
    final_hold = _sentiment(ending, at=before)
    candidate = _gold_candidate()
    candidate = replace(candidate, evaluated_at_utc=before)
    assert _project(candidate, time=before, sentiments=(final_hold,)).next_change_at_utc == NOW
    elapsed = _project(candidate, sentiments=(final_hold,)).context
    assert elapsed is not None and elapsed.assessment is not None
    assert elapsed.calendar_reason == "CALENDAR_COVERAGE_UNKNOWN"
    assert elapsed.assessment.hold_until_utc is None


def test_expiring_news_evidence_does_not_remove_an_attested_fed_hold():
    expires = NOW + timedelta(seconds=4)
    news = _rates(published_at=expires - timedelta(hours=6))
    meeting = _meeting(NOW + timedelta(minutes=20))
    assessment = _sentiment(meeting, news)
    assert _project(_gold_candidate(), sentiments=(assessment,)).next_change_at_utc == expires
    result = _project(_gold_candidate(), time=expires, sentiments=(assessment,)).context
    assert result is not None and result.assessment is not None
    assert result.assessment.score is None and not result.assessment.evidence
    assert result.assessment.next_event is meeting
    assert result.calendar_reason == "CALENDAR_HOLD"


def _ticket_observation(signal: ScannerSignalVM, at: datetime):
    market = _gold_candidate()
    return _project(
        replace(
            market,
            strategy_signals=(signal,),
            selected_signal_id=signal.signal_id,
            evaluated_at_utc=at,
        ),
        time=at,
    )


def test_ticket_waits_after_origin_expiry_and_requires_a_new_closed_candle_and_context():
    origin = _gold_candidate().strategy_signals[0]
    meeting = _meeting(NOW + timedelta(minutes=20))
    incoming = _sentiment(meeting, _rates())
    hold_end = NOW + timedelta(minutes=35)
    result = review_scanner_ticket(
        origin,
        _ticket_observation(origin, NOW),
        market=GOLD,
        assessment=incoming,
        hold_until_utc=None,
        now_utc=NOW,
    )
    assert result.signal is None and result.reason_code == "CALENDAR_HOLD"
    assert result.hold_until_utc == hold_end
    assert result.calendar_event is meeting

    restored_evidence_pending = review_scanner_ticket(
        origin,
        None,
        market=GOLD,
        assessment=None,
        hold_until_utc=result.hold_until_utc,
        now_utc=hold_end - timedelta(seconds=1),
    )
    assert restored_evidence_pending.reason_code == "CALENDAR_HOLD"
    assert restored_evidence_pending.reevaluate_at_utc == hold_end
    assert restored_evidence_pending.calendar_event is None

    before_release = hold_end - timedelta(seconds=1)
    stale = replace(
        origin,
        signal_id="before-release",
        generated_at_utc=before_release,
        valid_until_utc=hold_end + timedelta(minutes=5),
    )
    after_release_report = _sentiment(meeting, _rates(), at=hold_end)
    result = review_scanner_ticket(
        origin,
        _ticket_observation(stale, hold_end),
        market=GOLD,
        assessment=after_release_report,
        hold_until_utc=hold_end,
        now_utc=hold_end,
    )
    assert result.reason_code == "SCANNER_FRESH_SIGNAL_REQUIRED" and result.signal is None

    fresh = replace(stale, signal_id="after-release", generated_at_utc=hold_end)
    observation = _ticket_observation(fresh, hold_end)
    result = review_scanner_ticket(
        origin,
        observation,
        market=GOLD,
        assessment=_sentiment(_rates(), at=before_release),
        hold_until_utc=hold_end,
        now_utc=hold_end,
    )
    assert result.reason_code == "CALENDAR_COVERAGE_UNKNOWN" and result.signal is None
    result = review_scanner_ticket(
        origin,
        observation,
        market=GOLD,
        assessment=after_release_report,
        hold_until_utc=hold_end,
        now_utc=hold_end,
    )
    assert result.reason_code == "SCANNER_READY" and result.signal is fresh


def test_ticket_retains_latest_overlapping_hold_without_a_current_signal():
    origin = _gold_candidate().strategy_signals[0]
    meeting = _meeting(NOW + timedelta(minutes=20))
    conference = replace(
        meeting,
        item_id="conference",
        title="FOMC Press Conference",
        scheduled_at_utc=NOW + timedelta(minutes=40),
    )
    now = NOW + timedelta(minutes=15)
    result = review_scanner_ticket(
        origin,
        None,
        market=GOLD,
        assessment=_sentiment(meeting, conference, _rates(), at=now),
        hold_until_utc=NOW + timedelta(minutes=35),
        now_utc=now,
    )
    assert result.signal is None and result.reason_code == "CALENDAR_HOLD"
    assert result.hold_until_utc == NOW + timedelta(minutes=55)
    assert result.calendar_event is meeting


@pytest.mark.parametrize(
    "changed", ({"side": "sell"}, {"strategy_id": "other"}, {"product_epic": "other"})
)
def test_ticket_does_not_switch_product_strategy_or_direction_after_a_hold(changed):
    origin = _gold_candidate().strategy_signals[0]
    candidate = replace(
        origin,
        signal_id="new",
        generated_at_utc=NOW,
        **changed,
    )
    result = review_scanner_ticket(
        origin,
        _ticket_observation(candidate, NOW),
        market=GOLD,
        assessment=_sentiment(_rates()),
        hold_until_utc=NOW,
        now_utc=NOW,
    )
    assert result.signal is None and result.reason_code == "SCANNER_SIGNAL_CHANGED"


@pytest.mark.parametrize(
    "levels",
    (
        {"entry_low": None},
        {"entry_high": Decimal("0")},
        {"entry_low": Decimal("10"), "entry_high": Decimal("9")},
        {"invalidation": Decimal("NaN")},
        {"target": Decimal("Infinity")},
    ),
)
def test_ticket_rejects_replacement_without_valid_levels(levels):
    origin = _gold_candidate().strategy_signals[0]
    candidate = replace(origin, signal_id="new", generated_at_utc=NOW, **levels)
    result = review_scanner_ticket(
        origin,
        _ticket_observation(candidate, NOW),
        market=GOLD,
        assessment=_sentiment(_rates()),
        hold_until_utc=NOW,
        now_utc=NOW,
    )
    assert result.signal is None and result.reason_code == "SCANNER_LEVELS_UNAVAILABLE"


def test_ticket_does_not_change_an_ordinary_signal_or_pass_unaligned_news():
    origin = _gold_candidate().strategy_signals[0]
    replacement = replace(origin, signal_id="different-current", generated_at_utc=NOW)
    result = review_scanner_ticket(
        origin,
        _ticket_observation(replacement, NOW),
        market=GOLD,
        assessment=_sentiment(_rates()),
        hold_until_utc=None,
        now_utc=NOW,
    )
    assert result.signal is None and result.reason_code == "SCANNER_SIGNAL_CHANGED"

    observed = _ticket_observation(origin, NOW)
    for assessment, reason in (
        (_sentiment(_rates("raises")), "NEWS_OPPOSES_TECHNICAL"),
        (_sentiment(), "NEWS_EVIDENCE_UNKNOWN"),
        (None, "CALENDAR_COVERAGE_UNKNOWN"),
    ):
        result = review_scanner_ticket(
            origin,
            observed,
            market=GOLD,
            assessment=assessment,
            hold_until_utc=None,
            now_utc=NOW,
        )
        assert result.signal is None and result.reason_code == reason


def test_missing_wrong_future_and_stale_assessments_remain_unknown():
    candidate = _gold_candidate()
    covered = _sentiment(_rates())
    future_receipt = _sentiment(_rates(), at=NOW + timedelta(seconds=1))
    badly_timed_evidence = replace(future_receipt, as_of_utc=NOW - timedelta(seconds=1))
    for assessment in (
        None,
        future_receipt,
        badly_timed_evidence,
        replace(covered, market=CanonicalUnderlyingId.FRANCE_40),
        replace(covered, horizon=SentimentHorizon.DAY),
        _sentiment(at=NOW - SCANNER_CONTEXT_MAX_AGE),
    ):
        row = _project(candidate, sentiments=(assessment,) if assessment is not None else ())
        assert row.context is not None and row.context.assessment is None
        assert row.context.calendar_reason == "CALENDAR_COVERAGE_UNKNOWN"
        assert row.context.combined_direction == "wait"
    for row in (
        replace(candidate, context_safety_veto=True),
        replace(candidate, recommendation="no_trade"),
    ):
        assert _project(row, sentiments=(covered,)).context is None
