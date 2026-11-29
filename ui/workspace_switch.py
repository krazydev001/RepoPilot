"""Top-level Chat / Build switch shared by both workspaces."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QWidget

from repopilot.build import CHAT_MODE, WORKSPACE_MODES

from .icons import icon


class WorkspaceSwitch(QFrame):
    """A small segmented control; task modes remain inside the chat composer."""

    mode_changed = Signal(str)

    LABELS = {CHAT_MODE: "Chat", "build": "Build"}
    ICONS = {CHAT_MODE: "file-text", "build": "bot"}

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkspaceSwitch")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for mode in WORKSPACE_MODES:
            button = QPushButton(self.LABELS[mode])
            button.setObjectName("WorkspaceButton")
            button.setProperty("mode", mode)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(f"Switch to {self.LABELS[mode].lower()} workspace")
            self._group.addButton(button)
            self.buttons[mode] = button
            layout.addWidget(button)
        self._group.buttonClicked.connect(self._on_clicked)
        self.set_mode(CHAT_MODE, announce=False)
        self.refresh_theme()

    def current_mode(self) -> str:
        checked = self._group.checkedButton()
        return str(checked.property("mode")) if checked else CHAT_MODE

    def set_mode(self, mode: str, announce: bool = False) -> None:
        selected = str(mode) if str(mode) in WORKSPACE_MODES else CHAT_MODE
        self._group.blockSignals(True)
        for key, button in self.buttons.items():
            button.setChecked(key == selected)
        self._group.blockSignals(False)
        if announce and self.current_mode() == selected:
            self.mode_changed.emit(selected)

    def refresh_theme(self) -> None:
        from . import theme

        for mode, button in self.buttons.items():
            color = theme.TEXT if button.isChecked() else theme.MUTED
            button.setIcon(icon(self.ICONS[mode], color, 14))
            button.setIconSize(QSize(14, 14))

    def _on_clicked(self, button: QPushButton) -> None:
        self.set_mode(str(button.property("mode") or CHAT_MODE), announce=True)
        self.refresh_theme()
