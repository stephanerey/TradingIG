"""Rejouer les rafales avec scripts/verify_daily_workspace.py --worker -s et ce chemin."""

import sys
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.domain.market_data import Quote

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests" / "integration"))
from test_daily_desktop import desktop  # noqa: E402,F401


def test_navigation_sous_flux(desktop):  # noqa: F811
    replay, rows = desktop
    window = replay.window
    runtime = window._trading_runtime
    app = QtWidgets.QApplication.instance()
    catalogue = window.router._catalogue_snapshot
    extra = tuple(
        replace(rows[0], name=f"Essai {k}", epic=f"TEST.{k}") for k in range(600)
    )
    assert runtime.publish_catalogue(replace(catalogue, rows=(*rows, *extra)))
    window.daily.add_market_button.click()
    app.processEvents()
    start_time = replay.now()

    def burst(index):
        row = rows[index % len(rows)]
        now = start_time + timedelta(milliseconds=index)
        value = Quote(
            row.epic, float(row.bid) + 0.01 * index, float(row.offer) + 0.01 * index,
            timestamp_ms=int(now.timestamp() * 1000), raw={"DELAY": "0", "DLG_FLAG": "DEAL "},
        )
        assert runtime.publish_live_catalogue_quote(
            generation_id=runtime.generation_id, quote=value, received_at_utc=now,
        )
        replay.controller.ingest_quote(value)

    def visit(key):
        start = time.perf_counter()
        window.sidebar._buttons[key].click()
        app.processEvents()
        assert window.router.current_key == key
        return round((time.perf_counter() - start) * 1000)

    keys = (
        "positions", "orders", "alerts", "macro", "history", "simulations",
        "settings", "diagnostics", "dashboard",
    )
    for _ in range(2):
        print("NAV", {key: visit(key) for key in keys})

    def measure(index, key):
        app.processEvents()
        for tick in range(index * 100, index * 100 + 100):
            QtCore.QTimer.singleShot(0, lambda tick=tick: burst(tick))
        delay = []

        def click():
            delay.append(round((time.perf_counter() - start) * 1000))
            window.sidebar._buttons[key].click()

        start = time.perf_counter()
        QtCore.QTimer.singleShot(0, click)
        app.processEvents()
        app.processEvents()
        print("burst 100 prices ->", key, delay, "ms",
              round((time.perf_counter() - start) * 1000), "ms including display")
        assert window.router.current_key == key

    for index, key in enumerate(("positions", "dashboard", "macro", "history", "dashboard")):
        measure(index, key)
    assert not replay.calls

