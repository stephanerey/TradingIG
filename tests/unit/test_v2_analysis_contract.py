"""Une preuve locale et sérialisée par observation, par révision et par niveau."""

import json
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from tests.fixtures.v2_france import EPIC, FRANCE, NOW, answer_for, envelope, inputs_for_case
from trading_ig_assistant.adapters.openai_session_packet import check_fields
from trading_ig_assistant.services.session_history import build_history
from trading_ig_assistant.v2.analysis import parse_response, reviewed_publication
from trading_ig_assistant.v2.analysis_book import AnalysisBook
from trading_ig_assistant.v2.analysis_packet import make_payload, technical, verify_packet


def _at(minutes):
    return (NOW + timedelta(minutes=minutes)).isoformat()


def _prepare(*, now=NOW, epic=EPIC, release=None, extras=(), previous=None):
    dossier, inputs = inputs_for_case(epic=epic, now=now)
    row = dossier["markets"][0]
    row["contracts"].extend({"contract_id": e, "type": t} for e, t in extras)
    if release:
        dossier["sources"].append(release)
        row["events"].append({"source_id": release["source_id"]})
    payload = make_payload(
        {"model": "fixture"},
        dossier,
        inputs,
        {},
        None,
        now,
        previous=previous,
        selection_only=False,
    )
    packet = verify_packet(json.dumps(payload).encode())
    answer = answer_for(packet)
    check_fields(answer, payload["text"]["format"]["schema"])
    return packet, answer


def _note(field, value, evidence):
    return {
        "field": field,
        "value": value,
        "reason": "Élément de preuve synthétique.",
        "evidence": evidence,
        "expires_at": _at(45),
    }


def _parse(packet, answer, **kw):
    return parse_response(packet, envelope(answer), received_at=kw.pop("at", NOW), **kw)


def _source(**changes):
    return {
        "source_id": "release_1",
        "title": "ECB raises interest rates",
        "url": "https://www.ecb.europa.eu/example",
        "material": True,
        "title_complete": True,
        "verification": "official",
        "published_at_utc": _at(-5),
        "first_received_at_utc": _at(-3),
        **changes,
    }


def test_three_epics_never_count_as_three_markets_or_borrow_contract_evidence():
    packet, answer = _prepare(extras=(("BB", "barrier"), ("OP", "option")))
    row = answer["markets"][0]
    row["contracts"] = [
        {"epic": e, "observations": [_note("specific", e, [e])]} for e in (EPIC, "BB", "OP")
    ]
    reply = _parse(packet, answer)
    book = AnalysisBook()
    book.apply(reply)
    assert not reply.errors
    assert {o.epic for o in reply.observations if o.epic} == {EPIC, "BB", "OP"}
    assert book.coverage([FRANCE, FRANCE, FRANCE], NOW)["NEUTRAL"] == 1
    assert book.coverage([FRANCE, "US_CRUDE"], NOW)["UNKNOWN"] == 1
    row["contracts"][2]["observations"][0]["evidence"] = row["plan"]["evidence"]
    mixed = _parse(packet, answer)
    assert not any(o.epic == "OP" for o in mixed.observations)
    assert mixed.plans[0].epic == EPIC and "inconnue" in mixed.errors[0]


def test_frozen_market_identity_proven_revisions_and_reformulations():
    first = _parse(*_prepare())
    other = _prepare(epic="SECOND.CFD")
    other[1]["markets"][0]["plan"]["rationale"] = "La même idée reformulée."
    second = _parse(*other)
    assert first.plans[0].plan_id == second.plans[0].plan_id
    assert first.plans[0].revision != second.plans[0].revision
    assert first.plans[0].revision == first.observations[0].revision
    book = AnalysisBook()
    assert book.apply(first).plans
    assert not book.apply(second).plans
    assert not book.apply(first).plans
    later = NOW + timedelta(hours=1)
    newer = _parse(*_prepare(now=later), at=later)
    assert book.apply(newer).plans
    assert book.get(FRANCE, "bias", previous=True) == first.observations[0]
    fresh_book = AnalysisBook()
    fresh_book.apply(newer)
    assert not fresh_book.apply(first).plans
    assert fresh_book.get(FRANCE, "bias").as_of == later


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("target", "8379.99"),
        ("stop", "8315"),
        ("direction", "SELL"),
        ("zone_id", "missing"),
        ("horizon_minutes", 241),
        ("advice_until", _at(272)),
        ("valid_from", _at(-1)),
    ],
)
def test_bad_plan_cannot_suppress_an_independently_valid_global_or_technical_field(field, value):
    packet, answer = _prepare(release=_source())
    answer["global"] = [_note("climate", "Prudence", ["release_1"])]
    answer["markets"][0]["plan"][field] = value
    reply = _parse(packet, answer)
    assert not reply.plans and reply.errors
    assert {o.field for o in reply.observations} >= {"climate", "bias", "trend"}


@pytest.mark.parametrize(
    "changes",
    [
        {"operator": "<"},
        {"timeframe": "M1"},
        {"count": True},
        {"count": 0},
        {"threshold": "8310"},
        {"upper": "8320"},
        {"side": "ASK"},
    ],
)
def test_ambiguous_m1_wrong_basis_or_wrong_threshold_has_no_authority(changes):
    packet, answer = _prepare()
    answer["markets"][0]["plan"]["steps"][0].update(changes)
    assert not _parse(packet, answer).plans


def test_confirmed_opposition_is_independent_of_an_invalid_target_and_has_a_bounded_life():
    packet, answer = _prepare(release=_source())
    row = answer["markets"][0]
    row["observations"].append(_note("suspend", "BUY", ["release_1"]))
    row["plan"]["target"] = "1000000"
    links = {"release_1": _source()["url"]}
    result = _parse(packet, answer, links=links)
    assert result.suspensions[0].value == "BUY"
    assert result.suspensions[0].expires_at == NOW + timedelta(minutes=45)
    assert not result.plans
    assert not _parse(packet, answer).suspensions  # Domaine de publication non attesté.
    assert not _parse(packet, answer, links={"release_1": "https://example.org"}).suspensions
    for changes in (
        {"material": False},
        {"title": "ECB denies rate increase"},
        {"verification": "social"},
        {"published_at_utc": _at(1)},
    ):
        packet, answer = _prepare(release=_source(**changes))
        answer["markets"][0]["observations"].append(_note("suspend", "BUY", ["release_1"]))
        invalid = _parse(packet, answer, links=links)
        assert not invalid.suspensions and not invalid.plans


def test_dossier_identity_references_duplicate_and_redaction():
    packet, answer = _prepare()
    row = answer["markets"][0]
    altered = deepcopy(packet)
    altered["dossier"]["markets"][0]["session"]["bars"]["M5"].pop()
    assert not _parse(altered, answer).observations
    answer["dossier_id"] = "previous"
    assert not _parse(packet, answer).plans
    answer["dossier_id"] = packet["dossier_id"]
    row["observations"].append({**row["observations"][0], "value": "SHORT"})
    result = _parse(packet, answer)
    assert not any(o.field == "bias" for o in result.observations)
    assert result.errors and not result.plans
    answer["markets"].append(row)
    assert not _parse(packet, answer).observations
    answer["summary"] = "password=not-for-logs"
    assert _parse(packet, answer).response == {}
    dossier, inputs = inputs_for_case()
    with pytest.raises(ValueError, match="PRIVEE"):
        make_payload({}, dossier, inputs, {}, "password=not-for-logs", NOW)


def test_h4_does_not_jump_a_gap_or_read_an_intrabar_high_and_h1_survives_m1_gaps():
    _, inputs = inputs_for_case()
    h = inputs[FRANCE].history
    data = technical(h)
    assert len(data["bars"]["H4"]) == 32
    assert data["indicators"]["H1"]["ema9"] and data["indicators"]["H1"]["macd12_26_9"]
    assert Decimal(data["indicators"]["M5"]["atr14"]) > 0
    assert data["indicators"]["M15"]["state"] == "WARMING_UP"
    bars = [b for b in h.bars if b.minutes == 60]
    without = technical(replace(h, bars=tuple(bars)))
    assert data["indicators"]["H1"] == without["indicators"]["H1"]
    bars[-4] = replace(bars[-4], ready=NOW + timedelta(seconds=30), high=Decimal(50000))
    reduced = technical(build_history(h.epic, h.expiry, bars, NOW))
    assert len(reduced["bars"]["H4"]) == 31
    assert reduced["indicators"]["H1"]["state"] == "WARMING_UP"
    assert "50000" not in json.dumps(reduced)


def test_prior_hours_only_warm_up_technical_series_without_moving_the_proven_week():
    _, inputs = inputs_for_case()
    history = inputs[FRANCE].history
    first = next(b for b in history.bars if b.minutes == 60)
    before = [
        replace(
            first, start=first.start - timedelta(hours=i), ready=first.ready - timedelta(hours=i)
        )
        for i in range(24, 0, -1)
    ]
    new = build_history(EPIC, "-", [*before, *history.bars], NOW)
    assert len(new.warmup) == 24
    data = technical(new)
    assert len(data["bars"]["H1"]) == 130
    assert data["indicators"]["H4"]["warmup"] == 6
    assert data["indicators"]["H4"]["macd12_26_9"]
    assert data["indicators"]["H1"]["warmup"] == 24
    assert data["bars"]["H1"][0][0] == first.id


def test_event_needs_two_matching_editions_and_a_later_verified_review():
    agenda = _source(
        source_id="calendar_1",
        event_key="ecb_decision_1",
        title="ECB policy meeting",
        scheduled_at_utc=_at(15),
        published_at_utc=None,
    )
    packet, answer = _prepare(release=agenda)
    raw = answer["markets"][0]["plan"]
    raw["scenario"] = "event"
    raw["steps"].insert(
        0,
        {
            **raw["steps"][0],
            "kind": "EVENT",
            "timeframe": "EVENT",
            "event_id": "calendar_1",
            "count": 1,
        },
    )
    raw["evidence"].append("calendar_1")
    initial = _parse(packet, answer)
    (plan,) = initial.plans
    book = AnalysisBook()
    book.apply(initial)
    previous = book.prior()
    assert previous[FRANCE]["event_plan"]["event_key"] == "ecb_decision_1"
    assert not reviewed_publication(plan, initial)

    later = NOW + timedelta(hours=1)

    def review(*, revision=plan.revision, link=True, **changes):
        release = _source(
            **{
                "event_key": "ecb_decision_1",
                "published_at_utc": _at(16),
                "first_received_at_utc": _at(17),
                **changes,
            }
        )
        packet, answer = _prepare(now=later, release=release, previous=previous)
        row = answer["markets"][0]
        row["plan"] = None
        row["observations"] = [
            {**_note("publication", revision, [release["source_id"]]), "expires_at": _at(90)}
        ]
        links = {release["source_id"]: release["url"]} if link else {}
        return _parse(packet, answer, at=later, links=links)

    valid = review()
    assert not valid.errors
    assert reviewed_publication(plan, valid) == "calendar_1"
    assert not reviewed_publication(plan, replace(valid, links=()))
    assert not reviewed_publication(plan, replace(valid, observations=()))
    assert not reviewed_publication(plan, replace(valid, received_at=NOW))
    assert not reviewed_publication(replace(plan, epic="OTHER"), valid)
    assert not reviewed_publication(plan, review(event_key="ecb_decision_2"))
    assert not reviewed_publication(plan, review(published_at_utc=_at(14)))
    assert not reviewed_publication(plan, review(revision="other_revision"))
    assert not reviewed_publication(plan, review(verification="unconfirmed"))
    assert not reviewed_publication(plan, review(link=False))
    assert not reviewed_publication(plan, review(scheduled_at_utc=_at(70), published_at_utc=None))
    packet, _ = _prepare(release={**agenda, "scheduled_at_utc": _at(250)})
    answer["dossier_id"] = packet["dossier_id"]
    assert not _parse(packet, answer).plans


def test_reactions_compare_serialized_m5_closes_and_nonfinite_response_never_reaches_journal():
    packet, answer = _prepare(release=_source())
    row = packet["dossier"]["markets"][0]
    (reaction,) = row["observed_reactions"]
    assert reaction["base"] == row["session"]["bars"]["M5"][-2][0]
    assert reaction["latest"] == row["session"]["bars"]["M5"][-1][0]
    answer["markets"][0]["plan"]["entry"] = float("nan")
    result = parse_response(packet, answer, received_at=NOW)
    assert result.response == {} and result.errors
    assert not AnalysisBook().apply(result).plans
