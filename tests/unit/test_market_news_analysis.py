from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from trading_ig_assistant.adapters.openai_market_context import (
    OPENAI_RESPONSES_URL,
    OpenAIContextProviderError,
    OpenAIHttpResponse,
)
from trading_ig_assistant.app.projections.account_projection import build_account_header_projection
from trading_ig_assistant.app.projections.scanner_assisted_news import (
    demo_news_scope,
    qualify_demo_assisted_news,
)
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.macro_context import DirectionalBias
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.services.market_news_analysis import (
    MarketNewsAnalysisExpired,
    NoMarketNewsEvidence,
    prepare_market_news_analysis,
    run_market_news_analysis,
)
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment

AS_OF = datetime(2026, 12, 9, 10, 44, tzinfo=UTC)
FRANCE = CanonicalUnderlyingId.FRANCE_40
TITLE = "En novembre, la production industrielle progresse de 1,0 %"
EU_TITLE = "Euro area GDP increases by 0.4%, with growth in several countries"


def _news(
    *,
    identity="fr-1",
    title=TITLE,
    url="https://www.insee.fr/fr/statistiques/91001",
    source="Insee — Informations rapides",
    age=timedelta(hours=1),
    observed=AS_OF - timedelta(minutes=5),
    verification="official",
    category=ContextCategory.GROWTH,
    tags=(),
) -> WatchItem:
    return WatchItem(
        identity,
        title,
        source,
        url,
        category,
        observed,
        published_at_utc=AS_OF - age if age is not None else None,
        verification=verification,
        tags=tags,
        markets=(FRANCE,),
    )


def _eurostat(*, title=EU_TITLE, age=timedelta(days=2)) -> WatchItem:
    return _news(
        identity="eu-1",
        title=title,
        url="https://ec.europa.eu/eurostat/product?code=2-07122026-AP",
        source="Eurostat",
        age=age,
        tags=("eurostat-indicator",),
    )


def _prepare(*items, horizon=SentimentHorizon.INTRADAY):
    return prepare_market_news_analysis(
        market=FRANCE,
        horizon=horizon,
        items=items,
        as_of_utc=AS_OF,
    )


def _row(
    identity="news_1",
    *,
    direction="bullish",
    impact="medium",
    reason="growth",
    excerpt="la production industrielle progresse de 1,0 %",
):
    return {
        "source_id": identity,
        "direction": direction,
        "impact": impact,
        "reason": reason,
        "fact_excerpt": excerpt,
    }


def _response(output):
    return OpenAIHttpResponse(
        json.dumps(
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": json.dumps(output)}],
                    }
                ],
            }
        ).encode(),
        OPENAI_RESPONSES_URL,
        "application/json",
    )


def _run(request, *rows):
    return run_market_news_analysis(
        request,
        api_key="fixture-not-an-api-key",
        now_provider=lambda: AS_OF,
        transport=lambda *_: _response({"assessments": list(rows)}),
    )


def test_demo_assistance_uses_two_independent_official_facts_with_different_ages():
    ecb = _news(
        identity="ecb-rates",
        title="Monetary policy decision: ECB lowered its deposit facility rate",
        url="https://www.ecb.europa.eu/press/pr/date/2026/test",
        source="ECB",
        age=timedelta(hours=2),
        category=ContextCategory.RATES,
    )
    assessment = _run(
        _prepare(_news(), ecb),
        _row(impact="low"),
        _row(
            "news_2", impact="low", reason="rates", excerpt="ECB lowered its deposit facility rate",
        ),
    )
    assert assessment.score == 22 and assessment.confidence == "medium"
    assert {proof.contribution for proof in assessment.evidence} == {12, 10}

    now = AS_OF + timedelta(seconds=10)
    calendar = score_market_sentiment(FRANCE, (), as_of_utc=now, calendar_covered=True)
    assisted = qualify_demo_assisted_news(assessment, (calendar,), now=now)
    assert assisted is not None
    assert assisted.sentiment.score == assessment.score
    assert assisted.sentiment.event_risk is calendar.event_risk
    assert assisted.sentiment.timing == calendar.timing
    no_coverage = qualify_demo_assisted_news(
        assessment, (replace(calendar, calendar_covered=False, timing="unknown"),), now=now,
    )
    assert no_coverage is not None and not no_coverage.sentiment.calendar_covered

    insee, ecb_fact = assessment.evidence
    for rejected in (
        replace(assessment, confidence="low"),
        replace(assessment, contradictory=True),
        replace(assessment, expires_at_utc=now),
        replace(assessment, evidence=(insee, replace(ecb_fact, fact_excerpt="invented text"))),
        replace(assessment, evidence=(insee, replace(
            ecb_fact,
            item=replace(ecb, source_url="https://www.insee.fr/fr/statistiques/91005"),
        ))),
    ):
        assert qualify_demo_assisted_news(rejected, (calendar,), now=now) is None
    contradicted = replace(calendar, score=-25, bias=DirectionalBias.BEARISH)
    assert qualify_demo_assisted_news(assessment, (contradicted,), now=now) is None


def test_automatic_news_proof_scope_depends_on_demo_account_and_connection_generation():
    account = Account("fixture-demo", "Compte de test", "CFD", "EUR", balance=1000)
    header = build_account_header_projection(
        generation_id=1, account=account, environment="demo", execution_mode="automatic",
        open_positions_count=0, rest_status="connected", stream_status="live",
        ai_status="configured", generated_at_utc=AS_OF,
    )
    scope = demo_news_scope(header)
    assert scope and demo_news_scope(replace(header, generation_id=2)) != scope
    assert demo_news_scope(replace(header, account_id="another-demo")) != scope
    assert not demo_news_scope(replace(header, ig_environment="live"))
    assert not demo_news_scope(replace(header, product_account_type="SPREADBET"))
    assert not demo_news_scope(replace(header, ig_rest_status="disconnected"))


def test_official_us_statistics_without_consensus_stay_context_if_model_supplies_direction():
    market = CanonicalUnderlyingId.US_TECH_100
    title = "U.S. real GDP increases by 1.0%"
    release = replace(
        _news(
            identity="us-gdp",
            title=title,
            url="https://www.bea.gov/news/2026/us-gdp",
            source="U.S. Bureau of Economic Analysis",
            tags=("us", "national-macro-release"),
        ),
        markets=(market,),
    )
    request = prepare_market_news_analysis(
        market=market,
        horizon=SentimentHorizon.INTRADAY,
        items=(release,),
        as_of_utc=AS_OF,
    )
    for row in (
        _row(excerpt="GDP increases by 1.0%"),
        _row(direction="unknown", impact="unknown", reason="insufficient", excerpt=None),
    ):
        assessment = _run(request, row)
        assert assessment.score is None and assessment.bias is DirectionalBias.UNKNOWN
        (evidence,) = assessment.evidence
        assert evidence.reason_code == "national_release_without_consensus"
        assert evidence.contribution is None


def test_review_prioritizes_dedicated_timed_sources_and_limits_single_provider():
    direct = _news()
    backup = _news(
        identity="fr-2",
        title="Les prix des services de transport français diminuent",
        url="https://www.insee.fr/fr/statistiques/91002",
        age=timedelta(hours=2),
    )
    excess = replace(
        backup,
        item_id="fr-3",
        title="Les prix des loyers se stabilisent",
        source_url="https://www.insee.fr/fr/statistiques/91003",
        published_at_utc=AS_OF - timedelta(hours=5),
    )
    regional = _eurostat()
    unavailable = _news(identity="unknown", age=None)
    unconfirmed = replace(direct, item_id="unconfirmed-copy", verification="unconfirmed")
    future = replace(direct, item_id="future", observed_at_utc=AS_OF + timedelta(seconds=1))
    council = _news(
        identity="fisheries",
        title="Council agrees targeted changes to simplify fisheries and aquaculture",
        url="https://www.consilium.europa.eu/en/press/press-releases/item",
    )
    candidate_pool = (unavailable, future, regional, excess, direct, backup, unconfirmed, council)
    request = _prepare(*candidate_pool, horizon=SentimentHorizon.WEEK)
    assert request.items == (direct, backup, regional)
    assert 0 < request.estimated_input_tokens < 4_000

    intraday = _prepare(*candidate_pool)
    assert intraday.items == (direct, backup)
    with pytest.raises(NoMarketNewsEvidence):
        _prepare(council, unavailable, unconfirmed, future, regional)


def test_one_confirmed_call_shares_only_reviewed_facts_and_returns_a_scored_citation():
    item = _news()
    request = _prepare(item)
    seen = []

    def transport(endpoint, headers, body, timeout, response_limit):
        assert endpoint == OPENAI_RESPONSES_URL
        assert headers["Authorization"] == "Bearer fixture-not-an-api-key"
        assert timeout > 0 and response_limit <= 100_000
        payload = json.loads(body)
        seen.append(payload)
        contents = json.loads(payload["input"])
        assert contents["market"] == "France 40, France large-cap equity index"
        assert contents["horizon"] == "intraday"
        assert contents["news"] == [
            {
                "source_id": "news_1",
                "title": item.title,
                "source": item.source,
                "category": "growth",
                "scope": "national_official_source",
                "published_at_utc": item.published_at_utc.isoformat(),
                "received_at_utc": item.observed_at_utc.isoformat(),
            }
        ]
        assert item.source_url.encode() not in body
        assert b"fixture-not-an-api-key" not in body
        assert payload["store"] is False
        assert payload["max_output_tokens"] == request.max_output_tokens
        assert payload["model"] == request.model
        assert "tools" not in payload
        fmt = payload["text"]["format"]
        assert fmt["strict"] is True
        row_schema = fmt["schema"]["properties"]["assessments"]["items"]
        assert row_schema["additionalProperties"] is False
        assert row_schema["properties"]["source_id"]["enum"] == ["news_1"]
        return _response({"assessments": [_row()]})

    result = run_market_news_analysis(
        request,
        api_key="fixture-not-an-api-key",
        now_provider=lambda: AS_OF,
        transport=transport,
    )
    assert len(seen) == 1
    assert result.market is FRANCE
    assert result.score == 25
    assert result.bias is DirectionalBias.BULLISH
    assert result.confidence == "low"
    assert result.impact == "medium"
    assert result.evaluated_at_utc == AS_OF
    assert result.evidence[0].item is request.items[0]
    assert result.evidence[0].reason_code == "growth"


@pytest.mark.parametrize(
    "row",
    (
        _row(identity="news_999"),
        _row(direction="buy"),
        _row(impact="high"),
        _row(reason="fabricated"),
        _row(excerpt="la production industrielle progresse de 15 %"),
        _row(excerpt=None),
        _row(direction="neutral", impact="low"),
        {**_row(), "unapproved_score": 100},
    ),
)
def test_response_rejects_unknown_ids_invented_claims_and_unattested_neutrality(row):
    with pytest.raises(OpenAIContextProviderError) as raised:
        _run(_prepare(_news()), row)
    assert raised.value.reason_code == "AI_MARKET_NEWS_INVALID_RESULT"


def test_repeated_or_missing_citations_are_rejected():
    other = _news(
        identity="fr-2",
        url="https://www.insee.fr/fr/statistiques/91002",
        title="Les prix de l'énergie augmentent en novembre",
    )
    request = _prepare(_news(), other)
    with pytest.raises(OpenAIContextProviderError):
        _run(request, _row(), _row())
    with pytest.raises(OpenAIContextProviderError):
        _run(request, _row())


def test_all_unknown_neutral_and_conflict_remain_distinct():
    neutral_item = _news(title="Le produit intérieur brut français est stable")
    neutral_request = _prepare(neutral_item)
    unknown = _run(
        neutral_request,
        _row(direction="unknown", impact="unknown", reason="insufficient", excerpt=None),
    )
    assert unknown.score is None and unknown.confidence == "unknown"
    neutral = _run(
        neutral_request,
        _row(
            direction="neutral", impact="low", excerpt="produit intérieur brut français est stable"
        ),
    )
    assert neutral.score == 0 and neutral.bias is DirectionalBias.NEUTRAL

    positive = _news()
    negative = _news(
        identity="fr-2",
        title="La consommation des ménages recule de 0,5 %",
        url="https://www.insee.fr/fr/statistiques/91002",
        age=timedelta(hours=2),
    )
    conflict = _run(
        _prepare(negative, positive),
        _row("news_2", direction="bearish", excerpt="consommation des ménages recule de 0,5 %"),
        _row(),
    )
    assert conflict.score is None and conflict.bias is DirectionalBias.UNKNOWN
    assert conflict.contradictory and conflict.confidence == "low"
    assert [row.contribution for row in conflict.evidence] == [25, -20]


def test_euro_area_aggregate_cannot_score_france_even_with_unambiguous_model_output():
    payload = _prepare(_eurostat(), horizon=SentimentHorizon.WEEK)
    result = _run(payload, _row(excerpt="Euro area GDP increases by 0.4%"))
    assert result.score is None
    assert result.evidence[0].reason_code == "regional_context"
    assert result.evidence[0].fact_excerpt == "Euro area GDP increases by 0.4%"


def test_specific_country_release_is_low_impact_and_one_channel_does_not_double_count():
    regional = _eurostat(title="GDP increased by 0.2% in France and by 0.4% in the euro area")
    direct = _news(
        title="Le PIB français progresse de 0,2 % au troisième trimestre",
        age=timedelta(days=1),
    )
    request = _prepare(regional, direct, horizon=SentimentHorizon.WEEK)
    result = _run(
        request,
        _row("news_2", excerpt="GDP increased by 0.2% in France"),
        _row(excerpt="PIB français progresse de 0,2 %"),
    )
    assert result.score == 26 and result.confidence == "low"
    assert result.evidence[1].reason_code == "duplicate"
    other_country_excerpt = _run(
        _prepare(regional, horizon=SentimentHorizon.WEEK),
        _row(excerpt="by 0.4% in the euro area"),
    )
    assert other_country_excerpt.score is None
    assert other_country_excerpt.evidence[0].reason_code == "regional_context"
    entitled = _run(
        _prepare(regional, horizon=SentimentHorizon.WEEK),
        _row(excerpt="GDP increased by 0.2% in France"),
    )
    assert entitled.score == 11 and entitled.impact == "low"


def test_expired_preview_is_not_sent_and_expired_result_cannot_be_used():
    request = _prepare(_news())

    def forbid(*_):
        pytest.fail("Expired preview must not create a request.")

    with pytest.raises(MarketNewsAnalysisExpired):
        run_market_news_analysis(
            request,
            api_key="fixture-not-an-api-key",
            now_provider=lambda: AS_OF + timedelta(minutes=5),
            transport=forbid,
        )
    moments = iter((AS_OF, request.expires_at_utc))
    with pytest.raises(MarketNewsAnalysisExpired):
        run_market_news_analysis(
            request,
            api_key="fixture-not-an-api-key",
            now_provider=lambda: next(moments),
            transport=lambda *_: _response({"assessments": [_row()]}),
        )


def test_generic_or_speculative_reports_cannot_produce_signed_points():
    generic = _news(
        category=ContextCategory.CENTRAL_BANK,
        title="Monetary policy statement",
        url="https://www.ecb.europa.eu/press/pr/date/2026/html/statement.en.html",
    )
    unknown = _run(
        _prepare(generic),
        _row(reason="rates", excerpt="Monetary policy statement"),
    )
    assert unknown.score is None and unknown.evidence[0].reason_code == "insufficient"

    speculative = _news(
        title="Selon les prévisions, la production manufacturière pourrait rebondir"
    )
    unknown = _run(
        _prepare(speculative),
        _row(excerpt="production manufacturière pourrait rebondir"),
    )
    assert unknown.score is None and unknown.evidence[0].reason_code == "insufficient"


def test_reported_french_manufacturing_release_retains_directional_classification():
    confirmed = _news(title="En octobre, la production manufacturière rebondit de 2,2 %")
    assessment = _run(
        _prepare(confirmed),
        _row(excerpt="production manufacturière rebondit de 2,2 %"),
    )
    assert assessment.score == 25


def test_confidence_can_rise_for_two_distinct_cited_market_channels():
    direct = _news()
    ecb = _news(
        identity="ecb",
        title="ECB lowers the deposit facility rate",
        source="ECB",
        url="https://www.ecb.europa.eu/press/pr/date/2026/html/statement.en.html",
        category=ContextCategory.CENTRAL_BANK,
    )
    result = _run(
        _prepare(ecb, direct),
        _row(),
        _row("news_2", reason="rates", excerpt="ECB lowers the deposit facility rate"),
    )
    assert result.confidence == "medium"
    assert result.score == 50
