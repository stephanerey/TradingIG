"""Temporary databases, synthetic HTTP and no account writes by the suggestion engine."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.unit.test_v2_account_refresh import NOW
from tests.unit.test_v2_account_refresh import desk as desk
from trading_ig_assistant.adapters.ig_rest import HttpResponse
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.v2.capital import periods
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.references import ReferenceHints


@pytest.fixture
def flat(desk):
    gateway, runtime, session, tick = desk
    gateway.balances.update(available=3200, profitLoss=0, deposit=0)
    tick(61)
    original = gateway.request
    gateway.intervals = []
    gateway.modify = lambda body: None

    def request(method, url, **kwargs):
        parts = urlsplit(url)
        if parts.path.endswith("/history/transactions"):
            if method != "GET" or kwargs["json_body"] is not None:
                pytest.fail("No mutations allowed")
            q = parse_qs(parts.query)
            start, end = [
                datetime.fromisoformat(q[k][0]).replace(tzinfo=UTC) for k in ("from", "to")
            ]
            gateway.intervals.append((start, end))
            row = dict(
                reference="TRADE",
                transactionType="DEAL",
                cashTransaction=False,
                currency="EUR",
                profitAndLoss="€12.50" if len(gateway.intervals) == 1 else "-€20.75",
                openDateUtc=start.isoformat(),
                dateUtc=end.isoformat(),
            )
            page = dict(pageNumber=1, pageSize=100, totalPages=1)
            body = dict(transactions=[row], metadata=dict(size=1, pageData=page))
            gateway.modify(body)
            return HttpResponse(200, {}, body)
        return original(method, url, **kwargs)

    gateway.request = request
    yield gateway, runtime, session, tick, ReferenceHints()


def test_from_actual_read_adapter_one_day_per_cycle_tuesday_without_writes_or_peak(flat):
    api, _, session, _, hints = flat
    now = api.now
    before = session.risk._db.total_changes
    assert hints.poll(session, now) == {} and not api.intervals
    assert hints.poll(session, now) == {} and len(api.intervals) == 1
    assert "1/2" in hints.reason
    expected = {"day_start": Decimal("3187.50"), "week_start": Decimal("3208.25")}
    for _ in range(10):
        assert hints.poll(session, now) == expected
    assert api.intervals == [
        (datetime(2026, 12, 7, 23, tzinfo=UTC), now),
        (
            datetime(2026, 12, 6, 23, tzinfo=UTC),
            datetime(2026, 12, 7, 23, tzinfo=UTC) - timedelta(microseconds=1),
        ),
    ]
    assert session.risk._db.total_changes == before
    assert not session.settings and session.account().day_start is None
    assert session.desk.mode == Mode.OBSERVE
    session.desk.orders = (SimpleNamespace(deal_id="external"),)
    assert hints.poll(session, now) == {}
    session.desk.orders = ()
    assert hints.poll(session, now) == {}  # never reuse uncertain cached amounts


@pytest.mark.parametrize("problem", ["transfer", "overnight", "pages", "timeout", "wrong_account"])
def test_failed_second_day_invalidates_all_reconstruction(flat, problem):
    api, runtime, session, _, hints = flat

    def modify(body):
        if len(api.intervals) == 2:
            if problem == "transfer":
                body["transactions"][0]["cashTransaction"] = True
            elif problem == "overnight":
                body["transactions"][0]["openDateUtc"] = "2026-12-05T05:30:00"
            elif problem == "pages":
                body["metadata"]["pageData"]["totalPages"] = 2
            elif problem == "timeout":
                raise TimeoutError("PRIVATE")
            else:
                runtime.begin_generation()

    api.modify = modify
    for _ in range(14):
        assert hints.poll(session, api.now) == {}
        assert hints.reason and "PRIVATE" not in hints.reason
    assert len(api.intervals) == 2


@pytest.mark.parametrize(
    "problem",
    [
        "position",
        "order",
        "pending",
        "manual",
        "auto",
        "sim",
        "stale",
        "unconfirmed",
        "live",
        "margin",
        "margin_unknown",
    ],
)
def test_no_ledger_access_when_not_flat_and_stable_in_observation(flat, problem):
    api, runtime, session, _, hints = flat
    d = session.desk
    if problem == "position":
        d.positions = (SimpleNamespace(deal_id="external", deal_reference="unknown", epic="other"),)
    elif problem == "order":
        d.orders = (SimpleNamespace(deal_id="external"),)
    elif problem == "pending":
        d.pending["unknown"] = {}
    elif problem in ("auto", "manual", "sim"):
        d.mode = Mode[problem.upper()]
    elif problem == "unconfirmed":
        d.ready = False
    elif problem == "live":
        session.connection.environment = IGEnvironment.LIVE
    elif problem == "stale":
        api.advance(340)
    else:
        h = runtime.read_account_header()
        margin = replace(h.margin_deposit, value=Decimal(1)) if problem == "margin" else None
        runtime.publish_account_header(replace(h, margin_deposit=margin))
    for _ in range(3):
        assert hints.poll(session, api.now) == {}
        assert "Error" not in hints.reason
    assert not api.intervals


def test_worker_offers_hints_only_to_ui_and_never_uses_them_as_risk_inputs(flat):
    api, _, session, tick, _ = flat
    session.enable_reference_lookup = True
    session.change(session.identity, session.connection)
    for t in (62, 63, 64):
        response = tick(t)
        assert response[2] == Mode.OBSERVE
        account = response[3]
        assert account.day_start is account.week_start is account.peak is None
        assert not response[4].ok
    assert len(api.intervals) == 2
    assert response[7]["@guidance"]["references"] == {
        "day_start": Decimal("3187.50"),
        "week_start": Decimal("3208.25"),
    }
    assert not session.settings
    assert "day_start" not in session.risk._state(account.scope)


def test_recorded_adjusted_amounts_win_over_settings(flat):
    api, _, session, _, hints = flat
    now = api.now
    day, week = periods(now)
    confirmed = dict(day_start=Decimal("3100"), week_start=Decimal("3050"), peak=Decimal("3450"))
    session.risk.observe(replace(session.account(), **confirmed), now)
    session.settings[""] = dict(day=day, week=week, day_start=2100, week_start=2000, peak=3400)
    assert hints.poll(session, now) == confirmed
    assert not api.intervals


def test_only_current_references_from_settings(flat):
    api, _, session, _, hints = flat
    day, week = periods(api.now)
    values = dict(day_start=3100, week_start=3050, peak=3450)
    session.settings[""] = dict(day=day, week=week, **values)
    assert hints.poll(session, api.now) == values
    session.settings[""]["day"] = "2026-12-07"
    assert hints.poll(session, api.now) == {"week_start": 3050}
    assert not api.intervals
    assert hints.poll(session, api.now) == {"day_start": Decimal("3187.50"), "week_start": 3050}
    assert len(api.intervals) == 1


@pytest.mark.parametrize(("month", "day", "hours"), [(3, 28, 23), (10, 31, 25)])
def test_paris_clock_change_and_bounded_reads(flat, month, day, hours):
    api, _, session, tick, hints = flat
    now = datetime(2027, month, day, 21, 59, tzinfo=UTC)
    tick((now - NOW).total_seconds())
    for _ in range(12):
        result = hints.poll(session, api.now)
    assert len(api.intervals) == 7 and "week_start" in result
    assert api.intervals[0][0] == datetime(
        2027, month, day, 22 if hours == 23 else 23, tzinfo=UTC
    ) - timedelta(hours=hours)
    for first, second in zip(api.intervals, api.intervals[1:], strict=False):
        assert second[1] + timedelta(microseconds=1) == first[0]
    session.desk.ready = False
    assert hints.poll(session, api.now) == {}
    session.desk.ready = True
    for _ in range(12):
        assert hints.poll(session, api.now) == {}
    assert len(api.intervals) == 7
