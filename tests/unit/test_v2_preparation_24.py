"""Comptes, contrats et historique synthétiques. Aucun accès au réseau."""

from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from tests.integration.test_v2_finance_preparation import form as form
from tests.unit.test_v2_account_refresh import NOW
from tests.unit.test_v2_account_refresh import desk as desk
from tests.unit.test_v2_assumption_continuity import CAPITAL, COSTS, DOC, elapsed
from tests.unit.test_v2_reference_hints import flat as flat
from tests.unit.test_v2_risk import BUY, CFD, KW, SELL, A
from tests.unit.test_v2_session_inputs import GOLD, IEN, OIL, PILOT_EPIC, product
from trading_ig_assistant.domain.trading_preferences import TradingPreferences
from trading_ig_assistant.ui.pages.readiness_v2 import trading_hours
from trading_ig_assistant.v2.assumptions import (
    current_contract,
    documented_minimum,
    form_identity,
    prepare_contract,
    restore,
)
from trading_ig_assistant.v2.capital import periods
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.ledger import Ledger
from trading_ig_assistant.v2.readiness import instrument
from trading_ig_assistant.v2.risk import Profile, RiskBook, ticket


@pytest.mark.parametrize("key", COSTS)
def test_cost_needs_its_own_evidence_even_after_restart(tmp_path, key):
    contract = product(PILOT_EPIC, step="0.5").cfd_terms
    amounts = COSTS.copy()
    cfg = prepare_contract(A.scope, NOW, contract, amounts, {}, {})
    assert current_contract(cfg, A.scope, contract, NOW)[key] == amounts[key]
    del cfg["evidence"][key]
    log = Ledger(tmp_path / "synthetic.sqlite")
    log.append(
        A.scope, NOW, "hypothèses", contract=contract.epic, expiry=contract.expiry,
        day=cfg["day"], week=cfg["week"], values=amounts, evidence=cfg["evidence"],
    )
    for saved in (cfg, restore(log, A, NOW)[contract.epic]):
        assert saved[key] == amounts[key]
        current = current_contract(saved, A.scope, contract, NOW)
        assert key not in current
        assert set(COSTS) - {key} <= current.keys()
        terms = replace(CFD, **{k: current.get(k) for k in COSTS})
        assert key in str(ticket(A, terms, *BUY).reasons)


@pytest.mark.parametrize(
    "change",
    [
        {"source": "   "},
        {"verified_at": ""},
        {"valid_until": "inconnue"},
        {"verified_at": None},
        {"scope": "autre compte"},
        {"contract": {}},
    ],
)
def test_incomplete_proof_does_not_authorise_a_distance(change):
    contract = product(PILOT_EPIC, step="0.5").cfd_terms
    cfg = prepare_contract(A.scope, NOW, contract, COSTS.copy(), {}, {})
    cfg["evidence"]["min_stop"].update(change)
    assert "min_stop" not in current_contract(cfg, A.scope, contract, NOW)


@pytest.mark.parametrize("epic", [GOLD, IEN, OIL, PILOT_EPIC])
def test_fixed_size_proof_bound_to_exact_terms(flat, epic):
    api, runtime, session, _, _ = flat
    row = product(epic, "APR-27" if epic == OIL else None)
    runtime.read_catalogue = lambda: SimpleNamespace(generation_id=session.identity[0], rows=(row,))
    session.followed = (epic,)
    contract = row.cfd_terms
    assert contract.size_step is None
    scope = session.desk.scope
    args = (
        COSTS
        | CAPITAL
        | dict(
            minimum_only=True,
            minimum_confirmed=contract.minimum_size,
            capital_source="Relevés du compte fictif du 08 décembre 2026",
            min_stop=24,
            min_limit=24,
            size_step_until="2026-12-10",
            distance_until="2026-12-09",
        )
    )
    with pytest.raises(ValueError, match="fiche"):
        session.configure(epic, args)
    with pytest.raises(ValueError, match="Minimum modifié"):
        session.configure(epic, args | {"minimum_confirmed": D(9999)})
    session.configure(epic, args | {"size_step_source": DOC})
    assert session.desk.mode == Mode.OBSERVE
    assert session.settings[""]["evidence"]["peak"]["source"] == args["capital_source"]
    session.change(session.identity, session.connection)
    saved = session.settings[epic]
    minimum, proof = documented_minimum(saved, scope, contract, api.now)
    assert minimum == contract.minimum_size and proof["documented"]
    assert "size_step" not in saved and proof["source"] == DOC
    assert current_contract(saved, scope, contract, api.now)["commission_close"] == 0
    tomorrow = api.now + timedelta(days=1)
    assert current_contract(saved, scope, contract, tomorrow) == {
        "fixed_minimum": minimum,
        "fixed_profile": Profile().version,
        "hypothetical": False,
        "min_stop": 24,
        "min_limit": 24,
    }
    assert current_contract(saved, scope, contract, api.now + timedelta(days=2)) == {
        "fixed_minimum": minimum,
        "fixed_profile": Profile().version,
        "hypothetical": False,
    }
    assert not current_contract(saved, scope, contract, api.now + timedelta(days=3))
    for changed in (
        replace(contract, minimum_size=minimum * 2),
        replace(contract, expiry="MAR-28"),
        replace(contract, currency="GBP"),
        replace(contract, epic="OTHER"),
    ):
        assert not current_contract(saved, scope, changed, api.now)
    assert not current_contract(saved, "other", contract, api.now)


@pytest.mark.parametrize("direction", [BUY, SELL])
def test_singleton_price_reservation_and_last_check(direction):
    terms = replace(
        CFD, size_step=None, fixed_minimum=CFD.min_size, fixed_profile=Profile().version
    )
    changed = replace(Profile(), max_trade_risk_fraction=D(".0049"))
    assert "Profil modifié" in str(ticket(A, terms, *direction, profile=changed).reasons)
    assert not ticket(A, terms, *direction, size=1).ok
    assert not ticket(A, replace(terms, fixed_minimum=D(1)), *direction).ok
    assert not ticket(A, replace(terms, size_step=D(".1")), *direction).ok
    preview = ticket(A, terms, *direction, **KW)
    assert (preview.size, preview.net, preview.risk, preview.spread_cost) == (
        D(".5"),
        30,
        15,
        D(".75"),
    )
    with closing(RiskBook(":memory:")) as book:
        args = A, terms, *direction
        assert book.reserve("try", "id", *args, **KW) == preview
        assert book.recheck("try", *args, **KW) == preview
    hypothesis = replace(terms, hypothetical=True)
    assert not ticket(A, hypothesis, *direction).ok
    assert ticket(replace(A, environment="SIMULATION"), hypothesis, *direction).ok
    small = replace(A, equity=400, available=400, day_start=400, week_start=400, peak=400)
    assert "Minimum trop risqué" in str(ticket(small, terms, *direction).reasons)
    exhausted = ticket(replace(A, equity=3000), terms, *direction)
    assert "Budget épuisé" in str(exhausted.reasons)
    assert "Minimum trop risqué" not in str(exhausted.reasons)


def test_gui_fixed_document_and_controlled_simulation(form):
    c = product(PILOT_EPIC).cfd_terms
    info = form.settings["@guidance"]
    info["minimum"] = {"ONE": c.minimum_size}
    info["identity"] = {"ONE": form_identity(c)}
    form._load(refresh=True)
    for key, amount in (COSTS | CAPITAL).items():
        form.inputs[key].setText(str(amount))
    form.minimum_only.click()
    assert not form.verify_inputs.isEnabled()
    form.size_step_source.setText(DOC)
    assert not form.verify_inputs.isEnabled()
    form.capital_source.setText("Relevés fictifs 2026")
    form.verify_inputs.click()
    verb, epic, values, expected = form.commands.pop()
    assert (verb, epic) == ("configure", "ONE")
    assert values["minimum_only"] and not values["hypothetical"]
    assert values["minimum_confirmed"] == c.minimum_size and "size_step" not in values
    assert expected[-1] == form_identity(c)
    info["identity"]["ONE"] = form_identity(replace(c, minimum_size=c.minimum_size * 2))
    form._load(refresh=True)
    assert not form.minimum_only.isChecked() and not form.size_step_source.text()


def test_prospective_uses_original_receipt_and_never_qualifies_demo(flat):
    api, runtime, session, tick, _ = flat
    scope = session.desk.scope
    assert not session.settings
    with pytest.raises(ValueError):
        session.action(("prospective", "foreign"))
    session.action(("prospective", scope))
    assert session.prospective["amount"] == 3200
    assert session.desk.mode == Mode.OBSERVE
    assert not session.settings
    with pytest.raises(ValueError, match="déjà"):
        session.action(("prospective", scope))
    row = product(PILOT_EPIC)
    runtime.read_catalogue = lambda: SimpleNamespace(generation_id=session.identity[0], rows=(row,))
    session.followed = (PILOT_EPIC,)
    session.configure(
        PILOT_EPIC,
        COSTS
        | dict(
            minimum_only=True,
            hypothetical=True,
            minimum_confirmed=row.cfd_terms.minimum_size,
        ),
    )
    assert "" not in session.settings
    out = tick(62, [("mode", Mode.SIM, scope)])
    assert out[3].environment == "SIMULATION" and out[4].ok
    assert out[7]["@readiness"].usable == 0
    assert out[7]["@readiness"].prospective
    session.change(session.identity, session.connection)
    resumed = tick(63)
    assert resumed[2] == Mode.OBSERVE and not resumed[4].ok
    assert resumed[3].day_start is resumed[3].week_start is resumed[3].peak is None
    assert resumed[7]["@readiness"].usable is None
    assert len(session.log.rows(scope, ["évaluation prospective"])) == 1
    assert not session.log.rows(scope, ["réservé", "envoi"])


@pytest.mark.parametrize("kind", ["monday", "restart", "history_gap", "transfer"])
def test_qualified_midnight_monday_or_unproven_interval(flat, kind):
    api, _, session, tick, _ = flat
    when = elapsed("2026-12-13T23:59:00")
    start = NOW + timedelta(seconds=when)
    before = tick(when, [("references", CAPITAL, periods(start)[0])])
    assert before[3].equity == 3200 and before[3].peak == 3300
    if kind == "restart":
        session.change(session.identity, session.connection)
    if kind == "transfer":
        api.balances.update(balance=3300, available=3300)
    if kind != "history_gap":

        def empty(body):
            body["transactions"] = []
            body["metadata"]["size"] = 0

        api.modify = empty
    after = tick(when + 61)
    assert after[2] == Mode.OBSERVE and after[3].peak == 3300
    if kind in ("monday", "restart"):
        assert after[3].day_start == after[3].week_start == 3200
        assert after[4].ok
        assert session.settings[""]["evidence"]["day_start"]["observed_before"]
    else:
        assert after[3].day_start is after[3].week_start is None
        assert not after[4].ok and session.boundary.reason


@pytest.mark.parametrize("kind", ["recover", "unavailable", "transfer", "expired"])
def test_midnight_read_recovery_rechecks_the_exact_account_and_window(flat, kind):
    api, _, session, tick, _ = flat
    before = elapsed("2026-12-13T23:59:00")
    stamp = NOW + timedelta(seconds=before)
    verified = tick(before, [("references", CAPITAL, periods(stamp)[0])])
    assert verified[3].peak == 3300

    def offline(body):
        if kind == "unavailable" or len(api.intervals) == 1:
            raise TimeoutError("PRIVATE")
        body["transactions"] = []
        body["metadata"]["size"] = 0

    api.modify = offline
    for offset in (61, 62):
        pending = tick(before + offset)
        assert not pending[4].ok and pending[3].day_start is None
        assert len(api.intervals) == 1 and "2 s" in session.boundary.reason
    if kind == "transfer":
        api.balances.update(available=3300, balance=3300)
    offsets = {
        "recover": (63,),
        "unavailable": (63, 66, 67, 68, 80),
        "transfer": (122,),
        "expired": (181,),
    }
    for offset in offsets[kind]:
        after = tick(before + offset)
    assert after[2] == Mode.OBSERVE and after[3].peak == 3300
    assert "PRIVATE" not in session.boundary.reason
    if kind == "recover":
        assert len(api.intervals) == 2 and after[4].ok
        assert after[3].day_start == after[3].week_start == 3200
        assert session.settings[""]["evidence"]["day_start"]["observed_before"]
    else:
        assert len(api.intervals) == (3 if kind == "unavailable" else 1)
        assert after[3].day_start is after[3].week_start is None
        assert not after[4].ok and session.boundary.reason


def test_published_step_cannot_be_overridden_by_fixed_size():
    c = product(PILOT_EPIC, step="0.5").cfd_terms
    with pytest.raises(ValueError, match="Pas publié"):
        prepare_contract("test", NOW, c, {}, {"minimum_only": True}, {})


def test_expired_references_do_not_clear_locks_on_their_own():
    with closing(RiskBook(":memory:")) as book:
        before = replace(A, equity=D(3000))
        observed = book.observe(before, NOW)
        assert {"Jour", "Semaine"} <= set(observed.locks)
        after = replace(A, day_start=None, week_start=None)
        next_week = NOW + timedelta(days=7)
        assert {"Jour", "Semaine"} <= set(book.observe(after, next_week).locks)
        assert not book.observe(A, next_week).locks


def test_offline_oil_exact_alternative_and_reference_are_never_substituted(flat):
    api, runtime, session, _, _ = flat
    selected = product(OIL, "APR-27")
    other = "CC.D.CL.UEF.IP"
    candidate = replace(
        selected,
        epic=other,
        name="Pétrole américain fictif",
        expiry="-",
        cfd_terms=replace(selected.cfd_terms, epic=other, expiry="-"),
        status="TRADEABLE",
        cfd_verified_at_utc=api.now,
    )
    session.followed = (OIL,)
    session.market = {OIL: "US_CRUDE"}
    quote = SimpleNamespace(bid=D("7510"), offer=D("7512"), spread_at=lambda _: D("2"))
    reads = []

    def price(generation, expected, epic, currency):
        assert generation == session.identity[0] and expected is session.connection
        assert currency == "EUR" and epic == other
        reads.append(epic)
        return quote

    runtime.read_manual_cfd_quote = price

    def view(row):
        return instrument(
            session,
            OIL,
            selected,
            None,
            api.now,
            session.current_account,
            session.budget,
            session.risk.get_profile(session.current_account),
            None,
            rows=(selected, row),
        )

    item = view(candidate)
    assert not item.qualified and "APR-27" in str(item.missing)
    assert "indicatifs" in str(item.missing) and other in str(item.alternatives)
    assert session.followed == (OIL,) and session.market == {OIL: "US_CRUDE"}
    assert item.epic == OIL and item.expiry == "APR-27"
    for changed in (
        replace(candidate, status="OFFLINE"),
        replace(candidate, exact_identity=False),
        replace(candidate, cfd_verified_at_utc=api.now + timedelta(seconds=1)),
        replace(candidate, cfd_terms=None),
        replace(candidate, expiry="MAR-27"),
        replace(candidate, currency="USD"),
    ):
        assert not view(changed).alternatives
    assert reads == [other]
    quote.spread_at = lambda _: None
    assert not view(candidate).alternatives


def test_next_slot_in_paris_time_includes_weekend_and_dst():
    prefs = TradingPreferences(session_hours=(("US_CRUDE", 10, 18),))
    end = datetime(2026, 3, 27, 17, tzinfo=UTC)
    text = trading_hours(prefs, "US_CRUDE", end)
    assert "10 h à 18 h Paris" in text and "30/03 à 10 h" in text
    assert "créneau en cours" in trading_hours(prefs, "US_CRUDE", end - timedelta(hours=1))
