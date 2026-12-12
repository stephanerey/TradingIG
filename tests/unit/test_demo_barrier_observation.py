from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.barrier_demo import build_demo_barrier_observation
from trading_ig_assistant.app.projections.catalogue import (
    build_catalogue_projection,
    mark_stream_rows_stale,
    merge_catalogue_product_details,
    merge_live_quote,
)
from trading_ig_assistant.domain.instruments import MarketDetails, MarketSummary
from trading_ig_assistant.domain.market_data import Quote, opaque_ig_account_ref
from trading_ig_assistant.domain.products import ProductDirection
from trading_ig_assistant.services.product_discovery_service import ProductDiscoveryService
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
from trading_ig_assistant.ui.shell.page_router import PageRouter

EPIC = "TEST.BARRIER.CAC.PUT"
ACCOUNT = opaque_ig_account_ref("fixture-demo")
NOW = datetime(2026, 12, 10, 10, tzinfo=UTC)


def _raw() -> dict:
    return {
        "instrument": {
            "epic": EPIC,
            "name": "France 40 Barrières Vente",
            "type": "KNOCKOUTS_INDICES",
            "optionType": "PUT",
            "expiry": "JUN-27",
            "knockoutLevel": "26450",
            "onePipMeans": "1 Index Point",
            "valueOfOnePip": "1",
            "unit": "CONTRACTS",
            "currencies": [{"code": "EUR"}],
        },
        "snapshot": {
            "marketStatus": "TRADEABLE",
            "offer": "173.9",
            "delayTime": 0,
            "scalingFactor": 1,
            "updateTimeUTC": "2026-12-10T09:59:53",
        },
    }


def _observation(raw: dict):
    return build_demo_barrier_observation(
        MarketDetails(EPIC, "France 40 Barrières Vente", raw),
        expected_epic=EPIC, direction=ProductDirection.SELL, received_at=NOW,
        account_ref=ACCOUNT,
    )


def test_fixed_barrier_premium_and_target_use_attested_quote_and_units() -> None:
    barrier = _observation(_raw())
    assert barrier is not None
    assert barrier.exposure == "PUT" and not barrier.exposure_from_label
    assert barrier.knockout == Decimal("26450")
    assert barrier.expiry == "JUN-27"
    assert barrier.quoted_at_utc == NOW - timedelta(seconds=7)
    assert barrier.estimate(quantity=Decimal("0.3"), target=Decimal(210), now=NOW) == (
        Decimal("52.17"), Decimal("10.83"),
    )
    assert barrier.estimate(quantity=Decimal("0.3"), target=None, now=NOW) == (
        Decimal("52.17"), None,
    )
    assert barrier.estimate(
        quantity=Decimal("0.3"), target=None, now=NOW + timedelta(seconds=24),
    ) is None


def test_barrier_does_not_infer_ko_or_premium_from_family_or_another_epic() -> None:
    raw = _raw()
    raw["instrument"]["epic"] = "OTHER"
    assert _observation(raw) is None

    raw = _raw()
    raw["instrument"]["type"] = "INDICES"
    assert _observation(raw) is None

    raw = _raw()
    raw["instrument"]["barrier"] = raw["instrument"].pop("knockoutLevel")
    proof = _observation(raw)
    assert proof is not None and proof.knockout is None and proof.offer is None

    raw = _raw()
    raw["instrument"]["knockOutLevel"] = "26400"
    proof = _observation(raw)
    assert proof is not None and proof.knockout is None and proof.offer is None


def test_barrier_displays_facts_without_chiffrage_for_delayed_or_unattested_quotes() -> None:
    raw = _raw()
    raw["snapshot"].update({"delayTime": 15, "updateTimeUTC": "09:59:53", "scalingFactor": 10})
    proof = _observation(raw)
    assert proof is not None and proof.knockout == Decimal("26450")
    assert proof.offer == Decimal("173.9")
    assert proof.quoted_at_utc is None and proof.value_per_point is None
    assert proof.estimate(quantity=Decimal("0.3"), target=None, now=NOW) is None


def test_ready_quote_is_refreshed_from_the_exact_price_stream_and_expires_on_gap() -> None:
    raw = _raw()
    raw["snapshot"]["updateTimeUTC"] = "09:59:53"
    proof = _observation(raw)
    assert proof is not None and not proof.has_fresh_quote(NOW)
    classified = ProductDiscoveryService(None).classify_product(
        MarketSummary(EPIC, "France 40 Barrières Vente", "KNOCKOUTS_INDICES"),
        None,
    )
    initial = build_catalogue_projection(
        generation_id=0, query="France 40", products=(classified,), generated_at_utc=NOW,
    )
    details = merge_catalogue_product_details(initial, product=classified, demo_barrier=proof)
    assert details is not None
    update = Quote(
        EPIC, bid=179.0, offer=180.0, market_state="TRADEABLE",
        timestamp_ms=int(NOW.timestamp()) * 1000, raw={"DELAY": "0"},
    )
    streamed = merge_live_quote(details, quote=update, received_at_utc=NOW)
    assert streamed is not None
    barrier = streamed.rows[0].demo_barrier
    assert barrier is not None and barrier.quote_source == "stream" and barrier.has_fresh_quote(NOW)
    assert barrier.estimate(quantity=Decimal("0.5"), target=None, now=NOW) == (Decimal("90"), None)
    stale = mark_stream_rows_stale(
        streamed, epics=frozenset({EPIC}), received_at_utc=NOW, reason_code="DISCONNECTED",
    )
    assert stale is not None
    barrier = stale.rows[0].demo_barrier
    assert barrier is not None and not barrier.has_fresh_quote(NOW)


def test_demo_barrier_panel_is_bound_to_the_selected_demo_account_and_contract() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    lang = LanguageManager("fr_FR")
    page = WatchlistPage(lang, now_provider=lambda: NOW)
    page.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    try:
        page.set_market_context("DEMO", "fixture-demo")
        page.show()
        classified = ProductDiscoveryService(None).classify_product(
            MarketSummary(EPIC, "France 40 Barrières Vente", "KNOCKOUTS_INDICES"),
            None,
        )
        snapshot = build_catalogue_projection(
            generation_id=0, query="France 40", products=(classified,), generated_at_utc=NOW,
        )
        page.set_tracked_products(snapshot.rows)
        page.tabs.setCurrentWidget(page.trade_plan_panel)
        app.processEvents()
        assert page.demo_barrier.isVisible()
        assert "non attestés" in page.demo_barrier.status.text()

        updated = merge_catalogue_product_details(
            snapshot, product=classified, demo_barrier=_observation(_raw()),
        )
        assert updated is not None
        page.set_catalogue_snapshot(updated)
        page.demo_barrier.quantity.setValue(0.3)
        page.demo_barrier.target.setValue(210)
        assert "Baisse (Put)" in page.demo_barrier.contract.text()
        assert "52,17 EUR" in page.demo_barrier.status.text()
        assert "-52,17 EUR" in page.demo_barrier.status.text()
        assert "+10,83 EUR" in page.demo_barrier.status.text()

        page.set_market_context("DEMO", "another-demo")
        assert "non attestés" in page.demo_barrier.status.text()
        assert not page.demo_barrier.quantity.isEnabled()
        page.set_market_context("LIVE", "fixture-demo")
        assert page.demo_barrier.isVisible()
        assert "IG LIVE" in page.demo_barrier.title()
        assert "non attestés" in page.demo_barrier.status.text()
        assert not page.demo_barrier.quantity.isEnabled()
        observation = _observation(_raw())
        assert observation is not None
        live = merge_catalogue_product_details(
            snapshot, product=classified,
            demo_barrier=replace(observation, environment=IGEnvironment.LIVE),
        )
        assert live is not None
        page.set_catalogue_snapshot(live)
        assert page.demo_barrier.quantity.isEnabled()
        assert page.demo_barrier.quantity.value() == 1
    finally:
        page.close()
        lang.close()
        app.processEvents()


def test_following_demo_barrier_opens_observation_and_requests_existing_details_path() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    stack = QtWidgets.QStackedWidget()
    lang = LanguageManager("fr_FR")
    router = PageRouter(stack, lang)
    try:
        router.set_market_context("DEMO", "fixture-demo")
        product = ProductDiscoveryService(None).classify_product(
            MarketSummary(EPIC, "France 40 Barrières Vente", "KNOCKOUTS_INDICES"),
            None,
        )
        snapshot = build_catalogue_projection(
            generation_id=0, query="France 40", products=(product,), generated_at_utc=NOW,
        )
        router.set_catalogue_snapshot(snapshot)
        requests = []
        router.catalogue_product_details_requested.connect(requests.append)
        router._open_watchlist_product(snapshot.rows[0])
        assert requests == [snapshot.rows[0]]
        page = stack.currentWidget()
        assert isinstance(page, WatchlistPage)
        assert page.tabs.currentWidget() is page.trade_plan_panel
    finally:
        stack.close()
        lang.close()
        app.processEvents()
