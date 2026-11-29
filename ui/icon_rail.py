"""Narrow far-left icon rail for workspace navigation."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import theme
from .icons import icon, logo_pixmap

RAIL_WIDTH = 58

NAV_ITEMS = (
    ("chat", "Chat (Ctrl+1)", "file-text"),
    ("build", "Build (Ctrl+2)", "bot"),
    ("projects", "Projects (Ctrl+3)", "folder"),
    ("terminal", "Terminal (Ctrl+4)", "terminal"),
)


class IconRail(QWidget):
    """Always-visible icon navigation; labels live in tooltips."""

    nav_requested = Signal(str)
    new_chat_requested = Signal()
    settings_requested = Signal()
    theme_toggled = Signal()
    collapse_toggled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("IconRail")
        self.setFixedWidth(RAIL_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 14, 8, 12)
        root.setSpacing(6)

        self.logo = QLabel()
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = logo_pixmap(24)
        if not pixmap.isNull():
            self.logo.setPixmap(pixmap)
        self.logo.setFixedHeight(30)
        root.addWidget(self.logo)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._nav_buttons: dict[str, QPushButton] = {}
        for key, tooltip, icon_name in NAV_ITEMS:
            button = QPushButton()
            button.setObjectName("RailButton")
            button.setProperty("variant", "rail")
            button.setProperty("iconName", icon_name)
            button.setCheckable(True)
            button.setFixedSize(40, 38)
            button.setToolTip(tooltip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, k=key: self.nav_requested.emit(k))
            self._group.addButton(button)
            self._nav_buttons[key] = button
            root.addWidget(button)

        root.addStretch(1)

        self.new_chat_button = self._action_button("plus", "New chat")
        self.new_chat_button.clicked.connect(self.new_chat_requested)
        root.addWidget(self.new_chat_button)

        self.settings_button = self._action_button("settings", "Settings")
        self.settings_button.clicked.connect(self.settings_requested)
        root.addWidget(self.settings_button)

        self.theme_button = self._action_button(self._theme_icon(), self._theme_tooltip())
        self.theme_button.clicked.connect(self.theme_toggled)
        root.addWidget(self.theme_button)

        self.collapse_button = self._action_button("panel-left", "Collapse sidebar")
        self.collapse_button.clicked.connect(self.collapse_toggled)
        root.addWidget(self.collapse_button)

        self.set_active_nav("chat")

    def _action_button(self, icon_name: str, tooltip: str) -> QPushButton:
        button = QPushButton()
        button.setObjectName("RailButton")
        button.setProperty("variant", "rail")
        button.setProperty("iconName", icon_name)
        button.setFixedSize(40, 38)
        button.setToolTip(tooltip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIcon(icon(icon_name, theme.MUTED, 19))
        button.setIconSize(QSize(19, 19))
        return button

    def set_active_nav(self, key: str) -> None:
        self._group.setExclusive(False)
        for name, button in self._nav_buttons.items():
            button.setChecked(name == key)
        self._group.setExclusive(True)
        self.refresh_theme()

    @staticmethod
    def _theme_icon() -> str:
        return "moon" if theme.is_light() else "sun"

    def _theme_tooltip(self) -> str:
        return "Switch to dark mode" if theme.is_light() else "Switch to light mode"

    def refresh_theme(self) -> None:
        for key, button in self._nav_buttons.items():
            icon_name = next(name for name, _t, i in NAV_ITEMS if name == key)
            button.setIcon(icon(icon_name, theme.TEXT if button.isChecked() else theme.MUTED, 19))
            button.setIconSize(QSize(19, 19))
        self.new_chat_button.setIcon(icon("plus", theme.MUTED, 18))
        self.settings_button.setIcon(icon("settings", theme.MUTED, 18))
        self.theme_button.setIcon(icon(self._theme_icon(), theme.MUTED, 18))
        self.theme_button.setToolTip(self._theme_tooltip())
        self.collapse_button.setIcon(icon("panel-left", theme.MUTED, 18))
        self.update()
