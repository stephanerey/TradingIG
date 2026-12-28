"""Vérification hors ligne des champs financiers de la vraie page de réglages."""

from decimal import Decimal

import pytest
from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.ui.shell.decision_v2 import DecisionBinding


@pytest.fixture
def form():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    bridge = DecisionBinding.__new__(DecisionBinding)
    QtCore.QObject.__init__(bridge)
    bridge.scope = "DEMO:test"
    bridge.settings = {
        "@guidance": {
            "day": "2026-12-23",
            "partial_references": {"day_start": Decimal("9012.45")},
            "peak_floor": Decimal("9100.501"),
            "note": "Solde et historique du jour disponibles",
            "ONE": ("-", {}, {}),
            "TWO": ("-", {}, {}),
        },
    }
    bridge.commands = []
    bridge.queue = bridge.commands.append
    page = bridge._parameters()
    bridge.instrument.addItems(["ONE", "TWO"])
    yield bridge
    page.close()
    app.processEvents()
    assert not bridge.commands


def test_day_only_and_peak_floor_remain_unconfirmed(form):
    assert "Solde et historique du jour" in form.capital_info.text()
    assert "9 100,51 €" in form.capital_info.text()
    assert form.inputs["day_start"].text() == "9012,45"
    assert "semaine à vérifier" in form.inputs["day_start"].toolTip()
    assert not form.inputs["week_start"].text()
    assert not form.inputs["peak"].text()
    assert not form.save_capital.isEnabled()
    assert "" not in form.settings


def test_account_edits_survive_quote_and_contract_changes_only_within_scope(form):
    form.inputs["week_start"].insert("8990")
    form.inputs["peak"].insert("9400")
    info = form.settings["@guidance"]
    info.update(partial_references={}, references={"week_start": Decimal("8980")})
    form._load(refresh=True)
    form.instrument.setCurrentText("TWO")
    assert form.inputs["week_start"].text() == "8990"
    assert form.inputs["peak"].text() == "9400"
    form.scope = "DEMO:another"
    form._load()
    assert form.inputs["week_start"].text() == "8980"
    assert not form.inputs["peak"].text()
    form.inputs["peak"].insert("9800")
    info["day"] = "2026-12-24"
    form._load(refresh=True)
    assert not form.inputs["peak"].text()


def test_saved_capital_takes_precedence_over_suggestions(form):
    form.settings[""] = {
        "day_start": Decimal("9120"),
        "week_start": Decimal("9100"),
        "peak": Decimal("9250"),
    }
    form._load(refresh=True)
    assert form.inputs["day_start"].text() == "9120"
    assert form.inputs["peak"].text() == "9250"
    assert form.save_capital.isEnabled()
    assert "9 100,51" not in form.capital_info.text()


def test_quantity_step_needs_current_proof_and_manual_edits_are_preserved(form):
    info = form.settings["@guidance"]
    form.settings["ONE"] = {"day": info["day"], "expiry": "-", "size_step": Decimal("0.3")}
    form._load(refresh=True)
    step = form.inputs["size_step"]
    assert not step.text() and not step.isReadOnly()
    assert "quantité minimale ne suffit pas" in form.assumptions_info.text()
    step.insert("0,2")
    form.size_step_source.insert("Fiche fictive du 23 décembre")
    form._load(refresh=True)
    assert step.text() == "0,2"
    assert form.size_step_source.text()
    info["ONE"] = ("-", {"size_step": Decimal("0.1")}, {"size_step": "Fiche vérifiée"})
    form._load(refresh=True)
    assert step.text() == "0,1" and step.isReadOnly()
    assert step.toolTip() == "Fiche vérifiée"
    assert not form.size_step_source.isEnabled()
    info["ONE"] = ("-", {}, {})
    form._load(refresh=True)
    assert not step.text() and not step.isReadOnly()
    assert form.size_step_source.isEnabled() and not form.size_step_source.text()
    assert not form.verify_inputs.isEnabled()


def test_minimum_checkbox_resets_on_changed_amount_or_published_step(form):
    info = form.settings["@guidance"]
    info["minimum"] = {"ONE": Decimal("0.2")}
    form._load(refresh=True)
    form.minimum_only.click()
    form.size_step_source.insert("Fiche fictive du 23 décembre")
    form._load(refresh=True)
    assert form.minimum_only.isChecked() and "0,2" in form.minimum_only.text()
    assert not form.inputs["size_step"].isEnabled()
    info["minimum"]["ONE"] = Decimal("0.3")
    form._load(refresh=True)
    assert not form.minimum_only.isChecked() and not form.size_step_source.text()
    form.minimum_only.click()
    info["ONE"][1]["size_step"] = Decimal("0.1")
    form._load(refresh=True)
    assert not form.minimum_only.isChecked() and not form.minimum_only.isEnabled()
    assert form.inputs["size_step"].isEnabled() and form.inputs["size_step"].isReadOnly()
