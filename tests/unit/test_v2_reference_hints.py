"""Temporary databases, synthetic HTTP and no account writes by the suggestion engine."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.unit.test_v2_account_refresh import NOW
from tests.unit.test_v2_account_refresh import desk as desk
from trading_ig_assistant.adapters.ig_rest import HttpResponse
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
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


@pytest.mark.parametrize("already_read", [0, 1])
def test_busy_before_acquisition_retries_only_the_missing_day(flat, already_read):
    api, _, session, _, hints = flat
    hints.poll(session, api.now)
    if already_read:
        hints.poll(session, api.now)
    with session.broker():  # a concurrent desktop read owns the pinned IG session
        for second in range(62, 78):
            api.advance(second)
            assert not hints.poll(session, api.now)
            assert "occupé" in hints.reason
    assert len(api.intervals) == hints._reads == already_read
    assert not hints.poll(session, api.now)  # acquisition backoff, no sleep
    assert len(api.intervals) == already_read
    for second in (80, 81):
        api.advance(second)
        result = hints.poll(session, api.now)
    assert result == {"day_start": Decimal("3187.50"), "week_start": Decimal("3208.25")}
    assert len(api.intervals) == hints._reads == 2
    assert not session.settings


def test_busy_error_after_acquisition_never_retries_a_started_get(flat):
    api, _, session, _, hints = flat

    def fail(_body):
        raise RuntimeError("manual_demo.error.busy")

    api.modify = fail
    for second in (62, 63, 66, 70):
        api.advance(second)
        assert not hints.poll(session, api.now)
    assert len(api.intervals) == hints._reads == 1
    assert "non vérifié" in hints.reason


def _prefer_automatic(session):
    session.config.trading_preferences = session.config.trading_preferences.with_account(
        "demo",
        session.connection.current_account_id,
        AccountTradingPreferences(mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",)),
    )


def test_premature_auto_stays_in_observation_and_keeps_reconstruction_available(flat):
    api, _, session, tick, hints = flat
    session.references = hints
    _prefer_automatic(session)
    for second in (62, 63, 64):
        commands = [("mode", Mode.AUTO, session.desk.scope)] if second == 62 else []
        result = tick(second, commands)
        assert result[2] == Mode.OBSERVE and not result[4].ok
        assert result[3].day_start is result[3].week_start is result[3].peak is None
    assert result[7]["@guidance"]["references"] == {
        "day_start": Decimal("3187.50"),
        "week_start": Decimal("3208.25"),
    }
    assert len(api.intervals) == 2 and not session.settings
    assert "day_start" not in session.risk._state(session.desk.scope)
    assert not session.log.rows(session.desk.scope, ["mode", "réservé", "envoi"])
    assert session.prospective is None


@pytest.mark.parametrize("block", ["budget_ready", "open_position", "live"])
def test_auto_history_lookup_remains_limited_to_unfunded_flat_demo(flat, block):
    api, _, session, tick, hints = flat
    _prefer_automatic(session)
    if block == "budget_ready":
        refs = dict(day_start=3200, week_start=3220, peak=3300, capital_source="Relevés fictifs")
        row = tick(62, [("references", refs, periods(api.now)[0])])
        assert row[4].ok
    elif block == "open_position":
        session.desk.positions = (
            SimpleNamespace(deal_id="external", deal_reference="unknown", epic="other"),
        )
    else:
        session.connection.environment = IGEnvironment.LIVE
    for _ in range(3):
        values = hints.poll(session, api.now)
        assert bool(values) == (block == "budget_ready")
        assert "Error" not in hints.reason
    assert not api.intervals


@pytest.mark.parametrize("error", [TimeoutError, ConnectionResetError])
@pytest.mark.parametrize("missing", [1, 2])
def test_temporary_read_failure_retries_missing_slice_without_arming(flat, error, missing):
    api, _, session, tick, hints = flat
    session.references = hints

    def fail_once(_):
        if len(api.intervals) == missing:
            raise error("PRIVATE")

    api.modify = fail_once
    for second in range(62, 64 + missing):
        result = tick(second)
    guide = result[7]["@guidance"]
    assert len(api.intervals) == missing
    assert "Connexion interrompue" in guide["note"] and "2 s" in guide["note"]
    assert "PRIVATE" not in guide["note"]
    expected = {} if missing == 1 else {"day_start": Decimal("3187.50")}
    assert guide["references"] == guide["partial_references"] == expected
    for second in range(64 + missing, 67):
        result = tick(second)
    guide = result[7]["@guidance"]
    assert len(api.intervals) == 3 and api.intervals[missing - 1] == api.intervals[missing]
    assert set(guide["references"]) == {"day_start", "week_start"}
    if missing == 2:
        assert guide["references"] == {
            "day_start": Decimal("3187.50"),
            "week_start": Decimal("3208.25"),
        }
    assert not guide["partial_references"]
    assert result[3].day_start is result[3].week_start is result[3].peak is None
    assert not result[4].ok and result[2] == Mode.OBSERVE and not session.settings


def test_transport_retries_bounded_even_when_polled_continuously(flat):
    api, _, session, tick, hints = flat
    session.references = hints

    def offline(_):
        raise TimeoutError("PRIVATE")

    api.modify = offline
    for second in range(62, 88):
        result = tick(second)
        assert len(api.intervals) == sum(second >= due for due in (63, 65, 69))
        guide = result[7]["@guidance"]
        assert "PRIVATE" not in guide["note"] and not guide["references"]
        assert result[2] == Mode.OBSERVE and not result[4].ok
    assert "reprises épuisées" in guide["note"]


@pytest.mark.parametrize("status", [403, 429, 503])
def test_only_transient_http_errors_retry_a_sanitized_history_read(flat, status):
    api, _, session, tick, hints = flat
    session.references = hints
    request = api.request
    attempts = []

    def unavailable(method, url, **kwargs):
        if urlsplit(url).path.endswith("/history/transactions"):
            attempts.append(api.now)
            if len(attempts) == 1:
                return HttpResponse(status, {}, {"error": "PRIVATE"})
        return request(method, url, **kwargs)

    api.request = unavailable
    for second in (62, 63, 64, 65, 66, 70):
        guide = tick(second)[7]["@guidance"]
        assert "PRIVATE" not in guide["note"]
    if status == 503:
        assert len(attempts) == 3 and attempts[1] - attempts[0] == timedelta(seconds=2)
        assert set(guide["references"]) == {"day_start", "week_start"}
    else:
        assert len(attempts) == 1 and not guide["references"]
        expected = "Accès au relevé refusé" if status == 403 else "Limite de lecture IG"
        assert expected in guide["note"]


def test_sunday_timeout_does_not_consume_the_last_weekly_slice(flat):
    api, _, session, tick, hints = flat
    session.references = hints
    sunday = datetime(2026, 12, 13, 16, tzinfo=UTC)

    def fail_monday(_):
        if len(api.intervals) == 7:
            raise TimeoutError

    api.modify = fail_monday
    for second in range(12):
        result = tick((sunday - NOW).total_seconds() + second)
    assert len(api.intervals) == 8 and api.intervals[-1] == api.intervals[-2]
    assert set(result[7]["@guidance"]["references"]) == {"day_start", "week_start"}
    assert not result[4].ok and result[2] == Mode.OBSERVE


@pytest.mark.parametrize(
    ("issue", "reason"),
    [
        ("transfer", "Flux à rapprocher"),
        ("pages", "incomplet"),
        ("overnight", "Position de nuit"),
        ("impossible", "incohérents"),
        ("unknown", "non vérifié"),
    ],
)
def test_unverifiable_or_inconsistent_history_has_a_distinct_hard_stop(flat, issue, reason):
    api, _, session, tick, hints = flat
    session.references = hints

    def malformed(body):
        row = body["transactions"][0]
        if issue == "transfer":
            row["cashTransaction"] = True
        elif issue == "pages":
            body["metadata"]["pageData"]["totalPages"] = 2
        elif issue == "overnight":
            row["openDateUtc"] = "2026-12-05T05:30:00"
        elif issue == "impossible":
            row["profitAndLoss"] = "€9000.00"
        else:
            raise RuntimeError("PRIVATE")

    api.modify = malformed
    for second in range(62, 80):
        result = tick(second)
        assert not result[7]["@guidance"]["references"] and not result[4].ok
    assert len(api.intervals) == (2 if issue == "impossible" else 1)
    assert reason in hints.reason and "PRIVATE" not in hints.reason


def test_monday_day_and_week_share_one_history_read_and_preserve_confirmed_peak(flat):
    api, _, session, tick, hints = flat
    session.references = hints
    day, _ = periods(api.now)
    session.action(("references", {"day_start": 3180, "week_start": 3190, "peak": 3400}, day))
    tick(62)
    evidence = session.settings[""]["evidence"]["peak"]
    start = datetime(2026, 12, 13, 23, tzinfo=UTC)
    offset = (start - NOW).total_seconds()
    one = tick(offset + 120)
    assert one[3].day_start is None and one[3].week_start is None
    assert one[3].peak == 3400
    assert not one[4].ok
    two = tick(offset + 121)
    assert len(api.intervals) == 1 and api.intervals[0][0] == start
    guide = two[7]["@guidance"]
    amount = Decimal("3187.50")
    assert guide["references"] == {"day_start": amount, "week_start": amount, "peak": 3400}
    assert "lundi" in guide["note"].lower()
    assert two[2] == Mode.OBSERVE and not two[4].ok
    confirmed = tick(offset + 122, [("references", guide["references"], guide["day"])])
    assert confirmed[2] == Mode.OBSERVE and confirmed[4].ok
    proof = session.settings[""]["evidence"]
    assert proof["peak"] == evidence
    assert proof["day_start"]["history_days"] == proof["week_start"]["history_days"] == 1


@pytest.mark.parametrize("existing", ["day_start", "week_start"])
def test_monday_proposes_confirmed_boundary_once_without_new_ledger_query(flat, existing):
    api, _, session, tick, hints = flat
    monday = datetime(2026, 12, 14, 8, tzinfo=UTC)
    tick((monday - NOW).total_seconds())
    session.risk.observe(replace(session.account(), **{existing: Decimal(3280)}), monday)
    assert hints.poll(session, monday) == {"day_start": 3280, "week_start": 3280}
    assert hints.peak_floor == 3280 and not api.intervals
    unknown = "week_start" if existing == "day_start" else "day_start"
    assert session.risk._state(session.account().scope).get(unknown) is None


def test_sunday_timeout_cannot_reuse_sunday_account_stamp_for_monday(flat):
    api, _, session, tick, hints = flat
    session.references = hints
    midnight = datetime(2026, 12, 13, 23, tzinfo=UTC)
    offset = (midnight - NOW).total_seconds()

    def once(body):
        if len(api.intervals) == 1:
            raise TimeoutError("PRIVATE")

    api.modify = once
    tick(offset - 10)
    before = tick(offset - 9)[7]["@guidance"]
    assert "nouvelle lecture dans 2 s" in before["note"] and len(api.intervals) == 1
    for seconds in (1, 21, 49):
        guide = tick(offset + seconds)[7]["@guidance"]
        assert not guide["references"] and not guide["partial_references"]
        assert "minuit" in guide["note"] and len(api.intervals) == 1
    tick(offset + 51)
    guide = tick(offset + 52)[7]["@guidance"]
    assert len(api.intervals) == 2 and api.intervals[-1][0] == midnight
    assert guide["references"] == {
        "day_start": Decimal("3220.75"),
        "week_start": Decimal("3220.75"),
    }


@pytest.mark.parametrize("status", [401, 429, 503])
def test_http_read_retries_do_not_repeat_auth_or_quota_failures(flat, status):
    api, _, session, tick, hints = flat
    session.references = hints

    def once(body):
        if len(api.intervals) == 1:
            raise HTTPError("offline", status, "PRIVATE", {}, None)

    api.modify = once
    for t in (62, 63, 64, 65, 66, 67, 68):
        response = tick(t)
        guide = response[7]["@guidance"]
        assert "PRIVATE" not in guide["note"]
        if 63 <= t < 65:
            assert len(api.intervals) == 1
    assert len(api.intervals) == (3 if status == 503 else 1)
    assert ("week_start" in guide["references"]) == (status == 503)


def test_previous_day_peak_requires_non_expiring_matching_evidence(flat):
    api, _, session, _, hints = flat
    session.settings[""] = {
        "day": "2026-12-06",
        "week": "2026-11-30",
        "peak": "3400",
        "evidence": {
            "peak": {"scope": "other", "verified_at": NOW.isoformat(), "valid_until": None}
        },
    }
    assert "peak" not in hints.poll(session, api.now)
    session.settings[""]["evidence"]["peak"]["scope"] = session.account().scope
    assert hints.poll(session, api.now)["peak"] == 3400
    proof = session.settings[""]["evidence"]["peak"]
    proof["valid_until"] = NOW.isoformat()
    assert "peak" not in hints.poll(session, api.now)
    proof["valid_until"] = None
    for stamp in (None, "invalid", "2026-12-01", (api.now + timedelta(seconds=1)).isoformat()):
        proof["verified_at"] = stamp
        assert "peak" not in hints.poll(session, api.now)


def test_observed_high_invalidates_lower_peak_without_proposing_a_replacement(flat):
    api, _, session, _, hints = flat
    day, week = periods(api.now)
    session.risk.observe(replace(session.account(), equity=Decimal(3500)), api.now)
    session.settings[""] = dict(day=day, week=week, day_start=3100, week_start=3050, peak=3400)
    assert hints.poll(session, api.now) == {"day_start": 3100, "week_start": 3050}
    assert hints.peak_floor == 3500 and "sommet" in hints.reason
    assert session.settings[""]["peak"] == 3400
