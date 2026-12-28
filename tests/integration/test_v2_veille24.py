"""Veille synthétique, vrai contrôleur et transport Responses sans réseau."""

import json
from datetime import timedelta

import pytest
from PyQt5 import QtWidgets
from test_market_plans_cycle import message, response, wait_until
from test_v2_analysis import Review, _prepare, _prices

from tests.fixtures.v2_france import FRANCE, NOW, selection_for
from trading_ig_assistant.domain.context_sources import ContextCategory as Category
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId as Market
from trading_ig_assistant.v2.analysis_packet import verify_packet

GOLD = Market.SPOT_GOLD.value
UP = "ECB raises interest rates"
DOWN = "ECB cuts interest rates"
DENIAL = "ECB denies reports of interest rate cuts"
AGENDA = "FOMC meeting"


def _event(key, title, *, age=3, planned=False, markets=(Market.FRANCE_40,), topic=Category.RATES):
    return WatchItem(
        key,
        title,
        "Simulation",
        (
            "https://www.federalreserve.gov/example/"
            if planned
            else "https://www.ecb.europa.eu/example/"
        )
        + key,
        topic,
        NOW - timedelta(minutes=1),
        published_at_utc=NOW - timedelta(minutes=age) if age else None,
        scheduled_at_utc=NOW + timedelta(minutes=20) if planned else None,
        markets=markets,
    )


def _feed():
    both = (Market.FRANCE_40, Market.SPOT_GOLD)
    up = _event("rise", UP, markets=both)
    return (
        up,
        up,
        _event("decline", DOWN, age=4),
        _event("denial", DENIAL, age=2),
        _event(
            "scheduled", AGENDA, age=None, planned=True, markets=both, topic=Category.CENTRAL_BANK
        ),
        _event("undated", "ECB increases interest rates", age=None),
        _event("too-old", "ECB suspends interest rate cuts", age=500),
        _event("other", "New postage stamps", topic=Category.OTHER),
        _event("repost", DOWN, age=5),
    )


class VeilleReview(Review):
    def send(self, url, headers, body, timeout, size):
        payload = json.loads(body)
        if "tools" in payload:
            return super().send(url, headers, body, timeout, size)
        self.calls.append(("synthesis", timeout, headers["X-Client-Request-Id"]))
        packet = verify_packet(body)
        self.packets.append(payload)
        dossier = packet["dossier"]
        subset = [r for r in dossier["markets"] if r["market"] == FRANCE]
        answer = selection_for({**packet, "dossier": {**dossier, "markets": subset}})
        market = answer["markets"][0]
        note = market["observations"][1]
        ids = {s["title"]: s["source_id"] for s in dossier["sources"]}
        if ids:
            market["plan"] = None
            note.update(value="WAIT", reason="Faits contradictoires. Annonce à venir.")
            market["observations"].extend(
                [
                    dict(note, field="event", value=ids[AGENDA], evidence=[ids[AGENDA]]),
                    dict(
                        note,
                        field="macro",
                        value="Hausse et baisse contradictoires, baisse démentie.",
                        evidence=[ids[UP], ids[DOWN], ids[DENIAL]],
                    ),
                    dict(
                        note,
                        field="geopolitics",
                        value="Résultat déjà connu",
                        evidence=[ids[AGENDA]],
                    ),
                ]
            )
        web = packet["sources"][0]["source_id"]
        # La réponse tente de transformer une page non datée en fait actuel.
        answer["global"] = [dict(note, field="climate", value="Haussier", evidence=[web])]
        market["observations"].append(
            dict(note, field="risk", value="Contexte incertain", evidence=[web])
        )
        return response(url, message(json.dumps(answer)))


@pytest.fixture
def cycle(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = VeilleReview(tmp_path / "events.sqlite")
    try:
        epics = _prepare(replay)
        c = replay.controller
        results = []
        c.v2_result.connect(results.append)

        def run(items):
            c.set_watch(MarketWatchSnapshot(True, False, False, items, ()))
            _prices(replay, epics)
            before = len(results)
            c.analyze_now()
            wait_until(lambda: c._research is None and c._archive is None)
            assert len(results) == before + 1, c.status
            got = results[-1]
            assert got.packet == json.loads(replay.packets[-1]["input"])
            return got

        yield replay, run
    finally:
        replay.close()
        app.processEvents()


def test_veille_records_exclusions_before_serialization_and_proves_actual_citations(cycle):
    replay, run = cycle
    got = run(_feed())
    d = got.packet["dossier"]
    rows = {r["market"]: r for r in d["markets"]}
    assert len(rows) == 5
    assert rows[FRANCE]["selection_stats"] == dict(
        lus=8,
        dates=7,
        pertinents=5,
        joints=4,
        exclus=4,
        motifs=dict(
            publication_hors_fenetre=1, date_absente_ou_hors_jour=1, pertinence=1, doublon=1
        ),
    )
    assert rows[GOLD]["selection_stats"] == dict(
        lus=2, dates=2, pertinents=2, joints=2, exclus=0, motifs={}
    )
    for key, r in rows.items():
        stats = r["selection_stats"]
        assert stats["lus"] == stats["joints"] + sum(stats["motifs"].values())
        assert stats["joints"] == len({e["source_id"] for e in r["events"]})
        if key not in (GOLD, FRANCE):
            assert not r["events"] and stats["lus"] == 0
    sources = {s["source_id"]: s for s in d["sources"]}
    assert {s["title"] for s in sources.values()} == {UP, DOWN, DENIAL, AGENDA}
    assert len(sources) == 4
    refs = {r.field: r for r in got.observations if r.market == FRANCE}
    assert not got.plans and refs["action"].value == "WAIT"
    assert [sources[k]["title"] for k in refs["macro"].evidence] == [UP, DOWN, DENIAL]
    for k in refs["macro"].evidence:
        assert sources[k]["published_at_utc"] < sources[k]["first_received_at_utc"]
    announcement = sources[refs["event"].value]
    assert announcement["title"] == AGENDA and "published_at_utc" not in announcement
    assert refs["event"].expires_at == NOW + timedelta(minutes=20)
    assert "geopolitics" not in refs and any("prévision sans résultat" in m for m in got.errors)
    assert "published_at_utc" not in got.packet["sources"][0]
    assert refs["risk"].quality == "partielle"
    assert any("source non datée" in m for m in got.errors)
    assert not replay.controller.v2_book.get("GLOBAL", "climate")


def test_empty_feed_keeps_technical_watch_and_reuses_one_web_lookup(cycle):
    replay, run = cycle
    first = run(())
    replay.elapsed += 60
    second = run(())
    assert [c[0] for c in replay.calls] == ["web", "synthesis", "synthesis"]
    assert second.dossier_id != first.dossier_id
    assert second.packet["dossier"]["reused_research_at_utc"] == NOW.isoformat()
    assert second.packet["web_research"] == first.packet["web_research"]
    for result in (first, second):
        assert len(result.plans) == 1
        assert not result.packet["dossier"]["sources"]
        assert not result.suspensions
        assert all(
            r["selection_stats"]
            == dict(lus=0, dates=0, pertinents=0, exclus=0, joints=0, motifs={})
            for r in result.packet["dossier"]["markets"]
        )


def test_new_material_fact_invalidates_shared_research(cycle):
    replay, run = cycle
    run(())
    replay.elapsed += 60
    updated = run(_feed())
    assert [c[0] for c in replay.calls] == ["web", "synthesis", "web", "synthesis"]
    assert "reused_research_at_utc" not in updated.packet["dossier"]
    assert not updated.plans and updated.packet["dossier"]["sources"]
