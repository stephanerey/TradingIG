from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Event

from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.qt_market_watch_controller import MarketWatchController
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_watch import WatchItem, WatchResult, WatchSource
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_news_analysis import (
    MARKET_NEWS_PREVIEW_TTL,
    MarketNewsAssessment,
)
from trading_ig_assistant.services.market_watch_service import MarketWatchService

NOW = datetime(2026, 12, 9, 10, 44, tzinfo=UTC)
FRANCE = CanonicalUnderlyingId.FRANCE_40


def _watch(tmp_path, *, published_age=timedelta(days=2)):
    store = SQLiteStore(tmp_path / "watch.sqlite")
    store.initialize()
    source = WatchSource(
        "insee",
        "Insee",
        "official",
        300,
        lambda now: WatchResult(
            (
                WatchItem(
                    "manufacturing",
                    "La production manufacturière augmente",
                    "Insee",
                    "https://www.insee.fr/fr/statistiques/9180144",
                    ContextCategory.GROWTH,
                    now,
                    published_at_utc=now - published_age,
                    markets=(FRANCE,),
                ),
            )
        ),
    )
    watch = MarketWatchService((source,), JournalEventRepository(store), now=lambda: NOW)
    watch.collect(discovery_enabled=False, cancelled=lambda: False)
    return watch


def _result(request) -> MarketNewsAssessment:
    return MarketNewsAssessment(
        market=request.market,
        horizon=request.horizon,
        score=12,
        bias=DirectionalBias.BULLISH,
        impact="low",
        confidence="low",
        evidence=(),
        contradictory=False,
        as_of_utc=request.as_of_utc,
        evaluated_at_utc=request.as_of_utc,
        expires_at_utc=request.expires_at_utc,
        model=request.model,
    )


def test_news_controller_only_runs_exact_preview_once_after_confirmation(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    calls = []

    def runner(request, *, api_key, now_provider):
        calls.append(request)
        return _result(request)

    controller = MarketWatchController(
        _watch(tmp_path),
        openai_key_reader=lambda: "test-key-not-real",
        analysis_runner=runner,
        now_provider=lambda: NOW,
    )
    previews = []
    controller.news_analysis_preview_ready.connect(previews.append)
    states = []
    controller.news_analysis_changed.connect(states.append)
    try:
        controller.prepare_news_analysis(FRANCE.value, "day", "fr-FR")
        assert states[-1].status == "no_evidence"
        assert not previews and not calls

        controller.prepare_news_analysis(FRANCE.value, "week", "fr-FR")
        first = previews[-1]
        assert first.model and first.estimated_input_tokens > 0
        assert len(first.items) == 1
        assert not calls
        controller.discard_news_analysis(first)
        controller.start_news_analysis(first)
        assert not calls

        controller.prepare_news_analysis(FRANCE.value, "week", "fr-FR")
        second = previews[-1]
        controller.start_news_analysis(replace(second))
        assert not calls
        controller.start_news_analysis(second)
        controller.start_news_analysis(second)
        for _ in range(60):
            if states[-1].status == "ready":
                break
            QtTest.QTest.qWait(20)
        assert calls == [second]
        assert [state.status for state in states] == ["no_evidence", "busy", "ready"]
        assert states[-1].assessment is not None
        assert states[-1].assessment.score == 12
    finally:
        if not controller.close():
            loop = QtCore.QEventLoop()
            controller.ready_to_close.connect(loop.quit)
            QtCore.QTimer.singleShot(2000, loop.quit)
            loop.exec()
        app.processEvents()


def test_news_controller_expired_preview_and_missing_key_make_no_call(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    now = [NOW]
    key = ["test-key-not-real"]

    def unused_runner(*args, **kwargs):
        raise AssertionError("An unapproved request reached the provider.")

    controller = MarketWatchController(
        _watch(tmp_path),
        openai_key_reader=lambda: key[0],
        analysis_runner=unused_runner,
        now_provider=lambda: now[0],
    )
    previews = []
    states = []
    controller.news_analysis_preview_ready.connect(previews.append)
    controller.news_analysis_changed.connect(states.append)
    controller.prepare_news_analysis(FRANCE.value, "week", "fr-FR")
    now[0] += MARKET_NEWS_PREVIEW_TTL
    controller.start_news_analysis(previews[-1])
    assert states[-1].status == "expired"
    key[0] = ""
    controller.prepare_news_analysis(FRANCE.value, "week", "fr-FR")
    assert states[-1].status == "no_key"
    assert len(previews) == 1
    assert controller.close()
    app.processEvents()


def test_watch_auto_starts_public_only_and_saves_explicit_startup_preference(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store = SQLiteStore(tmp_path / "auto-watch.sqlite")
    store.initialize()
    polled = []
    saved = []

    def poll(name):
        def inner(_now):
            polled.append(name)
            return WatchResult(())
        return inner

    sources = (
        WatchSource("fed", "Fed", "official", 180, poll("official")),
        WatchSource("social", "Social", "tavily", 3600, poll("tavily"), uses_credits=True),
    )
    watch = MarketWatchService(sources, JournalEventRepository(store), now=lambda: NOW)
    controller = MarketWatchController(
        watch, auto_start_public=True, save_auto_start_public=saved.append,
    )
    snapshots = []
    controller.snapshot_changed.connect(snapshots.append)
    try:
        controller.publish_current()
        for _ in range(60):
            if snapshots and not snapshots[-1].busy and polled:
                break
            QtTest.QTest.qWait(20)
        assert polled == ["official"]
        snapshot = snapshots[-1]
        assert snapshot.running and snapshot.auto_start_public and not snapshot.discovery_enabled
        assert snapshot.sources[1].status == "disabled"
        assert saved == []

        controller.set_running(False)
        assert snapshots[-1].auto_start_public and not snapshots[-1].running
        controller.set_auto_start_public(False)
        assert not snapshots[-1].auto_start_public and saved == [False]
    finally:
        if not controller.close():
            loop = QtCore.QEventLoop()
            controller.ready_to_close.connect(loop.quit)
            QtCore.QTimer.singleShot(2000, loop.quit)
            loop.exec()
        app.processEvents()


def test_settings_automation_uses_the_configured_scope_without_a_gui_preview(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    calls = []
    key_reads = []

    def key_reader():
        key_reads.append(True)
        return "test-key-not-real"

    def runner(request, *, api_key, now_provider):
        calls.append(request)
        return _result(request)

    controller = MarketWatchController(
        _watch(tmp_path, published_age=timedelta(minutes=30)),
        openai_key_reader=key_reader,
        analysis_runner=runner,
        now_provider=lambda: NOW,
    )
    previews = []
    results = []
    controller.news_analysis_preview_ready.connect(previews.append)
    controller.automatic_news_analysis_changed.connect(results.append)
    try:
        controller.configure_background(public=True)
        controller.configure_automatic_analysis(None, markets=(FRANCE,), max_requests_per_day=2)
        QtTest.QTest.qWait(20)
        assert not key_reads and not calls
        controller.configure_automatic_analysis(
            "demo:tested-account", markets=(FRANCE,), max_requests_per_day=2,
        )
        for _ in range(60):
            if results:
                break
            QtTest.QTest.qWait(20)
        assert not previews and len(calls) == 1
        assert len(results) == 1
        assert results[0].account_scope == "demo:tested-account"
        assert results[0].state.assessment.score == 12
    finally:
        if not controller.close():
            loop = QtCore.QEventLoop()
            controller.ready_to_close.connect(loop.quit)
            QtCore.QTimer.singleShot(2000, loop.quit)
            loop.exec()
        app.processEvents()


def test_background_settings_select_paid_sources_independently(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store = SQLiteStore(tmp_path / "source-permissions.sqlite")
    store.initialize()
    polled = []

    def poll(name):
        def inner(_now):
            polled.append(name)
            return WatchResult(())
        return inner

    sources = (
        WatchSource("fed", "Fed", "official", 180, poll("official")),
        WatchSource("tavily-trump", "Tavily", "tavily", 300, poll("tavily"), uses_credits=True),
        WatchSource("x-recent-posts", "X", "discovery", 300, poll("x"), uses_credits=True),
    )
    watch = MarketWatchService(sources, JournalEventRepository(store), now=lambda: NOW)
    controller = MarketWatchController(watch)
    try:
        controller.configure_background(public=True, tavily=True)
        for _ in range(60):
            if "tavily" in polled:
                break
            QtTest.QTest.qWait(20)
        assert polled == ["official", "tavily"]
        controller.configure_background(public=True, x=True)
        for _ in range(60):
            if "x" in polled:
                break
            QtTest.QTest.qWait(20)
        assert polled == ["official", "tavily", "x"]
    finally:
        if not controller.close():
            loop = QtCore.QEventLoop()
            controller.ready_to_close.connect(loop.quit)
            QtCore.QTimer.singleShot(2000, loop.quit)
            loop.exec()
        app.processEvents()


def test_revoking_the_account_scope_during_key_read_stops_automatic_dispatch(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    reading_key = Event()
    release_key = Event()
    calls = []

    def key_reader():
        reading_key.set()
        release_key.wait(2)
        return "test-key-not-real"

    def runner(request, *, api_key, now_provider):
        calls.append(request)
        return _result(request)

    controller = MarketWatchController(
        _watch(tmp_path, published_age=timedelta(minutes=30)),
        openai_key_reader=key_reader,
        analysis_runner=runner,
        now_provider=lambda: NOW,
    )
    results = []
    controller.automatic_news_analysis_changed.connect(results.append)
    try:
        controller.configure_background(public=True)
        controller.configure_automatic_analysis(
            "demo:tested-account", markets=(FRANCE,), max_requests_per_day=1,
        )
        for _ in range(60):
            if reading_key.is_set():
                break
            QtTest.QTest.qWait(20)
        assert reading_key.is_set()
        controller.configure_automatic_analysis(None)
        release_key.set()
        for _ in range(60):
            if controller._automatic_news_worker is None:
                break
            QtTest.QTest.qWait(20)
        assert controller._automatic_news_worker is None
    finally:
        release_key.set()
        if not controller.close():
            loop = QtCore.QEventLoop()
            controller.ready_to_close.connect(loop.quit)
            QtCore.QTimer.singleShot(2000, loop.quit)
            loop.exec()
        app.processEvents()
    assert not calls and not results
