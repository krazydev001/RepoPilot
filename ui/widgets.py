"""Small widget factories shared by every page."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Property
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from . import effects, motion, theme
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
    return label(text, "section")


def caption(text: str = "", wrap: bool = False) -> QLabel:
    return label(text, "caption", wrap)


def mono_font(size: int = 9) -> QFont:
    """One monospace font for terminal output, logs and code labels."""

    font = QFont()
    font.setFamilies(["JetBrains Mono", "Cascadia Code", "Cascadia Mono", "Consolas"])
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(size)
    return font


def status_chip(text: str, color: str | None = None) -> QLabel:
    """A small coloured status label used by process and terminal headers."""

    widget = QLabel(text)
    widget.setObjectName("StatusChip")
    tone = color or theme.MUTED
    widget.setStyleSheet(
        "QLabel#StatusChip {"
        f" color: {tone};"
        f" border: 1px solid {theme.mix(theme.BORDER, tone, 0.4)};"
        f" background-color: {theme.with_alpha(tone, 24)};"
        " border-radius: 8px; padding: 2px 8px; font-size: 8pt; font-weight: 600;"
        "}"
    )
    return widget


def page_header(title: str, subtitle: str = "") -> tuple[QWidget, QLabel, QLabel]:
    """Shared page heading: title, subtitle and the widget that hosts actions."""

    host = QWidget()
    host.setObjectName("PageHeader")
    row = QHBoxLayout(host)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(12)
    column = QVBoxLayout()
    column.setSpacing(2)
    title_label = label(title, "page-title")
    subtitle_label = muted(subtitle, wrap=False)
    column.addWidget(title_label)
    if subtitle:
        column.addWidget(subtitle_label)
    row.addLayout(column, 1)
    actions = QWidget()
    action_row = QHBoxLayout(actions)
    action_row.setContentsMargins(0, 0, 0, 0)
    action_row.setSpacing(6)
    row.addWidget(actions, 0)
    return host, title_label, subtitle_label


def empty_state(title: str, detail: str = "", icon_name: str = "") -> QFrame:
    """A quiet, reusable empty-state card."""

    frame = QFrame()
    frame.setObjectName("EmptyState")
    frame_layout = QVBoxLayout(frame)
    frame_layout.setContentsMargins(22, 20, 22, 20)
    frame_layout.setSpacing(6)
    head = QHBoxLayout()
    head.setSpacing(8)
    if icon_name:
        mark = QLabel()
        mark.setPixmap(icon(icon_name, theme.FAINT, 16).pixmap(16, 16))
        head.addWidget(mark)
    heading = QLabel(title)
    heading.setObjectName("EmptyStateTitle")
    head.addWidget(heading)
    head.addStretch(1)
    frame_layout.addLayout(head)
    if detail:
        frame_layout.addWidget(muted(detail, wrap=True))
    return frame


def chip_button(text: str, icon_name: str = "") -> QPushButton:
    """Compact outlined control for headers and process footers."""

    button = PressFeedbackButton(text)
    button.setProperty("variant", "chip")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, theme.MUTED, 14))
        button.setIconSize(QSize(14, 14))
    return button


def process_button(text: str, icon_name: str = "") -> QPushButton:
    """Small in-block control (pause, retry, details) for process panels."""

    button = PressFeedbackButton(text)
    button.setProperty("variant", "process")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, theme.MUTED, 13))
        button.setIconSize(QSize(13, 13))
    return button


def badge(text: str) -> QLabel:
    widget = label(text, "badge")
    widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return widget


class ToggleSwitch(QAbstractButton):
    """A small painted switch for on/off preferences."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(40, 22)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._progress = 0.0
        self.toggled.connect(self._animate_toggle)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(40, 22)

    def _get_progress(self) -> float:
        return self._progress

    def _set_progress(self, value: float) -> None:
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    toggleProgress = Property(float, _get_progress, _set_progress)

    def _animate_toggle(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        if not motion.animations_enabled():
            self._set_progress(target)
            return
        previous = self.property("toggleAnimation")
        if isinstance(previous, QPropertyAnimation):
            previous.stop()
        animation = QPropertyAnimation(self, b"toggleProgress", self)
        animation.setDuration(motion.duration(motion.FAST))
        animation.setStartValue(self._progress)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(
            lambda: self.setProperty("toggleAnimation", None)
            if self.property("toggleAnimation") is animation
            else None
        )
        self.setProperty("toggleAnimation", animation)
        animation.start()

    def paintEvent(self, _event) -> None:  # noqa: N802, ANN001 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            track_color = theme.DISABLED_BORDER
            knob_color = theme.DISABLED_TEXT
        else:
            track_color = theme.mix(
                theme.BORDER_STRONG, theme.ACCENT, self._progress
            )
            knob_color = theme.mix(theme.TEXT_SOFT, "#FFFFFF", self._progress)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(track_color))
        painter.drawRoundedRect(QRectF(0, 2, 40, 18), 9, 9)
        painter.setBrush(QColor(knob_color))
        knob_x = 2.0 + 20.0 * self._progress
        painter.drawEllipse(QRectF(knob_x, 4, 14, 14))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.ACCENT), 1))
            painter.drawRoundedRect(QRectF(0.5, 0.5, 39, 21), 10, 10)
        painter.end()


def primary_button(text: str, icon_name: str = "", icon_color: str = "#FFFFFF") -> QPushButton:
    button = PressFeedbackButton(text)
    button.setProperty("variant", "primary")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, icon_color, 16))
        button.setIconSize(QSize(16, 16))
    return button


def ghost_button(text: str, icon_name: str = "") -> QPushButton:
    button = PressFeedbackButton(text)
    button.setProperty("variant", "ghost")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, theme.MUTED, 16))
        button.setIconSize(QSize(16, 16))
    return button


def danger_button(text: str) -> QPushButton:
    button = PressFeedbackButton(text)
    button.setProperty("variant", "danger")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def nav_button(text: str, icon_name: str = "") -> QPushButton:
    button = PressFeedbackButton(text)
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
    button = PressFeedbackButton()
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
    button = PressFeedbackButton(text)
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


def status_dot(color: str, size: int = 8) -> QLabel:
    """Static status dot; callers recolour it through ``setStyleSheet``."""

    return dot(color, size)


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
    """Show brief feedback in a lightweight animated toast."""

    window = parent.window()
    if window is not None and window.isVisible():
        effects.show_toast(window, text)
        return
    status = getattr(window, "statusBar", None)
    if callable(status) and status().isVisible():
        status().showMessage(text, 6000)
        return
    QToolTip.showText(
        parent.mapToGlobal(parent.rect().bottomRight()),
        text,
        parent,
        msecShowTime=5000,
    )


def selected_icon(button: QPushButton, checked: bool) -> None:
    """Recolour a checkable nav button's icon for the checked state."""

    name = button.property("iconName")
    if not name:
        return
    button.setIcon(icon(str(name), theme.TEXT if checked else theme.MUTED, 18))
