"""One favourite from an isolated IG archive to a validated answer and the visible ticket."""

from __future__ import annotations

import json
import os
import socket
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt5 import QtCore, QtWidgets
from test_openai_market_plans import _message, _response
from test_qt_market_plans_controller import _FRANCE_EPIC, _header, _wait
from test_session_advice import EPIC, FR, NOW, _case, _run
from test_session_watch import at, proof

from trading_ig_assistant.adapters.openai_market_plans import analyze_market_plans
from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.catalogue import ProductRowVM
from trading_ig_assistant.app.projections.session_archive import load_history
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.app.session_book import Observation, Review, SessionBook
from trading_ig_assistant.domain.market_data import Candle, ChartPriceBasis
from trading_ig_assistant.domain.market_data import Quote as Tick
from trading_ig_assistant.domain.trading_preferences import TradingPreferences
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
    MarketCandleScope,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.demo_calendar import Protection
from trading_ig_assistant.services.session_history import Bar
from trading_ig_assistant.services.session_preparation import next_review
from trading_ig_assistant.services.session_watch import Quote
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.market_plans_panel import MarketPlansPanel
from trading_ig_assistant.ui.pages.market_plans_presenter import render_market_plans
from trading_ig_assistant.ui.pages.session_detail import content, session_card
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    attempted = []

    def deny(*args, **kwargs):
        attempted.append(True)
        raise AssertionError("Accès réseau interdit")

    monkeypatch.setattr(socket.socket, "connect", deny)
    yield
    assert not attempted


def _seed(store, account, epic):
    case = _case()
    repo = MarketCandleRepository(store)
    for bar in case[1][FR].history.bars:
        if bar.minutes == 1 or bar.minutes == 60 and bar.start.date() < NOW.date():
            scope = MarketCandleScope(
                "demo", account, epic, ChartPriceBasis.BID, resolution_seconds=bar.minutes * 60
            )
            repo.append_closed(scope, Candle(bar.start, *bar.ohlc), ingested_at_utc=bar.end)
    return case


@pytest.fixture
def initial(tmp_path):
    store = SQLiteStore(tmp_path / "synthetic.sqlite3")
    store.initialize()
    account = "ig-account:" + "a" * 16
    case = _seed(store, account, EPIC)
    h = load_history(store.path, account, EPIC, "-", NOW)
    case[1][FR] = replace(case[1][FR], history=h)
    result = _run(case)
    (p,) = result.plans
    assert p.session and p.transmission.sessions == 6 and p.transmission.sent["H1"] == 42
    return Observation(
        FR,
        h,
        Quote(EPIC, D(8310), D(8312), NOW, "-"),
        proof(),
        NOW,
        calendar="Prévu à 11 h 15 · événement fictif",
        review=Review(p.session, NOW, p.narrative, True),
        sent=p.transmission,
    )


def _closes(book, initial, sequence):
    data = initial
    for i, (high, close) in enumerate(sequence, 1):
        end = at(i * 5)
        bar = Bar(end - timedelta(minutes=5), end, 5, D(close), D(high), D(close), D(close))
        h = replace(data.history, bars=data.history.bars + (bar,), as_of_utc=end)
        data = replace(
            data,
            history=h,
            at=end,
            evidence=proof(end),
            quote=Quote(EPIC, D(close), D(close + 2), end, "-"),
        )
        yield book.observe(data)


def _view(v, output, number):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    theme = ThemeManager()
    panel = MarketPlansPanel()
    lang = LanguageManager()
    card = session_card(v)
    panel.session_feed = SimpleNamespace(views={EPIC: v}, issues={})
    box = QtWidgets.QWidget()
    box.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    box.setObjectName("sessionPreview")
    box.setStyleSheet(
        theme.stylesheet()
        + "\n#sessionPreview {background: #09111d;} #sessionPreview QLabel {color: #c9ddf9;}"
    )
    layout = QtWidgets.QVBoxLayout(box)
    title = QtWidgets.QLabel("TradingIG   /   France 40 CFD   /   Démonstration fictive")
    title.setStyleSheet("font-size: 15px; font-weight: bold; color: #a4d0ff")
    layout.addWidget(title)
    layout.addWidget(panel.integrate(lang))
    layout.addWidget(panel, 1)
    panel.select_market(FR, EPIC)
    panel.set_view(
        (), priority=card.summary, status="Données fictives · aucun envoi à IG", can_analyze=False
    )
    box.resize(548, 835)
    box.show()
    app.processEvents()
    panel._display_selection()
    app.processEvents()
    text = panel.detail.toPlainText()
    assert "Stop" in text and "Limite" in text
    assert panel.detail.horizontalScrollBar().maximum() == 0
    assert panel.detail.document().resource(2, QtCore.QUrl("session:plot")) is not None
    if output:
        root = Path(output)
        root.mkdir(exist_ok=True, parents=True)
        assert box.grab().save(str(root / (number + ".png")))
    box.close()
    box.deleteLater()
    app.processEvents()


def test_from_archive_through_prompt_to_visible_ticket_and_restart(tmp_path, initial):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    output = os.getenv("TRADINGIG_PROOF_DIR")
    path = tmp_path / "study.sqlite3"
    book = SessionBook(path, NOW)
    v = book.observe(initial)
    assert v.watch.state == "watching" and v.watch.thesis.origin == "GPT"
    assert v.watch.thesis.low == 8305 and v.watch.thesis.high == 8315
    assert v.preview.priced and not v.preview.confirmed
    assert (v.preview.entry, v.preview.quantity, v.preview.loss_eur, v.preview.gain_eur) == (
        8320,
        D("0.5"),
        D("15.50"),
        D("29.50"),
    )
    assert "Knock-out" not in content(v)
    barrier = replace(v, data=replace(v.data, is_barrier=True, ko_level=D("8299")))
    assert "Knock-out IG" in content(barrier)
    _view(v, output, "01-avant")
    steps = list(_closes(book, initial, [(8318, 8312), (8316, 8316), (8317, 8317)]))
    assert [s.watch.count for s in steps] == [0, 1, 2]
    assert all(s.watch.thesis == v.watch.thesis for s in steps)
    first = at(15, 1)
    live = replace(
        steps[-1].data,
        at=first,
        quote=Quote(EPIC, D(8317), D(8319), first, "-"),
        evidence=proof(first),
    )
    alerted = book.observe(live)
    assert alerted.watch.state == "alert" and alerted.notify
    assert (alerted.preview.entry, alerted.preview.loss_eur, alerted.preview.gain_eur) == (
        8319,
        15,
        30,
    )
    _view(alerted, output, "02-alerte")
    assert not book.observe(live).notify
    restored = SessionBook(path, at(17))
    assert restored.watches[EPIC].state == "closed"
    assert restored.journal.frozen_ticket(restored.watches[EPIC]) == alerted.preview
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM session_alerts").fetchone()[0] == 1
        rows = db.execute("SELECT event,detail FROM session_measures").fetchall()
        assert sum(kind == "alert" and json.loads(detail)["monetary"] for kind, detail in rows) == 1
    other = SessionBook(tmp_path / "other.sqlite3", NOW)
    incomplete = other.observe(replace(initial, evidence=None))
    assert incomplete.preview.quantity is None and incomplete.preview.missing
    _view(incomplete, output, "03-incomplet")
    (invalid,) = _closes(other, initial, [(8311, 8296)])
    assert invalid.watch.state == "invalid" and not invalid.notify
    _view(invalid, output, "04-invalidation")
    app.processEvents()


def test_no_scanner_or_ai_needed_and_no_rearming_same_structure(tmp_path, initial):
    book = SessionBook(tmp_path / "study.sqlite3", NOW)
    local = replace(initial, review=None, sent=None)
    v = book.observe(local)
    assert v.watch.thesis.origin == "local" and v.watch.thesis.trigger == 8315
    assert v.watch.thesis.target == 8380 and v.watch.thesis.expires > at(15)
    assert v.watch.context.action == "absent"
    exp = book.observe(replace(local, at=at(245)))
    assert exp.watch.state == "expired"
    assert book.observe(replace(local, at=at(250))).watch == exp.watch


def test_requested_levels_are_recomputed_from_cited_candles_only(tmp_path, initial):
    book = SessionBook(tmp_path / "study.sqlite3", NOW)
    request = replace(
        initial.review.advice,
        decision="REQUEST_LEVEL",
        calculation="Confirmer 99999",
        idea=None,
        level_ids=(),
    )
    d = replace(initial, review=replace(initial.review, advice=request))
    v = book.observe(d)
    assert "8305–8315" in v.message and "99999" not in v.message
    assert v.watch.thesis.origin == "local" and not v.notify


def test_new_run_reports_the_remaining_m5_count(tmp_path, initial):
    bars = tuple(
        replace(b, run="changed") if b.minutes == 5 and b.end == NOW else b
        for b in initial.history.bars
    )
    data = replace(initial, history=replace(initial.history, bars=bars), review=None)
    v = SessionBook(tmp_path / "study.sqlite3", NOW).observe(data)
    assert (
        v.watch is None
        and "1/15" in v.preparation.reason
        and "14 à recevoir" in v.preparation.reason
    )


def test_material_context_is_checked_even_between_closes(tmp_path, initial):
    book = SessionBook(tmp_path / "study.sqlite3", NOW)
    book.observe(initial)
    _, last = _closes(book, initial, [(8316, 8316), (8317, 8317)])
    p = Protection("official", FR, at(10), at(15), "Fait majeur fictif", at(10), at(9), "CRITICAL")
    after = book.observe(
        replace(
            last.data,
            at=at(10, 1),
            protections=(p,),
            quote=Quote(EPIC, D(8317), D(8319), at(10, 1), "-"),
        )
    )
    assert after.watch.state == "suspended" and not after.notify
    assert book.observe(replace(initial, at=at(16))).watch.state == "suspended"


def test_reserve_does_not_change_limits_or_user_slots():
    for urgent in (False, True):
        t = next_review(NOW, useful=True, urgent=urgent, remaining=2, limit=10, scheduled=False)
        assert (t[0] == NOW) == urgent
    assert (
        next_review(NOW, useful=True, urgent=False, remaining=2, limit=10, scheduled=True)[0] == NOW
    )
    assert next_review(
        NOW.replace(hour=1), useful=True, urgent=False, remaining=10, limit=10, scheduled=False
    )[0] > NOW.replace(hour=1)


@pytest.mark.parametrize("automatic", [False, True])
def test_controller_uses_archive_and_exact_favourite_without_external_dispatch(tmp_path, automatic):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store = SQLiteStore(tmp_path / "market.sqlite3")
    store.initialize()
    bodies = []
    result = _case()[2]
    result["plans"][0].update(epic=_FRANCE_EPIC, event_id=None)

    def send(url, headers, body, *args):
        bodies.append(body)
        return _response([_message(json.dumps(result))])

    def analyze(dossier, **kw):
        # This fixture replays a session-v5 reply through its advisory-only reader.
        # The strict V2 transport is exercised in test_v2_analysis.py.
        kw.pop("on_v2", None)
        return analyze_market_plans(dossier, **kw, transport=send, allow_web_search=False)

    c = MarketPlansController(
        AppConfig(
            trading_preferences=TradingPreferences(
                market_plans_automatic=automatic, ai_daily_limit=4 if automatic else 0
            )
        ),
        MarketCandleRepository(store),
        JournalEventRepository(store),
        key_reader=lambda: "offline-fixture",
        now=lambda: NOW,
        analyzer=analyze,
    )
    c._timer.stop()
    try:
        feed = c.seance
        c.set_session(replace(_header(NOW), product_account_type="CFD"))
        _seed(store, c._session[2], _FRANCE_EPIC)
        c.set_followed((_FRANCE_EPIC,))
        c.catalogue = (
            ProductRowVM(
                _FRANCE_EPIC,
                "France 40",
                "cash_or_dfb",
                "unknown",
                "indices",
                "TRADEABLE",
                "EUR",
                D(8310),
                D(8312),
                None,
                None,
                None,
                expiry="-",
                exact_identity=True,
            ),
        )
        feed.attach(lambda *a: (None, (), ""))
        feed._timer.stop()
        c.ingest_quote(
            Tick(
                _FRANCE_EPIC,
                8310.0,
                8312.0,
                market_state="TRADEABLE",
                timestamp_ms=int(NOW.timestamp() * 1000),
            )
        )
        c._tick()
        _wait(lambda: len(c.snapshots) == 5)
        feed.poll()
        _wait(lambda: all(f.done() for f in feed._pending.values()) and feed._opening.done())
        feed._last = None
        feed.poll()
        _wait(lambda: feed._writing.done())
        feed.poll()
        assert feed.views[_FRANCE_EPIC].watch.thesis.origin == "local"
        if automatic:
            c._now = lambda: NOW + timedelta(microseconds=5)
            assert c.next_automatic <= NOW
            c._now = lambda: NOW
            c._tick()
        else:
            c.analyze_now()
        _wait(lambda: c._research is None)
        c._tick()
        assert c._research is None
        assert len(bodies) == 1, c.status
        assert _FRANCE_EPIC in feed.reviews, (c.status, c.refusals)
        c.seance._last = None
        feed.poll()
        _wait(lambda: feed._writing.done())
        feed.poll()
        assert feed.views[_FRANCE_EPIC].watch.thesis.origin == "GPT"
        assert not c.decision_advice
        panel = MarketPlansPanel()
        lang = LanguageManager()
        toolbar = panel.integrate(lang)
        panel.select_market(FR, _FRANCE_EPIC)
        render_market_plans(panel, c)
        assert "Ticket prévisionnel" in panel.detail.toPlainText()
        assert "Priorité GPT" in panel.priority.text()
        assert toolbar and all(s.ticket is None for s in c.simulations.values())
        c.ingest_quote(
            Tick(
                _FRANCE_EPIC,
                8310.0,
                8312.0,
                market_state="CLOSED",
                timestamp_ms=int(NOW.timestamp() * 1000),
            )
        )
        assert feed._queue[-1].interrupted and feed._queue[-1].quote is None
        assert feed.inputs(NOW)[FR].bid is None
        c.set_session(replace(_header(NOW), ig_rest_status="disconnected"))
        assert not feed.views and not feed.sent and not feed.reviews
    finally:
        _wait(c.close)
        app.processEvents()
