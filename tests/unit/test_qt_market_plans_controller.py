from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Event
from time import monotonic

import pytest
from PyQt5 import QtTest, QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import IGManualDemoAdapter
from trading_ig_assistant.adapters.ig_rest import IGRestAdapter
from trading_ig_assistant.adapters.openai_market_context import OpenAIContextProviderError
from trading_ig_assistant.adapters.openai_market_plans import (
    MARKET_PLANS_PROMPT_VERSION,
    MarketPlanAnalysis,
    MarketPlansAnalysis,
    MarketPlanScenario,
)
from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.market_data import Candle, Quote
from trading_ig_assistant.domain.market_plans import MarketPlanDecision
from trading_ig_assistant.domain.market_watch import MarketWatchSnapshot, WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    TradingMode,
    TradingPreferences,
)
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.paper_broker import PaperBroker

_NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
_FRANCE = CanonicalUnderlyingId.FRANCE_40
_GOLD = CanonicalUnderlyingId.SPOT_GOLD
_FRANCE_EPIC = "IX.D.CAC.IMF.IP"
_ACCOUNT = "ADVISORY-ONLY-FIXTURE"


class _CandleArchive:
    def __init__(self) -> None:
        start = _NOW - timedelta(hours=4)
        candles = []
        for index in range(240):
            price = Decimal(100) + Decimal(index % 40) / 10
            candles.append(Candle(
                start + timedelta(minutes=index), price, price + Decimal("0.15"),
                price - Decimal("0.15"), price + Decimal("0.05"),
            ))
        self.candles = tuple(candles)

    def load_latest(self, scope, *, limit):
        return self.candles[-limit:] if scope.source_epic == _FRANCE_EPIC else ()


def _header(at=_NOW, *, generation=1, mode=TradingMode.READ_ONLY):
    return AccountHeaderVM(
        generation_id=generation, account_id=_ACCOUNT, ig_environment="demo",
        product_account_type="BARRIER", execution_mode=mode.value,
        equity=None, available_funds=None, day_pnl=None, week_pnl=None, month_pnl=None,
        open_positions_count=None, ig_rest_status="connected", ig_stream_status="live",
        ai_status="configured", generated_at_utc=at,
    )


def _quote(at: datetime) -> Quote:
    return Quote(_FRANCE_EPIC, 100.1, 100.2, market_state="TRADEABLE",
                 timestamp_ms=int(at.timestamp() * 1_000))


def _wait(condition) -> None:
    deadline = monotonic() + 3
    while not condition() and monotonic() < deadline:
        QtTest.QTest.qWait(5)
    assert condition()


def _analysis(dossier, *, model, label="Analyse reçue", **_kwargs) -> MarketPlansAnalysis:
    plans = []
    for row in dossier["markets"]:
        plan = next((item for item in row["plans"] if item["zone_ref"]), None)
        scenario = MarketPlanScenario(
            decision="CONDITIONAL" if plan else "WAIT",
            bias=("LONG" if plan["side"] == "buy" else "SHORT") if plan else "UNKNOWN",
            scenario="Réexaminer le retour en zone",
            trigger_basis=row["price_basis"] if plan else None,
            trigger_operator="ENTER_ZONE" if plan else None, trigger_ref=None,
            zone_ref=plan["zone_ref"] if plan else None,
            invalidation_ref=f"{plan['id']}:invalidation" if plan else None,
            target_ref=f"{plan['id']}:target" if plan else None,
            horizon_minutes=30, review_when=("A la prochaine cotation",),
            counter_case="Structure invalidée", fact=None, source_ids=(), contract_id=None,
        )
        plans.append(MarketPlanAnalysis(row["market"], label, (scenario,)))
    return MarketPlansAnalysis(model, MARKET_PLANS_PROMPT_VERSION, label, _FRANCE.value,
                               tuple(plans), ())


@pytest.fixture
def workspace(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store = SQLiteStore(tmp_path / "advisory-test.sqlite")
    store.initialize()
    journal = JournalEventRepository(store)
    controllers = []
    now = [_NOW]
    unblock = Event()

    def new(analyzer, *, allowance=2, automatic=False):
        preferences = TradingPreferences(
            ai_daily_limit=allowance, market_plans_automatic=automatic,
        ).with_account("demo", _ACCOUNT, AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",),
        ))
        controller = MarketPlansController(
            AppConfig(trading_preferences=preferences), _CandleArchive(), journal,
            key_reader=lambda: "test-key-not-real", now=lambda: now[0], analyzer=analyzer,
        )
        controllers.append(controller)
        controller._timer.stop()
        controller.set_session(_header(mode=TradingMode.AUTOMATIC))
        controller.ingest_quote(_quote(now[0]))
        controller._tick()
        _wait(lambda: len(controller.snapshots) == len(CanonicalUnderlyingId))
        return controller

    yield new, now, journal, unblock

    unblock.set()
    for controller in controllers:
        _wait(controller.close)
    app.processEvents()


def _recorded(journal, event_type):
    return [event for event in journal.list_events() if event.event_type == event_type]


def _flush(controller) -> None:
    # A previous archive write may predate the reply. The fixture has stopped the timer,
    # so wait for that write before driving the tick which takes the new pending batch.
    _wait(lambda: controller._archive is None)
    controller._tick()
    _wait(lambda: controller._archive is None)


def test_automatic_account_and_analysis_have_no_broker_mutations(workspace, monkeypatch):
    new, _now, journal, unblock = workspace
    calls = []
    mutations = []

    def forbidden(*_args, **_kwargs):
        mutations.append(True)
        pytest.fail("Consultative analysis reached a broker mutation")

    for owner, names in (
        (IGManualDemoAdapter, ("open_position", "create_working_order", "update_working_order",
                               "close_position")),
        (IGRestAdapter, ("create_otc_position", "update_position", "close_position")),
        (PaperBroker, ("submit", "move_stop", "close")),
    ):
        for name in names:
            monkeypatch.setattr(owner, name, forbidden)

    def analyzer(dossier, **kwargs):
        calls.append(dossier)
        kwargs["on_dispatch"]("plans_web")
        kwargs["on_dispatch"]("plans_structured")
        assert unblock.wait(3)
        return _analysis(dossier, **kwargs)

    controller = new(analyzer, automatic=True)
    assert controller.plans[_FRANCE]
    assert controller.plans[_GOLD]
    controller._tick()
    _wait(lambda: len(calls) == 1)
    controller.analyze_now()
    controller.analyze_now()
    controller._tick()
    assert len(calls) == 1 and not controller.can_analyze
    unblock.set()
    _wait(lambda: controller.analysis is not None)
    _flush(controller)

    assert len(calls) == 1
    dossier = calls[0]
    assert _ACCOUNT not in repr(dossier)
    assert {row["market"] for row in dossier["markets"]} == set(CanonicalUnderlyingId)
    assert len(_recorded(journal, "market_watch_openai_reservation")) == 2
    assert not mutations
    assert controller.analysis.plans
    assert controller.assisted[_FRANCE]


@pytest.mark.parametrize("change", ["generation", "elapsed", "material"])
def test_stale_research_is_archived_without_replacing_current_technical_plans(workspace, change):
    new, now, journal, unblock = workspace
    started = Event()

    def analyzer(dossier, **kwargs):
        started.set()
        assert unblock.wait(3)
        return _analysis(dossier, **kwargs)

    controller = new(analyzer)
    controller.analyze_now()
    _wait(started.is_set)
    if change == "generation":
        controller.set_session(_header(generation=2))
        controller._tick()
        _wait(lambda: _FRANCE in controller.snapshots)
    elif change == "material":
        now[0] += timedelta(seconds=1)
        controller.set_watch(_watch("tariff", "New tariff announced", now[0]))
    else:
        now[0] += timedelta(minutes=3)
    unblock.set()
    _wait(lambda: controller._research is None)
    _flush(controller)

    (result,) = _recorded(journal, "market_plan_analysis")
    assert result.payload["status"] == "late"
    assert controller.analysis is None and not any(controller.assisted.values())
    assert controller.last_success is None
    assert controller.plans[_FRANCE]
    if change == "material":
        assert "Information récente" in controller.status


@pytest.mark.parametrize("limit", [0, 1, 2, 10])
def test_provider_failure_allows_immediate_manual_retry_with_technical_fiches(workspace, limit):
    new, now, journal, _unblock = workspace
    requests = []

    def analyzer(dossier, **kwargs):
        requests.append(dossier)
        raise OpenAIContextProviderError("fixture", reason_code="FIXTURE_FAILED")

    controller = new(analyzer, allowance=limit)
    due = controller._next_automatic
    controller.analyze_now()
    _wait(lambda: "FIXTURE_FAILED" in controller.status)
    assert controller.analysis is None and controller.plans[_FRANCE]
    assert "WATCH_CALM" != controller.snapshots[_FRANCE].context_reason

    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    _flush(controller)
    assert controller.analysis is None and controller.plans[_FRANCE]
    assert len(requests) == 2 and controller._next_automatic == due
    assert not _recorded(journal, "market_watch_openai_reservation")
    assert [e.payload["origin"] for e in _recorded(journal, "market_plan_cycle")] == [
        "manual", "manual",
    ]


@pytest.mark.parametrize("limit", [0, 1])
def test_automatic_cap_does_not_prevent_click(workspace, limit):
    new, _, journal, _ = workspace
    controller = new(_analysis, allowance=limit, automatic=True)
    controller._tick()
    assert controller._research is None
    controller.analyze_now()
    controller.analyze_now()
    _wait(lambda: controller.analysis is not None)
    _flush(controller)
    assert len(_recorded(journal, "market_plan_cycle")) == 1
    assert not _recorded(journal, "market_watch_openai_reservation")


def test_ai_hypothesis_waits_for_a_quote_after_the_response_timestamp(workspace):
    new, now, _journal, _unblock = workspace
    controller = new(_analysis)
    local = next(plan for plan in controller.plans[_FRANCE] if plan.zone_low is not None)
    middle = (local.zone_low + local.zone_high) / 2
    quote = Quote(_FRANCE_EPIC, float(middle), float(middle + Decimal("0.01")),
                  market_state="TRADEABLE", timestamp_ms=int(now[0].timestamp() * 1_000))
    controller.ingest_quote(quote)
    controller.analyze_now()
    _wait(lambda: controller.analysis is not None)

    (before,) = controller.assisted[_FRANCE]
    assert before.created_at_utc == controller.snapshots[_FRANCE].quote.received_at_utc
    assert before.decision in (MarketPlanDecision.CONDITIONAL, MarketPlanDecision.WAIT)
    assert not before.trigger_confirmed
    controller.ingest_quote(quote)
    (same_time,) = controller.assisted[_FRANCE]
    assert not same_time.trigger_confirmed

    now[0] += timedelta(seconds=1)
    controller.ingest_quote(Quote(
        quote.epic, quote.bid, quote.offer, market_state=quote.market_state,
        timestamp_ms=int(now[0].timestamp() * 1_000),
    ))
    (triggered,) = controller.assisted[_FRANCE]
    assert triggered.plan_id == before.plan_id
    assert triggered.trigger_confirmed
    assert triggered.decision in (MarketPlanDecision.ACTIVE, MarketPlanDecision.REJECT_AT_PRICE)


def _watch(item_id, title, observed):
    item = WatchItem(
        item_id, title, "Source fictive", "https://facts.example/report",
        ContextCategory.GEOPOLITICAL, observed, published_at_utc=observed, markets=(_FRANCE,),
    )
    return MarketWatchSnapshot(True, False, False, (item,), ())


def test_material_news_and_denial_retire_own_hypothesis_but_ordinary_news_do_not(workspace):
    new, now, journal, _unblock = workspace
    controller = new(_analysis, allowance=6)
    controller.analyze_now()
    _wait(lambda: controller.analysis is not None)
    assert controller.assisted[_FRANCE]

    controller.set_watch(_watch("routine", "Publication ordinaire du Conseil", now[0]))
    assert controller.analysis is not None and controller.assisted[_FRANCE]

    now[0] += timedelta(seconds=1)
    announcement = _watch("tariff", "New tariff announced", now[0])
    controller.set_watch(announcement)
    assert controller.analysis is None and not controller.assisted
    assert controller.plans[_FRANCE]
    _flush(controller)
    assert any(event.payload["outcome"] == "MATERIAL_CONTEXT_CHANGED"
               for event in _recorded(journal, "market_plan_outcome"))

    now[0] += timedelta(minutes=6)
    controller.ingest_quote(_quote(now[0]))
    controller.analyze_now()
    _wait(lambda: controller.analysis is not None)
    assert controller.assisted[_FRANCE]
    now[0] += timedelta(seconds=1)
    corrected = replace(
        announcement.events[0], title="Ministry denies tariff report",
        observed_at_utc=now[0], updated_at_utc=now[0], evidence_received_at_utc=now[0],
    )
    controller.set_watch(replace(announcement, events=(corrected,)))
    assert controller.analysis is None and not controller.assisted
    _flush(controller)
    assert len([event for event in _recorded(journal, "market_plan_outcome")
                if event.payload["outcome"] == "MATERIAL_CONTEXT_CHANGED"]) == 2


def test_obsolete_provider_failure_does_not_replace_material_update_status(workspace):
    new, now, _journal, unblock = workspace
    started = Event()

    def analyzer(_dossier, **_kwargs):
        started.set()
        assert unblock.wait(3)
        raise OpenAIContextProviderError("fixture", reason_code="FIXTURE_FAILED")

    controller = new(analyzer)
    controller.analyze_now()
    _wait(started.is_set)
    now[0] += timedelta(seconds=1)
    controller.set_watch(_watch("tariff", "New tariff announced", now[0]))
    unblock.set()
    _wait(lambda: controller._research is None)

    assert "Information récente" in controller.status
    assert controller.analysis is None and controller.plans[_FRANCE]


@pytest.mark.parametrize("limit,age", [(2, 30), (3, 30), (2, 400)])
def test_automatic_watch_usage_does_not_consume_or_delay_manual_click(workspace, limit, age):
    from trading_ig_assistant.services.market_news_automation import AutomaticMarketNewsBudget

    new, now, journal, _ = workspace
    budget = AutomaticMarketNewsBudget(journal)
    budget.reserve_analysis("watch", max_requests_per_day=limit, now_utc=now[0]-timedelta(
        seconds=age), request_count=2 if limit == 2 else 1)
    original = budget.status(max_requests_per_day=limit, now_utc=now[0])
    controller = new(_analysis, allowance=limit, automatic=True)
    due = controller._next_automatic
    controller.analyze_now()
    _wait(lambda: controller.analysis is not None)
    assert controller.can_analyze and controller._next_automatic == due
    assert controller._last_request is None
    assert budget.status(max_requests_per_day=limit, now_utc=now[0]) == original


def test_manual_click_before_bars_does_not_change_origin(workspace):
    new, _, journal, _ = workspace
    calls = []

    def analyze(dossier, **kwargs):
        calls.append(kwargs["origin"])
        return _analysis(dossier, **kwargs)

    controller = new(analyze, allowance=0, automatic=True)
    controller.set_session(_header(generation=2))
    controller.analyze_now()
    controller.analyze_now()
    controller._tick()
    _wait(lambda: bool(controller.snapshots))
    controller._tick()
    _wait(lambda: controller.analysis is not None)
    assert calls == ["manual"]
    assert not _recorded(journal, "market_watch_openai_reservation")
