"""Descriptive evidence only. Never transfer Scanner levels to a MarketPlan."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation

from trading_ig_assistant.app.projections.scanner import ScannerMarketRowVM
from trading_ig_assistant.domain.market_plans import ContractTerms


@dataclass(frozen=True)
class ScannerGeometry:
    evaluated_at: datetime
    generated_at: datetime
    valid_until: datetime
    side: str
    entry: Decimal
    target: Decimal
    stop: Decimal
    gross: Decimal
    spread: Decimal | None
    fees: Decimal | None
    after_spread: Decimal | None
    after_fees: Decimal | None
    atr: Decimal | None
    entry_price: Decimal | None
    target_exit: Decimal | None
    stop_exit: Decimal | None


def scanner_geometry(row: ScannerMarketRowVM) -> ScannerGeometry | None:
    """Use only the original signal's cost evidence, never today's spread or another EPIC."""
    signal = next((
        s for s in row.strategy_signals if s.signal_id == row.selected_signal_id
        and s.product_epic == row.reference_epic and s.side in ("buy", "sell")
    ), None)
    if not signal or not row.evaluated_at_utc:
        return None
    buy = signal.side == "buy"
    entry = signal.entry_high if buy else signal.entry_low
    if entry is None or signal.target is None or signal.invalidation is None:
        return None
    proof = dict(p.split(":", 1) for p in signal.cost_provenance if ":" in p)

    def number(key: str) -> Decimal | None:
        try:
            value = Decimal(proof[key])
        except (InvalidOperation, KeyError):
            return None
        return value if value.is_finite() and value >= 0 else None

    gross = signal.target - entry if buy else entry - signal.target
    spread = number("product_spread") if proof.get("execution_price_scale") == "verified" else None
    fees = number("round_trip_fee_points")
    covered = gross - spread if spread is not None else None
    atr = dict(signal.features).get("atr")
    adjustment = Decimal(0) if buy else spread
    return ScannerGeometry(
        row.evaluated_at_utc, signal.generated_at_utc, signal.valid_until_utc, signal.side,
        entry, signal.target, signal.invalidation, gross, spread, fees, covered,
        covered - fees if covered is not None and fees is not None else None,
        atr if isinstance(atr, Decimal) and atr.is_finite() else None,
        entry if not buy else entry + spread if spread is not None else None,
        signal.target + adjustment if adjustment is not None else None,
        signal.invalidation + adjustment if adjustment is not None else None,
    )


def contract_gaps(terms: ContractTerms) -> tuple[str, ...]:
    """Ordered gaps in the selected CFD, independent of price direction or plan state."""
    gaps = []
    if terms.qualification_issue or not terms.verified_cfd:
        gaps.append(terms.missing_field or terms.qualification_issue or "CFD_UNVERIFIED")
    if terms.account_issue and not (
        terms.verified_cfd and terms.currency != terms.conversion_currency
        and not terms.native_issue and terms.account_issue == "CFD_CURRENCY_UNVERIFIED"
    ):
        gaps.append("ACCOUNT_" + terms.account_issue)
    if terms.native_issue:
        gaps.append("NATIVE_" + terms.native_issue)
    if not terms.verified_cfd and terms.qualification_issue == "CFD_CURRENCY_UNVERIFIED":
        gaps.append("FX_NATIVE_UNVERIFIED")
    if terms.currency and terms.conversion_currency and (
        terms.conversion_currency != terms.currency and terms.conversion_rate is None
        and terms.eur_usd is None
    ):
        gaps.append("CURRENCY_CONVERSION_UNKNOWN")
    if terms.minimum_size is None:
        gaps.append("MINIMUM_SIZE_UNKNOWN")
    if terms.point_value is None:
        gaps.append("CFD_POINT_VALUE_MISSING")
    if terms.commission_per_unit_per_side is None:
        gaps.append("CFD_COMMISSION_UNVERIFIED")
    if terms.slippage_points_per_side is None:
        gaps.append("SLIPPAGE_UNKNOWN")
    if terms.financing_cost is None:
        gaps.append("FINANCING_UNKNOWN")
    return tuple(dict.fromkeys(gaps))
