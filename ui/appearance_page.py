"""Appearance: theme, accent, typography and interface motion."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import effects, motion, theme
from .context import AppContext
from .widgets import (
    card,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
    ToggleSwitch,
)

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
    "ambient_effects": True,
    "animation_intensity": "balanced",
    "dynamic_accents": True,
    "reduce_motion": False,
    "theme_mode": "light",
}


class AppearancePage(QWidget):
    appearance_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(label("Appearance", "title"))
        layout.addWidget(
            muted(
                "Theme, accent and type. Changes apply to every open window and are "
                "remembered for the next launch.",
                wrap=True,
            )
        )

        # -- theme ---------------------------------------------------------
        theme_card = card()
        theme_layout = QHBoxLayout(theme_card)
        theme_layout.setContentsMargins(20, 16, 20, 18)
        theme_layout.setSpacing(16)
        theme_column = QVBoxLayout()
        theme_column.setSpacing(2)
        theme_column.addWidget(section("Theme"))
        theme_column.addWidget(muted("Use the near-black canvas or the soft light one."))
        theme_layout.addLayout(theme_column, 1)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Dark", "dark")
        self.theme_combo.addItem("Light", "light")
        self.theme_combo.setMinimumWidth(150)
        theme_layout.addWidget(self.theme_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(theme_card)

        # -- accent --------------------------------------------------------
        accent_card = card()
        accent_layout = QVBoxLayout(accent_card)
        accent_layout.setContentsMargins(20, 16, 20, 18)
        accent_layout.setSpacing(10)
        accent_layout.addWidget(section("Accent"))
        accent_layout.addWidget(muted("One accent colour is used across controls and focus states."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.accent_buttons: dict[str, QPushButton] = {}
        for index, (name, color, caption) in enumerate(ACCENTS):
            button = QPushButton(f"●   {caption}")
            button.setCheckable(True)
            button.setMinimumHeight(40)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                f"QPushButton {{ border: 1px solid {theme.BORDER}; border-radius: 10px;"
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
        accent_layout.addLayout(grid)
        layout.addWidget(accent_card)

        # -- typography ----------------------------------------------------
        type_card = card()
        type_layout = QVBoxLayout(type_card)
        type_layout.setContentsMargins(20, 16, 20, 18)
        type_layout.setSpacing(10)
        type_layout.addWidget(section("Typography"))
        size_row = QHBoxLayout()
        size_row.setSpacing(12)
        self.font_spin = QSpinBox()
        self.font_spin.setRange(9, 14)
        self.font_spin.setSuffix(" pt")
        self.font_spin.setFixedWidth(110)
        self.font_spin.valueChanged.connect(self._update_preview)
        size_row.addWidget(self.font_spin)
        self.preview = QLabel("The quick brown fox jumps over the lazy dog.")
        self.preview.setWordWrap(True)
        size_row.addWidget(self.preview, 1)
        type_layout.addLayout(size_row)
        layout.addWidget(type_card)

        # -- interface -----------------------------------------------------
        interface = card()
        interface_layout = QVBoxLayout(interface)
        interface_layout.setContentsMargins(20, 16, 20, 18)
        interface_layout.setSpacing(10)
        interface_layout.addWidget(section("Interface"))
        self.animations_check = ToggleSwitch()
        self.animations_check.setAccessibleName("Animations")
        self.glow_check = ToggleSwitch()
        self.glow_check.setAccessibleName("Ambient effects")
        self.motion_check = ToggleSwitch()
        self.motion_check.setAccessibleName("Reduce motion")
        self.dynamic_check = ToggleSwitch()
        self.dynamic_check.setAccessibleName("Dynamic accent effects")
        self.sidebar_check = ToggleSwitch()
        self.sidebar_check.setAccessibleName("Start with the sidebar collapsed")
        self.animations_check.toggled.connect(self._sync_motion_controls)
        self.motion_check.toggled.connect(self._sync_motion_controls)
        interface_layout.addWidget(
            self._toggle_row(
                "Animations",
                "Fade and slide transitions for pages, messages, menus and controls. "
                "Turn this off for an instant, static interface.",
                self.animations_check,
            )
        )
        interface_layout.addWidget(
            self._toggle_row(
                "Ambient effects",
                "A very slow accent wash behind the workspace. It stops when the window is hidden.",
                self.glow_check,
            )
        )
        self.intensity_combo = QComboBox()
        self.intensity_combo.addItem("Subtle", "subtle")
        self.intensity_combo.addItem("Balanced", "balanced")
        self.intensity_combo.setMinimumWidth(150)
        intensity_row = QWidget()
        intensity_layout = QHBoxLayout(intensity_row)
        intensity_layout.setContentsMargins(0, 2, 0, 2)
        intensity_layout.setSpacing(14)
        intensity_text = QVBoxLayout()
        intensity_text.setSpacing(1)
        intensity_title = QLabel("Animation intensity")
        intensity_title.setStyleSheet(
            f"color: {theme.TEXT}; font-size: 9pt; font-weight: 600;"
        )
        intensity_text.addWidget(intensity_title)
        intensity_text.addWidget(
            muted("Shorten or lengthen every fade, slide and progress transition.")
        )
        intensity_layout.addLayout(intensity_text, 1)
        intensity_layout.addWidget(
            self.intensity_combo, 0, Qt.AlignmentFlag.AlignVCenter
        )
        interface_layout.addWidget(intensity_row)
        interface_layout.addWidget(
            self._toggle_row(
                "Dynamic accent effects",
                "Let accent light shift with focus, streaming and real build activity.",
                self.dynamic_check,
            )
        )
        interface_layout.addWidget(
            self._toggle_row(
                "Reduce motion",
                "Skip fades, slides, ambient movement and sidebar animation.",
                self.motion_check,
            )
        )
        interface_layout.addWidget(
            self._toggle_row(
                "Collapsed sidebar",
                "Start RepoPilot with the navigation collapsed.",
                self.sidebar_check,
            )
        )
        layout.addWidget(interface)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.apply_button = primary_button("Apply appearance")
        self.apply_button.clicked.connect(self.apply)
        actions.addWidget(self.apply_button)
        self.reset_button = ghost_button("Reset defaults")
        self.reset_button.clicked.connect(self.reset)
        actions.addWidget(self.reset_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addWidget(muted("Chat messages re-render with the new accent right away.", wrap=False))
        layout.addStretch(1)

        self.reload()

    def _sync_motion_controls(self, *_args) -> None:  # noqa: ANN002 - Qt signal args
        """Animation intensity only matters while motion is actually running."""

        active = self.animations_check.isChecked() and not self.motion_check.isChecked()
        self.intensity_combo.setEnabled(active)
        self.intensity_combo.setToolTip(
            "" if active else "Enable animations and turn off Reduce motion to change this."
        )

    @staticmethod
    def _toggle_row(title: str, description: str, switch: ToggleSwitch) -> QWidget:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 2, 0, 2)
        row_layout.setSpacing(14)
        column = QVBoxLayout()
        column.setSpacing(1)
        heading = QLabel(title)
        heading.setStyleSheet(f"color: {theme.TEXT}; font-size: 9pt; font-weight: 600;")
        column.addWidget(heading)
        column.addWidget(muted(description, wrap=True))
        row_layout.addLayout(column, 1)
        row_layout.addWidget(switch, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    # -- state -------------------------------------------------------------

    def reload(self) -> None:
        accent = theme.set_accent(self.ctx.setting("accent", theme.ACCENT))
        chosen = next(
            (name for name, color, _ in ACCENTS if color.lower() == accent.lower()),
            "purple",
        )
        self.accent_buttons[chosen].setChecked(True)
        self.font_spin.setValue(self.ctx.setting_int("font_size", DEFAULTS["font_size"]))
        ambient = self.ctx.setting(
            "ambient_effects", self.ctx.setting("background_glow", "true")
        )
        self.glow_check.setChecked(str(ambient).strip().lower() != "false")
        intensity = self.ctx.setting(
            "animation_intensity", DEFAULTS["animation_intensity"]
        )
        intensity_index = self.intensity_combo.findData(intensity)
        self.intensity_combo.setCurrentIndex(max(0, intensity_index))
        self.dynamic_check.setChecked(
            self.ctx.setting("dynamic_accents", "true").strip().lower() != "false"
        )
        self.animations_check.setChecked(
            self.ctx.setting("animations", "true").strip().lower() != "false"
        )
        self.motion_check.setChecked(
            self.ctx.setting("reduce_motion", "false").strip().lower() == "true"
        )
        self._sync_motion_controls()
        self.sidebar_check.setChecked(
            self.ctx.setting("sidebar_collapsed", "false").strip().lower() == "true"
        )
        mode = self.ctx.setting("theme_mode", DEFAULTS["theme_mode"])
        index = self.theme_combo.findData(mode)
        self.theme_combo.setCurrentIndex(max(0, index))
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
        intensity = str(self.intensity_combo.currentData() or "balanced")
        dynamic = self.dynamic_check.isChecked()
        animations = self.animations_check.isChecked()
        reduce_motion = self.motion_check.isChecked()
        sidebar_collapsed = self.sidebar_check.isChecked()
        mode = str(self.theme_combo.currentData() or DEFAULTS["theme_mode"])
        theme.set_theme_mode(mode)
        theme.set_dynamic_accents(dynamic)
        # Reduced motion always wins; the Animations switch is the everyday
        # preference while Reduce motion follows accessibility needs.
        motion.apply_preferences(animations, intensity, reduce_motion)
        effects.set_ambient_enabled(glow)
        app = QApplication.instance()
        if app is not None:
            theme.apply_appearance(app, color, size)
        self.ctx.db.set_settings(
            {
                "theme_mode": mode,
                "accent": theme.set_accent(color),
                "font_size": str(size),
                "background_glow": "true" if glow else "false",
                "ambient_effects": "true" if glow else "false",
                "animations": "true" if animations else "false",
                "animation_intensity": intensity,
                "dynamic_accents": "true" if dynamic else "false",
                "reduce_motion": "true" if reduce_motion else "false",
                "sidebar_collapsed": "true" if sidebar_collapsed else "false",
            }
        )
        self.appearance_changed.emit()
        toast_message(self, "Appearance applied.")

    def reset(self) -> None:
        index = self.theme_combo.findData(DEFAULTS["theme_mode"])
        self.theme_combo.setCurrentIndex(max(0, index))
        self.accent_buttons["purple"].setChecked(True)
        self.font_spin.setValue(DEFAULTS["font_size"])
        self.glow_check.setChecked(DEFAULTS["ambient_effects"])
        intensity_index = self.intensity_combo.findData(DEFAULTS["animation_intensity"])
        self.intensity_combo.setCurrentIndex(max(0, intensity_index))
        self.dynamic_check.setChecked(DEFAULTS["dynamic_accents"])
        self.animations_check.setChecked(True)
        self.motion_check.setChecked(DEFAULTS["reduce_motion"])
        self.sidebar_check.setChecked(False)
        self._update_preview()
        self.apply()
