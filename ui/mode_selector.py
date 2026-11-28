"""Segmented task-mode selector used by the composer.

The selector is the source of truth for task intent. It changes its own
highlight and description, and emits a signal that the chat page turns into a
system prompt, UI accent and sidebar status.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from repopilot.defaults import DEFAULT_MODE, MODE_DESCRIPTIONS, MODE_LABELS

from . import theme
from .icons import icon


class ModeSelector(QWidget):
    mode_changed = Signal(str)

    ORDER = ("research", "manual", "autonomous")
    ICONS = {"research": "search", "manual": "pencil", "autonomous": "sparkles"}

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ModeSelector")
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(5)
        caption = QLabel("MODE")
        caption.setProperty("role", "section")
        row.addWidget(caption)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for mode in self.ORDER:
            button = QPushButton(MODE_LABELS[mode])
            button.setObjectName("ModeButton")
            button.setProperty("mode", mode)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(MODE_DESCRIPTIONS[mode])
            button.setIcon(icon(self.ICONS[mode], theme.mode_accent(mode), 13))
            button.setIconSize(button.iconSize())
            self._group.addButton(button)
            self.buttons[mode] = button
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)

        self.description = QLabel()
        self.description.setObjectName("ModeDescription")
        self.description.setWordWrap(True)
        layout.addWidget(self.description)

        self._group.buttonClicked.connect(self._on_clicked)
        self.set_mode(DEFAULT_MODE, announce=False)

    def current_mode(self) -> str:
        checked = self._group.checkedButton()
        return str(checked.property("mode")) if checked else DEFAULT_MODE

    def set_mode(self, mode: str, announce: bool = False) -> None:
        selected = str(mode) if str(mode) in self.buttons else DEFAULT_MODE
        self._group.blockSignals(True)
        for key, button in self.buttons.items():
            button.setChecked(key == selected)
        self._group.blockSignals(False)
        self.description.setText(MODE_DESCRIPTIONS[selected])
        for key, button in self.buttons.items():
            button.setToolTip(MODE_DESCRIPTIONS[key])
        theme.set_mode(selected)
        self._refresh_icons(selected)
        if announce:
            self.mode_changed.emit(selected)

    def _on_clicked(self, button: QPushButton) -> None:
        mode = str(button.property("mode") or DEFAULT_MODE)
        self.set_mode(mode, announce=True)

    def _refresh_icons(self, selected: str) -> None:
        for key, button in self.buttons.items():
            color = theme.mode_accent(key) if key == selected else theme.FAINT
            button.setIcon(icon(self.ICONS[key], color, 13))
            theme.refresh_styles(button)
