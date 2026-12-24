"""Pure intraday 1.1 signals for local simulation, using the frozen 1.0 convention.

Times label the start of M1 bars. The bar that starts at `closed` is the
one-minute wait after the signal, never part of its indicators.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from trading_ig_assistant.domain.analysis import (
    TECHNICAL_STRATEGY_IDS,
    AnalysisCandle,
    DataState,
    IndicatorInput,
    SignalSide,
)
from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, PARIS, Minute
from trading_ig_assistant.services.indicator_service import _ema_series_values, atr
from trading_ig_assistant.services.scanner_preview_service import (
    default_scanner_strategy_profile,
    evaluate_technical_strategies,
    required_closed_candles,
)

_PROFILE = default_scanner_strategy_profile()
_REQUIRED_M15 = 24


@dataclass(frozen=True)
class Setup:
    epic: str
    closed: datetime
    ready: datetime
    expires: datetime
    sign: int
    strategy: str
    low: Decimal
    high: Decimal
    atr5: Decimal
    atr15: Decimal
    signal_ready: datetime | None = None
    m15_closed: datetime | None = None
    m15_ready: datetime | None = None
    wait_ready: datetime | None = None
    invalidation: Decimal | None = None
    target: Decimal | None = None
    signal_minutes: int = 5


def _aligned(t: datetime, minutes: int) -> bool:
    return (
        t.utcoffset() == UTC.utcoffset(t)
        and not t.second
        and not t.microsecond
        and not t.minute % minutes
    )


def _prefix(bars: dict[datetime, Minute], closed: datetime) -> list[AnalysisCandle]:
    """Use only the uninterrupted BID suffix ending immediately before closed."""
    latest = bars.get(closed) or bars.get(closed - MINUTE)
    if latest is None:
        return []
    candles = []
    t = closed - MINUTE
    while (row := bars.get(t)) is not None:
        if row.epic != latest.epic or row.bid.timestamp_utc != t:
            break
        candles.append(row.bid)
        t -= MINUTE
    candles.reverse()
    return candles


def depth(bars: dict[datetime, Minute], closed: datetime) -> int:
    """Number of complete UTC-aligned M15s available at a given M1 close."""
    if not _aligned(closed, 1):
        return 0
    return max(0, len(_prefix(bars, closed)) - closed.minute % 15) // 15


def _aggregate(
    epic: str, prefix: list[AnalysisCandle], closed: datetime, step: int
) -> IndicatorInput:
    """Aggregate once per resolution, keeping Wilder's original uninterrupted history."""
    if step == 1:
        return IndicatorInput(epic, "M1", "paired-replay", "bid", tuple(prefix))
    end = len(prefix) - closed.minute % step
    candles = []
    for i in range(end % step, end, step):
        chunk = prefix[i : i + step]
        candles.append(
            AnalysisCandle(
                chunk[0].timestamp_utc,
                chunk[0].open,
                max(c.high for c in chunk),
                min(c.low for c in chunk),
                chunk[-1].close,
            )
        )
    return IndicatorInput(epic, f"M{step}", "paired-replay", "bid", tuple(candles))


def _trend(m15: IndicatorInput) -> int:
    closes = [c.close for c in m15.candles]
    fast = _ema_series_values(closes, 9)[-1]
    slow = _ema_series_values(closes, 21)
    if fast > slow[-1] > slow[-4]:
        return 1
    if fast < slow[-1] < slow[-4]:
        return -1
    return 0


def build_setup(bars: dict[datetime, Minute], closed: datetime) -> tuple[Setup | None, str]:
    """Main strategy. Call on receipt of the waiting M1, only on an M5 boundary."""
    return _build(bars, closed, 5)


def build_m1_control(bars: dict[datetime, Minute], closed: datetime) -> tuple[Setup | None, str]:
    """Separate offline comparator. Must not open or reverse a principal position."""
    return _build(bars, closed, 1)


def _build(bars: dict[datetime, Minute], closed: datetime, step: int) -> tuple[Setup | None, str]:
    if not _aligned(closed, step):
        return None, f"Attendre une clôture M{step} en UTC"
    wait = bars.get(closed)
    if wait is None or wait.bid.timestamp_utc != closed:
        return None, "Bougie M1 d’attente indisponible"
    prefix = _prefix(bars, closed)
    count = max(0, len(prefix) - closed.minute % 15) // 15
    if count < _REQUIRED_M15:
        return None, f"M15 {count}/{_REQUIRED_M15} · {_REQUIRED_M15 - count} clôtures à recevoir"
    m15 = _aggregate(wait.epic, prefix, closed, 15)
    trend = _trend(m15)
    if not trend:
        return None, "Tendance M15 sans direction confirmée"

    m5 = _aggregate(wait.epic, prefix, closed, 5)
    source = m5 if step == 5 else _aggregate(wait.epic, prefix, closed, 1)
    if len(source.candles) < required_closed_candles(_PROFILE):
        return None, f"Historique M{step} insuffisant"
    signals = evaluate_technical_strategies(source, _PROFILE)
    if any(s.generated_at_utc != closed or s.instrument_id != wait.epic for s in signals):
        return None, f"Signal M{step} incohérent avec le contrat ou la clôture"
    fired = [
        s for s in signals if s.data_state is DataState.READY and s.side is not SignalSide.FLAT
    ]
    if not fired:
        return None, f"Aucun signal directionnel M{step}"
    if len({s.side for s in fired}) != 1:
        return None, f"Signaux M{step} contradictoires"
    signal = min(fired, key=lambda s: TECHNICAL_STRATEGY_IDS.index(s.strategy_id))
    sign = 1 if signal.side is SignalSide.BUY else -1
    if sign != trend:
        return None, f"Signal M{step} contraire à la tendance M15"
    if signal.entry_zone is None or signal.invalidation is None or signal.target is None:
        return None, f"Niveaux M{step} incomplets"
    lo, hi = sorted((signal.invalidation, signal.target))
    if wait.bid.low <= lo or wait.bid.high >= hi:
        return None, "Invalidation ou cible du signal touchée pendant la minute d’attente"
    atr5, atr15 = atr(m5, 14).value, atr(m15, 14).value
    if atr5 is None or atr15 is None or min(atr5, atr15) <= 0:
        return None, "ATR M5 ou M15 indisponible"
    # Minute accepts reception in [close, close+1 min). The final M1
    # therefore also has the latest availability in each closed bucket.
    m15_closed = closed - (closed.minute % 15) * MINUTE
    m15_ready = bars[m15_closed - MINUTE].available
    signal_ready = max(bars[closed - MINUTE].available, m15_ready)
    return Setup(
        epic=wait.epic,
        closed=closed,
        ready=max(signal_ready, wait.available),
        expires=signal.valid_until_utc,
        sign=sign,
        strategy=signal.strategy_id,
        low=signal.entry_zone[0],
        high=signal.entry_zone[1],
        atr5=atr5,
        atr15=atr15,
        signal_ready=signal_ready,
        m15_closed=m15_closed,
        m15_ready=m15_ready,
        wait_ready=wait.available,
        invalidation=signal.invalidation,
        target=signal.target,
        signal_minutes=step,
    ), ""


def qualify(
    setup: Setup, bid: Decimal, ask: Decimal, at: datetime
) -> tuple[dict[str, tuple[Decimal, Decimal]], str]:
    """Validate the first observed quote after readiness. Both profiles must qualify."""
    if at.utcoffset() is None or at <= setup.ready:
        return {}, "Attendre une cotation postérieure aux contrôles"
    if at >= setup.expires:
        return {}, "Signal expiré"
    if at.astimezone(PARIS).hour >= 20:
        return {}, "Entrées suspendues dès 20 h à Paris"
    if not bid.is_finite() or not ask.is_finite() or not 0 < bid < ask:
        return {}, "Cotation BID/ASK invalide"
    if not setup.low <= bid <= setup.high:
        return {}, "BID hors de la zone d’entrée"
    spread = ask - bid
    if spread > setup.atr5 / 2:
        return {}, "Spread supérieur à la moitié de l’ATR M5"
    center = (setup.low + setup.high) / 2
    sign = setup.sign
    if sign == -1:
        center += spread
    entry = ask if sign == 1 else bid
    levels = {}
    for variant, vol in (("B", setup.atr5), ("D", setup.atr15)):
        stop = center - sign * Decimal("1.5") * vol
        target = center + sign * 3 * vol
        risk = sign * (entry - stop)
        if risk <= 0 or sign * (target - entry) < risk:
            return {}, f"Risque ou gain insuffisant pour la variante {variant}"
        levels[variant] = (stop, target)
    return levels, ""
