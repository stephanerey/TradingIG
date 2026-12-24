"""Offline watch -> workflow interlocks. No dependency on an updated screen."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from test_demo_decision_path import GOLD, IEN, NOW, opinion, replay, shock

from trading_ig_assistant.app.projections.market_plan_inputs import _is_material_calendar
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_watch import WatchResult, WatchSource
from trading_ig_assistant.services.demo_calendar import is_informational, scheduled
from trading_ig_assistant.services.demo_decision import Candidate, evaluate
from trading_ig_assistant.services.demo_guard import DemoGuard
from trading_ig_assistant.services.market_watch_service import MarketWatchService

M = timedelta(minutes=1)
S = timedelta(seconds=1)


def collect(r, at, *items):
    source = WatchSource(
        "fed-test", "Fake Fed", "official", 1, lambda _: WatchResult(items),
    )
    service = MarketWatchService(
        (source,), r.journal, now=lambda: at, on_facts=r.controller.demo_guard.receive,
    )
    service.collect(discovery_enabled=False, cancelled=lambda: False)


def test_dated_announcement_utc_and_no_shadow(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch)
    guard = r.controller.demo_guard
    before = datetime(2026, 12, 18, 6, 59, tzinfo=UTC)
    bea = replace(
        shock(before), item_id="bea", source_url="https://www.bea.gov/news/schedule",
        title="U.S. International Transactions and Investment Position, 3rd Quarter 2026",
        published_at_utc=None, scheduled_at_utc=before.replace(hour=13, minute=30),
    )
    assert is_informational(bea) and not _is_material_calendar(bea)
    assert not is_informational(replace(bea, title="Personal Income and Outlays"))
    fomc = replace(
        bea, item_id="fomc", title="FOMC Meeting", tags=("fomc",),
        category=ContextCategory.CENTRAL_BANK, scheduled_at_utc=before.replace(hour=14, minute=0),
        source_url="https://www.federalreserve.gov/newsevents/calendar.htm",
    )
    date_only = replace(
        fomc, item_id="date", scheduled_at_utc=None, scheduled_date=before.date(),
    )
    assert _is_material_calendar(fomc)
    assert not scheduled(date_only, before)
    collect(r, before, bea, date_only, fomc)
    for at in (before, before + M, bea.scheduled_at_utc - S, bea.scheduled_at_utc,
               fomc.scheduled_at_utc + 15 * M):
        holds, _, _ = guard.context("US_TECH_100", at)
        assert [p.title for p in holds] == ["FOMC Meeting"]
        assert bool([p for p in holds if p.start <= at < p.end]) == (
            bea.scheduled_at_utc <= at < fomc.scheduled_at_utc + 15 * M
        )


def test_upgrade_restores_cached_major_before_next_poll(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch)
    announcement = replace(shock(), title="FOMC Meeting", published_at_utc=None,
                           scheduled_at_utc=NOW + 15*M)
    source = WatchSource("fed-test", "Fed", "calendar", 180, lambda _: WatchResult(
        (announcement,),
    ))
    old = MarketWatchService((source,), r.journal, now=lambda: NOW)
    old.collect(discovery_enabled=False, cancelled=lambda: False)
    assert r.review().assessment.decision.eligible
    new = MarketWatchService((source,), r.journal, now=lambda: NOW,
                             on_facts=r.controller.demo_guard.receive)
    new.load()
    assert not new.due(discovery_enabled=False)
    assert r.review().assessment.decision.state == "SUSPENDED"


def test_distant_announcement_cannot_retire_a_current_opposition(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch)
    c = r.controller
    note = opinion(r, -1)
    c.set_decision_advice((note,))
    assert r.review().assessment.decision.state == "WAIT_CONTEXT"
    collect(r, NOW, replace(
        shock(), title="FOMC Meeting", published_at_utc=None,
        scheduled_at_utc=NOW + timedelta(days=2),
    ))
    assert r.review().assessment.decision.state == "WAIT_CONTEXT"
    r.run()
    assert not r.broker.writes
    c.set_decision_advice((replace(note, status="REVISED", view="NO_EDGE"),))
    assert r.review().assessment.decision.state == "WAIT_FRESH_SIGNAL"


def test_shock_immediate_quota_denial_fresh_signal_and_restart(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch)
    c, guard = r.controller, r.controller.demo_guard
    collect(r, NOW, shock())
    c.set_decision_advice((opinion(r, 1),))
    c.advice_issue = "QUOTA"
    assert r.review().assessment.advice == "REVISED"
    assert r.review().assessment.decision.state == "SUSPENDED"
    r.run()
    assert not r.broker.writes
    collect(r, NOW + S, replace(
        shock(NOW + S), title="Denies trading halted on a different exchange",
    ))
    assert guard.context("US_TECH_100", NOW + S)[0][0].kind == "CRITICAL"
    collect(r, NOW + 2*S, replace(
        shock(NOW + 2*S), title="Retraction: Trading halted on Nasdaq",
    ))
    restored = DemoGuard(r.journal)
    restored.load(NOW + 3*S)
    holds, _, _ = restored.context("US_TECH_100", NOW + 3*S)
    assert len(holds) == 1 and holds[0].kind == "RETRACTED"
    e = replace(r.review().evidence, holds=holds, advice=None)
    s = r.review().assessment.signal
    assert evaluate(e, (s,), now=NOW + 3*S).decision.state == "WAIT_FRESH_SIGNAL"
    latest = replace(e, frame=replace(e.frame, closed=NOW + M))
    current = replace(s, start=NOW + M, expiry=NOW + 2*M)
    assert evaluate(latest, (current,), now=NOW + M).decision.state == "DEMO_ELIGIBLE"
    assert not r.broker.writes


def test_stability_and_market_scope(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch, epic=GOLD)
    guard = r.controller.demo_guard
    collect(r, NOW, shock())
    assert r.run().status == "confirmed"
    assert r.broker.writes[0][1] == GOLD
    frame = r.review().evidence.frame
    guard.review("US_TECH_100", NOW + 5*M, frame, None)
    held = guard.context("US_TECH_100", NOW + 5*M)[0][0]
    assert held.kind == "CRITICAL" and held.end == NOW + 10*M
    guard.review("US_TECH_100", NOW + 10*M, replace(frame, closed=NOW + 10*M), D(100))
    assert guard.context("US_TECH_100", NOW + 10*M)[0][0].end == NOW + 15*M
    guard.review("US_TECH_100", NOW + 15*M, replace(frame, closed=NOW + 15*M), D("0.9"))
    assert guard.context("US_TECH_100", NOW + 15*M)[0][0].kind == "LIFTED"


def test_uncertain_independent_and_syndicated_reports(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch)
    guard = r.controller.demo_guard
    rumor = replace(shock(), verification="unconfirmed")
    collect(r, NOW, rumor)
    assert "à vérifier" in r.review().evidence.coverage
    assert r.review().assessment.decision.eligible
    agency = replace(shock(), source_url="https://www.reuters.com/news")
    syndication = replace(agency, source_url="https://apnews.com/news")
    guard.receive((agency, syndication), NOW)
    assert not guard.context("US_TECH_100", NOW)[0]
    guard.receive((replace(agency, title="Trading is suspended on Nasdaq"),), NOW)
    assert r.review().assessment.decision.state == "SUSPENDED"


def test_valid_advice_transport_error_expiry_and_foreign_session(tmp_path, monkeypatch):
    r = replay(tmp_path, monkeypatch, pattern="first")
    c = r.controller
    note = opinion(r, 1)
    c.set_decision_advice((note,))
    for change in (dict(generation=note.generation+1), dict(account_ref="other"),
                   dict(status="TIMEOUT"), dict(status="QUOTA"), dict(status="ERROR"),
                   dict(received_at_utc=NOW+S), dict(as_of_utc=NOW-30*S)):
        c.set_decision_advice((replace(note, **change),))
        assert r.review().evidence.advice == note
    assert c.demo_reviews(note.expires_at_utc)[IEN].assessment.advice == "EXPIRED"
    c.suspend()
    assert r.review().assessment.decision.state == "BLOCKED"
    r.run()
    assert not r.broker.writes


@pytest.mark.parametrize("confirmation", ("m5", "other", "none", "conflict", "expired"))
def test_confirmation_paths_and_authentication(tmp_path, monkeypatch, confirmation):
    r = replay(tmp_path, monkeypatch, pattern="first")
    s = r.review().assessment.signal
    e = r.review().evidence
    other = "breakout" if s.strategy != "breakout" else "trend_follow"
    if confirmation == "m5":
        e = replace(e, frame=replace(e.frame, trends=((5, s.side),)))
    second = Candidate("other", other, "sell" if confirmation == "conflict" else "buy",
                       NOW, NOW + M, (D(1),) * 4, True)
    if confirmation in ("none", "conflict"):
        e = replace(e, approved=(s.strategy,))
    if confirmation == "expired":
        assert evaluate(e, (s,), now=s.expiry).decision.state == "NO_SIGNAL"
        return
    signals = (s,) if confirmation == "m5" else (s, second)
    result = evaluate(e, signals, now=NOW)
    if confirmation == "conflict":
        assert result.decision.state == "WAIT_CONFLICT"
    elif confirmation == "none":
        assert result.signal == s and result.decision.state == "WAIT_CONFIRMATION"
    else:
        assert result.decision.eligible
    foreign = replace(e, account_ref="foreign")
    assert evaluate(foreign, signals, now=NOW).decision.state == "WAIT_DATA"
