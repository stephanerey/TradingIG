"""Synthetic feed, real SQLite, Qt signals, both Responses phases and ticket qualification."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

from PyQt5 import QtWidgets
from test_market_plans_cycle import AT, Replay, wait_until, waiting_analysis

from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.account import AccountHeaderVM
from trading_ig_assistant.app.projections.catalogue import (
    CatalogueVM,
    merge_live_quote,
)
from trading_ig_assistant.app.projections.common import Amount, Availability, DataProvenance
from trading_ig_assistant.app.qt_catalogue_controller import _merge_followed_details
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.instruments import Account, MarketDetails
from trading_ig_assistant.domain.market_data import ChartCandleUpdate, ChartPriceBasis, Quote
from trading_ig_assistant.domain.market_watch import WatchItem, WatchResult, WatchSource
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.domain.trading_preferences import PlanCostEstimate
from trading_ig_assistant.services.candle_history_service import CandleHistoryService
from trading_ig_assistant.services.market_navigation_catalog_service import (
    IGProductMarketBindingRegistry,
)
from trading_ig_assistant.services.market_watch_service import MarketWatchService
from trading_ig_assistant.services.multi_market_session_candle_service import (
    MultiMarketSessionCandleService,
)
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager

START = AT.replace(minute=40)


def _collect(cycle):
    def offline(_):
        raise ConnectionError("simulated failure")

    def fomc(now):
        return WatchResult((WatchItem(
            "calendar", "FOMC Meeting", "Fixture Fed",
            "https://www.federalreserve.gov/newsevents/calendar.htm",
            ContextCategory.CENTRAL_BANK, now, scheduled_at_utc=now + timedelta(hours=4),
            tags=("us", "fomc"),
        ),))

    def energy(now):
        # This timetable is a synthetic receipt. The installed EIA news feed alone
        # does not provide complete calendar coverage.
        return WatchResult((WatchItem(
            "energy-calendar", "Weekly Petroleum Status Report", "Fixture EIA",
            "https://www.eia.gov/petroleum/supply/weekly/",
            ContextCategory.ENERGY, now, scheduled_at_utc=now + timedelta(hours=4),
        ),))

    feeds = (
        WatchSource("fixture-eia-schedule", "EIA test", "calendar", 3600, energy),
        WatchSource("ecb-press-rss", "BCE", "official", 180, offline),
        WatchSource("fed-fomc-calendar", "Fed", "calendar", 3600, fomc),
        WatchSource("eurostat-release-calendar", "Eurostat", "calendar", 3600,
                    lambda _: WatchResult(())),
        *(WatchSource(source, source, "official", 180, lambda _: WatchResult(())) for source in (
            "federal-reserve-monetary-rss", "eurostat-euro-indicators-atom", "eia-today-in-energy",
        )),
    )
    watch = MarketWatchService(feeds, cycle.journal, now=cycle.now)
    watch.collect(discovery_enabled=False, cancelled=lambda: False)
    return watch


def _watch(service, *, include_oil=True):
    snap = service.snapshot(running=True, busy=False, discovery_enabled=False)
    assert snap.events and any(src.status == "unavailable" for src in snap.sources)
    if include_oil:
        return snap
    # Loss of the only oil timetable. Do not grant the feed blanket coverage.
    def retained(items):
        return tuple(i for i in items if i.category != ContextCategory.ENERGY)
    return replace(snap, events=retained(snap.events),
                   calendar_evidence=retained(snap.calendar_evidence))


def _instrument(epic, kind):
    return {
        "instrument": {
            "epic": epic, "type": kind, "expiry": "-",
            "unit": "CONTRACTS", "currencies": [{"code": "EUR"}], "lotSize": 1,
            "contractSize": "1", "onePipMeans": "1 Point", "valueOfOnePip": "1",
            "forceOpenAllowed": True, "stopsLimitsAllowed": True,
        },
        "snapshot": {
            "marketStatus": "TRADEABLE", "delayTime": 0, "bid": 8000,
            "offer": 8001, "scalingFactor": 1, "decimalPlacesFactor": 2,
        },
        "dealingRules": {
            "marketOrderPreference": "AVAILABLE_DEFAULT_OFF",
            "minDealSize": {"unit": "POINTS", "value": 1},
            "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": 4},
            "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 75},
        },
    }


def _configure(cycle):
    controller = cycle.controller
    now = cycle.now()
    provenance = DataProvenance("fixture", now, now, "demo", Availability.READY)
    funds = Amount(D(10000), "EUR", provenance)
    cycle.window._on_account_header(AccountHeaderVM(
        1, "OFFLINE", "demo", "CFD", "read_only", funds,
        funds, None, None, None, 0, "connected", "live", "configured", now,
        account_balance=funds, account_profit_loss=Amount(D(0), "EUR", provenance),
    ))
    cycle.window.account_header.set_accounts((Account("OFFLINE", "Fictif", "CFD"),), "OFFLINE")
    references = dict(controller.references)
    config = controller.config
    config.trading_preferences = replace(
        config.trading_preferences,
        plan_estimates=tuple((m, PlanCostEstimate(D("0.10"), D("0.25"))) for m in references),
    )
    controller.set_preferences()
    controller.set_followed(tuple(reversed(references.values())))
    details = {}
    for epic in references.values():
        kind = "COMMODITIES" if epic.startswith(("CS.", "CC.")) else "INDICES"
        details[epic] = MarketDetails(epic, "Synthetic", _instrument(epic, kind))
    job = SimpleNamespace(
        generation=1, received_at=now, summaries=(), details=details,
        connection=SimpleNamespace(
            adapter=None, environment=IGEnvironment.DEMO, current_account_id="OFFLINE",
        ),
    )
    cycle.window._on_catalogue(_merge_followed_details(
        CatalogueVM(1, None, (), Availability.READY, now), job,
    ))
    controller.set_reference_coverage({e: ("demandé", "demandé") for e in references.values()})
    return references


def _push(service, epic, minute, ohlc):
    raw = {f"{side}_{key}": str(v + shift)
           for side, shift in (("BID", 0), ("OFR", 1))
           for key, v in zip(("OPEN", "HIGH", "LOW", "CLOSE"), ohlc, strict=True)}
    update = ChartCandleUpdate(
        epic, "1MINUTE", int(minute.timestamp() * 1000), end_of_candle=True, raw=raw,
    )
    service.ingest_m1_update(
        environment=IGEnvironment.DEMO, account_id="OFFLINE", resolution_seconds=60,
        price_basis=ChartPriceBasis.BID, chart_update=update,
    )
    return update


def _price(cycle, epic, bid, spread=1):
    quote = Quote(
        epic, float(bid), float(bid + spread), timestamp_ms=int(cycle.now().timestamp() * 1000),
        market_state="TRADEABLE", raw={"DELAY": "0"},
    )
    cycle.controller.ingest_quote(quote)
    snapshot = merge_live_quote(
        cycle.window.router._catalogue_snapshot, quote=quote, received_at_utc=cycle.now(),
    )
    assert snapshot is not None
    cycle.window._on_catalogue(snapshot)


def _recommend(rows, signs):
    # Only the model's wire response is simulated. Never supply levels or an active plan.
    reply = waiting_analysis(rows)
    reply["summary"] = "Surveiller en premier le retest du marché prioritaire."
    reply["priority_market"] = rows[0]["market"]
    for row, item in zip(rows, reply["plans"], strict=True):
        buy = signs[row["market"]] > 0
        level = next(p for p in row["plans"] if p["side"] == ("buy" if buy else "sell"))
        item["narrative"] = "Impulsion puis retour attendu vers la zone."
        item["scenarios"] = [dict(
            item["scenarios"][0], decision="CONDITIONAL", bias="LONG" if buy else "SHORT",
            trigger_basis="BID", trigger_operator="ENTER_ZONE", zone_ref=level["zone_ref"],
            invalidation_ref=level["id"] + ":invalidation", target_ref=level["id"] + ":target",
            scenario="Attendre le retour dans la zone", counter_case="Cassure de la zone",
            fact="Fait synthétique", source_ids=["web_1"], contract_id=row["reference_epic"],
        )]
    return reply


def test_five_fresh_markets_and_five_abstentions_from_raw_chart_ticks(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    proof = Path(os.environ["TRADINGIG_PROOF_DIR"]) if os.getenv("TRADINGIG_PROOF_DIR") else None
    if proof:
        proof.mkdir(exist_ok=True, parents=True)
        ThemeManager().apply(app)
    cycle = Replay(tmp_path / "five.sqlite", elapsed=-120, desktop=True)
    cycle.web_seconds, cycle.synthesis_seconds = 2, 1
    controller = cycle.controller
    try:
        references = _configure(cycle)
        feeds = _collect(cycle)
        controller.set_watch(_watch(feeds))
        assert len(references) == 5
        signs = {market.value: (-1 if i % 2 else 1) for i, market in enumerate(references)}
        cycle.analysis = lambda rows: _recommend(rows, signs)
        service = MultiMarketSessionCandleService(
            IGProductMarketBindingRegistry(controller.config.product_market_bindings),
            reference_epics=tuple(references.values()),
            candle_history_service=CandleHistoryService(
                market_candle_repository=cycle.candles, now_provider=cycle.now,
                cache_root_provider=lambda: tmp_path,
            ),
        )
        for market, epic in references.items():
            sign = signs[market.value]
            for i in range(245):
                value = D(8000 if sign == 1 else 8050) + sign * (i % 40 if i < 240 else i - 200)
                close = value + sign * D("0.5")
                update = _push(service, epic, START + timedelta(minutes=i - 245),
                               (value, value + D("1.5"), value - D("1.5"), close))
                cycle.window.router.apply_chart_update(update)
            _price(cycle, epic, close)
        cycle.start()
        assert all(len(s.horizon("M1").candles) == 245 for s in controller.snapshots.values())
        cycle.click()
        assert controller.analysis, controller.status
        assert all(len(controller.assisted[m]) == 1 for m in references), controller.refusals
        assert len(cycle.calls) == 2
        data = json.loads(cycle.packets[-1]["input"])["dossier"]
        assert len(data["markets"]) == 5
        assert any(row["source_health"].get("failed") for row in data["markets"])
        assert any(entry["title"] == "FOMC Meeting" for entry in data["sources"])
        for row in data["markets"]:
            assert len(row["horizons"]) == 4 and all(h["bars_utc_ohlc"] for h in row["horizons"])
            assert row["contracts"] and row["quote"]["fresh"]
        trace = {
            "fixture": "Offline synthetic EUR contracts, controlled clock and calendar",
            "web": cycle.packets[0]["input"], "dossier": data,
            "model_fixture": _recommend(data["markets"], signs),
            "priority": cycle.panel.priority.text(), "results": {},
        }
        for market in references:
            idea, = controller.assisted[market]
            assert idea.reason == "AWAIT_NEW_QUOTE"
            source = next(p for p in controller.plans[market] if p.side is idea.side)
            assert idea.expires_at_utc == idea.entry_until_utc == source.entry_until_utc
            assert idea.entry_until_utc - idea.created_at_utc == timedelta(minutes=14, seconds=57)
            assert not controller.simulation(idea, controller.terms()[market]).ticket
        cycle.elapsed = -60
        controller.set_watch(_watch(feeds))
        bids = {}
        for market, epic in references.items():
            bar = ("8044.5", "8045", "8040", "8040.6") if signs[market.value] == 1 else (
                "8005.5", "8010", "8005", "8009.4",
            )
            cycle.window.router.apply_chart_update(_push(service, epic, START, tuple(map(D, bar))))
            bids[market] = D(bar[-1])
            _price(cycle, epic, bids[market])
        controller._tick()
        wait_until(lambda: controller._archive is None)
        controller._publish()
        panel = cycle.panel
        assert len(panel.rows) == 5
        assert panel.integrated
        assert panel.alerts_page.active
        for market, epic in references.items():
            assert cycle.window.daily.open_market(market.value)
            record = panel.row_for(market.value)
            assert record.simulated_epic == epic
            idea, = controller.assisted[market]
            receipts = [e.payload for e in controller.receipts[market]
                        if e.payload["plan_id"] == idea.plan_id]
            assert len(receipts) == 1 and receipts[0]["draft"]["gain"]
            assert receipts[0]["reason"] == "SIMULATION_READY"
            assert record.alert_active and record.name in panel.alert.text()
            assert all(other.name not in panel.alert.text() for other in panel.rows
                       if other.market != market.value)
            assert "Ticket simulé" in panel.detail.toPlainText(), panel.detail.toPlainText()
            assert "Simulation uniquement" in panel.detail.toPlainText()
        cycle.window.set_locale("en_US")
        assert "Simulated ticket" in panel.detail.toPlainText()
        cycle.window.set_locale("fr_FR")
        for market, epic in references.items():
            idea, = controller.assisted[market]
            assert idea.origin == "ai" and idea.trigger_confirmed, idea
            result = controller.simulation(idea, controller.terms()[market])
            assert result.ticket and result.risk.approved, result
            assert result.ticket.intent.account.environment == "paper"
            assert result.ticket.intent.product_id == epic and result.ticket.spread_cost == 1
            trace["results"][market.value] = {
                "utc": cycle.now(), "epic": epic, "bars": {
                    h.timeframe: len(h.candles) for h in controller.snapshots[market].horizons
                }, "after_response": "AWAIT_NEW_QUOTE", "retest": idea.reason,
                "side": idea.side.value, "plan": idea.plan_id, "version": idea.revision,
                "commission_source": result.assessment.terms.commission_source,
                "entry_until": idea.entry_until_utc, "thesis_until": idea.expires_at_utc,
                "status": result.reason, "draft": result.detail,
            }
        app.processEvents()
        if proof:
            assert panel.grab().save(str(proof / "plans-simulation.png"))
            assert cycle.window.grab().save(str(proof / "bureau.png"))
        cycle.window.router.open_page("alerts")
        app.processEvents()
        alerts = panel.alerts_page
        assert alerts.isVisible() and alerts.table.rowCount() >= 5
        gold = next(a for a in alerts.active if a.market == "SPOT_GOLD")
        alerts.table.selectRow(alerts.active.index(gold))
        if proof:
            assert alerts.grab().save(str(proof / "alertes.png"))
        alerts.open_button.click()
        app.processEvents()
        assert cycle.window.daily.selection.market == gold.market
        assert not cycle.window.daily.selection.epic
        assert cycle.window.router.current_key == "dashboard"
        assert cycle.window.daily.open_market("US_TECH_100")
        assert "Or Spot" not in panel.alert.text()
        cycle.window.router.open_page("diagnostics")
        diagnostics = cycle.window.stack.currentWidget()
        diagnostics.tabs.setCurrentIndex(4)
        app.processEvents()
        assert diagnostics.openai_activity_table.rowCount() == 2
        diagnostics.openai_activity_table.setCurrentCell(0, 0)
        assert "Plans retenus localement · 5" in diagnostics.openai_attempt_detail.text()
        assert "as_of_utc" in diagnostics.openai_request_text.toPlainText()
        assert "CONDITIONAL" in diagnostics.openai_response_text.toPlainText()
        if proof:
            assert diagnostics.grab().save(str(proof / "diagnostics.png"))
        cycle.window.router.open_page("dashboard")
        app.processEvents()
        assert panel.isVisible()
        oil = CanonicalUnderlyingId.US_CRUDE
        controller.set_watch(_watch(feeds, include_oil=False))
        _price(cycle, references[oil], bids[oil])
        absent = controller.simulation(controller.assisted[oil][0], controller.terms()[oil])
        trace["without_oil_calendar"] = absent.detail
        assert not absent.ticket and absent.reason == "EVENT_RISK"
        controller.set_watch(_watch(feeds))
        cycle.elapsed += 1
        for market, epic in references.items():
            _price(cycle, epic, bids[market], spread=20)
            idea, = controller.assisted[market]
            refused = controller.simulation(idea, controller.terms()[market])
            assert not refused.ticket and idea.decision.value == "REJECT_AT_PRICE", idea
            trace["results"][market.value]["spread_20"] = [idea.decision.value, idea.reason]
        controller._publish()
        assert not panel.alert.text()
        assert not panel.alerts_page.active
        assert panel.alerts_page.table.rowCount() >= 5
        assert "Ticket simulé" not in panel.detail.toPlainText()
        assert all("Ticket simulé" not in row.motivation for row in panel._rows)
        assert any("en panne 1" in row.detail for row in panel._rows)
        if proof:
            app.processEvents()
            assert panel.grab().save(str(proof / "plans-refus.png"))
        cycle.elapsed = 15 * 60 - 120 + 3
        controller._tick()
        wait_until(lambda: controller._archive is None)
        assert controller.analysis is None
        assert controller.last_report.status == "expired"
        assert not any(row.simulated_epic for row in panel.rows)
        assert "Historique expiré" in panel.detail.toPlainText()
        assert all(p.decision.value == "DISCARDED"
                   for ps in controller.assisted.values() for p in ps)
        assert not panel.alert.text()
        cycle.elapsed += 45 * 60
        controller._tick()
        wait_until(lambda: controller._archive is None)
        assert not controller.analysis and not any(controller.assisted.values())
        if proof:
            (proof / "five.json").write_text(
                json.dumps(trace, indent=2, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8",
            )
    finally:
        cycle.close()
        app.processEvents()


def test_daily_manual_retry_keeps_technical_readout_with_zero_auto_quota(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    proof = Path(os.environ["TRADINGIG_PROOF_DIR"]) if os.getenv("TRADINGIG_PROOF_DIR") else None
    if proof:
        proof.mkdir(exist_ok=True, parents=True)
        ThemeManager().apply(app)
    cycle = Replay(tmp_path / "offline.sqlite", desktop=True, automatic=True, limit=0)
    try:
        references = _configure(cycle)
        cycle.window.resize(1280, 1024)
        service = MultiMarketSessionCandleService(
            IGProductMarketBindingRegistry(cycle.controller.config.product_market_bindings),
            reference_epics=tuple(references.values()),
            candle_history_service=CandleHistoryService(
                market_candle_repository=cycle.candles, now_provider=cycle.now,
                cache_root_provider=lambda: tmp_path,
            ),
        )
        epic = references[CanonicalUnderlyingId.US_TECH_100]
        for minute in range(90):
            value = D(8000 + minute % 30)
            closing = value + D("0.5")
            update = _push(
                service, epic, cycle.now() + timedelta(minutes=minute - 90),
                (value, value + D("1.5"), value - D("1.5"), closing),
            )
            cycle.window.router.apply_chart_update(update)
        _price(cycle, epic, closing)
        cycle.start()
        assert cycle.window.daily.open_market("US_TECH_100")
        panel = cycle.panel
        before = panel.row_for("US_TECH_100").scenario_key
        assert before and len(panel.rows) == 5
        assert panel.row_for("US_TECH_100").bias != "—"
        cycle.fault = "web"
        cycle.click()
        assert "TIMEOUT" in panel.status.text()
        assert panel.analyze.text() == "Relancer maintenant"
        assert len(cycle.calls) == 1
        assert cycle.controller._preferences.ai_daily_limit == 0
        assert cycle.controller._preferences.market_plans_automatic
        assert panel.row_for("US_TECH_100").scenario_key == before
        assert panel.row_for("US_TECH_100").opinion == "Échec · TIMEOUT"
        assert "M5" in panel.detail.toPlainText()
        panel.more.click()
        app.processEvents()
        assert panel.status.isVisible()
        assert "Quota auto restant" in panel.status.text()
        if proof:
            assert cycle.window.grab().save(str(proof / "echec-ia.png"))
        cycle.fault = ""
        cycle.click()
        assert [row[0] for row in cycle.calls] == ["web", "web", "synthesis"]
        assert panel.row_for("US_TECH_100").opinion == "Attendre"
        assert "Portée IA 5/5" in panel.status.text()
        assert "0 plan exploitable" in panel.status.text()
        assert cycle.window.daily.selection.market == "US_TECH_100"
        assert not panel.alert.text()
    finally:
        cycle.close()
        app.processEvents()


def test_four_favourites_choose_their_own_card_without_ai_or_scanner(tmp_path):
    from trading_ig_assistant.domain.market_data import Candle
    from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    proof = Path(os.environ["TRADINGIG_PROOF_DIR"]) if os.getenv("TRADINGIG_PROOF_DIR") else None
    if proof:
        proof.mkdir(exist_ok=True, parents=True)
        ThemeManager().apply(app)
    cycle = Replay(tmp_path / "four.sqlite", elapsed=-120, desktop=True)
    try:
        refs = _configure(cycle)
        c = cycle.controller
        ien, oil = "IX.D.NASDAQ.IEN.IP", "EN.D.CL.FWE3.IP"
        gold, france = refs[CanonicalUnderlyingId.SPOT_GOLD], refs[CanonicalUnderlyingId.FRANCE_40]
        follows = (ien, gold, france, oil)
        c.set_followed(follows)
        detail = {}
        for epic, name, kind in (
            (ien, "US Tech 100 · IEN", "INDICES"),
            (oil, "Pétrole US · FWE3", "COMMODITIES"),
            (gold, "Or Spot", "CURRENCIES"),
            (france, "France 40", "INDICES"),
        ):
            data = _instrument(epic, kind)
            if epic == ien:
                data["instrument"]["currencies"] = [{"code": "USD", "isDefault": False}]
            if epic == oil:
                data["instrument"]["expiry"] = "JAN-27"
            detail[epic] = MarketDetails(epic, name, data)
        job = SimpleNamespace(
            generation=1, received_at=cycle.now(), summaries=(), details=detail,
            connection=SimpleNamespace(
                adapter=None, environment=IGEnvironment.DEMO, current_account_id="OFFLINE",
            ),
        )
        cycle.window._on_catalogue(_merge_followed_details(
            CatalogueVM(1, None, (), Availability.READY, cycle.now()), job,
        ))
        cycle.start()
        daily = cycle.window.daily
        daily.set_market(followed=tuple(FollowedMarketRow(k, detail[k].instrument_name)
                                        for k in follows))
        daily.list_scope.setCurrentIndex(0)
        for offset, epic in enumerate(follows):
            price = D(1000 * (offset + 1))
            _price(cycle, epic, price + 4)
            bars = tuple(
                Candle(cycle.now() - timedelta(minutes=i), price + 3, price + 9,
                       price, price + 4) for i in range(90, 0, -1)
            )
            if epic in (ien, oil):
                c.ingest_contract_minutes(1, epic, bars)
            else:
                market = next(m for m, ref in refs.items() if ref == epic)
                c._accept_minutes({market: bars}, ())
        c._publish()
        assert len(cycle.panel.rows) == 5 and len(daily._followed) == 4
        assert not cycle.calls and not daily._opportunities
        for epic, check in (
            (gold, "CURRENCIES"), (france, "BID 3004,00"),
            (oil, "JAN-27"), (ien, "instrument.currencies[].isDefault"),
        ):
            assert daily.open_product(daily._products[epic])
            app.processEvents()
            card = cycle.panel.detail.toPlainText()
            assert check in card, card
            assert "Zone BID" in card and "en zone" in card and "clôture M1" in card
            assert "aucun envoi à IG" in card and "Ticket simulé" not in card
            if epic == ien:
                assert "change non certifiable" in card and "BID 1004,00" in card
                assert "IX.D.NASDAQ.IFD.IP" in card and "non transposables" in card
                assert "BID 3004,00" not in card
            if proof:
                tag = {ien: "ien", france: "france", oil: "fwe3", gold: "gold"}[epic]
                (proof / f"card-{tag}.txt").write_text(card, encoding="utf-8")
                if epic == ien:
                    assert cycle.window.grab().save(str(proof / "favourites.png"))
                    assert cycle.panel.grab().save(str(proof / "favourites-panel.png"))
        assert not cycle.calls
    finally:
        cycle.close()
        app.processEvents()
