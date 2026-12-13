"""A read-only market summary for the daily trading workspace."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.health import public_watch_receptions
from trading_ig_assistant.app.projections.scanner import ScannerVM
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationRow,
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.domain.analysis import (
    AnalysisCandle,
    DataState,
    IndicatorInput,
    ScannerRecommendation,
    SignalSide,
)
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis, opaque_ig_account_ref
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.market_sentiment import (
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.scanner_profiles import ScannerProfileCatalog
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.services.scanner_component_service import ScannerComponentService
from trading_ig_assistant.services.scanner_preview_service import (
    evaluate_technical_strategies,
    required_closed_candles,
)
from trading_ig_assistant.services.scanner_profile_resolver import (
    resolve_scanner_profiles_from_catalog,
)
from trading_ig_assistant.services.setup_scoring_service import build_consensus
from trading_ig_assistant.services.technical_research_journal import technical_research_account_ref

_EQUITY_INDICES = {
    CanonicalUnderlyingId.FRANCE_40,
    CanonicalUnderlyingId.GERMANY_40,
    CanonicalUnderlyingId.US_TECH_100,
}
_LABELS = {
    CanonicalUnderlyingId.FRANCE_40: "France 40",
    CanonicalUnderlyingId.GERMANY_40: "Allemagne 40",
    CanonicalUnderlyingId.US_TECH_100: "US Tech 100",
    CanonicalUnderlyingId.SPOT_GOLD: "Or Spot",
    CanonicalUnderlyingId.US_CRUDE: "Pétrole US",
}
_REFERENCES = dict(INITIAL_IG_REFERENCE_EPICS)
_ARCHIVE_MAX_AGE = timedelta(days=7)
_MAX_ARCHIVE_BREADTH_SPAN = timedelta(hours=24)
_ARCHIVE_CANDLE_STEP = timedelta(minutes=1)
_ARCHIVE_BASE_LOOKBACK_MINUTES = 720
_BROKER_SNAPSHOT_MAX_AGE = timedelta(hours=12)
_BROKER_SNAPSHOT_MAX_SPAN = timedelta(minutes=10)
_STRATEGY_EVENT = "technical_analysis_evaluated"
_RECOMMENDATION_RANK = {
    ScannerRecommendation.CANDIDATE.value: 0,
    ScannerRecommendation.WATCH.value: 1,
    ScannerRecommendation.NO_TRADE.value: 2,
}


@dataclass(frozen=True)
class ArchivedTechnicalNote:
    """A previous Scanner score or a reconstruction over original M1 receipts."""

    market: CanonicalUnderlyingId
    reference_epic: str
    score: Decimal
    evaluated_at_utc: datetime
    directional_score: int | None
    origin: str = "journal"
    closing_price: Decimal | None = None

    def available_for_display(self, now_utc: datetime) -> bool:
        return (
            self.reference_epic == _REFERENCES.get(self.market)
            and _is_utc(self.evaluated_at_utc)
            and _is_utc(now_utc)
            and timedelta(0) <= now_utc - self.evaluated_at_utc <= _ARCHIVE_MAX_AGE
            and self.score.is_finite() and 0 <= self.score <= 100
            and self.origin in {"journal", "reconstructed"}
            and (
                self.closing_price is None
                or (self.closing_price.is_finite() and self.closing_price > 0)
            )
            and (
                self.directional_score is None
                or self.directional_score in {round(self.score), -round(self.score), 0}
            )
        )


@dataclass(frozen=True)
class BrokerReferenceChange:
    """A provider-reported percentage change observed in an exact reference snapshot."""

    market: CanonicalUnderlyingId
    percentage_change: Decimal
    received_at_utc: datetime


@dataclass(frozen=True)
class TradingMarketNote:
    market: CanonicalUnderlyingId
    name: str
    technical_score: Decimal | None
    news_score: int | None
    news_bias: str
    confidence: str
    technical_at_utc: datetime | None
    news_at_utc: datetime | None
    sources: tuple[str, ...]
    next_event: WatchItem | None
    technical_basis: str = "unknown"
    technical_status: str = "unavailable"
    observed_candles: int = 0
    required_candles: int = 0
    news_horizon: SentimentHorizon | None = None
    background: SentimentEvidence | None = None
    archived_close: Decimal | None = None
    archived_close_at_utc: datetime | None = None


@dataclass(frozen=True)
class TradingMarketBrief:
    status: str
    available_sources: int
    total_sources: int
    last_received_at_utc: datetime | None
    global_score: int | None
    global_bias: str
    global_basis: str
    scored_indices: int
    total_indices: int
    next_event: WatchItem | None
    rows: tuple[TradingMarketNote, ...]
    global_at_utc: datetime | None = None
    global_news_horizon: SentimentHorizon | None = None
    global_changes: tuple[BrokerReferenceChange, ...] = ()


def project_trading_market_brief(
    watch: MarketWatchSnapshot | None,
    scanner: ScannerVM | None,
    *,
    now_utc: datetime,
    followed_markets: tuple[CanonicalUnderlyingId, ...] = (),
    archived_technical: tuple[ArchivedTechnicalNote, ...] = (),
    catalogue: CatalogueVM | None = None,
    rest_status: str = "connected",
    stream_status: str = "live",
) -> TradingMarketBrief:
    """Keep the news-based equity summary separate from actionable technical signals."""
    if not _is_utc(now_utc):
        raise ValueError("the market brief requires UTC")
    assessments = {
        (item.market, item.horizon): item
        for item in (watch.sentiments if watch is not None and not watch.error else ())
        if _is_utc(item.as_of_utc) and item.as_of_utc <= now_utc
    }
    news_scores = {
        key: (assessment, score)
        for key, assessment in assessments.items()
        if (score := qualified_news_score(assessment, now_utc)) is not None
    }
    technical = {
        item.underlying_id: item
        for item in project_scanner_observations(
            scanner, now_utc=now_utc, rest_status=rest_status, stream_status=stream_status
        )
    } if scanner is not None else {}
    show_live_technical = scanner is not None and scanner.availability is Availability.READY
    archives = {
        note.market: note
        for note in sorted(
            (note for note in archived_technical if note.available_for_display(now_utc)),
            key=lambda note: note.evaluated_at_utc,
        )
    }
    news_breadth = {
        horizon: tuple(
            (assessment, score) for (market, scope), (assessment, score) in news_scores.items()
            if market in _EQUITY_INDICES and scope is horizon
        )
        for horizon in SentimentHorizon
    }
    news_horizon = SentimentHorizon.INTRADAY
    indices = tuple(score for _, score in news_breadth[news_horizon])
    basis = "news"
    global_at = min(
        (assessment.as_of_utc for assessment, _ in news_breadth[news_horizon]), default=None,
    )
    if len(indices) < 2:
        technical_indices = tuple(
            (row.evaluated_at_utc, score) for market in _EQUITY_INDICES
            if (row := technical.get(market)) is not None
            and (score := _signed_technical_score(row)) is not None
            and row.evaluated_at_utc is not None
        ) if show_live_technical else ()
        if len(technical_indices) >= 2:
            indices, basis = tuple(score for _, score in technical_indices), "technical"
            global_at = min(stamp for stamp, _ in technical_indices)
    if len(indices) < 2:
        for horizon in (SentimentHorizon.DAY, SentimentHorizon.WEEK):
            qualified = news_breadth[horizon]
            if len(qualified) >= 2:
                indices = tuple(score for _, score in qualified)
                news_horizon = horizon
                global_at = min(assessment.as_of_utc for assessment, _ in qualified)
                break
    if len(indices) < 2:
        for origin, archived_basis in (
            ("journal", "technical_archive"), ("reconstructed", "technical_archive_replay"),
        ):
            archived_indices = _comparable_archived_indices(archives, origin=origin)
            if len(archived_indices) >= 2:
                indices = tuple(score for _, score in archived_indices)
                basis = archived_basis
                global_at = min(stamp for stamp, _ in archived_indices)
                break
    global_score, bias = _global_bias(indices)
    broker_changes: tuple[BrokerReferenceChange, ...] = ()
    if global_score is None:
        broker_changes = _broker_reference_changes(catalogue, now_utc)
        if len(broker_changes) >= 2:
            basis = "broker_snapshot"
            bias = _direction(tuple(change.percentage_change for change in broker_changes))
            global_at = min(change.received_at_utc for change in broker_changes)

    next_event = min(
        (event for assessment in assessments.values()
         if (event := _upcoming(assessment, now_utc)) is not None),
        key=lambda event: event.scheduled_at_utc,
        default=None,
    )
    available, total = public_watch_receptions(watch, now_utc) if watch is not None else ((), 0)
    return TradingMarketBrief(
        status=_watch_status(watch),
        available_sources=len(available),
        total_sources=total,
        last_received_at_utc=max(available, default=None),
        global_score=global_score,
        global_bias=bias,
        global_basis=basis if global_score is not None or len(broker_changes) >= 2 else "unknown",
        scored_indices=len(broker_changes) if basis == "broker_snapshot" else len(indices),
        total_indices=len(_EQUITY_INDICES),
        next_event=next_event,
        rows=tuple(
            _market_note(
                market, technical.get(market), assessments.get((market, SentimentHorizon.INTRADAY)),
                next((news_scores[(market, horizon)] for horizon in SentimentHorizon
                      if (market, horizon) in news_scores), None),
                archives.get(market), now_utc,
                show_live_technical=show_live_technical,
            )
            for market in dict.fromkeys(followed_markets)
            if market in _LABELS
        ),
        global_at_utc=global_at if global_score is not None or len(broker_changes) >= 2 else None,
        global_news_horizon=news_horizon if global_score is not None and basis == "news" else None,
        global_changes=broker_changes,
    )


def _market_note(
    market: CanonicalUnderlyingId,
    technical: ScannerObservationRow | None,
    assessment: MarketSentiment | None,
    news: tuple[MarketSentiment, int] | None,
    archive: ArchivedTechnicalNote | None,
    now: datetime,
    *,
    show_live_technical: bool,
) -> TradingMarketNote:
    live_score = technical.technical_score if technical and show_live_technical else None
    live = live_score is not None and live_score.is_finite() and 0 <= live_score <= 100
    news_assessment, score = news if news is not None else (None, None)
    archive_basis = (
        "archive_replay" if archive and archive.origin == "reconstructed"
        else "archive" if archive else "unknown"
    )
    return TradingMarketNote(
        market=market,
        name=technical.name if technical else _LABELS[market],
        technical_score=live_score if live else archive.score if archive else None,
        news_score=score,
        news_bias=news_assessment.bias.value if news_assessment else "unknown",
        confidence=news_assessment.confidence if news_assessment else "unknown",
        technical_at_utc=(
            technical.evaluated_at_utc if live and technical
            else archive.evaluated_at_utc if archive else None
        ),
        news_at_utc=news_assessment.as_of_utc if news_assessment else None,
        sources=tuple(dict.fromkeys(
            evidence.item.source for evidence in news_assessment.evidence
            if evidence.contribution is not None
        )) if news_assessment else (),
        next_event=_upcoming(assessment, now) if assessment else None,
        technical_basis="live" if live else archive_basis,
        technical_status=technical.state.value if technical else "unavailable",
        observed_candles=technical.observed_candles if technical else 0,
        required_candles=technical.required_candles if technical else 0,
        news_horizon=news_assessment.horizon if news_assessment else None,
        background=_verified_background(assessment, now),
        archived_close=archive.closing_price if archive else None,
        archived_close_at_utc=(
            archive.evaluated_at_utc if archive and archive.closing_price is not None else None
        ),
    )


def load_archived_technical_notes(
    journal: JournalEventRepository,
    *,
    environment: IGEnvironment,
    account_id: str | None,
    now_utc: datetime,
    candle_repository: MarketCandleRepository | None = None,
    profile_catalog: ScannerProfileCatalog | None = None,
) -> tuple[ArchivedTechnicalNote, ...]:
    """Read recent, exact-scope M1 evidence without writing or reinscribing a signal."""
    if not _is_utc(now_utc):
        raise ValueError("the market brief requires UTC")
    if not account_id:
        return ()
    account_ref = technical_research_account_ref(environment, account_id)
    notes = []
    for market, epic in INITIAL_IG_REFERENCE_EPICS:
        eligible = tuple(
            evidence for event in journal.recent_events_for_instrument(
                account_ref=account_ref, instrument_id=epic,
                event_types=(_STRATEGY_EVENT,), limit=24,
            )
            if (evidence := _archive_candidate(event, market, epic, environment, now_utc))
            is not None
        )
        if not eligible:
            if candle_repository is not None:
                reconstructed = _reconstruct_technical_note(
                    candle_repository, profile_catalog or ScannerProfileCatalog(),
                    market=market, epic=epic, environment=environment, account_id=account_id,
                    now=now_utc,
                )
                if reconstructed is not None:
                    notes.append(reconstructed)
            continue
        latest = max(value.stamp for value in eligible)
        choices = tuple(value for value in eligible if value.stamp == latest)
        chosen = min(choices, key=lambda value: value.rank)
        sides = {value.side for value in choices if value.side is not SignalSide.FLAT}
        direction = (
            None if sides == {SignalSide.BUY, SignalSide.SELL}
            else round(chosen.score) if chosen.side is SignalSide.BUY
            else -round(chosen.score) if chosen.side is SignalSide.SELL
            else 0
        )
        notes.append(ArchivedTechnicalNote(market, epic, chosen.score, latest, direction))
    return tuple(notes)


def _reconstruct_technical_note(
    repository: MarketCandleRepository,
    catalog: ScannerProfileCatalog,
    *,
    market: CanonicalUnderlyingId,
    epic: str,
    environment: IGEnvironment,
    account_id: str,
    now: datetime,
) -> ArchivedTechnicalNote | None:
    profiles = tuple(item.profile for item in resolve_scanner_profiles_from_catalog(
        catalog, canonical_underlying_id=market, account_id=account_id,
    ))
    required = max(required_closed_candles(profile) for profile in profiles)
    scope = MarketCandleScope(
        environment.value, opaque_ig_account_ref(account_id), epic, ChartPriceBasis.BID,
    )
    window = _latest_archive_window(repository, scope, now=now, required=required)
    if not window:
        return None
    indicator_input = IndicatorInput(
        instrument_id=epic, timeframe="M1", source="ig-stream:closed-m1-archive",
        price_basis=scope.price_basis.value,
        candles=tuple(
            AnalysisCandle(candle.timestamp, candle.open, candle.high, candle.low, candle.close,
                           candle.volume, closed=True)
            for candle in window
        ),
    )
    signals = tuple(
        signal for profile in profiles
        for signal in evaluate_technical_strategies(indicator_input, profile)
    )
    if any(signal.data_state is not DataState.READY for signal in signals):
        return None
    component = ScannerComponentService().technical(build_consensus(signals))
    if component.score is None:
        return None
    side = next((signal.side for signal in signals if signal.side is not SignalSide.FLAT), None)
    direction = (
        None if component.veto else round(component.score) if side is SignalSide.BUY
        else -round(component.score) if side is SignalSide.SELL else 0
    )
    close = window[-1]
    return ArchivedTechnicalNote(
        market, epic, component.score, close.timestamp + _ARCHIVE_CANDLE_STEP, direction,
        origin="reconstructed", closing_price=close.close,
    )


def _latest_archive_window(
    repository: MarketCandleRepository, scope: MarketCandleScope, *, now: datetime, required: int,
) -> list[Candle]:
    recent = repository.load_latest(scope, limit=1)
    if not recent:
        return []
    search_minutes = min(
        _ARCHIVE_MAX_AGE // _ARCHIVE_CANDLE_STEP,
        max(_ARCHIVE_BASE_LOOKBACK_MINUTES, required * 2),
    )
    end = min(now.replace(second=0, microsecond=0), recent[-1].timestamp + _ARCHIVE_CANDLE_STEP)
    start = max(
        now - _ARCHIVE_MAX_AGE - _ARCHIVE_CANDLE_STEP,
        end - timedelta(minutes=search_minutes),
    )
    if end - start < required * _ARCHIVE_CANDLE_STEP:
        return []
    latest: list[Candle] = []
    current: list[Candle] = []
    previous_receipt: datetime | None = None
    for batch in repository.iter_first_stream_receipts(
        scope, starts_at_utc=start, ends_at_utc=end, max_candles=search_minutes,
    ):
        for receipt in batch:
            candle = receipt.candle
            heard = receipt.received_at_utc
            if not _is_utc(heard) or not candle.timestamp + _ARCHIVE_CANDLE_STEP <= heard <= now:
                continue
            if current and (
                candle.timestamp - current[-1].timestamp != _ARCHIVE_CANDLE_STEP
                or (previous_receipt is not None and heard <= previous_receipt)
            ):
                current = []
            current.append(candle)
            previous_receipt = heard
            if len(current) >= required:
                latest = current
    return latest


@dataclass(frozen=True)
class _ArchiveCandidate:
    stamp: datetime
    score: Decimal
    side: SignalSide
    rank: tuple[int, Decimal, str]


def _archive_candidate(
    event: JournalEvent,
    market: CanonicalUnderlyingId,
    epic: str,
    environment: IGEnvironment,
    now: datetime,
) -> _ArchiveCandidate | None:
    payload = event.payload
    if (
        event.event_type != _STRATEGY_EVENT or event.instrument_id != epic
        or payload.get("schema_version") != 2 or payload.get("environment") != environment.value
        or not now - _ARCHIVE_MAX_AGE <= event.timestamp_utc <= now
        or market not in _REFERENCES
    ):
        return None
    window, signal, scanner = (
        payload.get("closed_candle_window"), payload.get("signal"), payload.get("scanner")
    )
    if not isinstance(window, dict) or not isinstance(signal, dict):
        return None
    if not isinstance(scanner, dict):
        return None
    size = window.get("used_closed_candles")
    if (
        window.get("timeframe") != "M1" or type(size) is not int or size < 2
        or signal.get("instrument_id") != epic or signal.get("data_state") != DataState.READY.value
    ):
        return None
    generated = _journal_timestamp(signal.get("generated_at_utc"))
    valid_until = _journal_timestamp(signal.get("valid_until_utc"))
    signal_id = signal.get("signal_id")
    recommendation = scanner.get("recommendation")
    components = scanner.get("components")
    if (
        generated is None or valid_until is None
        or not generated <= event.timestamp_utc < valid_until
        or not isinstance(signal_id, str) or not signal_id
        or not isinstance(recommendation, str) or recommendation not in _RECOMMENDATION_RANK
        or not isinstance(components, list | tuple)
    ):
        return None
    technical = tuple(
        entry for entry in components
        if isinstance(entry, dict) and entry.get("name") == "technical"
    )
    if len(technical) != 1 or technical[0].get("veto") is not False:
        return None
    score = _journal_score(technical[0].get("score"))
    if score is None:
        return None
    try:
        side = SignalSide(signal.get("side"))
    except ValueError:
        return None
    rank = _journal_score(scanner.get("ranking_score"))
    return _ArchiveCandidate(
        event.timestamp_utc, score, side,
        (
            _RECOMMENDATION_RANK[recommendation],
            -rank if rank is not None else Decimal(1),
            signal_id,
        ),
    )


def _journal_score(value: object) -> Decimal | None:
    if not isinstance(value, str) or len(value) > 24:
        return None
    try:
        result = Decimal(value)
    except InvalidOperation:
        return None
    return result if result.is_finite() and 0 <= result <= 100 else None


def _journal_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        mark = datetime.fromisoformat(value)
    except ValueError:
        return None
    return mark if _is_utc(mark) else None


def _comparable_archived_indices(
    archives: dict[CanonicalUnderlyingId, ArchivedTechnicalNote], *, origin: str,
) -> tuple[tuple[datetime, int], ...]:
    indices = tuple(
        (note.evaluated_at_utc, note.directional_score)
        for market, note in archives.items()
        if market in _EQUITY_INDICES and note.origin == origin
        and note.directional_score is not None
    )
    newest = max((stamp for stamp, _ in indices), default=None)
    if newest is None:
        return ()
    return tuple(
        (stamp, score) for stamp, score in indices if newest - stamp <= _MAX_ARCHIVE_BREADTH_SPAN
    )


def _verified_background(
    assessment: MarketSentiment | None, now: datetime,
) -> SentimentEvidence | None:
    proof = assessment.background if assessment is not None else None
    if (
        proof is None or proof.contribution is None or proof.valid_until_utc is None
        or not _is_utc(proof.valid_until_utc) or now >= proof.valid_until_utc
        or proof.item.verification != "official" or proof.item.gdp_release is None
    ):
        return None
    heard = proof.item.evidence_received_at_utc or proof.item.observed_at_utc
    return proof if heard <= now else None


def _broker_reference_changes(
    catalogue: CatalogueVM | None, now: datetime,
) -> tuple[BrokerReferenceChange, ...]:
    if catalogue is None:
        return ()
    by_epic = {row.epic: row for row in catalogue.rows}
    changes = []
    for market, epic in INITIAL_IG_REFERENCE_EPICS:
        row = by_epic.get(epic)
        if market not in _EQUITY_INDICES or row is None:
            continue
        stamp = row.provenance.received_at_utc
        percent_change = row.percent_change
        if (
            row.provenance.source != "ig-rest-market-details" or stamp is None
            or not timedelta(0) <= now - stamp <= _BROKER_SNAPSHOT_MAX_AGE
            or percent_change is None or not percent_change.is_finite()
        ):
            continue
        changes.append(BrokerReferenceChange(market, percent_change, stamp))
    newest = max((change.received_at_utc for change in changes), default=None)
    if newest is None:
        return ()
    return tuple(
        change for change in changes if newest - change.received_at_utc <= _BROKER_SNAPSHOT_MAX_SPAN
    )


def qualified_news_score(assessment: MarketSentiment, now: datetime) -> int | None:
    if (
        assessment.score is None or assessment.contradictory
        or not _is_utc(assessment.as_of_utc) or assessment.as_of_utc > now
    ):
        return None
    contributors = tuple(item for item in assessment.evidence if item.contribution is not None)
    if not contributors or any(
        item.valid_until_utc is None or now >= item.valid_until_utc
        or (item.item.evidence_received_at_utc or item.item.observed_at_utc) > now
        for item in contributors
    ):
        return None
    return assessment.score


def _global_bias(indices: tuple[int, ...]) -> tuple[int | None, str]:
    if len(indices) < 2:
        return None, "unknown"
    return round(sum(indices) / len(indices)), _direction(indices)


def _direction(indices: tuple[int | Decimal, ...]) -> str:
    if any(value > 0 for value in indices) and any(value < 0 for value in indices):
        return "mixed"
    if any(value < 0 for value in indices):
        return "bearish"
    return "bullish" if any(value > 0 for value in indices) else "neutral"


def _signed_technical_score(row: ScannerObservationRow | None) -> int | None:
    if (
        row is None or row.signal is None or row.technical_score is None
        or row.state is ScannerObservationState.RESTRICTED
        or not row.technical_score.is_finite()
        or not 0 <= row.technical_score <= 100
    ):
        return None
    if row.signal.side == SignalSide.BUY:
        return round(row.technical_score)
    if row.signal.side == SignalSide.SELL:
        return -round(row.technical_score)
    return 0


def _upcoming(assessment: MarketSentiment, now: datetime) -> WatchItem | None:
    item = assessment.next_event
    if item is None or item.verification != "official" or item.scheduled_at_utc is None:
        return None
    heard = item.evidence_received_at_utc or item.observed_at_utc
    return item if heard <= now <= item.scheduled_at_utc else None


def _watch_status(watch: MarketWatchSnapshot | None) -> str:
    if watch is None or watch.error:
        return "unavailable"
    if watch.busy:
        return "collecting"
    return "active" if watch.running else "paused"


def _is_utc(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() == UTC.utcoffset(value)
