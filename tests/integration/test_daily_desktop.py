"""Fictitious desktop sessions. Only fixture Responses can leave the Qt worker."""
from __future__ import annotations

import os
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets
from test_market_plans_cycle import Replay
from test_market_plans_five import _collect, _configure, _price, _push, _watch

from trading_ig_assistant import __version__
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_data import ChartCandleUpdate, Quote
from trading_ig_assistant.services.candle_history_service import CandleHistoryService
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.multi_market_session_candle_service import (
    MultiMarketSessionCandleService,
)
from trading_ig_assistant.ui.shell import trading_workspace_binding
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager

NAMES = {
    "US_TECH_100": "US Tech 100", "SPOT_GOLD": "Or Spot",
    "FRANCE_40": "France 40", "GERMANY_40": "Allemagne 40", "US_CRUDE": "Pétrole US",
}


def capture(widget, name):
    app = QtWidgets.QApplication.instance()
    app.processEvents()
    if folder := os.getenv("TRADINGIG_DAILY_PROOF"):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        assert widget.grab().save(str(out / (name + ".png")))


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ThemeManager().apply(app)
    replay = Replay(tmp_path / "demo.sqlite", desktop=True)
    win = replay.window
    win.resize(1280, 1024)
    desk = win.daily
    win.account_header.set_connection_controls_available(True)
    win._trading_runtime.begin_generation()
    references = _configure(replay)
    replay.controller.set_watch(_watch(_collect(replay)))
    candles = MultiMarketSessionCandleService(
        IGProductMarketBindingRegistry(replay.controller.config.product_market_bindings),
        reference_epics=tuple(references.values()),
        candle_history_service=CandleHistoryService(
            market_candle_repository=replay.candles, now_provider=replay.now,
            cache_root_provider=lambda: tmp_path,
        ),
    )
    now = replay.now()
    header = win.account_header._snapshot
    provenance = DataProvenance("ig-lightstreamer", now, now, "offline", Availability.READY)
    runtime = win._trading_runtime
    assert runtime.publish_account_header(replace(
        header, account_balance=Amount(D("10000"), "EUR", provenance),
        available_funds=Amount(D("10000"), "EUR", provenance),
        account_profit_loss=Amount(D(0), "EUR", provenance),
    ))
    win.account_header.set_accounts((Account("OFFLINE", "Exemple", "CFD", "EUR"),), "OFFLINE")
    win._trading_controller._timer.stop()
    # Read the same market data as the Plans service, with a deterministic clock.
    class Clock:
        @staticmethod
        def now(tz):
            return replay.now().astimezone(tz)

    monkeypatch.setattr(trading_workspace_binding, "datetime", Clock)
    desk.ticket._now = replay.now
    epics = tuple(references.values())
    win._trading_binding.set_followed(epics)
    win.router.set_followed_product_epics(epics)
    catalogue = win.router._catalogue_snapshot
    products = {p.epic: p for p in catalogue.rows}
    rows = []
    for i, (market, epic) in enumerate(references.items()):
        bid = D({
            "US_TECH_100": "26160.4", "SPOT_GOLD": "3682.7", "FRANCE_40": "8053.1",
            "GERMANY_40": "22192.6", "US_CRUDE": "7719.2",
        }[market.value])
        offer = bid + 1
        product = products[epic]
        if market.value == "FRANCE_40":
            # Use the manual pilot's actual specification for this separate desktop fixture.
            product = replace(product, min_size=D("0.5"), cfd_terms=replace(
                product.cfd_terms, minimum_size=D("0.5"),
            ))
        rows.append(replace(
            product, name=NAMES[market.value], bid=bid, offer=offer,
            provenance=provenance, percent_change=D(("0.29", "-0.81", "0.66", "0.13", "1.33")[i]),
        ))
        _price(replay, epic, bid)
        for j in range(75):
            sign = 1 if i % 2 == 0 else -1
            close = bid + sign * (D(j - 74) * D(".15") + D(j % 7 - 4) * D(".45"))
            minute = now - timedelta(minutes=75 - j)
            bar = (close - D(".2"), close + D(".5"), close - D(".7"), close)
            win.router.apply_chart_update(_push(candles, epic, minute, bar))
    assert runtime.publish_catalogue(replace(catalogue, rows=tuple(rows)))
    app.processEvents()
    win._trading_binding._render()
    replay.start()
    assert desk.list_scope.currentIndex() == 0
    assert desk.selection.epic == epics[0]
    desk.chart_page._flush_chart_update()
    app.processEvents()
    try:
        yield replay, rows
    finally:
        desk.ticket.discard()
        replay.close()
        app.processEvents()


def test_daily_layout_keyboard_and_actual_retry_with_zero_automatic_budget(desktop):
    replay, rows = desktop
    win = replay.window
    desk = win.daily
    table = desk.followed_table
    assert win.width() == 1280 and win.height() == 1024
    if os.getenv("QT_SCALE_FACTOR") == "1.25":
        assert win.devicePixelRatioF() >= 1.25
    assert len(rows) == table.model().rowCount() == 5
    assert table.rowViewportPosition(4) + table.rowHeight(4) <= table.viewport().height()
    assert desk.chart_page.market_list.isHidden()
    assert desk.plans.analyze.isVisible()
    for control in (desk.plans.analyze, desk.favourite, desk.list_filter, desk.details):
        assert win.rect().contains(control.mapTo(win, control.rect().bottomRight()))
    assert win.account_header.account_combo.currentText().count("OFFLINE") == 0
    assert "+" in __version__ and f"TradingIG v{__version__} " in win.windowTitle()
    assert desk.split.widget(0).horizontalScrollBar().maximum() == 0
    assert desk.split.widget(0).verticalScrollBar().maximum() == 0
    assert all(len(s.horizon("M5").candles) >= 14 for s in replay.controller.snapshots.values())
    capture(win, "espace")
    replay.fault = "web"
    replay.click()
    assert len(replay.calls) == 1
    assert desk.plans.analyze.isEnabled() and "Relancer" in desk.plans.analyze.text()
    assert len(replay.controller.plans) == 5
    capture(win, "echec-favoris")
    replay.fault = ""
    replay.click()
    assert [step[0] for step in replay.calls] == ["web", "web", "synthesis"]
    assert replay.controller.analysis and len(replay.controller.analysis.plans) == 5
    assert replay.controller._allowance.remaining == 0
    assert replay.controller.config.trading_preferences.ai_daily_limit == 0
    capture(win, "relance")
    win.resize(960, 680)
    win.sidebar.set_collapsed(True)
    QtWidgets.QApplication.processEvents()
    for control in (desk.add_market_button, desk.plans.analyze, desk.favourite, desk.list_filter):
        assert not control.visibleRegion().isEmpty()
        assert win.rect().contains(control.mapTo(win, control.rect().bottomRight()))
    capture(win, "petite-fenetre")
    win.set_locale("en_US")
    assert desk.details.tabText(1) == "Order ticket"
    assert win.sidebar._buttons["orders"].toolTip() == "Working orders"
    assert desk.selection.epic == rows[0].epic


def test_catalogue_preview_is_not_a_subscription_and_long_list_scrolls(desktop):
    replay, rows = desktop
    win, desk = replay.window, replay.window.daily
    catalogue = win.router._catalogue_snapshot
    extra = tuple(replace(rows[0], name=f"Essai {n}", epic=f"TEST.{n}") for n in range(28))
    win.router.set_catalogue_snapshot(replace(catalogue, rows=(*rows, *extra)))
    changes = []
    win.router.followed_product_epics_changed.connect(changes.append)
    desk.add_market_button.click()
    scanner = win.stack.currentWidget()
    scanner.query.setText("TEST.10")
    assert scanner.proxy.rowCount() == 1
    scanner.table.selectRow(0)
    QtWidgets.QApplication.processEvents()
    point = scanner.table.visualRect(scanner.proxy.index(0, 0)).center()
    QtTest.QTest.mouseClick(scanner.table.viewport(), QtCore.Qt.LeftButton, pos=point)
    QtTest.QTest.mouseDClick(scanner.table.viewport(), QtCore.Qt.LeftButton, pos=point)
    assert win.stack.currentWidget() is desk
    assert desk.selection.epic == "TEST.10" and not changes
    assert "TEST.10" not in win.router._followed_product_epics
    desk.favourite.click()
    assert len(changes) == 1 and changes[0][-1] == "TEST.10"
    win._trading_binding.set_followed(tuple(row.epic for row in (*rows, *extra)))
    win._trading_binding._render()
    QtWidgets.QApplication.processEvents()
    assert desk.followed_table.model().rowCount() == 33
    assert desk.followed_table.verticalScrollBar().maximum() > 0
    assert desk.selection.epic == "TEST.10"
    assert not replay.calls


def test_focused_contract_survives_sort_delayed_result_and_dirty_cancel(desktop, monkeypatch):
    replay, rows = desktop
    win = replay.window
    desk = win.daily
    table = desk.followed_table
    original = win.router._catalogue_snapshot
    for i in (0, 3, 1):
        table.selectRow(i)
        assert desk.selection.epic == desk.chart_page._selected_epic == rows[i].epic
        assert desk.ticket._row.epic == rows[i].epic
    selected = desk.selection
    later = replace(original, generation_id=0, rows=(replace(rows[1], bid=D(1)),))
    win._on_catalogue(later)
    win._on_catalogue(replace(
        later, generation_id=original.generation_id,
        generated_at_utc=original.generated_at_utc - timedelta(seconds=1),
    ))
    assert desk.ticket._row.bid == rows[1].bid
    updates = desk.chart_page._chart_updates[selected.epic]
    latest = updates[-1]
    win.router.apply_chart_update(ChartCandleUpdate(
        selected.epic, "1MINUTE", latest.timestamp_ms - 60_000, 1, 1, 1, 1, end_of_candle=True,
    ))
    assert updates[-1] == latest
    desk._sort_by(1)
    ordered = [r.key for r in desk._followed_model.rows]
    win.router.set_catalogue_snapshot(replace(
        original, rows=tuple(replace(r, bid=r.bid + D(".1")) for r in reversed(rows)),
    ))
    assert [r.key for r in desk._followed_model.rows] == ordered
    assert desk.selection == selected
    desk.details.setCurrentWidget(desk.ticket)
    desk.ticket.prepare_ticket.click()
    desk.ticket.stop.setText("30")
    desk.ticket.stop.textEdited.emit("30")
    assert desk.ticket.dirty
    decisions = []
    def cancel(*args):
        decisions.append(args[-1])
        return QtWidgets.QMessageBox.Cancel

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", cancel)
    table.selectRow(ordered.index(rows[0].epic))
    assert decisions == [QtWidgets.QMessageBox.Cancel]
    assert desk.selection == selected and desk.ticket.stop.text() == "30"
    assert table.currentIndex().data(QtCore.Qt.UserRole) == selected.epic
    changed = tuple(replace(r, expiry="MAR-27") if r.epic == selected.epic else r for r in rows)
    win.router.set_catalogue_snapshot(replace(original, rows=changed))
    assert desk.ticket._suspended and desk.ticket.dirty and not desk.ticket._can_mutate()
    win.router.set_catalogue_snapshot(original)
    assert not desk.ticket._suspended and desk.ticket.stop.text() == "30"
    win._on_account_header(replace(
        win.account_header._snapshot, generation_id=2, ig_rest_status="disconnected",
        account_id=None,
    ))
    assert not desk.ticket.dirty and not desk.ticket._can_mutate()
    assert desk.ticket._row is None and not desk.plans.rows
    win._on_catalogue(original)
    assert desk.ticket._row is None
    assert not replay.calls


def test_alternate_contract_and_underlying_never_autoselect_derivative(desktop):
    replay, rows = desktop
    win, desk = replay.window, replay.window.daily
    second = replace(rows[0], epic="IX.D.NASDAQ.IEN.IP", name="US Tech 100 (1 $)")
    win.router.set_catalogue_snapshot(replace(win.router._catalogue_snapshot, rows=(*rows, second)))
    assert desk.open_product(second)
    assert desk.selection.market == "US_TECH_100"
    assert desk.ticket._row.epic == desk.chart_page._selected_epic == second.epic
    assert desk.plans._market == "US_TECH_100"
    assert desk.open_market("US_TECH_100")
    assert not desk.selection.epic and desk.ticket._row is None
    assert desk.chart_page._selected_epic == rows[0].epic
    assert desk.favourite.text() == "Choisir un contrat"
    assert not replay.calls


def test_scanner_block_and_ticket_keep_separate_meanings(desktop, monkeypatch):
    from trading_ig_assistant.app.projections.workspace_scanner_readiness import ScannerReadiness
    from trading_ig_assistant.domain.analysis import SignalSide
    from trading_ig_assistant.services.manual_demo_execution import DemoQuote
    from trading_ig_assistant.ui.pages import trading_workspace_presenter as presenter

    replay, rows = desktop
    win = replay.window
    desk = win.daily
    table = desk.followed_table
    table.setFocus()
    QtTest.QTest.keyClick(table, QtCore.Qt.Key_Down)
    assert desk.selection.epic == rows[1].epic == "IX.D.CAC.IMF.IP"
    assert desk.plans._market == "FRANCE_40"
    result = ScannerReadiness(
        "France 40", "restricted", None, 75, 24, side=SignalSide.BUY,
        ranking_score=D("67.65"), execution_cost_percent=D("39.96"),
        reference_epic=rows[1].epic,
    )
    monkeypatch.setattr(presenter, "project_scanner_readiness", lambda *a, **k: (result,))
    win._trading_binding._render()
    assert "67,65 < 75,00" in table.model().index(1, 6).data()
    assert "seuil 75,00" in desk.scanner_info.toPlainText()
    assert "39,96 %" in desk.scanner_info.toPlainText()
    assert not desk.proposals.isEnabled()
    desk.list_filter.setCurrentIndex(2)
    assert table.model().rowCount() == 0
    desk.list_filter.setCurrentIndex(0)
    desk.chart_page._flush_chart_update()
    capture(win, "scanner-bloque")
    now = replay.now()
    desk.set_pilot_quote(DemoQuote(rows[1].bid, rows[1].offer, now, now), 1)
    ticket = desk.ticket
    desk.details.setCurrentWidget(ticket)
    assert not ticket._draft and not ticket.buy.isChecked()
    ticket.prepare_ticket.click()
    ticket.buy.click()
    ticket.stop.setText("30")
    ticket.limit.setText("60")
    assert "15,00 EUR" in ticket.outcome.text() and "30,00 EUR" in ticket.outcome.text()
    assert desk.summary.isVisible() and "France 40" in desk.summary.text()
    assert not ticket.review.isVisible() and not ticket._can_mutate() and not replay.calls
    capture(win, "ticket-integre")


def test_ticks_do_not_queue_a_full_favourites_redraw_before_each_navigation(desktop, monkeypatch):
    replay, rows = desktop
    app = QtWidgets.QApplication.instance()
    window = replay.window
    runtime = window._trading_runtime
    desk = window.daily
    original = desk._render_list
    rendered = []
    selected = desk.selection
    row = next(item for item in rows if item.epic == selected.epic)

    def render():
        rendered.append(True)
        original()

    monkeypatch.setattr(desk, "_render_list", render)
    now = replay.now()
    for i in range(100):
        quote = Quote(
            row.epic, 1000 + i, 1001 + i, timestamp_ms=int(now.timestamp() * 1000),
            raw={"DELAY": "0", "DLG_FLAG": "DEAL "},
        )
        assert runtime.publish_live_catalogue_quote(
            generation_id=runtime.generation_id, quote=quote, received_at_utc=now,
        )
    assert desk._products[row.epic].bid == 1099
    assert desk.ticket._row.bid == 1099
    assert len(rendered) <= 1
    window.sidebar._buttons["positions"].click()
    assert window.router.current_key == "positions"
    QtTest.QTest.qWait(100)
    app.processEvents()
    window.sidebar._buttons["dashboard"].click()
    assert desk.selection == selected
    assert desk._products[row.epic].bid == 1099
    assert not replay.calls
