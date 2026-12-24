"""Private Intraday 1.1 recording and recovery with synthetic, local-only data."""
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from trading_ig_assistant.app.intraday_journal import (
    LocalJournal,
    history,
    price_bar,
    replay_events,
)
from trading_ig_assistant.domain.analysis import AnalysisCandle
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.demo_calendar import Protection
from trading_ig_assistant.services.historical_timeframe_comparison import MINUTE, Minute
from trading_ig_assistant.services.intraday_context import Bias
from trading_ig_assistant.services.intraday_engine import Context, Quote
from trading_ig_assistant.services.intraday_money import MoneyEvidence
from trading_ig_assistant.services.price_minute_archive import PriceMinute

OWNER = "ig-account:" + "a" * 16
OTHER = "ig-account:" + "b" * 16
GOLD = "CS.D.CFEGOLD.CEF.IP"
TECH = "IX.D.NASDAQ.IEN.IP"
CLOSE = datetime(2026, 12, 21, 9, tzinfo=UTC)
SEC = timedelta(seconds=1)
MS = timedelta(milliseconds=1)


@pytest.fixture()
def archive(tmp_path):
    path = tmp_path / "synthetic.sqlite3"
    store = SQLiteStore(path)
    store.initialize()
    return path, MarketCandleRepository(store), JournalEventRepository(store)


def _chart(repo, i, *, owner=OWNER, env="demo", sides=("bid", "ask"), delay=100 * MS):
    t = CLOSE + i * MINUTE
    for side in sides:
        scope = MarketCandleScope(env, owner, GOLD, ChartPriceBasis(side))
        price = D(100 if side == "bid" else 101)
        assert repo.append_closed(
            scope, Candle(t, price, price, price, price),
            ingested_at_utc=t + MINUTE + delay,
        )


def _price(i, *, owner=OWNER, run="1", delay=100 * MS):
    t = CLOSE + i * MINUTE
    return PriceMinute(
        owner, TECH, "USD", "-", run * 32,
        Candle(t, *([D(100)] * 4)), Candle(t, *([D(101)] * 4)),
        t, t + 50 * SEC, 3, t + MINUTE + delay,
    )._event()


def test_chart_never_crosses_accounts_environments_gaps_or_future_asks(archive):
    path, chart, _ = archive
    _chart(chart, -4)
    _chart(chart, -3, sides=("bid",))
    _chart(chart, -3, owner=OTHER, sides=("ask",))
    _chart(chart, -3, env="live")
    _chart(chart, -2)
    _chart(chart, -1, sides=("bid",))
    _chart(chart, -1, sides=("ask",), delay=4 * SEC)
    _chart(chart, 0)
    pairs = list(history(path, OWNER, (GOLD,), CLOSE + SEC))
    assert [(b.bid.timestamp_utc, s) for b, s in pairs] == [(CLOSE - 2 * MINUTE, "chart")]
    pairs = list(history(path, OWNER, (GOLD,), CLOSE + 5 * SEC))
    assert [b.bid.timestamp_utc for b, _ in pairs] == [CLOSE - 2 * MINUTE, CLOSE - MINUTE]
    assert pairs[-1][0].available == CLOSE + 4 * SEC
    assert pairs[-1][0].bid.close == 100 and pairs[-1][0].ask.close == 101


@pytest.mark.parametrize("epic", [GOLD, TECH])
@pytest.mark.parametrize("delay", [timedelta(0), 145 * MS])
def test_history_includes_exact_receipt_and_nothing_in_advance(archive, epic, delay):
    path, chart, prices = archive
    if epic == GOLD:
        _chart(chart, -1, delay=delay)
    else:
        prices.append(_price(-1, delay=delay))
    receipt = CLOSE + delay
    assert not list(history(path, OWNER, (epic,), receipt - MS))
    for at in (receipt, receipt + MS):
        rows = list(history(path, OWNER, (epic,), at))
        assert len(rows) == 1
        assert rows[0][0].available == receipt


def test_price_keeps_only_last_run_and_does_not_stitch_across_session(archive):
    path, _, prices = archive
    prices.append(_price(-3, run="2"))
    for i in (-2, -1):
        prices.append(_price(i))
    prices.append(_price(0, owner=OTHER))
    prices.append(_price(1))
    with pytest.raises(ValueError):
        price_bar(_price(0, owner=OTHER), OWNER)
    pairs = list(history(path, OWNER, (TECH,), CLOSE + SEC))
    assert [b.bid.timestamp_utc for b, _ in pairs] == [CLOSE - 2 * MINUTE, CLOSE - MINUTE]
    with closing(LocalJournal(path, OWNER)) as journal:
        journal.push("session", (CLOSE + SEC, (TECH,)))
        for pair in pairs:
            journal.push("warm", pair)
        journal.push("minute", price_bar(_price(0, run="3"), OWNER))
        tr = replay_events(journal.db).tracks[TECH]
        assert list(tr.bars) == [CLOSE]
        assert tr.gaps == 1 and not tr.pending and tr.minutes == 1


def _trend(i):
    t = CLOSE + i * MINUTE
    p = D(100) + (i + 1) * D("0.005")
    bid = AnalysisCandle(t, p, p + D("0.50"), p - D("0.50"), p)
    ask = AnalysisCandle(t, p + D("0.1"), p + D("0.60"), p - D("0.40"), p + D("0.1"))
    return Minute(GOLD, bid, ask, t + MINUTE + 145 * MS), "chart"


def _ready(journal):
    journal.push("session", (CLOSE + SEC, (GOLD,)))
    for i in range(-360, 0):
        journal.push("warm", _trend(i))
    journal.push("depth", (GOLD,))
    journal.push("minute", _trend(0))
    journal.push("minute", _trend(0))
    journal.push("minute", _trend(-2))
    t = CLOSE + MINUTE + SEC
    assert journal.engine.tracks[GOLD].pending[5].ready == t - 855 * MS
    return t


def _context(t):
    # Fictional terms to exercise all lanes and nested immutable dataclasses.
    terms = MoneyEvidence(
        epic=GOLD, underlying=GOLD, received_at=t, contract_at=t,
        currency="EUR", point_value=D(1), minimum_size=D("0.1"), size_step=D("0.1"),
        price_step=D("0.01"), min_distance=D("0.1"), max_distance=D(1000),
        fee_per_side=D("0.25"), slippage_points=D(1), budget_eur=D(10),
        margin_fraction=D("0.05"), account_at=t, day_equity_eur=D(10000),
        equity_eur=D(10000), available_eur=D(5000), day_net_eur=D(0), max_positions=3,
        occupied=(), occupied_notional_eur=D(0),
    )
    bias = Bias(GOLD, 1, t, t, t + MINUTE, 30, ("fiction",), "fact", "invalidation", "QUALIFIED")
    hold = Protection("key", "SPOT_GOLD", t + 10 * MINUTE, t + 11 * MINUTE, "fiction", t)
    return Context(GOLD, t, bias=bias, holds=(hold,), evidence=terms)


def _open(journal):
    t = _ready(journal)
    journal.push("context", _context(t))
    quote = Quote(GOLD, D(100), D("100.1"), t, t)
    journal.push("quote", quote)
    journal.push("quote", quote)
    return t


def test_file_restart_restores_exact_replay_and_separates_money_from_theory(tmp_path):
    path = tmp_path / "source.sqlite3"
    with closing(LocalJournal(path, OWNER)) as journal:
        t = _open(journal)
        before = replay_events(journal.db)
        assert before.tracks[GOLD].ctx == _context(t)
        assert before.tracks[GOLD].minutes == 1
        assert sum(r["event"] == "signal" for r in before.records) == 1
        assert sum(r["event"] == "quote" for r in before.records) == 1
        assert {k[1] for k in before.opened} == {
            "D", "B", "syncB", "syncD", "GPT", "eurD", "eurB", "eurGPT",
        }
        local_path = journal.path
        assert not path.exists()
    with closing(LocalJournal(path, OTHER)) as other:
        assert other.path != local_path and not replay_events(other.db).records
    with closing(LocalJournal(path, OWNER)) as journal:
        after = replay_events(journal.db)
        assert after.records == before.records
        assert journal.engine.opened == after.opened == before.opened
        assert journal.engine.tracks == after.tracks == before.tracks
        assert not journal.engine.records
        end = t + 3 * SEC
        journal.push("quote", Quote(GOLD, D(104), D("104.1"), end, end))
        assert replay_events(journal.db, end=end).records == before.records
        result = replay_events(journal.db)
        assert not result.opened and len(result.realized) == 3
        assert all(gain > 0 for gain in result.realized.values())
        for table, monetary in (("theory", False), ("money", True)):
            rows = journal.db.execute(f"SELECT event,lane FROM {table} ORDER BY rowid").fetchall()
            assert rows == [
                (r["event"], r["lane"]) for r in result.records
                if r["lane"].startswith("eur") == monetary
            ]
            assert sum(event == "exit" for event, _ in rows) == (3 if monetary else 5)
    with closing(LocalJournal(path, OWNER)) as journal:
        assert replay_events(journal.db).records == result.records
        assert journal.engine.realized == result.realized
        assert not journal.engine.opened and not journal.engine.records


def test_missing_minute_and_reset_forbid_pending_or_reused_quotes(tmp_path):
    with closing(LocalJournal(tmp_path / "source.sqlite3", OWNER)) as journal:
        t = _ready(journal)
        journal.push("context", _context(t))
        journal.push("minute", _trend(2))
        journal.push("quote", Quote(GOLD, D(100), D("100.1"), t + 2 * MINUTE, t + 2 * MINUTE))
        journal.push("session", (t + 3 * MINUTE, (GOLD,)))
        eng = replay_events(journal.db)
        tr = eng.tracks[GOLD]
        assert tr.gaps == 2 and not tr.pending and not tr.bars and not tr.m15
        assert tr.ctx is None and tr.last is None and tr.last_money is None
        assert not eng.opened and not any(r["event"] == "candidate" for r in eng.records)


def test_gap_cannot_restore_an_unknown_outcome_as_a_profit_after_reconnect(tmp_path):
    path = tmp_path / "source.sqlite3"
    with closing(LocalJournal(path, OWNER)) as journal:
        t = _open(journal)
        journal.push("gap", (GOLD, "interruption"))
        journal.push("session", (t + SEC, (GOLD,)))
        journal.push("quote", Quote(GOLD, D(104), D("104.1"), t + 2 * SEC, t + 2 * SEC))
    with closing(LocalJournal(path, OWNER)) as journal:
        restored = replay_events(journal.db)
        assert restored.opened and all(p.missing for p in restored.opened.values())
        assert len(restored.unknown) == 3 and not any(restored.realized.values())
        exits = [r for r in restored.records if r["event"] == "exit"]
        assert len(exits) == 8 and all(x["price"] is None and x["net_R"] is None for x in exits)
        journal.push("session", (t + 181 * MINUTE, (GOLD,)))
        assert not replay_events(journal.db).opened


def test_same_clock_reading_does_not_move_context_before_earlier_quote(tmp_path):
    with closing(LocalJournal(tmp_path / "source.sqlite3", OWNER)) as journal:
        t = _ready(journal)
        journal.push("quote", Quote(GOLD, D(100), D("100.1"), t, t))
        journal.push("context", _context(t))
        replay = replay_events(journal.db)
        assert replay.tracks[GOLD].ctx == _context(t)
        assert (GOLD, "D") in replay.opened
        assert not any(lane.startswith("eur") for _, lane in replay.opened)
        candidates = [r for r in replay.records if r["event"] == "candidate"]
        assert candidates and all(not r["covered"] for r in candidates)
        assert replay.records[-1]["event"] == "context"


def test_replay_preserves_processing_clock_after_uninteresting_tick(tmp_path):
    with closing(LocalJournal(tmp_path / "source.sqlite3", OWNER)) as journal:
        journal.push("session", (CLOSE + SEC, (GOLD,)))
        for i in range(-360, 0):
            journal.push("warm", _trend(i))
        t = CLOSE + MINUTE + SEC
        journal.push("quote", Quote(GOLD, D(100), D("100.1"), t, t))
        # The M1 was available earlier but processed after the unrelated tick.
        journal.push("minute", _trend(0))
        assert journal.engine.tracks[GOLD].pending[5].ready == t
        replay = replay_events(journal.db)
        assert replay.tracks[GOLD].pending[5].ready == t
        assert [r["utc"] for r in replay.records if r["event"] == "signal"] == [t]


def test_reconnect_cannot_decide_twice_on_same_closed_m5(tmp_path):
    path = tmp_path / "source.sqlite3"
    with closing(LocalJournal(path, OWNER)) as journal:
        t = _ready(journal)
    with closing(LocalJournal(path, OWNER)) as journal:
        assert journal.engine.tracks[GOLD].pending
        journal.push("session", (t, (GOLD,)))
        for i in range(-360, 0):
            journal.push("warm", _trend(i))
        journal.push("minute", _trend(0))
        journal.push("quote", Quote(GOLD, D(100), D("100.1"), t + SEC, t + SEC))
        replay = replay_events(journal.db)
        assert not replay.tracks[GOLD].pending and not replay.opened
        assert sum(r["event"] == "signal" for r in replay.records) == 1
        assert not any(r["event"] == "candidate" for r in replay.records)


def test_tick_releasing_last_reserved_slot_survives_restart(tmp_path):
    path = tmp_path / "source.sqlite3"
    with closing(LocalJournal(path, OWNER)) as journal:
        t = _open(journal)
        journal.push("gap", (GOLD, "interruption"))
        late = t + 181 * MINUTE
        journal.push("quote", Quote(GOLD, D(104), D("104.1"), late, late))
        assert not journal.engine.opened
        released = dict(journal.engine.released)
    with closing(LocalJournal(path, OWNER)) as journal:
        assert journal.engine.now == late
        assert not journal.engine.opened
        assert released == replay_events(journal.db).released
        assert set(released.values()) == {t + 180 * MINUTE}


def test_malformed_price_stops_history_without_falling_back_to_another_source(archive):
    path, _, prices = archive
    prices.append(_price(-2))
    broken = _price(-1)
    broken.payload["ticks"] = 0
    prices.append(broken)
    assert list(history(path, OWNER, (TECH,), CLOSE + SEC)) == [("invalid", TECH)]
