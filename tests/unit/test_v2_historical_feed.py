"""V2 historical reads. All quotes, accounts, catalogues and HTTP responses are fictitious."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from trading_ig_assistant.adapters.ig_rest import (
    IG_DEMO_BASE_URL,
    HttpResponse,
    IGRestAdapter,
    IGSession,
)
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.session_archive import expiry_since, load_history
from trading_ig_assistant.app.session_backfill import SessionBackfill
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.cfd_catalogue_evidence import catalogue_evidence
from trading_ig_assistant.services.session_history import Bar, build_history
from trading_ig_assistant.v2.analysis_packet import make_payload, technical, verify_packet

T = datetime(2026, 12, 22, 18, 46, tzinfo=UTC)
ROLLED = datetime(2026, 12, 21, 20, 41, 21, tzinfo=UTC)
OIL = "EN.D.CL.FWE3.IP"
FR = "IX.D.CAC.IMF.IP"
ACCOUNT = opaque_ig_account_ref("fictif")
SCOPE = (8, "demo", ACCOUNT)
H, M = timedelta(hours=1), timedelta(minutes=1)


def _bar(t, n=60, source="CHART", value=100):
    p = D(value)
    return Bar(t, t + n * M, n, p, p + 2, p - 1, p + 1, source)


def test_observed_trend_does_not_fill_or_bridge_missing_closes():
    start = datetime(2026, 12, 14, 23, tzinfo=UTC)
    # Six sessions of twenty complete hours, with four unverified hours every day.
    rows = [_bar(start + i * H, value=100 + i) for i in range(144) if i % 24 < 20]
    rows.extend(_bar(start + i * 5 * M, 5) for i in range(32) if i != 29)
    history = build_history(FR, "-", rows, start + 144 * H)
    result = technical(history)
    for frame, expected, continuous in (("H1", 120, 20), ("H4", 30, 5)):
        stats = result["indicators"][frame]
        assert stats["observed_count"] == expected
        assert D(stats["observed_ema9"]) > D(stats["observed_ema21"])
        assert stats["observed_trend"] == "↑" and stats["breaks"] == 5
        assert stats["state"] == "WARMING_UP" and stats["bars"] == continuous
        assert stats["trend"] is stats["ema21"] is None
    assert history.partial and any(g.kind == "unknown" for g in history.gaps)
    assert "observed_trend" not in result["indicators"]["M5"]


def _price(at, **extra):
    return dict(
        snapshotTimeUTC=at.strftime("%Y-%m-%dT%H:%M:%S"),
        openPrice={"bid": 100},
        closePrice={"bid": 101},
        highPrice={"bid": 102},
        lowPrice={"bid": 99},
        **extra,
    )


class _Http:
    def __init__(self):
        self.requests = []
        self.remaining = 2500
        self.status = 200

    def request(self, method, url, *, headers, json_body, timeout):
        query = parse_qs(urlparse(url).query)
        resolution = query["resolution"][0]
        self.requests.append((method, url.partition("?")[0], headers["VERSION"], query))
        if self.status != 200:
            return HttpResponse(self.status, {}, {"errorCode": "fictitious"})
        if resolution == "HOUR":
            prices = [
                _price(ROLLED.replace(minute=0, second=0)),  # Starts before the attestation.
                _price(T.replace(hour=17, minute=0)),
                _price(T.replace(minute=0)),  # In progress at request time.
                _price(T.replace(hour=16, minute=0), expiry="JAN-27"),
                _price(T.replace(hour=15, minute=0), epic="CC.D.CL.UEF.IP"),
                {"snapshotTime": "2026/12/22 14:00:00"},
                {**_price(T.replace(hour=13, minute=0)), "openPrice": {"ask": 100}},
            ]
        else:
            prices = [_price(T.replace(minute=m)) for m in (30, 35, 40, 45)]
        return HttpResponse(
            200,
            {},
            {
                "resolution": resolution,
                "prices": prices,
                "metadata": {"allowance": {"remainingAllowance": self.remaining}},
            },
        )


@pytest.fixture
def context(tmp_path):
    path = tmp_path / "test.sqlite"
    store = SQLiteStore(path)
    store.initialize()
    for expiry, at in (
        ("JAN-27", ROLLED - H),
        ("APR-27", ROLLED),
        ("APR-27", T - M),
        ("MAY-27", T + M),
    ):
        JournalEventRepository(store).append(
            catalogue_evidence(
                IGEnvironment.DEMO,
                OIL,
                {"instrument": {"epic": OIL, "expiry": expiry}},
                source="detail_v3",
                observed_at=at,
            )
        )
    http = _Http()
    adapter = IGRestAdapter(IGEnvironment.DEMO, http_client=http)
    adapter._session = IGSession("fake", "fake", "fictif")
    connection = SimpleNamespace(
        environment=IGEnvironment.DEMO,
        current_account_id="fictif",
        adapter=adapter,
    )
    catalogue = SimpleNamespace(
        generation_id=8,
        rows=[
            SimpleNamespace(
                epic=epic,
                expiry=expiry,
                exact_identity=True,
                product_type="cash_or_dfb",
                status="OFFLINE",
            )
            for epic, expiry in [(OIL, "APR-27"), (FR, "-")]
        ],
    )
    runtime = SimpleNamespace(
        generation_id=8,
        active_ig_connection=connection,
        read_catalogue=lambda: catalogue,
    )
    worker = SessionBackfill(runtime, path, lambda: T + M)
    return path, http, runtime, worker, load_history(path, ACCOUNT, OIL, "APR-27", T)


def test_exact_ig_history_no_previous_expiry_no_live_no_lookahead(context):
    path, http, runtime, worker, history = context
    assert not history.bars and expiry_since(path, OIL, "APR-27", T) == ROLLED
    assert expiry_since(path, OIL, "JAN-27", T) is None
    cancel = Event()
    assert worker.fetch((8, "live", ACCOUNT), history, cancel) is None
    assert worker.fetch((7, "demo", ACCOUNT), history, cancel) is None
    assert worker.fetch((8, "demo", "other"), history, cancel) is None
    cancel.set()
    assert worker.fetch(SCOPE, history, cancel) is None
    assert not http.requests
    supplement = worker.fetch(SCOPE, history, Event())
    assert [r[:3] for r in http.requests] == [("GET", f"{IG_DEMO_BASE_URL}/prices/{OIL}", "3")] * 2
    assert [r[3]["max"] for r in http.requests] == [["96"], ["23"]]
    assert [b.minutes for b in supplement.bars] == [5, 5, 5, 60]
    assert all(b.ready == T + M and b.start >= ROLLED and b.end <= T for b in supplement.bars)
    assert worker.fetch(SCOPE, history, Event()) is supplement and len(http.requests) == 2
    for account, epic, expiry, now, environment in (
        (ACCOUNT, OIL, "APR-27", T, "demo"),
        (ACCOUNT, OIL, "JAN-27", T + M, "demo"),
        (ACCOUNT, OIL, "APR-27", T + M, "live"),
        ("other", OIL, "APR-27", T + M, "demo"),
        (ACCOUNT, FR, "-", T + M, "demo"),
    ):
        assert not load_history(
            path, account, epic, expiry, now, environment=environment, supplement=supplement
        ).bars
    merged = load_history(path, ACCOUNT, OIL, "APR-27", T + M, supplement=supplement)
    assert merged.counts == {"M1": 0, "M5": 3, "M15": 1, "H1": 1}
    assert all(b.source.startswith("REST") for b in merged.bars)
    assert merged.partial and all(not b.ask for b in merged.bars)
    assert any("APR-27" in issue for issue in merged.issues)
    runtime.read_catalogue().rows[0].expiry = "MAY-27"
    assert worker.fetch(SCOPE, history, Event()) is None


def test_rest_never_replaces_existing_local_m5_confirmation():
    start = T.replace(minute=30)
    rows = [_bar(start + i * M, 1, "PRICE", value=101) for i in range(5)]
    rows.extend(_bar(start + i * 5 * M, 5, "REST", value=99) for i in range(3))
    result = build_history(OIL, "APR-27", rows, T)
    assert [b.close for b in result.bars if b.minutes == 5] == [102, 100, 100]
    # An independent complete native set can now describe M15, never replace local M5.
    (m15,) = [b for b in result.bars if b.minutes == 15]
    assert m15.source == "REST/M5" and m15.close == 100
    assert not build_history(OIL, "APR-27", rows[:-1], T).counts["M15"]


@pytest.mark.parametrize("status", (200, 429))
def test_historical_quota_is_shared_across_markets(context, status):
    path, http, _, worker, history = context
    http.remaining, http.status = 0, status
    worker.fetch(SCOPE, history, Event())
    next_market = worker.fetch(SCOPE, load_history(path, ACCOUNT, FR, "-", T), Event())
    assert len(http.requests) == 1 and not next_market.bars
    assert any("Budget" in issue for issue in next_market.issues)


def test_v2_feed_background_backfill_retains_offline_quote_isolation(context):
    from PyQt5 import QtCore, QtWidgets

    from trading_ig_assistant.app.qt_session_feed import SessionFeed

    path, http, runtime, _, _ = context
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    owner = QtCore.QObject()
    owner._now = lambda: T
    owner._session = SCOPE
    owner._stream_live = True
    owner.quotes = {OIL: SimpleNamespace(delayed=False)}
    owner.catalogue = runtime.read_catalogue().rows
    feed = SessionFeed(owner, path)
    try:
        feed.attach_history(runtime)
        feed.v2_monitoring = True
        feed._scope = SCOPE
        feed._targets = {OIL: (SimpleNamespace(value="US_CRUDE"), "APR-27")}
        for _ in range(4):
            feed._archive(T)
            for f in feed._pending.values():
                f.result(timeout=3)
            for future, _ in feed._fetching.values():
                future.result(timeout=3)
        data = feed.inputs(T)["US_CRUDE"]
        assert data.history.counts["M5"] == 3 and data.quote(T) is None
        assert app and len(http.requests) == 2
        dossier = {
            "as_of_utc": T.isoformat(),
            "markets": [
                {"market": "US_CRUDE", "contracts": [{"contract_id": OIL, "expiry": "APR-27"}]}
            ],
        }
        payload = make_payload({"model": "fixture"}, dossier, feed.inputs(T), {}, None, T)
        packet = verify_packet(json.dumps(payload).encode())
        session = packet["dossier"]["markets"][0]["session"]
        assert session["partial"] and session["quote"] is None
        assert "REST" in session["provenance"] and "REST" in session["expiry_proof"]
        assert session["sent"] == {"M5": 3, "M15": 1, "H1": 1, "H4": 0}
        assert session["expiry"] == "APR-27" and session["epic"] == OIL
        assert ACCOUNT not in payload["input"]
        feed.reset()
        assert not feed.inputs(T) and not feed._fetching and not feed._supplements
    finally:
        feed.close()
