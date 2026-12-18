"""One immutable local assessment per activation, including after a cold restart."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D

import pytest
from PyQt5 import QtWidgets
from test_market_plan_simulation import MARKET, _scenario, _terms

from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.qt_market_plans_controller import (
    MarketPlansController,
    _journal_scope,
)
from trading_ig_assistant.domain.market_plans import MarketPlanDecision
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_plan_journal import MarketPlanJournal
from trading_ig_assistant.services.market_plan_service import update_market_plan
from trading_ig_assistant.ui.pages.market_plans_presenter import _contract_cards, _scenario_lines


def _controller(path, snapshot, **options):
    store = SQLiteStore(path)
    store.initialize()
    journal = JournalEventRepository(store)
    ctrl = MarketPlansController(
        AppConfig(), None, journal, now=lambda: snapshot.as_of_utc,
        key_reader=lambda: pytest.fail("unexpected research"),
    )
    ctrl._timer.stop()
    ctrl._session = (1, "demo", "private-test-account")
    ctrl._equity, ctrl._currency = D(10000), "EUR"
    ctrl.terms = lambda: {snapshot.market: _terms(snapshot, **options)}
    return ctrl, MarketPlanJournal(journal)


@pytest.mark.parametrize("sign", (1, -1))
def test_no_panel_first_activation_refresh_restart_and_reentry(tmp_path, sign):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path = tmp_path / "simulation.sqlite"
    plan, snapshot = _scenario(sign=sign)
    assert plan.activation_count == 1
    ctrl, journal = _controller(path, snapshot)
    scope = _journal_scope(ctrl._session)
    ctrl._record((plan,), (), snapshot)
    ctrl._record((replace(plan, revision=plan.revision + 1),), (plan,), snapshot)
    assert len(ctrl.receipts[MARKET]) == 1
    journal.append(tuple(ctrl._pending))
    journal.append(tuple(ctrl._pending))
    first, = journal.recent_simulations(scope, MARKET)
    assert "private-test-account" not in repr(first.payload) + str(first.account_ref)
    assert not journal.recent_simulations("another", MARKET)
    later = replace(first, timestamp_utc=first.timestamp_utc + timedelta(seconds=1))
    journal.append((later,))
    assert journal.recent_simulations(scope, MARKET) == (first,)
    with pytest.raises(ValueError, match="different evidence"):
        journal.append((replace(later, payload={**later.payload, "episode": 7}),))
    ticket = first.payload["draft"]
    assert first.payload["episode"] == 1 and first.payload["reason"] == "SIMULATION_READY"
    assert ticket["margin"] is None and "knockout" not in ticket
    assert ticket["exit_basis"] == ("BID" if sign == 1 else "ASK")
    assert D(ticket["gain"]) > 0 and D(ticket["loss"]) > 0
    assert D(ticket["spread"]) == 1 and D(ticket["quantity"]) == 1
    assert ticket["stop"] and ticket["target"] and ticket["currency"] == "EUR"

    # No cached UI, a different connection generation, and no quote on first read.
    second, fresh = _controller(path, snapshot)
    second._session = (42, *ctrl._session[1:])
    assert _journal_scope(second._session) == scope
    prior, = fresh.recover(scope, (MARKET,))
    assert prior.activation_count == 1
    empty = replace(snapshot, quote=None, snapshot_id="no-quote")
    waiting = update_market_plan(prior, empty)
    assert waiting.decision is MarketPlanDecision.WAIT
    second._record((waiting,), (prior,), empty)
    current = update_market_plan(waiting, snapshot)
    second._record((current,), (waiting,), snapshot)
    assert current.decision is MarketPlanDecision.ACTIVE and current.activation_count == 1
    assert not second.receipts

    # A real move away, then a confirmed return. Missing fees block only this episode.
    now = snapshot.as_of_utc + timedelta(seconds=1)
    outside = current.zone_high + 1 if sign == 1 else current.zone_low - 1
    change = replace(
        snapshot, as_of_utc=now, snapshot_id="away",
        quote=replace(snapshot.quote, bid=outside, ask=outside + 1, observed_at_utc=now,
                      received_at_utc=now),
    )
    pause = update_market_plan(current, change)
    assert pause.reason == "AWAIT_RETEST"
    second._record((pause,), (current,), change)
    now += timedelta(seconds=1)
    back = replace(snapshot, as_of_utc=now, snapshot_id="return",
                   quote=replace(snapshot.quote, observed_at_utc=now, received_at_utc=now))
    again = update_market_plan(pause, back)
    second.terms = lambda: {MARKET: _terms(back, costs=None)}
    second._record((again,), (pause,), back)
    fresh.append(tuple(second._pending))
    last, original = fresh.recent_simulations(scope, MARKET)
    assert last.event_id != original.event_id and first == original
    assert last.payload["episode"] == 2 and last.payload["draft"] is None
    assert last.payload["reason"] == "TRADING_COSTS_UNKNOWN" and "glissement" in str(last.payload)
    assert app and not second.openai_activity


@pytest.mark.parametrize(("market", "epic"), [
    (CanonicalUnderlyingId.US_TECH_100, "IX.D.NASDAQ.IEN.IP"),
    (CanonicalUnderlyingId.US_CRUDE, "EN.D.CL.FWE3.IP"),
])
def test_local_variant_never_borrows_reference_levels(tmp_path, market, epic):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    plan, snapshot = _scenario(market)
    ctrl, _ = _controller(tmp_path / "analysis.sqlite", snapshot)
    ctrl.set_followed((epic,))
    ctrl._stream_live = True
    when = snapshot.as_of_utc
    ctrl.quotes[epic] = replace(snapshot.quote, epic=epic, bid=D(1040), ask=D(1041))
    terms = _terms(snapshot, epic=epic)
    cards, drafts = _contract_cards(ctrl, market, plan.reference_epic, terms, plan, when, False)
    assert not drafts and "non transposables" in dict(cards)[epic]
    assert "en attente" in dict(cards)[epic] and "8040" not in dict(cards)[epic]
    shifted = tuple(
        replace(b, open=b.open - 7000, high=b.high - 7000, low=b.low - 7000, close=b.close - 7000)
        for b in snapshot.horizon("M1").candles
    )
    ctrl.ingest_contract_minutes(0, epic, shifted)
    assert not ctrl.contract_snapshots
    ctrl.ingest_contract_minutes(1, epic, shifted)
    view = ctrl.contract_snapshots[epic]
    assert view.reference_epic == epic
    assert view.horizon("M5").support.price == snapshot.horizon("M5").support.price - 7000
    assert all(p.reference_epic == epic for p in ctrl.contract_plans[epic])
    assert not ctrl.plans and not ctrl.assisted
    cards, drafts = _contract_cards(ctrl, market, plan.reference_epic, terms, plan, when, False)
    assert not drafts and "1040" in dict(cards)[epic] and "8040" not in dict(cards)[epic]
    assert app


def test_card_reports_both_latched_trigger_and_zone_distance():
    plan, snapshot = _scenario()
    bid = plan.zone_high + 1
    moved = replace(snapshot, quote=replace(snapshot.quote, bid=bid, ask=bid + 1))
    paused = update_market_plan(plan, moved)
    text = "\n".join(_scenario_lines(paused, moved, moved.as_of_utc, False))
    assert "écart 1,00" in text and "clôture M1" in text and "confirmé" in text
    assert "ASK → BID" in text and "H1" in text and "M15" in text
    assert "en zone inconnu" in "\n".join(
        _scenario_lines(paused, moved, moved.as_of_utc + timedelta(minutes=1), False)
    )
