"""Appearance: accent colour and interface font size, applied immediately."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .context import AppContext
from .widgets import label, muted, primary_button, section, toast_message


class AppearancePage(QWidget):
    appearance_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)

        layout.addWidget(label("Appearance", "title"))
        layout.addWidget(
            muted(
                "One accent, one calm background. Changes apply immediately to open windows "
                "and are remembered for the next launch.",
                wrap=True,
            )
        )

        layout.addWidget(section("Accent"))
        accents = QHBoxLayout()
        accents.setSpacing(10)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.accent_buttons: dict[str, QPushButton] = {}
        for name, color, caption in (
            ("purple", theme.ACCENT, "RepoPilot purple"),
            ("green", theme.ACCENT_ALT, "ChatGPT green"),
        ):
            button = QPushButton(f"●   {caption}")
            button.setCheckable(True)
            button.setMinimumHeight(44)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                "QPushButton { border: 1px solid #262626; border-radius: 12px;"
                " padding: 0 16px; background: transparent; text-align: left; }"
                "QPushButton:hover { background: #141414; }"
                f"QPushButton:checked {{ border: 1px solid {color}; background: #141414; }}"
                f"QPushButton {{ color: {color}; }}"
            )
            button.setProperty("accentColor", color)
            self._group.addButton(button)
            self.accent_buttons[name] = button
            accents.addWidget(button)
        accents.addStretch(1)
        layout.addLayout(accents)

        layout.addSpacing(8)
        layout.addWidget(section("Text size"))
        self.font_combo = QComboBox()
        self.font_combo.setMaximumWidth(240)
        for point_size in (9, 10, 11, 12):
            self.font_combo.addItem(f"{point_size} pt", point_size)
        layout.addWidget(self.font_combo)

        layout.addSpacing(12)
        actions = QHBoxLayout()
        self.apply_button = primary_button("Apply appearance")
        self.apply_button.clicked.connect(self.apply)
        actions.addWidget(self.apply_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addWidget(
            muted("Chat messages re-render with the new accent right away.", wrap=False)
        )
        layout.addStretch(1)

        self.reload()

    def reload(self) -> None:
        accent = theme.set_accent(self.ctx.setting("accent", theme.ACCENT))
        chosen = "green" if accent.lower() == theme.ACCENT_ALT.lower() else "purple"
        self.accent_buttons[chosen].setChecked(True)
        size = self.ctx.setting_int("font_size", 10)
        index = self.font_combo.findData(size)
        self.font_combo.setCurrentIndex(max(0, index))

    def apply(self) -> None:
        button = self._group.checkedButton()
        color = str(button.property("accentColor")) if button else theme.ACCENT
        size = int(self.font_combo.currentData() or 10)
        app = QApplication.instance()
        if app is not None:
            theme.apply_appearance(app, color, size)
        self.ctx.db.set_settings({"accent": theme.set_accent(color), "font_size": str(size)})
        self.appearance_changed.emit()
        toast_message(self, "Appearance applied.")
