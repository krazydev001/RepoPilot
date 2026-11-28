"""Small widget factories shared by every page."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from . import theme
from .icons import icon
from .motion import PressFeedbackButton


def label(text: str, role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    return widget


def muted(text: str = "", wrap: bool = True) -> QLabel:
    return label(text, "muted", wrap)


def faint(text: str = "") -> QLabel:
    return label(text, "faint", wrap=False)


def section(text: str) -> QLabel:
    return label(text.upper(), "section")


def badge(text: str) -> QLabel:
    widget = label(text, "badge")
    widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return widget


def primary_button(text: str, icon_name: str = "", icon_color: str = "#FFFFFF") -> QPushButton:
    button = QPushButton(text)
    button.setProperty("variant", "primary")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, icon_color, 16))
        button.setIconSize(QSize(16, 16))
    return button


def ghost_button(text: str, icon_name: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setProperty("variant", "ghost")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, theme.MUTED, 16))
        button.setIconSize(QSize(16, 16))
    return button


def danger_button(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setProperty("variant", "danger")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def nav_button(text: str, icon_name: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setProperty("variant", "nav")
    button.setCheckable(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, theme.MUTED, 18))
        button.setIconSize(QSize(18, 18))
        button.setProperty("iconName", icon_name)
    return button


def icon_button(
    icon_name: str,
    tooltip: str = "",
    color: str | None = None,
    size: int = 18,
    button_size: int = 30,
) -> QPushButton:
    button = QPushButton()
    button.setProperty("variant", "icon")
    button.setIcon(icon(icon_name, color or theme.MUTED, size))
    button.setIconSize(QSize(size, size))
    button.setFixedSize(button_size, button_size)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        button.setToolTip(tooltip)
    return button


def round_button(
    icon_name: str,
    tooltip: str,
    variant: str = "send",
    size: int = 36,
    icon_color: str = "#FFFFFF",
) -> QPushButton:
    button = PressFeedbackButton()
    button.setProperty("variant", variant)
    button.setIcon(icon(icon_name, icon_color, 17))
    button.setIconSize(QSize(17, 17))
    button.setFixedSize(size, size)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        button.setToolTip(tooltip)
    return button


def suggestion_button(text: str, icon_name: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setProperty("variant", "suggestion")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, theme.MUTED, 16))
        button.setIconSize(QSize(16, 16))
    return button


def surface() -> QFrame:
    frame = QFrame()
    frame.setObjectName("Surface")
    return frame


def card() -> QFrame:
    frame = QFrame()
    frame.setObjectName("Surface")
    return frame


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    return line


def soft_divider() -> QFrame:
    line = QFrame()
    line.setObjectName("SoftDivider")
    line.setFixedHeight(1)
    return line


def dot(color: str, size: int = 8) -> QLabel:
    widget = QLabel()
    widget.setFixedSize(size, size)
    widget.setStyleSheet(f"background-color: {color}; border-radius: {size // 2}px;")
    return widget


def confirm(
    parent: QWidget,
    title: str,
    message: str,
    accept_text: str = "Continue",
    danger: bool = False,
) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Warning if danger else QMessageBox.Icon.Question)
    box.setText(message)
    accept = box.addButton(accept_text, QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(accept)
    box.exec()
    return box.clickedButton() is accept


def toast_message(parent: QWidget, text: str) -> None:
    window = parent.window()
    status = getattr(window, "statusBar", None)
    if callable(status):
        status().showMessage(text, 6000)


def selected_icon(button: QPushButton, checked: bool) -> None:
    """Recolour a checkable nav button's icon for the checked state."""

    name = button.property("iconName")
    if not name:
        return
    button.setIcon(icon(str(name), theme.TEXT if checked else theme.MUTED, 18))
