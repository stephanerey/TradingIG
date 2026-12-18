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
    MarketPlanSource,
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
from trading_ig_assistant.services.openai_web_research import WebResearchResult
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
    if change != "generation":
        assert controller.late_report.analysis.summary == "Analyse reçue"
        assert controller.late_report.status == "late"
        assert controller.late_report.analysis.priority_market is None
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

def test_invalidation_then_return_between_dispatch_and_reply_is_terminal(workspace):
    new, now, _, unblock = workspace
    dispatched = Event()

    def analyzer(dossier, **kwargs):
        dispatched.set()
        assert unblock.wait(3)
        return _analysis(dossier, **kwargs)

    controller = new(analyzer)
    original = controller.plans[_FRANCE][0]
    controller.analyze_now()
    _wait(dispatched.is_set)
    for bid in (original.invalidation - 1, (original.zone_low + original.zone_high) / 2):
        now[0] += timedelta(seconds=1)
        controller.ingest_quote(Quote(
            _FRANCE_EPIC, float(bid), float(bid + Decimal("0.01")), market_state="TRADEABLE",
            timestamp_ms=int(now[0].timestamp() * 1_000),
        ))
    unblock.set()
    _wait(lambda: controller.analysis is not None)
    assert "STRUCTURE_INVALIDATED" in controller.refusals[_FRANCE]
    assert controller.analysis.priority_market is None
    assert not controller.assisted[_FRANCE]
    now[0] += timedelta(seconds=1)
    controller.ingest_quote(_quote(now[0]))
    assert not controller.assisted[_FRANCE]

def test_reuse_recent_web_context_only_if_compatible_and_no_paid_search_on_price(workspace):
    new, now, journal, _ = workspace
    phases = []
    dates = []

    def analyzer(dossier, **kwargs):
        if kwargs["research"] is None:
            phases.append("web")
            kwargs["on_research"](WebResearchResult(
                "common", kwargs["model"], "Annonce sourcée",
                (("https://www.federalreserve.gov/report", "Résumé du communiqué"),),
            ))
            kwargs["on_dispatch"]("plans_web")
        else:
            assert kwargs["research"].summary == "Annonce sourcée"
            dates.append(dossier["reused_research_at_utc"])
        kwargs["on_dispatch"]("plans_structured")
        phases.append("structured")
        return _analysis(dossier, **kwargs)

    controller = new(analyzer, automatic=True, allowance=10)
    controller._tick()
    _wait(lambda: controller.analysis is not None)
    due = controller.next_automatic
    for _i in range(5):
        now[0] += timedelta(seconds=1)
        controller.ingest_quote(_quote(now[0]))
        controller._tick()
    assert phases == ["web", "structured"] and controller.next_automatic == due
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    assert phases == ["web", "structured", "structured"] and dates == [_NOW.isoformat()]
    controller.set_watch(_watch("tariff", "New tariff announced", now[0]))
    assert controller.last_report.status == "invalidated"
    assert controller.last_report.analysis.priority_market is None
    now[0] += timedelta(seconds=2)
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    assert phases[-2:] == ["web", "structured"]
    assert len(_recorded(journal, "market_watch_openai_reservation")) == 2


def test_stale_priority_and_history_no_alert_or_entry_even_after_restart(workspace):
    new, now, journal, _ = workspace

    def analyzer(dossier, **kwargs):
        assert dossier["missing_related"] == ["rates", "dollar_index", "eur_usd"]
        assert not any(dossier["related"].values())
        return replace(
            _analysis(dossier, **kwargs),
            sources=(MarketPlanSource("source", "Communiqué", "https://www.bea.gov/report"),),
        )

    controller = new(analyzer)
    now[0] += timedelta(seconds=10)
    controller.analyze_now()
    _wait(lambda: controller.analysis is not None)
    assert controller.last_report.status == "ready"
    assert controller.last_report.analysis.priority_market == _FRANCE.value
    assert controller.last_report.received_at_utc == now[0]
    assert controller.fact_limits == ("rates", "dollar_index", "eur_usd")
    local = controller.assisted[_FRANCE][0]
    assert local.entry_until_utc < controller.last_report.expires_at_utc
    now[0] = local.entry_until_utc
    controller._tick()
    assert controller.last_report.analysis.priority_market is None
    assert controller.assisted[_FRANCE][0].decision is MarketPlanDecision.DISCARDED
    now[0] = controller.last_report.expires_at_utc
    _flush(controller)
    assert controller.last_report.status == "expired"
    assert controller.analysis is None and not controller.assisted
    assert len(_recorded(journal, "market_plan_analysis")) == 1
    second = new(analyzer)
    assert second.last_report.status == "expired"
    assert second.last_report.analysis.sources[0].title == "Communiqué"
    assert second.last_report.analysis.priority_market is None
    assert second.last_report.analysis.plans[0].narrative == "Analyse reçue"
    assert second.analysis is None and not any(second.assisted.values())
    assert second.last_success is None


@pytest.mark.parametrize("reason", ["TIMEOUT", "OUTPUT_LIMIT"])
def test_failed_auto_request_keeps_reason_and_never_chases_quotes_with_paid_retries(
    workspace, reason,
):
    new, now, journal, _ = workspace
    sent = []

    def failure(dossier, **kwargs):
        kwargs["on_dispatch"]("plans_web")
        sent.append(now[0])
        raise OpenAIContextProviderError("fixture", reason_code=reason)

    controller = new(failure, automatic=True, allowance=10)
    controller._tick()
    _wait(lambda: reason in controller.analysis_status)
    assert controller.next_automatic == (_NOW + timedelta(days=1)).replace(hour=0)
    for _ in range(6):
        now[0] += timedelta(minutes=6)
        controller.ingest_quote(_quote(now[0]))
        _flush(controller)
    assert len(sent) == 1
    assert reason in controller.analysis_status
    assert _recorded(journal, "market_plan_cycle")[0].payload["failure_code"] == reason
    assert len(_recorded(journal, "market_watch_openai_reservation_released")) == 1
    assert controller._allowance.remaining == 9
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    assert len(sent) == 2
    assert controller._allowance.remaining == 9


def test_actual_late_transport_callback_never_rolls_back_last_valid_report(workspace):
    new, now, journal, _ = workspace

    def analyzer(dossier, **kwargs):
        if now[0] == _NOW:
            return _analysis(dossier, **kwargs)
        kwargs["on_late"](_analysis(dossier, label="Réponse tardive", **kwargs))
        raise OpenAIContextProviderError("fixture", reason_code="TIMEOUT")

    controller = new(analyzer)
    controller.analyze_now()
    _wait(lambda: controller.analysis is not None)
    now[0] += timedelta(seconds=90)
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    _flush(controller)
    assert "TIMEOUT" in controller.analysis_status
    assert controller.late_report.status == "late"
    assert controller.late_report.analysis.priority_market is None
    assert controller.late_report.analysis.summary == "Réponse tardive"
    assert controller.last_report.analysis.summary == "Analyse reçue"
    assert len(_recorded(journal, "market_plan_analysis")) == 2
    history = new(analyzer)
    assert history.last_report.status == "historical"
    assert history.last_report.analysis.summary == "Analyse reçue"
    assert history.late_report.analysis.summary == "Réponse tardive"
    assert history.analysis is None and not any(history.assisted.values())

def test_midnight_utc_between_phases_cannot_debit_or_suspend_tomorrow(workspace):
    new, now, journal, _ = workspace
    now[0] = _NOW.replace(hour=23, minute=59, second=30)
    calls = []

    def analyzer(dossier, **kwargs):
        calls.append(now[0])
        assert kwargs["request_allowed"]()
        kwargs["on_dispatch"]("plans_web")
        now[0] += timedelta(seconds=40)
        assert not kwargs["request_allowed"]()
        raise OpenAIContextProviderError("fixture", reason_code="AI_PLAN_CANCELLED")

    controller = new(analyzer, automatic=True, allowance=2)
    controller._tick()
    _wait(lambda: controller.can_analyze)
    _flush(controller)
    assert len(calls) == 1
    assert controller._allowance.remaining == 2
    assert controller.next_automatic == calls[0] + timedelta(minutes=5)
    assert controller._automatic_pause is None
    assert len(_recorded(journal, "market_watch_openai_reservation_released")) == 1


def test_manual_success_prevents_immediate_automatic_duplicate_and_reports_fx_limits(workspace):
    new, now, journal, _ = workspace
    calls = []

    def analyzer(dossier, **kwargs):
        calls.append(dossier)
        return _analysis(dossier, **kwargs)

    controller = new(analyzer, automatic=True, allowance=10)
    controller.ingest_quote(Quote(
        "CS.D.EURUSD.CEF.IP", 1.02, 1.03, timestamp_ms=int(now[0].timestamp() * 1_000),
    ))
    controller.analyze_now()
    _wait(lambda: controller.can_analyze)
    now[0] += timedelta(seconds=2)
    controller.ingest_quote(_quote(now[0]))
    _flush(controller)
    assert len(calls) == 1
    assert not _recorded(journal, "market_watch_openai_reservation")
    assert calls[0]["related"]["eur_usd"]["bid"] == "1.02"
    assert calls[0]["related"]["dollar_index"] is None
    assert calls[0]["related"]["rates"] is None
    assert controller.fact_limits == ("rates", "dollar_index")
    assert controller.next_automatic == controller.last_report.expires_at_utc
