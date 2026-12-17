"""Read-only catalogue, quote and news evidence for the advisory engine."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.catalogue import ProductRowVM
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_data import Candle, Quote
from trading_ig_assistant.domain.market_navigation import (
    INITIAL_IG_REFERENCE_EPICS,
    resolve_ig_display_reference,
)
from trading_ig_assistant.domain.market_plans import (
    ContractTerms,
    MarketPlan,
    MarketQuote,
    MarketSnapshot,
)
from trading_ig_assistant.domain.market_sentiment import (
    SENTIMENT_HORIZONS,
    MarketSentiment,
    SentimentHorizon,
)
from trading_ig_assistant.domain.market_watch import (
    MarketWatchSnapshot,
    WatchConsensus,
    WatchItem,
    WatchSourceState,
    WatchValue,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductDirection, ProductType
from trading_ig_assistant.services.market_sentiment_service import earliest_calendar_event_utc
from trading_ig_assistant.utils.redaction import is_secret_key

_EARLY = timedelta(minutes=30)
_LATE = timedelta(minutes=15)
_HORIZON = SENTIMENT_HORIZONS[SentimentHorizon.INTRADAY]
# Five dossiers and at most eight new public sources per market admit at most
# 5 × 6100 + 40 × 790 bytes plus the envelope under OpenAI's 64 KB boundary.
_MAX_MARKET_BYTES = 6_100
_MAX_SOURCE_BYTES = 790
_MAX_EVENTS = 8
_MATERIAL = re.compile(
    r"fomc meeting|fomc press conference|monetary policy decision|interest rate decision|"
    r"employment situation|nonfarm payroll|consumer price index|inflation \(hicp\)|"
    r"gross domestic product.*advance estimate|weekly petroleum status report|"
    r"opec.*(?:meeting|decision)",
    re.IGNORECASE,
)
_NEWS_TRIGGER = re.compile(
    r"sanc(?:tion|ción)|tariff|ceasefire|oil supply|embargo|strait of hormuz|"
    r"tarif douanier|cessez.le.feu|d[ée]troit d.ormuz|surprise rate|"
    r"\b(?:denies|denied|denial|refutes|retracts|correction|d[ée]ment\w*|rectifi\w*)\b",
    re.IGNORECASE,
)
_NEWS_SOURCES = {
    CanonicalUnderlyingId.FRANCE_40: {
        "insee-conjoncture-rss",
        "eurostat-euro-indicators-atom",
        "ecb-press-rss",
    },
    CanonicalUnderlyingId.GERMANY_40: {"eurostat-euro-indicators-atom", "ecb-press-rss"},
    CanonicalUnderlyingId.US_TECH_100: {
        "federal-reserve-monetary-rss",
        "bea-national-releases-rss",
        "census-economic-indicators-rss",
    },
    CanonicalUnderlyingId.SPOT_GOLD: {"federal-reserve-monetary-rss", "ecb-press-rss"},
    CanonicalUnderlyingId.US_CRUDE: {"eia-today-in-energy"},
}
_PUBLIC_REF = re.compile(r"[A-Za-z0-9._:-]{1,120}\Z")


def reference_order(
    config: AppConfig,
    followed: tuple[str, ...],
) -> tuple[tuple[CanonicalUnderlyingId, str], ...]:
    references = dict(INITIAL_IG_REFERENCE_EPICS)
    followed_markets = (
        reference.market
        for epic in followed
        if (reference := resolve_ig_display_reference(epic, config.product_market_bindings))
        is not None
    )
    return tuple(
        (market, references[market])
        for market in dict.fromkeys(
            (
                *followed_markets,
                *references,
            )
        )
    )


def exact_stream_quote(value: Quote, received_at: datetime) -> MarketQuote | None:
    if value.bid is None or value.offer is None or value.snapshot:
        return None
    try:
        observed_at = (
            datetime.fromtimestamp(value.timestamp_ms / 1000, tz=UTC)
            if value.timestamp_ms is not None and value.timestamp_ms >= 100_000_000_000
            else received_at
        )
        return MarketQuote(
            value.epic,
            Decimal(str(value.bid)),
            Decimal(str(value.offer)),
            observed_at,
            received_at,
            "IG STREAM" if observed_at != received_at else "IG STREAM · réception",
            delayed=value.delayed is True,
        )
    except (ValueError, ArithmeticError, OverflowError, OSError):
        return None


def material_news_ids(watch: MarketWatchSnapshot | None, now: datetime) -> frozenset[str]:
    if watch is None or not watch.running or watch.error:
        return frozenset()
    return frozenset(
        _source_id(item)
        for item in watch.events
        if item.markets
        and _received(item) <= now
        and (
            (
                _is_material_calendar(item)
                and item.scheduled_at_utc is not None
                and -_LATE * 2 <= item.scheduled_at_utc - now <= _EARLY
            )
            or (_is_material_news(item) and now - _received(item) <= _EARLY)
        )
    )


def watch_inputs(
    watch: MarketWatchSnapshot | None,
    market: CanonicalUnderlyingId,
    now: datetime,
) -> tuple[MarketSentiment | None, bool, tuple[WatchItem, ...]]:
    if watch is None or not watch.running or watch.error:
        return None, False, ()
    events = tuple(
        sorted(
            (item for item in watch.events if market in item.markets and _received(item) <= now),
            key=lambda item: _watch_order(item, now),
        )
    )
    coverage = any(_source_covers(state, market, now) for state in watch.sources)
    sentiment = next(
        (
            item
            for item in watch.sentiments
            if item.market is market and item.horizon is SentimentHorizon.INTRADAY
        ),
        None,
    )
    if sentiment is None:
        return None, coverage, events
    scheduled = sorted(
        (item for item in events if _is_material_calendar(item)),
        key=lambda item: (earliest_calendar_event_utc(item), item.item_id),
    )
    active = tuple(
        item
        for item in scheduled
        if item.scheduled_at_utc is not None
        and item.scheduled_at_utc - _EARLY <= now < item.scheduled_at_utc + _LATE
    )
    upcoming = next(
        (
            item
            for item in scheduled
            if earliest_calendar_event_utc(item) >= now
            or item.scheduled_date is not None
            and item.scheduled_date >= now.date()
        ),
        None,
    )
    closed = [
        item.scheduled_at_utc + _LATE
        for item in scheduled
        if item.scheduled_at_utc is not None and item.scheduled_at_utc + _LATE <= now
    ]
    if sentiment.last_hold_end_utc is not None and sentiment.last_hold_end_utc <= now:
        closed.append(sentiment.last_hold_end_utc)
    last_hold_end = max(closed, default=None)
    covered = sentiment.calendar_covered
    if active:
        timing, risk = "hold", EventRisk.HIGH
        focus = active[0]
        until = active[-1].scheduled_at_utc + _LATE
    elif upcoming is not None:
        focus, until = upcoming, None
        if earliest_calendar_event_utc(upcoming) - _EARLY > now + _HORIZON:
            timing, risk = "distant", EventRisk.LOW if covered else EventRisk.UNKNOWN
        elif upcoming.scheduled_at_utc is None:
            timing, risk = "date_only", EventRisk.UNKNOWN
        else:
            timing, risk = "upcoming", EventRisk.MEDIUM
    else:
        timing, risk = ("clear", EventRisk.LOW) if covered else ("unknown", EventRisk.UNKNOWN)
        focus = until = None
    if (
        not coverage
        and sentiment.score is None
        and not sentiment.evidence
        and focus is None
        and not covered
    ):
        return None, False, events
    return (
        replace(
            sentiment,
            next_event=focus,
            timing=timing,
            event_risk=risk,
            hold_until_utc=until,
            last_hold_end_utc=last_hold_end,
        ),
        coverage,
        events,
    )


def _source_covers(state: WatchSourceState, market: CanonicalUnderlyingId, now: datetime) -> bool:
    return (
        state.status == "available"
        and state.kind == "official"
        and state.last_success_at_utc is not None
        and state.observed_items is not None
        and timedelta(0)
        <= now - state.last_success_at_utc
        <= timedelta(seconds=state.interval_seconds * 2)
        and (state.source_id in _NEWS_SOURCES[market] or market in state.useful_markets)
    )


def _received(item: WatchItem) -> datetime:
    return item.evidence_received_at_utc or item.observed_at_utc


def _is_material_calendar(item: WatchItem) -> bool:
    return (
        item.verification == "official"
        and item.source_url is not None
        and _is_calendar(item)
        and _MATERIAL.search(item.title) is not None
    )


def _is_material_news(item: WatchItem) -> bool:
    return not _is_calendar(item) and _NEWS_TRIGGER.search(item.title) is not None


def _is_calendar(item: WatchItem) -> bool:
    return item.scheduled_at_utc is not None or item.scheduled_date is not None


def _watch_order(item: WatchItem, now: datetime) -> tuple[int, float, str]:
    if _is_calendar(item):
        distance = (earliest_calendar_event_utc(item) - now).total_seconds()
        if (
            _is_material_calendar(item)
            and -_LATE.total_seconds() <= distance <= _HORIZON.total_seconds()
        ):
            return (0, abs(distance), item.item_id)
        return (3, abs(distance), item.item_id)
    recent = _received(item)
    material = _is_material_news(item) and now - recent <= _HORIZON
    return (1 if material else 2, -recent.timestamp(), item.item_id)


def terms_by_market(
    config: AppConfig,
    rows: tuple[ProductRowVM, ...],
    quotes: dict[str, MarketQuote],
    account_currency: str | None,
) -> dict[CanonicalUnderlyingId, tuple[ContractTerms, ...]]:
    markets: dict[CanonicalUnderlyingId, list[ContractTerms]] = {}
    for row in rows:
        reference = resolve_ig_display_reference(row.epic, config.product_market_bindings)
        if reference is None or row.product_type == ProductType.UNKNOWN:
            continue
        barrier = row.demo_barrier
        quote = quotes.get(row.epic)
        point_value = barrier.value_per_point if barrier is not None else row.point_value
        exact = row.exact_identity
        currency = (barrier.currency if barrier is not None else None) or row.currency
        direction = ProductDirection(row.direction)
        markets.setdefault(reference.market, []).append(
            ContractTerms(
                epic=row.epic,
                product_type=ProductType(row.product_type),
                quote=quote,
                direction=direction,
                currency=currency,
                minimum_size=row.min_size,
                point_value=point_value,
                account_accessible=True if exact else None,
                commission_per_unit_per_side=config.scanner_execution_costs.fee_for_product_type(
                    row.product_type,
                ),
                tradeable=row.status == "TRADEABLE" if row.status_provenance is not None else None,
                price_scale_verified=row.epic == reference.reference_epic or (
                    reference.verified and exact and barrier is not None
                    and barrier.value_per_point is not None and barrier.knockout is not None
                ),
                source_market=reference.market,
                knock_out=row.ko_level,
                strike=row.strike,
                expiry=row.expiry,
                conversion_rate=Decimal(1) if currency and currency == account_currency else None,
                conversion_currency=account_currency,
            )
        )
    return {
        market: tuple(
            sorted(
                items,
                key=lambda item: (
                    item.quote is None,
                    item.account_accessible is not True,
                    item.quote.spread if item.quote is not None else Decimal(0),
                    item.epic,
                ),
            )[:8]
        )
        for market, items in markets.items()
    }


def source_entry(item: WatchItem) -> dict[str, object] | None:
    url = _public_url(item.source_url)
    if url is None:
        return None
    title = _bounded_text(item.title, 220)
    if not title:
        return None
    value = item.published_value
    consensus = item.consensus
    data = {
        "source_id": _source_id(item),
        "title": title,
        "url": url,
        "source": _bounded_text(item.source, 80),
        "verification": item.verification,
        "published_at_utc": _date(item.published_at_utc),
        "published_date": _date(item.published_date),
        "updated_at_utc": _date(item.updated_at_utc),
        "first_received_at_utc": _date(item.observed_at_utc),
        "version_received_at_utc": _date(item.evidence_received_at_utc),
        "scheduled_at_utc": _date(item.scheduled_at_utc),
        "scheduled_date": _date(item.scheduled_date),
        "value": as_public_value(value) if value is not None else None,
        "consensus": as_public_consensus(consensus) if consensus is not None else None,
        "material": _is_material_calendar(item) or _is_material_news(item),
    }
    data = {key: value for key, value in data.items() if value is not None}
    excess = _packet_size(data) - _MAX_SOURCE_BYTES
    if excess > 0:
        data["title"] = _bounded_text(title, max(24, len(title.encode("utf-8")) - excess))
    return data if _packet_size(data) <= _MAX_SOURCE_BYTES else None


def _public_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        url = urlsplit(value)
        query = [
            (key, part)
            for key, part in parse_qsl(url.query, max_num_fields=40)
            if not is_secret_key(key)
            and key.casefold().replace("_", "-")
            not in {
                "account",
                "account-id",
                "accountid",
                "client-id",
                "signature",
                "session",
                "key",
                "auth",
                "cst",
                "sig",
                "credential",
                "code",
                "user",
                "userid",
                "username",
            }
            and not key.casefold().startswith(("utm_", "x-amz-", "x-goog-"))
        ]
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            return None
        if url.port not in {None, 443} or any(character.isspace() for character in value):
            return None
        public = urlunsplit(("https", url.netloc.lower(), url.path, urlencode(query), ""))
    except ValueError:
        return None
    return public if len(public.encode("utf-8")) <= 400 else None


def _source_id(item: WatchItem) -> str:
    version = (
        item.item_id,
        item.title,
        item.verification,
        _public_url(item.source_url),
        _date(item.published_at_utc),
        _date(item.updated_at_utc),
        _date(item.evidence_received_at_utc),
        _date(item.scheduled_at_utc),
        _date(item.scheduled_date),
        as_public_value(item.published_value) if item.published_value else None,
        as_public_consensus(item.consensus) if item.consensus else None,
    )
    return "watch_" + sha256(json.dumps(version, ensure_ascii=False).encode()).hexdigest()[:20]


def _date(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def as_public_value(value: WatchValue) -> dict[str, object]:
    return {
        "metric": value.metric,
        "change_pct": str(value.change_pct),
        "year": value.year,
        "quarter": value.quarter,
        "advance_estimate": value.advance_estimate,
    }


def as_public_consensus(value: WatchConsensus) -> dict[str, object]:
    return {
        "value": as_public_value(value.value),
        "source_url": _public_url(value.source_url),
        "published_date": _date(value.published_date),
        "received_at_utc": _date(value.received_at_utc),
    }


def _bounded_text(value: str, limit: int) -> str:
    text = " ".join(value.split())
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")


def _packet_size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def dossier_market(
    snapshot: MarketSnapshot,
    plans: tuple[MarketPlan, ...],
    terms: tuple[ContractTerms, ...],
    events: tuple[dict[str, object], ...],
) -> dict[str, object]:
    quote = snapshot.quote
    levels = [
        {
            "id": level.level_id,
            "role": level.role,
            "frame": level.timeframe,
            "price": _number(level.price),
            "basis": level.price_basis.value.upper(),
        }
        for level in snapshot.levels
        if _PUBLIC_REF.fullmatch(level.level_id)
    ]
    plans = tuple(
        plan for plan in plans if _PUBLIC_REF.fullmatch(plan.plan_id) and len(plan.plan_id) <= 107
    )[:2]
    for plan in plans:
        if plan.zone_low is not None and plan.zone_high is not None:
            levels.append(
                {
                    "id": f"{plan.plan_id}:zone",
                    "role": "zone",
                    "price": _number((plan.zone_low + plan.zone_high) / 2),
                    "low": _number(plan.zone_low),
                    "high": _number(plan.zone_high),
                    "basis": plan.price_basis.value.upper(),
                }
            )
        for role, value in (
            ("trigger", plan.trigger),
            ("invalidation", plan.invalidation),
            ("target", plan.target),
        ):
            if value is not None:
                levels.append(
                    {
                        "id": f"{plan.plan_id}:{role}",
                        "role": role,
                        "price": _number(value),
                        "basis": plan.price_basis.value.upper(),
                    }
                )
    levels = list({level["id"]: level for level in levels if len(level["id"]) <= 120}.values())
    horizons = [
        {
            "frame": item.timeframe,
            "bias": item.bias.value,
            "atr": _number(item.atr),
            "bars_utc_ohlc": [_bar(c) for c in item.candles[-8:]],
            "gap": item.excluded_pre_gap,
        }
        for item in snapshot.horizons[:4]
    ]
    contracts = list(
        {
            term.epic: {
                "contract_id": term.epic,
                "type": term.product_type.value,
                "direction": term.direction.value,
                "currency": (term.currency or "")[:3] or None,
                "minimum_size": _number(term.minimum_size),
                "point_value": _number(term.point_value),
                "bid": _number(term.quote.bid) if term.quote else None,
                "ask": _number(term.quote.ask) if term.quote else None,
                "ko": _number(term.knock_out),
                "strike": _number(term.strike),
                "expiry": _bounded_text(term.expiry, 24) if term.expiry else None,
            }
            for term in terms[:8]
            if _PUBLIC_REF.fullmatch(term.epic)
        }.values()
    )
    packet = {
        "market": snapshot.market.value,
        "reference_epic": snapshot.reference_epic,
        "price_basis": snapshot.price_basis.value.upper(),
        "quote": (
            {
                "bid": _number(quote.bid),
                "ask": _number(quote.ask),
                "observed_at_utc": _date(quote.observed_at_utc),
                "received_at_utc": _date(quote.received_at_utc),
                "fresh": quote.is_fresh_at(snapshot.as_of_utc),
            }
            if quote
            else None
        ),
        "levels": levels,
        "missing": [_bounded_text(code, 36) for code in snapshot.missing[:12]],
        "watch": _bounded_text(snapshot.context_reason, 48),
        "event_risk": snapshot.event_risk.value,
        "event_hold_until_utc": _date(snapshot.hold_until_utc),
        "session_status": (
            _bounded_text(snapshot.market_status, 30) if snapshot.market_status else None
        ),
        "horizons": horizons,
        "plans": [
            {
                "id": plan.plan_id,
                "side": plan.side.value,
                "scenario": plan.scenario.value,
                "decision": plan.decision.value,
                "zone_ref": f"{plan.plan_id}:zone" if plan.zone_low is not None else None,
                "valid_until": _date(plan.expires_at_utc),
            }
            for plan in plans
        ],
        "events": [
            {"source_id": source_id}
            for event in events[:_MAX_EVENTS]
            if isinstance((source_id := event.get("source_id")), str)
            and _PUBLIC_REF.fullmatch(source_id)
        ],
        "contracts": contracts,
    }
    while _packet_size(packet) > _MAX_MARKET_BYTES:
        oldest = max((row["bars_utc_ohlc"] for row in horizons), key=len, default=[])
        if len(oldest) > 2 or (oldest and len(contracts) <= 2):
            oldest.pop(0)
        elif contracts:
            contracts.pop()
        else:
            break
    return packet


def _number(value: Decimal | None) -> str | None:
    if value is None or not value.is_finite():
        return None
    text = str(value)
    return text if len(text) <= 40 else None


def _bar(candle: Candle) -> list[str | None]:
    return [
        candle.timestamp.isoformat(),
        *(
            _number(value)
            for value in (
                candle.open,
                candle.high,
                candle.low,
                candle.close,
            )
        ),
    ]
