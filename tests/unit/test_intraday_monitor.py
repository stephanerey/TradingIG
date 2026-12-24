"""Acceptance test on paired, synthetic bars. No app, credential, service or broker required."""

import socket
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.adapters.openai_market_context import OpenAIResponsesMarketContextProvider
from trading_ig_assistant.app.intraday_journal import replay_events
from trading_ig_assistant.app.intraday_monitor import IntradayMonitor
from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.services.demo_calendar import Protection
from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, Minute
from trading_ig_assistant.services.intraday_engine import Context, IntradayEngine, Quote
from trading_ig_assistant.services.intraday_money import MoneyEvidence
from trading_ig_assistant.services.intraday_signal import Setup
from trading_ig_assistant.services.manual_demo_execution import DemoQuote, ManualDemoExecution

EPIC = "IX.D.CAC.IMF.IP"
BASE = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
SEC = timedelta(seconds=1)


def paired(i):
    at = BASE + i * MINUTE

    def bar(value):
        return AnalysisCandle(at, value, value + D(".5"), value - D(".5"), value)

    p = D("100") + D("0.005") * (i + 1)
    return Minute(EPIC, bar(p), bar(p + D(".1")), at + MINUTE + SEC)


def evidence(at):
    return MoneyEvidence(
        epic=EPIC,
        received_at=at,
        underlying="FRANCE_40",
        currency="EUR",
        point_value=D(1),
        minimum_size=D(".1"),
        size_step=D(".1"),
        price_step=D(".01"),
        min_distance=D(".1"),
        max_distance=D(1000),
        fee_per_side=D(".1"),
        slippage_points=D(1),
        budget_eur=D(10),
        margin_fraction=D(".05"),
        account_at=at,
        contract_at=at,
        day_equity_eur=D(10000),
        equity_eur=D(10000),
        available_eur=D(5000),
        day_net_eur=D(0),
        max_positions=1,
        occupied=(),
        occupied_notional_eur=D(0),
    )


def test_full_flow_offline_with_replay_and_new_favourite(tmp_path, monkeypatch):
    attempted = []

    def forbidden(*args, **kwargs):
        attempted.append("unexpected")
        raise AssertionError("I/O interdit")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(ManualDemoExecution, "submit", forbidden)
    monkeypatch.setattr(OpenAIResponsesMarketContextProvider, "analyze", forbidden)
    path = tmp_path / "series.sqlite3"
    observer = IntradayMonitor(path, clock=lambda: BASE + MINUTE + SEC + SEC / 2)
    try:
        observer.scope("test", (EPIC,), BASE - 360 * MINUTE)
        for i in range(-360, 0):
            observer.minute(paired(i))
        at = BASE + MINUTE + SEC
        observer.context(EPIC, None, (), "QUOTA", evidence(at), at)
        observer.minute(paired(0))

        def tick(t, p):
            observer.quote(EPIC, DemoQuote(D(p), D(p) + D(".1"), t, t))

        tick(at, 100)
        tick(at + SEC / 4, 99)
        observer._queue.join()
        assert "premier" in observer.snapshot()[0].next_step
        tick(at + SEC, 100)
        observer._queue.join()
        (row,) = observer.snapshot()
        assert row.side == "Achat" and "simulé en cours" in row.reason
        assert "quantité 3,4" in row.money and "quota" in row.advice
        assert "apport IA non mesurable" in row.detail
        observer.scope("test", (EPIC, "CS.D.CFEGOLD.CEF.IP"), at + 2 * SEC)
        observer._queue.join()
        assert "simulé en cours" in observer.snapshot()[0].reason
        tick(at + 3 * SEC, 104)
        observer._queue.join()
        assert "Dernière sortie D" in observer.snapshot()[0].detail
    finally:
        observer.close()
    assert not attempted and not path.exists()
    with closing(sqlite3.connect(next(tmp_path.glob("intraday*.sqlite3")))) as db:
        eng = replay_events(db)
        assert not eng.opened
        assert any(r["event"] == "decision" and r["ready"] == at + SEC / 2 for r in eng.records)
        assert sum(r["event"] == "candidate" and r["lane"] == "D" for r in eng.records) == 1
        money = [r for r in eng.records if r["lane"] == "eurD"]
        assert money[0]["money"]["quantity"] == D("3.4")
        assert money[1]["net_eur"] == D("9.894")
        assert money[1]["status"] == "limit_gap"
        assert not any(r["event"] == "gap" for r in eng.records)


def open_path():
    eng = IntradayEngine()
    eng.tracks[EPIC].pending[5] = Setup(
        EPIC, BASE, BASE + MINUTE, BASE + 5 * MINUTE, 1, "trend_follow", D(99), D(101), D(2), D(4)
    )
    t = BASE + 2 * MINUTE
    eng.quote(Quote(EPIC, D(100), D("100.1"), t, t))
    return eng


def test_stale_price_cannot_value_deadline_and_absent_price_is_unknown():
    eng = open_path()
    t = eng.opened[EPIC, "D"].deadline
    eng.quote(Quote(EPIC, D(100), D("100.1"), t - SEC, t))
    assert (EPIC, "D") in eng.opened
    eng.advance(t + MINUTE)
    assert not eng.opened
    assert all(r["net_R"] is None for r in eng.records if r["event"] == "exit")


def test_suspension_between_context_and_entry_still_requires_a_new_m5():
    eng = IntradayEngine()
    hold = Protection(
        "event", "FRANCE_40", BASE + 3 * MINUTE, BASE + 6 * MINUTE, "Test", BASE + MINUTE
    )
    eng.context(Context(EPIC, BASE + MINUTE, holds=(hold,)))
    closed = BASE + 5 * MINUTE
    eng.tracks[EPIC].pending[5] = Setup(
        EPIC,
        closed,
        closed + MINUTE,
        closed + 5 * MINUTE,
        1,
        "trend_follow",
        D(99),
        D(101),
        D(2),
        D(4),
    )
    eng.quote(Quote(EPIC, D(100), D("100.1"), closed + 2 * MINUTE, closed + 2 * MINUTE))
    assert not eng.opened
    assert "après suspension" in eng.tracks[EPIC].reason


@pytest.mark.parametrize("lane", ["D", "B", "GPT", "syncB", "syncD"])
def test_one_missing_minute_reserves_until_cap(lane):
    eng = open_path()
    t = eng.opened[EPIC, lane].deadline
    eng.interrupt(EPIC, "test")
    eng.advance(t - SEC)
    assert eng.opened[EPIC, lane].missing
    eng.advance(t)
    assert (EPIC, lane) not in eng.opened
    assert eng._busy(EPIC, lane, t) == "previous_signal"
    assert not eng._busy(EPIC, lane, t + 5 * MINUTE)
