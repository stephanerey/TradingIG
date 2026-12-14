"""Explain Scanner data readiness using evidence from the current IG generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import (
    CatalogueVM,
    MarketStatusEvidence,
)
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM, ScannerVM
from trading_ig_assistant.app.projections.scanner_observation import (
    ScannerObservationState,
    project_scanner_observations,
)
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.market_data import QUOTE_FRESHNESS_SECONDS
from trading_ig_assistant.domain.market_sentiment import MarketSentiment

_ANALYSIS_BLOCKERS = (
    ("execution_cost_input_missing", {"EXECUTION_COST_INPUT_MISSING", "MISSING_EXECUTION_COST"}),
    ("missing_context", {"MISSING_CONTEXT"}),
    ("missing_market_risk", {"MARKET_RISK_UNKNOWN", "MISSING_MARKET_RISK"}),
)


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


def project_scanner_readiness(
    scanner: ScannerVM,
    catalogue: CatalogueVM,
    header: AccountHeaderVM,
    *,
    now_utc: datetime,
    sentiments: tuple[MarketSentiment, ...] = (),
) -> tuple[ScannerReadiness, ...]:
    if scanner.generation_id != header.generation_id:
        return ()
    current_catalogue = catalogue.generation_id == header.generation_id
    products = {row.epic: row for row in catalogue.rows} if current_catalogue else {}
    observations = project_scanner_observations(
        scanner, now_utc=now_utc, rest_status=header.ig_rest_status,
        stream_status=header.ig_stream_status, sentiments=sentiments,
    )
    result = []
    for market, observation in zip(scanner.rows, observations, strict=True):
        state = observation.state.value
        reason = None
        status_at = None
        blockers = ()
        if observation.state not in (
            ScannerObservationState.DISCONNECTED, ScannerObservationState.PAUSED,
        ):
            product = products.get(market.reference_epic)
            reported = product.status_provenance if product is not None else None
            closure = _closure_status(reported, now_utc)
            if closure is not None:
                status_at = closure.received_at_utc
                if now_utc - status_at <= timedelta(seconds=QUOTE_FRESHNESS_SECONDS):
                    state = "market_closed"
            if state not in ("market_closed", "feed_unavailable"):
                quote_issue = _quote_issue(market, now_utc)
                if quote_issue:
                    state = quote_issue
                elif observation.state is not ScannerObservationState.WARMING_UP:
                    codes = frozenset(observation.reason_codes)
                    if observation.context is not None:
                        reason = observation.context.news_reason
                    elif "DATA_DISCONTINUOUS" in codes:
                        state = "data_discontinuous"
                    if observation.signal is not None and observation.signal.side in (
                        SignalSide.BUY, SignalSide.SELL,
                    ):
                        blockers = tuple(
                            label for label, evidence in _ANALYSIS_BLOCKERS
                            if not codes.isdisjoint(evidence)
                        )
                        if blockers and state == ScannerObservationState.WAIT:
                            state = ScannerObservationState.RESTRICTED.value
                    elif (
                        current_catalogue and product is None and market.evaluated_at_utc is None
                        and observation.observed_candles >= observation.required_candles
                    ):
                        state = "reference_missing"
        result.append(ScannerReadiness(
            market.name, state, reason, observation.observed_candles, observation.required_candles,
            quote_at_utc=market.quote_provenance.observed_at_utc, status_at_utc=status_at,
            blockers=blockers,
        ))
    return tuple(result)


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
    if observed_at is None:
        return "quote_unverified"
    if (
        provenance.availability is Availability.STALE
        or now - observed_at > timedelta(seconds=QUOTE_FRESHNESS_SECONDS)
    ):
        return "quote_stale"
    if observed_at > now:
        return "quote_unverified"
    return None
