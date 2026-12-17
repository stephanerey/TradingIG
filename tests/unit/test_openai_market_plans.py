from __future__ import annotations

import json

import pytest

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.openai_market_context import (
    OPENAI_RESPONSES_URL,
    OpenAIContextProviderError,
    OpenAIHttpResponse,
)
from trading_ig_assistant.adapters.openai_market_plans import (
    MARKET_PLANS_PROMPT_VERSION,
    analyze_market_plans,
)


def _dossier() -> dict[str, object]:
    return {
        "as_of_utc": "2026-12-15T07:27:00Z",
        "markets": [
            {"market": "FRANCE_40", "bid": "8230.10", "ask": "8232.60",
             "levels": [{"id": "zone_fr"}, {"id": "stop_fr"}, {"id": "target_fr"}],
             "contracts": [{"contract_id": "cfd_fr"}]},
            {"market": "SPOT_GOLD", "bid": None, "ask": None,
             "levels": [], "contracts": []},
        ],
    }


def _scenario(**overrides: object) -> dict[str, object]:
    return {
        "decision": "WAIT", "bias": "UNKNOWN", "scenario": "Attendre une cotation IG",
        "trigger_basis": None, "trigger_operator": None, "trigger_ref": None,
        "zone_ref": None, "invalidation_ref": None, "target_ref": None,
        "horizon_minutes": 30, "review_when": ["Retour d’une cotation fraîche"],
        "counter_case": "Cotation encore indisponible", "fact": None, "source_ids": [],
        "contract_id": None, "fact_published_at_utc": None, "fact_available_at_utc": None,
        "event_status": "NONE", "event_source_ids": [], **overrides,
    }


def _plans(*, france: dict[str, object], gold: dict[str, object] | None = None):
    return {
        "summary": "Le France 40 mérite un suivi du repli",
        "priority_market": "FRANCE_40",
        "plans": [
            {"market": "FRANCE_40", "narrative": "Achat écarté à ce prix", "scenarios": [france]},
            {"market": "SPOT_GOLD", "narrative": "Attendre la cotation", "scenarios": [
                gold or _scenario(),
            ]},
        ],
    }


def _response(output: list[dict[str, object]], status: str = "completed") -> OpenAIHttpResponse:
    return OpenAIHttpResponse(
        json.dumps({"status": status, "output": output}).encode(),
        OPENAI_RESPONSES_URL,
        "application/json",
    )


def _message(text: str, **kwargs: object) -> dict[str, object]:
    return {"type": "message", "content": [{"type": "output_text", "text": text, **kwargs}]}


def test_shared_research_is_separate_and_only_cited_sources_are_addressable():
    calls = []

    def transport(endpoint, headers, body, timeout, response_limit):
        assert endpoint == OPENAI_RESPONSES_URL
        assert "Authorization" in headers
        assert timeout == 60 and response_limit > 0
        request = json.loads(body)
        assert request["store"] is False
        calls.append(request)
        if len(calls) == 1:
            assert "FRANCE_40" in request["input"] and "SPOT_GOLD" in request["input"]
            assert "8232.60" not in request["input"]
            assert request["tools"][0]["type"] == "web_search"
            return _response([
                {"type": "web_search_call", "status": "completed"},
                _message("Un communiqué officiel vient de paraître", annotations=[{
                    "type": "url_citation", "url": "https://facts.example/report",
                    "title": "Rapport",
                }]),
            ])
        assert "tools" not in request
        assert request["text"]["format"]["strict"] is True
        packet = json.loads(request["input"])
        assert packet["dossier"]["markets"][0]["ask"] == "8232.60"
        assert packet["sources"][0]["source_id"] == "web_1"
        return _response([_message(json.dumps(_plans(france=_scenario(
            decision="REJECT_AT_PRICE", bias="LONG", trigger_basis="BID", zone_ref="zone_fr",
            invalidation_ref="stop_fr", target_ref="target_fr", contract_id="cfd_fr",
            fact="Publication d’un communiqué", source_ids=["web_1"],
            event_status="CONFIRMED", event_source_ids=["web_1"],
            fact_published_at_utc="2026-12-15T07:15:00Z",
            fact_available_at_utc="2026-12-15T07:19:00Z",
        ))))])

    result = analyze_market_plans(
        _dossier(), api_key=SecretValue("test-key"), model="fixture-model", transport=transport,
    )

    assert len(calls) == 2
    assert result.prompt_version == MARKET_PLANS_PROMPT_VERSION
    assert result.priority_market == "FRANCE_40"
    scenario = result.plans[0].scenarios[0]
    assert scenario.decision == "REJECT_AT_PRICE"
    assert scenario.event_status == "CONFIRMED"
    assert result.sources[0].url == "https://facts.example/report"
    assert result.plans[1].scenarios[0].trigger_ref is None


@pytest.mark.parametrize("overrides", [
    {"zone_ref": "invented_zone"},
    {"decision": "ACTIVE", "bias": "LONG"},
    {"fact": "Affirmation non sourcée"},
    {"source_ids": ["invented_source"]},
    {"horizon_minutes": True},
    {"event_status": "UNCONFIRMED", "trigger_basis": "BID", "trigger_operator": "ENTER_ZONE",
     "zone_ref": "zone_fr"},
])
def test_rejects_unsupported_response_without_retry(overrides):
    calls = []

    def transport(*args):
        calls.append(json.loads(args[2]))
        assert "tools" not in calls[-1]
        return _response([_message(json.dumps(_plans(france=_scenario(**overrides))))])

    with pytest.raises(OpenAIContextProviderError) as error:
        analyze_market_plans(
            _dossier(), api_key=SecretValue("test-key"), model="fixture-model", transport=transport,
            allow_web_search=False,
        )

    assert error.value.reason_code == "AI_PLAN_INVALID"
    assert len(calls) == 1


def test_cancellation_between_requests_prevents_the_structured_call():
    calls = []

    def web(*_args):
        calls.append("web")
        return _response([
            {"type": "web_search_call", "status": "completed"},
            _message("Recherche sans source"),
        ])

    def structured(*_args):
        pytest.fail("A cancelled analysis must stop before the second request")

    with pytest.raises(OpenAIContextProviderError) as error:
        analyze_market_plans(
            _dossier(), api_key=SecretValue("test-key"), model="fixture-model",
            web_transport=web, transport=structured, request_allowed=lambda: not calls,
        )

    assert error.value.reason_code == "AI_PLAN_CANCELLED"
    assert calls == ["web"]


def test_private_field_is_rejected_before_web_or_analysis():
    dossier = _dossier()
    dossier["private_context"] = {"account_id": "never-send"}

    def transport(*_args):
        pytest.fail("Risk of forwarding private account data")

    with pytest.raises(ValueError, match="private field"):
        analyze_market_plans(
            dossier, api_key=SecretValue("test-key"), model="fixture-model", transport=transport,
        )


def test_market_analysis_does_not_treat_incomplete_provider_data_as_neutral():
    def transport(*_args):
        return _response([], status="incomplete")

    with pytest.raises(OpenAIContextProviderError) as error:
        analyze_market_plans(
            _dossier(), api_key=SecretValue("test-key"), model="fixture-model", transport=transport,
            allow_web_search=False,
        )

    assert error.value.reason_code == "AI_PROVIDER_RESPONSE_INCOMPLETE"


def test_completed_search_without_citations_can_still_return_a_local_idea():
    def transport(*args):
        payload = json.loads(args[2])
        if "tools" in payload:
            return _response([
                {"type": "web_search_call", "status": "completed"},
                _message("Un évènement supposé mais dépourvu de citation"),
            ])
        packet = json.loads(payload["input"])
        assert "sans preuve web citée" in packet["web_research"]
        assert "supposé" not in packet["web_research"]
        assert packet["sources"] == []
        return _response([_message(json.dumps(_plans(france=_scenario(
            decision="CONDITIONAL", bias="LONG", trigger_basis="BID",
            trigger_operator="ENTER_ZONE", zone_ref="zone_fr",
        ))))])

    result = analyze_market_plans(
        _dossier(), api_key=SecretValue("test-key"), model="fixture-model", transport=transport,
    )

    assert result.plans[0].scenarios[0].decision == "CONDITIONAL"
    assert result.plans[0].scenarios[0].fact is None
