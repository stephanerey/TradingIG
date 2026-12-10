from datetime import UTC, datetime, timedelta
from threading import Event, get_ident

from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.qt_research_read_model_controller import ResearchReadModelController
from trading_ig_assistant.domain.market_data import opaque_ig_account_ref
from trading_ig_assistant.domain.proposal_scanner_audit import (
    ObservedScannerDraft,
    ScannerProposalReviewAudit,
    ScannerProposalReviewStep,
)


class _ResearchReadStub:
    def __init__(self) -> None:
        self.started = Event()
        self.release = Event()
        self.dashboard_calls = []
        self.saved_observations = []

    def dashboard(self, *, environment, account_id):
        self.dashboard_calls.append((environment, account_id, get_ident()))
        if account_id == "first":
            self.started.set()
            self.release.wait(timeout=5)
        return account_id

    def data_quality(self, *, environment, account_id):
        return (account_id,)

    def strategy_lab(self):
        return ()

    def record_scanner_draft(self, event):
        self.saved_observations.append((event, get_ident()))


def _wait_for(check):
    timer = QtCore.QElapsedTimer()
    timer.start()
    while not check() and timer.elapsed() < 3000:
        QtTest.QTest.qWait(5)
    assert check()


def test_research_refresh_is_off_thread_and_discards_previous_account_results():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    owner = QtCore.QObject()
    service = _ResearchReadStub()
    controller = ResearchReadModelController(service, owner)
    snapshots = []
    controller.dashboard_changed.connect(snapshots.append)
    try:
        controller.set_scope("demo", "first")
        _wait_for(service.started.is_set)
        controller.set_scope("live", "second")
        controller.refresh_dashboard()
        assert snapshots == [None, None]
        service.release.set()
        _wait_for(lambda: snapshots == [None, None, "second"])
        assert [(env, account) for env, account, _thread in service.dashboard_calls] == [
            ("demo", "first"),
            ("live", "second"),
        ]
        assert all(thread != get_ident() for _env, _account, thread in service.dashboard_calls)
    finally:
        service.release.set()
        _wait_for(controller.close)
        app.processEvents()


def test_closing_drains_queued_scanner_review_on_worker():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    owner = QtCore.QObject()
    service = _ResearchReadStub()
    controller = ResearchReadModelController(service, owner)
    closed = []
    controller.ready_to_close.connect(lambda: closed.append(True))
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    draft_id = "scanner-draft:" + "1" * 32
    before_news = ScannerProposalReviewStep(
        now, "waiting", ("CALENDAR_HOLD",), now + timedelta(hours=1), None, False, None,
    )
    observation = ObservedScannerDraft(
        1, "demo", opaque_ig_account_ref("first"), "TEST.EPIC", "breakout", now,
        now + timedelta(minutes=5),
        ScannerProposalReviewAudit("test:signal", "test:signal", (before_news,), draft_id),
    )
    try:
        controller.set_scope("demo", "first")
        _wait_for(service.started.is_set)
        controller.observe_scanner_draft(observation)
        controller.observe_scanner_draft(observation)
        controller.set_scope("live", "second")
        assert not controller.close()
        assert service.saved_observations == []
        service.release.set()
        _wait_for(lambda: bool(closed))
        ((event, thread),) = service.saved_observations
        assert thread != get_ident()
        assert event.account_ref == f"demo:{opaque_ig_account_ref('first')}"
        assert event.correlation_id == draft_id
    finally:
        service.release.set()
        _wait_for(controller.close)
        app.processEvents()
