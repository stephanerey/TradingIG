from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from trading_ig_assistant.adapters.official_market_watch import (
    BEA_CALENDAR_URL,
    BEA_NEWS_URL,
    BLS_CALENDAR_URL,
    BOE_NEWS_URL,
    BOJ_NEWS_URL,
    CENSUS_INDICATORS_URL,
    COUNCIL_NEWS_URL,
    EUROSTAT_CALENDAR_REFERENCE,
    EUROSTAT_CALENDAR_URL,
    EUROSTAT_EURO_INDICATORS_URL,
    INSEE_CONJONCTURE_URL,
    NBS_RELEASES_URL,
    SPF_SURVEYS_URL,
    WHITE_HOUSE_ACTIONS_URL,
    _SameSourceRedirect,
    official_market_watch_sources,
)
from trading_ig_assistant.adapters.official_rss_news import (
    FED_MONETARY_RSS_URL,
    FetchedDocument,
    RssFetcher,
)
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_watch import EUROSTAT_STANDARD_TIME_TAG, WatchSource
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_watch_service import MarketWatchService

NOW = datetime(2026, 12, 8, 17, tzinfo=UTC)
DECEMBER_FED = "https://www.federalreserve.gov/newsevents/2026-december.htm"
JANUARY_FED = "https://www.federalreserve.gov/newsevents/2027-january.htm"


def _source(source_id: str, fetch: RssFetcher) -> WatchSource:
    return next(
        source
        for source in official_market_watch_sources(fetcher=fetch)
        if source.source_id == source_id
    )


def _document(expected_url: str, mime: str, body: str, *, byte_limit: int = 500_000) -> RssFetcher:
    def fetch(url: str, timeout: float, max_bytes: int, agent: str) -> FetchedDocument:
        assert url == expected_url
        assert timeout == 5
        assert max_bytes == byte_limit
        assert agent.startswith("TradingIG-context/")
        return FetchedDocument(body.encode(), url, mime)

    return fetch


def _rss(item: str) -> str:
    return f'<rss xmlns:atom="http://www.w3.org/2005/Atom"><channel>{item}</channel></rss>'


def _event(
    uid: str, title: str, time: str, *, attributes: str = "", status: str = "CONFIRMED"
) -> str:
    return (
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART{attributes}:{time}\r\n"
        f"SUMMARY:{title}\r\nSTATUS:{status}\r\nEND:VEVENT\r\n"
    )


def _ics(*events: str) -> str:
    return f"BEGIN:VCALENDAR\r\n{''.join(events)}END:VCALENDAR\r\n"


def _fed_row(time: str, title: str, day: str) -> str:
    return (
        f'<div class="row"><div class="col-xs-2"><p>{time}</p></div>'
        f'<div class="col-xs-7"><p><a>{title}</a></p><p>More details</p></div>'
        f'<div class="col-xs-3"><p>{day}</p><p>December</p></div></div>'
    )


def test_official_market_watch_registers_public_independent_source_intervals() -> None:
    sources = official_market_watch_sources()
    priority = {
        "insee-conjoncture-rss", "eurostat-euro-indicators-atom", "federal-reserve-monetary-rss",
        "ecb-press-rss", "eia-today-in-energy", "bea-national-releases-rss",
        "census-economic-indicators-rss",
    }

    assert len({source.source_id for source in sources}) == len(sources) == 19
    assert sum(source.kind == "official" for source in sources) == 14
    assert sum(source.kind == "calendar" for source in sources) == 5
    assert all(not source.uses_credits for source in sources)
    assert {source.source_id for source in sources if source.interval_seconds == 180} == priority
    official = {row.source_id: row.interval_seconds for row in sources if row.kind == "official"}
    assert official["eurostat-fr-gdp"] == 3600
    assert set(official.values()) == {180, 300, 3600}
    assert all(source.interval_seconds == 3600 for source in sources if source.kind == "calendar")


def test_nbs_china_uses_the_listed_date_without_assigning_an_hour() -> None:
    body = """
        <li><a href="./202612/t20261207_20000.html">1.Consumer Price Index in November</a>
        <span>2026-12-07</span></li>
        <li><a href="./202612/t20261208_20001.html">2.Industrial Production</a>
        <span>2026-12-06</span></li>
        <li><a href="https://example.net/english/PressRelease/202612/t20261208_20002.html">
        Retail Sales</a><span>2026-12-08</span></li>
    """
    source = _source("nbs-china-releases", _document(NBS_RELEASES_URL, "text/html", body))

    (item,) = source.poll(NOW).items
    assert item.title == "Consumer Price Index in November"
    assert item.published_date == datetime(2026, 12, 7).date()
    assert item.published_at_utc is None
    assert item.verification == "official"
    assert item.markets == (CanonicalUnderlyingId.FRANCE_40, CanonicalUnderlyingId.GERMANY_40)


@pytest.mark.parametrize("capture_before_release", (True, False))
def test_spf_comparison_requires_local_receipt_before_quarter_advance_estimate(
    tmp_path, capture_before_release,
) -> None:
    early = datetime(2026, 12, 8, 15, tzinfo=UTC)
    released = datetime(2027, 1, 29, 13, 30, tzinfo=UTC)
    survey_url = SPF_SURVEYS_URL.replace("survey-of-professional-forecasters", "spf-q4-2026")
    gdp_url = "https://www.bea.gov/news/2027/gdp-advance-estimate-4th-quarter-2026/"
    gdp_second_url = "https://www.bea.gov/news/2027/gdp-second-estimate-4th-quarter-2026"
    survey = """
    <h1>Fourth Quarter 2026 Survey of Professional Forecasters</h1>
    <p>16 <span>Nov ’26</span></p>
    <table><tr><th></th><th colspan="2">Real GDP (%)</th></tr>
    <tr><th></th><th>Previous</th><th>New</th></tr>
    <tr><td>2026:Q4</td><td>1.3</td><td>2.3</td><td>4.0</td><td>4.0</td><td>12</td><td>10</td></tr>
    <tr><td>2027:Q1</td><td>2.3</td><td>2.1</td><td>4.0</td><td>4.0</td><td>12</td><td>10</td></tr>
    </table>
    """
    clock = [early if capture_before_release else released + timedelta(minutes=5)]

    def fetch(url, _timeout, _max_bytes, _agent):
        if url == SPF_SURVEYS_URL:
            mime, body = "text/html", f'<a href="{survey_url}">Latest survey</a>'
        elif url == survey_url:
            mime, body = "text/html", survey
        else:
            assert url == BEA_NEWS_URL
            mime = "application/rss+xml"
            item = "" if clock[0] < released else (
                "<item><title>GDP (Advance Estimate), 4th Quarter 2026</title>"
                f"<link>{gdp_url}</link>"
                "<pubDate>Fri, 29 Jan 2027 13:30:00 GMT</pubDate>"
                "<description>Real gross domestic product (GDP) increased at an annual rate of "
                "2.8 percent in the fourth quarter of 2026.</description></item>"
                f"<item><title>GDP (Second Estimate), 4th Quarter 2026</title>"
                f"<link>{gdp_second_url}</link><pubDate>Fri, 29 Jan 2027 13:30:00 GMT</pubDate>"
                "<description>Real gross domestic product (GDP) increased at an annual rate of "
                "2.9 percent in the fourth quarter of 2026.</description></item>"
            )
            body = _rss(item)
        return FetchedDocument(body.encode("utf-8"), url, mime)

    store = SQLiteStore(tmp_path / "survey.sqlite")
    store.initialize()
    sources = (
        _source("philadelphia-fed-spf", fetch), _source("bea-national-releases-rss", fetch),
    )
    journal = JournalEventRepository(store)
    service = MarketWatchService(sources, journal, now=lambda: clock[0])
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    if capture_before_release:
        assert service.snapshot(running=True, busy=False, discovery_enabled=False).events == ()
        service = MarketWatchService(sources, journal, now=lambda: clock[0])
    clock[0] = released + timedelta(minutes=10)
    service.collect(discovery_enabled=False, cancelled=lambda: False)

    snapshot = service.snapshot(running=True, busy=False, discovery_enabled=False)
    by_url = {item.source_url: item for item in snapshot.events}
    advance = by_url[gdp_url]
    assert by_url[gdp_second_url].consensus is None
    assert advance.published_value.advance_estimate
    assert (advance.consensus is not None) is capture_before_release
    if capture_before_release:
        assert advance.consensus.received_at_utc == early
        assert advance.consensus.source_url == survey_url
        assert str(advance.published_value.change_pct - advance.consensus.value.change_pct) == "0.5"
    replay = service.prepare_replay_history(starts_at_utc=released, ends_at_utc=clock[0])
    assert replay.score(CanonicalUnderlyingId.US_TECH_100, released).evidence == ()
    assessment = replay.score(CanonicalUnderlyingId.US_TECH_100, clock[0])
    proof = next(row for row in assessment.evidence if row.item.source_url == gdp_url)
    assert (proof.item.consensus is not None) is capture_before_release
    assert assessment.score is None


def test_us_economic_releases_preserve_official_figures_and_receipt_time_during_failure(
    tmp_path,
) -> None:
    gdp = "GDP, (Second Estimate) and Corporate Profits, 3rd Quarter 2026"
    pce = "Personal Income and Outlays, October 2026"
    pending = "Personal Income and Outlays, November 2026"
    census_advanced = "Advance Monthly Manufacturers' Shipments, Inventories, and Orders"
    census_final = "Manufacturers' Shipments, Inventories, and Orders"
    published_tag = "<pubDate>Tue, 08 Dec 2026 08:30:00 EST</pubDate>"
    future = "<pubDate>Wed, 09 Dec 2026 08:30:00 EST</pubDate>"
    figure_text = (
        "<description><![CDATA[<p>Real gross domestic product (GDP) decreased at an annual "
        "rate of 4.3 percent in the third quarter of 2026.</p><p>Previous quarter 2.2%."
        "</p>]]></description>"
    )
    bea_report = "https://www.bea.gov/news/2026/"
    census_report = "https://www.census.gov/manufacturing/m3/"
    documents = {
        BEA_NEWS_URL: _rss(
            f"<item><title>{gdp}</title><link>{bea_report}gdp-q3</link>"
            f"{published_tag}{figure_text}</item>"
            f"<item><title>{pce}</title><link>{bea_report}pce-oct</link>{published_tag}</item>"
            f"<item><title>{pending}</title><link>{bea_report}pce-nov</link>{future}</item>"
            "<item><title>GDP by State, 3rd Quarter 2026</title>"
            f"<link>{bea_report}state-gdp</link>{published_tag}</item>"
            f"<item><title>{gdp}</title><link>https://unrelated.example/news/2026/gdp</link>"
            f"{published_tag}{figure_text}</item>"
        ),
        CENSUS_INDICATORS_URL: _rss(
            f"<item><title>{census_advanced}</title><link>{census_report}</link>"
            f"<guid>durable_goods</guid>{published_tag}</item>"
            f"<item><title>{census_final}</title><link>{census_report}</link>"
            f"<guid>mfg_orders</guid>{published_tag}</item>"
            "<item><title>U.S. International Trade in Goods and Services</title>"
            f"<link>https://www.census.gov/foreign-trade/</link>{published_tag}</item>"
        ),
    }
    clock = [NOW]
    availability = [True]

    def fetch(url, timeout, max_bytes, agent):
        assert timeout == 5 and max_bytes == 500_000
        assert agent.startswith("TradingIG-context/")
        if not availability[0]:
            raise OSError("temporarily unavailable")
        return FetchedDocument(documents[url].encode(), url, "text/xml")

    sources = tuple(_source(identity, fetch) for identity in (
        "bea-national-releases-rss", "census-economic-indicators-rss"
    ))
    store = SQLiteStore(tmp_path / "us-release-watch.sqlite")
    store.initialize()
    repo = JournalEventRepository(store)
    service = MarketWatchService(sources, repo, now=lambda: clock[0])
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    snapshot = service.snapshot(running=True, busy=False, discovery_enabled=False)
    assert [source.status for source in snapshot.sources] == ["partial", "available"]
    assert [source.next_due_at_utc for source in snapshot.sources] == [
        NOW + timedelta(minutes=3), NOW + timedelta(minutes=3),
    ]
    events = {item.title: item for item in snapshot.events}
    assert set(events) == {gdp, pce, census_advanced, census_final}
    assert events[gdp].published_at_utc == datetime(2026, 12, 8, 13, 30, tzinfo=UTC)
    assert events[gdp].observed_at_utc == NOW
    assert events[gdp].published_value is not None
    assert str(events[gdp].published_value.change_pct) == "-4.3"
    gold = CanonicalUnderlyingId.SPOT_GOLD
    us_tech = CanonicalUnderlyingId.US_TECH_100
    assert events[pce].markets == (us_tech, gold)
    assert events[census_advanced].markets == (us_tech,)

    availability[0] = False
    clock[0] += timedelta(minutes=3)
    reopened = MarketWatchService(sources, repo, now=lambda: clock[0])
    reopened.collect(discovery_enabled=False, cancelled=lambda: False)
    after = reopened.snapshot(running=True, busy=False, discovery_enabled=False)
    assert [source.status for source in after.sources] == ["unavailable", "unavailable"]
    (restored,) = [item for item in after.events if item.title == gdp]
    assert restored == events[gdp]
    decision_before_receipt = NOW - timedelta(seconds=1)
    before = reopened.prepare_replay_history(starts_at_utc=decision_before_receipt, ends_at_utc=NOW)
    assert before.score(us_tech, decision_before_receipt).evidence == ()
    result = before.score(us_tech, NOW)
    assert result.score is None
    assert {proof.item.title for proof in result.evidence} == set(events)
    assert {proof.reason_code for proof in result.evidence} == {
        "national_release_without_consensus",
    }


def test_bea_keeps_release_context_when_description_reports_a_different_quarter() -> None:
    url = "https://www.bea.gov/news/2026/gdp-q3"
    body = _rss(
        "<item><title>Gross Domestic Product, Third Quarter 2026</title>"
        f"<link>{url}</link><pubDate>Tue, 08 Dec 2026 13:30:00 GMT</pubDate>"
        "<description>Real gross domestic product (GDP) increased at an annual rate of "
        "2.2 percent in the second quarter of 2026.</description></item>"
    )
    source = _source("bea-national-releases-rss", _document(BEA_NEWS_URL, "text/xml", body))
    (item,) = source.poll(NOW).items
    assert item.published_value is None
    assert item.source_url == url


def test_insee_keeps_dated_french_industrial_news_and_excludes_generic_items() -> None:
    relevant = "En octobre 2026, la production manufacturière augmente fortement (+2,2 %)"
    irrelevant = "Statistiques locales sur les résidences secondaires"
    date_tag = "<pubDate>Fri, 04 Dec 2026 07:45:00 GMT</pubDate>"
    body = _rss(
        f"<item><title>{relevant}</title>"
        f"<link>https://www.insee.fr/fr/statistiques/9180144</link>{date_tag}</item>"
        f"<item><title>{irrelevant}</title>"
        f"<link>https://www.insee.fr/fr/statistiques/9180145</link>{date_tag}</item>"
    )
    source = _source(
        "insee-conjoncture-rss",
        _document(INSEE_CONJONCTURE_URL, "application/rss+xml;charset=UTF-8", body),
    )

    (item,) = source.poll(NOW).items

    assert item.title == relevant
    assert item.published_at_utc == datetime(2026, 12, 4, 7, 45, tzinfo=UTC)
    assert item.updated_at_utc is None
    assert item.category is ContextCategory.GROWTH
    assert "insee-conjoncture" in item.tags
    assert item.markets == (CanonicalUnderlyingId.FRANCE_40,)


def _indicator_atom(*, times: str, host: str = "ec.europa.eu") -> str:
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        "<title>GDP up by 0.4% and employment stable in the euro area</title>"
        '<link rel="self" href="https://ec.europa.eu/eurostat/feeds"/>'
        f'<link rel="alternate" href="https://{host}/eurostat/product?code=2-07122026-ap"/>'
        "<id>2-07122026-ap</id>"
        f"{times}<summary>Third-party text is not retained.</summary></entry></feed>"
    )


def test_eurostat_atom_distinguishes_publication_from_revision() -> None:
    body = _indicator_atom(
        times="<published>2026-12-07T10:00:00Z</published>"
        "<updated>2026-12-07T15:00:00+01:00</updated>"
    )
    source = _source(
        "eurostat-euro-indicators-atom",
        _document(EUROSTAT_EURO_INDICATORS_URL, "application/atom+xml;charset=UTF-8", body),
    )

    (item,) = source.poll(NOW).items

    assert item.published_at_utc == datetime(2026, 12, 7, 10, tzinfo=UTC)
    assert item.updated_at_utc == datetime(2026, 12, 7, 14, tzinfo=UTC)
    assert item.source_url == "https://ec.europa.eu/eurostat/product?code=2-07122026-ap"
    assert item.markets == (CanonicalUnderlyingId.FRANCE_40, CanonicalUnderlyingId.GERMANY_40)
    assert item.category is ContextCategory.GROWTH
    assert item.tags == ("europe", "eurostat-indicator")


def test_eurostat_updated_only_never_invents_publication() -> None:
    source = _source(
        "eurostat-euro-indicators-atom",
        _document(
            EUROSTAT_EURO_INDICATORS_URL,
            "application/atom+xml",
            _indicator_atom(times="<updated>2026-12-07T14:00:00Z</updated>"),
        ),
    )
    (item,) = source.poll(NOW).items

    assert item.published_at_utc is None
    assert item.updated_at_utc == datetime(2026, 12, 7, 14, tzinfo=UTC)


@pytest.mark.parametrize(
    ("times", "host"),
    [
        ("<published>2026-12-09T10:00:00Z</published>", "ec.europa.eu"),
        ("<published>2026-12-07T10:00:00</published>", "ec.europa.eu"),
        ("<published>2026-12-07T10:00:00Z</published>", "example.net"),
    ],
)
def test_eurostat_atom_rejects_untrusted_time_or_link(times: str, host: str) -> None:
    source = _source(
        "eurostat-euro-indicators-atom",
        _document(
            EUROSTAT_EURO_INDICATORS_URL,
            "application/atom+xml",
            _indicator_atom(times=times, host=host),
        ),
    )
    with pytest.raises(ValueError):
        source.poll(NOW)


def test_eurostat_keeps_valid_publication_if_another_entry_is_malformed() -> None:
    good = _indicator_atom(times="<published>2026-12-07T10:00:00Z</published>")
    bad = _indicator_atom(times="<updated>invalid</updated>")
    body = good.removesuffix("</feed>") + "<entry>" + bad.split("<entry>")[1]
    source = _source(
        "eurostat-euro-indicators-atom",
        _document(EUROSTAT_EURO_INDICATORS_URL, "application/atom+xml", body),
    )

    result = source.poll(NOW)
    assert result.status == "partial" and result.detail == "invalid_feed_entries"
    assert len(result.items) == 1 and result.items[0].published_at_utc is not None


def test_fed_statement_retries_partial_then_attests_only_the_primary_decision(tmp_path) -> None:
    official = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261208a.htm"
    body = _rss(
        "<item><title>Federal Reserve issues FOMC statement</title>"
        f"<link>{official}</link><pubDate>Tue, 08 Dec 2026 16:00:00 GMT</pubDate></item>"
        "<item><title>Untrusted feed entry</title><link>https://invalid.example/fed</link>"
        "<pubDate>Tue, 08 Dec 2026 16:00:00 GMT</pubDate></item>"
    )
    article_requests: list[str] = []

    def fetch(url: str, _timeout: float, max_bytes: int, _agent: str) -> FetchedDocument:
        if url == FED_MONETARY_RSS_URL:
            return FetchedDocument(body.encode(), url, "application/rss+xml")
        assert url == official and max_bytes == 500_000
        article_requests.append(url)
        if len(article_requests) == 1:
            raise OSError("temporary offline-fixture failure")
        article = (
            b"<p>Some participants discussed a possible cut.</p>"
            b"<p>In support of its goals, the Committee decided to "
            b"<strong>raise</strong> the target range for the federal funds rate.</p>"
        )
        return FetchedDocument(article, url, "text/html")

    source = _source("federal-reserve-monetary-rss", fetch)
    first = source.poll(NOW)
    assert first.status == "partial" and first.detail == "fed_statement_unreachable"
    (initial,) = first.items
    assert "fed-rate-action:raise" not in initial.tags
    source.poll(NOW + timedelta(minutes=3))
    assert len(article_requests) == 1
    verified = source.poll(NOW + timedelta(minutes=15))
    assert verified.status == "partial" and verified.detail == "invalid_feed_entries"
    (latest,) = verified.items
    assert latest.item_id == initial.item_id and "fed-rate-action:raise" in latest.tags
    assert latest.published_at_utc == NOW - timedelta(hours=1)
    assert "Some participants" not in repr(latest)
    assert source.poll(NOW + timedelta(minutes=18)).items[0].tags == latest.tags
    assert len(article_requests) == 2

    store = SQLiteStore(tmp_path / "fed-receipts.sqlite")
    store.initialize()
    clock = [NOW]
    article_requests.clear()
    service = MarketWatchService(
        (_source("federal-reserve-monetary-rss", fetch),),
        JournalEventRepository(store),
        now=lambda: clock[0],
    )
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    clock[0] += timedelta(minutes=15)
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    watch = service.snapshot(running=True, busy=False, discovery_enabled=False)
    (event,) = watch.events
    assert event.observed_at_utc == NOW
    assert event.evidence_received_at_utc == clock[0]
    history = service.prepare_replay_history(starts_at_utc=NOW, ends_at_utc=clock[0])
    assert history.score(CanonicalUnderlyingId.SPOT_GOLD, NOW).score is None
    assert history.score(CanonicalUnderlyingId.SPOT_GOLD, clock[0]).score == -28

    article_requests.clear()
    clock[0] += timedelta(minutes=4)
    restarted = MarketWatchService(
        (_source("federal-reserve-monetary-rss", fetch),),
        JournalEventRepository(store),
        now=lambda: clock[0],
    )
    restarted.collect(discovery_enabled=False, cancelled=lambda: False)
    during_outage = restarted.snapshot(running=True, busy=False, discovery_enabled=False)
    assert during_outage.sources[0].detail == "fed_statement_unreachable"
    assert during_outage.events == watch.events


def test_bank_of_england_rss_keeps_exact_time_and_official_link() -> None:
    link = "https://www.bankofengland.co.uk/news/2026/december/a-statement"
    body = _rss(
        f"<item><title>Bank of England statement</title><link>{link}</link>"
        "<pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate></item>"
    )
    source = _source("boe-news-rss", _document(BOE_NEWS_URL, "text/xml", body))

    item = source.poll(NOW).items[0]

    assert item.source_url == link
    assert item.published_at_utc == datetime(2026, 12, 8, 10, tzinfo=UTC)
    assert item.category is ContextCategory.CENTRAL_BANK
    assert {"europe", "uk"}.issubset(item.tags)


def test_white_house_actions_rss_keeps_title_publication_and_us_source() -> None:
    link = "https://www.whitehouse.gov/presidential-actions/2026/12/a-proclamation/"
    body = _rss(
        f"<item><title>A proclamation</title><link>{link}</link>"
        "<pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate>"
        "<description>Full document body</description></item>"
    )
    source = _source(
        "white-house-presidential-actions",
        _document(WHITE_HOUSE_ACTIONS_URL, "application/rss+xml", body, byte_limit=2_000_000),
    )

    item = source.poll(NOW).items[0]

    assert source.interval_seconds == 300
    assert item.title == "A proclamation"
    assert item.source_url == link
    assert item.published_at_utc == datetime(2026, 12, 8, 10, tzinfo=UTC)
    assert item.verification == "official"
    assert "us" in item.tags


def test_council_revision_keeps_identity_and_only_records_update() -> None:
    def get_item(update: str):
        body = _rss(
            "<item><title>Council statement</title><guid>statement</guid>"
            "<link>https://www.consilium.europa.eu/en/press/statement/</link>"
            f"<atom:updated>{update}</atom:updated></item>"
        )
        source = _source(
            "council-eu-press-rss", _document(COUNCIL_NEWS_URL, "application/rss+xml", body)
        )
        return source.poll(NOW).items[0]

    first = get_item("2026-12-08T12:15:00+01:00")
    revised = get_item("2026-12-08T16:30:00+01:00")

    assert first.item_id == revised.item_id
    assert first.published_at_utc is revised.published_at_utc is None
    assert first.updated_at_utc == datetime(2026, 12, 8, 11, 15, tzinfo=UTC)
    assert revised.updated_at_utc == datetime(2026, 12, 8, 15, 30, tzinfo=UTC)
    assert revised.category is ContextCategory.GEOPOLITICAL
    assert revised.verification == "official"


@pytest.mark.parametrize(
    ("link", "expected"),
    (
        ("http://www.boj.or.jp/en/release/", "https://www.boj.or.jp/en/release/"),
        ("http://untrusted.example/en/release/", None),
        ("https://www.boj.or.jp@untrusted.example/en/release/", None),
    ),
)
def test_bank_of_japan_only_upgrades_its_own_http_item_links(
    link: str,
    expected: str | None,
) -> None:
    body = _rss(
        f"<item><title>Bank of Japan schedule</title><link>{link}</link>"
        "<pubDate>Tue, 08 Dec 2026 16:00:00 +0900</pubDate></item>"
    )
    source = _source("boj-news-rss", _document(BOJ_NEWS_URL, "text/xml", body))

    if expected is None:
        with pytest.raises(ValueError, match="HTTPS host"):
            source.poll(NOW)
        return

    item = source.poll(NOW).items[0]
    assert item.source_url == expected
    assert item.published_at_utc == datetime(2026, 12, 8, 7, tzinfo=UTC)
    assert item.updated_at_utc is None
    assert item.category is ContextCategory.CENTRAL_BANK


def test_bea_calendar_reads_utc_eastern_and_folded_title_and_excludes_other_dates() -> None:
    title = "Gross Domestic Product\\, Preliminary"
    schedule = _ics(
        _event("gdp", title, "20261214T083000", attributes=";TZID=America/New_York"),
        _event("trade", "Trade in Goods\r\n  and Services", "20261209T133000Z"),
        _event("day-only", "Publication date", "20261209", attributes=";VALUE=DATE"),
        _event("outside", "Publication next year", "20270201T133000Z"),
        _event("cancelled", "Cancelled release", "20261210T133000Z", status="CANCELLED"),
    )
    source = _source("bea-release-calendar", _document(BEA_CALENDAR_URL, "text/calendar", schedule))

    result = source.poll(NOW)

    assert result.status == "available"
    assert result.credits == 0
    trade, gross_domestic_product = result.items
    assert trade.title == "Trade in Goods and Services"
    assert trade.scheduled_at_utc == datetime(2026, 12, 9, 13, 30, tzinfo=UTC)
    assert gross_domestic_product.title == "Gross Domestic Product, Preliminary"
    assert gross_domestic_product.scheduled_at_utc == datetime(2026, 12, 14, 13, 30, tzinfo=UTC)
    assert all(item.category is ContextCategory.GROWTH for item in result.items)
    assert all(item.published_at_utc is None for item in result.items)


def test_bls_calendar_retains_identity_across_eastern_time_revisions() -> None:
    def get_item(time: str):
        schedule = _ics(_event("cpi", "Consumer Price Index", time))
        source = _source(
            "bls-release-calendar", _document(BLS_CALENDAR_URL, "text/calendar", schedule)
        )
        return source.poll(datetime(2026, 6, 1, tzinfo=UTC)).items[0]

    first = get_item("20260610T083000")
    revised = get_item("20260611T083000")

    assert first.item_id == revised.item_id
    assert first.scheduled_at_utc == datetime(2026, 6, 10, 12, 30, tzinfo=UTC)
    assert revised.scheduled_at_utc == datetime(2026, 6, 11, 12, 30, tzinfo=UTC)
    assert first.category is ContextCategory.INFLATION


def test_eurostat_preserves_date_precision_in_luxembourg_calendar_window() -> None:
    schedule = _ics(
        _event("yesterday", "Consumer Price Index", "20261208", attributes=";VALUE=DATE"),
        _event("too-old", "Labour Force", "20261207", attributes=";VALUE=DATE"),
        _event("last-day", "Gross Domestic Product", "20270108", attributes=";VALUE=DATE"),
        _event("outside", "Other release", "20270109", attributes=";VALUE=DATE"),
    ).replace("BEGIN:VEVENT", "BEGIN:VEVENT\r\nDTSTAMP:20261208T230000Z")
    source = _source(
        "eurostat-release-calendar",
        _document(EUROSTAT_CALENDAR_URL, "text/plain", schedule),
    )
    now = datetime(2026, 12, 8, 23, 30, tzinfo=UTC)

    previous_day, last_day = source.poll(now).items
    refreshed_source = _source(
        "eurostat-release-calendar",
        _document(
            EUROSTAT_CALENDAR_URL, "text/plain", schedule.replace("UID:yesterday", "UID:new")
        ),
    )

    assert refreshed_source.poll(now).items[0].item_id == previous_day.item_id
    assert previous_day.scheduled_date.isoformat() == "2026-12-08"
    assert last_day.scheduled_date.isoformat() == "2027-01-08"
    assert previous_day.category is ContextCategory.INFLATION
    assert all(
        item.source_url == EUROSTAT_CALENDAR_REFERENCE
        and item.observed_at_utc == now
        and item.scheduled_at_utc is None
        and item.updated_at_utc is None
        and item.published_at_utc is None
        for item in (previous_day, last_day)
    )


def test_eurostat_uses_documented_release_hours_in_both_luxembourg_seasons() -> None:
    for day, utc_hour in ((date(2026, 12, 15), 10), (date(2026, 7, 15), 9)):
        date_text = day.strftime("%Y%m%d")
        schedule = _ics(
            _event("example", "Industrial production", date_text, attributes=";VALUE=DATE"),
            _event("unsupported", "Job vacancy", date_text, attributes=";VALUE=DATE"),
            _event("labour", "Labour cost index", date_text, attributes=";VALUE=DATE"),
            _event("trade", "International trade in goods", date_text, attributes=";VALUE=DATE"),
            _event("hicp", "Inflation (HICP)", date_text, attributes=";VALUE=DATE"),
            _event(
                "flash", "Flash estimate inflation euro area", date_text, attributes=";VALUE=DATE",
            ),
        )
        source_id = "eurostat-release-calendar"
        source = _source(source_id, _document(EUROSTAT_CALENDAR_URL, "text/plain", schedule))
        now = datetime(day.year, day.month, day.day, 7, 27, tzinfo=UTC)
        items = {item.title: item for item in source.poll(now).items}
        production = items["Industrial production"]
        assert production.item_id == sha256(
            f"{source_id}\0{date_text}\0\0industrial production".encode(),
        ).hexdigest()
        for title in (
            "Industrial production", "International trade in goods", "Inflation (HICP)",
            "Flash estimate inflation euro area",
        ):
            item = items[title]
            assert item.scheduled_at_utc == now.replace(hour=utc_hour, minute=0)
            assert item.scheduled_date is None
            assert item.published_at_utc is None
            assert EUROSTAT_STANDARD_TIME_TAG in item.tags
        for title in ("Job vacancy", "Labour cost index"):
            assert items[title].scheduled_at_utc is None
            assert items[title].scheduled_date == day


@pytest.mark.parametrize("title", ["Industrial production", "Inflation (HICP)"])
def test_eurostat_time_upgrade_preserves_calendar_history_at_receipt_boundary(
    tmp_path, title: str,
) -> None:
    schedule = _ics(
        _event("production", title, "20261215", attributes=";VALUE=DATE"),
    )
    source = _source(
        "eurostat-release-calendar", _document(EUROSTAT_CALENDAR_URL, "text/plain", schedule),
    )
    first = datetime(2026, 12, 15, 6, 27, tzinfo=UTC)
    clock = [first]

    def poll(now):
        report = source.poll(now)
        if now != first:
            return report
        (event,) = report.items
        legacy = replace(
            event,
            scheduled_at_utc=None,
            scheduled_date=date(2026, 12, 15),
            tags=tuple(tag for tag in event.tags if tag != EUROSTAT_STANDARD_TIME_TAG),
        )
        return replace(report, items=(legacy,))

    store = SQLiteStore(tmp_path / "eurostat-calendar-upgrade.sqlite")
    store.initialize()
    service = MarketWatchService(
        (replace(source, poll=poll),), JournalEventRepository(store), now=lambda: clock[0],
    )
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    clock[0] += timedelta(hours=1)
    service.collect(discovery_enabled=False, cancelled=lambda: False)
    (event,) = service.snapshot(running=True, busy=False, discovery_enabled=False).events
    assert event.scheduled_at_utc == clock[0].replace(hour=10, minute=0)

    history = service.prepare_replay_history(starts_at_utc=first, ends_at_utc=clock[0])
    before = history.score(CanonicalUnderlyingId.FRANCE_40, clock[0] - timedelta(seconds=1))
    after = history.score(CanonicalUnderlyingId.FRANCE_40, clock[0])
    assert (before.event_risk, before.timing) == (EventRisk.UNKNOWN, "date_only")
    assert (after.event_risk, after.timing) == (EventRisk.MEDIUM, "upcoming")
    assert before.next_event is not None and after.next_event is not None
    assert before.next_event.item_id == after.next_event.item_id


def test_fomc_preserves_exact_source_slots_when_a_future_month_is_unpublished() -> None:
    calls = []
    december = (
        '<h4 class="cal-nojs__rowTitle">FOMC Meetings</h4>'
        + _fed_row("2:00 p.m.", "FOMC Meeting", "9")
        + _fed_row("2:30 p.m.", "FOMC Press Conference", "9")
        + _fed_row("2:00 p.m.", "FOMC Minutes", "30")
        + '<h4 class="cal-nojs__rowTitle">Other events</h4>'
        + _fed_row("1:00 p.m.", "FOMC Meeting", "10")
    )

    def fetch(url: str, *_args) -> FetchedDocument:
        calls.append(url)
        if url == JANUARY_FED:
            raise HTTPError(url, 404, "not found", {}, None)
        assert url == DECEMBER_FED
        return FetchedDocument(december.encode(), url, "text/html")

    result = _source("fed-fomc-calendar", fetch).poll(NOW)

    assert calls == [DECEMBER_FED, JANUARY_FED]
    assert result.status == "partial"
    assert result.detail == "calendar_future_month_unpublished"
    assert result.calendar_covered_until_utc == datetime(2027, 1, 1, 5, tzinfo=UTC)
    decision, conference, minutes = result.items
    assert decision.title == "FOMC Meeting"
    assert decision.scheduled_at_utc == datetime(2026, 12, 9, 19, tzinfo=UTC)
    assert conference.title == "FOMC Press Conference"
    assert conference.scheduled_at_utc - decision.scheduled_at_utc == timedelta(minutes=30)
    assert minutes.title == "FOMC Minutes"
    assert minutes.scheduled_at_utc == datetime(2026, 12, 30, 19, tzinfo=UTC)
    assert all(item.source_url == DECEMBER_FED for item in result.items)


def test_fomc_unpublished_month_starts_at_midnight_in_new_york() -> None:
    december = '<h4 class="cal-nojs__rowTitle">FOMC Meetings</h4>'

    def fetch(url: str, *_args) -> FetchedDocument:
        if url == DECEMBER_FED:
            return FetchedDocument(december.encode(), url, "text/html")
        assert url == JANUARY_FED
        raise HTTPError(url, 404, "not found", {}, None)

    source = _source("fed-fomc-calendar", fetch)
    boundary = datetime(2027, 1, 1, 5, tzinfo=UTC)
    before = source.poll(boundary - timedelta(seconds=1))
    assert before.status == "partial"
    assert before.calendar_covered_until_utc == boundary
    with pytest.raises(HTTPError):
        source.poll(boundary)


def test_fomc_rejects_an_untimed_event_instead_of_inventing_a_schedule() -> None:
    body = '<h4 class="cal-nojs__rowTitle">FOMC Meetings</h4>' + _fed_row(
        "TBD", "FOMC Meeting", "9"
    )
    source = _source("fed-fomc-calendar", _document(DECEMBER_FED, "text/html", body))

    with pytest.raises(ValueError, match="no exact Eastern time"):
        source.poll(NOW)


@pytest.mark.parametrize(
    "target",
    (
        "http://www.bls.gov/redirect",
        "https://untrusted.example/redirect",
        "https://www.bls.gov:444/",
    ),
)
def test_network_redirect_stays_on_the_exact_https_source_host(target: str) -> None:
    handler = _SameSourceRedirect("www.bls.gov")

    with pytest.raises(ValueError, match="HTTPS host"):
        handler.redirect_request(Request(BLS_CALENDAR_URL), None, 302, "", {}, target)
