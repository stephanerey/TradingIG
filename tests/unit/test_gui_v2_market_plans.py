from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from os import environ
from pathlib import Path

from PyQt5 import QtCore, QtWidgets

from scripts.replay_market_plans import france_40_replay_case
from trading_ig_assistant.adapters.openai_market_plans import (
    MarketPlanAnalysis,
    MarketPlansAnalysis,
    MarketPlanScenario,
    MarketPlanSource,
)
from trading_ig_assistant.app.config import AppConfig
from trading_ig_assistant.app.qt_market_plans_controller import MarketPlansController
from trading_ig_assistant.app.qt_trading_workspace_controller import TradingWorkspaceController
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.app.ui_facade import RuntimeUIFacade
from trading_ig_assistant.domain.analysis import SignalSide
from trading_ig_assistant.domain.context_sources import ContextCategory
from trading_ig_assistant.domain.macro_context import EventRisk
from trading_ig_assistant.domain.market_plans import MarketPlanDecision
from trading_ig_assistant.domain.market_watch import WatchItem
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import (
    JournalEventRepository,
    MarketCandleRepository,
)
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.market_plan_service import (
    build_market_plans,
    build_market_snapshot,
)
from trading_ig_assistant.ui.pages.market_plans_panel import MarketPlansPanel
from trading_ig_assistant.ui.pages.market_plans_presenter import render_market_plans
from trading_ig_assistant.ui.shell.main_window_v2 import MainWindowV2
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager


def _no_requests(*_args, **_kwargs):
    raise AssertionError("Le rejeu de la vue ne doit effectuer aucun appel externe")


def _load_replay(controller: MarketPlansController) -> None:
    snapshot, plan = france_40_replay_case(SignalSide.BUY)
    assert plan.decision is MarketPlanDecision.REJECT_AT_PRICE
    at = snapshot.as_of_utc
    bar = snapshot.horizon("M1").candles[-1]
    prices = (
        "-0.45",
        "-0.53",
        "-0.75",
        "-0.32",
        "0.00",
        "-0.15",
        "-0.75",
        "-0.96",
        "-1.08",
        "-0.92",
        "-0.60",
        "-0.34",
        "-0.55",
        "-0.20",
        "0.13",
        "0.45",
        "0.38",
        "0.82",
        "0.72",
        "0.35",
        "0.30",
        "0.12",
        "0.00",
    )
    history = []
    for offset, delta in enumerate(prices):
        adjustment = Decimal(delta)
        history.append(
            replace(
                bar,
                timestamp=at - timedelta(minutes=len(prices) - offset),
                open=bar.open + adjustment,
                high=bar.high + adjustment,
                low=bar.low + adjustment,
                close=bar.close + adjustment,
            )
        )
    # Keep the levels and economic observation from the replay. The lead-in chart is synthetic.
    m1 = replace(snapshot.horizon("M1"), candles=tuple(history))
    snapshot = replace(snapshot, horizons=(m1, *snapshot.horizons[1:]))
    controller.snapshots[snapshot.market] = snapshot
    controller.plans[plan.market] = (plan,)

    for market, epic in controller.references:
        if market is snapshot.market:
            continue
        other = build_market_snapshot(
            market=market,
            reference_epic=epic,
            as_of_utc=at,
            m1_candles=(),
        )
        if market is CanonicalUnderlyingId.US_TECH_100:
            event = WatchItem(
                "fixture:fed",
                "Annonce Fed (fictive)",
                "Calendrier de test",
                None,
                ContextCategory.CENTRAL_BANK,
                at,
                scheduled_at_utc=at + timedelta(minutes=20),
            )
            other = replace(
                other,
                event_risk=EventRisk.HIGH,
                next_event=event,
                hold_until_utc=event.scheduled_at_utc + timedelta(minutes=15),
            )
        controller.snapshots[market] = other
        controller.plans[market] = build_market_plans(other)
    controller.status = "Rejeu hors ligne · historique graphique synthétique · aucune requête"


def test_native_market_plans_shell_shows_five_markets_and_the_0827_rejection(tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    store = SQLiteStore(tmp_path / "plans.sqlite")
    store.initialize()
    config = AppConfig()
    journal = JournalEventRepository(store)
    minutes = MarketCandleRepository(store)
    runtime = TradingRuntime()
    workflow = TradingWorkspaceController(runtime, journal)
    controller = MarketPlansController(
        config,
        minutes,
        journal,
        key_reader=_no_requests,
        analyzer=_no_requests,
    )
    capture = environ.get("TRADINGIG_MARKET_PLAN_SCREENSHOT")
    if capture:
        ThemeManager().apply(app)
    window = MainWindowV2(
        config=config,
        config_path=tmp_path / "settings.json",
        facade=RuntimeUIFacade(runtime),
        trading_runtime=runtime,
        trading_controller=workflow,
        market_plans_controller=controller,
    )
    try:
        _load_replay(controller)
        controller.changed.emit()
        window.resize(1366, 800)
        window.show()
        app.processEvents()
        panel = window.findChild(MarketPlansPanel, "marketPlansPanel")
        assert panel is not None and panel.isVisible()
        daily = panel
        assert daily.integrated
        assert not daily.findChildren(QtWidgets.QTableWidget, "marketPlansTable")
        assert window.daily.open_market("FRANCE_40")
        assert daily.row_for("FRANCE_40").decision == "Écarté au prix"
        assert daily.row_for("FRANCE_40").bias == "—"
        assert daily.row_for("FRANCE_40").horizon == "15 min"
        assert "Gain trop faible au prix exécutable" in daily.detail.toPlainText()
        assert "Entrée Ask 8232,60" in daily.detail.toPlainText()
        assert "0,54 R" in daily.detail.toPlainText()
        assert "0 bougies de 5 min reçues sur 14" in daily.row_for("SPOT_GOLD").condition
        assert not daily.analyze.isEnabled()
        assert daily.row_for("US_TECH_100").decision == "Attendre"
        assert "Annonce Fed (fictive)" in daily.row_for("US_TECH_100").upcoming

        # The stand-alone replay renderer keeps its historical chart. It is not
        # installed alongside the shared chart in the desktop workspace.
        panel = MarketPlansPanel()
        panel.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        panel.resize(1100, 740)
        render_market_plans(panel, controller)
        panel.show()
        app.processEvents()
        rows = {panel.table.item(index, 0).text(): index for index in range(panel.table.rowCount())}
        assert set(rows) == {"France 40", "Allemagne 40", "US Tech 100", "Or Spot", "Pétrole US"}
        assert panel.table.rowViewportPosition(4) + panel.table.rowHeight(4) <= (
            panel.table.viewport().height()
        )
        france = rows["France 40"]
        assert panel.table.item(france, 1).text() == "Écarté au prix"
        assert panel.table.item(france, 2).text() == "—"  # No M5 trend in this M1 fixture.
        assert panel.table.item(france, 3).text() == "15 min"
        assert panel.table.item(france, 4).text() == "Gain trop faible au prix exécutable"
        assert panel.table.item(france, 1).foreground().color().name() == "#ff9da1"
        assert panel.table.item(rows["Or Spot"], 4).text() == "M5 0/14 (14 à recevoir)"
        assert panel.table.item(rows["Or Spot"], 4).foreground().color().name() == "#93caff"
        us_tech = rows["US Tech 100"]
        assert panel.table.item(us_tech, 1).text() == "Attendre"
        assert panel.table.item(us_tech, 1).foreground().color().name() == "#f8cb82"
        assert "Annonce Fed (fictive)" in panel.table.item(us_tech, 5).text()
        panel.table.setCurrentCell(us_tech, 0)
        assert not panel.chart.listDataItems()
        panel.table.setCurrentCell(france, 0)
        prices = panel.chart.listDataItems()
        assert len(prices) == 1 and len(prices[0].xData) == len(prices[0].yData) == 23
        snapshot_at = controller.snapshots[CanonicalUnderlyingId.FRANCE_40].as_of_utc
        assert prices[0].xData[-1] == snapshot_at.timestamp()
        assert len(panel.chart.getPlotItem().items) >= 5
        detail = panel.detail.toPlainText()
        assert "M1 23/14" in detail and "M5 0/14 (14 à recevoir)" in detail
        assert "Technique · Bougies clôturées consécutives · Préparation M5" in detail
        assert "Cotation · Bid / Ask" in detail and "Contexte · Veille non disponible" in detail
        assert "Risque événementiel · Inconnu" in detail
        assert "#7be0b6" in panel.detail.toHtml()
        assert "Zone BID 8229,61–8230,19" in detail
        assert "Entrée Ask 8232,60" in detail and "0,54 R" in detail
        assert "Prix limite économique 8231,33" in detail
        assert "Statut ordre · Lecture seule" in detail
        assert not panel.analyze.isEnabled()
        if capture:
            assert QtWidgets.QApplication.platformName() == "windows"
            target = Path(capture)
            target.parent.mkdir(parents=True, exist_ok=True)
            assert window.grab().save(str(target), "PNG")

        analysis = MarketPlanAnalysis(
            "FRANCE_40",
            "Publication de test confirmée.",
            (
                MarketPlanScenario(
                    decision="WAIT",
                    bias="NEUTRAL",
                    scenario="OBSERVATION",
                    trigger_basis=None,
                    trigger_operator=None,
                    trigger_ref=None,
                    zone_ref=None,
                    invalidation_ref=None,
                    target_ref=None,
                    horizon_minutes=30,
                    review_when=(),
                    counter_case="Nouveau range",
                    fact="Annonce confirmée dans le dossier",
                    source_ids=(),
                    contract_id=None,
                    event_status="CONFIRMED",
                    event_source_ids=("source-fictive",),
                ),
            ),
        )
        controller.analysis = MarketPlansAnalysis(
            "test-local",
            "test-local",
            "Résumé fictif",
            "FRANCE_40",
            (analysis,),
            (MarketPlanSource("source-fictive", "Source de test", "https://example.test/annonce"),),
        )
        controller.last_success = snapshot_at
        controller.changed.emit()
        assert daily.row_for("FRANCE_40").opinion == "Attendre"
        assert "Source de test" in daily.detail.toPlainText()
        assert "Portée IA 1/5" in daily.status.text()
        render_market_plans(panel, controller)
        assert panel.table.item(france, 1).text() == "Écarté au prix"
        assert panel.table.item(france, 4).text() == (
            "IA · Attendre · Annonce confirmée dans le dossier"
        )
        assert "Source de test" in panel.detail.toPlainText()
        assert "Dernier succès 15/12 07:27:00 UTC" in panel.status.text()

        controller.set_session(
            replace(
                runtime.read_account_header(),
                ig_environment="demo",
                ig_rest_status="connected",
                account_id="fixture",
            )
        )
        controller.changed.emit()
        assert daily.analyze.isEnabled()
        assert "hors quota auto" in daily.status.text()
        assert "Source de test" not in daily.detail.toPlainText()
        panel.close()
    finally:
        window.close()
        QtCore.QCoreApplication.processEvents()
