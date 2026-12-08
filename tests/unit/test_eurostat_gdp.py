from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from json import dumps

import pytest

from trading_ig_assistant.adapters.eurostat_gdp import (
    EUROSTAT_FR_GDP_REFERENCE,
    EUROSTAT_FR_GDP_URL,
    eurostat_fr_gdp_source,
)
from trading_ig_assistant.adapters.official_rss_news import FetchedDocument, RssFetcher
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_watch import QuarterlyGdpRelease
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

_NOW = datetime(2026, 12, 8, 17, tzinfo=UTC)
_DIMENSIONS = {
    "freq": {"Q": 0},
    "unit": {"CLV_PCH_PRE": 0},
    "s_adj": {"SCA": 0},
    "na_item": {"B1GQ": 0},
    "geo": {"FR": 0},
    "time": {"2026-Q3": 2, "2026-Q1": 0, "2026-Q2": 1},
}
_DATA = {
    "class": "dataset",
    "version": "2.0",
    "source": "ESTAT",
    "updated": "2026-12-07T23:00:00+0100",
    "id": list(_DIMENSIONS),
    "size": [1, 1, 1, 1, 1, 3],
    "dimension": {key: {"category": {"index": index}} for key, index in _DIMENSIONS.items()},
    "value": {"0": -0.2, "1": 0.0, "2": -0.2},
}


def _document(
    data: dict,
    *,
    content_type: str = "application/json",
    final_url: str = EUROSTAT_FR_GDP_URL,
) -> RssFetcher:
    def fetch(url: str, timeout: float, max_bytes: int, agent: str) -> FetchedDocument:
        assert url == EUROSTAT_FR_GDP_URL
        assert timeout == 5.0
        assert max_bytes == 32_768
        assert agent.startswith("TradingIG")
        return FetchedDocument(dumps(data).encode(), final_url, content_type)

    return fetch


def test_eurostat_gdp_keeps_actual_value_receipt_and_distinct_dataset_update() -> None:
    data = deepcopy(_DATA)
    source = eurostat_fr_gdp_source(fetcher=_document(data, content_type="application/json; utf-8"))

    (item,) = source.poll(_NOW).items

    assert source.interval_seconds == 3600
    assert not source.uses_credits
    assert item.gdp_release == QuarterlyGdpRelease(2026, 3, Decimal("-0.2"))
    assert item.markets == (CanonicalUnderlyingId.FRANCE_40,)
    assert item.category is ContextCategory.GROWTH
    assert item.source_url == EUROSTAT_FR_GDP_REFERENCE
    assert item.published_at_utc is None
    assert item.updated_at_utc == datetime(2026, 12, 7, 22, tzinfo=UTC)
    assert item.observed_at_utc == _NOW

    data["value"]["2"] = -0.1
    (revision,) = source.poll(_NOW).items
    assert revision.item_id == item.item_id
    assert revision.gdp_release == QuarterlyGdpRelease(2026, 3, Decimal("-0.1"))


def test_eurostat_gdp_ignores_open_quarter_and_missing_latest_closed_value() -> None:
    data = deepcopy(_DATA)
    data["dimension"]["time"]["category"]["index"] = {
        "2026-Q4": 1,
        "2026-Q2": 0,
        "2026-Q3": 2,
    }
    data["value"] = {"0": 0, "1": 1.1, "2": None}
    source = eurostat_fr_gdp_source(fetcher=_document(data))
    (item,) = source.poll(_NOW).items
    assert item.gdp_release == QuarterlyGdpRelease(2026, 2, Decimal(0))

    del data["value"]["0"]
    result = source.poll(_NOW)
    assert result.status == "unavailable"
    assert result.items == ()


@pytest.mark.parametrize(
    ("axis", "other"),
    [
        ("freq", "A"),
        ("unit", "CP_MEUR"),
        ("s_adj", "NSA"),
        ("na_item", "P1"),
        ("geo", "DE"),
    ],
)
def test_eurostat_gdp_rejects_mismatched_definition(axis: str, other: str) -> None:
    data = deepcopy(_DATA)
    data["dimension"][axis]["category"]["index"] = {other: 0}
    source = eurostat_fr_gdp_source(fetcher=_document(data))

    with pytest.raises(ValueError, match="quarterly real GDP for France"):
        source.poll(_NOW)


@pytest.mark.parametrize(
    "change",
    [
        {"updated": "2026-12-08T23:00:00+0100"},
        {"updated": "2026-12-07T23:00:00"},
        {"value": {"2": True}},
        {"value": {"2": "-0.2"}},
        {"value": {"99": -0.2}},
        {"value": {"2": float("inf")}},
        {"source": "other"},
        {"size": [1, 1, 1, 1, 1, 2]},
    ],
)
def test_eurostat_gdp_rejects_invalid_provider_metadata(change: dict) -> None:
    data = deepcopy(_DATA)
    data.update(change)
    source = eurostat_fr_gdp_source(fetcher=_document(data))

    with pytest.raises(ValueError):
        source.poll(_NOW)


@pytest.mark.parametrize(
    "transport",
    [
        {"content_type": "text/html"},
        {"final_url": "https://example.test/tampered.json"},
    ],
)
def test_eurostat_gdp_rejects_unexpected_transport(transport: dict) -> None:
    source = eurostat_fr_gdp_source(fetcher=_document(_DATA, **transport))

    with pytest.raises(ValueError, match="Unexpected Eurostat response"):
        source.poll(_NOW)
