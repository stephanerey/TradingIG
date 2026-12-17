"""The analytical Spot Gold market never substitutes for IG contract terms."""

import json
from dataclasses import replace
from decimal import Decimal

import pytest
from test_ig_verified_cfd import _market
from test_scanner_runtime_batch_service import NOW, _macro, _session_service

from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.catalogue import (
    build_catalogue_projection,
    merge_catalogue_product_details,
)
from trading_ig_assistant.app.projections.market_plan_inputs import terms_by_market
from trading_ig_assistant.app.qt_scanner_session_controller import _product_from_row
from trading_ig_assistant.domain.analysis import ScoreComponentName
from trading_ig_assistant.domain.instruments import MarketDetails, MarketSummary
from trading_ig_assistant.domain.macro_context import DirectionalBias, EventRisk
from trading_ig_assistant.domain.market_data import ChartPriceBasis
from trading_ig_assistant.domain.market_navigation import (
    IGProductMarketBinding,
    resolve_ig_display_reference,
)
from trading_ig_assistant.domain.market_plans import MarketQuote
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import AssetClass, ProductType
from trading_ig_assistant.domain.scanner_profiles import ScannerProfileCatalog
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.product_context_projection_service import (
    ProductContextProjectionService,
)
from trading_ig_assistant.services.product_discovery_service import (
    ProductDiscoveryService,
    read_discovery_report,
)
from trading_ig_assistant.services.scanner_component_service import ScannerWatchEvidence
from trading_ig_assistant.services.scanner_runtime_batch_service import ScannerRuntimeBatchService

GOLD = "CS.D.CFEGOLD.CEF.IP"
MARKET = CanonicalUnderlyingId.SPOT_GOLD


def _discover(epic=GOLD, kind="CURRENCIES", expiry="-"):
    summary = MarketSummary(epic, "Métal au comptant", kind, expiry, "TRADEABLE")
    return ProductDiscoveryService(None).classify_product(summary, None)


def test_exact_gold_class_survives_old_forex_cache_without_rewriting_file(tmp_path):
    product = _discover()
    assert product.asset_class is AssetClass.COMMODITIES
    assert product.instrument_type == "CURRENCIES"
    assert product.product_type is ProductType.CASH_OR_DFB
    reference = resolve_ig_display_reference(product.epic, ())
    assert reference.verified and reference.market is MARKET and reference.reference_epic == GOLD
    cached = replace(product, asset_class=AssetClass.FOREX)
    path = tmp_path / "synthetic.json"
    ambiguous = replace(cached, instrument_type="OPT_CURRENCIES")
    initial = json.dumps({"results": [{"products": [cached.to_dict(), ambiguous.to_dict()]}]})
    path.write_text(initial, encoding="utf-8")
    restored, other = read_discovery_report(path)[0].products
    assert restored == product and other == ambiguous
    assert path.read_text(encoding="utf-8") == initial


@pytest.mark.parametrize(("epic", "kind", "expiry", "asset_class"), [
    ("CS.D.CFEGOLD.CFD.IP", "CURRENCIES", "-", AssetClass.FOREX),
    ("CS.D.EURUSD.CEF.IP", "CURRENCIES", "-", AssetClass.FOREX),
    (GOLD, "SHARES", "-", AssetClass.SHARES),
    (GOLD, "OPT_CURRENCIES", "-", AssetClass.FOREX),
    (GOLD, "KNOCKOUTS_CURRENCIES", "-", AssetClass.FOREX),
    (GOLD, "CURRENCIES", "JUN-29", AssetClass.FOREX),
])
def test_no_name_prefix_or_derivative_is_reclassified(epic, kind, expiry, asset_class):
    assert _discover(epic, kind, expiry).asset_class is asset_class


def _rest_row(kind="CURRENCIES", *, complete=True):
    summary = _discover()
    stale = replace(summary, asset_class=AssetClass.FOREX)
    catalogue = build_catalogue_projection(
        generation_id=0, query=None, generated_at_utc=NOW, products=(stale,),
    )
    body = _market(
        epic=GOLD, type=kind, name=summary.name, onePipMeans="1 Point",
        contractSize="1", valueOfOnePip="EUR 1", currencies=[{"code": "EUR", "isDefault": True}],
    )
    if not complete:
        del body["instrument"]["valueOfOnePip"]
    product = ProductDiscoveryService(None).classify_product(
        MarketSummary(GOLD, summary.name, "CURRENCIES"), MarketDetails(GOLD, summary.name, body),
    )
    result = merge_catalogue_product_details(
        catalogue, product=product, exact_product_identity=True, account_currency="EUR",
        market_status="TRADEABLE", status_received_at_utc=NOW,
    )
    return result.rows[0]


@pytest.mark.parametrize(("kind", "complete", "qualified"), [
    ("CURRENCIES", True, False), ("COMMODITIES", False, False), ("COMMODITIES", True, True),
])
def test_gold_analysis_preserves_original_dealer_type_and_only_qualified_costs(
    kind, complete, qualified,
):
    row = _rest_row(kind, complete=complete)
    assert row.asset_class == "commodities"
    if complete:
        assert row.cfd_terms.instrument_type == kind
    else:
        assert row.cfd_terms is None
    quote = MarketQuote(GOLD, Decimal(3670), Decimal(3671), NOW, NOW, "fixture")
    terms, = terms_by_market(
        AppConfig(), (row,), {GOLD: quote}, "EUR",
        environment=IGEnvironment.DEMO, followed=(GOLD,), account_type="CFD",
    )[MARKET]
    assert terms.verified_cfd is qualified
    assert terms.commission_per_unit_per_side == (Decimal(0) if qualified else None)
    assert terms.commission_source == (
        "ig_fr_cash_commodity_cfd_fee_per_unit_per_side" if qualified else None
    )


def test_localized_gold_uses_gold_context_and_scanner_news_without_assuming_free_execution():
    product = _product_from_row(_rest_row())
    macro = replace(_macro(), gold_bias=DirectionalBias.BEARISH)
    context = ProductContextProjectionService().project(product, macro, evaluated_at_utc=NOW)
    assert "gold:bearish" in context.components
    registry = IGProductMarketBindingRegistry((
        IGProductMarketBinding(GOLD, MARKET, GOLD, ("test:exact-cfd",)),
    ))
    scanner = ScannerRuntimeBatchService(registry, _session_service(registry, GOLD))
    neutral = ScannerWatchEvidence(
        NOW, 0, "unknown", ("fixture:gold",), EventRisk.LOW, ("fixture:calendar",),
        neutral_coverage=True,
    )
    result = scanner.scan(
        products=(product,), environment=IGEnvironment.DEMO, account_id="DEMO-ACCOUNT",
        resolution_seconds=60, price_basis=ChartPriceBasis.MID, macro_state=_macro(),
        evaluated_at_utc=NOW, profile_catalog=ScannerProfileCatalog(),
        product_spreads={GOLD: Decimal("0.1")}, demo_neutral_watch={MARKET: neutral},
    )
    item, = result.batch.items
    assert item.preview.instrument_id == GOLD and item.preview.indicators
    components = tuple(component for signal in item.results for component in signal.components)
    assert any("NEWS_NEUTRAL" in component.reason_codes for component in components)
    costs = [c for c in components if c.name is ScoreComponentName.EXECUTION_COST]
    assert costs and all(cost.score is None for cost in costs)
