"""Paired PRICE coverage. Entirely synthetic, real Qt signal and file-backed test journal."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from PyQt5 import QtWidgets
from test_gui_v2_selected_market_stream import FakeRestAdapter, FakeStreamAdapter

from scripts.replay_price_minutes import replay
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.qt_market_stream_controller import CatalogueMarketStreamController
from trading_ig_assistant.app.qt_technical_journal import TechnicalJournalWriter
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_data import Quote, opaque_ig_account_ref
from trading_ig_assistant.domain.products import ProductType, TradableProduct
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.manual_demo_execution import DemoQuote
from trading_ig_assistant.services.price_minute_archive import (
    PRICE_EVENT,
    DemoPriceMinutes,
    decode_demo_price,
    load_demo_price_bids,
)
from trading_ig_assistant.services.technical_research_journal import TechnicalResearchRecorder

START = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
DAY = date(2026, 12, 18)
IEN = "IX.D.NASDAQ.IEN.IP"
FWE = "EN.D.CL.FWE3.IP"
REF = "IX.D.NASDAQ.IFD.IP"
ACCOUNT = "DEMO-A"
OWNER = opaque_ig_account_ref(ACCOUNT)


def _stream(env, write, *, tracked=(IEN, FWE, REF)):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    clock = [START]
    runtime = TradingRuntime(now_provider=lambda: clock[0])
    runtime.replace_ig_connection_for_legacy_migration(ActiveIGConnection(
        env, ACCOUNT, [Account(ACCOUNT, "Fixture", "CFD", "EUR")], FakeRestAdapter(),
    ))
    runtime.publish_catalogue(build_catalogue_projection(
        generation_id=runtime.generation_id, query="Offline", generated_at_utc=START,
        products=tuple(TradableProduct(
            epic, "Fixture", ProductType.CASH_OR_DFB, currency="EUR" if epic == FWE else "USD",
            expiry="JAN-27" if epic == FWE else "-",
        ) for epic in (IEN, FWE, REF)),
    ))
    streams = []

    def make_stream(_session, _account, sink):
        streams.append(FakeStreamAdapter(sink))
        return streams[-1]

    controller = CatalogueMarketStreamController(
        runtime, adapter_factory=make_stream, now_provider=lambda: clock[0],
        demo_price_recorder=write, priority_epics=(),
    )
    controller.track_epics(tracked)

    def send(epic, seconds, bid=100, offer=102, *, age=0, **changes):
        clock[0] = START + timedelta(seconds=seconds)
        observed = clock[0] - timedelta(seconds=age)
        quote = Quote(
            epic, bid, offer, timestamp_ms=round(observed.timestamp() * 1000),
            raw={"DLG_FLAG": "DEAL  ", "CURRENCY0": "EUR" if epic == FWE else "USD"},
        )
        streams[-1].sink.on_quote(replace(quote, **changes))
        app.processEvents()

    return controller, streams, send


@pytest.fixture
def journal(tmp_path):
    store = SQLiteStore(tmp_path / "synthetic.sqlite")
    store.initialize()
    return store, JournalEventRepository(store)


def test_paired_price_to_sqlite_and_offline_replay_with_no_extra_subscription(journal):
    store, repo = journal
    writer = TechnicalJournalWriter(
        TechnicalResearchRecorder(store, store_initialized=True), price_journal=repo,
    )
    controller, adapters, send = _stream(IGEnvironment.DEMO, writer.record_price)
    try:
        for i in range(4):
            send(IEN, 60 * i + 1, 200, 202, age=0.25)
            send(IEN, 60 * i + 5, 210, 211)
            send(IEN, 60 * i + 10, 190, 195)
            send(IEN, 60 * i + 20, 201, 202)
            send(FWE, 60 * i + 23, 30, 31)
            send(REF, 60 * i + 24)
        assert len(adapters) == 1
        assert adapters[0].subscriptions == [[IEN, FWE, REF]]
        assert not adapters[0].chart_subscriptions
        assert not adapters[0].individual_market_subscriptions
    finally:
        controller.stop()
        writer.close()
        assert writer.wait(5000)
    events = repo.list_events()
    assert len(events) == 4  # First partial and last in-progress buckets are never stored.
    assert {e.event_type for e in events} == {PRICE_EVENT}
    assert [e.instrument_id for e in events] == [IEN, FWE, IEN, FWE]
    assert all(ACCOUNT not in str(e) + json.dumps(e.payload) for e in events)
    m1 = decode_demo_price(events[0])
    assert m1 is not None
    assert m1.first == START + timedelta(seconds=60.75)
    assert m1.last == START + timedelta(seconds=80)
    assert m1.available == START + timedelta(seconds=121)
    assert m1.ticks == 4
    assert m1.bid.timestamp == START + MINUTE
    assert (m1.bid.open, m1.bid.high, m1.bid.low, m1.bid.close) == (200, 210, 190, 201)
    assert (m1.ask.open, m1.ask.high, m1.ask.low, m1.ask.close) == (202, 211, 195, 202)
    with store.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM market_candles").fetchone()[0] == 0
    assert not load_demo_price_bids(repo, OWNER, IEN, as_of_utc=START + 2 * MINUTE)
    assert load_demo_price_bids(repo, OWNER, IEN, as_of_utc=m1.available) == (m1.bid,)
    assert not load_demo_price_bids(repo, OWNER, REF, as_of_utc=START + 4 * MINUTE)
    assert not load_demo_price_bids(
        repo, opaque_ig_account_ref("OTHER"), IEN, as_of_utc=START + 4 * MINUTE,
    )
    result = replay(store.path, DAY, DAY + timedelta(days=1))
    assert result["counts"] == {"recorded": 4, "paired_minutes": 4, "paired_ticks": 10}
    assert not result["missing_epics"]
    assert {(r["epic"], r["expiry"], r["currency"]) for r in result["normalized_risk_only"]} == {
        (IEN, "-", "USD"), (FWE, "JAN-27", "EUR"),
    }
    assert OWNER not in json.dumps(result) and m1.run not in json.dumps(result)
    assert all(r["minutes"] == 2 for r in result["normalized_risk_only"])
    assert all(
        r["resolutions"]["M1"]["available"]["ready"] == 0
        for r in result["normalized_risk_only"]
    )


@pytest.mark.parametrize("env", (IGEnvironment.LIVE, IGEnvironment.DEMO))
def test_no_live_unfollowed_or_invalid_price_archiving(env):
    events = []
    controller, adapters, send = _stream(env, events.append, tracked=(IEN,))
    try:
        controller.focus_contract(FWE)
        assert FWE in controller.subscribed_epics
        for i in range(3):
            send(FWE, 60 * i + 1)
            send(IEN, 60 * i + 2, offer=None)
            send(IEN, 60 * i + 3, bid=None)
            send(IEN, 60 * i + 4, offer=90)
            send(IEN, 60 * i + 5, raw={"DELAY": "1"})
            send(IEN, 60 * i + 6, raw={"CURRENCY0": "EUR"})
            send(IEN, 60 * i + 7, snapshot=True)
            send(IEN, 60 * i + 8, age=40)
            send(IEN, 60 * i + 9, age=-1)
            send(IEN, 60 * i + 10, timestamp_ms=None)
        assert not events
        for i in range(3, 5):
            send(IEN, 60 * i + 11)
        assert not events
        send(IEN, 311)
        assert len(events) == int(env is IGEnvironment.DEMO)
        controller.stop()
        controller.track_epics((IEN,))
        assert adapters[-2].stopped == 1
        send(IEN, 371)
        send(IEN, 431)
        assert len(events) == int(env is IGEnvironment.DEMO)
    finally:
        controller.stop()


def _pair(t, price):
    return DemoQuote(D(price), D(price) + 1, t, t)


def test_no_bridging_holes_expiry_change_or_out_of_order_ticks(journal):
    store, repo = journal
    watch = DemoPriceMinutes()

    def feed(minute, expiry="-"):
        t = START + MINUTE * minute
        event = watch.update(OWNER, IEN, "USD", expiry, _pair(t, 100 + minute), now=t)
        if event:
            repo.append(event)
        return event

    assert not feed(0) and not feed(1)
    event = feed(2)
    assert event
    stale = START + 2 * MINUTE - timedelta(seconds=1)
    assert watch.update(
        OWNER, IEN, "USD", "-", _pair(stale, 999), now=START + 2 * MINUTE,
    ) is None
    assert decode_demo_price(feed(3)).bid.close == 102
    assert not feed(5) and not feed(6) and feed(7)
    assert not feed(8, "JAN") and not feed(9, "JAN") and feed(10, "JAN")
    bids = load_demo_price_bids(repo, OWNER, IEN, as_of_utc=START + 10 * MINUTE)
    assert [b.close for b in bids] == [109]
    result = replay(store.path, DAY, DAY + timedelta(days=1))
    assert [r["minutes"] for r in result["normalized_risk_only"]] == [2, 1, 1]
    assert result["missing_epics"] == [FWE]
    assert not decode_demo_price(replace(event, event_type="technical_analysis_evaluated"))
    assert not decode_demo_price(replace(event, account_ref=OWNER))
    assert not decode_demo_price(replace(event, timestamp_utc=START + MINUTE))
    for payload in [
        {"source": "CHART"}, {"environment": "live"}, {"ask": ["1"] * 4},
        {"bid": ["NaN"] * 4}, {"ticks": 0}, {"first": "bad-date"}, {"extra": True},
    ]:
        assert not decode_demo_price(replace(event, payload={**event.payload, **payload}))


def test_long_price_run_replays_all_resolutions_without_reusing_chart(journal):
    store, repo = journal
    watch = DemoPriceMinutes()
    events = []
    for i in range(392):
        t = START + MINUTE * i
        event = watch.update(OWNER, IEN, "USD", "-", _pair(t, 200 + i % 30), now=t)
        if event:
            events.append(event)
    repo.append_many(tuple(events))
    result = replay(store.path, DAY, DAY + timedelta(days=1))
    assert result["counts"]["paired_minutes"] == 390
    assert result["missing_epics"] == [FWE]
    run, = result["normalized_risk_only"]
    all_resolutions = run["resolutions"]
    assert all_resolutions.keys() == {"M1", "M5", "M15"}
    counts = [row["matched"]["ready"] for row in all_resolutions.values()]
    assert counts == [2, 2, 2]
    summary = {
        res: {field: row["available"][field] for field in (
            "ready", "median_atr14", "episodes", "not_entered", "entered", "closed",
        )} | {"matched": row["matched"]["ready"]}
        for res, row in all_resolutions.items()
    }
    assert len({r["median_atr14"] for r in summary.values()}) == 3
    print(json.dumps({"synthetic": True, "source": "PRICE", "minutes": 390, "results": summary},
                     default=str))


def test_price_queue_rejects_non_price_commands_and_drains_following_minute(journal):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store, repo = journal
    writer = TechnicalJournalWriter(
        TechnicalResearchRecorder(store, store_initialized=True), price_journal=repo,
    )
    watch = DemoPriceMinutes()
    for i in range(3):
        t = START + MINUTE * i
        event = watch.update(OWNER, IEN, "USD", "-", _pair(t, 100), now=t)
    assert event
    failed = []
    writer.failed.connect(lambda: failed.append(True))
    try:
        writer.record_price(replace(event, event_type="other"))
        writer.record_price(event)
    finally:
        writer.close()
        assert writer.wait(5000)
    app.processEvents()
    assert failed == [True]
    assert tuple(repo.list_events()) == (event,)
