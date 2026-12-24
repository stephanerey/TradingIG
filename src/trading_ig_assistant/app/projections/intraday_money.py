"""Extract only already-published values. No broker object is retained by the simulation."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.trading_preferences import ExposureLimitKind
from trading_ig_assistant.services.cfd_fx import IG_FR_STANDARD_CONVERSION_RATE
from trading_ig_assistant.services.intraday_money import MoneyEvidence

if TYPE_CHECKING:
    from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
    from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences


def _eur(amount, now):
    if (amount is not None and not amount.estimate and amount.currency == "EUR"
            and amount.provenance.availability is Availability.READY
            and amount.provenance.received_at_utc is not None
            and amount.provenance.received_at_utc <= now):
        return amount.value
    return None


def money_evidence(
    runtime: TradingRuntime, epic: str, now: datetime, *,
    preferences: AccountTradingPreferences | None = None,
    fee_per_side: Decimal | None = None,
) -> MoneyEvidence:
    """Snapshot for a single generation. A missing term is never inferred from lot size."""
    empty = MoneyEvidence(epic=epic, received_at=now)
    generation = runtime.generation_id
    connection = runtime.active_ig_connection
    header = runtime.read_account_header()
    catalogue = runtime.read_catalogue()
    if (not connection or not header.account_id
            or connection.current_account_id != header.account_id
            or header.ig_environment != connection.environment
            or catalogue.generation_id != generation or header.generation_id != generation
            or header.generated_at_utc > now or catalogue.generated_at_utc > now
            or header.product_account_type != "CFD"
            or header.ig_stream_status != "live" or header.ig_rest_status != "connected"):
        return empty
    accounts = [a for a in connection.accounts if a.account_id == header.account_id]
    rows = [r for r in catalogue.rows if r.epic == epic]
    if (len(accounts) != 1 or accounts[0].currency != "EUR" or accounts[0].account_type != "CFD"
            or len(rows) != 1 or not rows[0].exact_identity):
        return empty
    cfd = rows[0].cfd_terms
    if cfd is None or cfd.epic != epic or cfd.unit != "CONTRACTS":
        return empty
    status = rows[0].status_provenance
    contract_at = (status.received_at_utc if status and status.source == "ig-rest-market-details"
                   and status.received_at_utc <= now else None)
    balance = _eur(header.account_balance, now)
    floating = _eur(header.account_profit_loss, now)
    equity = _eur(header.equity, now)
    if equity is None and balance is not None and floating is not None:
        equity = balance + floating
    # Account totals cannot prove which positions or working orders are outstanding.
    # No dated loss budget, margin schedule, trade distances or day ledger are exposed
    # by these views. Leave those fields absent rather than borrowing a paper balance.
    proof = replace(
        empty, currency=cfd.currency, point_value=cfd.point_value, contract_at=contract_at,
        underlying=next((m.value for m, ep in INITIAL_IG_REFERENCE_EPICS if ep == epic), ""),
        minimum_size=cfd.minimum_size, maximum_size=cfd.max_size, size_step=cfd.size_step,
        price_step=Decimal(1).scaleb(-cfd.decimal_places),
        fee_per_side=fee_per_side, slippage_points=Decimal(1), extra_spread_reserve=True,
        account_at=header.generated_at_utc, equity_eur=equity,
        available_eur=_eur(header.available_funds, now),
    )
    if preferences:
        if preferences.limit_kind is ExposureLimitKind.AMOUNT:
            proof = replace(proof, max_notional_eur=preferences.max_amount)
        else:
            proof = replace(proof, max_positions=preferences.max_positions)
    if cfd.currency != "EUR":
        fx = runtime.read_cfd_fx_quote(generation, connection, "EUR", cfd.currency)
        if fx and fx.observed_at_utc <= fx.received_at_utc <= now:
            proof = replace(
                proof, fx_observed_at=fx.observed_at_utc, fx_received_at=fx.received_at_utc,
                fx_bid=fx.bid, fx_offer=fx.offer, fx_fee_rate=IG_FR_STANDARD_CONVERSION_RATE,
            )
    if runtime.generation_id != generation or runtime.active_ig_connection is not connection:
        return empty
    return proof
