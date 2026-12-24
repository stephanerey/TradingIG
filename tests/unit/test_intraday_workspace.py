"""Offline Qt replay of the passive Intraday tab and the original streaming hooks."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore, QtWidgets
from test_demo_decision_path import FRANCE, GOLD, IEN, NOW, OIL, opinion, replay
from test_scanner_exact_cfd import ACCOUNT, Clock

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.intraday_monitor import IntradayMonitor
from trading_ig_assistant.app.qt_market_stream_controller import CatalogueMarketStreamController
from trading_ig_assistant.domain.market_data import (
    ChartCandleUpdate,
    ChartPriceBasis,
    Quote,
    opaque_ig_account_ref,
)
from trading_ig_assistant.services.price_minute_archive import decode_demo_price
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.daily_workspace import DailyWorkspace
from trading_ig_assistant.ui.pages.order_ticket import OrderTicket
from trading_ig_assistant.ui.pages.watchlist_page import WatchlistPage
from trading_ig_assistant.ui.shell import intraday_binding as intraday
from trading_ig_assistant.ui.shell import trading_workspace_binding as binding
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager


class Monitor:
    """Value recorder. Does not expose a transmission function."""

    def __init__(self):
        self.events = []
        self.rows = ()

    def scope(self, *args):
        self.rows = ()
        self.events.append(("scope", *args))

    def quote(self, *args):
        self.events.append(("quote", *args))

    def context(self, *args):
        self.events.append(("context", *args))

    def pulse(self, now):
        self.events.append(("pulse", now))

    def minute(self, bar):
        self.events.append(("minute", bar))

    def price(self, price):
        self.events.append(("price", price))

    def controls_unavailable(self, *args):
        self.events.append(("suspend", *args))

    def snapshot(self):
        return self.rows

    def close(self):
        self.events.append(("closed",))


def setup(run, monkeypatch, plans=None, monitor=None):
    monkeypatch.setattr(binding, "datetime", Clock)
    monkeypatch.setattr(intraday, "datetime", Clock)
    language = LanguageManager("fr_FR")
    desk = DailyWorkspace(language, run.config)
    desk.setObjectName("AppShell")
    desk.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    desk.resize(1090, 715)
    page = WatchlistPage(language, "DEMO", now_provider=lambda: NOW)
    desk.install_chart(page)
    desk.install_ticket(OrderTicket(language, now=lambda: NOW))
    desk.split.setSizes([625, 465])
    desk.set_session(run.runtime.read_account_header())
    desk.set_catalogue(run.runtime.read_catalogue())
    monitor = monitor or Monitor()
    observer = intraday.IntradayBinding(
        desk,
        monitor,
        run.runtime,
        run.config,
        run.controller.demo_guard,
        plans,
    )
    observer._timer.stop()
    presenter = binding.TradingWorkspaceBinding(
        desk,
        run.controller,
        run.runtime,
        run.config,
        language,
        watch=None,
        save=lambda _: None,
    )
    presenter.set_followed((run.row.reference_epic,))
    presenter._render()
    observer.refresh()
    assert observer._epics == (run.row.reference_epic,)
    return desk, monitor, observer, presenter


def chart(epic):
    return ChartCandleUpdate(
        epic,
        "1MINUTE",
        int((NOW - timedelta(minutes=1)).timestamp() * 1000),
        end_of_candle=True,
        raw={
            f"{side}_{key}": str(amount + spread)
            for side, spread in (("BID", 0), ("OFR", 2))
            for key, amount in (("OPEN", 8000), ("HIGH", 8010), ("LOW", 7995), ("CLOSE", 8008))
        },
    )


def test_workspace_local_only_and_rendered_history_label(tmp_path, monkeypatch):
    run = replay(tmp_path, monkeypatch, epic=FRANCE)
    old_palette, old_sheet = run.app.palette(), run.app.styleSheet()
    ThemeManager().apply(run.app)
    desk, monitor, observer, presenter = setup(
        run, monkeypatch, monitor=IntradayMonitor(None, clock=lambda: NOW)
    )
    try:
        assert desk.selection.epic == FRANCE
        assert run.review().assessment.confirmations == ("Deux clôtures M1",)
        assert "Même signal sur deux clôtures M1" in desk.scanner_info.toPlainText()
        page = desk.chart_page
        page.set_scanner_status(
            generation_id=run.runtime.generation_id, rest_status="connected", stream_status="live"
        )
        page.set_scanner_snapshot(run.runtime.read_scanner())
        page.chart.resolution_combo.setCurrentIndex(page.chart.resolution_combo.findData(60))
        basis = page.chart.price_basis_combo
        basis.setCurrentIndex(basis.findData(ChartPriceBasis.BID))
        for i in range(31):
            c = chart(FRANCE)
            price = Decimal(8000) + Decimal(i) / 2
            values = {
                f"BID_{key}": str(price + offset)
                for key, offset in (("OPEN", 0), ("HIGH", 4), ("LOW", -4), ("CLOSE", 0))
            }
            page.apply_chart_update(
                replace(
                    c,
                    timestamp_ms=c.timestamp_ms - (29 - i) * 60000,
                    raw=values,
                    end_of_candle=i < 30,
                )
            )
        page._flush_chart_update()

        # The identical fictitious ramp is observed for 590 minutes on the
        # study calendar. No synthetic decisions, levels, quotes from other
        # contracts or broker capabilities are passed to the monitor.
        start = NOW.replace(day=21, hour=0, minute=10)
        for i in range(590):
            stamp = start + timedelta(minutes=i)
            price = Decimal(8000) + Decimal(i - 560) / 2
            ask = price + Decimal("0.9")
            values = {
                f"{side}_{key}": str(base + offset)
                for side, base in (("BID", price), ("OFR", ask))
                for key, offset in (("OPEN", 0), ("HIGH", 4), ("LOW", -4), ("CLOSE", 0))
            }
            received = stamp + timedelta(minutes=1)
            observer.observe(
                replace(c, raw=values, timestamp_ms=int(stamp.timestamp() * 1000)),
                received,
            )
            at = received + timedelta(milliseconds=500)
            value = Quote(
                FRANCE,
                float(price),
                float(ask),
                timestamp_ms=int(at.timestamp() * 1000),
                raw={"CURRENCY0": "EUR", "DELAY": "0"},
            )
            assert run.runtime.publish_live_catalogue_quote(
                generation_id=run.runtime.generation_id,
                quote=value,
                received_at_utc=at,
            )
            observer.observe(value, at)
        monitor._queue.join()
        (row,) = monitor.snapshot()
        assert row.epic == FRANCE and row.side == "Achat"
        assert "34 min" in row.duration and "12:26" in row.duration
        assert "90 min 136" in row.detail and "180 min 46" in row.detail
        assert "7998,40" in row.detail and "7974,50" in row.detail and "8042,00" in row.detail
        monkeypatch.setattr(intraday, "datetime", SimpleNamespace(now=lambda tz=None: at))
        desk.details.setCurrentWidget(desk.intraday)
        desk.show()
        observer.refresh()
        run.app.processEvents()
        assert desk.details.currentWidget() is desk.intraday
        assert "Intraday simulé" in desk.summary.text()
        assert desk.details.tabText(desk.details.currentIndex()) == "Intraday simulé"
        assert not desk.intraday.findChildren(QtWidgets.QAbstractButton)
        assert desk.details.indexOf(desk.intraday) == 2
        assert all(w.isVisible() and w.text() for w in desk.intraday._values)
        assert desk.intraday._values[0].text() == row.price
        assert desk.intraday._detail.text() == row.detail
        assert not run.captured and not run.broker.writes
        if proof := os.getenv("TRADINGIG_INTRADAY_PROOF"):
            assert desk.grab().save(proof)
        # Exact identity and the current account prevail over any cached result.
        desk.select(replace(desk.selection, epic="IX.D.NASDAQ.IFD.IP"))
        assert desk.details.currentWidget() is desk.intraday
        assert "hors étude" in desk.intraday._direction.text()
        assert all(not w.text() for w in desk.intraday._values)
        run.config.set_followed_epics(IGEnvironment.DEMO, ACCOUNT, ())
        observer.refresh()
        assert not monitor.snapshot()
    finally:
        observer.close()
        desk.close()
        run.app.setStyleSheet(old_sheet)
        run.app.setPalette(old_palette)


@pytest.mark.parametrize("epic", (GOLD, FRANCE, IEN, OIL))
def test_exact_already_received_observations(tmp_path, monkeypatch, epic):
    run = replay(tmp_path, monkeypatch, epic=epic)
    desk, monitor, observer, presenter = setup(run, monkeypatch)
    gen = run.runtime.generation_id
    clock = [NOW]
    archived = []
    stream = CatalogueMarketStreamController(
        run.runtime,
        now_provider=lambda: clock[0],
        demo_price_recorder=archived.append,
    )
    stream.intraday_observation.connect(observer.observe)
    connection = run.runtime.active_ig_connection
    stream._stream_connection = connection
    stream._stream_session = object()
    stream._stream_account_id = ACCOUNT
    stream._epics = stream._chart_epics = stream._tracked_epics = (epic,)
    monkeypatch.setattr(stream, "_current_stream", lambda v: v == gen)
    try:
        value = Quote(
            epic,
            8014.5,
            8015.4,
            timestamp_ms=int(NOW.timestamp() * 1000),
            raw={"CURRENCY0": "USD" if epic in (GOLD, IEN) else "EUR", "DELAY": "0"},
        )
        stream._on_quote(gen, value)
        assert monitor.events[-1][0:2] == ("quote", epic)
        assert monitor.events[-1][-1].received_at_utc == NOW
        assert not archived
        if epic in (IEN, OIL):
            stream._on_chart(gen, chart(epic))
            assert not any(e[0] == "minute" for e in monitor.events)
            for i in (1, 2):
                clock[0] = NOW + timedelta(minutes=i)
                stream._on_quote(gen, replace(value, timestamp_ms=int(clock[0].timestamp() * 1000)))
            assert len(archived) == 1
            assert monitor.events[-1] == ("price", archived[0])
            assert decode_demo_price(archived[0]).available == clock[0]
        else:
            c = chart(epic)
            stream._on_chart(gen, replace(c, end_of_candle=False))
            stream._on_chart(gen, replace(c, raw={"BID_CLOSE": "8008"}))
            stream._on_chart(gen, c)
            observer.observe(c, NOW + timedelta(minutes=1))
            (bar,) = [e[1] for e in monitor.events if e[0] == "minute"]
            assert bar.available == NOW
            assert (bar.bid.close, bar.ask.close) == (Decimal("8008"), Decimal("8010"))
            assert not archived

        # No waiting on a busy connected worker. Keep the two-sided exit feed.
        guard = observer._guard
        observer._guard = SimpleNamespace(lock=SimpleNamespace(acquire=lambda blocking: False))
        current = replace(value, timestamp_ms=int(clock[0].timestamp() * 1000))
        observer.observe(current, clock[0])
        assert monitor.events[-2] == ("suspend", epic, clock[0])
        assert monitor.events[-1][0:2] == ("quote", epic)
        observer._guard = guard
        observer.observe(current, clock[0])
        assert monitor.events[-2][0] == "context"
        observer.account_changed(
            replace(run.runtime.read_account_header(), ig_stream_status="offline")
        )
        assert monitor.events[-1][0:3] == ("scope", None, ())
        observer.observe(current, clock[0])
        assert monitor.events[-1][0:2] == ("quote", epic)
        connection.environment = IGEnvironment.LIVE
        observer.observe(value, clock[0])
        assert monitor.events[-1][0:3] == ("scope", None, ())
        assert not run.broker.writes and not run.captured
    finally:
        observer.close()
        desk.close()
        assert monitor.events[-1] == ("closed",)


def test_observation_worker_end_to_end_and_context_availability(tmp_path, monkeypatch):
    # Feed the actual local worker without a real DB path. The historical prices
    # are synthetic and generated one minute at a time in reception order.
    run = replay(tmp_path, monkeypatch, epic=FRANCE)
    monitor = IntradayMonitor(None, clock=lambda: NOW)
    desk, _, observer, presenter = setup(run, monkeypatch, monitor=monitor)
    try:
        start = NOW.replace(day=19, hour=7)
        c = chart(FRANCE)
        for i in range(360):
            stamp = start + timedelta(minutes=i)
            bar = replace(c, timestamp_ms=int(stamp.timestamp() * 1000))
            observer.observe(bar, stamp + timedelta(minutes=1))
        monitor._queue.join()
        (row,) = monitor.snapshot()
        assert row.epic == FRANCE
        assert "24/24" in row.detail
        desk.details.setCurrentWidget(desk.intraday)
        observer._display()
        assert desk.intraday._detail.text() == row.detail
        assert "90 min" in row.detail and "180 min" in row.detail
        assert not run.captured and not run.broker.writes
    finally:
        observer.close()
        desk.close()


def test_no_future_advice_no_repeated_context(tmp_path, monkeypatch):
    run = replay(tmp_path, monkeypatch)
    future = NOW + timedelta(seconds=2)
    note = replace(opinion(run, 1), received_at_utc=future)
    plans = SimpleNamespace(advice_issue="QUOTA", decision_advice=(note,))
    desk, monitor, observer, presenter = setup(run, monkeypatch, plans)
    try:
        assert monitor.events[0] == ("scope", opaque_ig_account_ref(ACCOUNT), (IEN,), NOW)
        assert monitor.events[1][-2].epic == IEN
        assert monitor.events[-1][0:5] == ("context", IEN, None, (), "QUOTA")
        conn = run.runtime.active_ig_connection
        observer._controls(IEN, conn, future)
        assert monitor.events[-1][2] == note
        n = len(monitor.events)
        for offset in range(1, 50):
            observer._controls(IEN, conn, future + timedelta(seconds=offset))
        assert len(monitor.events) == n
        observer._controls(IEN, conn, NOW + timedelta(minutes=1))
        assert len(monitor.events) == n + 1

        # No tick in the next minute. Advance once without polling or backdating.
        next_minute = NOW + timedelta(minutes=1)
        monkeypatch.setattr(Clock, "now", lambda tz=None: next_minute)
        observer.refresh()
        observer.refresh()
        assert [e for e in monitor.events if e[0] == "pulse"] == [("pulse", next_minute)]
        assert not run.broker.writes and not run.captured
    finally:
        observer.close()
        desk.close()


def test_main_window_v2_installs_and_closes_observer(tmp_path):
    from trading_ig_assistant.app.config import AppConfig
    from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
    from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
    from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
    from trading_ig_assistant.persistence.repositories import JournalEventRepository
    from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    runtime = TradingRuntime()
    store = SQLiteStore(tmp_path / "offline.sqlite")
    store.initialize()
    trader = TradingWorkspaceController(runtime, JournalEventRepository(store))
    trader._timer.stop()
    feed = CatalogueMarketStreamController(runtime)
    recorder = Monitor()
    shell = MainWindowV2(
        config=AppConfig(),
        config_path=tmp_path / "offline.json",
        facade=RuntimeUIFacade(runtime),
        market_stream_controller=feed,
        trading_runtime=runtime,
        trading_controller=trader,
        intraday_monitor=recorder,
    )
    try:
        assert feed.receivers(feed.intraday_observation) == 1
        view = shell.daily.intraday
        shell.daily.details.setCurrentWidget(view)
        shell._intraday.refresh()
        assert "CFD DÉMO" in view._direction.text()
        assert not trader._manual_tool_open and not recorder.events
        assert shell.minimumSizeHint().width() <= 1366
        assert shell.minimumSizeHint().height() <= 768
    finally:
        shell.close()
        shell.deleteLater()
        app.sendPostedEvents(shell, QtCore.QEvent.DeferredDelete)
    assert recorder.events == [("closed",)]
