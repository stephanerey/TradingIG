"""Synthetic DEMO PRICE updates through the real Qt bridge and runtime."""

from dataclasses import replace
from datetime import timedelta

import pytest
from test_demo_price_minute_archive import FWE, IEN, MINUTE, OWNER, START, _stream

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.market_data import Quote
from trading_ig_assistant.services.price_minute_archive import PriceMinute, decode_demo_price


def _oil_metadata(controller, **changes):
    runtime = controller._runtime
    snapshot = runtime.read_catalogue()
    rows = tuple(
        replace(row, **changes) if row.epic == FWE else row for row in snapshot.rows
    )
    assert runtime.publish_catalogue(replace(snapshot, rows=rows))


def _quote(send, second, *, status="UNIVERSE", currency="EUR", **kwargs):
    raw = {"DLG_FLAG": status, "CURRENCY0": currency}
    send(FWE, second, raw=raw, **kwargs)


@pytest.fixture
def oil():
    archived, intraday, display = [], [], []
    controller, adapters, send = _stream(IGEnvironment.DEMO, archived.append, tracked=(FWE,))
    controller.intraday_observation.connect(lambda value, _: intraday.append(value))
    controller.indicative_minute.connect(display.append)
    _oil_metadata(controller, exact_identity=True)
    try:
        yield controller, send, archived, intraday, display
        assert len(adapters) == 1
        assert adapters[0].subscriptions == [[FWE]]
        assert not adapters[0].chart_subscriptions
        assert not adapters[0].individual_market_subscriptions
    finally:
        controller.stop()


@pytest.mark.parametrize("status", ["UNIVERSE", "OFFLINE"])
def test_current_exact_pair_closes_only_one_ephemeral_eur_minute(oil, status):
    controller, send, archived, intraday, display = oil
    _quote(send, 5, status=status)
    _quote(send, 62, status=status, bid=8010, offer=8012, age=0.25)
    _quote(send, 88, status=status, bid=8021, offer=8024)
    runtime = controller._runtime
    pair = runtime.read_scanner_cfd_quote(
        runtime.generation_id, runtime.active_ig_connection, FWE, "EUR",
    )
    assert pair is not None
    assert pair.received_at_utc == pair.observed_at_utc == START + timedelta(seconds=88)
    assert pair.spread_at(pair.received_at_utc) == 3
    assert not display
    _quote(send, 121, status=status)
    (bar,) = display
    assert isinstance(bar, PriceMinute)
    assert bar.series[:4] == (OWNER, FWE, "EUR", "JAN-27")
    assert bar.first == START + timedelta(seconds=61.75)
    assert bar.last == START + timedelta(seconds=88)
    assert bar.ticks == 2 and bar.available == START + timedelta(seconds=121)
    assert bar.bid.timestamp == bar.ask.timestamp == START + MINUTE
    assert (bar.bid.open, bar.bid.close, bar.ask.open, bar.ask.close) == (8010, 8021, 8012, 8024)
    assert not archived and not intraday


@pytest.mark.parametrize("changes", [
    {"bid": None}, {"offer": None}, {"bid": 104}, {"snapshot": True},
    {"age": 45}, {"age": -1}, {"timestamp_ms": None}, {"currency": "USD"},
    {"status": "SUSPENDED"}, {"status": "CLOSED"},
])
def test_invalid_pairs_never_fill_a_missing_minute(oil, changes):
    _, send, archived, intraday, display = oil
    _quote(send, 1)
    _quote(send, 62, **changes)
    _quote(send, 121)
    _quote(send, 181)
    assert not display and not archived and not intraday


def test_delayed_break_and_partial_ticks_cannot_reuse_previous_sides(oil):
    _, send, archived, intraday, display = oil
    _quote(send, 1)
    _quote(send, 61)
    send(FWE, 65, raw={"DLG_FLAG": "UNIVERSE", "CURRENCY0": "EUR", "DELAY": "1"})
    _quote(send, 121)
    _quote(send, 181, bid=8000, offer=8003)
    _quote(send, 185, bid=8001, offer=None)
    _quote(send, 186, bid=None, offer=8004)
    _quote(send, 188, bid=8002, offer=8005)
    _quote(send, 189, bid=7000, offer=7001, age=2)
    _quote(send, 241)
    (bar,) = display
    assert bar.ticks == 2 and bar.bid.timestamp == START + 3 * MINUTE
    assert (bar.bid.low, bar.bid.close, bar.ask.low, bar.ask.close) == (8000, 8002, 8003, 8005)
    assert not archived and not intraday


@pytest.mark.parametrize("changes", [
    {"exact_identity": False}, {"expiry": None}, {"currency": "USD"},
])
def test_only_identified_eur_contracts_can_be_drawn(oil, changes):
    controller, send, archived, intraday, display = oil
    _oil_metadata(controller, **changes)
    for second in (1, 61, 121):
        _quote(send, second, currency=changes.get("currency", "EUR"))
    assert not display and not archived and not intraday


def test_dealing_state_and_expiry_changes_restart_both_accumulators(oil):
    controller, send, archived, intraday, display = oil
    _quote(send, 1)
    _quote(send, 61)
    _oil_metadata(controller, expiry="MAR-27")
    _quote(send, 121)
    _quote(send, 181)
    assert not display and not archived and not intraday
    for second in (241, 301, 361):
        _quote(send, second, status="DEAL  ")
    assert len(archived) == 1 and not display
    assert decode_demo_price(archived[0]).bid.timestamp == START + 5 * MINUTE
    assert len(intraday) == 4 and intraday[-1] == archived[0]
    assert all(isinstance(tick, Quote) for tick in intraday[:-1])
    for second in (366, 421, 481):
        _quote(send, second)
    assert len(archived) == 1 and len(intraday) == 4
    assert len(display) == 1 and display[0].bid.timestamp == START + 7 * MINUTE


@pytest.mark.parametrize(("environment", "epic"), [
    (IGEnvironment.DEMO, IEN), (IGEnvironment.LIVE, FWE),
])
def test_other_epic_or_live_is_never_an_indicative_oil_source(environment, epic):
    archived, display = [], []
    controller, _, send = _stream(environment, archived.append, tracked=(epic,))
    controller.indicative_minute.connect(display.append)
    try:
        _oil_metadata(controller, exact_identity=True)
        for second in (1, 61, 121):
            send(epic, second, raw={"DLG_FLAG": "UNIVERSE", "CURRENCY0": "EUR"})
        assert not display and not archived
    finally:
        controller.stop()
