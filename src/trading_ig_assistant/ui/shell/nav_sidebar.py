"""Persistent, keyboard accessible navigation for the desktop shell."""

from __future__ import annotations

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.shell.page_specs import DAILY_ROUTES, PAGE_SPECS


class NavSidebar(QtWidgets.QWidget):
    page_selected = QtCore.pyqtSignal(str)
    collapsed_changed = QtCore.pyqtSignal(bool)

    def __init__(
        self, language: LanguageManager, *, collapsed: bool = False, compact: bool = False,
    ) -> None:
        super().__init__()
        self.setObjectName("NavSidebar")
        self._language = language
        self._collapsed = collapsed
        self._compact = compact
        self._buttons: dict[str, QtWidgets.QPushButton] = {}
        self._titles = DAILY_ROUTES if compact else {s.key: s.title_key for s in PAGE_SPECS}
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 8, 6, 8)
        layout.setSpacing(5)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        for key in self._titles:
            if key == "diagnostics" and compact:
                layout.addStretch(1)
            button = QtWidgets.QPushButton()
            button.setCheckable(True)
            button.setObjectName("route_" + key)
            button.setMinimumHeight(34 if compact else 36)
            button.clicked.connect(lambda _checked, key=key: self.page_selected.emit(key))
            self._group.addButton(button)
            self._buttons[key] = button
            layout.addWidget(button)
        if not compact:
            layout.addStretch(1)
        self.collapse_button = QtWidgets.QPushButton()
        self.collapse_button.clicked.connect(self.toggle_collapsed)
        layout.addWidget(self.collapse_button)
        self.set_collapsed(collapsed, emit=False)

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def select_page(self, key: str) -> None:
        if self._compact and key in ("scanner", "watchlist"):
            key = "dashboard"
        if key in self._buttons:
            self._buttons[key].setChecked(True)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed: bool, *, emit: bool = True) -> None:
        self._collapsed = bool(collapsed)
        self.retranslate_ui()
        if emit:
            self.collapsed_changed.emit(self._collapsed)

    def retranslate_ui(self) -> None:
        collapse_key = "nav.expand" if self._collapsed else "nav.collapse"
        collapse_label = self._language.text(collapse_key)
        self.collapse_button.setText("»" if self._collapsed else collapse_label)
        self.collapse_button.setToolTip(collapse_label)
        self.collapse_button.setAccessibleName(collapse_label)
        width = self.fontMetrics().horizontalAdvance(collapse_label)
        for index, (key, button) in enumerate(self._buttons.items(), start=1):
            label = self._language.text(self._titles[key])
            button.setText(str(index) if self._collapsed else label)
            button.setAccessibleName(label)
            button.setToolTip(label)
            width = max(width, button.fontMetrics().horizontalAdvance(label))
        self.setFixedWidth(
            64 if self._collapsed else max(152, width + 44) if self._compact else 216
        )
