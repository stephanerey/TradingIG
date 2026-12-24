"""V2 automatic timeouts with an isolated clock, SQLite budget and fake wire."""

import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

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
