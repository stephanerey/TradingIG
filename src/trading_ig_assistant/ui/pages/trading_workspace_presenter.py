"""Translate the trading workflow read model into daily-workspace rows."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from zoneinfo import ZoneInfo

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoPosition,
    DemoWorkingOrder,
)
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.scanner import ScannerVM
from trading_ig_assistant.app.projections.workspace_scanner_readiness import (
    ScannerReadiness,
    project_scanner_readiness,
)
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.market_sentiment import MarketSentiment
from trading_ig_assistant.services.manual_demo_execution import (
    CONFIRMATION_LIFETIME,
    PILOT_EUROS_PER_POINT,
    QUOTE_LIFETIME,
    DemoQuote,
    is_pilot_position,
    is_pilot_working_order,
)
from trading_ig_assistant.services.trading_workflow import (
    WorkflowSnapshot,
    WorkspaceLedger,
    WorkspaceProposal,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.trading_workspace import (
    LedgerRow,
    OpportunityRow,
    StatusPart,
    TradingWorkspace,
)
from trading_ig_assistant.utils.money import format_money

_PARIS = ZoneInfo("Europe/Paris")
_WORKFLOW_REASONS = frozenset({
    "amount_cap", "await_fresh_signal", "demo_qualification", "expired",
    "exposure_unresolved", "history_unavailable", "ledger_unavailable", "outside_entry",
    "position_cap", "product_unsupported", "product_not_followed", "costs_unavailable",
    "cfd_currency", "cfd_price_unit",
    "proposal_changed", "quote_changed", "read_only", "strategy_unapproved", "suspended",
})
_MANUAL_ERRORS = frozenset({
    "account", "account_scope", "blocked", "busy", "changed", "context_changed",
    "fx_unavailable", "fx_changed",
    "dealing_rules_changed", "exposure_unavailable", "invalid_input", "ledger",
    "live_disabled", "live_openings_disarmed", "market", "open_position", "pending",
    "position", "quote", "rejected", "risk", "session_attestation", "spread_changed",
    "trigger_level", "unavailable", "uncertain", "working_order", "working_order_changed",
    "working_order_expiry", "working_order_risk", "working_orders_unavailable",
})
_SENTIMENT_REASONS = frozenset({
    "calendar_coverage_unknown", "news_confirms_technical", "news_contradictory",
    "news_evidence_unknown", "news_neutral", "news_opposes_technical",
})
_REVIEW_STATES = frozenset({
    "candidate", "waiting", "ready", "blocked", "reconcile", "sent", "rejected", "missed"
})
_SCANNER_REFERENCE_ISSUES = frozenset({
    "reference_reception_stale", "reference_reception_unverified", "reference_reception_delayed",
})
_SCANNER_QUOTE_ISSUES = _SCANNER_REFERENCE_ISSUES | {
    "await_quote", "quote_stale", "quote_unverified", "quote_delayed",
}
_WORKSPACE_SCANNER_STATES = _SCANNER_QUOTE_ISSUES | {
    "market_closed", "reference_missing", "warming_up",
}
_SCANNER_EVALUATED_STATES = frozenset({"candidate", "conflict", "restricted", "wait", "watch"})
_SCANNER_TONES = {
    "candidate": "ready",
    "warming_up": "preparing",
    "evaluating": "preparing",
    "paused": "waiting",
    "wait": "waiting",
    "watch": "waiting",
    "expired": "waiting",
    "await_quote": "waiting",
    "quote_stale": "waiting",
    "quote_delayed": "waiting",
    "reference_reception_stale": "waiting",
    "reference_reception_delayed": "waiting",
}


def render_scanner_readiness(
    workspace: TradingWorkspace,
    scanner: ScannerVM,
    catalogue: CatalogueVM,
    header: AccountHeaderVM,
    *,
    language: LanguageManager,
    now: datetime | None = None,
    sentiments: tuple[MarketSentiment, ...] = (),
    followed_epics: frozenset[str] = frozenset(),
    candidate_threshold: Decimal | None = None,
) -> None:
    rows = project_scanner_readiness(
        scanner, catalogue, header,
        now_utc=now if now is not None else datetime.now(UTC), sentiments=sentiments,
        followed_epics=followed_epics,
    )

    def number(value: Decimal) -> str:
        return format_money(value, decimal_point=_decimal_point(language))

    summaries = {}
    blocked = set()
    for row in rows:
        if row.side is not None and row.blockers and row.ranking_score is None:
            prefix = "Scanner bloqué" if language.locale == "fr_FR" else "Scanner blocked"
            details = [language.text(f"monitor.scanner.reason.{code}") for code in row.blockers]
            if row.cfd_field:
                details.insert(0, row.cfd_field)
            summaries[row.reference_epic] = " · ".join((prefix, *details))
            blocked.add(row.reference_epic)
            continue
        if row.side is None or row.ranking_score is None or candidate_threshold is None:
            continue
        if row.ranking_score < candidate_threshold:
            waiting = "À surveiller" if language.locale == "fr_FR" else "Watch"
            comparison = f"{number(row.ranking_score)} < {number(candidate_threshold)}"
            text = f"{waiting} · Scanner {comparison}"
            if row.execution_cost_percent is not None:
                text += " · " + language.text("workspace.scanner.cost_share").format(
                    ratio=number(row.execution_cost_percent),
                )
            summaries[row.reference_epic] = text
    workspace.set_scanner_readiness(
        tuple(_scanner_status(row, language, candidate_threshold=candidate_threshold)
              for row in rows),
        references=tuple(row.reference_epic for row in rows), summaries=summaries,
        blocked=frozenset(blocked),
    )


def _scanner_reason(row: ScannerReadiness, language: LanguageManager) -> str:
    return " · ".join(part.text for part in _scanner_status(row, language))


def _scanner_status(
    row: ScannerReadiness, language: LanguageManager, *,
    candidate_threshold: Decimal | None = None,
) -> tuple[StatusPart, ...]:
    group = (
        "workspace.scanner"
        if row.state in _WORKSPACE_SCANNER_STATES
        else "monitor.scanner.reason"
    )
    quote_at = _time(row.quote_at_utc, language)
    closed_at = _time(row.status_at_utc, language)
    reason = language.text(f"{group}.{row.state}").format(
        observed=row.observed_candles, required=row.required_candles, time=closed_at,
    )
    parts = [StatusPart(row.name)]
    if row.side is not None:
        parts.append(StatusPart(language.text(f"workspace.scanner.signal_{row.side.value}"),
                                "ready"))
    parts.append(StatusPart(reason, _SCANNER_TONES.get(row.state, "blocked")))
    if row.ranking_score is not None:
        score = format_money(row.ranking_score, decimal_point=_decimal_point(language))
        if candidate_threshold is not None and row.ranking_score < candidate_threshold:
            threshold = format_money(candidate_threshold, decimal_point=_decimal_point(language))
            parts.append(StatusPart(language.text("workspace.scanner.ranking_threshold").format(
                score=score, threshold=threshold,
            ), "waiting"))
        else:
            parts.append(StatusPart(language.text("workspace.scanner.ranking").format(score=score)))
    if row.execution_cost_percent is not None:
        parts.append(StatusPart(language.text("workspace.scanner.cost_share").format(
            ratio=format_money(row.execution_cost_percent, decimal_point=_decimal_point(language)),
        )))
    if row.state == "candidate" and row.reason:
        parts.append(StatusPart(workflow_status(row.reason, language=language)))
    price_state = row.price_state or row.state
    if price_state in _SCANNER_QUOTE_ISSUES and price_state != row.state:
        parts.append(StatusPart(language.text(f"workspace.scanner.{price_state}"),
                                _SCANNER_TONES.get(price_state, "blocked")))
    evaluated = row.state in _SCANNER_EVALUATED_STATES
    warming = row.state == "warming_up" or row.state in _SCANNER_QUOTE_ISSUES
    if row.required_candles > 0 and (evaluated or warming or price_state in _SCANNER_QUOTE_ISSUES):
        missing = max(0, row.required_candles - row.observed_candles)
        count_key = "candles_ready" if evaluated and missing == 0 else "candle_count"
        parts.append(StatusPart(language.text(f"workspace.scanner.{count_key}").format(
            observed=row.observed_candles, required=row.required_candles,
        ), "preparing" if missing else "ready"))
        if missing > 0 and warming:
            parts.append(StatusPart(language.text("workspace.scanner.candles_missing").format(
                missing=missing,
            ), "preparing"))
    if price_state in _SCANNER_QUOTE_ISSUES:
        received_at = _time(row.reference_received_at_utc, language)
        if closed_at:
            parts.append(StatusPart(language.text("workspace.scanner.last_closed").format(
                time=closed_at,
            )))
        elif received_at and price_state in _SCANNER_REFERENCE_ISSUES:
            parts.append(StatusPart(language.text("workspace.scanner.reference_received_at").format(
                time=received_at,
            )))
        elif quote_at and price_state == "quote_stale":
            parts.append(StatusPart(language.text("workspace.scanner.quote_at").format(
                time=quote_at,
            )))
    if row.cfd_field:
        parts.append(StatusPart(row.cfd_field, "blocked"))
    parts.extend(StatusPart(language.text(f"monitor.scanner.reason.{blocker}"), "blocked")
                 for blocker in row.blockers)
    event = row.calendar_event
    if event is not None:
        if row.calendar_hold_until_utc is not None:
            parts.append(StatusPart(language.text("workspace.scanner.event_hold").format(
                event=event.title, time=_time(row.calendar_hold_until_utc, language, short=True),
            ), "waiting"))
        elif event.scheduled_date is not None:
            parts.append(StatusPart(language.text("workspace.scanner.event_date_only").format(
                event=event.title, date=event.scheduled_date.isoformat(),
            ), "waiting"))
        elif event.scheduled_at_utc is not None:
            parts.append(StatusPart(language.text("workspace.scanner.event_scheduled").format(
                event=event.title, time=_time(event.scheduled_at_utc, language),
            )))
    return tuple(part for part in parts if part.text)


def render_workflow(
    workspace: TradingWorkspace,
    snapshot: WorkflowSnapshot,
    *,
    language: LanguageManager,
    followed_epics: tuple[str, ...] = (),
    quote: DemoQuote | None = None,
    ai_notes: Mapping[str, str] | None = None,
    can_manage: bool = False,
    environment: str = "DEMO",
    now: datetime | None = None,
) -> None:
    """Render one account's evidence without deriving or authorizing submissions."""
    at = now if now is not None else datetime.now(UTC)
    followed = frozenset(followed_epics)
    workspace.set_opportunities(tuple(
        _opportunity(item, followed, ai_notes or {}, language, environment, at)
        for item in snapshot.opportunities
    ))
    ledger = snapshot.ledger
    attested = {item.reference: item for item in snapshot.history if item.idea.state == "sent"}
    rows = (
        list(_account_rows(ledger, quote, language, can_manage, at, attested))
        if ledger is not None else []
    )
    rows.extend(_history_row(item, language, environment) for item in snapshot.history)
    if snapshot.pending and not any(item.idea.state == "reconcile" for item in snapshot.history):
        rows.append(LedgerRow(
            "pending-verification", language.text("workspace.anonymous_submission"), "reconcile",
            language.text("workspace.state.reconcile"), source_state="reconcile",
            detail=language.text("manual_demo.error.pending", ig_environment=environment),
        ))
    workspace.set_ledger(tuple(rows), summary=_summary(ledger, language))


def workflow_status(
    code: str, *, language: LanguageManager, environment: str = "DEMO"
) -> str:
    """Present workflow and safety reasons as text, independent of order controls."""
    if not code:
        return ""
    if code in _WORKFLOW_REASONS:
        return language.text(f"workspace.workflow.{code}")
    if code in _MANUAL_ERRORS:
        return language.text(f"manual_demo.error.{code}", ig_environment=environment.upper())
    normalized = code.lower()
    if normalized == "await_fresh_signal":
        return language.text("workspace.workflow.await_fresh_signal")
    if normalized in _SENTIMENT_REASONS:
        return language.text(f"monitor.scanner.context.reason.{normalized}")
    if normalized == "calendar_hold":
        return language.text("monitor.scanner.context.hold_short")
    if normalized == "calendar_passed":
        return ""
    if code in ("confirmed", "sent"):
        return language.text("workspace.state.sent")
    return language.text("workspace.workflow.unknown")


def _opportunity(
    proposal: WorkspaceProposal, followed: frozenset[str], ai_notes: Mapping[str, str],
    language: LanguageManager, environment: str, now: datetime,
) -> OpportunityRow:
    idea, ticket = proposal.idea, proposal.ticket
    reason = workflow_status(idea.reason, language=language, environment=environment)
    state = idea.state
    ready = (
        state == "ready" and ticket is not None
        and ticket.created_at_utc <= now < ticket.created_at_utc + CONFIRMATION_LIFETIME
        and idea.signalled_at <= now < idea.valid_until
    )
    if state == "ready" and not ready:
        state = "blocked"
        reason = language.text("workspace.workflow.quote_changed")
    if idea.hold_until is not None and idea.hold_until > now:
        reason = " · ".join(filter(None, (reason, language.text("workspace.hold_until").format(
            time=_time(idea.hold_until, language, short=True)
        ))))
    ai, _, model = ai_notes.get(idea.epic, "").partition(" · ")
    provenance = " · ".join(filter(None, (idea.provenance, model)))
    return OpportunityRow(
        proposal.reference, idea.label, idea.side, _state(state, language), reason,
        followed=idea.epic in followed, ready=ready,
        quantity=ticket.size if ticket else None, stop=idea.stop, limit=idea.limit,
        risk=ticket.estimated_loss if ticket else None,
        risk_percent=ticket.risk_percent if ticket else None,
        gain=ticket.estimated_target_gain if ticket else None,
        currency=(
            ticket.fx_rate.account_currency if ticket.fx_rate else ticket.account_currency
            or (ticket.cfd_contract.currency if ticket.cfd_contract else "EUR")
        ) if ticket else "",
        technical=_score(idea.technical, language), news=_score(idea.news, language, signed=True),
        provenance=provenance, detail=_idea_detail(proposal, language), ai=ai, epic=idea.epic,
    )


def _idea_detail(proposal: WorkspaceProposal, language: LanguageManager) -> str:
    idea = proposal.idea
    return language.text("workspace.idea_detail").format(
        strategy=idea.strategy.replace("_", " "),
        signal=_time(idea.signalled_at, language),
        deadline=_time(idea.valid_until, language),
    )


def _history_row(
    proposal: WorkspaceProposal, language: LanguageManager, environment: str,
) -> LedgerRow:
    idea = proposal.idea
    group = "missed" if idea.state == "missed" else "reconcile"
    reason = workflow_status(idea.reason, language=language, environment=environment)
    return LedgerRow(
        proposal.reference, idea.label, group, _state(idea.state, language), side=idea.side,
        timestamp=_time(idea.valid_until, language) if group == "missed" else "",
        observed_utc=idea.valid_until if group == "missed" else None, source_state=idea.state,
        detail="\n".join(filter(None, (reason, _idea_detail(proposal, language), idea.provenance))),
    )


def _account_rows(
    ledger: WorkspaceLedger, quote: DemoQuote | None, language: LanguageManager,
    can_manage: bool, now: datetime, attested: Mapping[str, WorkspaceProposal],
) -> tuple[LedgerRow, ...]:
    positions = tuple(
        _position(
            row, quote, language, can_manage, now, attested.get(row.deal_reference),
            broker_verified=(
                row.deal_id in ledger.scanner_position_ids
                or row.deal_id in ledger.manual_position_ids
            ),
        )
        for row in ledger.positions
    )
    orders = tuple(_working_order(row, language) for row in ledger.orders)
    links = dict(ledger.proposal_links)
    closed = []
    for row in ledger.closed.rows if ledger.closed is not None else ():
        proposal_id = links.get(sha256(row.reference.encode()).hexdigest())
        detail = language.text("workspace.verified_closed").format(
            level=_score(row.exit, language) or "—"
        )
        closed.append(LedgerRow(
            row.reference, row.name, "closed", language.text("workspace.state.closed"),
            entry=row.entry, pnl=row.realized_pnl, currency=row.currency,
            timestamp=_time(row.closed_at_utc, language), observed_utc=row.closed_at_utc,
            detail=_with_link(
                detail, proposal_id, language, attested.get(proposal_id) if proposal_id else None,
            ),
        ))
    return (*positions, *orders, *closed)


def _position(
    row: DemoPosition, quote: DemoQuote | None, language: LanguageManager,
    can_manage: bool, now: datetime, matched: WorkspaceProposal | None, *,
    broker_verified: bool = False,
) -> LedgerRow:
    qualifies = is_pilot_position(row)
    pnl = None
    if qualifies and quote is not None and _current(quote, now):
        difference = (
            quote.bid - row.level if row.direction is OrderDirection.BUY
            else row.level - quote.offer
        )
        pnl = row.size * PILOT_EUROS_PER_POINT * difference
    key = "workspace.estimated_open" if pnl is not None else "workspace.open_mark_unavailable"
    return LedgerRow(
        row.deal_id, _market_name(row.epic, language), "open",
        language.text("workspace.state.open"), side=row.direction.value,
        quantity=row.size, entry=row.level, stop=row.stop_level, limit=row.limit_level,
        pnl=pnl, currency=row.currency,
        timestamp=_time(quote.observed_at_utc, language) if pnl is not None and quote else "",
        detail=_with_link(
            language.text(key), matched.reference if matched else None, language, matched,
        ),
        can_manage=can_manage and (qualifies or broker_verified),
        pnl_estimate=pnl is not None,
        can_edit_stop=row.stop_level is not None and not row.controlled_risk and not row.trailing,
        observed_utc=quote.observed_at_utc if pnl is not None and quote else None,
    )


def _with_link(
    detail: str, reference: str | None, language: LanguageManager,
    proposal: WorkspaceProposal | None,
) -> str:
    if reference is None:
        return detail
    link = language.text("workspace.related_proposal").format(reference=reference)
    if proposal is not None:
        link = f"{link}\n{_idea_detail(proposal, language)}"
    return f"{detail}\n\n{link}"


def _working_order(row: DemoWorkingOrder, language: LanguageManager) -> LedgerRow:
    stop = limit = None
    if is_pilot_working_order(row) or (
        row.order_type in {"LIMIT", "STOP"} and not row.dma and not row.guaranteed_stop
        and row.instrument_type in {
            "INDICES", "SHARES", "COMMODITIES", "CURRENCIES", "RATES", "SECTORS",
        }
    ):
        direction = 1 if row.direction is OrderDirection.BUY else -1
        if row.stop_distance is not None:
            stop = row.level - direction * row.stop_distance
        if row.limit_distance is not None:
            limit = row.level + direction * row.limit_distance
    return LedgerRow(
        row.deal_id, _market_name(row.epic, language), "pending", row.order_type,
        side=row.direction.value, quantity=row.size, entry=row.level, stop=stop, limit=limit,
        currency=row.currency, timestamp=_time(row.good_till_date_utc, language),
        observed_utc=row.good_till_date_utc, validity=row.time_in_force,
        stop_distance=row.stop_distance, limit_distance=row.limit_distance,
    )


def _summary(ledger: WorkspaceLedger | None, language: LanguageManager) -> str:
    if ledger is None:
        return language.text("workspace.ledger_unavailable")
    if ledger.closed is None:
        return language.text("workspace.realized_unavailable")
    stats = language.text("workspace.realized_stats").format(
        count=len(ledger.closed.rows),
        wins=sum(row.realized_pnl > 0 for row in ledger.closed.rows),
        losses=sum(row.realized_pnl < 0 for row in ledger.closed.rows),
        flats=sum(row.realized_pnl == 0 for row in ledger.closed.rows),
    )
    realized: dict[str, Decimal] = {}
    for row in ledger.closed.rows:
        realized[row.currency] = realized.get(row.currency, Decimal(0)) + row.realized_pnl
    amounts = " / ".join(
        f"{format_money(value, decimal_point=_decimal_point(language), signed=True)} {currency}"
        for currency, value in sorted(realized.items())
    )
    limit = language.text("workspace.realized_truncated") if ledger.closed.truncated else ""
    return " · ".join(filter(None, (stats, amounts, limit)))


def _current(quote: DemoQuote, now: datetime) -> bool:
    return (
        quote.bid.is_finite() and quote.offer.is_finite() and 0 < quote.bid <= quote.offer
        and quote.observed_at_utc.tzinfo is not None and quote.received_at_utc.tzinfo is not None
        and quote.observed_at_utc <= quote.received_at_utc <= now
        and timedelta() <= now - quote.observed_at_utc <= QUOTE_LIFETIME
    )


def _state(state: str, language: LanguageManager) -> str:
    if state in _REVIEW_STATES:
        return language.text(f"workspace.state.{state}")
    return language.text("workspace.unknown")


def _market_name(epic: str, language: LanguageManager) -> str:
    return language.text("workspace.pilot_market") if epic == PILOT_EPIC else epic


def _score(value: Decimal | int | None, language: LanguageManager, *, signed: bool = False) -> str:
    if value is None:
        return ""
    specifier = "f" if isinstance(value, Decimal) else "d"
    formatted = format(value, f"+{specifier}" if signed and value != 0 else specifier)
    return formatted.replace(".", _decimal_point(language))


def _decimal_point(language: LanguageManager) -> str:
    return "," if language.locale == "fr_FR" else "."


def _time(
    when: datetime | None, language: LanguageManager, *, short: bool = False
) -> str:
    if when is None or when.tzinfo is None:
        return ""
    pattern = "%H:%M %Z" if short else (
        "%d/%m/%Y %H:%M %Z" if language.locale == "fr_FR" else "%Y-%m-%d %H:%M %Z"
    )
    return when.astimezone(_PARIS).strftime(pattern)
