"""Read the latest quarterly real GDP change for France from Eurostat."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from trading_ig_assistant.adapters.official_rss_news import RssFetcher
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_watch import (
    QuarterlyGdpRelease,
    WatchItem,
    WatchResult,
    WatchSource,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId

EUROSTAT_FR_GDP_SOURCE_ID = "eurostat-fr-gdp"
EUROSTAT_FR_GDP_REFERENCE = (
    "https://ec.europa.eu/eurostat/databrowser/view/namq_10_gdp/default/table?lang=fr"
)
EUROSTAT_FR_GDP_URL = (
    "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/namq_10_gdp"
    "?lang=en&freq=Q&unit=CLV_PCH_PRE&s_adj=SCA&na_item=B1GQ&geo=FR&lastTimePeriod=3"
)
_FIXED_DIMENSIONS = {
    "freq": "Q",
    "unit": "CLV_PCH_PRE",
    "s_adj": "SCA",
    "na_item": "B1GQ",
    "geo": "FR",
}
_QUARTER = re.compile(r"([0-9]{4})-Q([1-4])")
_LUXEMBOURG = ZoneInfo("Europe/Luxembourg")
_TIMEOUT_SECONDS = 5.0
_MAX_DOCUMENT_BYTES = 32_768
_USER_AGENT = "TradingIG-context/0.1"
_SOURCE_NAME = "Eurostat — PIB France"


def eurostat_fr_gdp_source(*, fetcher: RssFetcher) -> WatchSource:
    def poll(now: datetime) -> WatchResult:
        if now.tzinfo is None or now.utcoffset() != UTC.utcoffset(now):
            raise ValueError("Eurostat observation time must use UTC.")
        document = fetcher(EUROSTAT_FR_GDP_URL, _TIMEOUT_SECONDS, _MAX_DOCUMENT_BYTES, _USER_AGENT)
        if (
            document.final_url != EUROSTAT_FR_GDP_URL
            or document.content_type.partition(";")[0].strip().lower() != "application/json"
            or not document.body
            or len(document.body) > _MAX_DOCUMENT_BYTES
        ):
            raise ValueError("Unexpected Eurostat response.")
        data = json.loads(document.body, parse_float=Decimal)
        if (
            not isinstance(data, dict)
            or data.get("class") != "dataset"
            or data.get("version") != "2.0"
            or data.get("source") != "ESTAT"
        ):
            raise ValueError("Unexpected Eurostat dataset.")
        updated_at = _parse_update(data.get("updated"), now)
        release = _latest_completed_quarter(data, now)
        if release is None:
            return WatchResult(
                items=(), status="unavailable", detail="eurostat_gdp_observation_unavailable"
            )
        return WatchResult(
            items=(
                WatchItem(
                    item_id=f"{EUROSTAT_FR_GDP_SOURCE_ID}:{release.year}-Q{release.quarter}",
                    title=(
                        f"France · PIB réel T{release.quarter} {release.year} "
                        f"({release.change_pct:+f} % sur le trimestre)"
                    ),
                    source=_SOURCE_NAME,
                    source_url=EUROSTAT_FR_GDP_REFERENCE,
                    category=ContextCategory.GROWTH,
                    observed_at_utc=now,
                    updated_at_utc=updated_at,
                    tags=("europe", "france", "quarterly-gdp"),
                    markets=(CanonicalUnderlyingId.FRANCE_40,),
                    gdp_release=release,
                ),
            )
        )

    return WatchSource(EUROSTAT_FR_GDP_SOURCE_ID, _SOURCE_NAME, "official", 3_600, poll)


def _parse_update(raw: object, now: datetime) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("Eurostat dataset update time is missing.")
    updated = datetime.fromisoformat(raw)
    if updated.tzinfo is None or updated > now:
        raise ValueError("Eurostat dataset update time is invalid.")
    return updated.astimezone(UTC)


def _latest_completed_quarter(data: dict, now: datetime) -> QuarterlyGdpRelease | None:
    try:
        dimensions = data["dimension"]
        dimension_ids = data["id"]
        size = data["size"]
        time_index = dimensions["time"]["category"]["index"]
        values = data["value"]
        expected_ids = {*_FIXED_DIMENSIONS, "time"}
        if (
            len(dimension_ids) != len(expected_ids)
            or set(dimension_ids) != expected_ids
            or len(size) != len(dimension_ids)
            or not isinstance(time_index, dict)
        ):
            raise ValueError("Unexpected Eurostat GDP dimensions.")
        for axis, length in zip(dimension_ids, size, strict=True):
            positions = dimensions[axis]["category"]["index"]
            if axis == "time":
                if (
                    not 1 <= length <= 3
                    or any(type(index) is not int for index in positions.values())
                    or sorted(positions.values()) != list(range(length))
                ):
                    raise ValueError("Unexpected Eurostat GDP periods.")
            elif length != 1 or positions != {_FIXED_DIMENSIONS[axis]: 0}:
                raise ValueError("Eurostat GDP data are not quarterly real GDP for France.")
    except (KeyError, TypeError) as error:
        raise ValueError("Malformed Eurostat GDP dimensions.") from error

    if not isinstance(values, dict) or set(values) - {str(index) for index in time_index.values()}:
        raise ValueError("Unexpected Eurostat GDP observation indices.")

    local = now.astimezone(_LUXEMBOURG)
    current = (local.year, (local.month - 1) // 3 + 1)
    releases: list[QuarterlyGdpRelease] = []
    for period, index in time_index.items():
        match = _QUARTER.fullmatch(period)
        if match is None:
            raise ValueError("Invalid Eurostat reporting period.")
        year, quarter = map(int, match.groups())
        raw = values.get(str(index))
        if (year, quarter) >= current or raw is None:
            continue
        if type(raw) not in (int, Decimal) or not Decimal(raw).is_finite():
            raise ValueError("Invalid Eurostat GDP observation value.")
        releases.append(QuarterlyGdpRelease(year=year, quarter=quarter, change_pct=Decimal(raw)))
    return max(releases, key=lambda release: (release.year, release.quarter), default=None)
