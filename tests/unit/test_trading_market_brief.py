from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import CatalogueVM, ProductRowVM
from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.scanner import ScannerSignalVM
from trading_ig_assistant.app.projections.scanner_projection import empty_scanner_projection
from trading_ig_assistant.app.projections.trading_market_brief import (
    load_archived_technical_notes,
    project_trading_market_brief,
)
from trading_ig_assistant.domain.analysis import DataState, SignalSide
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import (
    Candle,
    CandleSource,
    ChartPriceBasis,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import (
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    QuarterlyGdpRelease,
    WatchItem,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.technical_research_journal import technical_research_account_ref

_NOW = datetime(2026, 12, 12, 10, tzinfo=UTC)
_FRANCE = CanonicalUnderlyingId.FRANCE_40
_GERMANY = CanonicalUnderlyingId.GERMANY_40
_GOLD = CanonicalUnderlyingId.SPOT_GOLD
_OIL = CanonicalUnderlyingId.US_CRUDE
_US_TECH = CanonicalUnderlyingId.US_TECH_100
_REFERENCE = dict(INITIAL_IG_REFERENCE_EPICS)
_ACCOUNT = "fixture-dashboard"


def _sentiment(market, score):
    item = WatchItem(
        "official-news", "Publication", "Public statistics",
        "https://example.test/news", ContextCategory.GROWTH, _NOW - timedelta(minutes=5),
        published_at_utc=_NOW - timedelta(minutes=10), markets=(market,),
    )
    event = replace(
        item,
        item_id="calendar",
        published_at_utc=None,
        scheduled_at_utc=_NOW + timedelta(minutes=30),
    )
    return MarketSentiment(
        market=market,
        as_of_utc=_NOW,
        horizon=SentimentHorizon.INTRADAY,
        score=score,
        bias=DirectionalBias.BULLISH if score > 0 else DirectionalBias.BEARISH,
        confidence="medium",
        impact="medium",
        event_risk=EventRisk.LOW,
        timing="observe",
        hold_until_utc=None,
        next_event=event,
        contradictory=False,
        evidence=(SentimentEvidence(item, score, "observed", _NOW + timedelta(minutes=20)),),
    )


def test_market_brief_preserves_followed_order_and_excludes_gold_from_equity_bias():
    sources = (
        WatchSourceState(
            "news", "Public", "official", 180, "available",
            last_success_at_utc=_NOW - timedelta(minutes=1),
        ),
        WatchSourceState(
            "calendar", "Calendar", "calendar", 180, "available",
            last_success_at_utc=_NOW - timedelta(minutes=8),
        ),
        WatchSourceState("private", "Paid", "tavily", 180, "available", last_success_at_utc=_NOW),
    )
    snapshot = MarketWatchSnapshot(
        True, False, True, (), sources,
        sentiments=(_sentiment(_FRANCE, 20), _sentiment(_GERMANY, -8), _sentiment(_GOLD, 75)),
    )
    brief = project_trading_market_brief(
        snapshot, None, now_utc=_NOW, followed_markets=(_GOLD, _FRANCE, _FRANCE)
    )
    assert brief.global_basis == "news"
    assert (brief.global_bias, brief.global_score, brief.scored_indices, brief.total_indices) == (
        "mixed", 6, 2, 3,
    )
    assert (brief.available_sources, brief.total_sources) == (1, 2)
    assert brief.next_event is not None
    gold, france = brief.rows
    assert (gold.market, gold.news_score, gold.technical_score) == (_GOLD, 75, None)
    assert france.sources == ("Public statistics",)


def test_market_brief_marks_sparse_and_expired_evidence_unknown():
    snapshot = MarketWatchSnapshot(
        True, False, False, (), (), sentiments=(_sentiment(_FRANCE, 20),)
    )
    first = project_trading_market_brief(
        snapshot, None, now_utc=_NOW, followed_markets=(_FRANCE,)
    )
    assert first.global_score is None and first.scored_indices == 1
    expired = project_trading_market_brief(
        snapshot, None, now_utc=_NOW + timedelta(minutes=31), followed_markets=(_FRANCE,)
    )
    assert expired.global_bias == "unknown"
    assert expired.next_event is None
    assert expired.rows[0].news_score is None


def test_fresh_m1_signals_supply_a_labelled_equity_breadth_when_news_is_sparse():
    initial = empty_scanner_projection(1, _NOW)

    def qualify(row):
        if row.underlying_id not in {_FRANCE, _GERMANY}:
            return row
        side = SignalSide.BUY if row.underlying_id == _FRANCE else SignalSide.SELL
        signal = ScannerSignalVM(
            "fixture-signal", row.reference_epic, "fixture-strategy", side, DataState.READY,
            None, None, None, None, None, None, (), (), (),
            _NOW - timedelta(minutes=1), _NOW + timedelta(minutes=2),
        )
        return replace(
            row,
            technical_score=Decimal("70") if side is SignalSide.BUY else Decimal("50"),
            evaluated_at_utc=_NOW,
            strategy_signals=(signal,),
            selected_signal_id=signal.signal_id,
        )

    scanner = replace(
        initial, availability=Availability.WARMING_UP, rows=tuple(
            replace(qualify(row), reason_codes=("ANALYSIS_PENDING",))
            if row.underlying_id == _FRANCE else qualify(row)
            for row in initial.rows
        ),
    )
    brief = project_trading_market_brief(None, scanner, now_utc=_NOW, followed_markets=(_FRANCE,))
    assert (brief.global_basis, brief.global_bias, brief.global_score) == ("technical", "mixed", 10)
    assert brief.rows[0].technical_score == 70
    assert brief.rows[0].technical_basis == "live"
    expired = project_trading_market_brief(None, scanner, now_utc=_NOW + timedelta(minutes=2))
    assert expired.global_basis == "unknown"


def _archived_event(
    market: CanonicalUnderlyingId, side: str, score: str, stamp: datetime,
    *, environment: IGEnvironment = IGEnvironment.DEMO, account_id: str = _ACCOUNT,
    identity: str = "",
) -> JournalEvent:
    epic = _REFERENCE[market]
    return JournalEvent(
        event_id=f"{environment.value}:{account_id}:{market}:{side}:{identity}",
        timestamp_utc=stamp,
        event_type="technical_analysis_evaluated",
        correlation_id="scanner-closed-M1",
        account_ref=technical_research_account_ref(environment, account_id),
        instrument_id=epic,
        payload={
            "schema_version": 2,
            "environment": environment.value,
            "closed_candle_window": {"timeframe": "M1", "used_closed_candles": 30},
            "scanner": {
                "recommendation": "candidate",
                "ranking_score": "79",
                "components": [{"name": "technical", "score": score, "veto": False}],
            },
            "signal": {
                "instrument_id": epic,
                "data_state": "ready",
                "side": side,
                "signal_id": f"test-signal-{market}-{side}",
                "generated_at_utc": (stamp - timedelta(minutes=1)).isoformat(),
                "valid_until_utc": (stamp + timedelta(minutes=1)).isoformat(),
            },
        },
    )


def test_archived_m1_is_display_only_and_isolated_by_account_and_environment(tmp_path: Path):
    store = SQLiteStore(tmp_path / "market-readiness.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    last_france = _NOW - timedelta(days=1, hours=3)
    last_germany = last_france - timedelta(minutes=5)
    journal.append_many((
        _archived_event(_FRANCE, "buy", "75", last_france),
        _archived_event(_GERMANY, "sell", "50", last_germany),
        _archived_event(_US_TECH, "sell", "100", _NOW - timedelta(days=8)),
        _archived_event(_FRANCE, "sell", "100", _NOW - timedelta(hours=1),
                        environment=IGEnvironment.LIVE),
        _archived_event(_FRANCE, "sell", "100", _NOW - timedelta(hours=1), account_id="other"),
        _archived_event(_US_TECH, "sell", "100", _NOW + timedelta(days=1), identity="future"),
    ))
    notes = load_archived_technical_notes(
        journal, environment=IGEnvironment.DEMO, account_id=_ACCOUNT, now_utc=_NOW,
    )
    brief = project_trading_market_brief(
        None, empty_scanner_projection(1, _NOW), now_utc=_NOW,
        followed_markets=(_FRANCE, _US_TECH), archived_technical=notes, stream_status="unavailable",
    )
    assert (brief.global_basis, brief.global_bias, brief.global_score) == (
        "technical_archive", "mixed", 12,
    )
    assert brief.global_at_utc == last_germany
    france, us_tech = brief.rows
    assert (france.technical_basis, france.technical_score, france.technical_at_utc) == (
        "archive", Decimal("75"), last_france,
    )
    assert us_tech.technical_basis == "unknown"
    assert france.technical_status == us_tech.technical_status == "feed_unavailable"
    assert len(journal.list_events()) == 6


def test_archive_rejects_disagreement_and_nonqualifying_scores(tmp_path: Path):
    store = SQLiteStore(tmp_path / "archive-quality.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    prior = _NOW - timedelta(days=1)
    journal.append_many((
        _archived_event(_FRANCE, "buy", "75", prior),
        _archived_event(_FRANCE, "sell", "50", prior),
        _archived_event(_GERMANY, "sell", "NaN", prior),
    ))
    (france,) = load_archived_technical_notes(
        journal, environment=IGEnvironment.DEMO, account_id=_ACCOUNT, now_utc=_NOW,
    )
    assert france.directional_score is None
    assert france.score == Decimal("75")


def _append_archive_candles(
    repository: MarketCandleRepository,
    market: CanonicalUnderlyingId,
    closes_at: datetime,
    price: Decimal,
    *,
    size: int = 30,
    environment: str = "demo",
    account_id: str = _ACCOUNT,
    basis: ChartPriceBasis = ChartPriceBasis.BID,
    source: CandleSource = CandleSource.STREAM,
    quality: str = "closed",
    receipt_after: timedelta = timedelta(minutes=1, seconds=2),
) -> None:
    scope = MarketCandleScope(
        environment, opaque_ig_account_ref(account_id), _REFERENCE[market], basis,
    )
    for offset in range(size, 0, -1):
        stamp = closes_at - timedelta(minutes=offset)
        candle = Candle(stamp, price, price + 1, price - 1, price, Decimal(10))
        repository.append_closed(
            scope, candle, source=source, quality=quality, ingested_at_utc=stamp + receipt_after,
        )


def test_missing_market_notes_recover_latest_continuous_bid_archive_without_mixing_origins(
    tmp_path: Path,
):
    store = SQLiteStore(tmp_path / "replay.sqlite")
    store.initialize()
    journal, repository = JournalEventRepository(store), MarketCandleRepository(store)
    friday = _NOW - timedelta(days=1, hours=3)
    journal.append_many((_archived_event(_FRANCE, "buy", "75", friday),))
    _append_archive_candles(repository, _FRANCE, friday, Decimal("8250"))
    _append_archive_candles(repository, _GERMANY, friday, Decimal("23810"))
    _append_archive_candles(repository, _US_TECH, friday, Decimal("25200"))
    _append_archive_candles(repository, _OIL, friday, Decimal("64.75"))
    _append_archive_candles(repository, _US_TECH, friday, Decimal("1"), size=1)
    _append_archive_candles(repository, _US_TECH, friday + timedelta(hours=1), Decimal("26000"),
                            size=1)

    notes = load_archived_technical_notes(
        journal, environment=IGEnvironment.DEMO, account_id=_ACCOUNT, now_utc=_NOW,
        candle_repository=repository,
    )
    brief = project_trading_market_brief(
        None, empty_scanner_projection(1, _NOW), now_utc=_NOW, archived_technical=notes,
        followed_markets=(_FRANCE, _GERMANY, _US_TECH, _OIL), stream_status="unavailable",
    )
    assert (brief.global_basis, brief.global_score, brief.scored_indices, brief.global_at_utc) == (
        "technical_archive_replay", 0, 2, friday,
    )
    france, germany, us_tech, oil = brief.rows
    assert (france.technical_basis, france.technical_score, france.archived_close) == (
        "archive", Decimal(75), None,
    )
    assert [row.archived_close for row in (germany, us_tech, oil)] == [
        Decimal("23810"), Decimal("25200"), Decimal("64.75"),
    ]
    for row in (germany, us_tech, oil):
        assert row.technical_basis == "archive_replay"
        assert row.technical_score == 50
        assert row.technical_at_utc == row.archived_close_at_utc == friday
        assert row.technical_status == "feed_unavailable"
    assert len(journal.list_events()) == 1


def test_archive_reconstruction_respects_exact_scope_gaps_and_receipt_time(tmp_path: Path):
    store = SQLiteStore(tmp_path / "replay-restricted.sqlite")
    store.initialize()
    journal, repository = JournalEventRepository(store), MarketCandleRepository(store)
    friday, price = _NOW - timedelta(days=1), Decimal(300)
    _append_archive_candles(repository, _FRANCE, friday, price, environment="live")
    _append_archive_candles(repository, _FRANCE, friday, price, account_id="another")
    _append_archive_candles(repository, _FRANCE, friday, price, basis=ChartPriceBasis.ASK)
    _append_archive_candles(repository, _US_TECH, friday, price, size=20)
    _append_archive_candles(repository, _US_TECH, friday + timedelta(minutes=21), price, size=20)
    _append_archive_candles(repository, _OIL, friday, price, source=CandleSource.REST)
    _append_archive_candles(repository, _GOLD, friday, price, quality="partial")
    _append_archive_candles(
        repository, _GERMANY, friday, price, receipt_after=timedelta(days=3),
    )
    _append_archive_candles(
        repository, _GERMANY, friday + timedelta(hours=1), price, receipt_after=timedelta(0),
    )

    assert not load_archived_technical_notes(
        journal, environment=IGEnvironment.DEMO, account_id=_ACCOUNT, now_utc=_NOW,
        candle_repository=repository,
    )


def test_news_day_or_week_basis_keeps_its_horizon_and_background_is_separate():
    day_france = replace(_sentiment(_FRANCE, 20), horizon=SentimentHorizon.DAY)
    day_germany = replace(_sentiment(_GERMANY, 10), horizon=SentimentHorizon.DAY)
    context_item = replace(
        day_france.evidence[0].item, gdp_release=QuarterlyGdpRelease(2026, 3, Decimal("-0.2")),
    )
    intraday = replace(
        day_france, horizon=SentimentHorizon.INTRADAY, score=None, evidence=(),
        background=SentimentEvidence(context_item, -10, "gdp", _NOW + timedelta(days=25)),
    )
    snapshot = MarketWatchSnapshot(
        True, False, False, (), (), sentiments=(intraday, day_france, day_germany),
    )
    brief = project_trading_market_brief(snapshot, None, now_utc=_NOW, followed_markets=(_FRANCE,))
    assert (brief.global_basis, brief.global_news_horizon, brief.global_score) == (
        "news", SentimentHorizon.DAY, 15,
    )
    (france,) = brief.rows
    assert (france.news_score, france.news_horizon) == (20, SentimentHorizon.DAY)
    assert france.background is not None
    assert france.background.contribution == -10


def _broker_row(
    market: CanonicalUnderlyingId, percent_change: str, timestamp: datetime,
    source: str = "ig-rest-market-details",
) -> ProductRowVM:
    return ProductRowVM(
        epic=_REFERENCE[market], name=market.value, product_type="cfd",
        direction="both", asset_class="indices", status="CLOSED", currency="EUR",
        bid=None, offer=None, net_change=None, percent_change=Decimal(percent_change),
        provenance=DataProvenance(source, None, timestamp, "fixture", Availability.STALE),
    )


def test_exact_broker_snapshot_supplies_signed_changes_without_an_invented_score():
    france_stamp = _NOW - timedelta(minutes=2)
    catalogue = CatalogueVM(1, None, (
        _broker_row(_FRANCE, "-0.81", france_stamp),
        _broker_row(_GERMANY, "0.12", _NOW - timedelta(minutes=1)),
        _broker_row(_US_TECH, "40", _NOW, source="stream"),
        _broker_row(_GOLD, "100", _NOW),
    ), Availability.READY, _NOW)
    brief = project_trading_market_brief(None, None, now_utc=_NOW, catalogue=catalogue)
    assert (brief.global_basis, brief.global_score, brief.global_bias, brief.global_at_utc) == (
        "broker_snapshot", None, "mixed", france_stamp,
    )
    assert [(change.market, change.percentage_change) for change in brief.global_changes] == [
        (_FRANCE, Decimal("-0.81")), (_GERMANY, Decimal("0.12")),
    ]
    assert brief.scored_indices == 2
    expired = project_trading_market_brief(
        None, None, now_utc=_NOW + timedelta(hours=13), catalogue=catalogue,
    )
    assert expired.global_basis == "unknown" and not expired.global_changes
