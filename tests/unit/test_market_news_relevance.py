from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trading_ig_assistant.adapters.eurostat_gdp import EUROSTAT_FR_GDP_REFERENCE
from trading_ig_assistant.adapters.official_market_watch import (
    COUNCIL_NEWS_URL,
    EUROSTAT_EURO_INDICATORS_URL,
    INSEE_CONJONCTURE_URL,
    WHITE_HOUSE_ACTIONS_URL,
    official_market_watch_sources,
)
from trading_ig_assistant.adapters.official_rss_news import FetchedDocument
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_sentiment import SentimentHorizon
from trading_ig_assistant.domain.market_watch import (
    QuarterlyGdpRelease,
    WatchItem,
    WatchResult,
    WatchSource,
)
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_news_relevance import market_news_relevance_rank
from trading_ig_assistant.services.market_sentiment_service import score_market_sentiment
from trading_ig_assistant.services.market_watch_service import MarketWatchService

_SCREEN_TIME = datetime(2026, 12, 9, 10, 44, tzinfo=UTC)
_FRANCE = CanonicalUnderlyingId.FRANCE_40
_GERMANY = CanonicalUnderlyingId.GERMANY_40
_COUNCIL_PREFIX = "https://www.consilium.europa.eu/en/press/press-releases/2026/12/09/"
_INSEE_RELEASE = "https://www.insee.fr/fr/statistiques/9180144"
_EUROSTAT_RELEASE = "https://ec.europa.eu/eurostat/product?code=2-07122026-ap"


def _council_press_release(identity: str, headline: str) -> WatchItem:
    return WatchItem(
        identity,
        headline,
        "Council of the European Union",
        _COUNCIL_PREFIX + identity,
        ContextCategory.GEOPOLITICAL,
        _SCREEN_TIME - timedelta(minutes=20),
        updated_at_utc=_SCREEN_TIME - timedelta(minutes=30),
        tags=("europe",),
        markets=(_FRANCE, _GERMANY),
    )


def test_regional_filter_excludes_generic_eu_releases_from_market_evidence() -> None:
    generic = (
        _council_press_release("press-briefing", "Press briefing - General Affairs Council"),
        _council_press_release(
            "court-of-justice", "Court of Justice of the EU: Member States’ representatives"
        ),
        _council_press_release(
            "fisheries", "Council agrees targeted changes to simplify fisheries and aquaculture"
        ),
    )
    material = _council_press_release(
        "customs", "Council adopts new customs duties on selected imports"
    )
    for market in (_FRANCE, _GERMANY):
        assert all(market_news_relevance_rank(market, item) == 0 for item in generic)
        assert market_news_relevance_rank(market, material) > 0
        result = score_market_sentiment(market, (*generic, material), as_of_utc=_SCREEN_TIME)
        assert result.score is None
        (proof,) = result.evidence
        assert proof.item is material
        assert proof.contribution is None
        assert proof.reason_code == "unknown_publication_time"


def test_public_records_have_true_dates_and_only_enter_compatible_windows(tmp_path) -> None:
    documents = {
        INSEE_CONJONCTURE_URL: (
            "application/rss+xml",
            f"""<rss><channel><item>
            <title>En octobre 2026, la production manufacturière augmente fortement (+2,2 %)</title>
            <link>{_INSEE_RELEASE}</link><pubDate>Fri, 04 Dec 2026 07:45:00 GMT</pubDate>
            </item></channel></rss>""",
        ),
        EUROSTAT_EURO_INDICATORS_URL: (
            "application/atom+xml",
            f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
            <title>GDP up by 0.4% and employment stable in the euro area</title>
            <link href="{_EUROSTAT_RELEASE}"/><id>2-07122026-ap</id>
            <published>2026-12-07T10:00:00Z</published><updated>2026-12-07T13:00:00Z</updated>
            </entry></feed>""",
        ),
    }

    def fetch(url, _timeout, _max_bytes, _agent):
        content_type, body = documents[url]
        return FetchedDocument(body.encode("utf-8"), url, content_type)

    gdp = WatchItem(
        "eurostat-fr-gdp:2026-Q3",
        "France PIB réel T3 2026",
        "Eurostat — PIB France",
        EUROSTAT_FR_GDP_REFERENCE,
        ContextCategory.GROWTH,
        _SCREEN_TIME,
        updated_at_utc=datetime(2026, 12, 7, 22, tzinfo=UTC),
        markets=(_FRANCE,),
        gdp_release=QuarterlyGdpRelease(2026, 3, Decimal("-0.2")),
    )
    assert market_news_relevance_rank(_FRANCE, gdp) == 0

    sources = tuple(
        source
        for source in official_market_watch_sources(fetcher=fetch)
        if source.source_id in ("insee-conjoncture-rss", "eurostat-euro-indicators-atom")
    )
    snapshot_source = WatchSource(
        "eurostat-fr-gdp",
        "Eurostat — PIB France",
        "official",
        3600,
        lambda _now: WatchResult((gdp,)),
    )
    store = SQLiteStore(tmp_path / "relevance.sqlite")
    store.initialize()
    service = MarketWatchService(
        (*sources, snapshot_source), JournalEventRepository(store), now=lambda: _SCREEN_TIME
    )
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    projections = service.snapshot(running=False, busy=False, discovery_enabled=False).sentiments
    france = {item.horizon: item for item in projections if item.market is _FRANCE}

    for horizon in (SentimentHorizon.INTRADAY, SentimentHorizon.DAY):
        assert france[horizon].score is None
        assert france[horizon].evidence == ()
    week = france[SentimentHorizon.WEEK]
    proofs = {proof.item.source_url: proof for proof in week.evidence}
    assert set(proofs) == {_INSEE_RELEASE, _EUROSTAT_RELEASE}
    insee = proofs[_INSEE_RELEASE].item
    eurostat = proofs[_EUROSTAT_RELEASE].item
    assert market_news_relevance_rank(_FRANCE, insee) > market_news_relevance_rank(
        _FRANCE, eurostat
    )
    assert market_news_relevance_rank(_GERMANY, insee) == 0
    assert insee.published_at_utc == datetime(2026, 12, 4, 7, 45, tzinfo=UTC)
    assert eurostat.published_at_utc == datetime(2026, 12, 7, 10, tzinfo=UTC)
    assert eurostat.updated_at_utc == datetime(2026, 12, 7, 13, tzinfo=UTC)
    assert proofs[_EUROSTAT_RELEASE].contribution is None
    assert week.background is not None
    assert week.background.item.gdp_release == gdp.gdp_release
    assert week.background.contribution == -10


def test_official_policy_keeps_generic_news_visible_without_associating_it_to_indices(tmp_path):
    actions = "https://www.whitehouse.gov/presidential-actions/2026/12/"
    date = "<pubDate>Wed, 09 Dec 2026 10:02:00 GMT</pubDate>"
    updated = "<atom:updated>2026-12-09T10:07:00Z</atom:updated>"
    rss = '<rss xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
    end = "</channel></rss>"
    documents = {
        COUNCIL_NEWS_URL: (
            rss + f"<item><title>Council adopts customs duties</title>"
            f"<link>{_COUNCIL_PREFIX}trade/</link>{date}{updated}</item>" + end
        ),
        WHITE_HOUSE_ACTIONS_URL: (
            rss + f"<item><title>Semiconductor export controls</title>"
            f"<link>{actions}export-controls/</link>{date}</item>"
            f"<item><title>National family month</title>"
            f"<link>{actions}family-month/</link>{date}</item>" + end
        ),
    }

    def fetch(url, _timeout, _max_bytes, _agent):
        return FetchedDocument(documents[url].encode("utf-8"), url, "application/rss+xml")

    sources = tuple(
        source for source in official_market_watch_sources(fetcher=fetch)
        if source.source_id in {"council-eu-press-rss", "white-house-presidential-actions"}
    )
    store = SQLiteStore(tmp_path / "policy.sqlite")
    store.initialize()
    service = MarketWatchService(sources, JournalEventRepository(store), now=lambda: _SCREEN_TIME)
    service.collect(discovery_enabled=False, cancelled=lambda: False)

    snapshot = service.snapshot(running=True, busy=False, discovery_enabled=False)
    by_title = {item.title: item for item in snapshot.events}
    council = by_title["Council adopts customs duties"]
    assert council.published_at_utc == datetime(2026, 12, 9, 10, 2, tzinfo=UTC)
    assert council.updated_at_utc == datetime(2026, 12, 9, 10, 7, tzinfo=UTC)
    assert council.markets == (_FRANCE, _GERMANY)
    tech = by_title["Semiconductor export controls"]
    assert tech.markets == (CanonicalUnderlyingId.US_TECH_100,)
    assert market_news_relevance_rank(CanonicalUnderlyingId.US_TECH_100, tech) > 0
    assert by_title["National family month"].markets == ()
