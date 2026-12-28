"""Contrôleur, budget, archives temporaires et faux transport Responses sans réseau."""

import json
import os
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from PyQt5 import QtCore, QtGui, QtWidgets
from test_market_plans_cycle import Replay, wait_until
from test_market_plans_five import _collect, _watch

from tests.fixtures.v2_france import NOW, envelope, inputs_for_case, selection_for
from trading_ig_assistant.adapters.openai_market_context import OpenAIHttpResponse
from trading_ig_assistant.app.projections.catalogue import ProductRowVM
from trading_ig_assistant.app.qt_market_plans_controller import _journal_scope
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.ui.pages.indicators_v2 import IndicatorsV2
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager
from trading_ig_assistant.v2.analysis_book import AnalysisBook

_PRICES = {
    "FRANCE_40": 8310,
    "GERMANY_40": 22380,
    "US_TECH_100": 25810,
    "SPOT_GOLD": 3700,
    "US_CRUDE": 7140,
}
_BIASES = {
    "FRANCE_40": "NEUTRAL",
    "GERMANY_40": "SHORT",
    "US_TECH_100": "LONG",
    "SPOT_GOLD": "LONG",
    "US_CRUDE": "NEUTRAL",
}


class Review(Replay):
    partial = False
    sell = False

    def now(self):
        return NOW + timedelta(seconds=self.elapsed)

    def send(self, url, headers, body, timeout, size):
        payload = json.loads(body)
        if "tools" in payload:
            return super().send(url, headers, body, timeout, size)
        assert not any(v in body for v in (b"PRIVE", b"OFFLINE", b"offline", b"ig-account:"))
        assert payload["store"] is False and payload["text"]["format"]["strict"]
        assert len(body) <= 96_000
        self.calls.append(("synthesis", timeout, headers["X-Client-Request-Id"]))
        self.packets.append(payload)
        packet = json.loads(payload["input"])
        # L'idée France 40 est la seule piste conditionnelle. Les quatre autres attendent.
        subset = json.loads(payload["input"])
        subset["dossier"]["markets"] = [
            r
            for r in subset["dossier"]["markets"]
            if r["market"] == "FRANCE_40"
            and any(
                i["direction"] == ("SELL" if self.sell else "BUY") and i["scenario"] == "breakout"
                for i in r["session"]["ideas"]
            )
        ]
        answer = selection_for(subset, sell=self.sell)
        if not self.partial:
            release = next(r for r in packet["dossier"]["sources"] if "ECB" in r["title"])
            answer["global"] = [
                {
                    "field": field,
                    "value": value,
                    "reason": "Hausse de taux fictive. Réaction des indices à confirmer.",
                    "expires_at": (NOW + timedelta(minutes=30)).isoformat(),
                    "evidence": [release["source_id"]],
                }
                for field, value in (
                    ("climate", "Prudence · exemple fictif"),
                    ("rates", "↑ zone euro"),
                )
            ]
        for row in packet["dossier"]["markets"]:
            name = row["market"]
            if name == "FRANCE_40" and subset["dossier"]["markets"]:
                continue
            h = row["session"]
            expiry = self.now() + timedelta(minutes=3 if name == "US_TECH_100" else 60)
            evidence = [h["bars"]["H1"][-1][0], h["bars"]["M15"][-1][0]]
            if self.partial and name == "US_TECH_100":
                evidence = ["H1@19000101T0900Z"]
            notes = [
                {
                    "field": field,
                    "value": value,
                    "reason": "Consolidation sous résistance.",
                    "evidence": evidence,
                    "expires_at": expiry.isoformat(),
                }
                for field, value in (
                    ("bias", _BIASES[name]),
                    ("action", "WAIT"),
                    ("trend", "H1 en consolidation"),
                )
            ]
            answer["markets"].append(
                {
                    "market": name,
                    "epic": h["epic"],
                    "expiry": h["expiry"],
                    "observations": notes,
                    "plan": None,
                    "manage": None,
                    "contracts": [],
                }
            )
        return OpenAIHttpResponse(json.dumps(envelope(answer)).encode(), url, "application/json")


def _prepare(replay):
    c = replay.controller
    replay.web_seconds = replay.synthesis_seconds = 0
    if c.enabled:
        replay.start()
    epics = {m.value: e for m, e in c.references}
    c.set_followed(tuple(epics[k] for k in _PRICES))
    c.catalogue = tuple(
        ProductRowVM(
            epics[k],
            k,
            "cash_or_dfb",
            "unknown",
            "indices",
            "TRADEABLE",
            "EUR",
            Decimal(p),
            Decimal(p) + Decimal("1.5"),
            None,
            Decimal(i - 2) / 4,
            None,
            expiry="-",
            exact_identity=True,
        )
        for i, (k, p) in enumerate(_PRICES.items())
    )
    watch = _watch(_collect(replay))
    fact = WatchItem(
        "synthetic-ecb",
        "ECB raises interest rates",
        "BCE fictive",
        "https://www.ecb.europa.eu/example",
        ContextCategory.CENTRAL_BANK,
        NOW - timedelta(minutes=2),
        published_at_utc=NOW - timedelta(minutes=3),
        markets=tuple(m for m, _ in c.references if m.value in {"FRANCE_40", "GERMANY_40"}),
    )
    c.set_watch(replace(watch, events=(*watch.events, fact)))
    feed = c.seance
    feed.v2_monitoring = True
    histories = {}
    for market, p in _PRICES.items():
        epic = epics[market]
        _, data = inputs_for_case(
            epic=epic, market=market, sell=replay.sell and market == "FRANCE_40"
        )
        history = data[market].history
        shift = Decimal(p - 8310)
        if shift:
            from trading_ig_assistant.services.session_history import build_history

            history = build_history(
                epic,
                "-",
                [
                    replace(
                        b,
                        open=b.open + shift,
                        high=b.high + shift,
                        low=b.low + shift,
                        close=b.close + shift,
                    )
                    for b in history.bars
                    if b.minutes in (1, 60)
                ],
                NOW,
            )
        histories[epic] = history
    feed.loader = lambda path, account, epic, *args: histories[epic]
    feed.attach(lambda *args: (None, (), ""))
    feed._timer.stop()
    feed.poll()
    wait_until(lambda: all(f.done() for f in feed._pending.values()))
    feed.poll()
    assert len(feed.inputs(NOW)) == 5
    return epics


def _prices(replay, epics):
    for market, p in _PRICES.items():
        replay.controller.ingest_quote(
            Quote(
                epics[market],
                p,
                p + 1.5,
                market_state="TRADEABLE",
                timestamp_ms=int(replay.now().timestamp() * 1000),
            )
        )


def _capture(view, name):
    app = QtWidgets.QApplication.instance()
    app.processEvents()
    if folder := os.getenv("TRADINGIG_INDICATORS_PROOF"):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        assert view.grab().save(str(out / f"{name}.png"))


@pytest.mark.parametrize("automatic", [False, True])
def test_review_offline_from_qt_through_budget_and_wire(tmp_path, automatic):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    if os.name == "nt" and os.getenv("TRADINGIG_INDICATORS_PROOF"):
        for file in ("segoeui.ttf", "segoeuib.ttf", "seguisym.ttf"):
            QtGui.QFontDatabase.addApplicationFont(str(Path(os.environ["Windir"]) / "Fonts" / file))
        app.setFont(QtGui.QFont("Segoe UI", 10))
    ThemeManager().apply(app)
    replay = Review(tmp_path / "market.sqlite", automatic=automatic, limit=4 if automatic else 0)
    c = replay.controller
    view = IndicatorsV2(c)
    results = []
    c.v2_result.connect(results.append)
    view.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    view.resize(1420, 900)
    view.show()
    try:
        epics = _prepare(replay)
        _prices(replay, epics)
        if automatic:
            c._tick()
        else:
            c.analyze_now()
        wait_until(lambda: c._research is None)
        assert results and len(results[0].plans) == 1, (c.status, c.refusals, len(replay.calls))
        assert not results[0].errors
        assert not c.decision_advice
        assert c.seance.sent[epics["FRANCE_40"]].sent["H1"] == 130
        assert view.coverage.text().startswith("5/5")
        assert "Prudence" in view.world.text()
        assert view.table.rowCount() == 5
        assert len(replay.calls) == 2  # Une veille partagée, une seule synthèse.
        assert results[0].plans[0].revision in view.detail.toPlainText()
        if automatic:
            assert c._allowance.remaining == 2
            assert c.next_automatic > replay.now()
            assert "réservé" in c.seance.wait_reason
            for _ in range(5):
                c._tick()
            assert len(replay.calls) == 2
            c.request_v2_review(epics["FRANCE_40"], "invalidation")
            assert "réservé" not in c.analysis_status
            assert c.next_automatic == replay.now() + timedelta(minutes=5)
        else:
            _capture(view, "indicateurs-5-sur-5")
            view.tabs.setCurrentIndex(1)
            _capture(view, "indicateurs-graphique")
            view.tabs.setCurrentIndex(3)
            view.table.selectRow(2)
        replay.partial = True
        replay.elapsed += 60
        _prices(replay, epics)
        # Le clic manuel reste possible même pendant le délai automatique.
        c.analyze_now()
        wait_until(lambda: c._research is None)
        assert len(results) == 2
        assert "Prudence" in view.world.text()  # La revue ciblée conserve le bloc global.
        assert any("bougie inconnue" in reason for reason in results[-1].errors)
        assert c.v2_book.get("US_TECH_100", "bias").received_at == NOW
        assert c.v2_book.get("GERMANY_40", "bias").received_at == replay.now()
        assert "previous" in results[-1].packet["dossier"]["markets"][0]
        assert view.coverage.text().startswith("5/5")
        if not automatic:
            _capture(view, "indicateurs-rejet")
        before = len(replay.calls)
        replay.elapsed += 125
        _prices(replay, epics)
        view.refresh()
        assert view.coverage.text().startswith("4/5")
        assert len(replay.calls) == before
        if not automatic:
            _capture(view, "indicateurs-expiration")
        if automatic:
            assert c._allowance.remaining == 2
        wait_until(lambda: c._archive is None)
        c._tick()
        wait_until(lambda: c._archive is None)
        events = c._journal.recent_indicators(_journal_scope(c._session))
        assert len(events) == 2, c.journal_status
        restored = AnalysisBook.restore(events, replay.now())
        assert restored.coverage(_PRICES, replay.now())["UNKNOWN"] == 1
        assert all(not result.plans for result in restored.history)
        assert not restored.apply(results[0]).plans
    finally:
        view.close()
        replay.close()
        app.processEvents()


def test_manual_monitoring_without_ai_preserves_exact_bars_quotes_and_disconnect(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = Review(tmp_path / "monitor.sqlite")
    c = replay.controller
    try:
        c.config.trading_preferences = replace(
            c.config.trading_preferences,
            market_plans_enabled=False,
        )
        c.set_preferences()
        epics = _prepare(replay)
        _prices(replay, epics)
        c.seance.poll()
        assert c._stream_live and c._session == c.seance._scope
        assert c.seance.has_data and c.seance.active and c.observing
        assert not c.seance._book and c.seance._opening is None
        assert set(c.quotes) == set(epics.values())
        assert c.seance.inputs(NOW)["FRANCE_40"].history.counts["H1"] == 130
        c.analyze_now()
        c._tick()
        wait_until(lambda: c._archive is None)
        assert not c.can_analyze and c._research is None and not replay.calls
        from trading_ig_assistant.app.projections.account import AccountHeaderVM

        header = AccountHeaderVM(
            2,
            "OFFLINE",
            "demo",
            "CFD",
            "read_only",
            None,
            None,
            None,
            None,
            None,
            0,
            "disconnected",
            "disconnected",
            "configured",
            NOW,
        )
        c.set_session(header)
        c.seance.poll()
        assert c._session is None and not c._stream_live and not c.quotes and not c.seance.active
        assert not c.seance._loaded and not replay.calls
    finally:
        replay.close()
        app.processEvents()
