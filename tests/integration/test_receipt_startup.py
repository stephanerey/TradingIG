"""Démarrage Qt complet et reconnexion DÉMO sur un profil ancien entièrement fictif."""

import json
import socket

import pytest
from PyQt5 import QtWidgets

from tests.unit.test_gui_v2_trading_workspace_shell import _EmptyIGProfiles, _wait_for
from tests.unit.test_ig_manual_demo import ACCOUNT, _rest
from tests.unit.test_v2_account_refresh import Gateway
from trading_ig_assistant import __version__
from trading_ig_assistant.adapters.credentials import InMemoryApiKeyStore
from trading_ig_assistant.app import qt_catalogue_controller
from trading_ig_assistant.app.config import IGEnvironment, followed_product_scope_key, load_config
from trading_ig_assistant.app.projections.account_projection import build_account_header_projection
from trading_ig_assistant.app.runtime.ig_session_runtime import ActiveIGConnection
from trading_ig_assistant.app.runtime.trading_runtime import TradingRuntime
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.trading_preferences import TradingMode
from trading_ig_assistant.ui.shell import decision_v2
from trading_ig_assistant.ui.shell import main_window_v2 as gui
from trading_ig_assistant.v2.dealing import Desk, Mode
from trading_ig_assistant.v2.runtime import Session


def _legacy_profile(path, favorites):
    # Anciennes clés de profil et de veille, préférence d'automatisation préexistante.
    legacy = {
        "ig_username": "fictif",
        "selected_account_id": ACCOUNT,
        "read_only": False,
        "enable_live_trading": True,
        "api_providers": {"gdelt": {"enabled": False}},
        "market_intelligence": {"watch_auto_start": False},
        "followed_product_epics": {followed_product_scope_key("demo", ACCOUNT): list(favorites)},
        "trading_preferences": {
            "accounts": {
                "demo:" + opaque_ig_account_ref(ACCOUNT): {
                    "mode": "automatic",
                    "approved_strategies": ["breakout"],
                    "max_positions": 3,
                }
            },
            "ai_daily_limit": 127,
        },
    }
    path.write_text(json.dumps(legacy), encoding="utf-8")


def _assert_migration(config, favorites):
    profile = config.connection_profiles[IGEnvironment.DEMO]
    assert profile.identifier == "fictif" and profile.selected_account_id == ACCOUNT
    assert config.followed_epics_for("demo", ACCOUNT) == favorites
    prefs = config.trading_preferences
    assert not prefs.public_watch and prefs.ai_daily_limit == 127
    demo = prefs.account("demo", ACCOUNT)
    assert demo.mode == TradingMode.AUTOMATIC and demo.max_positions == 3
    assert demo.approved_strategies == ("breakout",)
    assert prefs.account("live", ACCOUNT).mode == TradingMode.READ_ONLY
    assert config.read_only and not config.enable_live_trading


def _observe_twice(window, gateway):
    bridge = window.decisions
    assert bridge._timer.isActive() and bridge.plans.seance._timer.isActive()
    bridge._timer.stop()
    service = bridge.service
    runtime = service.runtime
    assert runtime.active_ig_connection is None and not runtime.manual_live_enabled
    assert bridge.mode.currentText() == Mode.OBSERVE.value and not bridge.apply.isEnabled()

    def cycle():
        plans = bridge.plans
        plans.set_session(runtime.read_account_header())
        if runtime.active_ig_connection:
            plans.set_followed(window._config.followed_epics_for("demo", ACCOUNT))
        plans.seance.poll()
        bridge.poll()
        assert bridge.future is not None
        result = bridge.future.result(timeout=5)
        bridge.future = None
        return result

    try:
        for index in (1, 2):
            gateway.advance(index * 60)
            rest = _rest(gateway)
            conn = ActiveIGConnection(IGEnvironment.DEMO, ACCOUNT, rest.get_accounts(), rest)
            runtime.replace_ig_connection_for_legacy_migration(conn)
            generation = runtime.begin_generation()
            runtime.publish_account_header(
                build_account_header_projection(
                    generation_id=generation,
                    account=conn.accounts[0],
                    environment="demo",
                    execution_mode="PAPER",
                    open_positions_count=0,
                    rest_status="connected",
                    stream_status="live",
                    ai_status="not_configured",
                    generated_at_utc=gateway.now,
                )
            )
            result = cycle()
            assert service.identity == (generation, "demo", opaque_ig_account_ref(ACCOUNT))
            bridge.render(result)
            assert result[3].confirmed and result[3].reconciled
            assert result[7]["@readiness"].preference == TradingMode.AUTOMATIC.value
            assert service.desk.mode == result[2] == Mode.OBSERVE
            assert window.account_header.authority_v2 == bridge.mode.currentText() == "Observation"
            assert bridge.status.text().startswith("Observation")
            events = service.log.rows(result[0], ["ouverture de séance"])
            assert len(events) == index
            assert all(e["payload"]["value"] == Mode.OBSERVE.value for e in events)
            runtime.replace_ig_connection_for_legacy_migration(None)
            runtime.begin_generation()
            assert cycle() is None
            assert service.desk is None and not service.valid
    finally:
        runtime.replace_ig_connection_for_legacy_migration(None)


@pytest.mark.parametrize("favorites", [("IX.D.CAC.IMF.IP",), ()], ids=("france-40", "no-favorites"))
def test_real_v2_startup_migrated_profile_and_reconnection(tmp_path, monkeypatch, favorites):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    before = set(app.topLevelWidgets())
    profile = tmp_path / "settings.json"
    _legacy_profile(profile, favorites)
    gateway = Gateway()
    attempts = []
    simulated = []
    request = gateway.request

    def record(method, url, **kwargs):
        simulated.append((method, url.rsplit("/", 1)[-1]))
        return request(method, url, **kwargs)

    monkeypatch.setattr(gateway, "request", record)

    def forbidden(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("Aucun transport externe ni armement autorisé")

    monkeypatch.setattr(Desk, "activate", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.delenv("TRADINGIG_X_BEARER_TOKEN", raising=False)
    monkeypatch.setattr(gui, "configure_logging", lambda: None)
    monkeypatch.setattr(gui, "emit_session_banner", lambda: None)
    monkeypatch.setattr(gui, "default_config_path", lambda: profile)
    monkeypatch.setattr(gui, "default_paper_database_path", lambda: tmp_path / "trade.db")
    monkeypatch.setattr(
        qt_catalogue_controller, "default_discovery_cache_path", lambda _: tmp_path / "cache.json"
    )
    monkeypatch.setattr(gui, "KeyringApiKeyStore", InMemoryApiKeyStore)
    monkeypatch.setattr(gui, "KeyringCredentialStore", _EmptyIGProfiles)
    monkeypatch.setattr(gui, "official_market_watch_sources", tuple)
    monkeypatch.setattr(gui, "market_watch_discovery_sources", lambda **kwargs: ())
    monkeypatch.setattr(
        gui,
        "TradingRuntime",
        lambda **kwargs: TradingRuntime(now_provider=lambda: gateway.now, **kwargs),
    )
    monkeypatch.setattr(
        decision_v2, "Session", lambda *args: Session(*args, clock=lambda: gateway.now)
    )

    def event_loop():
        (window,) = [
            w for w in app.topLevelWidgets() if isinstance(w, gui.MainWindowV2) and w not in before
        ]
        try:
            assert window.isVisible() and window.router.current_key == "dashboard"
            assert f"v{__version__}" in window.windowTitle()
            _assert_migration(window._config, favorites)
            monkeypatch.setattr(window.decisions.plans, "_now", lambda: gateway.now)
            _observe_twice(window, gateway)
        finally:
            window.close()
            _wait_for(lambda: not window.isVisible())
            window.decisions.service.health.close()
            window.decisions.service.risk.close()
        return 0

    palette, style = app.palette(), app.styleSheet()
    monkeypatch.setattr(app, "exec", event_loop)
    try:
        assert gui.run_gui_v2() == 0
        assert gateway.reads == 2 and not attempts
        assert sorted(simulated) == sorted(
            [("GET", "accounts"), ("GET", "positions"), ("GET", "workingorders")] * 2
        )
        persisted = json.loads(profile.read_text(encoding="utf-8"))
        assert persisted["connection_profiles"]["demo"]["selected_account_id"] == ACCOUNT
        assert persisted["trading_preferences"]["public_watch"] is False
        assert persisted["enable_live_trading"] is False and persisted["read_only"] is True
        _assert_migration(load_config(profile), favorites)
    finally:
        app.setStyleSheet(style)
        app.setPalette(palette)
