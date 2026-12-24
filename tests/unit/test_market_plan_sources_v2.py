"""Exercise the actual five-market Qt dossier and serialized Responses payloads offline."""

import json
import os
from dataclasses import asdict, replace
from datetime import timedelta
from pathlib import Path

import pytest
from test_openai_market_plans import _neutral_advice
from test_qt_market_plans_controller import _NOW, _analysis
from test_qt_market_plans_controller import workspace as workspace

from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.openai_market_context import (
    OPENAI_RESPONSES_URL,
    OpenAIHttpResponse,
)
from trading_ig_assistant.adapters.openai_market_plans import analyze_market_plans
from trading_ig_assistant.domain.analysis_origin import AnalysisOrigin
from trading_ig_assistant.domain.context_sources import ContextCategory as Category
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.services.market_news_analysis import (
    NoMarketNewsEvidence,
    prepare_market_news_analysis,
)
from trading_ig_assistant.services.market_news_relevance import market_news_relevance_rank
from trading_ig_assistant.services.market_plan_sources import select_market_sources
from trading_ig_assistant.services.market_watch_service import _related_markets

_BEA = "https://www.bea.gov/news/schedule"
_EIA = "https://www.eia.gov/petroleum/"


def _item(title, url, *markets, category=Category.OTHER, age=2):
    return WatchItem(
        f"{url}:{title}", title, "Fixture", url, category, _NOW, markets=markets,
        published_at_utc=_NOW - timedelta(minutes=age),
    )


def _feed():
    tech = Market.US_TECH_100
    return (
        *(_item(f"Musk at Tesla event {i}", f"https://www.facebook.com/{i}", tech)
          for i in range(2)),
        *(_item(f"Tesla earnings report {i}", f"https://example.org/{i}", tech)
          for i in range(4)),
        *(_item(f"Musk speaks at gala {i}", f"https://example.org/events/{i}", tech)
          for i in range(8)),
        _item("Tesla deliveries fall", "https://x.com/fixture", tech),
        _item("Rumour of new tariffs", "https://example.org/rumour", tech),
        _item("Gold reserves rise", "https://example.org/old", Market.SPOT_GOLD, age=490),
        _item("Production industrielle en France", "https://www.insee.fr/fr/statistiques/12",
              Market.FRANCE_40),
        _item("German manufacturing PMI falls", "https://www.destatis.de/pmi",
              Market.GERMANY_40),
        _item("US crude inventories fall", "https://example.org/duplicate", Market.US_CRUDE),
        _item("US crude inventories fall", _EIA, Market.US_CRUDE, age=12),
        _item("Treasury real yields fall", "https://home.treasury.gov/yields", Market.SPOT_GOLD),
        _item("Personal income increases", _BEA, tech),
        _item("GDP advanced estimate", _BEA, tech),
        _item("FOMC cuts federal funds rate", "https://www.federalreserve.gov/releases",
              tech, Market.SPOT_GOLD, category=Category.CENTRAL_BANK),
    )


def _captured_requests(dossier):
    requests = []

    def fixture(_endpoint, _headers, body, _timeout, _limit):
        request = json.loads(body)
        requests.append(request)
        if "tools" in request:
            annotations = [{
                "type": "url_citation", "title": title, "url": url,
            } for title, url in (
                ("BEA income data", _BEA), ("BEA GDP data", _BEA),
                ("BEA GDP data", _BEA), ("Social post", "https://www.facebook.com/post"),
            )]
            output = [{"type": "web_search_call", "status": "completed"}, {
                "type": "message", "content": [{
                    "type": "output_text", "text": "Données publiées", "annotations": annotations,
                }],
            }]
        else:
            report = asdict(_analysis(dossier, model="fixture"))
            for row in report["plans"]:
                row["advice"] = _neutral_advice()
            output = [{"type": "message", "content": [{
                "type": "output_text", "text": json.dumps(report),
            }]}]
        return OpenAIHttpResponse(
            json.dumps({"status": "completed", "output": output}).encode(),
            OPENAI_RESPONSES_URL, "application/json",
        )

    result = analyze_market_plans(
        dossier, model="fixture", api_key=SecretValue("fixture"), transport=fixture,
    )
    assert len(result.plans) == 5
    web, structured = requests
    return web, json.loads(structured["input"])


def test_web_serialization_balances_markets_and_preserves_distinct_publications(workspace):
    new, now, *_ = workspace
    controller = new(_analysis)
    controller.set_watch(MarketWatchSnapshot(True, False, False, _feed(), ()))
    first, packet = _captured_requests(controller._dossier(now[0], "manual")[0])
    controller.references = controller.references[::-1]
    controller.set_watch(MarketWatchSnapshot(True, False, False, _feed()[::-1], ()))
    second, _ = _captured_requests(controller._dossier(now[0], "manual")[0])
    assert first == second
    assert first["max_tool_calls"] == 4
    assert first["tools"] == [{"type": "web_search", "search_context_size": "low"}]
    leads = json.loads(first["input"].split("uniquement : ", 1)[1])
    assert len(leads) == 8
    assert len(leads[0]["markets"]) == 2
    assert {row["markets"][0] for row in leads if len(row["markets"]) == 1} == set(Market)
    assert sum("Tesla" in row["title"] for row in leads) == 1
    assert sum(row["url"] == _BEA for row in leads) == 2
    assert sum(row["url"] == _EIA for row in leads) == 1
    assert not any(term in first["input"] for term in (
        "facebook.com", "x.com/", "rumour", "example.org/old", "duplicate", "gala",
    ))
    assert {row["title"] for row in packet["sources"] if row["url"] == _BEA} == {
        "Personal income increases", "GDP advanced estimate", "BEA income data", "BEA GDP data",
    }
    assert "facebook.com" not in repr(packet)
    if output := os.getenv("TRADINGIG_PROOF_DIR"):
        Path(output).mkdir(exist_ok=True, parents=True)
        proof = {
            "synthetic_inputs": len(_feed()), "identical_when_reversed": first == second,
            "web_request": first, "cited": packet["sources"],
        }
        (Path(output) / "sources.json").write_text(
            json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )


def test_no_web_candidates_without_timed_material_evidence():
    market = Market.US_TECH_100
    title = _item("Tesla earnings rise", "https://press.example/release", market)
    feed = (
        replace(title, verification="unconfirmed"),
        replace(title, verification="original_link"),
        replace(title, evidence_received_at_utc=_NOW + timedelta(seconds=1)),
        replace(title, published_at_utc=None),
        _item("Musk posts on social media", "https://example.org/post", market),
    )
    assert select_market_sources(market, feed, _NOW) == ()
    assert select_market_sources(market, (*feed, title), _NOW) == (title,)


def test_boj_administrative_headline_cannot_trigger_automatic_gold_analysis():
    market = Market.SPOT_GOLD
    title = _item(
        "Flow of Funds Accounts (3rd Quarter 2026, Preliminary Figures)",
        "https://www.boj.or.jp/en/rss/whatsnew.xml", category=Category.CENTRAL_BANK,
    )
    title = replace(title, markets=_related_markets(title, "boj-news-rss"))
    assert market in title.markets
    assert market_news_relevance_rank(market, title) == 0
    assert select_market_sources(market, (title,), _NOW) == ()
    options = dict(
        market=market, horizon=SentimentHorizon.INTRADAY, as_of_utc=_NOW,
        origin=AnalysisOrigin.AUTOMATIC,
    )
    with pytest.raises(NoMarketNewsEvidence):
        prepare_market_news_analysis(items=(title,), **options)
    decision = replace(title, item_id="action", title="Bank of Japan raises policy rates")
    assert prepare_market_news_analysis(items=(title, decision), **options).items == (decision,)
