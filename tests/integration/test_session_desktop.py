"""Mount the new study in the existing desktop, using its read-only IG fixture."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

import pytest
from PyQt5 import QtWidgets
from test_daily_desktop import desktop  # noqa: F401
from test_market_plans_cycle import wait_until

from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.persistence.repositories import MarketCandleRepository, MarketCandleScope


@pytest.fixture(autouse=True)
def observed_time(monkeypatch):
    # The desktop's historical CHART fixture has its own clock. Record the synthetic
    # ingestion at the synthetic close, not at today's wall time in the test runner.
    append = MarketCandleRepository.append_closed

    def observed(repo, scope, candle, **kwargs):
        kwargs.setdefault(
            "ingested_at_utc", candle.timestamp + timedelta(seconds=scope.resolution_seconds)
        )
        return append(repo, scope, candle, **kwargs)

    monkeypatch.setattr(MarketCandleRepository, "append_closed", observed)


class NoIG:
    def request(self, *args, **kwargs):
        raise AssertionError("Aucune requête au courtier n'est attendue")


def test_session_on_all_favourites_with_read_only_runtime(desktop):  # noqa: F811
    replay, rows = desktop
    app = QtWidgets.QApplication.instance()
    runtime = replay.window._trading_runtime
    c = replay.controller
    now = replay.now()
    prefs = c.config.trading_preferences
    runtime.replace_ig_connection_for_legacy_migration(
        ActiveIGConnection(
            IGEnvironment.DEMO,
            "OFFLINE",
            [Account("OFFLINE", "Exemple", "CFD", "EUR")],
            IGRestAdapter(environment=IGEnvironment.DEMO, read_only=True, http_client=NoIG()),
        )
    )
    for row in rows:

        def add(minutes, time, high, base=row.bid, epic=row.epic):
            scope = MarketCandleScope(
                "demo", c._session[2], epic, ChartPriceBasis.BID, resolution_seconds=minutes * 60
            )
            replay.candles.append_closed(
                scope,
                Candle(time, base - 5, base + high, base - 6, base - 4),
                ingested_at_utc=time + timedelta(minutes=minutes),
            )

        for days in (1, 2, 3, 6, 7):
            add(60, (now - timedelta(days=days)).replace(minute=0), 4 if days == 1 else 35)
        for minutes in range(76, 86):
            add(1, now - timedelta(minutes=minutes), 2)
    replay.window._trading_binding._render()
    feed = c.seance
    wait_until(lambda: set(feed.views) == set(c.followed))
    assert len(feed.views) == 5
    for key, v in feed.views.items():
        h = v.data.history
        assert h.epic == key and h.counts["M5"] >= 15, (h.epic, h.counts, h.issues, v.data.issue)
    c._publish()
    replay.window._trading_binding._render()
    app.processEvents()
    desk = replay.window.daily
    index = next(i for i, row in enumerate(rows) if row.epic == "IX.D.CAC.IMF.IP")
    desk.followed_table.setCurrentIndex(desk.followed_table.model().index(index, 0))
    app.processEvents()
    assert desk.selection.epic == "IX.D.CAC.IMF.IP"
    assert desk.plans.session_feed is feed
    assert desk._demo_cards[desk.selection.epic].detail.startswith("PLAN DE SÉANCE")
    view = feed.views[desk.selection.epic]
    # The next France 40 resistance is already inside the entry cap: keep abstention.
    assert view.watch is None and "Abstention" in desk.plans.detail.toPlainText()
    index = next(i for i, row in enumerate(rows) if row.epic == "IX.D.NASDAQ.IFD.IP")
    desk.followed_table.setCurrentIndex(desk.followed_table.model().index(index, 0))
    app.processEvents()
    assert desk.selection.epic == "IX.D.NASDAQ.IFD.IP"
    view = feed.views[desk.selection.epic]
    assert view.watch and view.preview and not view.preview.priced, view.preparation.reason
    assert "Ticket prévisionnel" in desk.plans.detail.toPlainText()
    assert "À raccorder" in desk.plans.detail.toPlainText()
    assert not replay.calls and c.config.trading_preferences == prefs
    if output := os.getenv("TRADINGIG_PROOF_DIR"):
        replay.window.resize(1440, 1000)
        app.processEvents()
        desk.plans._display_selection()
        app.processEvents()
        assert replay.window.grab().save(str(Path(output) / "espace.png"))
