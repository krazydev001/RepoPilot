"""Appearance: accent, text size, background and motion, applied immediately."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import motion, theme
from .context import AppContext
from .widgets import ghost_button, label, muted, primary_button, section, toast_message

ACCENTS = (
    ("purple", "#8B5CF6", "RepoPilot purple"),
    ("green", "#10A37F", "ChatGPT green"),
    ("blue", "#3B82F6", "Ocean blue"),
    ("orange", "#F97316", "Sunset orange"),
    ("rose", "#F43F5E", "Rose"),
    ("teal", "#14B8A6", "Teal"),
)

DEFAULTS = {
    "accent": "#8B5CF6",
    "font_size": 10,
    "background_glow": True,
    "reduce_motion": False,
}


class AppearancePage(QWidget):
    appearance_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(10)

        layout.addWidget(label("Appearance", "title"))
        layout.addWidget(
            muted(
                "One accent, one calm background. Changes apply to open windows and "
                "are remembered for the next launch.",
                wrap=True,
            )
        )

        # -- accent ----------------------------------------------------------
        layout.addSpacing(6)
        layout.addWidget(section("Accent"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.accent_buttons: dict[str, QPushButton] = {}
        for index, (name, color, caption) in enumerate(ACCENTS):
            button = QPushButton(f"●   {caption}")
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                f"QPushButton {{ border: 1px solid {theme.BORDER}; border-radius: 11px;"
                " padding: 0 14px; background: transparent; text-align: left;"
                f" color: {color}; font-size: 9pt; }}"
                f"QPushButton:hover {{ background: {theme.SURFACE_RAISED}; }}"
                f"QPushButton:checked {{ border-color: {color};"
                f" background: {theme.SURFACE_RAISED}; }}"
            )
            button.setProperty("accentColor", color)
            button.clicked.connect(self._update_preview)
            self._group.addButton(button)
            self.accent_buttons[name] = button
            grid.addWidget(button, index // 3, index % 3)
        layout.addLayout(grid)

        # -- text size -------------------------------------------------------
        layout.addSpacing(8)
        layout.addWidget(section("Text size"))
        size_row = QHBoxLayout()
        size_row.setSpacing(10)
        self.font_spin = QSpinBox()
        self.font_spin.setRange(9, 14)
        self.font_spin.setSuffix(" pt")
        self.font_spin.setFixedWidth(110)
        self.font_spin.valueChanged.connect(self._update_preview)
        size_row.addWidget(self.font_spin)
        self.preview = QLabel("The quick brown fox jumps over the lazy dog.")
        self.preview.setWordWrap(True)
        size_row.addWidget(self.preview, 1)
        layout.addLayout(size_row)

        # -- background and motion ------------------------------------------
        layout.addSpacing(8)
        layout.addWidget(section("Interface"))
        self.glow_check = QCheckBox("Background glow behind the chat")
        self.glow_check.toggled.connect(self._update_preview)
        layout.addWidget(self.glow_check)
        self.motion_check = QCheckBox("Reduce motion (skip fades and sidebar animation)")
        layout.addWidget(self.motion_check)
        self.sidebar_check = QCheckBox("Start with the sidebar collapsed")
        layout.addWidget(self.sidebar_check)
        layout.addWidget(
            muted(
                "Both settings are stored locally and apply on the next launch as well.",
                wrap=False,
            )
        )

        # -- actions ---------------------------------------------------------
        layout.addSpacing(12)
        actions = QHBoxLayout()
        self.apply_button = primary_button("Apply appearance")
        self.apply_button.clicked.connect(self.apply)
        actions.addWidget(self.apply_button)
        self.reset_button = ghost_button("Reset defaults")
        self.reset_button.clicked.connect(self.reset)
        actions.addWidget(self.reset_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addWidget(
            muted("Chat messages re-render with the new accent right away.", wrap=False)
        )
        layout.addStretch(1)

        self.reload()

    # -- state -------------------------------------------------------------

    def reload(self) -> None:
        accent = theme.set_accent(self.ctx.setting("accent", theme.ACCENT))
        chosen = next(
            (name for name, color, _ in ACCENTS if color.lower() == accent.lower()),
            "purple",
        )
        self.accent_buttons[chosen].setChecked(True)
        self.font_spin.setValue(self.ctx.setting_int("font_size", DEFAULTS["font_size"]))
        self.glow_check.setChecked(
            self.ctx.setting("background_glow", "true").strip().lower() != "false"
        )
        self.motion_check.setChecked(
            self.ctx.setting("reduce_motion", "false").strip().lower() == "true"
        )
        self.sidebar_check.setChecked(
            self.ctx.setting("sidebar_collapsed", "false").strip().lower() == "true"
        )
        self._update_preview()

    def selected_color(self) -> str:
        button = self._group.checkedButton()
        return str(button.property("accentColor")) if button else DEFAULTS["accent"]

    def _update_preview(self, *_args) -> None:  # noqa: ANN002 - Qt signal args
        color = self.selected_color()
        size = int(self.font_spin.value())
        self.preview.setStyleSheet(
            f"color: {color}; font-size: {size}pt; background: transparent;"
        )
        self.preview.setToolTip(f"{size} pt · {color}")

    def apply(self) -> None:
        color = self.selected_color()
        size = int(self.font_spin.value())
        glow = self.glow_check.isChecked()
        reduce_motion = self.motion_check.isChecked()
        sidebar_collapsed = self.sidebar_check.isChecked()
        app = QApplication.instance()
        if app is not None:
            theme.apply_appearance(app, color, size)
        motion.set_enabled(not reduce_motion)
        self.ctx.db.set_settings(
            {
                "accent": theme.set_accent(color),
                "font_size": str(size),
                "background_glow": "true" if glow else "false",
                "reduce_motion": "true" if reduce_motion else "false",
                "sidebar_collapsed": "true" if sidebar_collapsed else "false",
            }
        )
        self.appearance_changed.emit()
        toast_message(self, "Appearance applied.")

    def reset(self) -> None:
        self.accent_buttons["purple"].setChecked(True)
        self.font_spin.setValue(DEFAULTS["font_size"])
        self.glow_check.setChecked(DEFAULTS["background_glow"])
        self.motion_check.setChecked(DEFAULTS["reduce_motion"])
        self.sidebar_check.setChecked(False)
        self._update_preview()
        self.apply()
