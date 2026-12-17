from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal

import pytest
from PyQt5 import QtWidgets

from trading_ig_assistant.adapters.ig_manual_demo import (
    PILOT_EPIC,
    DemoPosition,
    DemoWorkingOrder,
)
from trading_ig_assistant.app.config import AppConfig, IGEnvironment, load_config, save_config
from trading_ig_assistant.domain.adapter_contracts import OrderDirection
from trading_ig_assistant.domain.trading_preferences import (
    AccountTradingPreferences,
    ExposureLimitKind,
    TradingMode,
    TradingPreferences,
)
from trading_ig_assistant.services.portfolio_exposure import check_opening_exposure, pilot_notional
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.settings_page import SettingsPage

ACCOUNT = "SYNTH01"


def test_legacy_config_loads_public_watch_with_per_account_orders_disabled():
    config = AppConfig.from_mapping({"environment": "live"})

    assert config.trading_preferences.public_watch
    assert config.trading_preferences.ai_daily_limit == 0
    assert not config.trading_preferences.x_enabled
    assert not config.trading_preferences.tavily_enabled
    assert config.trading_preferences.account("live", ACCOUNT).mode is TradingMode.READ_ONLY


@pytest.mark.parametrize("legacy_watch_enabled", [False, True])
def test_config_upgrade_preserves_the_explicit_public_watch_choice(tmp_path, legacy_watch_enabled):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({
            "market_intelligence": {"watch_auto_start": legacy_watch_enabled},
            "api_providers": {"openai": {"enabled": True}, "tavily": {"enabled": True}},
        }),
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.trading_preferences.public_watch is legacy_watch_enabled
    assert config.trading_preferences.ai_daily_limit == 0
    assert all(config.api_providers[name].enabled for name in ("openai", "tavily"))

    config.trading_preferences = replace(
        config.trading_preferences, public_watch=not legacy_watch_enabled,
    )
    save_config(config, path)
    assert load_config(path).trading_preferences == config.trading_preferences


def test_preferences_roundtrip_decimal_and_isolate_same_account_id_across_environments(tmp_path):
    preferences = TradingPreferences(ai_daily_limit=4).with_account(
        "demo", ACCOUNT,
        AccountTradingPreferences(
            mode=TradingMode.AUTOMATIC,
            limit_kind=ExposureLimitKind.AMOUNT,
            max_amount=Decimal("7500.01"),
            approved_strategies=("breakout",),
        ),
    )
    path = tmp_path / "config.json"
    save_config(AppConfig(trading_preferences=preferences), path)

    reloaded = load_config(path).trading_preferences
    assert reloaded == preferences
    assert reloaded.account("demo", "SYNTH69").mode is TradingMode.READ_ONLY
    assert reloaded.account("live", ACCOUNT).mode is TradingMode.READ_ONLY
    text = path.read_text(encoding="utf-8")
    assert ACCOUNT not in text
    assert '"7500.01"' in text


@pytest.mark.parametrize(
    "patch",
    [
        {"approved_strategies": ["unknown"]},
        {"approved_strategies": []},
        {"max_amount": "NaN"},
        {"max_positions": True},
        {"max_positions": 0},
    ],
)
def test_invalid_persisted_trading_preferences_fail_closed(patch):
    requested = AccountTradingPreferences(
        mode=TradingMode.AUTOMATIC, approved_strategies=("breakout",)
    ).to_file_dict()
    requested.update(patch)

    fallback = AccountTradingPreferences.from_mapping(requested)

    assert fallback == AccountTradingPreferences()


def _position() -> DemoPosition:
    return DemoPosition(
        "POSITION-1", "REF-P1", PILOT_EPIC, OrderDirection.BUY,
        Decimal("0.5"), "EUR", Decimal("8000"), Decimal("7900"), Decimal("8200"),
        False, False, "INDICES", Decimal("1"), "TRADEABLE",
    )


def _working_order() -> DemoWorkingOrder:
    return DemoWorkingOrder(
        "WORKING-1", PILOT_EPIC, OrderDirection.SELL, Decimal("0.5"), "EUR",
        Decimal("8020"), "LIMIT", Decimal("100"), Decimal("200"), "GOOD_TILL_CANCELLED",
        None, False, False, "INDICES", "-",
    )


def test_position_cap_counts_broker_working_orders_and_blocks_pending_reconciliation():
    policy = AccountTradingPreferences(max_positions=2)
    exposure = dict(
        currency="EUR", positions=[_position()], working_orders=[_working_order()],
        unresolved_count=0, new_exposure=None,
    )
    result = check_opening_exposure(policy, **exposure)
    assert (result.allowed, result.reason, result.current_count) == (False, "position_cap", 2)

    policy = replace(policy, max_positions=3)
    assert check_opening_exposure(policy, **exposure).allowed
    exposure["unresolved_count"] = 1
    result = check_opening_exposure(policy, **exposure)
    assert (result.allowed, result.reason, result.current_count) == (
        False, "exposure_unresolved", 3
    )


def test_amount_cap_counts_attested_gross_notional_and_accepts_exact_limit():
    policy = AccountTradingPreferences(
        limit_kind=ExposureLimitKind.AMOUNT, max_amount=Decimal("12045")
    )
    mark = Decimal("8030")
    exposure = dict(
        currency="EUR", positions=[_position()], working_orders=[_working_order()],
        unresolved_count=0, new_exposure=pilot_notional(Decimal("0.5"), Decimal("8020"), mark=mark),
        mark=mark,
    )
    allowed = check_opening_exposure(policy, **exposure)
    assert (allowed.allowed, allowed.current_amount, allowed.current_count) == (
        True, Decimal("8030"), 2,
    )

    smaller = replace(policy, max_amount=Decimal("12044.99"))
    assert check_opening_exposure(smaller, **exposure).reason == "amount_cap"
    exposure["positions"] = [_position(), replace(_position(), epic="UNVERIFIED")]
    assert check_opening_exposure(policy, **exposure).reason == "exposure_unavailable"
    exposure["positions"] = None
    assert check_opening_exposure(policy, **exposure).reason == "exposure_unavailable"


@pytest.mark.parametrize("currency", ("EUR", "USD"))
def test_settings_edit_and_save_the_active_account_and_data_permissions(tmp_path, currency):
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    path = tmp_path / "config.json"
    config = AppConfig()
    page = SettingsPage(
        LanguageManager(), config,
        save_trading_preferences=lambda value: save_config(
            AppConfig(trading_preferences=value), path
        ),
    )
    assert application is not None
    assert page.tabs.tabText(0) == "Automatisation"
    panel = page.automation
    assert panel is not None and not panel.mode.isEnabled()
    assert "DEMO ou LIVE" in panel._account.text()
    assert "commun à DEMO et LIVE" in panel._data_group.title()
    page.set_trading_account(IGEnvironment.DEMO, ACCOUNT, currency)
    assert f"({currency})" in panel._amount_label.text()
    assert panel._account.text().startswith("IG DEMO")
    panel.mode.setCurrentIndex(panel.mode.findData(TradingMode.AUTOMATIC.value))
    panel.limit_kind.setCurrentIndex(panel.limit_kind.findData(ExposureLimitKind.AMOUNT.value))
    panel.max_amount.setText("5000,50")
    panel.save.click()
    assert not path.exists()

    panel.strategies["breakout"].setChecked(True)
    panel.ai_daily_limit.setValue(2)
    panel.save.click()
    observed = load_config(path).trading_preferences
    assert observed.account("demo", ACCOUNT).mode is TradingMode.AUTOMATIC
    assert observed.account("demo", ACCOUNT).max_amount == Decimal("5000.50")
    assert observed.ai_daily_limit == 2
    page.set_trading_account(IGEnvironment.LIVE, ACCOUNT, "EUR")
    assert panel._account.text().startswith("IG LIVE")
    assert "(EUR)" in panel._amount_label.text()
    assert panel.mode.currentData() == TradingMode.READ_ONLY.value
    assert panel.ai_daily_limit.value() == 2

    panel.mode.setCurrentIndex(panel.mode.findData(TradingMode.MANUAL.value))
    panel.max_positions.setValue(3)
    panel.save.click()
    after_live_save = load_config(path).trading_preferences
    assert after_live_save.account("demo", ACCOUNT) == observed.account("demo", ACCOUNT)
    assert after_live_save.account("live", ACCOUNT).max_positions == 3
    assert after_live_save.ai_daily_limit == 2
    page.set_trading_account(IGEnvironment.DEMO, ACCOUNT, "EUR")
    assert panel.mode.currentData() == TradingMode.AUTOMATIC.value
    panel.mode.setCurrentIndex(panel.mode.findData(TradingMode.READ_ONLY.value))
    panel.max_amount.setText("invalide")
    panel.save.click()
    revoked = load_config(path).trading_preferences.account("demo", ACCOUNT)
    assert revoked.mode is TradingMode.READ_ONLY
    page.close()
