"""One-way observation of the existing DÉMO stream. No subscription or order path."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from PyQt5 import QtCore

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.intraday_money import money_evidence
from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.market_data import ChartCandleUpdate, Quote, opaque_ig_account_ref
from trading_ig_assistant.services.historical_timeframe_comparison import Minute
from trading_ig_assistant.services.market_plan_advice import DEMO_ADVICE_MARKETS
from trading_ig_assistant.services.price_minute_archive import PRICE_EPICS, decode_demo_price
from trading_ig_assistant.ui.pages.intraday_panel import IntradayPanel

if TYPE_CHECKING:
    from trading_ig_assistant.app.intraday_monitor import IntradayMonitor

_LOG = logging.getLogger(__name__)
_CHART = frozenset(("IX.D.CAC.IMF.IP", "CS.D.CFEGOLD.CEF.IP"))
_STUDY = _CHART | PRICE_EPICS


def chart_minute(update: ChartCandleUpdate, received: datetime) -> Minute:
    """Use only the two actual CHART sides, never a MID or last-price fallback."""
    if (
        update.epic not in _CHART
        or not update.end_of_candle
        or update.interval != "1MINUTE"
        or update.timestamp_ms is None
    ):
        raise ValueError("Not a closed study minute")
    start = datetime.fromtimestamp(update.timestamp_ms // 60_000 * 60, UTC)

    def bar(prefix):
        values = (
            Decimal(str(update.raw[f"{prefix}_{name}"]).replace(",", ""))
            for name in ("OPEN", "HIGH", "LOW", "CLOSE")
        )
        return AnalysisCandle(start, *values)

    return Minute(update.epic, bar("BID"), bar("OFR"), received)


class IntradayBinding(QtCore.QObject):
    """Keep transient Qt/runtime objects here. Only detached values reach the monitor."""

    def __init__(self, workspace, monitor: IntradayMonitor, runtime, config, guard, plans=None):
        super().__init__(workspace)
        self._runtime = runtime
        self._config = config
        self._guard = guard
        self._plans = plans
        self._monitor = monitor
        self._scope = None
        self._epics = ()
        self._context = {}
        self._errors = {}
        self._last_pulse = None
        self._closed = False
        self._workspace = workspace
        self._view = IntradayPanel()
        workspace.install_intraday(self._view)
        workspace.contract_focused.connect(self.refresh)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    def close(self):
        if not self._closed:
            self._closed = True
            self._timer.stop()
            self._monitor.close()

    def account_changed(self, header):
        """Do not miss a disconnect/reconnect between two timer ticks."""
        if self._closed or self._scope is None:
            return
        if (
            header.generation_id != self._scope[0]
            or header.ig_stream_status != "live"
            or header.ig_rest_status != "connected"
            or (header.ig_environment or "").lower() != "demo"
            or not header.account_id
            or opaque_ig_account_ref(header.account_id) != self._scope[1]
        ):
            self._monitor.scope(None, (), datetime.now(UTC))
            self._scope, self._epics = None, ()
            self._context.clear()
            self._errors.clear()
            self._display()

    def _sync(self, now):
        h = self._runtime.read_account_header()
        account = h.account_id
        conn = self._runtime.active_ig_connection
        valid = (
            conn is not None
            and conn.environment is IGEnvironment.DEMO
            and h.generation_id == self._runtime.generation_id
            and h.ig_stream_status == "live"
            and h.ig_rest_status == "connected"
            and account
            and account == conn.current_account_id
            and (h.ig_environment or "").lower() == "demo"
            and h.product_account_type == "CFD"
        )
        scope = (h.generation_id, opaque_ig_account_ref(account)) if valid else None
        epics = (
            tuple(
                epic
                for epic in self._config.followed_epics_for(IGEnvironment.DEMO, account)
                if epic in _STUDY
            )
            if valid
            else ()
        )
        if self._scope != scope or epics != self._epics:
            if self._scope and self._scope != scope:
                self._monitor.scope(None, (), now)
            self._scope, self._epics = scope, epics
            self._last_pulse = now.replace(second=0, microsecond=0)
            self._context.clear()
            self._errors.clear()
            if scope:
                self._monitor.scope(scope[1], epics, now)
        return conn if scope else None

    def _suspend(self, epic, now):
        if epic not in self._context or self._context[epic] is not None:
            self._monitor.controls_unavailable(epic, now)
            self._context[epic] = None

    def _controls(self, epic, conn, now):
        try:
            self._read_controls(epic, conn, now)
        except Exception as exc:
            # Keep delivering exits if a control cannot be read, block new admissions.
            _LOG.error("Intraday controls unavailable (%s)", type(exc).__name__)
            self._suspend(epic, now)

    def _read_controls(self, epic, conn, now):
        market = DEMO_ADVICE_MARKETS[epic]
        # The connected worker can hold its lock while appending evidence. Never wait here.
        if not self._guard.lock.acquire(blocking=False):
            self._suspend(epic, now)
            return
        try:
            protections, material, _ = self._guard.context(market, now)
        finally:
            self._guard.lock.release()
        holds = tuple(p for p in protections if p.received <= now)
        advice = None
        issue = "ABSENT"
        if self._plans is not None:
            issue = self._plans.advice_issue
            advice = next(
                (
                    a
                    for a in self._plans.decision_advice
                    if a.environment == "demo"
                    and (a.generation, a.account_ref) == self._scope
                    and a.market == market
                    and a.epic == epic
                    and a.received_at_utc <= now
                ),
                None,
            )
            if advice and material and advice.as_of_utc < material <= now:
                advice = replace(advice, status="REVISED")
        prefs = self._config.trading_preferences.account("demo", conn.current_account_id)
        fee = self._config.scanner_execution_costs.cash_or_dfb_fee_per_unit_per_side
        money = money_evidence(self._runtime, epic, now, preferences=prefs, fee_per_side=fee)
        # Without a margin schedule the money decision is necessarily incomplete.
        # Sample balance and FX churn once per minute, without delaying a change
        # of contract terms, protection or advice. Never refresh their evidence dates.
        proof_key = money
        if money.margin_fraction is None:
            proof_key = replace(
                money,
                received_at=None,
                account_at=None,
                equity_eur=None,
                available_eur=None,
                fx_observed_at=None,
                fx_received_at=None,
                fx_bid=None,
                fx_offer=None,
            )
        key = (advice, holds, issue, proof_key, now.replace(second=0, microsecond=0))
        if self._context.get(epic) != key:
            self._monitor.context(epic, advice, holds, issue, money, now)
            self._context[epic] = key

    @QtCore.pyqtSlot(object, object)
    def observe(self, value, now):
        if self._closed:
            return
        epic = value.instrument_id if isinstance(value, JournalEvent) else value.epic
        if epic not in _STUDY:
            return
        try:
            conn = self._sync(now)
            if not conn or epic not in self._epics:
                return
            if isinstance(value, Quote):
                row = next((r for r in self._runtime.read_catalogue().rows if r.epic == epic), None)
                if row is None or row.status != "TRADEABLE":
                    return
                raw_currency = value.raw.get("CURRENCY0")
                currency = row.currency or (
                    raw_currency.strip() if isinstance(raw_currency, str) else None
                )
                if not currency:
                    return
                pair = self._runtime.read_scanner_cfd_quote(self._scope[0], conn, epic, currency)
                if (
                    pair is not None
                    and pair.received_at_utc == now
                    and pair.spread_at(now)
                    and round(pair.observed_at_utc.timestamp() * 1000) == value.timestamp_ms
                ):
                    self._controls(epic, conn, now)
                    self._monitor.quote(epic, pair)
            elif isinstance(value, ChartCandleUpdate) and epic in _CHART:
                if not value.end_of_candle or value.interval != "1MINUTE":
                    return
                try:
                    minute = chart_minute(value, now)
                except (KeyError, ValueError, TypeError, ArithmeticError, OverflowError, OSError):
                    self._errors[epic] = "M1 écartée · paire Vente/Achat incomplète ou hors délai."
                    return
                self._controls(epic, conn, now)
                self._monitor.minute(minute)
                self._errors.pop(epic, None)
            elif isinstance(value, JournalEvent) and epic in PRICE_EPICS:
                p = decode_demo_price(value)
                if p and p.account_ref == self._scope[1] and p.available == now:
                    self._controls(epic, conn, now)
                    self._monitor.price(value)
                    self._errors.pop(epic, None)
        except Exception as exc:
            # An optional observation failure must never escape into a live Qt stream slot.
            _LOG.error("Intraday observation unavailable (%s)", type(exc).__name__)
            self._errors[epic] = "Observation indisponible · en attente d’une autre minute."

    def _display(self, *_):
        if self._closed:
            return
        selection = self._workspace.selection
        epic = selection.epic if selection else ""
        session = self._workspace.session
        row = None
        if not session.connected or session.environment != "DEMO":
            notice = "Suivi disponible avec le flux du compte CFD DÉMO."
        elif self._scope != (session.generation, session.account_ref):
            notice = "En attente du flux CFD DÉMO."
        elif not epic:
            notice = "Sélectionner un contrat suivi."
        elif epic not in _STUDY:
            notice = "Contrat hors étude · aucune substitution de prix."
        elif epic not in self._epics:
            notice = "Ce contrat ne fait pas partie des favoris suivis."
        else:
            row = next((r for r in self._monitor.snapshot() if r.epic == epic), None)
            notice = self._errors.get(epic, "Préparation de l’historique sur ce contrat.")
            if row and epic in self._errors:
                row = replace(row, detail=f"{notice}\n{row.detail}")
        self._view.display(epic, row, notice)

    def refresh(self):
        if self._closed:
            return
        try:
            now = datetime.now(UTC)
            conn = self._sync(now)
            for epic in self._epics:
                self._controls(epic, conn, now)
            minute = now.replace(second=0, microsecond=0)
            if self._epics and minute > self._last_pulse:
                self._monitor.pulse(now)
                self._last_pulse = minute
            self._display()
        except Exception as exc:
            _LOG.error("Intraday display unavailable (%s)", type(exc).__name__)
            self._view.display("", None, "Simulation indisponible · nouvelle lecture en attente.")
