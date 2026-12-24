"""Exercise the worker read path and its explicit confirmation boundary, offline."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.unit.test_v2_account_refresh import ACCOUNT
from tests.unit.test_v2_account_refresh import desk as desk
from tests.unit.test_v2_reference_hints import flat as flat
from trading_ig_assistant.domain.market_data import AccountMetricsUpdate
from trading_ig_assistant.v2.capital import periods
from trading_ig_assistant.v2.dealing import Mode


@pytest.mark.parametrize("error", ["cash", "timeout", "pagination"])
def test_prior_day_unavailable_does_not_invalidate_verified_today(flat, error):
    api, _, session, tick, hints = flat
    session.references = hints

    def modify(body):
        if len(api.intervals) == 2:
            if error == "cash":
                body["transactions"][0]["cashTransaction"] = True
            elif error == "pagination":
                body["metadata"]["pageData"]["totalPages"] = 2
            else:
                raise TimeoutError("PRIVATE")

    api.modify = modify
    for t in (62, 63, 64, 65):
        result = tick(t)
        assert result[2] == Mode.OBSERVE and not result[4].ok
        assert result[3].day_start is result[3].week_start is result[3].peak is None
    assert not session.settings and len(api.intervals) == 2
    ui = result[7]["@guidance"]
    assert ui["references"] == ui["partial_references"] == {"day_start": Decimal("3187.50")}
    assert "semaine" in ui["note"] and "PRIVATE" not in ui["note"]
    assert ui["peak_floor"] == 3200
    values = dict(ui["references"], week_start=3260, peak=3300)
    session.action(("references", values, periods(api.now)[0]))
    confirmed = session.settings[""]["evidence"]
    assert confirmed["day_start"]["history_days"] == 1
    assert "history_days" not in confirmed["week_start"]
    assert "history_days" not in confirmed["peak"]
    assert tick(66)[7]["@guidance"]["partial_references"] == {}
    assert session.desk.mode == Mode.OBSERVE


def test_partial_history_not_reused_for_another_balance_or_incomplete_current_day(flat):
    api, _, session, tick, hints = flat
    session.references = hints
    api.modify = lambda body: body["transactions"][0].update(cashTransaction=True)
    for t in (62, 63, 64):
        assert not tick(t)[7]["@guidance"]["references"]
    assert len(api.intervals) == 1
    session.references = type(hints)()
    api.modify = lambda body: body["transactions"][0].update(
        cashTransaction=len(api.intervals) == 3
    )
    tick(65)
    tick(66)
    assert "day_start" in tick(67)[7]["@guidance"]["references"]
    api.balances.update(available=3100, balance=3100)
    guidance = tick(125)[7]["@guidance"]
    assert not guidance["references"] and not guidance["partial_references"]


def test_journal_floor_is_never_an_attested_peak(flat):
    api, _, session, tick, hints = flat
    session.references = hints
    session.risk.observe(replace(session.account(), equity=Decimal("3400")), api.now)
    for t in (62, 63, 64):
        guidance = tick(t)[7]["@guidance"]
        assert guidance["peak_floor"] == 3400
        assert "peak" not in guidance["references"]
        assert session.account().peak is None
    values = dict(guidance["references"], peak=3300)
    with pytest.raises(ValueError, match="sommet"):
        session.action(("references", values, periods(api.now)[0]))
    assert not session.settings


def test_fresh_partial_tick_does_not_prevent_lookup_of_stale_flat_balance(flat):
    api, runtime, session, tick, hints = flat
    session.references = hints
    api.advance(190)
    assert runtime.publish_account_metrics_update(
        generation_id=runtime.generation_id,
        update=AccountMetricsUpdate(ACCOUNT, equity=3200, available_to_deal=3200),
        received_at_utc=api.now,
    )
    before = api.reads
    for t in (190, 191, 192):
        result = tick(t)
    assert api.reads == before + 1 and len(api.intervals) == 2
    guidance = result[7]["@guidance"]
    assert guidance["references"] == {
        "day_start": Decimal("3187.50"),
        "week_start": Decimal("3208.25"),
    }
    assert not guidance["partial_references"]
    assert guidance["peak_floor"] == Decimal("3208.25")
    assert result[3].peak is None and not result[4].ok


def test_optional_refresh_timeout_leaves_existing_valuation_and_no_estimates(flat):
    api, runtime, session, tick, hints = flat
    session.references = hints
    api.advance(190)
    assert runtime.publish_account_metrics_update(
        generation_id=runtime.generation_id,
        update=AccountMetricsUpdate(ACCOUNT, equity=3200, available_to_deal=3200),
        received_at_utc=api.now,
    )

    def fail():
        raise TimeoutError("PRIVATE")

    api.interrupt = fail
    before = api.reads
    for t in (190, 191, 210):
        response = tick(t)
        assert response[3].equity == 3200 and not session.valuation_issue
        assert not response[7]["@guidance"]["references"]
    assert api.reads == before + 1 and not api.intervals
    api.interrupt = None
    tick(220)
    tick(221)
    assert "week_start" in tick(222)[7]["@guidance"]["references"]


def test_generation_change_while_reading_prior_day_discards_today_and_floor(flat):
    api, runtime, session, _, hints = flat

    def change(body):
        if len(api.intervals) == 2:
            runtime.begin_generation()
            raise TimeoutError("PRIVATE")

    api.modify = change
    for _ in range(3):
        assert hints.poll(session, api.now) == {}
    assert len(api.intervals) == 2
    assert hints.peak_floor is None and not hints.partial_references
    assert "PRIVATE" not in hints.reason
