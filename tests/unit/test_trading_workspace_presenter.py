from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoPosition,
    IGClosedTrade,
    IGClosedTrades,
)
from trading_ig_assistant.app.projections.workspace_scanner_readiness import ScannerReadiness
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.services.manual_demo_execution import (
    QUOTE_LIFETIME,
    DemoAction,
    DemoQuote,
    ManualDemoTicket,
)
from trading_ig_assistant.services.trading_workflow import (
    TradingIdea,
    WorkflowSnapshot,
    WorkspaceLedger,
    WorkspaceProposal,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.trading_workspace_presenter import (
    _scanner_reason,
    render_workflow,
)

_NOW = datetime(2026, 12, 12, 16, tzinfo=UTC)


class _WorkspaceViews:
    def __init__(self) -> None:
        self.opportunities = ()
        self.ledger = ()
        self.summary = ""

    def set_opportunities(self, rows) -> None:
        self.opportunities = rows

    def set_ledger(self, rows, *, summary) -> None:
        self.ledger = rows
        self.summary = summary


def _position(
    direction: OrderDirection, *, deal_id: str | None = None, epic: str = PILOT_EPIC
) -> DemoPosition:
    return DemoPosition(
        deal_id or direction.value, "simulated-reference", epic, direction, Decimal("0.5"), "EUR",
        Decimal("100"), Decimal("95"), Decimal("115"), False, False, "INDICES", Decimal(1),
        "TRADEABLE",
    )


def _idea() -> TradingIdea:
    return TradingIdea(
        "signal-id", PILOT_EPIC, "France 40", "momentum_breakout", "buy",
        _NOW - timedelta(seconds=30), _NOW + timedelta(minutes=4), Decimal("99"), Decimal("101"),
        Decimal("94"), Decimal("122"), Decimal("75"), 12, "Fed", "ready",
        "NEWS_CONFIRMS_TECHNICAL",
    )


def test_ready_proposal_displays_ticket_risk_and_independent_ai():
    page = _WorkspaceViews()
    language = LanguageManager("fr_FR")
    ticket = ManualDemoTicket(
        "ticket-id", DemoAction.OPEN, "demo", PILOT_EPIC, OrderDirection.BUY, Decimal("0.5"),
        _NOW - timedelta(seconds=10), estimated_loss=Decimal("3.9"), risk_percent=Decimal("0.10"),
        estimated_target_gain=Decimal("11.5"),
    )
    ready = WorkspaceProposal("reference", _idea(), ticket)
    held = WorkspaceProposal("hold", replace(
        _idea(), state="waiting", reason="CALENDAR_HOLD", hold_until=_NOW + timedelta(minutes=10),
    ))
    render_workflow(
        page, WorkflowSnapshot((ready, held)), language=language, now=_NOW,
        followed_epics=(PILOT_EPIC,), ai_notes={PILOT_EPIC: "+9 · gpt-6-luna"},
    )
    row, wait = page.opportunities
    assert row.followed and row.ready
    assert (row.technical, row.news, row.ai) == ("75", "+12", "+9")
    assert row.provenance == "Fed · gpt-6-luna"
    assert (row.risk, row.risk_percent, row.gain) == (
        Decimal("3.9"), Decimal("0.10"), Decimal("11.5")
    )
    assert not wait.ready and "17:10 CET" in wait.reason
    render_workflow(
        page, WorkflowSnapshot((ready,)), language=language, now=_NOW + timedelta(minutes=2),
    )
    assert not page.opportunities[0].ready
    language.close()


def test_opportunity_displays_neutral_news_separately_from_missing_news():
    page = _WorkspaceViews()
    language = LanguageManager("fr_FR")
    neutral = WorkspaceProposal(
        "neutral", replace(_idea(), state="candidate", news=0, reason="NEWS_NEUTRAL"),
    )
    missing = WorkspaceProposal(
        "missing", replace(_idea(), state="waiting", news=None, reason="NEWS_EVIDENCE_UNKNOWN"),
    )
    render_workflow(page, WorkflowSnapshot((neutral, missing)), language=language, now=_NOW)
    neutral_row, missing_row = page.opportunities
    assert (neutral_row.news, neutral_row.reason) == ("0", "Actualité neutre")
    assert (missing_row.news, missing_row.reason) == ("", "Actualité insuffisante")
    language.close()


def test_scanner_status_shows_actual_ranking_and_cost_separately():
    language = LanguageManager("fr_FR")
    row = ScannerReadiness(
        "France 40", "watch", None, 25, 24, side=SignalSide.BUY,
        ranking_score=Decimal("67.65"), execution_cost_percent=Decimal("46.04"),
    )
    status = _scanner_reason(row, language)
    assert "Signal d’achat détecté" in status
    assert "Classement 67,65/100" in status
    assert "Coût estimé 46,04 % du gain brut" in status
    assert "Historique prêt (25/24 bougies M1 clôturées)" in status
    language.close()


def test_scanner_status_keeps_blockers_after_the_candle_threshold_is_met():
    language = LanguageManager("fr_FR")
    row = ScannerReadiness(
        "France 40", "restricted", None, 127, 24, side=SignalSide.BUY,
        blockers=("missing_context",),
    )
    status = _scanner_reason(row, language)
    assert "Historique prêt (127/24 bougies M1 clôturées)" in status
    assert "Contexte du marché indisponible" in status
    interrupted = _scanner_reason(replace(row, state="data_discontinuous"), language)
    assert "Bougies manquantes dans la série" in interrupted
    assert "Historique prêt" not in interrupted
    language.close()


def test_scanner_warmup_shows_exact_deficit_and_omits_an_unknown_threshold():
    language = LanguageManager("fr_FR")
    row = ScannerReadiness("US Tech 100", "warming_up", None, 9, 24)
    status = _scanner_reason(row, language)
    assert "Préchauffage" in status
    assert "9/24 bougies M1 clôturées" in status
    assert "Encore 15 à recevoir" in status
    assert "Historique prêt" not in status
    absent = _scanner_reason(replace(row, required_candles=0, observed_candles=0), language)
    assert "0/0" not in absent
    quote_missing = _scanner_reason(replace(row, state="await_quote"), language)
    assert "En attente d’une cotation de référence" in quote_missing
    assert "Encore 15 à recevoir" in quote_missing
    language.close()


def test_pilot_open_pnl_uses_closing_side_only_and_marks_quote_age():
    page = _WorkspaceViews()
    language = LanguageManager("fr_FR")
    positions = (
        replace(_position(OrderDirection.BUY), deal_reference="known-proposal"),
        _position(OrderDirection.SELL),
        _position(OrderDirection.BUY, deal_id="other", epic="OTHER.EPIC"),
    )
    data = WorkflowSnapshot(
        ledger=WorkspaceLedger(positions, (), None),
        history=(WorkspaceProposal("known-proposal", replace(_idea(), state="sent")),),
    )
    quote = DemoQuote(Decimal("103"), Decimal("105"), _NOW, _NOW)
    render_workflow(page, data, language=language, now=_NOW, quote=quote, can_manage=True)
    buy, sell, other = (row for row in page.ledger if row.group == "open")
    assert buy.pnl == Decimal("1.5") and buy.pnl_estimate and buy.can_manage
    assert sell.pnl == Decimal("-2.5") and sell.pnl_estimate and sell.can_manage
    assert other.pnl is None and not other.can_manage
    assert "Proposition Scanner rattachée · known-proposal" in buy.detail
    assert "Proposition Scanner rattachée" not in sell.detail
    render_workflow(
        page, data, language=language, quote=quote,
        now=_NOW + QUOTE_LIFETIME + timedelta(seconds=1),
    )
    assert all(row.pnl is None for row in page.ledger)
    language.close()


def test_realized_totals_follow_broker_currency_and_skip_workflow_states():
    page = _WorkspaceViews()
    language = LanguageManager("fr_FR")
    transactions = IGClosedTrades((
        IGClosedTrade("first", _NOW, "France 40", "EUR", Decimal("-12.50"), None, None),
        IGClosedTrade("second", _NOW, "US Tech 100", "USD", Decimal("5"), None, None),
    ), truncated=True)
    history = (
        WorkspaceProposal("missed", replace(_idea(), state="missed", reason="expired")),
        WorkspaceProposal("waiting", replace(_idea(), state="reconcile", reason="pending")),
        WorkspaceProposal("sent", replace(_idea(), state="sent", reason="confirmed")),
    )
    data = WorkflowSnapshot(
        history=history, ledger=WorkspaceLedger(
            (), (), transactions, ((sha256(b"first").hexdigest(), "sent"),)
        ), pending=True,
    )
    render_workflow(page, data, language=language, now=_NOW)
    assert [row.group for row in page.ledger] == [
        "closed", "closed", "missed", "reconcile", "reconcile"
    ]
    assert all(row.pnl is None for row in page.ledger if row.group != "closed")
    assert "Proposition Scanner rattachée · sent" in page.ledger[0].detail
    assert "Proposition Scanner rattachée" not in page.ledger[1].detail
    assert "-12,50 EUR / +5,00 USD" in page.summary
    assert "2 clôture(s)" in page.summary and "Historique partiel" in page.summary
    language.close()
