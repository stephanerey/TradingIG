from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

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
from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.openai_activity import OpenAIActivityJournal, failure_detail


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


def _neutral_advice():
    return {
        "bias": "UNKNOWN", "view": "NO_EDGE", "strength": "UNKNOWN", "horizon_minutes": 15,
        "event_status": "NONE", "impact": "UNKNOWN", "fact": None, "source_ids": [],
        "published_at_utc": None, "available_at_utc": None, "event_id": None,
        "reason": "Contexte absent", "counter_case": "Couverture incomplète",
        "review_when": "Au prochain fait disponible",
    }


def _plans(*, france: dict[str, object], gold: dict[str, object] | None = None):
    return {
        "summary": "Le France 40 mérite un suivi du repli",
        "priority_market": "FRANCE_40",
        "plans": [
            {"market": "FRANCE_40", "narrative": "Achat écarté à ce prix",
             "advice": _neutral_advice(), "scenarios": [france]},
            {"market": "SPOT_GOLD", "narrative": "Attendre la cotation",
             "advice": _neutral_advice(), "scenarios": [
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
        assert timeout == (60 if calls else 110) and response_limit > 0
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

    result = analyze_market_plans(
        _dossier(), api_key=SecretValue("test-key"), model="fixture-model", transport=transport,
        allow_web_search=False,
    )
    france, gold = result.plans
    assert not france.scenarios and france.rejections
    assert len(gold.scenarios) == 1 and not gold.rejections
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

@pytest.fixture
def clocked_cycle(tmp_path):
    store = SQLiteStore(tmp_path / "attempts.sqlite")
    store.initialize()
    zero = datetime(2026, 12, 15, 7, 27, tzinfo=UTC)
    clock = [0.]
    activity = OpenAIActivityJournal(
        JournalEventRepository(store), now=lambda: zero + timedelta(seconds=clock[0]),
    )
    return clock, activity


def _web_response():
    return _response([
        {"type": "web_search_call", "status": "completed"},
        _message("Communiqué publié", annotations=[{
            "type": "url_citation", "url": "https://facts.example/report", "title": "Rapport",
        }]),
    ])


def test_timed_cycle_rebuilds_price_packet_and_keeps_two_validated_attempts(clocked_cycle):
    clock, activity = clocked_cycle
    seen, attempts, counts = [], [], []

    def transport(_url, headers, body, timeout, _limit):
        attempts.append((headers["X-Client-Request-Id"], timeout))
        if len(attempts) == 1:
            clock[0] += 65
            response = _web_response()
        else:
            assert json.loads(json.loads(body)["input"])["dossier"]["markets"][0]["bid"] == "8231"
            clock[0] += 20
            response = _response([_message(json.dumps(_plans(france=_scenario())))])
        return OpenAIHttpResponse(
            response.body, response.final_url, response.content_type, f"req_{len(attempts)}",
        )

    def refresh():
        assert clock[0] == 65
        updated = _dossier()
        updated["as_of_utc"] = "2026-12-15T07:28:05Z"
        updated["markets"][0]["bid"] = "8231"
        return updated

    analyze_market_plans(
        _dossier(), api_key=SecretValue("test-key"), model="fixture", refresh_dossier=refresh,
        monotonic=lambda: clock[0], deadline=180, cycle_id="cycle5", on_dispatch=counts.append,
        origin=AnalysisOrigin.AUTOMATIC,
        transport=activity.track(
            kind="plans_structured", model="fixture", markets=("FRANCE_40", "SPOT_GOLD"),
            transport=transport, on_activity=seen.append,
        ),
    )
    assert counts == ["plans_web", "plans_structured"]
    assert attempts[0][0] != attempts[1][0]
    structured, web = activity.recent()
    assert attempts == [(web.request_id, 110.), (structured.request_id, 60.)]
    assert [a.duration_seconds for a in (web, structured)] == [65., 20.]
    assert [a.provider_request_id for a in (web, structured)] == ["req_1", "req_2"]
    assert structured.scenario_count == 2 and web.scenario_count is None
    assert all(a.validation == "VALID" for a in (web, structured))
    assert all(a.origin == AnalysisOrigin.AUTOMATIC and a.cycle_id == "cycle5" for a in seen)


@pytest.mark.parametrize(("elapsed", "deadline", "reason"), [
    (111., 180., "TIMEOUT"),
    (110., 110., "AI_PLAN_EXPIRED"),
    (180., 180., "AI_PLAN_EXPIRED"),
])
def test_late_web_response_cannot_start_synthesis(clocked_cycle, elapsed, deadline, reason):
    clock, activity = clocked_cycle
    attempts = []

    def transport(_url, _headers, _body, timeout, _limit):
        attempts.append(timeout)
        clock[0] += elapsed
        return _web_response()

    with pytest.raises(OpenAIContextProviderError) as error:
        analyze_market_plans(
            _dossier(), api_key=SecretValue("test-key"), model="fixture",
            monotonic=lambda: clock[0], deadline=deadline,
            transport=activity.track(
                kind="plans_web", model="fixture", markets=("FRANCE_40",), transport=transport,
            ),
        )
    assert failure_detail(error.value) == reason
    record, = activity.recent()
    assert attempts == [110.]
    assert record.delivery == "received" and record.validation == reason


def test_partial_cycle_limits_structured_timeout_to_remaining_and_reuses_research(clocked_cycle):
    clock, activity = clocked_cycle
    cached = []
    calls = []

    def transport(_url, _headers, body, timeout, _limit):
        calls.append(timeout)
        if "tools" in json.loads(body):
            clock[0] += 65
            return _web_response()
        if len(calls) == 2:
            clock[0] += 10
            return OpenAIHttpResponse(b"{invalid", OPENAI_RESPONSES_URL, "application/json")
        return _response([_message(json.dumps(_plans(france=_scenario())))])

    shared = dict(
        api_key=SecretValue("test-key"), model="fixture", monotonic=lambda: clock[0],
        transport=activity.track(
            kind="plans_web", model="fixture", markets=("FRANCE_40",), transport=transport,
        ),
    )
    with pytest.raises(OpenAIContextProviderError) as error:
        analyze_market_plans(_dossier(), **shared, on_research=cached.append, deadline=100)
    assert failure_detail(error.value) == "INVALID_JSON"
    analyze_market_plans(_dossier(), **shared, research=cached[0])
    assert calls == [100., 35., 60.]
    resumed, failed, web = activity.recent()
    assert resumed.kind == failed.kind == "plans_structured"
    assert failed.delivery == "received" and failed.validation == "INVALID_JSON"
    assert web.cycle_id == failed.cycle_id != resumed.cycle_id
    assert all(a.origin == AnalysisOrigin.MANUAL for a in (resumed, failed, web))


def test_large_citation_urls_are_kept_locally_when_packet_would_exceed_wire_limit():
    from trading_ig_assistant.services.openai_web_research import WebResearchResult

    dossier = _dossier()
    dossier["text"] = "x" * 55000
    urls = tuple((f"https://www.bea.gov/{i}/" + "a" * 1900, f"GDP {i}") for i in range(24))

    def capture(_url, _headers, body, _timeout, _max):
        assert len(body) <= 96000
        packet = json.loads(json.loads(body)["input"])
        assert len(packet["sources"]) == 24 and packet["sources"][0]["host"] == "www.bea.gov"
        assert packet["dossier"] == dossier
        return _response([_message(json.dumps(_plans(france=_scenario())))])

    result = analyze_market_plans(
        dossier, model="fixture", api_key=SecretValue("fixture"), transport=capture,
        research=WebResearchResult("test", "fixture", "Facts", urls),
    )
    assert tuple(item.url for item in result.sources) == tuple(url for url, _ in urls)

@pytest.mark.parametrize(("elapsed", "deadline", "code"), [
    (61, 180, "TIMEOUT"), (32, 30, "AI_PLAN_EXPIRED"),
])
def test_valid_late_commentary_is_preserved_once_without_priority(
    clocked_cycle, elapsed, deadline, code,
):
    clock, activity = clocked_cycle
    receipts = []
    calls = []

    def transport(_url, _headers, body, timeout, _limit):
        calls.append(timeout)
        clock[0] += elapsed
        return _response([_message(json.dumps(_plans(france=_scenario())))])

    with pytest.raises(OpenAIContextProviderError) as error:
        analyze_market_plans(
            _dossier(), api_key=SecretValue("fixture"), model="fixture",
            allow_web_search=False, monotonic=lambda: clock[0], deadline=deadline,
            on_late=receipts.append,
            transport=activity.track(
                kind="plans_structured", model="fixture", markets=("FRANCE_40",),
                transport=transport,
            ),
        )
    assert failure_detail(error.value) == code
    assert calls == [min(60, deadline)]
    assert len(receipts) == 1 and receipts[0].priority_market is None
    assert receipts[0].plans[0].narrative == "Achat écarté à ce prix"
    assert activity.recent()[0].validation == code


def test_output_limit_is_preserved_for_structured_replies(clocked_cycle):
    _, activity = clocked_cycle
    receipts = []

    def transport(*_args):
        return OpenAIHttpResponse(
            json.dumps({
                "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
            }).encode(),
            OPENAI_RESPONSES_URL, "application/json",
        )

    with pytest.raises(OpenAIContextProviderError) as error:
        analyze_market_plans(
            _dossier(), api_key=SecretValue("fixture"), model="fixture",
            allow_web_search=False, on_late=receipts.append,
            transport=activity.track(
                kind="plans_structured", model="fixture", markets=("FRANCE_40",),
                transport=transport,
            ),
        )
    assert failure_detail(error.value) == "OUTPUT_LIMIT"
    assert not receipts
    assert activity.recent()[0].validation == "OUTPUT_LIMIT"
