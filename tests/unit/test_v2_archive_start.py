"""V2 ignores old technical plans but still restores the consulted history."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from PyQt5 import QtCore

from trading_ig_assistant.app.qt_market_plans_controller import _ArchiveWorker
from trading_ig_assistant.domain.market_navigation import INITIAL_IG_REFERENCE_EPICS
from trading_ig_assistant.domain.markets import CanonicalUnderlyingId
from trading_ig_assistant.persistence.repositories import MarketCandleRepository
from trading_ig_assistant.services.market_plan_journal import MarketPlanJournal


@pytest.mark.parametrize("v2", [True, False])
@pytest.mark.parametrize("recover", [True, False])
def test_archive_recovery_only_reads_technical_revisions_for_legacy(v2, recover):
    parent = QtCore.QObject()
    parent._read_serial = parent._budget_serial = 0
    parent._budget = Mock()
    parent._preferences = SimpleNamespace(ai_daily_limit=100)
    parent._now = lambda: datetime(2026, 12, 22, 18, tzinfo=UTC)
    parent._cached = None
    parent.seance = SimpleNamespace(v2_monitoring=v2, _loaded={})
    parent.config = SimpleNamespace(product_market_bindings=())
    variant = "EN.D.CL.FWE3.IP"
    parent.followed = (variant,)
    parent.contract_snapshots = {}
    journal = Mock(spec=MarketPlanJournal)
    journal.recent_analyses.return_value = journal.recent_indicators.return_value = ()
    journal.recover.return_value = ()
    candles = Mock(spec=MarketCandleRepository)
    candles.load_latest.return_value = ()
    worker = _ArchiveWorker(
        candle_repo=candles,
        journal=journal,
        session=(1, "demo", "fixture"),
        references=INITIAL_IG_REFERENCE_EPICS,
        read_minutes=True,
        recover=recover,
        pending=(),
        activity_journal=None,
        parent=parent,
    )
    # A worker must use its captured mode rather than consulting Qt during the read.
    parent.seance.v2_monitoring = not v2
    worker.run()
    assert not worker.read_failed and not worker.indicators_failed
    scope = "plans:demo:fixture"
    markets = tuple(m for m, _ in INITIAL_IG_REFERENCE_EPICS)
    expected = []
    if not v2:
        if recover:
            expected.append(call(scope, markets, origins=("technical",)))
        expected.append(
            call(
                f"{scope}:variant:{variant}",
                (CanonicalUnderlyingId.US_CRUDE,),
                origins=("technical",),
            )
        )
    assert journal.recover.call_args_list == expected
    assert journal.recent_indicators.call_count == int(recover)
    assert journal.recent_analyses.call_count == int(recover)
    assert candles.load_latest.call_count == len(markets)
    for reader in (journal.recent_simulations, journal.recent_outcomes):
        assert reader.call_args_list == [call(scope, market) for market in markets]
