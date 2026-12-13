from dataclasses import replace
from datetime import UTC, datetime, timedelta

from trading_ig_assistant.app.projections.catalogue import (
    build_catalogue_projection,
    mark_stream_rows_stale,
    merge_catalogue_product_details,
    merge_live_quote,
)
from trading_ig_assistant.app.projections.scanner_projection import (
    build_scanner_projection,
    merge_scanner_candle_progress,
)
from trading_ig_assistant.app.projections.workspace_scanner_readiness import (
    project_scanner_readiness,
)
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductType, TradableProduct

_NOW = datetime(2026, 12, 13, 0, 5, tzinfo=UTC)
_FRANCE_40 = dict(INITIAL_IG_REFERENCE_EPICS)[CanonicalUnderlyingId.FRANCE_40]


def _product(epic: str = _FRANCE_40) -> TradableProduct:
    return TradableProduct(
        epic, "France 40", ProductType.CASH_OR_DFB, status="CLOSED", bid=8000, offer=8002,
    )


def _catalogue(*products: TradableProduct, source: str = "local-discovery-cache"):
    return build_catalogue_projection(
        generation_id=0, query=None, products=products, generated_at_utc=_NOW, source=source,
    )


def _readiness(catalogue, *, at=_NOW, header=None, scanner=None):
    if scanner is None:
        scanner = build_scanner_projection(
            generation_id=catalogue.generation_id, catalogue=catalogue, generated_at_utc=_NOW,
        )
    if header is None:
        header = replace(
            TradingRuntime(now_provider=lambda: at).read_account_header(),
            ig_rest_status="connected", ig_stream_status="live",
        )
    return project_scanner_readiness(scanner, catalogue, header, now_utc=at)


def _france_40(rows):
    return next(row for row in rows if row.name == "France 40")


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
