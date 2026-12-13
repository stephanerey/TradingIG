"""Persistent collapsible navigation for the GUI V2 shell."""

from __future__ import annotations

from PyQt5 import QtCore, QtWidgets

from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.shell.page_specs import PAGE_SPECS

_TOOL_PAGES = frozenset({"scanner", "watchlist", "positions", "history", "macro", "diagnostics"})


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
        self._manual_broker_tools = False
        self._buttons: dict[str, QtWidgets.QPushButton] = {}

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 10)
        layout.setSpacing(6)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        for spec in PAGE_SPECS:
            if compact and spec.key not in {"dashboard", "settings"}:
                continue
            button = QtWidgets.QPushButton()
            button.setCheckable(True)
            button.setMinimumHeight(36)
            button.clicked.connect(lambda _checked, key=spec.key: self.page_selected.emit(key))
            self._group.addButton(button)
            self._buttons[spec.key] = button
            layout.addWidget(button)
        self._tools: QtWidgets.QToolButton | None = None
        if compact:
            self._tools = QtWidgets.QToolButton()
            self._tools.setObjectName("WorkspaceTools")
            self._tools.setPopupMode(QtWidgets.QToolButton.InstantPopup)
            self._tools.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
            self._tools.setMinimumHeight(36)
            self._tools.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            self._tools.setMenu(QtWidgets.QMenu(self._tools))
            layout.addWidget(self._tools)
        layout.addStretch(1)
        self.collapse_button = QtWidgets.QPushButton()
        self.collapse_button.clicked.connect(self.toggle_collapsed)
        layout.addWidget(self.collapse_button)
        self.collapse_button.setVisible(not compact)
        self.set_collapsed(collapsed and not compact, emit=False)

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def select_page(self, key: str) -> None:
        button = self._buttons.get(key)
        if button is not None:
            button.setChecked(True)
        elif self._compact and (previous := self._group.checkedButton()) is not None:
            self._group.setExclusive(False)
            previous.setChecked(False)
            self._group.setExclusive(True)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    def set_manual_broker_tools(self, enabled: bool) -> None:
        if self._manual_broker_tools != enabled:
            self._manual_broker_tools = enabled
            self.retranslate_ui()

    def set_collapsed(self, collapsed: bool, *, emit: bool = True) -> None:
        self._collapsed = bool(collapsed)
        self.setFixedWidth(145 if self._compact else (64 if self._collapsed else 216))
        self.retranslate_ui()
        if emit:
            self.collapsed_changed.emit(self._collapsed)

    def retranslate_ui(self) -> None:
        for index, spec in enumerate(PAGE_SPECS, start=1):
            label = self._language.text(spec.title_key)
            button = self._buttons.get(spec.key)
            if button is None:
                continue
            button.setText(str(index) if self._collapsed else label)
            button.setToolTip(label)
        collapse_key = "nav.expand" if self._collapsed else "nav.collapse"
        collapse_label = self._language.text(collapse_key)
        self.collapse_button.setText("»" if self._collapsed else collapse_label)
        self.collapse_button.setToolTip(collapse_label)
        if self._tools is not None:
            self._tools.setText(self._language.text("workspace.tools"))
            menu = self._tools.menu()
            if menu is not None:
                menu.clear()
                for spec in PAGE_SPECS:
                    if spec.key in _TOOL_PAGES and (
                        spec.key != "positions" or self._manual_broker_tools
                    ):
                        label = self._language.text(
                            "workspace.manual_tools" if spec.key == "positions" else spec.title_key
                        )
                        action = menu.addAction(label)
                        action.triggered.connect(
                            lambda _checked, key=spec.key: self.page_selected.emit(key)
                        )
