"""Public analytical context built in the research worker, never in the paint path."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from trading_ig_assistant.domain.analysis import AnalysisCandle, IndicatorInput
from trading_ig_assistant.domain.market_data import Candle
from trading_ig_assistant.services.indicator_service import atr, ema, macd, rsi
from trading_ig_assistant.services.price_minute_archive import (
    PRICE_EPICS,
    PRICE_EVENT,
    decode_demo_price,
)

if TYPE_CHECKING:
    from trading_ig_assistant.persistence.repositories import JournalEventRepository

HISTORY_M1 = 6 * 1440
_MINUTE = timedelta(minutes=1)
_FRAMES = {"M1": 1, "M5": 5, "M15": 15, "H1": 60}
_INDICATOR_BARS = 200
_ARCHIVE_LIMIT = 64_000


def price_history(
    journal: JournalEventRepository, account: str, epic: str, as_of: datetime,
) -> tuple[Candle, ...]:
    """Read disjoint runs for descriptive windows, stopping if product terms changed."""
    if epic not in PRICE_EPICS:
        return ()
    rows = journal.recent_events_for_instrument(
        account_ref="demo-price-m1:" + account, instrument_id=epic,
        event_types=(PRICE_EVENT,), limit=HISTORY_M1,
    )
    candles = []
    terms = None
    for event in rows:
        if event.timestamp_utc > as_of:
            continue
        row = decode_demo_price(event)
        if row is None or row.account_ref != account or row.epic != epic:
            continue
        if terms and terms != (row.currency, row.expiry):
            break
        terms = row.currency, row.expiry
        candles.append(row.bid)
    return tuple(reversed(candles))


def _n(value: Decimal | None) -> str | None:
    return format(value, ".8f").rstrip("0").rstrip(".") if value is not None else None


def _pct(first: Decimal, last: Decimal) -> str | None:
    return _n((last - first) * 100 / first) if first else None


def _frame(
    epic: str, frame: str, length: int, minutes: dict[int, Candle], end: int,
) -> dict:
    bars: list[AnalysisCandle] = []
    boundary = end - end % length
    for n in range(_INDICATOR_BARS):
        start = boundary - (n + 1) * length
        if any(m not in minutes for m in range(start, start + length)):
            break
        block = [minutes[m] for m in range(start, start + length)]
        bars.append(AnalysisCandle(
            block[0].timestamp, block[0].open, max(b.high for b in block),
            min(b.low for b in block), block[-1].close,
        ))
    bars.reverse()
    if not bars:
        return {"bars": 0}
    series = IndicatorInput(epic, frame, "complete:M1", "bid", tuple(bars))
    pivot = bars[-21:-1]
    result = {
        "bars": len(bars),
        "last_open_utc": bars[-1].timestamp_utc.isoformat(),
        "close": _n(bars[-1].close),
        "change_pct": _pct(bars[0].open, bars[-1].close),
        "ema9": _n(ema(series, 9).value),
        "ema21": _n(ema(series, 21).value),
        "rsi14": _n(rsi(series, 14).value),
        "atr14": _n(atr(series, 14).value),
        "macd_12_26_9": [_n(v) for _, v in macd(
            series, fast_period=12, slow_period=26, signal_period=9,
        ).values] or None,
    }
    if len(pivot) == 20:
        low = min(pivot, key=lambda x: x.low)
        high = max(pivot, key=lambda x: x.high)
        result["support20"] = [_n(low.low), low.timestamp_utc.isoformat()]
        result["resistance20"] = [_n(high.high), high.timestamp_utc.isoformat()]
    return result


def _valid(bar: Candle, as_of: datetime) -> bool:
    return (
        bar.timestamp.utcoffset() == timedelta(0)
        and bar.timestamp.second == bar.timestamp.microsecond == 0
        and bar.timestamp + _MINUTE <= as_of
        and all(x.is_finite() for x in (bar.open, bar.high, bar.low, bar.close))
        and bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
    )


def summarize_history(
    epic: str, candles: tuple[Candle, ...], as_of: datetime, *, source: str,
) -> dict:
    """No session calendar is inferred from silence. Minutes are UTC opening times."""
    data = {int(c.timestamp.timestamp()) // 60: c for c in candles if _valid(c, as_of)}
    ordered = [data[k] for k in sorted(data)]
    end = int(as_of.timestamp()) // 60
    result = {
        "epic": epic, "basis": "BID", "source": source, "as_of_utc": as_of.isoformat(),
        "frames": {name: _frame(epic, name, size, data, end) for name, size in _FRAMES.items()},
    }
    days = defaultdict(list)
    for bar in ordered:
        days[bar.timestamp.date()].append(bar)
    prior = sorted(day for day in days if day < as_of.date())[-5:]
    windows = []
    selected = []
    for day in (*prior, as_of.date()):
        group = days[day]
        selected.extend(group)
        expected = 1440 if day < as_of.date() else end % 1440
        row = {
            "day": day.isoformat(), "minutes": len(group),
            "missing_utc_minutes": expected - len(group),
        }
        if group:
            row.update({
                "first": group[0].timestamp.strftime("%H:%M"),
                "last": group[-1].timestamp.strftime("%H:%M"),
                "ohlc": [
                    _n(group[0].open), _n(max(c.high for c in group)),
                    _n(min(c.low for c in group)), _n(group[-1].close),
                ],
                "change_pct": _pct(group[0].open, group[-1].close),
            })
        windows.append(row)
    result["utc_windows"] = windows
    if selected:
        last = selected[-1]
        low, high = min(c.low for c in selected), max(c.high for c in selected)
        result.update({
            "last_close_utc": (last.timestamp + _MINUTE).isoformat(),
            "to_high": _n(high - last.close), "above_low": _n(last.close - low),
            "range_position_pct": (
                _n((last.close - low) * 100 / (high - low)) if high > low else None
            ),
            "since_previous_observed_close_pct": (
                _pct(days[prior[-1]][-1].close, last.close)
                if prior and days[as_of.date()] else None
            ),
        })
    # Keep only a suffix, without crossing gaps. No paired tick is implied by these bars.
    tail = []
    for minute in range(end - 1, end - 9, -1):
        if minute not in data:
            break
        bar = data[minute]
        tail.append([bar.timestamp.isoformat(), _n(bar.open), _n(bar.high),
                     _n(bar.low), _n(bar.close)])
    result["m1_utc_ohlc"] = tail[::-1]
    return result


def add_reactions(packet: dict, candles: tuple[Candle, ...], sources: list[dict]) -> None:
    """Compare only complete observed M1 closes on either side of a publication."""
    end = datetime.fromisoformat(packet["as_of_utc"]).replace(second=0, microsecond=0)
    closes = {c.timestamp + _MINUTE: c.close for c in candles if _valid(c, end)}
    if end not in closes:
        return
    first = end
    while first - _MINUTE in closes:
        first -= _MINUTE
    reactions = []
    for source in sources:
        if not source.get("published_at_utc"):
            continue
        published = datetime.fromisoformat(source["published_at_utc"])
        baseline = published.replace(second=0, microsecond=0)
        if first <= baseline and published < end:
            reactions.append({
                "source_id": source["source_id"], "base_close_utc": baseline.isoformat(),
                "change_pct": _pct(closes[baseline], closes[end]),
            })
    if reactions:
        packet["observed_reactions"] = reactions


def compact_context(dossier: dict, *, max_bytes: int = _ARCHIVE_LIMIT) -> None:
    """Drop redundant details first. Always retain exact identities and local plan references."""
    markets = dossier["markets"]
    history = [h for row in markets for h in row.get("exact_history", ())]
    if not history:
        return

    def fits() -> bool:
        raw = json.dumps(dossier, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return len(raw.encode("utf-8")) <= max_bytes

    if fits():
        return
    dossier["compact_context"] = True
    for row in markets:
        for tf in row["horizons"]:
            del tf["bars_utc_ohlc"][:-2]
    if fits():
        return
    for h in history:
        del h["m1_utc_ohlc"][:-2]
        for frame in h["frames"].values():
            for key in tuple(frame):
                if frame[key] is None:
                    del frame[key]
    if fits():
        return
    for row in markets:
        for contract in row["contracts"]:
            for key in ("observed_utc", "received_utc", "bid", "ask"):
                if contract.get(key) is None:
                    contract.pop(key, None)
        # Exact-history frames already declare where their own levels came from.
        for tf in row["horizons"]:
            tf.pop("change_last_bar", None)
    if fits():
        return
    for h in history:
        for window in h["utc_windows"]:
            window.pop("change_pct", None)
        for k in ("observed_reactions", "m1_utc_ohlc"):
            del h.get(k, [])[:-1]
    if fits():
        return
    # Keep every day and market. OHLC, minutes and timestamps remain interpretable.
    for h in history:
        h["utc_windows"] = [[
            w["day"], w.get("first"), w.get("last"), w["minutes"], w["missing_utc_minutes"],
            w.get("ohlc"),
        ] for w in h["utc_windows"]]
    dossier["utc_window_columns"] = ["day", "first", "last", "minutes", "missing", "ohlc"]
