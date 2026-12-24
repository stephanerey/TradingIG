"""Read-only catalogue, quote and news evidence for the advisory engine."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from trading_ig_assistant.adapters.ig_manual_demo import demo_commodity_fee_kind
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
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
    MarketPlanDecision,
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
from trading_ig_assistant.domain.products import AssetClass, ProductDirection, ProductType
from trading_ig_assistant.services.cfd_commission import resolve_cash_cfd_fee
from trading_ig_assistant.services.cfd_fx import cfd_fx_rate
from trading_ig_assistant.services.demo_calendar import material_calendar as _is_material_calendar
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.market_news_relevance import monetary_policy_change
from trading_ig_assistant.services.market_plan_service import update_market_plan
from trading_ig_assistant.services.market_plan_sources import trusted_market_source
from trading_ig_assistant.services.market_sentiment_service import (
    FED_HOLD_AFTER,
    FED_HOLD_BEFORE,
    earliest_calendar_event_utc,
)
from trading_ig_assistant.utils.redaction import is_secret_key

_EARLY = FED_HOLD_BEFORE
_LATE = FED_HOLD_AFTER
_HORIZON = SENTIMENT_HORIZONS[SentimentHorizon.INTRADAY]
# Five dossiers and at most eight new public sources per market admit at most
# 5 × 6100 + 40 × 790 bytes plus the envelope under OpenAI's 64 KB boundary.
_MAX_MARKET_BYTES = 6_100
_MAX_SOURCE_BYTES = 790
_MAX_EVENTS = 8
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
        if value.timestamp_ms is None or value.timestamp_ms < 100_000_000_000:
            return None
        observed_at = datetime.fromtimestamp(value.timestamp_ms / 1000, tz=UTC)
        return MarketQuote(
            value.epic,
            Decimal(str(value.bid)),
            Decimal(str(value.offer)),
            observed_at,
            received_at,
            "IG STREAM",
            delayed=value.delayed is True,
        )
    except (ValueError, ArithmeticError, OverflowError, OSError):
        return None


def _plan_events(watch: MarketWatchSnapshot, now: datetime) -> tuple[WatchItem, ...]:
    # The GUI agenda is capped and drops past announcements immediately. The scoring
    # calendar has revision-aware history, including elapsed events in their hold.
    items = {item.item_id: item for item in watch.events if _received(item) <= now}
    for item in watch.calendar_evidence:
        if _received(item) <= now and _is_material_calendar(item):
            items[item.item_id] = item
    for report in watch.sentiments:
        item = report.next_event
        if (
            report.horizon is SentimentHorizon.INTRADAY and report.as_of_utc <= now
            and item is not None and _received(item) <= now
            and (report.event_risk is EventRisk.HIGH or _is_material_calendar(item))
        ):
            items.setdefault(item.item_id, item)
    return tuple(items.values())


def revised_advice_markets(
    previous: MarketWatchSnapshot | None, current: MarketWatchSnapshot,
    cited: set[str], now: datetime,
) -> set[str]:
    """An official correction supersedes even a non-triggering title."""
    if not previous or previous is current or not cited:
        return set()
    old = {item.item_id: item for item in _plan_events(previous, now)}
    affected = set()
    for item in _plan_events(current, now):
        prior = old.get(item.item_id)
        if item.verification != "official":
            continue
        if prior and item != prior and _source_id(prior) in cited and (
            prior.markets != item.markets or _source_id(prior) != _source_id(item)
        ):
            affected.update(market.value for market in prior.markets)
    return affected


def material_news_ids(
    watch: MarketWatchSnapshot | None, now: datetime, *,
    market: CanonicalUnderlyingId | None = None,
) -> frozenset[str]:
    if watch is None or not watch.running or watch.error:
        return frozenset()
    # The scheduled instant invalidates pre-event research once. This phase is only
    # a cache key. It neither asserts publication nor changes the cited source ID.
    return frozenset(
        _source_id(item) + (
            ":due" if item.scheduled_at_utc is not None and item.scheduled_at_utc <= now else ""
        )
        for item in _plan_events(watch, now)
        if item.markets and (market is None or market in item.markets)
        and (
            (
                _is_material_calendar(item)
                and item.scheduled_at_utc is not None
                and -_LATE * 2 <= item.scheduled_at_utc - now <= _EARLY
            )
            or (_is_material_news(item) and now - _received(item) <= _EARLY
                and trusted_market_source(item.title, item.source_url, item.verification))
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
            (item for item in _plan_events(watch, now) if market in item.markets),
            key=lambda item: _watch_order(item, now),
        )
    )
    coverage = any(_source_covers(state, market, now) for state in watch.sources)
    sentiment = next(
        (
            item
            for item in watch.sentiments
            if item.market is market and item.horizon is SentimentHorizon.INTRADAY
            and item.as_of_utc <= now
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
    # A scored hold is authoritative even when its event left the visible agenda.
    # Other material schedules can extend this hold, never shorten it.
    scored_until = sentiment.hold_until_utc if sentiment.event_risk is EventRisk.HIGH else None
    if scored_until is not None and scored_until <= now:
        closed.append(scored_until)
        scored_until = None
    last_hold_end = max(closed, default=None)
    covered = sentiment.calendar_covered
    if active or scored_until is not None:
        timing, risk = "hold", EventRisk.HIGH
        focus = sentiment.next_event if scored_until else None
        ends = [scored_until] if scored_until is not None else []
        if active:
            focus = focus or active[0]
            ends.append(active[-1].scheduled_at_utc + _LATE)
        until = max(ends)
    elif (
        sentiment.event_risk is EventRisk.MEDIUM and sentiment.next_event is not None
        and sentiment.next_event.scheduled_at_utc is not None
        and sentiment.next_event.scheduled_at_utc > now
        and (upcoming is None or sentiment.next_event.scheduled_at_utc
             <= earliest_calendar_event_utc(upcoming))
    ):
        timing, risk = sentiment.timing, sentiment.event_risk
        focus, until = sentiment.next_event, None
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
        and until is None
        and last_hold_end is None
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


def watch_health(
    watch: MarketWatchSnapshot | None, market: CanonicalUnderlyingId, now: datetime,
) -> dict[str, int]:
    """Report source failures separately from a successful poll without a catalyst."""
    if watch is None or not watch.running:
        return {"offline": 1}
    if watch.error:
        return {"failed": 1}
    counts: dict[str, int] = {}
    for state in watch.sources:
        if state.kind != "official" or (
            state.source_id not in _NEWS_SOURCES[market] and market not in state.useful_markets
        ):
            continue
        if _source_covers(state, market, now):
            code = "current"
        elif state.status == "partial":
            code = "partial"
        elif state.status == "stale" or (
            state.status == "available" and state.last_success_at_utc
            and now - state.last_success_at_utc > timedelta(seconds=state.interval_seconds * 2)
        ):
            code = "stale"
        elif state.status in ("unavailable", "quota"):
            code = "failed"
        else:
            code = "unknown"
        counts[code] = counts.get(code, 0) + 1
    return counts or {"unknown": 1}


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


def _is_material_news(item: WatchItem) -> bool:
    return not _is_calendar(item) and (
        _NEWS_TRIGGER.search(item.title) is not None or monetary_policy_change(item)
    )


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
    *,
    environment: IGEnvironment | None = None,
    followed: tuple[str, ...] = (),
    account_type: str | None = None,
    eur_usd: DemoQuote | None = None,
    as_of_utc: datetime | None = None,
) -> dict[CanonicalUnderlyingId, tuple[ContractTerms, ...]]:
    markets: dict[CanonicalUnderlyingId, list[ContractTerms]] = {}
    estimates = dict(getattr(getattr(config, "trading_preferences", None), "plan_estimates", ()))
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
        minimum_size = row.min_size
        expiry = row.expiry
        fee = config.scanner_execution_costs.fee_for_product_type(row.product_type)
        fee_source = "manual_fee_per_unit_per_side" if fee is not None else None
        minimum_notional = None
        slippage = financing = None
        native = getattr(row, "cfd_terms", None)
        is_reference = row.epic == reference.reference_epic and reference.verified
        verified = False
        conversion = None
        if row.product_type == ProductType.CASH_OR_DFB and exact and (
            is_reference or row.epic in followed
        ):
            if native is not None:
                # Currency and point value come only from the scoped instrument parser.
                kind = demo_commodity_fee_kind(native, environment)
                verified = (
                    native.epic == row.epic
                    and (native.expiry in {"-", "DFB"} or kind == "oil_future")
                    and row.expiry in (None, native.expiry)
                    and row.min_size in (None, native.minimum_size)
                    and row.point_value in (None, native.point_value)
                    and (native.instrument_type in {"INDICES", "COMMODITIES"}
                         or kind == "spot_gold")
                    and account_type == "CFD" and environment is not None
                )
                if verified:
                    minimum_size, point_value = native.minimum_size, native.point_value
                    currency, expiry = native.currency, native.expiry
                    fx = None
                    if (
                        environment is IGEnvironment.DEMO and row.epic in followed
                        and row.epic in ("CS.D.CFEGOLD.CEF.IP", "IX.D.NASDAQ.IEN.IP")
                        and account_currency == "EUR" and currency == "USD"
                        and eur_usd is not None and as_of_utc is not None
                    ):
                        fx = cfd_fx_rate("EUR", "USD", eur_usd, as_of_utc)
                        if fx is not None:
                            conversion = MarketQuote(
                                "CS.D.EURUSD.CEF.IP", fx.bid, fx.offer, eur_usd.observed_at_utc,
                                eur_usd.received_at_utc, "DEMO_PRICE_EUR_USD",
                            )
                    if quote is not None and quote.epic == row.epic:
                        costs = resolve_cash_cfd_fee(
                            fee, environment=environment, account_currency=account_currency,
                            contract_currency=currency,
                            asset_class=(AssetClass.COMMODITIES if kind
                                         else AssetClass(native.instrument_type.lower())),
                            expiry=expiry, contract=native, fx_rate=fx,
                            exact_followed_contract=row.epic in followed, size=minimum_size,
                            point_value=point_value, prices=(quote.bid, quote.ask),
                        )
                        if costs is not None:
                            fee, fee_source = costs.per_unit_per_side, costs.source
                            minimum_notional = costs.minimum_notional
            estimate = estimates.get(reference.market)
            if estimate is not None and verified:
                slippage = estimate.slippage_points_per_side
                financing = estimate.financing_per_unit * minimum_size
        markets.setdefault(reference.market, []).append(
            ContractTerms(
                epic=row.epic,
                product_type=ProductType(row.product_type),
                quote=quote,
                direction=direction,
                currency=currency,
                minimum_size=minimum_size,
                point_value=point_value,
                account_accessible=True if exact else None,
                commission_per_unit_per_side=fee,
                commission_source=fee_source,
                fee_minimum_notional=minimum_notional,
                slippage_points_per_side=slippage,
                financing_cost=financing,
                followed=row.epic in followed,
                verified_cfd=verified,
                qualification_issue=getattr(row, "cfd_issue", None),
                missing_field=getattr(row, "cfd_field", None),
                native_issue=getattr(getattr(row, "cfd_native", None), "issue", None),
                account_issue=getattr(getattr(row, "cfd_account", None), "issue", None),
                instrument_type=getattr(row, "instrument_type", None),
                tradeable=(
                    row.status == "TRADEABLE" if row.status_provenance is not None
                    and getattr(row.status_provenance, "status", row.status) == row.status else None
                ),
                price_scale_verified=verified or is_reference or (
                    reference.verified and exact and barrier is not None
                    and barrier.value_per_point is not None and barrier.knockout is not None
                ),
                source_market=reference.market,
                knock_out=row.ko_level,
                strike=row.strike,
                expiry=expiry,
                conversion_rate=Decimal(1) if currency and currency == account_currency else None,
                conversion_currency=account_currency, eur_usd=conversion,
            )
        )
    return {
        market: tuple(
            sorted(
                items,
                key=lambda item: (
                    not item.followed,
                    not item.verified_cfd,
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
        "category": item.category.value,
        "available_at_utc": _date(_received(item)),  # Local evidence, not inferred publication.
        "title_complete": title == " ".join(item.title.split()),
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
    # Preserve the individual dates and attested figures ahead of duplicate labels.
    for field in ("available_at_utc", "category", "source"):
        if _packet_size(data) > _MAX_SOURCE_BYTES:
            data.pop(field, None)
    excess = _packet_size(data) - _MAX_SOURCE_BYTES
    if excess > 0:
        data["title"] = _bounded_text(title, max(24, len(title.encode("utf-8")) - excess - 1))
        data["title_complete"] = False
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


def structure_key(plan: MarketPlan) -> str:
    """Material identity only. A price, spread or confirmation does not change the zone."""
    fields = (
        plan.plan_id, plan.market, plan.reference_epic, plan.price_basis, plan.side,
        plan.scenario, plan.created_at_utc.isoformat(), plan.expires_at_utc.isoformat(),
        plan.zone_low, plan.zone_high, plan.invalidation, plan.target, plan.trigger,
        plan.trigger_operator, plan.source_ids, plan.origin,
    )
    return sha256(repr(fields).encode()).hexdigest()[:32]


def _selectable(plan: MarketPlan, snapshot: MarketSnapshot) -> bool:
    return (
        plan.origin == "technical" and plan.market is snapshot.market
        and plan.reference_epic == snapshot.reference_epic
        and plan.price_basis is snapshot.price_basis
        and (plan.evaluated_at_utc or plan.created_at_utc) <= snapshot.as_of_utc
        < plan.entry_until_utc
        and update_market_plan(plan, snapshot).decision is not MarketPlanDecision.DISCARDED
    )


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
        plan for plan in plans
        if _PUBLIC_REF.fullmatch(plan.plan_id) and len(plan.plan_id) <= 107
        and _selectable(plan, snapshot)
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
            "closed": len(item.candles),
            "change_last_bar": (
                _number(item.candles[-1].close - item.candles[-1].open) if item.candles else None
            ),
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
                "fresh": term.quote.is_fresh_at(snapshot.as_of_utc) if term.quote else False,
                "observed_utc": _date(term.quote.observed_at_utc) if term.quote else None,
                "received_utc": _date(term.quote.received_at_utc) if term.quote else None,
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
        "next_event": _bounded_text(snapshot.next_event.title, 120)
        if snapshot.next_event else None,
        "event_time_utc": _date(snapshot.next_event.scheduled_at_utc)
        if snapshot.next_event else None,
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
                "formed_at": _date(plan.created_at_utc),
                "structure": structure_key(plan),
                "valid_until": _date(plan.entry_until_utc),
                "thesis_until": _date(plan.expires_at_utc),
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
        if len(contracts) > 2:
            contracts.pop()
        elif len(oldest) > 2:
            oldest.pop(0)
        elif len(contracts) > 1:
            contracts.pop()
        elif extra := next((level for level in levels if "frame" in level), None):
            # Local plan references are indispensable to safely decode the proposal.
            levels.remove(extra)
        elif oldest:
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
