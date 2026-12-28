"""Du profil vierge au journal, vrais contrôleurs et adaptateurs sur données fictives."""

from __future__ import annotations

import json
import os
import socket
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import test_v2_delivery as wire
from PyQt5 import QtGui, QtWidgets
from test_market_plans_cycle import wait_until
from test_v2_analysis import Review, _prepare, _prices
from test_v2_recette_watch import ASSUMPTIONS

from tests.unit.test_ig_manual_demo import DEAL, _transaction, _transaction_body
from trading_ig_assistant.adapters.ig_manual_demo import cash_cfd_terms_from_market_details
from trading_ig_assistant.adapters.ig_rest import IG_DEMO_BASE_URL, HttpResponse
from trading_ig_assistant.app.config import IGEnvironment
from trading_ig_assistant.app.projections.account_projection import (
    build_account_header_projection,
    merge_stream_account_metrics,
)
from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.common import Availability, DataProvenance
from trading_ig_assistant.app.projections.session_archive import load_history
from trading_ig_assistant.app.qt_session_archive import SessionArchive
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.domain.instruments import Account
from trading_ig_assistant.domain.market_data import (
    AccountMetricsUpdate,
    ChartCandleUpdate,
    Quote,
    opaque_ig_account_ref,
)
from trading_ig_assistant.domain.trading_preferences import TradingMode
from trading_ig_assistant.services.session_history import Bar, build_history
from trading_ig_assistant.ui.pages.automation_settings_panel import AutomationSettingsPanel
from trading_ig_assistant.ui.pages.trading_workspace import FollowedMarketRow
from trading_ig_assistant.ui.shell.decision_v2 import DecisionBinding
from trading_ig_assistant.ui.theme.theme_manager import ThemeManager
from trading_ig_assistant.v2.dealing import Mode
from trading_ig_assistant.v2.runtime import FIELDS


class LocalMarkets(wire.Http):
    def __init__(self, case):
        super().__init__()
        self.case = case
        self.ledgers = 0
        self.probe = case.startswith("43-")
        self.price = {}
        self.reads = []

    def request(self, method, url, *, headers, json_body, timeout):
        assert url.startswith(IG_DEMO_BASE_URL + "/")
        route = url.removeprefix(IG_DEMO_BASE_URL)
        self.reads.append((method, route.split("?")[0].split("/confirms/")[0] or "/confirms"))
        assert method == "GET" or (method, route) == ("POST", "/positions/otc")
        if route.startswith("/history/transactions?") and not self.writes:
            # Un gain fictif par jour sur le compte à plat, borné à la période demandée.
            self.ledgers += 1
            query = parse_qs(urlsplit(url).query)
            row = _transaction(
                reference=f"TEST-{self.ledgers}",
                openDateUtc=query["from"][0],
                dateUtc=query["to"][0],
                profitAndLoss="€10.00" if self.probe else "€1.00",
            )
            return HttpResponse(200, {}, _transaction_body(row))
        result = super().request(method, url, headers=headers, json_body=json_body, timeout=timeout)
        if route == "/accounts" and self.probe:
            result.body["accounts"][0]["balance"].update(balance=10_000, available=10_000)
        if route.startswith("/markets/"):
            epic = route.split("/")[-1]
            result.body["instrument"]["epic"] = epic
            bid = self.price[epic]
            result.body["snapshot"].update(bid=float(bid), offer=float(bid + D("1.5")))
            assert "dealSizeIncrement" not in result.body["dealingRules"]
            if self.case == "minimum" and epic == wire.EPIC:
                result.body["dealingRules"]["minDealSize"]["value"] = 1
        return result


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail("Tout accès réseau est interdit pendant la recette")

    # asyncio crée sa propre paire de sockets locales à l'import sur Windows.
    connect = socket.socket.connect

    def local_pair_only(sock, address):
        if not isinstance(address, tuple) or address[0] not in ("127.0.0.1", "::1"):
            forbidden()
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", local_pair_only)
    monkeypatch.setattr(socket.socket, "sendto", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path))


@pytest.mark.parametrize(
    "case",
    [
        "achat",
        "vente",
        "ratio",
        "frais",
        "minimum",
        "expiration",
        "perte",
        "reprise",
        "43-auto",
        "43-observation",
    ],
)
def test_bureau_neuf(tmp_path, monkeypatch, case):
    if case == "reprise":
        # Fermeture des objets Qt et SQLite, puis nouvelle Session sur le même journal.
        _bureau(tmp_path, monkeypatch, "avant-reprise")
    _bureau(tmp_path, monkeypatch, case)


def _bureau(tmp_path, monkeypatch, case):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    folder = os.getenv("TRADINGIG_PROOF_24")
    if folder and os.name == "nt":
        for name in ("segoeui.ttf", "segoeuib.ttf", "seguisym.ttf"):
            QtGui.QFontDatabase.addApplicationFont(str(Path(os.environ["Windir"]) / "Fonts" / name))
        app.setFont(QtGui.QFont("Segoe UI", 10))
    ThemeManager().apply(app)
    replay = Review(
        tmp_path / "data.sqlite", desktop=True, limit=10, automatic=True, account=wire.ACCOUNT
    )
    replay.sell = case == "vente"
    win = replay.window
    win.resize(1440, 960)
    c = replay.controller
    w = win.daily
    runtime = win._trading_runtime
    http = LocalMarkets(case)
    ask = {"ratio": D(8320), "frais": D("8316.6"), "vente": D("8320.5")}.get(case, D(8319))
    proof = dict(
        cas=case, ask=ask, source="Contrats, cotations, avis et transports fictifs", etapes=[]
    )
    confirmations = []

    def authorize(parent, title, text, *args):
        confirmations.append(title)
        return QtWidgets.QMessageBox.Yes

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", authorize)
    bridge = archive = None
    try:
        epics = _prepare(replay)
        if case == "reprise":
            replay.elapsed += 30
        if http.probe:
            at = datetime(2026, 12, 24, 14, 36, tzinfo=UTC)
            replay.elapsed = int((at - replay.now()).total_seconds())
        _prices(replay, epics)
        histories = dict(c.seance._loaded)
        catalogue = tuple(c.catalogue)
        epics.pop("GERMANY_40")
        c.set_followed(tuple(epics.values()))
        epic = epics["FRANCE_40"]
        monkeypatch.setattr(wire, "EPIC", epic)
        rest = wire._rest(http)
        conn = ActiveIGConnection(IGEnvironment.DEMO, wire.ACCOUNT, rest.get_accounts(), rest)
        runtime.replace_ig_connection_for_legacy_migration(conn)
        g = runtime.begin_generation()
        win._config_path = tmp_path / "settings.json"
        win.router.open_page("settings")
        panel = win.findChild(AutomationSettingsPanel)
        assert panel is not None
        panel.set_account(IGEnvironment.DEMO, wire.ACCOUNT, "EUR")
        panel.mode.setCurrentIndex(panel.mode.findData(TradingMode.AUTOMATIC.value))
        panel.strategies["breakout"].setChecked(True)
        panel.save.click()
        win.router.open_page("dashboard")
        assert win._config.trading_preferences.account("demo", wire.ACCOUNT).mode == (
            TradingMode.AUTOMATIC
        ), panel._status_key
        win._config.set_followed_epics(IGEnvironment.DEMO, wire.ACCOUNT, tuple(epics.values()))
        win._trading_binding.set_followed(tuple(epics.values()))
        win.account_header.set_accounts(
            (Account(wire.ACCOUNT, "Fictif", "CFD", "EUR"),), wire.ACCOUNT
        )
        win.account_header.set_connection_controls_available(True)
        archive = SessionArchive(
            runtime, win._config, tuple(epics.values()), replay.candles, None, clock=replay.now
        )
        archive.contract_minutes.connect(c.ingest_contract_minutes)
        rows = []
        for row in catalogue:
            if row.epic not in epics.values():
                continue
            http.price[row.epic] = D(8328) if replay.sell and row.epic == epic else row.bid
            body = http.request(
                "GET",
                f"{IG_DEMO_BASE_URL}/markets/{row.epic}",
                headers={},
                json_body=None,
                timeout=1,
            ).body
            contract = cash_cfd_terms_from_market_details(body, expected_epic=row.epic)
            expected = 1 if case == "minimum" and row.epic == epic else D(".5")
            assert contract and contract.minimum_size == expected and contract.size_step is None
            rows.append(
                replace(
                    row,
                    provenance=DataProvenance(
                        "ig-lightstreamer",
                        replay.now(),
                        replay.now(),
                        "fixture",
                        Availability.READY,
                    ),
                    cfd_terms=contract,
                    cfd_verified_at_utc=replay.now(),
                    metadata_source="ig-rest-market-details",
                    cfd_min_distance=D(4),
                )
            )
        cat = CatalogueVM(g, None, tuple(rows), Availability.READY, replay.now())
        assert len(rows) == 4
        assert runtime.publish_catalogue(cat)
        c.set_catalogue(cat)
        w.set_catalogue(cat)
        w.set_market(followed=tuple(FollowedMarketRow(e, k, market=k) for k, e in epics.items()))
        w.list_scope.setCurrentIndex(0)
        w.select(w._contract(epic))
        win._trading_binding._timer.stop()
        win._trading_binding._mark_timer.stop()
        bridge = win.decisions = DecisionBinding(win, tmp_path / "v2", replay.journal)
        bridge._timer.stop()
        bridge.service.enable_reference_lookup = True
        bridge.service.clock = bridge.service.manual.clock = replay.now
        feed = c.seance
        bars = [b for b in histories[epic].bars if b.minutes in (1, 60)]
        feed.loader = lambda path, account, key, *args: histories[key]

        def candle(key, b):
            raw = {
                f"{side}_{part}": str(v + shift)
                for side, shift in (("BID", 0), ("OFR", D("1.5")))
                for part, v in zip(("OPEN", "HIGH", "LOW", "CLOSE"), b.ohlc, strict=True)
            }
            update = ChartCandleUpdate(
                key, "1MINUTE", int(b.start.timestamp() * 1000), end_of_candle=True, raw=raw
            )
            archive.ingest_chart_update(update)
            win.router.apply_chart_update(update)

        def collect(key):
            wait_until(lambda: not archive.history_queue._pending)
            return load_history(
                tmp_path / "data.sqlite",
                opaque_ig_account_ref(wire.ACCOUNT),
                key,
                "-",
                replay.now(),
            )

        def deliver():
            feed.poll()
            wait_until(lambda: all(f.done() for f in feed._pending.values()))
            feed.poll()

        def tick():
            now = replay.now()
            header = build_account_header_projection(
                generation_id=g,
                account=conn.accounts[0],
                environment="demo",
                execution_mode="PAPER",
                open_positions_count=len(http.rows),
                rest_status="connected",
                stream_status="live",
                ai_status="configured",
                generated_at_utc=now,
            )
            account = conn.accounts[0]
            header = merge_stream_account_metrics(
                header,
                AccountMetricsUpdate(
                    wire.ACCOUNT, equity=float(account.balance + account.profit_loss)
                ),
                received_at_utc=now,
            )
            assert runtime.publish_account_header(header)
            assert runtime.publish_catalogue(cat)
            w.set_session(header)
            if set(c.followed) != set(epics.values()):
                c.set_followed(tuple(epics.values()))
                c.set_catalogue(cat)
                w.set_market(
                    followed=tuple(FollowedMarketRow(e, k, market=k) for k, e in epics.items())
                )
                w.select(w._contract(epic))
            win.account_header.set_snapshot(header)
            for e, bid in http.price.items():
                quote = Quote(
                    e,
                    float(bid),
                    float(bid + D("1.5")),
                    market_state="TRADEABLE",
                    timestamp_ms=int(now.timestamp() * 1000),
                    raw={"DELAY": "0", "CURRENCY0": "EUR"},
                )
                assert runtime.publish_live_catalogue_quote(
                    generation_id=g, expected=conn, received_at_utc=now, quote=quote
                )
                c.ingest_quote(quote)
            deliver()
            bridge.poll()
            assert bridge.future, (c._stream_live, c._session, feed._scope, bridge._identity())
            wait_until(lambda: bridge.future and bridge.future.done())
            result = bridge.future.result()
            bridge.future = None
            bridge.render(result)
            w._render_market()
            app.processEvents()
            card = bridge.cards.get(epic)
            proof["etapes"].append(
                dict(
                    heure=now,
                    bandeau=bridge.status.text(),
                    mode=bridge.service.desk.mode.name,
                    causes=bridge.settings["@readiness"].causes,
                    admis=bridge.settings["@readiness"].ready_contracts,
                    qualifies=[
                        i.epic for i in bridge.settings["@readiness"].contracts if i.qualified
                    ],
                    budget=bridge.settings["@readiness"].usable,
                    etat=card.state if card else "",
                    motif=card.reason if card else "",
                    progression=card.progress if card else "",
                    envois=len(http.writes),
                )
            )
            return card

        def capture(name):
            if folder:
                app.processEvents()
                assert win.grab().save(str(Path(folder) / (name + ".png")))

        def write_trace():
            if not folder:
                return
            proof["confirmations"] = len(confirmations)
            proof["lectures_releves"] = http.ledgers
            proof["post_fictifs"] = [
                {
                    key: row.get(key)
                    for key in ("epic", "direction", "size", "stopLevel", "limitLevel")
                }
                for row in http.writes
            ]
            proof["operations_http_locales"] = http.reads
            proof["chronologie"] = [
                dict(
                    utc=r["stamp"],
                    etape=r["stage"],
                    motif=r["payload"].get("reason", ""),
                    revision=r["revision"],
                    idee=r["idea"],
                    **{
                        k: v
                        for k, v in r["payload"].items()
                        if k
                        in (
                            "timings",
                            "available",
                            "seconds",
                            "progress",
                            "build",
                            "action",
                            "left",
                            "quote",
                            "price",
                            "quantity",
                            "risk",
                            "net",
                            "fee",
                            "stop",
                            "target",
                            "protected",
                        )
                    },
                )
                for r in reversed(bridge.service.log.rows(bridge.scope))
            ]
            suffix = str(ask) if case in ("achat", "ratio") else case
            (Path(folder) / f"trace-{suffix}.json").write_text(
                json.dumps(proof, default=str, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        deliver()
        tick()
        assert win._intraday is None and win._scanner_session_controller is None
        first = bridge.settings["@readiness"]
        proof["blocages"] = {i.epic: i.missing for i in first.contracts}
        assert len(first.contracts) == 4 and not http.writes
        assert bridge.service.desk.mode == Mode.OBSERVE
        assert not bridge.service.desk.watches
        assert len(bridge.settings["@guidance"]["minimum"]) == 4
        if case == "reprise":
            assert [i.epic for i in first.contracts if i.qualified] == [epic]
            assert bridge.service.budget.remaining == 16 and bridge.service.budget.ok
            assert bridge.service.current_account.peak == 3210
            assert not http.ledgers
            assert len(bridge.service.log.rows(bridge.scope, ["ouverture de séance"])) == 2
        else:
            assert not first.authorized and first.usable is None
            assert all(any("pas" in x.lower() for x in i.missing) for i in first.contracts)
            assert not bridge.service.budget.ok
            if case != "43-observation":
                bridge.mode.setCurrentText(Mode.AUTO.value)
                bridge.apply.click()
            tick()
            assert not confirmations
            assert bridge.service.desk.mode == Mode.OBSERVE and not http.writes
            refusals = bridge.service.log.rows(bridge.scope, ["activation refusée"])
            assert len(refusals) == int(case != "43-observation")
            assert "0/4" in bridge.status.text()
            if http.probe:
                assert replay.now() == at
                assert win._config.trading_preferences.session_open("FRANCE_40", at)
                for _ in range(42):
                    replay.elapsed += 60
                    tick()
                proposed = bridge.settings["@guidance"]["references"]
                assert proposed == {"day_start": 9990, "week_start": 9960}, (
                    bridge.settings["@guidance"]["note"],
                    http.ledgers,
                )
                assert http.ledgers == 4 and not bridge.service.budget.ok
                assert not http.writes and not confirmations
                controls = proof["etapes"][1:]
                assert len(controls) == 43
                assert all(
                    row["mode"] == "OBSERVE" and not row["admis"] and row["budget"] is None
                    for row in controls
                )
                proof["capitaux_proposes"] = proposed
                write_trace()
                print(case, "43 observations · 4 lectures · jour 9 990 · semaine 9 960 · 0 envoi")
                return
            for _ in range(3):
                tick()
            # Les deux relevés lus au démarrage ne documentent pas le sommet corrigé.
            proposed = bridge.settings["@guidance"]["references"]
            assert proposed == {"day_start": 3199, "week_start": 3198}, (
                bridge.settings["@guidance"]["note"],
                http.ledgers,
            )
            assert http.ledgers == 2 and not bridge.service.budget.ok
            assert bridge.service.current_account.peak is None
            assert not bridge.inputs["peak"].text()
            proof["capitaux_proposes"] = proposed
            proof["lectures_apres_demande"] = http.ledgers
        for key in epics.values():
            candle(key, next(b for b in reversed(histories[key].bars) if b.minutes == 1))
            minute = next(b for b in collect(key).bars if b.minutes == 1)
            assert minute.ask and minute.ask[3] - minute.close == D("1.5")
        w.set_catalogue(cat)
        w.select(w._contract(epic))
        for bar in bars:
            if bar.minutes == 1:
                raw = {
                    f"{side}_{part}": str(v + shift)
                    for side, shift in (("BID", 0), ("OFR", D("1.5")))
                    for part, v in zip(("OPEN", "HIGH", "LOW", "CLOSE"), bar.ohlc, strict=True)
                }
                win.router.apply_chart_update(
                    ChartCandleUpdate(
                        epic,
                        "1MINUTE",
                        int(bar.start.timestamp() * 1000),
                        end_of_candle=True,
                        raw=raw,
                    )
                )
        bridge.check_status.click()
        if case == "achat":
            capture("preparation-initiale")
        # À la reprise, le premier contrat garde sa preuve documentée. Vérifier les
        # retraits sur un autre favori sans justificatifs, puis abandonner la saisie.
        review_epic = (
            next(i.epic for i in first.contracts if i.epic != epic) if case == "reprise" else epic
        )
        for idx, item in enumerate(first.contracts):
            if case != "ratio" and item.epic != review_epic:
                continue
            bridge.preparation.table.setCurrentCell(idx, 0)
            bridge.preparation.review.click()
            assert bridge.instrument.currentText() == item.epic
            values = dict(ASSUMPTIONS, day_start="3199", week_start="3198", peak="3210")
            if case == "frais":
                values["commission_open"] = "4.20"
            for key, field in bridge.inputs.items():
                field.setText(values.get(key, ""))
            bridge.minimum_only.setChecked(True)
            bridge.size_step_source.setText("Fiche fictive minimum contractuel admissible")
            bridge.capital_source.setText("Relevés fictifs et maximum contrôlé au 22/12/2026")
            assert bridge.verify_inputs.isEnabled(), bridge.assumptions_info.text()
            if case in ("achat", "reprise"):
                # Toute preuve retirée isolément doit rendre la confirmation impossible.
                proof["retraits"] = {}
                controls = [(bridge.inputs[k], FIELDS[k]) for k in values] + [
                    (bridge.capital_source, "source des capitaux"),
                    (bridge.size_step_source, "fiche de taille"),
                ]
                for field, reason in controls:
                    if case == "reprise" and field is bridge.capital_source:
                        # Refaire une saisie pour que la source soit exigée de nouveau.
                        peak = bridge.inputs["peak"]
                        peak.selectAll()
                        peak.insert("3211")
                        assert peak.isModified()
                    text = field.text()
                    field.clear()
                    assert not bridge.verify_inputs.isEnabled(), reason
                    assert bridge.assumptions_info.toolTip() == reason
                    proof["retraits"][reason] = bridge.assumptions_info.toolTip()
                    field.setText(text)
                    assert bridge.verify_inputs.isEnabled()
            if case == "reprise":
                continue
            bridge.verify_inputs.click()
            tick()
            assert item.epic in bridge.service.settings, bridge.service.notice
            assert not http.writes
        before = bridge.settings["@readiness"]
        selected = [i.epic for i in before.contracts if i.qualified]
        assert set(selected) == (set(epics.values()) if case == "ratio" else {epic}), (
            bridge.status.text(),
            [(i.epic, i.missing) for i in before.contracts],
        )
        assert bridge.service.desk.mode == Mode.OBSERVE and not confirmations
        assert bridge.service.budget.ok and bridge.service.budget.remaining == 16
        assert not bridge.service.desk.watches and not http.writes
        bridge.mode.setCurrentText(Mode.AUTO.value)
        bridge.apply.click()
        tick()
        ready = bridge.settings["@readiness"]
        assert len(confirmations) == 1
        assert ready.authorized and ready.usable == 16
        assert bridge.service.desk.mode == Mode.AUTO and not bridge.service.desk.watches
        assert f"{len(selected)}/4" in bridge.status.text()
        assert not http.writes
        proof["confirmations"] = len(confirmations)
        if case in ("avant-reprise", "reprise"):
            write_trace()
            return
        study = bridge.service.experiment
        assert not study.tech.used and not study.gpt.used
        for key in epics.values():
            assert len(study.bars[key, "M5"]) == 1
            assert len(study.bars[key, "M15"]) >= 4
            assert len(study.bars[key, "H1"]) >= 2
            assert len(study.bars[key, "H4"]) >= 2
        if case == "achat":
            capture("preparation-verifiee")
        bridge.tabs.setCurrentIndex(0)
        c._tick()
        wait_until(lambda: len(c.snapshots) == 5)
        c._tick()
        wait_until(lambda: c._research is None)
        assert len(replay.calls) == 2, c.status
        card = tick()
        assert card and "0/2" in card.progress, (c.status, bridge.status.text())
        packet = json.loads(replay.packets[-1]["input"])
        assert set(r["market"] for r in packet["dossier"]["markets"]) == set(epics)
        proof["dossier"] = packet["dossier_id"]
        proof["version_dossier"] = packet["prompt_version"]
        proof["choix_fictif"] = dict(
            marche=card.plan.market,
            action="WATCH",
            scenario=card.plan.scenario,
            identifiant=card.plan.scenario_id,
            direction=card.plan.direction,
            preuves=card.plan.evidence,
        )
        proof["sources"] = {r["market"]: r["selection_stats"] for r in packet["dossier"]["markets"]}
        proof["revision"] = card.plan.revision
        proof["idee"] = card.plan.plan_id
        assert card.plan.direction == ("SELL" if replay.sell else "BUY")
        closes = (8322, 8321) if replay.sell else (8316, 8318)
        for n, close in enumerate(closes, 1):
            for _ in range(5):
                t = replay.now()
                replay.elapsed += 60
                x = D(close)
                candle(epic, Bar(t, replay.now(), 1, x, x + 1, x - 1, x))
            live = [b for b in collect(epic).bars if b.minutes == 1 and b.start >= bars[-1].end]
            assert len(live) == n * 5
            histories[epic] = build_history(epic, "-", [*bars, *live], replay.now())
            deliver()
            http.price[epic] = D(close)
            assert f"{n}/2" in tick().progress
            assert not http.writes
        if case == "expiration":
            replay.elapsed += (card.plan.expires_at - replay.now()).total_seconds()
        http.drop = case == "perte"
        replay.elapsed += 1
        http.price[epic] = ask - D("1.5")
        card = tick()
        ticket = card.ticket
        if case in ("achat", "vente", "perte"):
            # One slot in this profile. It must disappear in the dispatch cycle,
            # even if the confirmation was lost and the reservation is unresolved.
            immediate = bridge.settings["@readiness"]
            assert not immediate.authorized and not immediate.ready_contracts
            assert not immediate.usable and "0/4" in bridge.status.text()
        if case == "expiration":
            assert card.ended and "Échéance atteinte" in card.reason
            assert not http.writes
        elif case == "minimum":
            assert ticket.minimum_risk == 30 and "Minimum trop risqué" in card.reason
        else:
            assert ticket and ticket.size == D(".5"), card.reason
        proof["ticket"] = {
            k: getattr(ticket, k, None)
            for k in (
                "entry",
                "spread",
                "size",
                "budget",
                "net",
                "risk",
                "ratio",
                "reasons",
                "minimum_risk",
                "cost",
                "gross",
            )
        }
        proof["ticket"].update(stop=card.plan.stop, limite=card.plan.target)
        w.chart_page._flush_chart_update()
        assert w.details.currentWidget() is bridge.panel
        assert w._followed_model.rowCount() == 4
        if case in ("achat", "vente", "ratio"):
            capture("bureau-" + str(ask))
        study = bridge.service.experiment
        assert len({study.scope, study.tech.scope, study.gpt.scope}) == 3
        proof["comparaison_virtuelle"] = {
            label: dict(Counter(e.kind for e in study.journal.events(portfolio.scope)))
            for label, portfolio in (("technique", study.tech), ("avec_avis", study.gpt))
        }
        feeds = study.journal.events(study.scope, kinds=("experiment",))
        proof["flux_temoins"] = dict(Counter(e.data["kind_name"] for e in feeds))
        assert {"bar", "quote", "advice"} <= set(proof["flux_temoins"])
        assert proof["comparaison_virtuelle"]["avec_avis"]["analysis"] > 0
        assert "analysis" not in proof["comparaison_virtuelle"]["technique"]
        if case in ("achat", "vente", "perte"):
            assert len(http.writes) == 1 and (ticket.net, ticket.risk) == (30, 15)
            (post,) = http.writes
            assert (post["direction"], post["stopLevel"], post["limitLevel"]) == (
                ("SELL", 8348, 8258) if replay.sell else ("BUY", 8290, 8380)
            )
            assert post["size"] == 0.5 and post["epic"] == epic
            opened = replay.now()
            if case == "perte":
                # Le transport a reçu le POST mais l'application n'a pas reçu la réponse.
                assert bridge.service.risk.commitments(bridge.service.current_account)
                assert post["dealReference"] in bridge.service.desk.pending
                replay.elapsed += 31
                card = tick()
            else:
                assert "protections confirmées" in card.reason
            assert ("GET", "/confirms") in http.reads
            assert bridge.service.desk.pending[post["dealReference"]]["protected"]
            assert len(http.rows) == 1
            # Rejouer la même décision et de nouveaux ticks ne doit pas doubler le POST.
            c.v2_result.emit(c.v2_book.history[-1])
            replay.elapsed += 1
            tick()
            assert len(http.writes) == 1 and len(http.rows) == 1
            bridge.stop.click()
            tick()
            assert bridge.service.desk.protect_only
            replay.elapsed += 1800
            http.price[epic] = D("8256.5") if replay.sell else D(8380)
            http.rows.clear()
            http.history.append(
                _transaction(
                    reference=DEAL,
                    dateUtc=replay.now().isoformat(),
                    openDateUtc=opened.isoformat(),
                    instrumentName="CFD fictif",
                    profitAndLoss="+30.50",
                    openLevel="8319",
                    closeLevel="8258" if replay.sell else "8380",
                    size="-0.5" if replay.sell else "+0.5",
                )
            )
            tick()
            assert not bridge.service.desk.pending
            assert not bridge.service.risk.commitments(bridge.service.current_account)
            assert len(bridge.service.log.rows(bridge.scope, ["soldé"])) == 1
            assert len(http.writes) == 1
        else:
            assert not http.writes and not bridge.service.desk.pending
            assert not bridge.service.log.rows(bridge.scope, ["envoi"])
            if case == "ratio":
                assert (ticket.net, ticket.risk) == (D("29.50"), D("15.50"))
                assert "ratio" in card.reason.lower()
            elif case == "frais":
                assert ticket.cost > D(".1") * ticket.gross
                assert "Frais excessifs" in card.reason
        write_trace()
    finally:
        if archive:
            archive.history_queue.finish_after_event_loop()
        if bridge:
            bridge.close()
        replay.close()
        app.processEvents()
