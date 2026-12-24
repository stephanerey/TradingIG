"""Offline: exact PRICE -> workspace -> position and notification -> ledger only."""
from datetime import timedelta
from decimal import Decimal as D

import pytest
from PyQt5 import QtCore, QtTest
from test_demo_decision_path import GOLD, IEN, OIL, replay
from test_scanner_exact_cfd import NOW, Clock

from trading_ig_assistant.adapters.ig_manual_demo import IGClosedTrade, IGClosedTrades
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
from trading_ig_assistant.ui.shell import trading_workspace_binding as binding


@pytest.mark.parametrize(("epic", "sign"), [(GOLD, -1), (IEN, 1), (OIL, -1)])
def test_exact_position_refresh_and_close_do_not_resubmit(tmp_path, monkeypatch, epic, sign):
    run = replay(tmp_path, monkeypatch, epic=epic, sign=sign)
    header = run.runtime.read_account_header()
    c = run.controller
    run.config.trading_preferences = run.config.trading_preferences.with_account(
        "demo", header.account_id, c._scope.preferences,
    )
    monkeypatch.setattr(binding, "datetime", Clock)
    lang = LanguageManager("fr_FR")
    desk = DailyWorkspace(lang, run.config)
    desk.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    desk.set_session(header)
    desk.set_catalogue(run.runtime.read_catalogue())
    link = binding.TradingWorkspaceBinding(
        desk, c, run.runtime, run.config, lang, watch=None, save=lambda _: None,
    )
    link.set_followed((epic,))

    def marked():
        (p,) = [row for row in desk.ledger_snapshot()[0] if row.group == "open"]
        return p

    try:
        # The broker is an in-memory replay. Even with automatic trading enabled,
        # later tick/notification processing must never ask it to open again.
        c.snapshot = run.run()
        assert c.snapshot.status == "confirmed"
        position, = c.snapshot.ledger.positions
        assert dict(c.snapshot.ledger.position_point_values)[position.deal_id] == D(1)
        link._render()
        assert link._mark_timer.isActive()
        assert marked().stop == position.stop_level and marked().limit == position.limit_level
        assert marked().pnl is not None
        assert "Scanner" in marked().detail
        updates = []
        desk.position_marks_changed.connect(lambda: updates.append(marked().pnl))
        monkeypatch.setattr(c, "_ideas", lambda *a, **k: pytest.fail("unexpected Scanner cycle"))
        before = len(run.broker.writes)
        run.quote(position.level - 2, position.level + 1)
        link._refresh_marks()
        assert marked().pnl == position.size * (-2 if sign > 0 else -1)
        assert marked().exit_price == position.level + (-2 if sign > 0 else 1)
        assert marked().currency == position.currency
        link._refresh_marks()
        assert len(updates) == 1
        # A partial quote must never inherit the other side from the previous tick.
        assert run.runtime.publish_live_catalogue_quote(
            generation_id=header.generation_id, received_at_utc=NOW,
            quote=Quote(epic, bid=10, timestamp_ms=int(NOW.timestamp() * 1000)),
        )
        link._refresh_marks()
        assert marked().pnl is None and marked().exit_price is None
        assert marked().mark_status
        run.quote(position.level + 1, position.level + 2)
        link._refresh_marks()
        assert marked().pnl == position.size * (1 if sign > 0 else -2)
        assert run.runtime.read_position_quote(
            header.generation_id + 1, run.runtime.active_ig_connection,
            position.epic, position.currency, position.expiry,
        ) is None
        assert run.runtime.read_position_quote(
            header.generation_id, run.runtime.active_ig_connection,
            position.epic, position.currency, "WRONG",
        ) is None

        # A DELETED notification only requests a broker read. The broker supplies the exit.
        run.broker.open_positions.clear()
        closed = IGClosedTrade(
            position.deal_id, NOW, "Replay", "EUR", D("-0.29"), position.level,
            position.stop_level, NOW - timedelta(seconds=220), position.size * sign,
        )
        reads = []

        def history(**kwargs):
            reads.append(kwargs)
            return IGClosedTrades((closed,), False)

        monkeypatch.setattr(run.broker, "closed_trades", history, raising=False)
        next_cycle = c._next_refresh
        c.positions_changed()
        c.positions_changed()
        for _ in range(100):
            QtTest.QTest.qWait(20)
            if reads and not c.busy:
                break
        assert len(reads) == 1
        assert not c.busy and not c.snapshot.ledger.positions
        assert c._next_refresh == next_cycle
        assert len(run.broker.writes) == before
        link._render()
        assert not link._mark_timer.isActive()
        rows, _ = desk.ledger_snapshot()
        assert not any(row.group == "open" for row in rows)
        result, = [row for row in rows if row.group == "closed"]
        assert result.exit_price == position.stop_level and result.pnl == D("-0.29")
        assert result.quantity == position.size
        assert "Scanner" in result.detail
        assert "Durée 00:03:40" in result.detail
    finally:
        c.close()
        link._timer.stop()
        link._mark_timer.stop()
        desk.close()
        desk.deleteLater()
        run.app.processEvents()
