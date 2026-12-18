"""A minimal, public, offline-replayable sample of normal DEMO catalogue reads."""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any
from uuid import uuid4

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.journal import JournalEvent

CATALOGUE_EVIDENCE_EVENT = "ig.demo.cfd_catalogue.v1"
_EPIC = re.compile(r"[A-Z]{2}\.[A-Z]\.[A-Z0-9._-]{1,48}\.IP")
_NUMERIC = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_MONEY = re.compile(
    r"(?:(?:[$€£]|US\$|[A-Z]{3}) *)?[0-9]+(?:\.[0-9]+)?(?: *(?:[$€£]|US\$|[A-Z]{3}))?"
)
_PIP = re.compile(
    r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?: +(?:"
    r"(?i:index points?|points?|pips?|US dollars?|cents?|USD cents?)|"
    r"[A-Z]{3}|US\$|[$€£])(?: *(?:/|per|par) *(?:[A-Z]{3}|"
    r"(?i:barrel|bbl|baril|troy ounce|once troy|oz|ounce|share|contract|unit|point)))?)?"
)
_RULE = {"unit": re.compile(r"POINTS|PERCENTAGE|CONTRACTS|SHARES|AMOUNT"), "value": _NUMERIC}
_INSTRUMENT = {
    "epic": _EPIC,
    "type": re.compile(r"INDICES|COMMODITIES|CURRENCIES|SHARES|RATES|SECTORS|OPTIONS|BUNGEE"),
    "expiry": re.compile(r"-|DFB|(?:[0-9]{2}-)?[A-Z]{3}-[0-9]{2}"),
    "unit": _RULE["unit"],
    "lotSize": _NUMERIC,
    "contractSize": _NUMERIC,
    "onePipMeans": _PIP,
    "valueOfOnePip": _MONEY,
    "forceOpenAllowed": re.compile(r"true|false", re.I),
    "stopsLimitsAllowed": re.compile(r"true|false", re.I),
    "currencies": [
        {
            "code": re.compile("[A-Z]{3}"),
            "isDefault": re.compile(r"true|false|1|0", re.I),
            "valueOfOnePip": _MONEY,
        }
    ],
}
_SNAPSHOT = {
    "bid": _NUMERIC,
    "offer": _NUMERIC,
    "delayTime": _NUMERIC,
    "marketStatus": re.compile(r"TRADEABLE|CLOSED|OFFLINE|SUSPENDED|EDITS_ONLY|ON_AUCTION"),
    "scalingFactor": _NUMERIC,
    "decimalPlacesFactor": _NUMERIC,
    "updateTime": re.compile(r"[0-9]{2}:[0-9]{2}:[0-9]{2}"),
}
_RULES = {
    "minDealSize": _RULE,
    "maxDealSize": _RULE,
    "dealSizeIncrement": _RULE,
    "minNormalStopOrLimitDistance": _RULE,
    "maxStopOrLimitDistance": _RULE,
    "marketOrderPreference": re.compile(
        r"AVAILABLE_DEFAULT_ON|AVAILABLE_DEFAULT_OFF|NOT_AVAILABLE"
    ),
}
_PAIR_NAME = re.compile(r"[A-Z]{3} */ *[A-Z]{3}(?: \((?:Mini|Standard|Spot)\))?")


def _select(value: Any, schema: Any, path: str, excluded: list[str]) -> Any:
    # Preserve missing vs explicit null, bool vs number vs text, and empty arrays.
    # An unexpected leaf never becomes free text or a new nested payload.
    if value is None or type(value) in (bool, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, dict) and isinstance(schema, dict):
        return {
            key: _select(value[key], child, f"{path}.{key}", excluded)
            for key, child in schema.items()
            if key in value
        }
    if isinstance(value, list) and isinstance(schema, list):
        return [_select(item, schema[0], f"{path}[]", excluded) for item in value]
    if isinstance(value, str) and isinstance(schema, re.Pattern):
        if len(value) <= 80 and schema.fullmatch(value.strip()):
            return value
    if isinstance(value, str) and schema is _RULE and _NUMERIC.fullmatch(value):
        return value
    excluded.append(path)
    if isinstance(value, dict):
        return {}
    if isinstance(value, list):
        return []
    return "" if isinstance(value, str) else None


def catalogue_evidence(
    environment: IGEnvironment,
    epic: str,
    body: dict[str, Any],
    *,
    source: str,
    observed_at: datetime,
    conversion: bool = False,
) -> JournalEvent | None:
    if (
        environment is not IGEnvironment.DEMO
        or source not in ("batch_v2", "detail_v3")
        or not _EPIC.fullmatch(epic)
        or not isinstance(instrument := body.get("instrument"), dict)
        or instrument.get("epic") != epic
        or body.get("epic") not in (None, epic)
    ):
        return None
    fields = _INSTRUMENT
    if conversion:
        fields = {**fields, "name": _PAIR_NAME, "instrumentName": _PAIR_NAME}
    excluded: list[str] = []
    selected = _select(
        body,
        {
            "epic": _EPIC,
            "instrument": fields,
            "snapshot": _SNAPSHOT,
            "dealingRules": _RULES,
        },
        "market",
        excluded,
    )
    event_id = str(uuid4())
    return JournalEvent(
        event_id=event_id,
        timestamp_utc=observed_at,
        event_type=CATALOGUE_EVIDENCE_EVENT,
        correlation_id=event_id,
        instrument_id=epic,
        account_ref="public:demo:catalogue",
        payload={"source": source, "fields": selected, "excluded": sorted(set(excluded))},
    )
