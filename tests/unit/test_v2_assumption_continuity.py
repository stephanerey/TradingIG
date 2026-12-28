"""Faux compte et valeurs synthétiques. Ces contrôles ne sortent pas du processus."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from tests.unit.test_v2_account_refresh import NOW
from tests.unit.test_v2_account_refresh import desk as desk
from tests.unit.test_v2_reference_hints import flat as flat
from tests.unit.test_v2_session_inputs import IEN, OIL, PILOT_EPIC, product
from trading_ig_assistant.v2.assumptions import (
    current_contract,
    cutoff,
    documented_step,
    prepare_contract,
    previous_costs,
    protection_settings,
    restore,
)
from trading_ig_assistant.v2.capital import PARIS, Account, periods
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.ledger import Ledger
from trading_ig_assistant.v2.risk import ExitPolicy, Profile, manage_position

CAPITAL = dict(day_start=D("3220"), week_start=D("3240"), peak=D("3300"))
DOC = "Fiche IG fictive CFD 08/12/2026, réf. 8"
COSTS = dict(
    min_stop=4,
    min_limit=4,
    margin_per_unit=100,
    slippage=1,
    commission_open=0,
    commission_close=0,
    conversion=0,
    financing=0,
    other=0,
)


def elapsed(local):
    return (datetime.fromisoformat(local).replace(tzinfo=PARIS) - NOW).total_seconds()


def test_expiry_tuesday_wednesday_monday_reload_and_read_outage(desk):
    gateway, _, session, tick = desk
    t = elapsed("2026-12-08T23:59:00")
    out = tick(t, [("references", CAPITAL, "2026-12-08")])
    a = out[3]
    assert out[2] == Mode.OBSERVE
    assert (a.day_start, a.week_start, a.peak) == (3220, 3240, 3300)
    before = session.settings[""]["evidence"]
    assert before["day_start"]["valid_until"] == "2026-12-08T23:00:00.000000+00:00"
    assert before["week_start"]["valid_until"] == "2026-12-13T23:00:00.000000+00:00"
    assert before["peak"]["valid_until"] is None
    assert all(x["scope"] == session.desk.scope for x in before.values())
    overnight = tick(t + 60)
    assert overnight[3].day_start is None
    assert (overnight[3].week_start, overnight[3].peak) == (3240, 3300)
    assert not overnight[4].ok
    assert "day_start" not in session.settings[""]
    session.change(session.identity, session.connection)
    after = tick(elapsed("2026-12-09T08:00:00"))
    assert after[2] == Mode.OBSERVE
    assert after[3].day_start is None and after[3].week_start == 3240
    assert after[3].peak == 3300
    assert session.settings[""]["evidence"]["week_start"] == before["week_start"]
    session.action(("references", {"day_start": 3185}, "2026-12-09"))
    assert session.account().day_start == 3185
    with pytest.raises(ValueError, match="références"):
        session.action(("references", CAPITAL, "2026-12-08"))
    with pytest.raises(ValueError, match="flux"):
        session.action(("references", {"peak": 3250}, "2026-12-09"))

    def fail():
        raise TimeoutError("synthetic")

    gateway.interrupt = fail
    stopped = tick(elapsed("2026-12-13T23:59:00"))
    assert not stopped[4].ok
    assert not tick(elapsed("2026-12-14T00:00:00"))[4].ok
    gateway.interrupt = None
    session.change(session.identity, session.connection)
    monday = tick(elapsed("2026-12-14T08:00:00"))
    assert monday[2] == Mode.OBSERVE and monday[3].peak == 3300
    assert monday[3].day_start is monday[3].week_start is None
    assert not monday[4].ok
    observations = session.health.events(monday[1], kinds=("equity",))
    assert observations[-1].data["references"] == {
        "day_start": None,
        "week_start": None,
        "peak": "3300",
    }


def test_peak_and_drawdown_lock_survive_crossing_monday(desk):
    _, _, worker, tick = desk
    anchors = CAPITAL | {"peak": D("4000")}
    before = tick(elapsed("2026-12-13T23:59:00"), [("references", anchors, "2026-12-13")])
    assert "Drawdown" in before[4].locks
    after = tick(elapsed("2026-12-14T00:00:00"))
    assert "Drawdown" in after[4].locks
    worker.change(worker.identity, worker.connection)
    restored = tick(elapsed("2026-12-14T08:00:00"))
    assert "Drawdown" in restored[4].locks
    assert restored[3].peak == 4000
    assert restored[3].week_start is None


def test_reconciled_deposit_scales_all_references_without_erasing_losses(desk):
    api, _, worker, tick = desk
    before = tick(1, [("references", CAPITAL, periods(NOW)[0])])
    api.balances.update(balance=6385, available=6235)
    tick(62, [("flow", "fictif", D("3185"))])
    worker.change(worker.identity, worker.connection)
    after = tick(63)
    for k in CAPITAL:
        assert getattr(after[3], k) == 2 * getattr(before[3], k)
        assert "flux" in worker.settings[""]["evidence"][k]["source"]
    assert after[3].equity == 6370
    assert after[3].equity < after[3].day_start
    assert after[2] == Mode.OBSERVE


def test_documented_increment_exact_scope_no_price_precision_or_minimum_inference(desk):
    _, runtime, worker, tick = desk
    row = product(IEN)
    contract = row.cfd_terms
    assert contract.size_step is None
    runtime.read_catalogue = lambda: NS(generation_id=worker.identity[0], rows=(row,))
    worker.followed = (IEN,)
    worker.action(("references", CAPITAL, periods(NOW)[0]))
    with pytest.raises(ValueError, match="incalculable"):
        worker.configure(IEN, COSTS)
    with pytest.raises(ValueError, match="fiche"):
        worker.configure(IEN, COSTS | {"size_step": D("0.1")})
    data = COSTS | dict(size_step=D("0.1"), size_step_source=DOC, size_step_until="2026-12-09")
    worker.configure(IEN, data)
    scope = worker.desk.scope
    saved = worker.settings[IEN]
    step, proof = documented_step(saved, scope, contract, NOW)
    assert step == D("0.1") and step != contract.minimum_size
    assert proof["source"] == DOC and proof["contract"]["epic"] == IEN
    assert set(CAPITAL).isdisjoint(saved)
    assert saved["evidence"]["margin_per_unit"]["valid_until"] == cutoff(NOW)
    for c in (
        replace(contract, epic=PILOT_EPIC),
        replace(contract, currency="EUR"),
        replace(contract, expiry="APR-27"),
        replace(contract, minimum_size=D("0.7")),
    ):
        assert not current_contract(saved, scope, c, NOW)
    assert not current_contract(saved, "other", contract, NOW)
    assert not current_contract(saved, scope, contract, NOW - timedelta(seconds=1))
    worker.change(worker.identity, worker.connection)
    restored = worker.settings[IEN]
    assert current_contract(restored, scope, contract, NOW)["slippage"] == 1
    assert current_contract(restored, scope, contract, NOW + timedelta(days=1)) == {
        "size_step": step
    }
    assert current_contract(restored, scope, contract, NOW + timedelta(days=2)) == {}
    tick(elapsed("2026-12-09T08:00:00"))
    worker.followed = (IEN,)
    assert worker._suggestions(worker.clock())[IEN][1]["size_step"] == step
    worker.configure(IEN, COSTS | {"day_start": 3185})
    assert worker.settings[IEN]["evidence"]["size_step"] == proof


def test_fixed_minimum_evidence_has_scope_expiry_and_no_implicit_step(desk):
    _, runtime, worker, tick = desk
    row = product(IEN)
    contract = row.cfd_terms
    runtime.read_catalogue = lambda: NS(generation_id=worker.identity[0], rows=(row,))
    worker.followed = (IEN,)
    worker.action(("references", CAPITAL, periods(NOW)[0]))
    data = COSTS | dict(
        minimum_only=True,
        minimum_confirmed=contract.minimum_size,
        size_step_source=DOC,
        size_step_until="2026-12-09",
    )
    for edit in (
        {"size_step_source": ""},
        {"minimum_confirmed": D("999")},
        {"size_step": D("0.1")},
        {"size_step_until": "2026-12-07"},
        {"minimum_confirmed": None},
        {"minimum_only": "yes"},
    ):
        with pytest.raises(ValueError):
            worker.configure(IEN, data | edit)
        assert IEN not in worker.settings
    worker.configure(IEN, data)
    with pytest.raises(ValueError, match="fiche"):
        worker.configure(IEN, data | {"size_step_source": "", "size_step_until": "2026-12-10"})
    scope = worker.desk.scope
    worker.change(worker.identity, worker.connection)
    saved = worker.settings[IEN]
    current = current_contract(saved, scope, contract, NOW)
    assert current["fixed_minimum"] == contract.minimum_size and "size_step" not in current
    assert not previous_costs(saved, scope, contract, NOW)
    assert not current_contract(saved | {"size_step": D("0.1")}, scope, contract, NOW)
    assert not current_contract(saved, "other", contract, NOW)
    for changed in (
        replace(contract, minimum_size=D("999")),
        replace(contract, size_step=D("0.1")),
        replace(contract, expiry="APR-27"),
        replace(contract, currency="EUR"),
    ):
        assert not current_contract(saved, scope, changed, NOW)
        assert not previous_costs(saved, scope, changed, NOW + timedelta(days=1))
    tomorrow = NOW + timedelta(days=1)
    assert current_contract(saved, scope, contract, tomorrow) == {
        "fixed_minimum": contract.minimum_size,
        "fixed_profile": Profile().version,
        "hypothetical": False,
    }
    assert not current_contract(saved, scope, contract, NOW + timedelta(days=2))
    drafts = previous_costs(saved, scope, contract, tomorrow)
    assert drafts["slippage"] == 1 and drafts["commission_open"] == 0
    assert not {"margin_per_unit", "min_stop", "min_limit", "size_step"}.intersection(drafts)
    assert not previous_costs(saved, "other", contract, tomorrow)
    tick(elapsed("2026-12-09T08:00:00"))
    worker.followed = (IEN,)
    _, hints, sources = worker._suggestions(worker.clock())[IEN]
    assert hints["commission_open"] == 0 and "à reconfirmer" in sources["commission_open"]
    assert "commission_open" not in current_contract(saved, scope, contract, worker.clock())
    del saved["evidence"]["slippage"]
    assert "slippage" not in previous_costs(saved, scope, contract, tomorrow)


def test_legacy_increment_not_reconfirmed_without_primary_source(tmp_path):
    log = Ledger(tmp_path / "cycle.sqlite")
    a = Account("fictif", "DEMO", "EUR", D(3185), D(3000), None, None, None)
    day, week = periods(NOW)
    log.append(
        a.scope,
        NOW,
        "hypothèses",
        contract=OIL,
        day=day,
        week=week,
        expiry="APR-27",
        values=CAPITAL | COSTS | {"size_step": 1},
    )
    prior = restore(log, a, NOW)
    assert prior[""]["week_start"] == CAPITAL["week_start"]
    assert prior[OIL]["min_stop"] == 4 and "size_step" not in prior[OIL]
    assert not restore(log, replace(a, account_id="another"), NOW)
    assert not restore(log, a, NOW - timedelta(seconds=1))


def test_published_step_cannot_be_replaced_by_operator_or_reused_without_ig():
    c = product(PILOT_EPIC, step="0.5").cfd_terms
    values = COSTS | {"size_step": D("0.1")}
    cfg = prepare_contract("scope", NOW, c, values, {}, {})
    assert cfg["size_step"] == D("0.5")
    assert cfg["evidence"]["size_step"]["source"] == "IG · dealSizeIncrement"
    assert documented_step(cfg, "scope", replace(c, size_step=None), NOW) == (None, None)


def test_history_reconstruction_needs_confirmation_and_no_default_peak(flat):
    api, _, session, _, session_hints = flat
    session.references = session_hints
    for _ in range(3):
        values = session_hints.poll(session, api.now)
    assert "peak" not in values and not session.settings
    assert values == {"day_start": D("3187.50"), "week_start": D("3208.25")}
    with pytest.raises(ValueError, match="peak"):
        session.action(("references", values, periods(api.now)[0]))
    session.action(("references", values | {"peak": D(3300)}, periods(api.now)[0]))
    evidence = session.settings[""]["evidence"]
    assert evidence["week_start"]["history_days"] == 2
    assert evidence["day_start"]["history_days"] == 1
    assert "historique IG" in evidence["day_start"]["source"]
    assert "historique IG" not in evidence["peak"]["source"]
    assert not session.log.rows(session.desk.scope, ["mode"])


def test_partial_history_fails_to_define_a_peak_and_cannot_erase_prior_high(desk):
    api, _, session, tick = desk
    api.balances.update(balance=3400)
    tick(61)
    api.balances.update(balance=3200)
    out = tick(122)
    assert out[3].peak is None and not out[4].ok
    with pytest.raises(ValueError, match="sommet"):
        session.action(("references", CAPITAL, periods(api.now)[0]))
    assert not session.log.rows(session.desk.scope, ["références"])


def test_catalogue_proof_time_is_not_changed_by_a_quote(desk):
    _, runtime, session, _ = desk
    row = replace(product(IEN), cfd_verified_at_utc=NOW)
    runtime.read_catalogue = lambda: NS(generation_id=session.identity[0], rows=(row,))
    session.followed = (IEN,)
    packet = session._suggestions(NOW)
    proof = packet["catalogue"][IEN]
    assert proof["source"] == "ig-rest-market-details"
    assert proof["values"]["size_step"] is None
    assert proof["values"]["minimum_size"] is not None
    row = replace(
        row, provenance=replace(row.provenance, received_at_utc=NOW + timedelta(seconds=30))
    )
    session._suggestions(NOW + timedelta(seconds=30))
    journal = session.log.rows(session.desk.scope, ["fiche CFD"])
    assert len(journal) == 1
    assert journal[0]["payload"]["facts"]["verified_at"] == NOW.isoformat()


def test_expiring_entry_terms_keep_exit_rules_and_stop_never_moves_back():
    at = datetime(2026, 12, 9, 0, 0, 0, tzinfo=PARIS)
    position = {"opened": (at - timedelta(minutes=2)).isoformat()}
    saved = dict(
        day="2026-12-08", expiry="-", trail=D("4"), min_stop=D("4"), margin_per_unit=D("75")
    )
    cfg = protection_settings(saved, position, "-", at)
    assert cfg == {"trail": D("4")}
    assert not protection_settings(saved, position, "JAN-27", at)
    policy = ExitPolicy(min_stop=D(4), price_step=D("0.1"), **cfg)
    decision = manage_position("BUY", 8100, 8080, 8150, 8110, 8111, at, policy=policy)
    assert decision.action == "TIGHTEN" and decision.stop == D(8106)
    assert manage_position("BUY", 8100, 8107, 8150, 8110, 8111, at, policy=policy).action == "HOLD"


@pytest.mark.parametrize("when, expected", [(3, 23), (10, 25)])
def test_expiry_uses_actual_paris_day(when, expected):
    start = datetime(2027, when, {3: 28, 10: 31}[when], tzinfo=PARIS)
    assert datetime.fromisoformat(cutoff(start)) - start.astimezone(UTC) == timedelta(
        hours=expected
    )
