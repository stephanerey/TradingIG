"""V2 automatic timeouts with an isolated clock, SQLite budget and fake wire."""

import json
from dataclasses import replace
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest
from PyQt5 import QtWidgets

from tests.fixtures.v2_france import NOW


@pytest.fixture
def bench(tmp_path, monkeypatch):
    # Reuse the complete controller and synthetic dossier of the desktop acceptance test.
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "integration"))
    from test_v2_analysis import Review, _prepare, _prices, wait_until

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = Review(tmp_path / "offline.sqlite", automatic=True, limit=30)
    c = replay.controller
    try:
        epics = _prepare(replay)
        replay.web_seconds = 26
        replay.failures = 0
        replay.seconds = 0
        send = replay.send

        def delayed(url, headers, body, timeout, size):
            if "tools" not in json.loads(body):
                if replay.failures:
                    replay.failures -= 1
                    replay.calls.append(("synthesis", timeout, headers["X-Client-Request-Id"]))
                    replay.packets.append(json.loads(body))
                    replay.elapsed += timeout + 0.125
                    raise TimeoutError("offline timeout")
                replay.elapsed += replay.seconds
            return send(url, headers, body, timeout, size)

        def step(*, prices=True, manual=False):
            if prices:
                _prices(replay, epics)
            if manual:
                c.analyze_now()
            else:
                c._tick()
            wait_until(lambda: c._research is None and c._archive is None)

        replay.send, replay.step = delayed, step
        yield replay
    finally:
        replay.close()
        app.processEvents()


@pytest.mark.parametrize(
    "web,manual,custom,expected",
    [
        (26, False, False, 149),
        (100, False, False, 75),
        (26, True, False, 60),
        (26, False, True, 45),
    ],
)
def test_remaining_time_after_web_only_for_inherited_automatic_split(
    bench, web, manual, custom, expected
):
    c = bench.controller
    if custom:
        c.config.trading_preferences = replace(
            c.config.trading_preferences, market_plans_synthesis_timeout_seconds=45
        )
        c.set_preferences()
    before = c.config.trading_preferences
    bench.web_seconds = web
    bench.seconds = 70 if expected > 60 else 5
    bench.step(manual=manual)
    assert [r[:2] for r in bench.calls] == [("web", 110), ("synthesis", expected)]
    assert c.last_success == bench.now(), c.status
    assert c.config.trading_preferences == before
    assert c._allowance.remaining == (30 if manual else 28)
    assert c._synthesis_retry is None


def test_retry_refreshes_quotes_consumes_one_unit_and_returns_to_normal(bench):
    c = bench.controller
    bench.failures = 1
    bench.step()
    assert c.last_success is None and not c.v2_book.get("FRANCE_40", "bias")
    assert c._allowance.remaining == 28 and "TIMEOUT" in c.analysis_status
    assert c.next_automatic == bench.now() + timedelta(minutes=5)
    assert "reprise auto unique" in c.status
    bench.elapsed += 240
    bench.step()
    assert len(bench.calls) == 2
    bench.elapsed += 60
    bench.step(prices=False)
    assert len(bench.calls) == 2
    bench.step()
    assert [r[0] for r in bench.calls] == ["web", "synthesis", "synthesis"]
    assert bench.calls[-1][1] == 150
    assert c.last_success == bench.now(), c.status
    assert c._allowance.remaining == 27 and not c._automatic_pause
    assert c._synthesis_retry is None
    assert c.next_automatic > bench.now()
    old, new = [json.loads(p["input"]) for p in bench.packets[1:]]
    assert new["dossier"]["as_of_utc"] == bench.now().isoformat()
    assert new["dossier_id"] != old["dossier_id"]
    assert new["web_research"] == old["web_research"]
    assert new["dossier"]["reused_research_at_utc"] == NOW.isoformat()
    assert any(r["session"]["quote"]["fresh"] for r in new["dossier"]["markets"])
    bench.step()
    assert len(bench.calls) == 3


@pytest.mark.parametrize("reason", ["again", "expired", "manual", "changed", "reserved"])
def test_no_paid_loop_or_stale_retry(bench, reason):
    c = bench.controller
    if reason == "reserved":
        c.config.trading_preferences = replace(c.config.trading_preferences, ai_daily_limit=4)
        c.set_preferences()
    bench.failures = 2
    bench.step()
    assert len(bench.calls) == 2
    if reason == "changed":
        c.set_followed(c.followed[:-1])
    if reason == "manual":
        bench.step(manual=True)
    bench.elapsed += 901 if reason == "expired" else 300
    bench.step()
    assert c._synthesis_retry is None
    for _ in range(3):
        bench.elapsed += 360
        bench.step()
    assert len(bench.calls) == (3 if reason in ("again", "manual") else 2)
    assert c._allowance.remaining == {"again": 27, "reserved": 2}.get(reason, 28)
    assert not c.v2_book.get("FRANCE_40", "bias")


def _limit(bench, code, *, phase="web", delay=60, times=1):
    send = bench.send

    def reject(url, headers, body, timeout, size):
        nonlocal times
        kind = "web" if "tools" in json.loads(body) else "synthesis"
        if times and kind == phase:
            times -= 1
            bench.calls.append((kind, timeout, headers["X-Client-Request-Id"]))
            error = {"error": {"code": code, "message": "private"}}
            raise HTTPError(
                url,
                429,
                "private",
                {"Retry-After": str(delay)},
                BytesIO(json.dumps(error).encode()),
            )
        return send(url, headers, body, timeout, size)

    bench.send = reject


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("credit_balance_exhausted", "Quota fournisseur épuisé"),
        ("insufficient_quota", "Quota fournisseur épuisé"),
        ("private", "Cause non précisée par le fournisseur"),
    ],
)
def test_manual_success_after_provider_hold_respects_budget_and_settings(bench, code, reason):
    c = bench.controller
    _limit(bench, code)
    bench.step()
    assert c._allowance.remaining == 29
    assert c.next_automatic is None and not c.can_analyze
    assert reason in c.analysis_status and "private" not in c.analysis_status
    if code != "private":
        assert code in c.analysis_status
    bench.step(manual=True)
    bench.elapsed += 310
    c.request_v2_review(c.followed[0], "nouvelle annonce")
    bench.step()
    assert c.next_automatic is None and c.can_analyze and len(bench.calls) == 1
    assert "attendre le" not in c.analysis_status
    bench.step(manual=True)
    assert c._allowance.remaining == 29
    assert c.last_success == bench.now() and "429" not in c.analysis_status
    assert c.next_automatic >= c.last_report.expires_at_utc
    bench.step()
    assert [r[0] for r in bench.calls] == ["web", "web", "synthesis"]


@pytest.mark.parametrize("phase", ["web", "synthesis"])
def test_rate_limit_retry_after_and_no_second_web_for_synthesis(bench, phase):
    c = bench.controller
    _limit(bench, "rate_limit_exceeded", phase=phase, delay=361)
    bench.step()
    assert c.next_automatic == bench.now() + timedelta(seconds=361), c.analysis_status
    bench.elapsed += 360
    c.request_v2_review(c.followed[0], "cours")
    bench.step()
    assert c.last_success is None and not c.can_analyze
    bench.elapsed += 1
    bench.step()
    assert [r[0] for r in bench.calls] == ["web", phase, "synthesis"]
    assert c.last_success == bench.now() and c._allowance.remaining == 27
    assert c.next_automatic > bench.now() and "429" not in c.analysis_status


def test_repeated_rate_limit_stops_auto_even_after_context_change(bench):
    c = bench.controller
    _limit(bench, "rate_limit_exceeded", times=2)
    bench.step()
    assert c.next_automatic == bench.now() + timedelta(minutes=5)
    bench.elapsed += 300
    bench.step()
    c.set_followed(c.followed[:-1])
    bench.elapsed += 310
    c.request_v2_review(c.followed[0], "fait nouveau")
    bench.step()
    assert c.next_automatic is None and c.can_analyze and len(bench.calls) == 2
    assert "automatique suspendu" in c.analysis_status and c._allowance.remaining == 28


def test_material_news_invalidates_cache_but_never_clears_a_provider_hold(bench):
    c = bench.controller
    _limit(bench, "credit_balance_exhausted", phase="synthesis")
    bench.step()
    assert c._cached
    bench.elapsed += 310
    watch = c._watch
    announcement = replace(
        watch.events[-1],
        item_id="test-rate-cut",
        title="ECB cuts interest rates",
        source_url="https://www.ecb.europa.eu/example2",
        observed_at_utc=bench.now(),
        published_at_utc=bench.now(),
    )
    c.set_watch(replace(watch, events=(*watch.events, announcement)))
    assert not c._cached and "automatique suspendu" in c.analysis_status
    bench.step()
    assert c.next_automatic is None and len(bench.calls) == 2


def test_manual_429_and_probe_do_not_spend_or_enable_local_automatic_budget(bench):
    c = bench.controller
    c.config.trading_preferences = replace(
        c.config.trading_preferences,
        market_plans_automatic=False,
    )
    c.set_preferences()
    _limit(bench, "insufficient_quota")
    bench.step(manual=True)
    assert c.next_automatic is None and not c.can_analyze
    bench.elapsed += 60
    bench.step(manual=True)
    assert c.last_success == bench.now() and "429" not in c.analysis_status
    assert c.next_automatic is None
    budget = c._budget.status(max_requests_per_day=30, now_utc=bench.now(), request_count=2)
    assert budget.remaining == 30


def test_long_retry_after_suspends_auto_without_shortening_the_provider_delay(bench):
    c = bench.controller
    _limit(bench, "rate_limit_exceeded", delay=3_601)
    bench.step()
    bench.elapsed += 3_600
    bench.step(manual=True)
    assert not c.can_analyze and c.next_automatic is None
    bench.elapsed += 1
    bench.step()
    assert c.can_analyze and c.next_automatic is None and len(bench.calls) == 1


@pytest.mark.parametrize("reason", ["expired", "reserved"])
def test_synthesis_rate_limit_does_not_repeat_web_or_spend_the_reserve(bench, reason):
    c = bench.controller
    if reason == "reserved":
        c.config.trading_preferences = replace(c.config.trading_preferences, ai_daily_limit=4)
        c.set_preferences()
    _limit(bench, "rate_limit_exceeded", phase="synthesis")
    bench.step()
    bench.elapsed += 901 if reason == "expired" else 360
    bench.step()
    assert c._synthesis_retry is None
    assert [r[0] for r in bench.calls] == ["web", "synthesis"]
    assert c._allowance.remaining == (28 if reason == "expired" else 2)
