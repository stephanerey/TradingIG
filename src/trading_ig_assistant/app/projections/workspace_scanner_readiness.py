"""Explain Scanner data readiness using evidence from the current IG generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import (
    CatalogueVM,
    MarketStatusEvidence,
)
from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerVM
from trading_ig_assistant.app.projections.scanner_context import current_scanner_assessment
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS
from trading_ig_assistant.domain.market_sentiment import MarketSentiment, SentimentHorizon
from trading_ig_assistant.domain.market_watch import WatchItem

_COST_BLOCKERS = (
    "CFD_IDENTITY_UNVERIFIED", "CFD_CURRENCY_UNVERIFIED", "CFD_PRICE_UNIT_UNVERIFIED",
    "CFD_PRODUCT_UNSUPPORTED", "CFD_DETAILS_INVALID", "CFD_TERMS_UNVERIFIED",
    "CFD_POINT_VALUE_MISSING", "CFD_FX_PAIR_UNVERIFIED", "CFD_FX_QUOTE_MISSING",
    "CFD_FX_NOT_REQUESTED", "CFD_FX_PAIR_NOT_FOUND", "CFD_FX_QUOTE_STALE",
    "CFD_FX_INCOMPATIBLE", "CFD_FX_RATE_ONLY", "CFD_REFERENCE_NOT_FOLLOWED",
    "CFD_COMMISSION_DATED",
    "CFD_COMMISSION_CURRENCIES", "CFD_SPREAD_MISSING", "CFD_COMMISSION_UNVERIFIED",
)
_ANALYSIS_BLOCKERS = (
    ("execution_cost_input_missing", {"EXECUTION_COST_INPUT_MISSING", "MISSING_EXECUTION_COST"}),
    ("missing_context", {"MISSING_CONTEXT"}),
    ("missing_market_risk", {"MARKET_RISK_UNKNOWN", "MISSING_MARKET_RISK"}),
    ("component_veto", {"COMPONENT_VETO"}),
    ("below_watch_threshold", {"BELOW_WATCH_THRESHOLD"}),
)
# A reference CHART publishes M1 observations. The receipt monitor tolerates one
# additional interval. PRICE freshness still uses QUOTE_FRESHNESS_SECONDS.
_REFERENCE_RECEPTION_MAX_AGE = timedelta(minutes=2)


@dataclass(frozen=True)
class ScannerReadiness:
    name: str
    state: str
    reason: str | None
    observed_candles: int
    required_candles: int
    quote_at_utc: datetime | None = None
    status_at_utc: datetime | None = None
    blockers: tuple[str, ...] = ()
    price_state: str | None = None
    reference_received_at_utc: datetime | None = None
    side: SignalSide | None = None
    ranking_score: Decimal | None = None
    execution_cost_percent: Decimal | None = None
    calendar_event: WatchItem | None = None
    calendar_hold_until_utc: datetime | None = None
    reference_epic: str = ""
    cfd_field: str | None = None


def project_scanner_readiness(
    scanner: ScannerVM,
    catalogue: CatalogueVM,
    header: AccountHeaderVM,
    *,
    now_utc: datetime,
    sentiments: tuple[MarketSentiment, ...] = (),
    followed_epics: frozenset[str] = frozenset(),
) -> tuple[ScannerReadiness, ...]:
    if scanner.generation_id != header.generation_id:
        return ()
    current_catalogue = catalogue.generation_id == header.generation_id
    products = {row.epic: row for row in catalogue.rows} if current_catalogue else {}
    intraday = {
        item.market.value: item for item in sentiments if item.horizon is SentimentHorizon.INTRADAY
    }
    observations = project_scanner_observations(
        scanner, now_utc=now_utc, rest_status=header.ig_rest_status,
        stream_status=header.ig_stream_status, sentiments=sentiments,
        retain_current_during_evaluation=True,
    )
    markets = list(zip(scanner.rows, observations, strict=True))
    if followed_epics and scanner.execution_rows:
        exact = project_scanner_observations(
            scanner, now_utc=now_utc, rest_status=header.ig_rest_status,
            stream_status=header.ig_stream_status, sentiments=sentiments,
            retain_current_during_evaluation=True, exact_contracts=True,
        )
        # For a favourite use the same observation as the order workflow, including
        # when this EPIC is also a reference for an advisory market plan.
        by_epic = {
            row.reference_epic: (row, observation)
            for row, observation in zip(scanner.execution_rows, exact, strict=True)
            if row.reference_epic in followed_epics
        }
        markets = [
            by_epic.pop(row.reference_epic, (row, observation)) for row, observation in markets
        ]
        markets.extend(by_epic.values())
    result = []
    for market, observation in markets:
        state = observation.state.value
        product = products.get(market.reference_epic)
        reason = None
        status_at = None
        blockers = ()
        price_state = None
        side = None
        execution_cost = None
        calendar = None
        provenance = market.quote_provenance
        chart_only = provenance.scope == f"ig-chart:{market.reference_epic}"
        reference = market.reference_chart_provenance or (provenance if chart_only else None)
        if observation.state not in (
            ScannerObservationState.DISCONNECTED, ScannerObservationState.PAUSED,
        ):
            reported = product.status_provenance if product is not None else None
            closure = _closure_status(reported, now_utc)
            if closure is not None:
                status_at = closure.received_at_utc
                if now_utc - status_at <= timedelta(seconds=QUOTE_FRESHNESS_SECONDS):
                    state = "market_closed"
            if state not in ("market_closed", "feed_unavailable"):
                quote_issue = (
                    _reference_reception_issue(reference, now_utc)
                    if chart_only and reference is not None else _quote_issue(market, now_utc)
                )
                if quote_issue and observation.signal is None:
                    state = quote_issue
                elif observation.state is not ScannerObservationState.WARMING_UP:
                    price_state = quote_issue
                    codes = frozenset(observation.reason_codes)
                    if observation.context is not None:
                        reason = observation.context.news_reason
                    elif "DATA_DISCONTINUOUS" in codes:
                        state = "data_discontinuous"
                    if observation.signal is not None and observation.signal.side in (
                        SignalSide.BUY, SignalSide.SELL,
                    ):
                        side = SignalSide(observation.signal.side)
                        blockers = tuple(
                            label for label, evidence in _ANALYSIS_BLOCKERS
                            if not codes.isdisjoint(evidence)
                        )
                        missing_inputs = tuple(
                            key.lower() for key in _COST_BLOCKERS if key in codes
                        )
                        if missing_inputs:
                            blockers = missing_inputs + tuple(
                                name for name in blockers if name != "execution_cost_input_missing"
                            )
                        execution_cost = _execution_cost_percent(observation.reason_codes)
                        assessment = intraday.get(market.underlying_id)
                        if assessment is not None:
                            calendar, _ = current_scanner_assessment(
                                assessment, assessment.market, now_utc,
                            )
                        if state == ScannerObservationState.WAIT:
                            state = ScannerObservationState.RESTRICTED.value
                    elif (
                        current_catalogue and product is None and market.evaluated_at_utc is None
                        and observation.observed_candles >= observation.required_candles
                    ):
                        state = "reference_missing"
        result.append(ScannerReadiness(
            market.name, state, reason, observation.observed_candles, observation.required_candles,
            reference_epic=market.reference_epic,
            quote_at_utc=None if chart_only else provenance.observed_at_utc,
            status_at_utc=status_at,
            blockers=blockers,
            cfd_field=(
                product.cfd_field if product and product.cfd_issue
                and product.cfd_issue.lower() in blockers else None
            ),
            price_state=price_state,
            reference_received_at_utc=reference.received_at_utc if reference else None,
            side=side,
            ranking_score=market.ranking_score if side is not None else None,
            execution_cost_percent=execution_cost,
            calendar_event=(
                calendar.next_event if calendar is not None and (
                    calendar.timing in {"date_only", "hold", "upcoming"}
                    or "missing_market_risk" in blockers
                ) else None
            ),
            calendar_hold_until_utc=calendar.hold_until_utc if calendar is not None else None,
        ))
    return tuple(result)


def _execution_cost_percent(codes: tuple[str, ...]) -> Decimal | None:
    for code in codes:
        key, _, value = code.partition(":")
        if key == "EXECUTION_COST_PERCENT":
            try:
                parsed = Decimal(value)
            except InvalidOperation:
                return None
            return parsed if parsed.is_finite() and parsed >= 0 else None
    return None


def _closure_status(
    status: MarketStatusEvidence | None, now: datetime,
) -> MarketStatusEvidence | None:
    if (
        status is not None and status.status.strip().upper() == "CLOSED"
        and status.received_at_utc.tzinfo is not None and status.received_at_utc <= now
    ):
        return status
    return None


def _quote_issue(market: ScannerMarketRowVM, now: datetime) -> str | None:
    provenance = market.quote_provenance
    if "BROKER_DELAYED" in provenance.reason_codes:
        return "quote_delayed"
    if market.bid is None or market.offer is None:
        return "await_quote"
    if provenance.availability is Availability.DATA_GAP:
        return "data_discontinuous"
    observed_at = provenance.observed_at_utc
    if observed_at is None or observed_at > now:
        return "quote_unverified"
    if (
        provenance.availability is Availability.STALE
        or now - observed_at > timedelta(seconds=QUOTE_FRESHNESS_SECONDS)
    ):
        return "quote_stale"
    return None


def _reference_reception_issue(provenance: DataProvenance, now: datetime) -> str | None:
    if "BROKER_DELAYED" in provenance.reason_codes:
        return "reference_reception_delayed"
    received_at = provenance.received_at_utc
    observed_at = provenance.observed_at_utc
    if received_at is None or observed_at is None or not observed_at <= received_at <= now:
        return "reference_reception_unverified"
    if (
        provenance.availability is not Availability.READY
        or now - received_at > _REFERENCE_RECEPTION_MAX_AGE
        or now - observed_at > _REFERENCE_RECEPTION_MAX_AGE
    ):
        return "reference_reception_stale"
    return None
