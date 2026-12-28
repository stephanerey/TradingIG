"""Public contract fixtures and offscreen desktop, with no broker transport."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from PyQt5 import QtWidgets
from test_demo_night_cfd_details import DEMO, GOLD, IEN, LIVE, OIL, PILOT_EPIC, night_cfd_details

from trading_ig_assistant.app.projections.catalogue import CatalogueVM
from trading_ig_assistant.app.projections.common import Availability
from trading_ig_assistant.app.qt_catalogue_controller import _merge_followed_details
from trading_ig_assistant.domain.instruments import MarketDetails
from trading_ig_assistant.services.session_history import Bar
from trading_ig_assistant.ui.pages.indicators_v2 import IndicatorsV2
from trading_ig_assistant.ui.shell.decision_v2 import DecisionBinding
from trading_ig_assistant.v2.funding import contract_of, floors, guidance, matches
from trading_ig_assistant.v2.runtime import FIELDS, Session

NOW = datetime(2026, 12, 22, 18, 45, tzinfo=UTC)
CONFIG = NS(
    trading_preferences=NS(), scanner_execution_costs=NS(cash_or_dfb_fee_per_unit_per_side=D(0))
)


def product(epic, expiry=None, env=DEMO, margin=None, unit="POINTS", step=None):
    raw = night_cfd_details(epic)
    if expiry:
        raw["instrument"]["expiry"] = expiry
    if margin:
        raw["instrument"].update(margin)
    if step:
        raw["dealingRules"]["dealSizeIncrement"] = {"unit": "POINTS", "value": step}
    raw["snapshot"]["marketStatus"] = "OFFLINE"
    raw["dealingRules"]["minNormalStopOrLimitDistance"].update(
        unit=unit, value={PILOT_EPIC: 4, IEN: 4, GOLD: 1, OIL: 24}[epic]
    )
    job = NS(
        generation=1,
        received_at=NOW,
        summaries=(),
        connection=NS(
            adapter=None,
            environment=env,
            current_account_id="TEST",
            accounts=(NS(account_id="TEST", account_type="CFD", currency="EUR"),),
        ),
        details={epic: MarketDetails(epic, "", raw)},
    )
    return _merge_followed_details(CatalogueVM(1, None, (), Availability.READY, NOW), job).rows[0]


@pytest.mark.parametrize("epic,minimum", [(PILOT_EPIC, 4), (IEN, 4), (GOLD, 1), (OIL, 24)])
def test_verified_minimum_never_fabricates_a_step_fee_or_tradeable_status(epic, minimum):
    row = product(epic, "APR-27" if epic == OIL else None)
    assert contract_of(row)
    hints, sources = guidance(row, CONFIG)
    assert hints["min_stop"] == hints["min_limit"] == minimum
    assert "IG" in sources["min_stop"]
    assert row.status == "OFFLINE"
    assert ("conversion" in hints) == (epic in (PILOT_EPIC, OIL))
    assert not (
        {"size_step", "commission_open", "commission_close", "financing", "margin_per_unit"}
        & hints.keys()
    )


def test_rollover_never_reuses_foreign_expiry_or_environment():
    old, new = product(OIL, "JAN-27"), product(OIL, "APR-27")
    assert old.cfd_terms and new.cfd_terms
    assert not contract_of(replace(new, cfd_terms=old.cfd_terms))
    assert not product(OIL, "APR-27", LIVE).cfd_terms
    assert not product(OIL, "DEC-28").cfd_terms
    assert not matches({"day": "x", "expiry": "JAN-27"}, "x", "APR-27")
    assert not matches({"day": "x"}, "x", "APR-27")
    assert matches({"day": "x"}, "x", "-")
    assert not matches({"day": "x"}, "y", "-")


def test_published_percent_uses_the_largest_band_at_ask_and_does_not_reduce_provisions():
    row = product(
        PILOT_EPIC,
        margin={
            "marginFactor": 5,
            "marginFactorUnit": "PERCENTAGE",
            "marginDepositBands": [{"margin": 9}],
        },
        step="0.1",
    )
    hints, _ = guidance(row, CONFIG, D("8100.01"))
    assert hints["size_step"] == D("0.1")
    assert hints["margin_per_unit"] == D("729.01")
    cfg = dict(hints, min_stop=D(2), min_limit=D(8))
    raised = floors(row, cfg, D("8200"), D(1))
    assert raised["margin_per_unit"] == 738
    assert raised["min_stop"] == 4 and raised["min_limit"] == 8
    assert floors(row, cfg, D("8000"), D(1))["margin_per_unit"] == D("729.01")
    assert not floors(row, {}, D(8100), D(1))
    assert cfg["min_stop"] == 2


def test_foreign_margin_requires_rate_and_unknown_units_are_not_inferred():
    raw = {"marginFactor": 5, "marginFactorUnit": "PERCENTAGE"}
    row = product(GOLD, margin=raw, unit="PERCENTAGE")
    assert not guidance(row, CONFIG, D("3000"))[0]
    assert guidance(row, CONFIG, D(3000), D("0.95"))[0] == {"margin_per_unit": D("142.50")}
    for bad in (
        {"marginFactorUnit": "POINTS"},
        {"marginFactor": "NaN"},
        {"marginDepositBands": [{}]},
    ):
        assert product(GOLD, margin=raw | bad).cfd_margin_percent is None


def test_rest_backfill_cannot_trigger_or_change_live_experiment():
    b = Bar(NOW - timedelta(minutes=5), NOW, 5, D(20), D(21), D(19), D(20), source="REST")
    h = NS(bars=(b,), basis="BID", epic=OIL)
    s = NS(
        histories={},
        guard=NS(context=lambda *_: ([],)),
        desk=NS(watches={OIL: object()}),
        stamps={},
        experiment=Mock(),
    )
    Session._history(s, "OIL", h, NOW)
    assert not s.stamps
    assert not s.experiment.mock_calls


def test_draft_survives_refresh_and_does_not_follow_the_epic_to_next_expiry():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    s = NS(
        instrument=QtWidgets.QComboBox(),
        inputs={k: QtWidgets.QLineEdit() for k in FIELDS},
        assumptions_info=QtWidgets.QLabel(),
        capital_info=QtWidgets.QLabel(),
        _capital_key=None,
        verify_inputs=QtWidgets.QPushButton(),
        size_step_source=QtWidgets.QLineEdit(),
        minimum_only=QtWidgets.QCheckBox(),
        hypothetical=QtWidgets.QCheckBox(),
        distance_until=QtWidgets.QLineEdit(),
        capital_source=QtWidgets.QLineEdit(),
        _shown_minimum=None,
        size_step_until=QtWidgets.QLineEdit(),
        save_capital=QtWidgets.QPushButton(),
        scope="scope",
        _input_key=None,
    )
    s.instrument.addItem(OIL)
    s._input_status = lambda: DecisionBinding._input_status(s)
    s.settings = {
        "@guidance": {"day": "today", OIL: ("JAN-27", {"min_stop": D(6)}, {"min_stop": "IG"})}
    }
    DecisionBinding._load(s)
    assert s.inputs["min_stop"].text() == "6" and "IG" in s.inputs["min_stop"].toolTip()
    assert "compléter" in s.assumptions_info.text()
    s.inputs["min_stop"].setText("35")
    s.inputs["min_stop"].setModified(True)
    s.settings["@guidance"]["references"] = {"day_start": D("3200")}
    DecisionBinding._load(s, refresh=True)
    assert s.inputs["min_stop"].text() == "35" and s.inputs["day_start"].text() == "3200"
    s.settings["@guidance"][OIL] = ("APR-27", {"min_stop": D(24)}, {"min_stop": "IG"})
    DecisionBinding._load(s, refresh=True)
    assert s.inputs["min_stop"].text() == "24"
    assert s.inputs["size_step"].text() == "" and "APR-27" in s.assumptions_info.text()
    app.processEvents()


def test_indicative_chart_is_ephemeral_account_and_expiry_specific():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    page = IndicatorsV2(now=lambda: NOW)
    try:
        row = product(OIL, "APR-27")
        page.set_favorites({"US_OIL": [OIL]})
        page.controller = NS(
            catalogue=(row,),
            _session=(1, "demo", "masked"),
            followed=(OIL,),
            _stream_live=True,
            v2_book=page._book,
            quotes={},
            analysis_status="",
            v2_technical={
                OIL: (
                    "APR-27",
                    {
                        k: {"bars": 3, "observed_trend": "↑", "observed_count": 30}
                        for k in ("M5", "M15", "H1", "H4")
                    },
                )
            },
        )
        page.book.last_errors["US_OIL"] = (NOW, ("TIMEOUT",))
        page.frame.setCurrentText("M1 indicatif")
        bar = NS(
            epic=OIL,
            bid=NS(timestamp=NOW, close=8150),
            currency="EUR",
            series="one",
            expiry="APR-27",
            account_ref="other",
        )
        page.add_indicative(bar)
        assert not page._indicative
        bar.account_ref = "masked"
        bar.expiry = "JAN-27"
        page.add_indicative(bar)
        assert not page._indicative
        bar.expiry = "APR-27"
        page.add_indicative(bar)
        page.add_indicative(bar)
        page.refresh()
        assert len(page.chart.listDataItems()) == 1
        assert "H1 ↑*" in page.table.item(0, 2).text()
        assert "Délai IA" in page.table.item(0, 6).text()
        assert "non négociable" in page.detail.toPlainText()
        assert len(page._indicative[OIL, "APR-27"]) == 1
        page.reset_indicative()
        assert not page.chart.listDataItems()
    finally:
        page.close()
        page.deleteLater()
        app.processEvents()
