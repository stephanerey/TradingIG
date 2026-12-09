from threading import Event, get_ident

from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.app.qt_research_read_model_controller import ResearchReadModelController


class _ResearchReadStub:
    def __init__(self) -> None:
        self.started = Event()
        self.release = Event()
        self.dashboard_calls = []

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
