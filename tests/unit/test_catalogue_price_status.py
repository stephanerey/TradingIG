"""IG PRICE status propagation through the catalogue to market plans, without a broker."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from test_demo_barrier_observation import EPIC as BARRIER
from test_demo_barrier_observation import _observation, _raw

from trading_ig_assistant.adapters.ig_streaming import _quote_from_update
from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.catalogue import (
    build_catalogue_projection,
    merge_live_quote,
)
from trading_ig_assistant.app.projections.market_plan_inputs import terms_by_market
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.products import ProductType, TradableProduct

NOW = datetime(2026, 12, 17, 7, 0, tzinfo=UTC)
FRANCE = CanonicalUnderlyingId.FRANCE_40
EPIC = dict(INITIAL_IG_REFERENCE_EPICS)[FRANCE]


def _quote(epic=EPIC, **fields):
    class Update:
        def getFields(self):
            return {
                "BIDPRICE1": "8123.2", "ASKPRICE1": "8124.2",
                "TIMESTAMP": str(int(NOW.timestamp() * 1000)), "DELAY": "0", **fields,
            }

        def getItemName(self):
            return f"PRICE:fixture:{epic}"

        def getValue(self, key):
            return self.getFields()[key]

    return _quote_from_update(Update())


def _catalogue(status=None, epic=EPIC):
    product = TradableProduct(epic, "Fixture", ProductType.CASH_OR_DFB, status=status)
    return build_catalogue_projection(
        generation_id=0, query=None, products=(product,),
        generated_at_utc=NOW - timedelta(minutes=1),
    )


@pytest.mark.parametrize(("flag", "expected"), [
    ("DEAL     ", "TRADEABLE"), ("CLOSED   ", "CLOSED"), ("SUSPEND  ", "SUSPENDED"),
    ("EDITS_ONLY", "EDITS_ONLY"),
])
def test_price_status_and_evidence_agree_for_plan_terms(flag, expected):
    update = _quote(DLG_FLAG=flag)
    assert update.market_state is None and update.raw["DLG_FLAG"] == flag
    previous = "CLOSED" if expected == "TRADEABLE" else "TRADEABLE"
    result = merge_live_quote(_catalogue(previous), quote=update, received_at_utc=NOW)
    row, = result.rows
    assert row.status == row.status_provenance.status == expected
    assert row.status_provenance.source == "ig-lightstreamer"
    assert row.status_provenance.received_at_utc == NOW
    terms, = terms_by_market(AppConfig(), result.rows, {}, "EUR")[FRANCE]
    assert terms.tradeable is (expected == "TRADEABLE")


@pytest.mark.parametrize("fields", [
    {}, {"DLG_FLAG": "    "}, {"DLG_FLAG": None}, {"DLG_FLAG": "DEAL ", "DELAY": "1"},
])
def test_missing_or_delayed_status_never_attests_open_market(fields):
    result = merge_live_quote(_catalogue(), quote=_quote(**fields), received_at_utc=NOW)
    row, = result.rows
    assert row.status is None and row.status_provenance is None
    terms, = terms_by_market(AppConfig(), result.rows, {}, "EUR")[FRANCE]
    assert terms.tradeable is None


@pytest.mark.parametrize(("state", "flag"), [("CLOSED", "DEAL "), ("TRADEABLE", "SUSPEND ")])
def test_restrictive_state_wins_in_case_of_conflict(state, flag):
    quote = _quote(MARKET_STATE=state, DLG_FLAG=flag)
    result = merge_live_quote(_catalogue("TRADEABLE"), quote=quote, received_at_utc=NOW)
    terms, = terms_by_market(AppConfig(), result.rows, {}, "EUR")[FRANCE]
    assert terms.tradeable is False


@pytest.mark.parametrize(("fields", "ready"), [
    ({"DLG_FLAG": "DEAL "}, True), ({"DLG_FLAG": "SUSPEND "}, False),
    ({"DLG_FLAG": "CLOSED "}, False), ({"DLG_FLAG": "DEAL ", "DELAY": "1"}, False),
    ({}, False),
])
def test_same_price_status_used_for_barrier_display_without_losing_freshness_guards(fields, ready):
    catalogue = _catalogue(epic=BARRIER)
    row = replace(
        catalogue.rows[0], product_type=ProductType.BARRIER.value, demo_barrier=_observation(_raw())
    )
    result = merge_live_quote(
        replace(catalogue, rows=(row,)), quote=_quote(BARRIER, **fields), received_at_utc=NOW,
    )
    barrier = result.rows[0].demo_barrier
    assert barrier.has_fresh_quote(NOW) is ready
    assert not barrier.has_fresh_quote(NOW + timedelta(minutes=1))
