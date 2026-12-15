from threading import Event

from PyQt5 import QtTest, QtWidgets

from trading_ig_assistant.ui.shell.gui_responsiveness_monitor import GuiResponsivenessMonitor


def test_gui_monitor_logs_one_stack_during_a_stalled_event_loop(caplog):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app.thread().isRunning()
    stalled = Event()
    recovered = Event()

    class NotificationHandler:
        def filter(self, record):
            if record.getMessage().startswith("Qt event loop unresponsive"):
                stalled.set()
            if record.getMessage() == "Qt event loop responsive again":
                recovered.set()
            return True

    notification = NotificationHandler()
    caplog.handler.addFilter(notification)
    caplog.set_level("INFO", logger="trading_ig_assistant.ui.shell.gui_responsiveness_monitor")
    monitor = GuiResponsivenessMonitor(timeout_seconds=0.2)
    try:
        assert stalled.wait(3.0)
        # Process the delayed Qt heartbeat, then wait for the recovery marker.
        for _ in range(40):
            QtTest.QTest.qWait(20)
            if recovered.is_set():
                break
        assert recovered.is_set()
    finally:
        monitor.stop()
        caplog.handler.removeFilter(notification)
    reports = [record.getMessage() for record in caplog.records if "GUI stack" in record.message]
    assert len(reports) == 1
    assert "test_gui_monitor_logs_one_stack_during_a_stalled_event_loop" in reports[0]
