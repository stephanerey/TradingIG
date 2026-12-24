"""Worker-side read-only account renewal on synthetic IG wire data."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.unit.test_ig_manual_demo import ACCOUNT, NOW, _rest
from trading_ig_assistant.adapters.ig_rest import HttpResponse, ig_base_url
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.account_projection import build_account_header_projection
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import AccountMetricsUpdate, opaque_ig_account_ref
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.runtime import Session


class Gateway:
    def __init__(self):
        self.now = NOW
        self.reads = 0
        self.interrupt = None
        self.balances = dict(balance=3200, available=3050, profitLoss=-15, deposit=135)
        self.rows = [
            dict(
                accountId=ACCOUNT,
                accountName="Fictif",
                accountType="CFD",
                currency="EUR",
                preferred=True,
                status="ENABLED",
                balance=self.balances,
            )
        ]

    def request(self, method, url, *, headers, json_body, timeout):
        base = ig_base_url(IGEnvironment.DEMO)
        if method != "GET" or not url.startswith(base) or json_body is not None:
            pytest.fail("Only a simulated GET on DEMO is allowed")
        path = url.removeprefix(base)
        if path == "/positions":
            data = {"positions": []}
        elif path == "/workingorders":
            data = {"workingOrders": []}
        elif path == "/accounts":
            self.reads += 1
            if self.interrupt:
                self.interrupt()
            data = {"accounts": self.rows}
        else:
            pytest.fail("Unexpected route")
        return HttpResponse(200, {}, data)

    def advance(self, seconds):
        self.now = NOW + timedelta(seconds=seconds)


@pytest.fixture
def desk(tmp_path):
    gateway = Gateway()
    runtime = TradingRuntime(now_provider=lambda: gateway.now)
    rest = _rest(gateway)
    conn = ActiveIGConnection(IGEnvironment.DEMO, ACCOUNT, rest.get_accounts(), rest)
    runtime.replace_ig_connection_for_legacy_migration(conn)
    n = runtime.begin_generation()
    header = build_account_header_projection(
        generation_id=n,
        account=conn.accounts[0],
        environment="demo",
        execution_mode="PAPER",
        open_positions_count=0,
        rest_status="connected",
        stream_status="live",
        ai_status="configured",
        generated_at_utc=NOW,
    )
    runtime.publish_account_header(header)
    guard = SimpleNamespace(load=lambda _now: None)
    worker = Session(tmp_path, runtime, AppConfig(), guard, clock=lambda: gateway.now)
    identity = (n, "demo", opaque_ig_account_ref(ACCOUNT))

    def tick(seconds, commands=()):
        gateway.advance(seconds)
        return worker.update(identity, conn, (), {}, {}, commands)

    try:
        assert tick(0)[2] == Mode.OBSERVE
        yield gateway, runtime, worker, tick
    finally:
        worker.risk.close()
        worker.health.close()


def test_stable_account_reverified_beyond_two_minutes_without_false_baselines(desk):
    gateway, runtime, worker, tick = desk
    assert gateway.reads == 1
    tick(59)
    for _ in range(5):
        assert worker.account().equity == 3185
    assert gateway.reads == 1
    for t in (61, 122, 183, 244):
        _, scope, mode, a, b, *_ = tick(t)
        assert mode == Mode.OBSERVE and a.confirmed and a.reconciled
        assert (a.equity, a.available) == (3185, 3050)
        assert (a.day_start, a.week_start, a.peak) == (None, None, None)
        assert not b.ok and any("Référence" in msg for msg in b.reasons)
        header = runtime.read_account_header()
        assert header.equity.provenance.received_at_utc == gateway.now
        assert header.equity.provenance.source == "ig-rest-accounts"
        assert runtime.read_dashboard().equity == header.equity
    assert gateway.reads == 5
    events = worker.health.events(scope, kinds=("equity",))
    assert len(events) == 5
    assert all(Decimal(e.data["equity"]) == 3185 for e in events)


def test_rest_uses_current_account_even_if_another_is_first(desk):
    gateway, runtime, _, tick = desk
    gateway.rows.insert(
        0,
        dict(
            gateway.rows[0],
            accountId="ANOTHER",
            balance=dict(balance=30000, available=30000, deposit=0, profitLoss=0),
        ),
    )
    gateway.balances.update(profitLoss=0, available=3100)
    gateway.interrupt = lambda: gateway.advance(62)
    tick(61)
    h = runtime.read_account_header()
    assert h.equity.value == 3200 and h.available_funds.value == 3100
    assert h.equity.provenance.received_at_utc == NOW + timedelta(seconds=62)


def test_fresh_stream_avoids_rest_and_wins_concurrent_refresh(desk):
    gateway, runtime, _, tick = desk

    def stream():
        assert runtime.publish_account_metrics_update(
            generation_id=runtime.generation_id,
            update=AccountMetricsUpdate(ACCOUNT, equity=3280, available_to_deal=3020),
            received_at_utc=gateway.now,
        )

    gateway.advance(50)
    stream()
    assert tick(80)[3].equity == 3280 and gateway.reads == 1
    gateway.interrupt = stream
    result = tick(111)
    assert gateway.reads == 2 and result[3].equity == 3280
    assert runtime.read_account_header().equity.provenance.source == "ig-lightstreamer-account"
    assert result[3].available == 3020 and "non vérifiée" not in result[5]


@pytest.mark.parametrize(
    "invalid",
    ["other", "duplicate", "currency", "missing", "disabled", "family", "negative_time", "slow"],
)
def test_incomplete_or_incompatible_reply_never_renews_a_timestamp(desk, invalid):
    gateway, runtime, worker, tick = desk
    original = runtime.read_account_header()
    if invalid == "other":
        gateway.rows[0]["accountId"] = "OTHER"
    elif invalid == "duplicate":
        gateway.rows *= 2
    elif invalid == "currency":
        gateway.rows[0]["currency"] = "USD"
    elif invalid == "missing":
        gateway.balances.pop("profitLoss")
    elif invalid == "disabled":
        gateway.rows[0]["status"] = "DISABLED"
    elif invalid == "family":
        gateway.rows[0]["accountType"] = "OPTION"
    elif invalid == "negative_time":
        gateway.interrupt = lambda: gateway.advance(120.9)
    else:
        gateway.interrupt = lambda: gateway.advance(241)
    result = tick(121)
    assert "non vérifiée" in result[5]
    assert worker.account().equity is None and not result[4].ok
    assert runtime.read_account_header() is original


def test_timeout_redacted_throttled_and_no_rearming(desk):
    gateway, runtime, worker, tick = desk
    original = runtime.read_account_header()
    worker.desk.activate(Mode.MANUAL, worker.desk.scope)

    def failed():
        raise TimeoutError("PRIVATE")

    gateway.interrupt = failed
    result = tick(121)
    assert "Lecture du compte" in result[5] and "PRIVATE" not in result[5]
    assert runtime.read_account_header() is original
    assert result[2] == Mode.OBSERVE and not result[4].ok
    for t in (122, 123, 130, 145):
        tick(t)
    assert gateway.reads == 2
    gateway.interrupt = None
    result = tick(152)
    assert gateway.reads == 3 and result[2] == Mode.OBSERVE
    assert result[3].equity == 3185 and not worker.valuation_issue


def test_no_live_or_old_generation_read(desk):
    gateway, runtime, worker, _ = desk
    conn = worker.connection
    assert not runtime.refresh_demo_account(999, conn, ACCOUNT)
    conn.environment = IGEnvironment.LIVE
    assert not runtime.refresh_demo_account(runtime.generation_id, conn, ACCOUNT)
    assert gateway.reads == 1


def test_generation_replaced_while_rest_in_flight(desk):
    gateway, runtime, worker, _ = desk
    gateway.interrupt = runtime.begin_generation
    assert not runtime.refresh_demo_account(runtime.generation_id, worker.connection, ACCOUNT)
    assert runtime.read_account_header().account_id is None
    assert runtime.read_account_header().equity is None


def test_new_session_balance_does_not_reach_old_desk(desk):
    _, runtime, worker, _ = desk
    header = runtime.read_account_header()
    runtime.publish_account_header(replace(header, generation_id=runtime.begin_generation()))
    account = worker.account()
    assert not account.confirmed and account.equity is None and account.available is None
