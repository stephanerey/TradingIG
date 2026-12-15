"""Log one GUI thread stack when the Qt event loop stops responding."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from threading import Event, Thread, get_ident
from traceback import walk_stack

from PyQt5 import QtCore

LOGGER = logging.getLogger(__name__)


class GuiResponsivenessMonitor(QtCore.QObject):
    def __init__(self, *, timeout_seconds: float = 5.0) -> None:
        super().__init__()
        self._gui_thread_id = get_ident()
        self._timeout_seconds = timeout_seconds
        self._heartbeat = Event()
        self._stopped = Event()
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(max(1, round(timeout_seconds * 200)))
        self._timer.timeout.connect(self._heartbeat.set)
        self._timer.start()
        Thread(target=self._watch, name="tradingig-gui-monitor", daemon=True).start()

    def stop(self) -> None:
        self._timer.stop()
        self._stopped.set()
        self._heartbeat.set()

    def _watch(self) -> None:
        stalled = False
        while not self._stopped.is_set():
            responded = self._heartbeat.wait(self._timeout_seconds)
            if self._stopped.is_set():
                return
            if responded:
                self._heartbeat.clear()
                if stalled:
                    LOGGER.info("Qt event loop responsive again")
                stalled = False
            elif not stalled:
                stalled = True
                frame = sys._current_frames().get(self._gui_thread_id)
                stack = []
                if frame is not None:
                    for current_frame, line in walk_stack(frame):
                        code = current_frame.f_code
                        stack.append(f"{Path(code.co_filename).name}:{line} in {code.co_name}")
                        if len(stack) == 20:
                            break
                    del frame, current_frame
                LOGGER.warning(
                    "Qt event loop unresponsive after %.1f s. GUI stack (innermost first)\n%s",
                    self._timeout_seconds,
                    "\n".join(stack),
                )
