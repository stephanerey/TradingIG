"""Rejeu local du 24 décembre. Le contrôleur Qt utilise deux transports en mémoire."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import pytest
from PyQt5 import QtWidgets
from test_market_plans_cycle import Replay, wait_until
from test_v2_analysis import Review, _prepare, _prices

from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.services.market_plan_retry import ProviderPause
from trading_ig_assistant.services.openai_activity import failure_detail, provider_failure

AT = datetime(2026, 12, 24, 15, 18, tzinfo=UTC)
PARIS = ZoneInfo("Europe/Paris")


def _failure(code, headers=None, kind="requests"):
    data = {"error": {"code": code, "type": kind, "message": "NE_PAS_CONSERVER"}}
    return HTTPError(
        "https://example.invalid",
        429,
        "NE_PAS_CONSERVER",
        headers,
        BytesIO(json.dumps(data).encode()),
    )


class Bench(Replay):
    def __init__(self, path, limit):
        super().__init__(path, automatic=True, limit=limit)
        self.failures = []
        self.web_seconds = self.synthesis_seconds = 0

    def now(self):
        return AT + timedelta(seconds=self.elapsed)

    def send(self, url, headers, body, timeout, size):
        phase = "web" if "tools" in json.loads(body) else "synthesis"
        if self.failures and self.failures[0][0] == phase:
            self.calls.append((phase, timeout, "fictif"))
            raise self.failures.pop(0)[1]
        return super().send(url, headers, body, timeout, size)

    def step(self, *, manual=False):
        c = self.controller
        c.ingest_quote(
            Quote(
                c.references[0][1],
                100,
                101,
                timestamp_ms=int(self.now().timestamp() * 1000),
            )
        )
        if manual:
            c.analyze_now()
        else:
            c._tick()
        wait_until(lambda: c._research is None and c._archive is None)
        if c._pending:
            c._start_archive(read_minutes=False)
            wait_until(lambda: c._archive is None)

    def cycles(self):
        return [
            v.payload for v in self.journal.list_events() if v.event_type == "market_plan_cycle"
        ]


@pytest.fixture
def bench(tmp_path, request):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = Bench(tmp_path / "offline.sqlite", getattr(request, "param", 30))
    try:
        replay.start()
        yield replay
    finally:
        replay.close()
        app.processEvents()


@pytest.mark.parametrize("phase", ["web", "synthesis"])
@pytest.mark.parametrize("headers", [None, {"Retry-After": "9", "retry-after-ms": "420250"}])
@pytest.mark.parametrize(
    "code,category",
    [
        ("rate_limit_exceeded", "rate_limit"),
        ("billing_hard_limit_reached", "spending_limit"),
        ("usage_limit_exceeded", "usage_limit"),
        ("insufficient_quota", "quota"),
        ("NE_PAS_CONSERVER", "unknown_429"),
    ],
)
def test_429_both_phases_at_1618(bench, phase, headers, code, category):
    c = bench.controller
    bench.failures.append((phase, _failure(code, headers)))
    bench.step()
    before = len(bench.calls)
    assert before == (1 if phase == "web" else 2)
    (cycle,) = bench.cycles()
    assert cycle["status"] == "failed"
    assert cycle["phase"] == ("Recherche Web" if phase == "web" else "Synthèse")
    schedule = cycle["scheduling"]
    assert schedule["category"] == category and schedule["type"] == "requests"
    assert schedule["automatic_remaining"] == 30 - before
    assert "NE_PAS_CONSERVER" not in repr(bench.journal.list_events())
    deadline = datetime.fromisoformat(schedule["not_before_utc"])
    if headers:
        assert deadline == AT + timedelta(milliseconds=420250)
        assert deadline.astimezone(PARIS).isoformat() == "2026-12-24T16:25:00.250000+01:00"
    else:
        assert 24_000 <= schedule["delay_ms"] <= 30_000
    assert not c.can_analyze
    # Neither a button nor a new piece of evidence can bypass a provider delay.
    c._prioritize_research(bench.now(), "événement matériel")
    bench.step(manual=True)
    assert len(bench.calls) == before
    if category == "rate_limit":
        due = max(AT + timedelta(minutes=5), deadline)
        assert c.next_automatic == due
        assert cycle["next_due_utc"] == due.isoformat()
        bench.elapsed = (due - AT).total_seconds() - 0.1
        bench.step()
        assert len(bench.calls) == before
        bench.elapsed += 0.1
        bench.step()
        assert [x[0] for x in bench.calls] == (
            ["web", "web", "synthesis"] if phase == "web" else ["web", "synthesis", "synthesis"]
        )
        assert c.analysis and c._allowance.remaining == 27 and not c._provider
    else:
        assert c.next_automatic is None and "429" in c.provider_status
        bench.elapsed = 3600
        for _ in range(3):
            bench.step()
        assert len(bench.calls) == before
        assert "facturé" in c.analysis_status and c.can_analyze
        bench.step(manual=True)
        assert c.analysis and c._allowance.remaining == 30 - before


@pytest.mark.parametrize("bench", [2], indirect=True)
@pytest.mark.parametrize("phase", ["web", "synthesis"])
def test_limit_local_even_after_provider_reopens(bench, phase):
    c = bench.controller
    bench.failures.append((phase, _failure("rate_limit_exceeded", {"Retry-After": "450"})))
    bench.step()
    (cycle,) = bench.cycles()
    assert cycle["scheduling"]["budget_reason"] == "daily_limit"
    assert c.next_automatic == datetime(2026, 12, 25, tzinfo=UTC)
    before = len(bench.calls)
    bench.elapsed = 449
    bench.step(manual=True)
    assert len(bench.calls) == before
    bench.elapsed = 450
    bench.step()
    assert len(bench.calls) == before
    bench.step(manual=True)
    assert c.analysis and len(bench.calls) == 3 and c._allowance.remaining == 2 - before
    # One remaining unit permits only synthesis with the new valid cache.
    if not c._allowance.remaining:
        assert "Budget automatique local" in c.provider_status
    else:
        assert c._cached and c._allowance.remaining == 1


def test_three_failed_attempts_stop_auto_retry(bench):
    bench.failures = [("web", _failure("rate_limit_exceeded")) for _ in range(3)]
    for i in range(6):
        bench.elapsed = 300 * i
        bench.step()
    assert len(bench.calls) == 3 and not bench.controller.next_automatic
    assert [v["scheduling"]["attempt"] for v in bench.cycles()] == [1, 2, 3]
    assert "épuisées" in bench.controller.provider_status


def test_parse_wrapped_http_once_and_fallback_backoff():
    exc = _failure(
        None,
        {
            "Retry-After-Ms": "-3",
            "Retry-After": "Thu, 24 Dec 2026 15:27:00 GMT",
        },
        "rate_limit_error",
    )
    wrapper = RuntimeError("NE_PAS_CONSERVER")
    wrapper.__cause__ = exc
    detail = failure_detail(wrapper)
    failure = provider_failure(wrapper)
    assert failure.category == "rate_limit" and failure.deadline(AT) == AT + timedelta(minutes=9)
    assert failure_detail(exc) == detail
    plain = provider_failure(_failure(None, {"Retry-After": "NaN"}, "rate_limit_error"))
    pause = ProviderPause.after(plain, AT, "Recherche Web", None)
    again = ProviderPause.after(plain, AT, "Recherche Web", pause)
    assert 24 <= (pause.until - AT).total_seconds() <= 30
    assert 48 <= (again.until - AT).total_seconds() <= 60


def test_gpt_request_is_sent_once_in_combined_review(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = Review(tmp_path / "offline.sqlite", automatic=True, limit=30)
    original = replay.send

    def request_level(url, headers, body, timeout, size):
        response = original(url, headers, body, timeout, size)
        if "tools" in json.loads(body):
            return response
        envelope = json.loads(response.body)
        content = envelope["output"][0]["content"][0]
        result = json.loads(content["text"])
        row = next(r for r in result["markets"] if r["market"] == "FRANCE_40")
        row["plan"] = None
        action = next(o for o in row["observations"] if o["field"] == "action")
        action["value"] = "REQUEST_LEVEL"
        anchor = next(k for k in action["evidence"] if k.startswith("M15@"))
        row["observations"].append(
            dict(
                action,
                field="calculation",
                value="VERIFY_STRUCTURE",
                evidence=[anchor],
            )
        )
        content["text"] = json.dumps(result)
        return replace(response, body=json.dumps(envelope).encode())

    replay.send = request_level
    try:
        targets = _prepare(replay)
        c = replay.controller

        def step():
            _prices(replay, targets)
            c._tick()
            wait_until(lambda: c._research is None and c._archive is None)

        step()
        step()
        assert c.v2_book.level_requests and len(c._priority) == 1
        assert c.next_automatic == replay.now() + timedelta(minutes=5)
        assert len(replay.calls) == 2
        replay.elapsed += 300
        step()
        step()
        assert not c._priority and len(replay.calls) == 3
        assert replay.calls[-1][0] == "synthesis"
        dossier = json.loads(replay.packets[-1]["input"])["dossier"]
        row = next(v for v in dossier["markets"] if v["market"] == "FRANCE_40")
        assert row["previous"]["level_request"]["operation"] == "VERIFY_STRUCTURE"
        traces = [
            e.payload for e in replay.journal.list_events() if e.event_type == "market_plan_review"
        ]
        assert len(traces) == 2 and traces[-1]["cause"] == "Dossier reçu"
        assert not any(result.plans for result in c.v2_book.history)
    finally:
        replay.close()
        app.processEvents()


def test_priority_uses_exact_levels_once_and_expires_without_plan(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = Review(tmp_path / "offline.sqlite", automatic=True, limit=30)
    try:
        targets = _prepare(replay)
        c = replay.controller
        _prices(replay, targets)
        c._review_v2(replay.now())
        assert not c._priority
        epic = targets["FRANCE_40"]
        h = c.seance._loaded[epic]
        level = next(z for z in h.levels if z.minutes == 15)
        c.seance._loaded[epic] = replace(h, levels=(*h.levels, replace(level, id="fictif")))
        for _ in range(3):
            c._review_v2(replay.now())
        assert len(c._priority) == 1
        replay.elapsed += 900
        c._review_v2(replay.now())
        assert not c._priority and not replay.calls
        traces = [e.payload for e in c._pending if e.event_type == "market_plan_review"]
        assert [row["remaining_seconds"] for row in traces] == [900, 0]
        assert not c.v2_book.history
    finally:
        replay.close()
        app.processEvents()
