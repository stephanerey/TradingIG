"""Qualify current, explicitly scoped news evidence for DEMO."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.scanner_context import (
    current_scanner_assessment,
    scanner_watch_evidence,
)
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.market_sentiment import (
    SENTIMENT_HORIZONS,
    MarketSentiment,
    SentimentEvidence,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchItem,
    WatchSourceState,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_intelligence_service import normalize_headline
from trading_ig_assistant.services.market_news_analysis import (
    MARKET_NEWS_POLICY_VERSION,
    MarketNewsAssessment,
    MarketNewsEvidence,
)
from trading_ig_assistant.services.market_news_relevance import market_news_relevance_rank
from trading_ig_assistant.services.market_sentiment_service import qualified_news_score

DEMO_ASSISTED_NEWS_PROVENANCE = "demo:automatic_news:"

_MARKET = CanonicalUnderlyingId.FRANCE_40
_HORIZON = SentimentHorizon.INTRADAY
_NEUTRAL_SOURCES = {
    CanonicalUnderlyingId.FRANCE_40: frozenset({
        "insee-conjoncture-rss", "eurostat-euro-indicators-atom",
    }),
    CanonicalUnderlyingId.GERMANY_40: frozenset({
        "ecb-press-rss", "eurostat-euro-indicators-atom",
    }),
    CanonicalUnderlyingId.US_TECH_100: frozenset({
        "federal-reserve-monetary-rss", "census-economic-indicators-rss",
    }),
    CanonicalUnderlyingId.SPOT_GOLD: frozenset({
        "federal-reserve-monetary-rss", "eurostat-euro-indicators-atom",
    }),
    CanonicalUnderlyingId.US_CRUDE: frozenset({
        "federal-reserve-monetary-rss", "eia-today-in-energy",
    }),
}
_OFFICIAL_PUBLISHERS = {
    "www.insee.fr": "insee.fr",
    "www.ecb.europa.eu": "ecb.europa.eu",
    "ec.europa.eu": "europa.eu",
    "www.consilium.europa.eu": "europa.eu",
}


@dataclass(frozen=True)
class DemoAssistedNews:
    sentiment: MarketSentiment
    proof: str
    model: str | None
    neutral_sources: tuple[str, ...] = ()


def automatic_news_scope(environment: str, account_id: str | None, generation: int) -> str:
    if not account_id:
        return ""
    return f"{environment}:{opaque_ig_account_ref(account_id)}:{generation}"


def demo_news_scope(header: AccountHeaderVM) -> str:
    balance = header.account_balance or header.equity or header.available_funds
    if (
        (header.ig_environment or "").lower() != IGEnvironment.DEMO
        or header.product_account_type != "CFD"
        or header.ig_rest_status != "connected"
        or balance is None or len(balance.currency) != 3 or not balance.currency.isalpha()
        or not balance.currency.isupper()
    ):
        return ""
    return automatic_news_scope(IGEnvironment.DEMO, header.account_id, header.generation_id)


def select_demo_pilot_news(
    assessment: MarketNewsAssessment | None,
    sentiments: tuple[MarketSentiment, ...],
    snapshot: MarketWatchSnapshot | None,
    *,
    now: datetime,
) -> DemoAssistedNews | None:
    """Use a qualified directional note first and reserve neutrality for undisputed coverage."""
    assisted = qualify_demo_assisted_news(assessment, sentiments, now=now)
    if assisted is not None:
        return assisted
    if has_unresolved_ai_direction(assessment, _MARKET, now):
        return None
    return qualify_demo_neutral_news(snapshot, now=now)


def demo_news_by_market(
    snapshot: MarketWatchSnapshot,
    assessments: Mapping[CanonicalUnderlyingId, MarketNewsAssessment],
    *, now: datetime,
) -> dict[CanonicalUnderlyingId, DemoAssistedNews]:
    """Reuse the pilot policy and qualify neutral coverage for the other cash CFDs."""
    result = {}
    for market in _NEUTRAL_SOURCES:
        note = assessments.get(market)
        if market is _MARKET:
            evidence = select_demo_pilot_news(note, snapshot.sentiments, snapshot, now=now)
        elif has_unresolved_ai_direction(note, market, now):
            evidence = None
        else:
            evidence = qualify_demo_neutral_news(snapshot, now=now, market=market)
        if evidence is not None:
            result[market] = evidence
    return result


def has_unresolved_ai_direction(
    assessment: MarketNewsAssessment | None, market: CanonicalUnderlyingId, now: datetime,
) -> bool:
    return (
        assessment is not None and assessment.market is market and assessment.horizon is _HORIZON
        and (
            assessment.contradictory or assessment.score not in (0, None)
            or assessment.bias in {DirectionalBias.BULLISH, DirectionalBias.BEARISH}
        )
        and all(
            stamp.utcoffset() == UTC.utcoffset(stamp)
            for stamp in (now, assessment.as_of_utc, assessment.evaluated_at_utc,
                          assessment.expires_at_utc)
        )
        and assessment.as_of_utc <= assessment.evaluated_at_utc <= now < assessment.expires_at_utc
    )


def global_demo_neutral_sources(
    snapshot: MarketWatchSnapshot,
    assessments: Mapping[CanonicalUnderlyingId, MarketNewsAssessment],
    *, now: datetime,
) -> tuple[str, ...]:
    """An unmapped contract may not borrow any individual market's neutrality."""
    if not snapshot.running or snapshot.error or now.utcoffset() != UTC.utcoffset(now):
        return ()
    required = frozenset().union(*_NEUTRAL_SOURCES.values())
    sources = tuple(state for state in snapshot.sources if state.source_id in required)
    if (
        len(sources) != len(required)
        or {state.source_id for state in sources} != required
        or not all(_covers_market(state, now) for state in sources)
    ):
        return ()
    for market in _NEUTRAL_SOURCES:
        current, _ = current_scanner_assessment(
            _market_intraday(snapshot.sentiments, market), market, now,
        )
        if (
            current is None or current.contradictory or current.score is not None
            or current.bias is not DirectionalBias.UNKNOWN
            or has_unresolved_ai_direction(assessments.get(market), market, now)
            or any(
                proof.contribution is not None or market_news_relevance_rank(market, proof.item) > 0
                for proof in current.evidence
            )
            or any(_pending_market_news(market, item, now) for item in snapshot.events)
        ):
            return ()
    return tuple(sorted(required))


def neutral_coverage_gaps(
    snapshot: MarketWatchSnapshot, market: CanonicalUnderlyingId, *, now: datetime,
) -> tuple[str, ...]:
    """Only public source IDs required for this market, no arbitrary feed names."""
    required = _NEUTRAL_SOURCES.get(market, ())
    missing = []
    for key in required:
        rows = [state for state in snapshot.sources if state.source_id == key]
        if len(rows) != 1 or not _covers_market(rows[0], now):
            missing.append(key)
    return tuple(sorted(missing))


def qualify_demo_neutral_news(
    snapshot: MarketWatchSnapshot | None, *, now: datetime,
    market: CanonicalUnderlyingId = _MARKET,
) -> DemoAssistedNews | None:
    """Qualify a zero bias only when the watched feeds and calendar attest coverage."""
    if (
        snapshot is None or not snapshot.running or snapshot.error
        or now.utcoffset() != UTC.utcoffset(now)
    ):
        return None

    assessment = _market_intraday(snapshot.sentiments, market)
    if (
        assessment is None or assessment.contradictory or assessment.score is not None
        or assessment.bias is not DirectionalBias.UNKNOWN
        or any(
            proof.contribution is not None or market_news_relevance_rank(market, proof.item) > 0
            for proof in assessment.evidence
        )
    ):
        return None
    calendar = scanner_watch_evidence(assessment, now)
    if calendar is None or calendar.event_risk not in {EventRisk.LOW, EventRisk.MEDIUM}:
        return None

    required = _NEUTRAL_SOURCES.get(market)
    if required is None:
        return None
    sources = tuple(state for state in snapshot.sources if state.source_id in required)
    if (
        len(sources) != len(required)
        or {state.source_id for state in sources} != required
        or not all(_covers_market(state, now) for state in sources)
    ):
        return None
    if any(_pending_market_news(market, item, now) for item in snapshot.events):
        return None

    source_ids = tuple(sorted(state.source_id for state in sources))
    event = assessment.next_event
    proof_identity = (
        "demo-covered-neutral-v3", market.value, assessment.policy_version, source_ids,
        assessment.event_risk, assessment.timing,
        (event.item_id, event.scheduled_at_utc, event.scheduled_date) if event else None,
    )
    return DemoAssistedNews(
        replace(
            assessment, score=0, bias=DirectionalBias.NEUTRAL, confidence="medium", evidence=(),
        ),
        sha256(repr(proof_identity).encode()).hexdigest(),
        model=None,
        neutral_sources=source_ids,
    )


def qualify_demo_assisted_news(
    assessment: MarketNewsAssessment | None,
    sentiments: tuple[MarketSentiment, ...],
    *,
    now: datetime,
) -> DemoAssistedNews | None:
    """Keep the original calendar and admit only current, corroborated news."""
    deterministic = _market_intraday(sentiments, _MARKET)
    if (
        assessment is None or deterministic is None
        or now.utcoffset() != UTC.utcoffset(now)
    ):
        return None
    current, _ = current_scanner_assessment(deterministic, _MARKET, now)
    if current is None or current.contradictory:
        return None
    if (
        assessment.market is not _MARKET or assessment.horizon is not _HORIZON
        or assessment.policy_version != MARKET_NEWS_POLICY_VERSION
        or assessment.confidence != "medium" or assessment.contradictory
        or type(assessment.score) is not int or not 0 < abs(assessment.score) <= 100
        or not all(
            time.utcoffset() == UTC.utcoffset(time) for time in (
                assessment.as_of_utc, assessment.evaluated_at_utc, assessment.expires_at_utc,
            )
        )
        or not (
            assessment.as_of_utc <= assessment.evaluated_at_utc <= deterministic.as_of_utc
            <= now < assessment.expires_at_utc
        )
    ):
        return None
    direction = DirectionalBias.BULLISH if assessment.score > 0 else DirectionalBias.BEARISH
    if assessment.bias is not direction:
        return None
    # Leave an independently qualified directional score on the usual pipeline.
    if qualified_news_score(current, now) not in (0, None) or current.bias not in (
        direction, DirectionalBias.NEUTRAL, DirectionalBias.UNKNOWN,
    ):
        return None
    if current.score and (current.score > 0) != (direction is DirectionalBias.BULLISH):
        return None

    contributors = tuple(proof for proof in assessment.evidence if proof.contribution)
    publishers = {_publisher(proof, assessment, direction, now) for proof in contributors}
    titles = {normalize_headline(proof.item.title) for proof in contributors}
    points = sum(proof.contribution or 0 for proof in contributors)
    if (
        None in publishers or len(publishers) < 2
        or len({proof.item.item_id for proof in contributors}) != len(contributors)
        or len(titles) != len(contributors)
        or max(-100, min(100, points)) != assessment.score
    ):
        return None

    proof_identity = (
        assessment.policy_version, assessment.model, assessment.evaluated_at_utc.isoformat(),
        assessment.expires_at_utc.isoformat(), assessment.score,
        tuple(sorted(
            (proof.item.item_id, proof.item.source_url, proof.fact_excerpt, proof.contribution)
            for proof in contributors
        )),
    )
    evidence = []
    for proof in contributors:
        published = proof.item.published_at_utc
        assert published is not None
        evidence.append(SentimentEvidence(
            proof.item, proof.contribution, proof.reason_code,
            min(assessment.expires_at_utc, published + SENTIMENT_HORIZONS[_HORIZON]),
        ))
    return DemoAssistedNews(
        replace(
            current, score=assessment.score, bias=direction, confidence=assessment.confidence,
            impact=assessment.impact, evidence=tuple(evidence),
        ),
        sha256(repr(proof_identity).encode()).hexdigest(),
        assessment.model,
    )


def _market_intraday(
    sentiments: tuple[MarketSentiment, ...], market: CanonicalUnderlyingId,
) -> MarketSentiment | None:
    return next(
        (sentiment for sentiment in sentiments
         if sentiment.market is market and sentiment.horizon is _HORIZON),
        None,
    )


def _covers_market(state: WatchSourceState, now: datetime) -> bool:
    # A fresh nonempty read covers a feed even when no new item applies to the market.
    success = state.last_success_at_utc
    return (
        state.kind == "official" and state.status == "available"
        and success is not None and success.utcoffset() == UTC.utcoffset(now)
        and success == state.last_attempt_at_utc
        and timedelta(0) <= now - success <= timedelta(seconds=2 * state.interval_seconds)
        and (state.observed_items or 0) > 0
    )


def _pending_market_news(market: CanonicalUnderlyingId, item: WatchItem, now: datetime) -> bool:
    if market_news_relevance_rank(market, item) <= 0:
        return False
    cutoff = now - SENTIMENT_HORIZONS[_HORIZON]
    if item.published_date is not None:
        return item.published_date >= cutoff.date()
    return (item.published_at_utc or item.evidence_received_at_utc or item.observed_at_utc) > cutoff


def _publisher(
    proof: MarketNewsEvidence, assessment: MarketNewsAssessment,
    direction: DirectionalBias, now: datetime,
) -> str | None:
    item = proof.item
    excerpt = proof.fact_excerpt
    published = item.published_at_utc
    if (
        item.verification != "official" or item.source_url is None
        or not excerpt or excerpt.strip() != excerpt or len(excerpt) < 8
        or len(excerpt.split()) < 2 or excerpt not in item.title
        or proof.bias is not direction
        or type(proof.contribution) is not int or not 1 <= abs(proof.contribution) <= 30
        or (proof.contribution > 0) != (direction is DirectionalBias.BULLISH)
        or published is None
        or not (
            assessment.as_of_utc - SENTIMENT_HORIZONS[_HORIZON] < published
            <= item.observed_at_utc <= assessment.as_of_utc
        )
        or (item.evidence_received_at_utc or item.observed_at_utc) > assessment.as_of_utc
        or now >= published + SENTIMENT_HORIZONS[_HORIZON]
    ):
        return None
    try:
        source = urlsplit(item.source_url)
        if (
            source.scheme != "https" or source.port not in (None, 443)
            or source.username is not None or source.password is not None
            or market_news_relevance_rank(_MARKET, item) <= 0
        ):
            return None
    except ValueError:
        return None
    return _OFFICIAL_PUBLISHERS.get(source.hostname)
