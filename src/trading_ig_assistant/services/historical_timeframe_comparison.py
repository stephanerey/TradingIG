"""Pure technical time-frame sensitivity. No broker, portfolio or order path."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from zoneinfo import ZoneInfo

from trading_ig_assistant.domain.analysis import (
    AnalysisCandle,
    DataState,
    IndicatorInput,
    SignalSide,
    StrategySignal,
)
from trading_ig_assistant.services.indicator_service import atr
from trading_ig_assistant.services.scanner_preview_service import (
    default_scanner_strategy_profile,
    evaluate_technical_strategies,
    required_closed_candles,
)

PARIS = ZoneInfo("Europe/Paris")
MINUTE = timedelta(minutes=1)
RESOLUTIONS = (1, 5, 15)
MAX_BARS = 15
RISK_UNIT = Decimal("1")
# Declared stress assumptions per side, as fractions of the observed opening spread.
FEE = Decimal("0.05")
SLIPPAGE = Decimal("0.10")


@dataclass(frozen=True)
class Minute:
    epic: str
    bid: AnalysisCandle
    ask: AnalysisCandle
    available: datetime

    def __post_init__(self):
        t = self.bid.timestamp_utc
        if (
            not self.epic.strip() or t != self.ask.timestamp_utc or t.microsecond or t.second
            or t.utcoffset() != UTC.utcoffset(t) or self.available.utcoffset() != UTC.utcoffset(t)
            or not t + MINUTE <= self.available < t + 2 * MINUTE
        ):
            raise ValueError("Incompatible or late minute")
        for b in (self.bid, self.ask):
            if not b.closed or not (0 < b.low <= b.open <= b.high and b.low <= b.close <= b.high):
                raise ValueError("Invalid closed candle")
        for field in ("open", "high", "low", "close"):
            bid, ask = getattr(self.bid, field), getattr(self.ask, field)
            if not bid.is_finite() or not ask.is_finite() or bid > ask:
                raise ValueError("Invalid bid/ask pair")


@dataclass(frozen=True)
class Observation:
    end: datetime
    available: datetime
    bid_close: Decimal
    atr14: Decimal
    signals: tuple[StrategySignal, ...]


def observations(
    data: dict[datetime, Minute], minutes: int,
) -> dict[datetime, Observation]:
    """Use only the complete, continuous BID prefix available at each decision."""
    if minutes not in RESOLUTIONS:
        raise ValueError("Unknown resolution")
    profile = default_scanner_strategy_profile()
    minimum = required_closed_candles(profile)
    if not data:
        return {}
    epic = next(iter(data.values())).epic
    if any(t != row.bid.timestamp_utc or row.epic != epic for t, row in data.items()):
        raise ValueError("Mixed series")
    ready = {}
    prefix = []
    step = MINUTE * minutes
    for start in sorted(data):
        if start.minute % minutes:
            continue
        chunk = [data[t] for i in range(minutes) if (t := start + i * MINUTE) in data]
        if len(chunk) != minutes:
            continue
        if prefix and prefix[-1].timestamp_utc + step != start:
            prefix.clear()
        bar = AnalysisCandle(
            start, chunk[0].bid.open, max(m.bid.high for m in chunk),
            min(m.bid.low for m in chunk), chunk[-1].bid.close,
        )
        prefix.append(bar)
        if len(prefix) < minimum:
            continue
        values = IndicatorInput(epic, f"M{minutes}", "paired-replay", "bid", tuple(prefix))
        signals = evaluate_technical_strategies(values, profile)
        end = start + step
        if any(s.generated_at_utc != end for s in signals):
            raise ValueError("Wrong timeframe")
        directional = tuple(s for s in signals if s.data_state is DataState.READY
                            and s.side is not SignalSide.FLAT)
        vol = (Decimal(dict(directional[0].features)["atr"]) if directional
               else atr(values, 14).value)
        if vol is None:
            raise ValueError("Missing ATR despite full history")
        ready[end] = Observation(end, max(m.available for m in chunk), bar.close, vol, directional)
    return ready


@dataclass(frozen=True)
class Outcome:
    reason: str
    end: datetime
    entry_at: datetime | None = None
    net: Decimal | None = None
    size: Decimal | None = None


def exit_trade(
    data: dict[datetime, Minute], signal: StrategySignal, entry_at: datetime,
) -> Outcome:
    """Prices already contain spread. Additional stress costs are applied once."""
    first = data[entry_at]
    if first.epic != signal.instrument_id or signal.side is SignalSide.FLAT:
        raise ValueError("Invalid signal scope")
    buy = signal.side is SignalSide.BUY
    sign = 1 if buy else -1
    spread = first.ask.open - first.bid.open
    if spread <= 0:
        return Outcome("no_positive_spread", entry_at)
    entry = first.ask.open if buy else first.bid.open
    # BID chart levels must be translated into ASK exits for a short position.
    adjust = 0 if buy else spread
    stop = signal.invalidation + adjust
    target = signal.target + adjust
    costs = 2 * (FEE + SLIPPAGE) * spread
    reward = sign * (target - entry) - costs
    distance = sign * (entry - stop)
    if reward <= 0 or distance <= 0:
        return Outcome("non_positive_net_or_risk", entry_at)
    size = RISK_UNIT / (distance + costs)
    for offset in range(MAX_BARS):
        t = entry_at + offset * MINUTE
        row = data.get(t)
        if row is None:
            return Outcome("censored", t, entry_at, size=size)
        if row.epic != signal.instrument_id:
            raise ValueError("Mixed instruments")
        bar = row.bid if buy else row.ask
        stop_hit = bar.low <= stop if buy else bar.high >= stop
        limit_hit = bar.high >= target if buy else bar.low <= target
        if sign * (bar.open - stop) <= 0:
            reason, price = "stop_open", bar.open
        elif sign * (bar.open - target) >= 0:
            reason, price = "limit_open", target
        elif stop_hit:
            reason, price = "ambiguous_stop" if limit_hit else "stop", stop
        elif limit_hit:
            reason, price = "limit", target
        elif offset + 1 == MAX_BARS or _day(t + MINUTE) != _day(t):
            reason, price = "duration", bar.close
        else:
            continue
        return Outcome(reason, row.available, entry_at, (sign * (price - entry) - costs) * size,
                       size)
    raise RuntimeError("The fixed horizon must close or censor the trade")


def _day(t: datetime) -> str:
    return t.astimezone(PARIS).date().isoformat()


def outcome(data: dict[datetime, Minute], observed: Observation) -> Outcome:
    """One hypothesis until original expiry, regardless of overlapping signals."""
    signals = observed.signals
    if not signals:
        raise ValueError("Missing directional observation")
    signal = signals[0]
    if len({(s.side, s.entry_zone, s.target, s.invalidation) for s in signals}) != 1:
        return Outcome("conflict", observed.available)
    buy = signal.side is SignalSide.BUY
    sign = 1 if buy else -1
    low, high = signal.entry_zone
    expires = signal.valid_until_utc
    previous = observed.bid_close
    t = observed.end
    while t < expires:
        if _day(t) != _day(observed.end):
            return Outcome("next_day", t)
        m = data.get(t)
        if m is None:
            return Outcome("missing_before_entry", t)
        if m.epic != signal.instrument_id:
            raise ValueError("Mixed instruments")
        if m.available >= expires:
            break
        if m.available <= observed.available:
            raise ValueError("Confirmation cannot precede observation")
        bar = m.bid
        crossed = (bar.low <= signal.invalidation or bar.high >= signal.target if buy
                   else bar.high >= signal.invalidation or bar.low <= signal.target)
        if crossed:
            return Outcome("level_touched_before_entry", m.available)
        if low <= bar.close <= high and sign * (bar.close - previous) > 0:
            # At the opening tick no high/low from a still-unpublished M1 may be used.
            entry = m.available.replace(second=0, microsecond=0) + MINUTE
            if entry >= expires:
                return Outcome("late_confirmation", expires)
            if _day(entry) != _day(observed.end):
                return Outcome("next_day", entry)
            if t + MINUTE not in data or entry not in data:
                return Outcome("missing_before_entry", entry)
            if not low <= data[entry].bid.open <= high:
                return Outcome("outside_at_open", entry)
            return exit_trade(data, signal, entry)
        t += MINUTE
        previous = bar.close
    return Outcome("no_confirmation", expires)


def _mean(values: list[Decimal]):
    return sum(values) / len(values) if values else None


def stats(data: dict[datetime, Minute], eligible: Iterable[Observation]) -> dict:
    bars = sorted(eligible, key=lambda x: x.end)
    days = {_day(b.end) for b in bars}
    rejected, exits = Counter(), Counter()
    seen, suppressed, censored = 0, 0, 0
    partial = set()
    daily = defaultdict(Decimal)
    pnls = []
    pnl = peak = drawdown = Decimal(0)
    until = None
    for b in bars:
        if not b.signals:
            continue
        if until is not None and b.available < until:
            suppressed += 1
            continue
        seen += 1
        trade = outcome(data, b)
        until = max(b.signals[0].valid_until_utc, trade.end)
        if trade.entry_at is None:
            rejected[trade.reason] += 1
        elif trade.net is None:
            censored += 1
            partial.add(_day(trade.entry_at))
        else:
            exits[trade.reason] += 1
            daily[_day(trade.entry_at)] += trade.net
            pnls.append(trade.net)
            pnl += trade.net
            peak = max(peak, pnl)
            drawdown = max(drawdown, peak - pnl)
    full_days = days - partial
    return {
        "ready": len(bars),
        "directions": sum(len(b.signals) for b in bars),
        "median_atr14": median(b.atr14 for b in bars) if bars else None,
        "episodes": seen, "overlapping_closes": suppressed,
        "not_entered": rejected.total(), "non_entries": rejected,
        "entered": len(pnls) + censored, "censored": censored,
        "closed": len(pnls), "exits": exits, "ambiguous": exits["ambiguous_stop"],
        "days_with_ready_bar": len(days), "days_with_censoring": len(partial),
        "realized_net_units": pnl if pnls else None,
        "mean_per_closed": _mean(pnls), "max_drawdown_units": drawdown if pnls else None,
        "mean_per_complete_day": _mean([daily[d] for d in sorted(full_days)]) if pnls else None,
        "daily_closed_pnl": {day: daily[day] for day in sorted(full_days)},
    }


def compare(data: dict[datetime, Minute]) -> dict:
    runs = {k: observations(data, k) for k in RESOLUTIONS}
    common = set.intersection(*(set(run) for run in runs.values()))
    return {
        f"M{k}": {"available": stats(data, run.values()),
                  "matched": stats(data, (run[t] for t in common))}
        for k, run in runs.items()
    }
