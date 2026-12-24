"""Local hypotheses are observations. No scanner signal, order or risk preference is produced."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from hashlib import sha256
from zoneinfo import ZoneInfo

from trading_ig_assistant.services.session_history import SessionHistory
from trading_ig_assistant.services.session_watch import MAX_AGE, Quote, Thesis

PARIS = ZoneInfo("Europe/Paris")


@dataclass(frozen=True)
class Preparation:
    plan: Thesis | None
    reason: str
    atr: Decimal | None = None
    obstacle_id: str = ""
    distance: Decimal | None = None


def version(epic: str, expiry: str, level: str, side: str, observed: datetime) -> str:
    fields = (epic, expiry, level, side, observed.isoformat())
    return sha256("|".join(fields).encode()).hexdigest()[:24]


def prepare(
    history: SessionHistory, quote: Quote | None, now: datetime, step: Decimal | None = None
) -> Preparation:
    """Compare unbroken zones on BID. Choose the closest with a known obstacle.

    No tolerance for missing M5 inside the volatility window. Older gaps do
    not erase established levels. No target is derived from a profit ratio.
    """
    bars = sorted(
        (b for b in history.bars if b.minutes == 5 and b.ready <= now and b.end <= now),
        key=lambda b: b.start,
    )[-15:]
    count = int(bool(bars))
    for i in range(len(bars) - 1, 0, -1):
        a, b = bars[i - 1], bars[i]
        if a.end != b.start or a.run != b.run:
            break
        count += 1
    if count < 15:
        return Preparation(
            None,
            f"ATR 14 en attente · {count}/15 clôtures M5 consécutives · {15 - count} à recevoir",
        )
    atr = (
        sum(
            max(b.high, a.close) - min(b.low, a.close) for a, b in zip(bars, bars[1:], strict=False)
        )
        / 14
    )
    if not atr or now - bars[-1].end >= timedelta(minutes=6):
        return Preparation(None, "Volatilité ou clôture M5 récente indisponible", atr)
    if (
        not quote
        or (quote.epic, quote.expiry) != (history.epic, history.expiry)
        or (
            history.basis != "BID"
            or not 0 < quote.bid < quote.ask
            or not now - MAX_AGE <= (quote.observed or quote.at) <= quote.at <= now
        )
    ):
        return Preparation(None, "Paire Vente/Achat fraîche du contrat exact attendue", atr)
    spread = quote.ask - quote.bid
    levels = [z for z in history.levels if z.observed_utc and z.observed_utc <= now]
    choices = []
    end = datetime.combine(now.astimezone(PARIS).date(), time.max, PARIS).astimezone(UTC)
    for z in levels:
        buy = z.role == "resistance"
        if not buy and z.role != "support":
            continue
        side, sign = ("BUY", 1) if buy else ("SELL", -1)
        trigger, inner = (z.high, z.low) if buy else (z.low, z.high)
        distance = sign * (trigger - quote.bid)
        if distance <= 0 or sign * (trigger - bars[-1].close) <= 0:
            continue
        # The next same-side obstacle must exist. Never skip one to repair the economics.
        obstacles = [
            (other.low if buy else other.high, other.id)
            for other in levels
            if other.role == z.role
            and other.id != z.id
            and (other.low > trigger if buy else other.high < trigger)
        ]
        if not obstacles:
            continue
        target, obstacle = min(obstacles, key=lambda x: abs(x[0] - trigger))
        # One observed spread of travel on BID, plus the initial ASK offset on a purchase.
        cap = trigger + (2 * spread if buy else -spread)
        invalidation = inner if inner != trigger else trigger - sign * atr
        stop = invalidation - sign * atr
        if not buy:
            # Convert both exit levels from structural BID to estimated executable ASK once.
            stop += spread
            target += spread
        if step and step > 0:
            stop = (stop / step).to_integral_value(
                rounding=ROUND_FLOOR if buy else ROUND_CEILING,
            ) * step
        if (
            min(stop, target, cap) <= 0
            or sign * (target - cap) <= 0
            or sign * (bars[-1].close - invalidation) < 0
        ):
            continue
        rationale = (
            f"{z.kind} {z.id} · seuil BID figé, deux clôtures M5. "
            f"Stop à au moins un ATR M5 au-delà de l’invalidation"
            f"{' (niveau ponctuel, invalidation à un ATR)' if inner == trigger else ''}. "
            f"Limite au premier obstacle {obstacle}. "
            "Tolérance de franchissement sur BID égale au spread initial."
            + ("" if buy else " Sorties ASK estimées au spread initial.")
        )
        expiry = min(now + timedelta(hours=4), end)
        if expiry - now <= timedelta(minutes=10):
            continue
        plan = Thesis(
            version(history.epic, history.expiry, z.id, side, z.observed_utc),
            history.epic,
            side,
            "BID",
            z.id,
            z.low,
            z.high,
            trigger,
            cap,
            invalidation,
            stop,
            target,
            now,
            expiry,
            review=min(expiry, now + timedelta(minutes=15)),
            hold_minutes=120,
            rationale=rationale,
            expiry=history.expiry,
        )
        choices.append(Preparation(plan, rationale, atr, obstacle, distance))
    return (
        min(choices, key=lambda p: (p.distance, p.plan.zone_id))
        if choices
        else Preparation(
            None,
            "Aucune cassure à préparer avec obstacle distinct et place après spread",
            atr,
        )
    )


def next_review(
    now: datetime, *, useful: bool, urgent: bool, remaining: int | None, limit: int, scheduled: bool
) -> tuple[datetime, str]:
    """Delay only. The existing journal, cooldown, UTC slots and caps remain authoritative."""
    if not useful:
        return now + timedelta(seconds=30), "En attente d’un favori coté et d’un dossier daté"
    if scheduled:
        return now, ""
    local = now.astimezone(PARIS)
    today = local.date()
    if local.weekday() >= 5 or not 8 <= local.hour < 22:
        if local.hour >= 22:
            today += timedelta(days=1)
        while today.weekday() >= 5:
            today += timedelta(days=1)
        return (
            datetime.combine(today, time(8), PARIS).astimezone(UTC),
            "Prochaine plage de séance",
        )
    if not urgent and remaining is not None and 2 <= remaining < 4 and limit >= 4:
        return now + timedelta(seconds=30), "Dernier cycle réservé à une confirmation ou annonce"
    return now, ""
