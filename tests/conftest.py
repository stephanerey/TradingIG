"""Qt 5 on Windows does not initialise native window services on the offscreen platform."""

import os
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="session", autouse=True)
def windows_offscreen_qt():
    if (
        sys.platform != "win32"
        or os.environ.get("QT_QPA_PLATFORM") not in {"offscreen", "minimal"}
        or "PyQt5.QtWidgets" not in sys.modules
    ):
        yield
        return

    from PyQt5 import QtCore, QtGui, QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    # The Windows offscreen plugin can expose no fonts at all, even on a desktop.
    if not QtGui.QFontDatabase().families():
        font = Path(os.environ["WINDIR"]) / "Fonts" / "segoeui.ttf"
        if font.is_file() and QtGui.QFontDatabase.addApplicationFont(str(font)) >= 0:
            app.setFont(QtGui.QFont("Segoe UI", 9))

    class OffscreenMessageBox(QtWidgets.QMessageBox):
        def showEvent(self, event):
            # QMessageBox.showEvent crashes even on an empty box without a native
            # Windows screen. Keep the actual Qt buttons, focus, signals and result.
            QtWidgets.QDialog.showEvent(self, event)

    with pytest.MonkeyPatch.context() as patch:
        if QtCore.qVersion() == "5.15.2":
            patch.setattr(QtWidgets, "QMessageBox", OffscreenMessageBox)
        yield
