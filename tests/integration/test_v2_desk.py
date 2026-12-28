"""Même composition Qt, synthèse et adaptateur IG que le bureau. Aucun réseau."""

import json
import os
import socket
import time
from contextlib import nullcontext
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_v2_delivery as wire
from PyQt5 import QtGui, QtWidgets
from test_market_plans_cycle import wait_until
from test_v2_analysis import Review, _prepare, _prices

from tests.fixtures.v2_france import NOW
from trading_ig_assistant.adapters.ig_manual_demo import IGManualDemoAdapter
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_data import ChartCandleUpdate
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.session_history import Bar
from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow
from trading_ig_assistant.ui.shell.decision_v2 import DecisionBinding
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager
from trading_ig_assistant.v2.dealing import Mode


@pytest.mark.parametrize("fixed", [False, True])
def test_desktop_v2(tmp_path, monkeypatch, fixed):
    from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

    assert MainWindowV2

    def forbidden(*args, **kw):
        raise AssertionError("Tout accès réseau est interdit")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    folder = os.getenv("TRADINGIG_PROOF_V2")
    if os.name == "nt" and folder:
        for name in ("segoeui.ttf", "segoeuib.ttf", "seguisym.ttf"):
            QtGui.QFontDatabase.addApplicationFont(str(Path(os.environ["Windir"]) / "Fonts" / name))
        app.setFont(QtGui.QFont("Segoe UI", 10))
    ThemeManager().apply(app)
    replay = Review(
        tmp_path / "data.sqlite", desktop=True, limit=10, automatic=True, account=wire.ACCOUNT
    )
    win = replay.window
    win.resize(1450, 980)
    c = replay.controller
    epics = _prepare(replay)
    _prices(replay, epics)
    epic = epics["FRANCE_40"]
    monkeypatch.setattr(wire, "EPIC", epic)
    http = wire.Http()
    ig = IGManualDemoAdapter(wire._rest(http), wire.ACCOUNT)
    contract = ig.for_manual_cfd(epic, currency="EUR").cfd_contract
    stamp = DataProvenance("ig-lightstreamer", NOW, NOW, "offline", Availability.READY)
    names = ("France 40", "Allemagne 40", "US Tech 100", "Or Spot", "Pétrole US")
    rows = tuple(
        replace(x, provenance=stamp, name=name, cfd_terms=contract if x.epic == epic else None)
        for x, name in zip(c.catalogue, names, strict=True)
    )
    cat = CatalogueVM(1, None, rows, Availability.READY, NOW)
    conn = SimpleNamespace(current_account_id=wire.ACCOUNT, environment=IGEnvironment.DEMO)

    def header():
        dt = replay.now()
        a = Amount(D("3200"), "EUR", replace(stamp, observed_at_utc=dt, received_at_utc=dt))
        return AccountHeaderVM(
            1,
            wire.ACCOUNT,
            "demo",
            "CFD",
            "read_only",
            a,
            a,
            None,
            None,
            None,
            0,
            "connected",
            "live",
            "configured",
            dt,
            account_balance=a,
            account_profit_loss=replace(a, value=D(0)),
        )

    prices = {x.epic: (x.bid, x.offer) for x in rows}

    def quote(generation, connection, key, native):
        assert generation == 1 and connection is conn
        return DemoQuote(*prices[key], replay.now(), replay.now())

    port = SimpleNamespace(
        read_catalogue=lambda: cat,
        read_account_header=header,
        manual_demo_session=lambda *_: nullcontext(ig),
        read_manual_cfd_quote=quote,
        active_ig_connection=conn,
        generation_id=1,
    )
    w = win.daily
    win._config.trading_preferences = win._config.trading_preferences.with_account(
        "demo",
        wire.ACCOUNT,
        AccountTradingPreferences(mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",)),
    )
    win.account_header.set_accounts((Account(wire.ACCOUNT, "Exemple", "CFD", "EUR"),), wire.ACCOUNT)
    win.account_header.set_connection_controls_available(True)
    win.account_header.set_snapshot(header())
    w.set_session(header())
    w.set_catalogue(cat)
    w.set_market(
        followed=tuple(
            FollowedMarketRow(x.epic, x.name, market=k) for k, x in zip(epics, rows, strict=True)
        )
    )
    w.list_scope.setCurrentIndex(0)
    w.select(w._contract(epic))
    bridge = win.decisions = DecisionBinding(win, tmp_path / "v2", replay.journal)
    bridge._timer.stop()
    bridge.service.runtime = port
    bridge.service.clock = replay.now
    win._trading_binding._timer.stop()
    win._trading_binding._mark_timer.stop()
    bridge.service.manual.clock = replay.now
    for b in c.seance._loaded[epic].bars:
        if b.minutes != 1:
            continue
        raw = {
            f"{side}_{key}": str(v + shift)
            for side, shift in (("BID", 0), ("OFR", D("1.50")))
            for key, v in zip(
                ("OPEN", "HIGH", "LOW", "CLOSE"), (b.open, b.high, b.low, b.close), strict=True
            )
        }
        win.router.apply_chart_update(
            ChartCandleUpdate(
                epic, "1MINUTE", int(b.start.timestamp() * 1000), end_of_candle=True, raw=raw
            )
        )
    w.chart_page._flush_chart_update()
    timings = []

    def tick():
        bridge.poll()
        start = time.perf_counter()
        while not bridge.future.done():
            app.processEvents()
            assert time.perf_counter() - start < 5
        result = bridge.future.result()
        bridge.future = None
        assert result
        w.set_catalogue(
            replace(
                cat,
                rows=tuple(
                    replace(x, bid=prices[x.epic][0], offer=prices[x.epic][1]) for x in rows
                ),
            )
        )
        bridge.render(result)
        w._render_market()
        app.processEvents()
        timings.append(time.perf_counter() - start)

    def capture(name):
        if folder:
            out = Path(folder)
            out.mkdir(parents=True, exist_ok=True)
            assert win.grab().save(str(out / (name + ".png")))

    try:
        tick()
        assert bridge.service.desk.mode == Mode.OBSERVE
        assert not http.writes
        monkeypatch.setattr(
            QtWidgets.QMessageBox, "question", lambda *args: QtWidgets.QMessageBox.Yes
        )
        bridge.mode.setCurrentText(Mode.AUTO.value)
        bridge.apply.click()
        tick()
        assert bridge.service.desk.mode == Mode.OBSERVE and bridge.service.valid
        assert bridge.service.log.rows(bridge.scope, ["activation refusée"])
        assert bridge.settings["@readiness"].usable is None and not http.writes
        assert bridge.mode.currentText() == Mode.OBSERVE.value
        bridge.tabs.setCurrentIndex(0)
        proof = os.getenv("TRADINGIG_RECETTE_PROOF")
        if proof:
            bridge.tabs.setCurrentIndex(5)
            app.processEvents()
            assert win.grab().save(str(Path(proof) / "preparation.png"))
            bridge.tabs.setCurrentIndex(0)
        values = dict.fromkeys(bridge.inputs, "0")
        values.update(
            day_start="3200",
            week_start="3200",
            peak="3200",
            size_step="0.5",
            margin_per_unit="100",
            min_stop="4",
            min_limit="4",
            slippage="1",
            breakeven="",
            trail="",
        )
        bridge.instrument.setCurrentText(epic)
        for k, b in bridge.inputs.items():
            b.setText(values[k])
        if fixed:
            assert bridge.minimum_only.isEnabled()
            bridge.minimum_only.click()
            assert not bridge.inputs["size_step"].isEnabled()
            assert not bridge.verify_inputs.isEnabled()
        bridge.size_step_source.setText("Fiche IG fictive du 22/12/2026")
        bridge.capital_source.setText("Relevés fictifs et sommet depuis origine")
        assert bridge.verify_inputs.isEnabled()
        if fixed and folder:
            bridge.tabs.setCurrentIndex(3)
            bridge.minimum_only.setFocus()
            app.processEvents()
            capture("quantite-fixe")
            bridge.tabs.setCurrentIndex(0)
        bridge.verify_inputs.click()
        tick()
        assert bridge.settings["@readiness"].ready_contracts == (epic,)
        terms = bridge.service.preparation[epic].terms
        assert (terms.fixed_minimum is not None) is fixed
        if fixed:
            assert terms.size_step is None and terms.fixed_minimum == terms.min_size
        bridge.mode.setCurrentText(Mode.AUTO.value)
        bridge.apply.click()
        tick()
        assert bridge.service.desk.mode == Mode.AUTO, bridge.service.notice
        c._tick()
        wait_until(lambda: c._research is None)
        assert len(replay.calls) == 2
        from trading_ig_assistant.v2.health import api_cost

        # A duplicate dispatch notification must not count twice.
        c.openai_activity_received.emit(replace(c.openai_activity[0], status="started"))
        app.processEvents()
        tick()
        usage = bridge.service.health.events(bridge.scope_id, kinds=("api",))
        assert api_cost(usage) == (None, 0, 2)
        assert epic in bridge.cards, (c.status, bridge.status.text())
        assert "0/2" in bridge.panel.info.toPlainText(), (w.selection, bridge.cards)
        capture("espace-attente")
        feed = c.seance
        for i, (high, close) in enumerate([(8318, 8312), (8319, 8316), (8319, 8318)], 1):
            replay.elapsed = i * 300
            end = replay.now()
            bar = Bar(end - timedelta(minutes=5), end, 5, D(8311), D(high), D(8308), D(close))
            h = feed._loaded[epic]
            feed._loaded[epic] = replace(h, bars=(*h.bars, bar))
            prices[epic] = (D(close), D(close) + D("1.50"))
            tick()
            assert not http.writes
            if i == 2:
                tick()
                assert "1/2" in bridge.panel.info.toPlainText()
        assert "2/2" in bridge.panel.info.toPlainText()
        capture("espace-confirmation")
        replay.elapsed += 1
        prices[epic] = (D("8317.50"), D("8319"))
        tick()
        assert len(http.writes) == 1, (bridge.status.text(), bridge.panel.info.toPlainText())
        assert "protections confirmées" in bridge.panel.info.toPlainText()
        capture("espace-position")
        if folder:
            trace = {
                "origine": "Recette France 40 · données fictives · transports sans réseau",
                "favoris": list(epics),
                "requetes_gpt": [call[0] for call in replay.calls],
                "ouvertures_simulees": http.writes,
                "journal": list(reversed(bridge.service.log.rows(bridge.scope))),
            }
            (Path(folder) / "trace-france40.json").write_text(
                json.dumps(trace, default=str, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        # A new IG connection object cannot reuse the previous authority.
        bridge.mode.setCurrentText(Mode.AUTO.value)
        bridge.apply.click()
        assert bridge.commands[-1][0] in ("mode", "protection_only")
        conn = SimpleNamespace(current_account_id=wire.ACCOUNT, environment=IGEnvironment.DEMO)
        port.active_ig_connection = conn
        tick()
        assert bridge.service.desk.mode == Mode.OBSERVE
        assert "remplacée" in bridge.service.notice
        assert bridge.service.desk.ready and len(bridge.service.desk.pending) == 1
        bridge.stop.click()
        tick()
        assert bridge.service.desk.mode == Mode.OBSERVE
        assert len(http.writes) == 1
        page_ms = []
        for i in [1, 2, 3, 4, 0] * 3:
            start = time.perf_counter()
            bridge.tabs.setCurrentIndex(i)
            app.processEvents()
            page_ms.append(round((time.perf_counter() - start) * 1000, 1))
            assert w.body.currentWidget() is bridge.pages[i]
        print("Navigation Qt sur 15 changements en ms", page_ms)
        assert len(http.writes) == 1 and len(replay.calls) == 2
        win.router.open_page("settings")
        settings = win.stack.currentWidget()
        button = next(
            b
            for b in settings.findChildren(QtWidgets.QPushButton)
            if b.text() == "Profil de risque et protections V2"
        )
        button.click()
        assert bridge.tabs.currentIndex() == 3
        app.processEvents()
        capture("espace-risque")
        print("Cycle cinq favoris en ms, maximum", round(max(timings) * 1000, 1))
        print("Transports factices GPT", len(replay.calls), "ouverture IG", len(http.writes))
    finally:
        bridge.close()
        replay.close()
        app.processEvents()
