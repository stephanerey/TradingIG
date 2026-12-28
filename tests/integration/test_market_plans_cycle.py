"""Exercise the actual button, worker, Responses packets and journal without network access."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.adapters.openai_market_context import OpenAIHttpResponse
from trading_ig_assistant.adapters.openai_market_plans import analyze_market_plans
from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchSourceState
from trading_ig_assistant.domain.trading_preferences import TradingPreferences
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.openai_activity import OpenAIActivityJournal
from trading_ig_assistant.ui.pages.market_plans_panel import MarketPlansPanel
from trading_ig_assistant.ui.pages.market_plans_presenter import render_market_plans

AT = datetime(2026, 12, 17, 7, 42, tzinfo=UTC)


def wait_until(condition):
    limit = monotonic() + 6
    while not condition() and monotonic() < limit:
        QtTest.QTest.qWait(8)
    assert condition()


def response(url, *output):
    return OpenAIHttpResponse(
        json.dumps({"status": "completed", "output": output}).encode(),
        url, "application/json", "req_fixture",
    )


def message(text, annotations=()):
    return {"type": "message", "content": [
        {"type": "output_text", "text": text, "annotations": list(annotations)},
    ]}


def _neutral_advice():
    return {
        "bias": "UNKNOWN", "view": "NO_EDGE", "strength": "UNKNOWN", "horizon_minutes": 15,
        "event_status": "NONE", "impact": "UNKNOWN", "fact": None, "source_ids": [],
        "published_at_utc": None, "available_at_utc": None, "event_id": None,
        "reason": "Contexte absent", "counter_case": "Couverture incomplète",
        "review_when": "Au prochain fait disponible",
    }


def waiting_analysis(rows):
    scenario = {
        "decision": "WAIT", "bias": "UNKNOWN", "scenario": "Attendre la cotation",
        "trigger_basis": None, "trigger_operator": None, "trigger_ref": None,
        "zone_ref": None, "invalidation_ref": None, "target_ref": None,
        "horizon_minutes": 60, "review_when": ["Au prochain cours frais"],
        "counter_case": "Cours périmé", "fact": None, "source_ids": [],
        "contract_id": None, "fact_published_at_utc": None, "fact_available_at_utc": None,
        "event_status": "NONE", "event_source_ids": [],
    }
    return {
        "summary": "Couverture partielle", "priority_market": None,
        "plans": [
            {"market": row["market"], "narrative": "Réexaminer le prix",
             "scenarios": [scenario], "advice": _neutral_advice()}
            for row in rows
        ],
    }


class Replay:
    def __init__(self, path, *, automatic=False, limit=0, elapsed=0, desktop=False,
                 account="OFFLINE"):
        self.elapsed = elapsed
        self.web_seconds = 65
        self.synthesis_seconds = 20
        self.calls = []
        self.packets = []
        self.fault = ""
        self.analysis = waiting_analysis
        store = SQLiteStore(path)
        store.initialize()
        self.journal = JournalEventRepository(store)
        self.candles = MarketCandleRepository(store)
        self.activity = OpenAIActivityJournal(self.journal, now=self.now)
        config = AppConfig(trading_preferences=TradingPreferences(
            market_plans_automatic=automatic, ai_daily_limit=limit,
        ))
        self.controller = MarketPlansController(
            config, self.candles, self.journal, key_reader=lambda: "offline",
            analyzer=self.analyze, now=self.now, clock=lambda: self.elapsed,
            activity_journal=self.activity,
        )
        self.controller._timer.stop()
        self.window = None
        if desktop:
            from trading_ig_assistant.app.qt_trading_workspace_controller import (
                TradingWorkspaceController,
            )
            from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
            from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
            from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2

            runtime = TradingRuntime(now_provider=self.now)
            workspace = TradingWorkspaceController(runtime, self.journal)
            workspace._timer.stop()
            self.window = MainWindowV2(
                config=config, config_path=path.with_suffix(".json"),
                facade=RuntimeUIFacade(runtime), trading_runtime=runtime,
                trading_controller=workspace, market_plans_controller=self.controller,
            )
            # Suppress only desktop notifications for this fictitious account.
            self.controller.alert.disconnect(self.window._show_market_plan_alert)
            self.window.resize(1536, 1170)
            self.window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
            self.window.show()
            # Exercise the mounted workspace directly. Recursive findChild on the
            # whole desktop can crash the Windows Qt plugin at fractional scale.
            self.panel = self.window.daily.plans
            assert isinstance(self.panel, MarketPlansPanel)
            assert self.panel.objectName() == "marketPlansPanel"
            assert self.panel.window() is self.window and self.panel.isVisible()
        else:
            self.panel = MarketPlansPanel()
            self.panel.analysis_requested.connect(self.controller.analyze_now)
            self.controller.active_alerts.connect(self.panel.set_alert)
            self.controller.changed.connect(
                lambda: render_market_plans(self.panel, self.controller)
            )
            self.panel.resize(1140, 760)
            self.panel.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
            self.panel.show()
        self.controller.set_session(AccountHeaderVM(
            1, account, "demo", "CFD", "read_only", None, None, None, None, None,
            0, "connected", "live", "configured", AT,
        ))

    def now(self):
        return AT + timedelta(seconds=self.elapsed)

    def start(self):
        self.controller._tick()
        wait_until(lambda: len(self.controller.snapshots) == 5)
        self.controller._publish()

    def analyze(self, dossier, **options):
        def track(kind):
            return self.activity.track(
                kind=kind, model=options["model"],
                markets=tuple(row["market"] for row in dossier["markets"]),
                transport=self.send, on_activity=self.controller.openai_activity_received.emit,
            )
        return analyze_market_plans(
            dossier, **options, web_transport=track("plans_web"),
            transport=track("plans_structured"),
        )

    def send(self, url, headers, body, timeout, size):
        payload = json.loads(body)
        web = "tools" in payload
        self.calls.append(("web" if web else "synthesis", timeout, headers["X-Client-Request-Id"]))
        self.packets.append(payload)
        if web:
            if self.fault == "web":
                self.elapsed += 110
                raise TimeoutError("test only")
            self.elapsed += self.web_seconds
            return response(
                url, {"type": "web_search_call", "status": "completed"},
                message("Fait synthétique", [{
                    "type": "url_citation", "url": "https://example.org/news", "title": "Test",
                }]),
            )
        self.elapsed += self.synthesis_seconds
        if self.fault == "synthesis":
            raise ConnectionResetError("test only")
        if self.fault == "expired":
            self.elapsed = 180
        rows = json.loads(payload["input"])["dossier"]["markets"]
        return response(url, message(json.dumps(self.analysis(rows))))

    def click(self):
        assert self.panel.analyze.isEnabled()
        self.panel.analyze.click()
        self.panel.analyze.click()
        wait_until(lambda: self.controller.can_analyze)
        assert self.panel.analyze.isEnabled()

    def close(self):
        wait_until(self.controller.close)
        if self.window:
            self.window.close()
        else:
            self.panel.close()


@pytest.fixture
def cycle(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = Replay(tmp_path / "test.sqlite")
    replay.start()
    try:
        yield replay
    finally:
        replay.close()
        app.processEvents()


def test_timeout_and_immediate_click_refresh_prices_after_web(cycle):
    states = []
    cycle.controller.changed.connect(lambda: states.append(cycle.panel.status.text()))
    cycle.fault = "web"
    cycle.click()
    assert "TIMEOUT" in cycle.panel.status.text()
    assert cycle.panel.analyze.text() == "Relancer maintenant"
    assert len(cycle.calls) == 1 and len(cycle.controller.plans) == 5
    cycle.fault = ""
    for _, epic in cycle.controller.references:
        cycle.controller.ingest_quote(Quote(
            epic, 100, 101, timestamp_ms=int(cycle.now().timestamp() * 1000),
        ))
    cycle.click()
    assert [entry[:2] for entry in cycle.calls] == [
        ("web", 110), ("web", 110), ("synthesis", 60),
    ]
    assert len(set(c[2] for c in cycle.calls)) == 3
    assert len(cycle.controller.analysis.plans) == 5
    cycle.controller._tick()
    wait_until(lambda: cycle.controller._archive is None)
    restored = cycle.activity.recent()
    synthesis = next(a for a in restored if a.kind == "plans_structured")
    assert synthesis.cycle_status == "validated" and synthesis.retained == 0
    assert len(synthesis.rejections) == 5
    assert len(restored) == 3 and all(a.origin == "manual" for a in restored)
    assert sorted(a.duration_seconds for a in restored) == [20, 65, 110]
    assert sum(a.validation == "VALID" for a in restored) == 2
    assert sum(a.provider_request_id == "req_fixture" for a in restored) == 2
    assert len({a.cycle_id for a in restored}) == 2
    assert any("synthèse des cinq" in s for s in states)
    assert "0 plan exploitable" in cycle.panel.status.text()
    assert "L’IA conseille d’attendre" in cycle.panel.detail.toPlainText()
    if proof := os.getenv("TRADINGIG_PROOF_DIR"):
        trace = {
            "fixture": "Offline, synthetic Responses, no broker",
            "qt": list(dict.fromkeys(states)),
            "requests": [{k: v for k, v in vars(a).items()
                          if k not in ("request_text", "response_text")}
                         for a in reversed(restored)],
        }
        Path(proof).mkdir(exist_ok=True, parents=True)
        (Path(proof) / "cycle.json").write_text(
            json.dumps(trace, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8",
        )
    data = json.loads(cycle.packets[-1]["input"])["dossier"]
    assert data["as_of_utc"] == (AT + timedelta(seconds=175)).isoformat()
    assert all(not row["quote"] or not row["quote"]["fresh"] for row in data["markets"])
    assert not any(e.event_type == "market_watch_openai_reservation"
                   for e in cycle.journal.list_events())


def test_retry_synthesis_only(cycle):
    cycle.fault = "synthesis"
    cycle.click()
    assert "CONNECTION_INTERRUPTED" in cycle.panel.status.text()
    assert cycle.panel.analyze.text() == "Reprendre la synthèse"
    cycle.fault = ""
    cycle.click()
    assert cycle.controller.analysis
    assert [c[0] for c in cycle.calls] == ["web", "synthesis", "synthesis"]
    assert cycle.packets[-1]["input"] != cycle.packets[-2]["input"]


def test_cycle_expired_at_180_seconds(cycle):
    cycle.fault = "expired"
    cycle.click()
    assert cycle.controller.analysis is None and not any(cycle.controller.assisted.values())
    assert "expiré" in cycle.panel.status.text()
    assert cycle.controller.late_report.analysis.summary == "Couverture partielle"
    assert cycle.controller.late_report.status == "late"
    assert cycle.controller.late_report.analysis.priority_market is None
    assert cycle.controller.last_report is None


def test_automatic_web_failure_releases_unsent_phase(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cycle = Replay(tmp_path / "auto.sqlite", automatic=True, limit=2)
    try:
        cycle.start()
        cycle.fault = "web"
        cycle.controller.ingest_quote(Quote(
            cycle.controller.references[0][1], 100, 101,
            timestamp_ms=int(cycle.now().timestamp() * 1000),
        ))
        cycle.controller._tick()
        wait_until(lambda: cycle.controller.can_analyze)
        assert cycle.controller._allowance.remaining == 1
        assert [c[0] for c in cycle.calls] == ["web"]
        assert cycle.activity.recent()[0].origin == "automatic"
        cycle.fault = ""
        cycle.click()
        assert cycle.controller.analysis and cycle.controller._allowance.remaining == 1
    finally:
        cycle.close()
        app.processEvents()


@pytest.mark.parametrize("limit,used,age", [(0, 0, 0), (1, 0, 0), (2, 2, 700), (5, 1, 30)])
def test_click_with_automation_checked_never_reserves_or_reschedules(tmp_path, limit, used, age):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cycle = Replay(tmp_path / "click.sqlite", automatic=True, limit=limit)
    c = cycle.controller
    try:
        if used:
            c._budget.reserve_analysis(
                "watch", max_requests_per_day=limit, now_utc=cycle.now() - timedelta(seconds=age),
                request_count=used,
            )
        cycle.start()
        before = (c._last_request, c._next_automatic)
        cycle.click()
        cycle.click()
        assert c.analysis and c._preferences.market_plans_automatic
        assert (c._last_request, c._next_automatic) == before
        assert [call[0] for call in cycle.calls] == ["web", "synthesis", "synthesis"]
        refreshed = json.loads(cycle.packets[-1]["input"])["dossier"]
        assert refreshed["reused_research_at_utc"] == AT.isoformat()
        assert refreshed["as_of_utc"] != refreshed["reused_research_at_utc"]
        assert all(item.origin == "manual" for item in cycle.activity.recent())
        assert len([e for e in cycle.journal.list_events()
                    if e.event_type.startswith("market_watch_openai_reservation")]) == used
    finally:
        cycle.close()
        app.processEvents()


@pytest.mark.parametrize("change_account", [False, True])
def test_overlap_during_automatic_research_never_queues_a_manual_request(tmp_path, change_account):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cycle = Replay(tmp_path / "race.sqlite", automatic=True, limit=2)
    c = cycle.controller
    entered, finish = Event(), Event()
    send = cycle.send

    def blocking(*args):
        entered.set()
        assert finish.wait(5)
        return send(*args)

    cycle.send = blocking
    try:
        cycle.start()
        c.ingest_quote(Quote(
            c.references[0][1], 100, 101, timestamp_ms=int(AT.timestamp() * 1000),
        ))
        c._tick()
        wait_until(entered.is_set)
        assert not cycle.panel.analyze.isEnabled()
        cycle.panel.analyze.click()
        c.analyze_now()
        assert not c._pending_origin
        if change_account:
            c.set_session(AccountHeaderVM(
                2, "SECOND", "demo", "CFD", "read_only", None, None, None, None, None,
                0, "connected", "live", "configured", AT,
            ))
        finish.set()
        wait_until(lambda: c.can_analyze)
        assert len(cycle.calls) == (1 if change_account else 2)
        assert (c.analysis is None) == change_account
        assert all(item.origin == "automatic" for item in cycle.activity.recent())
        assert c._budget.status(max_requests_per_day=2, now_utc=cycle.now()).remaining == (
            1 if change_account else 0
        )
        if change_account:
            # The fixture runs without a real-time timer. Reload this account's archive.
            cycle.start()
        cycle.click()
        assert c.analysis and cycle.activity.recent()[0].origin == "manual"
    finally:
        finish.set()
        cycle.close()
        app.processEvents()


def test_reference_needs_timestamp_both_sides_and_exact_epic(cycle):
    controller = cycle.controller
    tech = next(m for m in controller.snapshots if m.value == "US_TECH_100")
    epic = controller.snapshots[tech].reference_epic
    tick = Quote(epic, 102, 103, timestamp_ms=int(AT.timestamp() * 1000))
    controller.ingest_quote(replace(tick, epic="IX.D.NASDAQ.IEN.IP"))
    assert controller.snapshots[tech].quote is None
    for invalid in (
        replace(tick, timestamp_ms=None), replace(tick, snapshot=True), replace(tick, bid=None),
        replace(tick, offer=None), replace(tick, raw={"DELAY": "1"}),
    ):
        controller.ingest_quote(tick)
        assert controller.snapshots[tech].quote
        controller.ingest_quote(invalid)
        assert controller.snapshots[tech].quote is None and controller.quote_refusals[epic]
    controller.ingest_quote(tick)
    assert epic not in controller.quote_refusals


def test_source_failure_and_staleness_survive_synthesis_refresh(cycle):
    c = cycle.controller
    feed = WatchSourceState("ecb-press-rss", "BCE", "official", 180, "unavailable")
    recent = WatchSourceState(
        "eurostat-euro-indicators-atom", "Eurostat", "official", 180, "available",
        last_success_at_utc=AT - timedelta(seconds=320), observed_items=2,
    )
    c.set_watch(MarketWatchSnapshot(True, False, False, (), (feed, recent)))
    cycle.click()
    dossier = json.loads(cycle.packets[-1]["input"])["dossier"]
    france = next(row for row in dossier["markets"] if row["market"] == "FRANCE_40")
    assert france["source_health"] == {"failed": 1, "stale": 1}
    assert france["watch"] == "WATCH_UNAVAILABLE"


def test_web_result_uses_price_received_during_research_and_rechecks_after_synthesis(cycle):
    controller = cycle.controller
    started, resume = Event(), Event()
    send = cycle.send

    def transport(*args):
        reply = send(*args)
        if "tools" in cycle.packets[-1]:
            started.set()
            assert resume.wait(4)
        return reply

    cycle.send = transport
    market, epic = controller.references[0]
    controller.ingest_quote(Quote(epic, 100, 101, timestamp_ms=int(AT.timestamp() * 1000)))
    cycle.panel.analyze.click()
    try:
        wait_until(started.is_set)
        assert not controller.can_analyze
        assert cycle.elapsed == 65
        # Observed at T+45, received at T+65. Its age moves from 20 to 40 seconds.
        observed = cycle.now() - timedelta(seconds=20)
        controller.ingest_quote(Quote(
            epic, 104, 105, timestamp_ms=int(observed.timestamp() * 1000),
        ))
    finally:
        resume.set()
    wait_until(lambda: controller.can_analyze)
    data = json.loads(cycle.packets[-1]["input"])["dossier"]
    row = next(row for row in data["markets"] if row["market"] == market.value)
    assert row["quote"]["bid"] == "104" and row["quote"]["fresh"]
    assert cycle.elapsed == 85
    assert "REFERENCE_QUOTE_UNAVAILABLE" in controller.snapshots[market].missing
    assert not controller.assisted[market]


def test_delayed_archive_read_cannot_hide_a_returned_synthesis_unit(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cycle = Replay(tmp_path / "settlement.sqlite", automatic=True, limit=2)
    controller = cycle.controller
    started, read, resume = Event(), Event(), Event()
    send, status = cycle.send, controller._budget.status
    observed = []

    def delayed(**args):
        if QtCore.QThread.currentThread() is controller._archive:
            assert started.wait(4)
            held = status(**args)
            observed.append(held.remaining)
            read.set()
            assert resume.wait(4)
            return held
        return status(**args)

    def timeout(*args):
        started.set()
        assert read.wait(4)
        return send(*args)

    try:
        cycle.start()
        cycle.fault = "web"
        cycle.send = timeout
        monkeypatch.setattr(controller._budget, "status", delayed)
        controller.ingest_quote(Quote(
            controller.references[0][1], 100, 101, timestamp_ms=int(AT.timestamp() * 1000),
        ))
        controller._tick()
        wait_until(lambda: controller.can_analyze)
        assert observed == [0] and controller._allowance.remaining == 1
        resume.set()
        wait_until(lambda: controller._archive is None)
        assert controller._allowance.remaining == 1
        assert status(max_requests_per_day=2, now_utc=cycle.now()).remaining == 1
    finally:
        resume.set()
        cycle.close()
        app.processEvents()

@pytest.mark.parametrize("phase", ["web", "synthesis"])
def test_auto_permission_change_during_phase_releases_only_unsent_units(tmp_path, phase):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cycle = Replay(tmp_path / "settings-change.sqlite", automatic=True, limit=10)
    controller = cycle.controller
    started, resume = Event(), Event()
    send = cycle.send

    def blocking(*args):
        reply = send(*args)
        if cycle.calls[-1][0] == phase:
            started.set()
            assert resume.wait(5)
        return reply

    cycle.send = blocking
    try:
        cycle.start()
        controller.ingest_quote(Quote(
            controller.references[0][1], 100, 101, timestamp_ms=int(AT.timestamp() * 1000),
        ))
        controller._tick()
        wait_until(started.is_set)
        controller.config.trading_preferences = replace(
            controller.config.trading_preferences, market_plans_automatic=False, ai_daily_limit=4,
        )
        controller.set_preferences()
        assert controller.next_automatic is None
        assert controller._research.cancelled.is_set()
        resume.set()
        wait_until(lambda: controller.can_analyze and controller._archive is None)
        controller._tick()
        wait_until(lambda: controller._archive is None)
        assert not controller.analysis and not any(controller.assisted.values())
        assert not controller._cached and controller.last_report is None
        sent = 1 if phase == "web" else 2
        assert len(cycle.calls) == sent
        assert controller._allowance.remaining == 4 - sent
        releases = [
            event for event in cycle.journal.list_events()
            if event.event_type == "market_watch_openai_reservation_released"
        ]
        assert len(releases) == 2 - sent
        cycle_event, = [
            event for event in cycle.journal.list_events()
            if event.event_type == "market_plan_cycle"
        ]
        assert cycle_event.payload["status"] == "cancelled"
        assert cycle_event.payload["sent"] == sent
        if phase == "synthesis":
            assert controller.late_report.status == "late"
    finally:
        resume.set()
        cycle.close()
        app.processEvents()


def test_four_automatic_utc_slots_compare_five_markets_and_protect_shared_budget(tmp_path):
    from trading_ig_assistant.domain.context_sources import ContextCategory
    from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
    from trading_ig_assistant.domain.market_watch import WatchItem
    from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
    from trading_ig_assistant.services.market_news_analysis import MarketNewsAnalysisRequest
    from trading_ig_assistant.services.market_watch_service import MarketWatchService

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cycle = Replay(tmp_path / "schedule.sqlite", automatic=True, limit=10)
    controller = cycle.controller
    hours = (8, 11, 14, 18)
    controller.config.trading_preferences = replace(
        controller.config.trading_preferences, market_plans_priority_hours_utc=hours,
    )
    controller.set_preferences()
    watch = MarketWatchService((), cycle.journal, now=cycle.now)
    try:
        cycle.start()
        assert controller.next_automatic == AT.replace(hour=8, minute=0)
        market = CanonicalUnderlyingId.FRANCE_40
        for index in range(3):
            cycle.elapsed = index * 300
            at = cycle.now()
            item = WatchItem(
                f"item-{index}", f"Release {index}", "Public statistics",
                "https://example.test/news", ContextCategory.GROWTH, at,
                published_at_utc=at - timedelta(minutes=10), markets=(market,),
            )
            request = MarketNewsAnalysisRequest(
                market, SentimentHorizon.INTRADAY, (item,), at, at + timedelta(minutes=10),
                "fixture", 600, "fr",
            )
            lease = watch.claim_automatic_news(
                request, max_requests_per_day=10, now_utc=at,
                priority_hours_utc=controller.config.trading_preferences.plan_priority,
            )
            if index < 2:
                assert lease.reason == "reserved"
                lease.mark_sent()
                lease.release()
            else:
                assert lease.reason == "reserved_for_plans"
        for index, hour in enumerate(hours):
            cycle.elapsed = (AT.replace(hour=hour, minute=0) - AT).total_seconds()
            controller.ingest_quote(Quote(
                controller.references[0][1], 100, 101,
                timestamp_ms=int(cycle.now().timestamp() * 1000),
            ))
            controller._tick()
            wait_until(lambda: controller.can_analyze and controller._archive is None)
            assert controller.analysis is not None
            assert len(controller.analysis.plans) == 5
            assert controller._allowance.remaining == 8 - (index + 1) * 2
            assert [call[0] for call in cycle.calls] == ["web", "synthesis"] * (index + 1)
            assert not any(controller.assisted.values())
        tomorrow = (AT + timedelta(days=1)).replace(hour=hours[0], minute=0)
        assert controller.next_automatic == tomorrow
        assert len(cycle.activity.recent()) == 8
        assert all(attempt.origin == "automatic" for attempt in cycle.activity.recent())
    finally:
        cycle.close()
        app.processEvents()
