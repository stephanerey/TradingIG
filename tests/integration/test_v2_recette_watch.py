"""Recette sans réseau, depuis le corps HTTP de synthèse jusqu'au rapprochement DÉMO.

Les contrats, cours et soldes sont fictifs. L'autorisation n'existe que dans la
séance temporaire, relié au double HTTP. Pas de plan, quantité ou ticket injecté.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest
import test_v2_delivery as wire
from PyQt5 import QtCore, QtWidgets

from tests.fixtures.v2_france import EPIC, FRANCE, NOW, envelope, inputs_for_case, selection_for
from trading_ig_assistant.adapters.credentials import SecretValue
from trading_ig_assistant.adapters.ig_manual_demo import cash_cfd_terms_from_market_details
from trading_ig_assistant.adapters.ig_rest import IG_DEMO_BASE_URL
from trading_ig_assistant.adapters.openai_market_context import OpenAIHttpResponse
from trading_ig_assistant.adapters.openai_market_plans import analyze_market_plans
from trading_ig_assistant.app.config import AppConfig, IGEnvironment
from trading_ig_assistant.app.projections.account_projection import build_account_header_projection
from trading_ig_assistant.app.projections.catalogue import build_catalogue_projection
from trading_ig_assistant.app.qt_trading_workspace_controller import (
    TradingWorkspaceController,
    _WorkspaceWorker,
)
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import Quote, opaque_ig_account_ref
from trading_ig_assistant.domain.products import ProductType, TradableProduct
from trading_ig_assistant.domain.trading_preferences import AccountTradingPreferences, TradingMode
from trading_ig_assistant.persistence.repositories import JournalEventRepository
from trading_ig_assistant.persistence.sqlite_store import SQLiteStore
from trading_ig_assistant.services.session_history import Bar, build_history
from trading_ig_assistant.ui.pages.session_v2 import PlanPanel
from trading_ig_assistant.v2.analysis_book import AnalysisBook
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.runtime import Session

SPREAD = D("1.50")
ASSUMPTIONS = dict(
    day_start="3200",
    week_start="3200",
    peak="3200",
    margin_per_unit="100",
    min_stop="4",
    min_limit="4",
    slippage="1",
    commission_open="0",
    commission_close="0",
    financing="0",
    conversion="0",
    other="0",
)


class Gateway(wire.Http):
    """Observe la sérialisation des messages sans conserver d'en-tête ou de secret."""

    def __init__(self, *, with_step=True):
        super().__init__()
        self.with_step = with_step
        self.calls = []
        self.prices = (8317.5, 8319)

    def request(self, method, url, *, headers, json_body, timeout):
        assert url.startswith(IG_DEMO_BASE_URL + "/")
        path = url.removeprefix(IG_DEMO_BASE_URL).split("?")[0]
        self.calls.append([method, "/confirms/<ref>" if path.startswith("/confirms/") else path])
        assert method == "GET" or (method, path) == ("POST", "/positions/otc")
        result = super().request(method, url, headers=headers, json_body=json_body, timeout=timeout)
        if path.startswith("/markets/"):
            rules = result.body["dealingRules"]
            if self.with_step:
                rules["dealSizeIncrement"] = {"unit": "POINTS", "value": 0.5}
            else:
                assert "dealSizeIncrement" not in rules
            result.body["snapshot"].update(bid=self.prices[0], offer=self.prices[1])
        return result


class Replay:
    def __init__(self, path, scenario, app):
        self.scenario = scenario
        self.sell = scenario == "vente"
        self.now = NOW
        self.trace = {"cas": scenario, "chronologie": []}
        self.minimum_only = scenario == "achat minimum exact"
        self.http = Gateway(with_step=not self.minimum_only)
        self.app = app
        self.view = PlanPanel()
        self.view.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        self.view.resize(710, 720)
        self.view.show()
        self.runtime = TradingRuntime(now_provider=lambda: self.now)
        config = AppConfig()
        config.trading_preferences = config.trading_preferences.with_account(
            "demo",
            wire.ACCOUNT,
            AccountTradingPreferences(
                mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",)
            ),
        )
        store = SQLiteStore(path / "journal.sqlite")
        store.initialize()
        self.workspace = TradingWorkspaceController(self.runtime, JournalEventRepository(store))
        self.workspace._timer.stop()
        self.workspace.session_decisions = True
        self.book = AnalysisBook()
        self.session = Session(
            path, self.runtime, config, self.workspace.demo_guard, clock=lambda: self.now
        )
        self.dossier, self.inputs = inputs_for_case(sell=self.sell)
        self.history = self.inputs[FRANCE].history
        self.bars = [b for b in self.history.bars if b.minutes in (1, 60)]
        self.analyses = []

    def connect(self):
        rest = wire._rest(self.http)
        conn = ActiveIGConnection(IGEnvironment.DEMO, wire.ACCOUNT, rest.get_accounts(), rest)
        self.runtime.replace_ig_connection_for_legacy_migration(conn)
        self.conn = conn
        g = self.runtime.begin_generation()
        self.identity = (g, "demo", opaque_ig_account_ref(wire.ACCOUNT))
        header = build_account_header_projection(
            generation_id=g,
            account=conn.accounts[0],
            environment="demo",
            execution_mode="PAPER",
            open_positions_count=len(self.http.rows),
            rest_status="connected",
            stream_status="live",
            ai_status="configured",
            generated_at_utc=self.now,
        )
        assert self.runtime.publish_account_header(header)
        cat = build_catalogue_projection(
            generation_id=g,
            query="fiction",
            generated_at_utc=self.now,
            products=(TradableProduct(EPIC, "France 40", ProductType.CASH_OR_DFB),),
        )
        body = self.http.request(
            "GET", f"{IG_DEMO_BASE_URL}/markets/{EPIC}", headers={}, json_body=None, timeout=1
        ).body
        contract = cash_cfd_terms_from_market_details(body, expected_epic=EPIC)
        assert contract and contract.minimum_size == D(".5")
        assert contract.size_step == (None if self.minimum_only else D(".5"))
        row = replace(
            cat.rows[0],
            expiry="-",
            exact_identity=True,
            currency="EUR",
            status="TRADEABLE",
            cfd_terms=contract,
            cfd_min_distance=D(4),
        )
        assert self.runtime.publish_catalogue(replace(cat, rows=(row,)))
        self.workspace.set_scope(
            self.session.config.trading_preferences.account("demo", wire.ACCOUNT)
        )
        self.workspace.set_followed_epics((EPIC,))
        self.quote(8328 if self.sell else 8310)
        self.poll()
        assert self.session.desk.mode == Mode.OBSERVE
        assert self.session.current_account.confirmed and self.session.desk.ready

    def quote(self, bid):
        self.http.prices = (float(bid), float(D(bid) + SPREAD))
        assert self.runtime.publish_live_catalogue_quote(
            generation_id=self.identity[0],
            expected=self.conn,
            received_at_utc=self.now,
            quote=Quote(
                EPIC,
                *self.http.prices,
                market_state="TRADEABLE",
                timestamp_ms=int(self.now.timestamp() * 1000),
                raw={"DELAY": "0", "CURRENCY0": "EUR"},
            ),
        )

    def poll(self, *commands):
        result = self.session.update(
            self.identity,
            self.conn,
            (EPIC,),
            {EPIC: (FRANCE, "-")},
            {EPIC: self.history},
            commands,
        )
        self.preparation = result[7]["@readiness"]
        card = result[6].get(EPIC)
        self.view.render(card, now=self.now, book=self.book, contract=(FRANCE, EPIC, "-"))
        self.app.processEvents()
        if card:
            self.trace["chronologie"].append(
                {
                    "utc": self.now.isoformat(),
                    "mode": card.mode.name,
                    "état": card.state,
                    "motif": card.reason,
                    "progression": card.progress,
                }
            )
        return card

    def synthetic_http(self, url, headers, body, timeout, size):
        assert "synthèse" not in self.trace
        payload = json.loads(body)
        assert payload["store"] is False and payload["text"]["format"]["strict"]
        assert wire.ACCOUNT.encode() not in body and b"PRIVE" not in body
        packet = json.loads(payload["input"])
        answer = selection_for(packet, sell=self.sell)
        item = answer["markets"][0]
        if self.scenario in ("WAIT", "REQUEST_LEVEL"):
            item["plan"] = None
            note = next(o for o in item["observations"] if o["field"] == "action")
            note["value"] = self.scenario
            note["reason"] = (
                "Attendre la prochaine structure."
                if self.scenario == "WAIT"
                else "Vérifier le prochain obstacle documenté."
            )
        elif self.scenario == "preuve inconnue":
            item["plan"]["evidence"][0] = "H1@19000101T0900Z"
        response = json.dumps(envelope(answer), ensure_ascii=False).encode()
        self.trace["synthèse"] = {
            "sha256_corps_requête": hashlib.sha256(body).hexdigest(),
            "sha256_corps_réponse": hashlib.sha256(response).hexdigest(),
            "réponse_fictive": item,
        }
        return OpenAIHttpResponse(response, url, "application/json")

    def start(self):
        self.connect()
        assumptions = ASSUMPTIONS.copy()
        if self.minimum_only:
            assumptions.update(
                minimum_only=True,
                minimum_confirmed=D(".5"),
                size_step_source="Fiche IG fictive France 40 minimum exact",
            )
            assert "size_step" not in assumptions
        if self.scenario != "capital absent":
            self.poll(("configure", EPIC, assumptions))
        assert self.session.budget.ok == (self.scenario != "capital absent"), self.session.notice
        if self.scenario != "observation":
            self.poll(("mode", Mode.AUTO, self.session.desk.scope))
            expected = Mode.OBSERVE if self.scenario == "capital absent" else Mode.AUTO
            assert self.session.desk.mode == expected and self.session.valid, self.session.notice
        analyze_market_plans(
            self.dossier,
            api_key=SecretValue("fictif"),
            model="fixture",
            transport=self.synthetic_http,
            allow_web_search=False,
            session_inputs=lambda: self.inputs,
            on_v2=self.analyses.append,
            now=lambda: self.now,
            monotonic=lambda: 0,
        )
        (raw,) = self.analyses
        result = self.book.apply(raw)
        self.trace["contrôle"] = {"plans": len(result.plans), "erreurs": result.errors}
        card = self.poll(("analysis", result))
        self.trace["préparation"] = {
            "budget_théorique": self.preparation.theoretical,
            "mobilisable": self.preparation.usable,
            "état": self.preparation.status,
            "motifs": self.preparation.causes,
        }
        if self.scenario in ("WAIT", "REQUEST_LEVEL", "preuve inconnue"):
            assert card is None and not result.plans
            if self.scenario == "preuve inconnue":
                assert result.errors
                assert "bougie inconnue" in self.view.info.toPlainText()
            else:
                stage = "attente GPT" if self.scenario == "WAIT" else "niveau demandé"
                (event,) = self.session.log.rows(self.session.desk.scope, [stage])
                reason = event["payload"]["reason"]
                if self.scenario == "REQUEST_LEVEL":
                    assert self.book.level_status(FRANCE, self.now) in reason
                    assert self.book.level_status(FRANCE, self.now) in self.view.info.toPlainText()
                else:
                    assert "prochaine structure" in reason
                    assert "prochaine structure" in self.view.info.toPlainText()
                self.trace["motif_et_suite"] = reason
                assert any(
                    o.field == "action" and o.value == self.scenario for o in result.observations
                )
            for other in ((FRANCE, EPIC, "APR-27"), (FRANCE, "OTHER", "-")):
                self.view.render(None, now=self.now, book=self.book, contract=other)
                assert "Aucune révision" in self.view.info.toPlainText()
            return
        assert len(result.plans) == 1 and not result.errors, result.errors
        assert card and card.plan.revision == result.plans[0].revision
        if self.minimum_only:
            terms = self.session.snapshot(card.plan).terms
            assert terms.fixed_minimum == terms.min_size and terms.size_step is None
            assert terms.min_size == D(".5")
        assert "0/2" in self.view.info.toPlainText()
        assert card.plan.revision in self.view.info.toPlainText()
        assert card.plan.steps[0].threshold == (8323 if self.sell else 8315)
        self.trace["révision_affichée"] = card.plan.revision

    def close_m5(self, close):
        self.now += timedelta(minutes=5)
        for i in range(5, 0, -1):
            t = self.now - timedelta(minutes=i)
            x = D(close)
            self.bars.append(Bar(t, t + timedelta(minutes=1), 1, x, x + 1, x - 1, x, run="PRIVE"))
        self.history = build_history(EPIC, "-", self.bars, self.now)
        self.trace.setdefault("clôtures_M5_BID", []).append([self.now.isoformat(), close])
        self.quote(close)
        card = self.poll()
        assert not self.http.writes
        return card

    def run(self):
        self.start()
        first, second = (8322, 8321) if self.sell else (8316, 8318)
        card = self.close_m5(first)
        if card:
            assert "1/2" in self.view.info.toPlainText()
        self.poll()
        if self.scenario != "M5 incomplète":
            card = self.close_m5(second)
            if card:
                assert "2/2" in self.view.info.toPlainText()
        if self.scenario == "avis expiré":
            self.now = card.plan.advice_until
        self.now += timedelta(seconds=1)
        if self.scenario != "prix périmé":
            self.quote(
                D(8319) if self.sell else D("8318.5") if self.scenario == "ratio" else D("8317.5")
            )
        else:
            self.now += timedelta(minutes=1)
        self.trace["instant_du_contrôle"] = self.now.isoformat()
        self.trace["dernière_paire_BID_ASK"] = list(self.http.prices)
        card = self.poll()
        # The legacy scanner is polled on the same account with the saved automatic
        # preference. V2 owns all new entries, including when a plan is rejected.
        self.workspace.set_evidence(
            self.runtime.read_account_header(), self.runtime.read_scanner(), ()
        )
        scope = self.workspace._scope
        assert self.workspace._scope_current(scope)
        assert not self.workspace.demo_reviews(self.now)
        assert not self.workspace._ideas(scope, self.now, worker=True)
        legacy = self.workspace.run_operation(_WorkspaceWorker(self.workspace, scope))
        assert not legacy.status and not legacy.opportunities
        self.trace["propositions_scanner_V1"] = len(legacy.opportunities)
        if card and card.ticket:
            t = card.ticket
            self.trace["ticket"] = {
                k: getattr(t, k)
                for k in (
                    "entry",
                    "spread",
                    "budget",
                    "size",
                    "gross",
                    "cost",
                    "net",
                    "risk",
                    "ratio",
                    "reasons",
                )
            }
        self.trace["affichage"] = self.view.info.toPlainText()
        if self.scenario in ("achat", "achat minimum exact", "vente", "observation"):
            assert (card.ticket.net, card.ticket.risk, card.ticket.ratio) == (30, 15, 2)
            assert card.ticket.size == D(".5") and card.ticket.budget == 16
            assert "30,00 EUR" in self.view.info.toPlainText()
        if self.scenario in ("achat", "achat minimum exact", "vente"):
            self.reconcile(card)
        else:
            assert not self.http.writes
            assert not self.session.risk.commitments(self.session.current_account)
            assert not self.session.log.rows(self.session.desk.scope, ["réservé", "envoi"])
            if self.scenario == "ratio":
                t = card.ticket
                assert (t.net, t.risk, +t.ratio) == (D("29.50"), D("15.50"), D(59) / 31)
                assert "ratio" in card.reason.lower()
            elif self.scenario == "capital absent":
                assert self.session.desk.mode == Mode.OBSERVE and self.session.valid
                assert self.session.log.rows(self.session.desk.scope, ["activation refusée"])
                assert self.preparation.status == "Inconnu" and self.preparation.usable is None
                assert not self.session.budget.ok
                assert any("sommet" in reason for reason in self.preparation.causes)
            elif self.scenario == "M5 incomplète":
                assert "1/2" in card.progress
            elif self.scenario == "avis expiré":
                assert card.ended and "avis" in card.reason
            elif self.scenario == "prix périmé":
                assert "Cotation" in card.reason and card.ticket is None
            elif self.scenario == "observation":
                assert "Observation" in card.reason
        self.trace["écritures_IG_fictives"] = len(self.http.writes)
        self.trace["journal"] = [
            r["stage"] for r in reversed(self.session.log.rows(self.session.desk.scope))
        ]
        if self.http.writes:
            journal = self.trace["journal"]
            expected = ["réservé", "envoi", "accepté", "position relue", "protection", "exécuté"]
            assert [stage for stage in journal if stage in expected] == expected
        return self.trace

    def reconcile(self, card):
        assert len(self.http.writes) == 1, (card.reason, self.session.notice)
        (body,) = self.http.writes
        assert body["direction"] == ("SELL" if self.sell else "BUY")
        assert (body["stopLevel"], body["limitLevel"]) == (
            (8348, 8258) if self.sell else (8290, 8380)
        )
        assert body["size"] == 0.5
        assert "protections confirmées" in card.reason
        assert ["GET", "/confirms/<ref>"] in self.http.calls
        assert self.session.desk.pending[body["dealReference"]]["protected"]
        self.trace["post"] = {k: v for k, v in body.items() if k != "dealReference"}
        self.trace["HTTP_IG"] = list(self.http.calls)
        self.now += timedelta(seconds=1)
        self.connect()
        self.poll(("analysis", self.analyses[0]))
        assert len(self.session.desk.pending) == 1
        assert self.session.desk.pending[body["dealReference"]]["protected"]
        assert len(self.http.rows) == len(self.http.writes) == 1
        assert self.http.calls.count(["POST", "/positions/otc"]) == 1
        self.trace["après_reconnexion"] = {
            "mode": self.session.desk.mode.name,
            "positions_protégées": 1,
        }

    def close(self):
        self.view.close()
        self.workspace.close()
        self.session.risk.close()
        self.session.health.close()


@pytest.fixture(scope="module")
def proofs():
    traces = []
    yield traces
    if folder := os.getenv("TRADINGIG_RECETTE_PROOF"):
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        (out / "trace_watch.json").write_text(
            json.dumps(
                {
                    "origine": "France 40 fictif, horloge UTC fixe, transports GPT et IG remplacés",
                    "résultats": traces,
                },
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )


@pytest.mark.parametrize(
    "scenario",
    [
        "achat",
        "achat minimum exact",
        "vente",
        "ratio",
        "observation",
        "capital absent",
        "WAIT",
        "REQUEST_LEVEL",
        "avis expiré",
        "M5 incomplète",
        "prix périmé",
        "preuve inconnue",
    ],
)
def test_watch_from_wire_to_reconciliation(tmp_path, scenario, proofs, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Réseau interdit")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(
        "trading_ig_assistant.services.trading_workflow.TradingWorkflow.refresh", forbidden
    )
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    replay = Replay(tmp_path, scenario, app)
    try:
        proofs.append(replay.run())
    finally:
        replay.close()
