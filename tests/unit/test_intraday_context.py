"""Fictitious, dated intraday opinions. No transport, model or trading dependency."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from trading_ig_assistant.domain.market_advice import MarketAdvice
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.intraday_context import adapt, parse_bias
from trading_ig_assistant.services.market_plan_advice import qualify_advice

NOW = datetime(2026, 12, 21, 14, tzinfo=UTC)
RECEIVED = NOW + timedelta(seconds=3)
EXPIRES = NOW + timedelta(minutes=2)
EPIC = "IX.D.NASDAQ.IEN.IP"
MARKET = CanonicalUnderlyingId.US_TECH_100.value
TITLE = "FOMC cuts federal funds rate"
SOURCES = ("test-event",)
ACCOUNT = "local-fixture"
BODY = dict(
    epic=EPIC,
    side="LONG",
    as_of_utc=NOW.isoformat(),
    expires_at_utc=EXPIRES.isoformat(),
    sources=list(SOURCES),
    horizon_minutes=2,
    fact=TITLE,
    invalidation="Effet annulé par un démenti",
)


def _qualified(side="LONG"):
    published = (NOW - timedelta(minutes=2)).isoformat()
    source = {
        "source_id": SOURCES[0],
        "title": TITLE,
        "title_complete": True,
        "url": "https://www.federalreserve.gov/releases/",
        "verification": "official",
        "published_at_utc": published,
        "first_received_at_utc": NOW.isoformat(),
    }
    dossier = {
        "as_of_utc": NOW.isoformat(),
        "sources": [source],
        "markets": [{"market": MARKET, "reference_epic": EPIC, "events": [source]}],
    }
    opinion = MarketAdvice(
        side,
        "FAVOR_" + side,
        "MEDIUM",
        2,
        "CONFIRMED",
        "MATERIAL",
        TITLE,
        SOURCES,
        published,
        None,
        SOURCES[0],
        "Justification fictive",
        BODY["invalidation"],
        "Prochaine clôture",
    )
    return qualify_advice(
        advice=opinion,
        market=MARKET,
        epic=EPIC,
        session=(1, "demo", ACCOUNT),
        revision=1,
        model="fixture",
        prompt_version="fixture",
        dossier=dossier,
        received_at_utc=RECEIVED,
    )


@pytest.mark.parametrize(
    ("side", "sign", "label"), [("LONG", 1, "Haussier"), ("SHORT", -1, "Baissier")]
)
def test_existing_verified_flow_matches_explicit_fixture_until_original_expiry(side, sign, label):
    advice = _qualified(side)
    assert advice.status == "QUALIFIED"
    bias = adapt(advice, ACCOUNT, EPIC)
    assert bias == parse_bias(json.dumps(dict(BODY, side=side)), RECEIVED, SOURCES)
    assert bias.side == sign and bias.expires == advice.expires_at_utc == EXPIRES
    assert not bias.valid(EPIC, NOW) and bias.label(EPIC, NOW) == "Avis non reçu"
    assert bias.valid(EPIC, RECEIVED) and label in bias.label(EPIC, RECEIVED)
    assert not bias.valid(EPIC, EXPIRES) and bias.label(EPIC, EXPIRES) == "Avis expiré"
    assert not bias.valid(EPIC, NOW + timedelta(minutes=14))
    assert (
        not bias.valid("OTHER", RECEIVED) and bias.label("OTHER", RECEIVED) == "Avis hors contrat"
    )
    assert not bias.valid(EPIC, RECEIVED.replace(tzinfo=None))


def test_scoped_opinion_never_reused_across_accounts_or_contracts():
    advice = _qualified()
    assert adapt(None, ACCOUNT, EPIC) is None
    assert adapt(advice, "other", EPIC) is None
    assert adapt(advice, ACCOUNT, "OTHER") is None
    assert adapt(replace(advice, environment="live"), ACCOUNT, EPIC) is None


@pytest.mark.parametrize(
    "change",
    [
        dict(status="UNVERIFIED"),
        dict(view="WAIT"),
        dict(status="EXPIRED"),
        dict(view="NO_EDGE"),
        dict(strength="LOW"),
        dict(bias="SHORT"),
        dict(horizon_minutes=0),
        dict(fact=None),
        dict(reason=" "),
        dict(source_ids=()),
        dict(counter_case=" "),
        dict(available_at_utc=RECEIVED),
        dict(impact="UNKNOWN"),
        dict(expires_at_utc=NOW + timedelta(minutes=15)),
    ],
)
def test_absent_ambiguous_stale_or_unsupported_opinions_have_no_directional_effect(change):
    assert not adapt(replace(_qualified(), **change), ACCOUNT, EPIC).valid(EPIC, RECEIVED)


@pytest.mark.parametrize(
    "change",
    [
        dict(side="WAIT"),
        dict(confirmed=True),
        dict(status="QUALIFIED"),
        dict(received=NOW.isoformat()),
        dict(invalidation=""),
        dict(fact=None),
        dict(sources=[]),
        dict(sources=["unverified"]),
        dict(sources=list(SOURCES) * 2),
        dict(horizon_minutes=True),
        dict(horizon_minutes=2.0),
        dict(as_of_utc=EXPIRES.isoformat()),
        dict(expires_at_utc=RECEIVED.isoformat()),
        dict(expires_at_utc="2026-12-21T14:15:00Z"),
        dict(as_of_utc="2026-12-21T14:00:00"),
        dict(as_of_utc="2026-12-21T15:00:00+01:00"),
    ],
)
def test_fixture_only_accepts_complete_dated_observations_with_external_proof(change):
    with pytest.raises(ValueError):
        parse_bias(json.dumps(dict(BODY, **change)), RECEIVED, SOURCES)


def test_fixture_rejects_duplicate_keys_and_missing_field():
    with pytest.raises(ValueError):
        parse_bias('{"side":"SHORT",' + json.dumps(BODY)[1:], RECEIVED, SOURCES)
    with pytest.raises(ValueError):
        parse_bias(json.dumps({k: v for k, v in BODY.items() if k != "fact"}), RECEIVED, SOURCES)
