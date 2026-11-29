"""Ambient surfaces, state dots and animated toasts.

These are the shared visual-effect primitives used by Chat, Build and the
settings shell.  They are intentionally lightweight: gradients are painted
directly, pulsing stops when a widget is hidden, and every effect respects the
global animation/ambient preferences.
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QAbstractAnimation, QEvent, QObject, QPointF, QTimer, QVariantAnimation, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from . import motion, theme

_ambient_enabled = True


def set_ambient_enabled(enabled: bool) -> None:
    global _ambient_enabled
    _ambient_enabled = bool(enabled)


def ambient_enabled() -> bool:
    return _ambient_enabled


def _ambient_strength() -> float:
    if not _ambient_enabled:
        return 0.0
    return 1.0 if motion.animations_enabled() else 0.72


def paint_ambient(
    widget: QWidget,
    painter: QPainter,
    phase: float = 0.0,
    *,
    strength: float = 1.0,
    enabled: bool | None = None,
) -> None:
    """Paint the shared near-black/charcoal ambient canvas.

    The gradients are deliberately low contrast so text never loses legibility.
    ``phase`` moves the light source very slowly; static renders simply pass 0.
    """

    rect = widget.rect()
    painter.fillRect(rect, QColor(theme.BACKGROUND))
    active = _ambient_enabled if enabled is None else bool(enabled)
    if not active or rect.width() <= 0 or rect.height() <= 0:
        return

    base = QColor(theme.accent())
    secondary = QColor(theme.accent_secondary())
    light = theme.is_light()
    factor = max(0.0, min(1.5, strength)) * (0.55 if light else 1.0)
    angle = phase * math.tau
    top_alpha = int((10 if light else 34) * factor)
    side_alpha = int((6 if light else 20) * factor)

    # Primary accent light above the workspace.
    radius = max(rect.width(), 900) * (0.72 + 0.04 * math.sin(angle))
    center = QPointF(
        rect.width() * (0.66 + 0.04 * math.sin(angle + 0.7)),
        -rect.height() * (0.10 + 0.02 * math.cos(angle)),
    )
    glow = QRadialGradient(center, max(240.0, radius))
    glow.setColorAt(0.0, QColor(base.red(), base.green(), base.blue(), top_alpha))
    glow.setColorAt(0.52, QColor(base.red(), base.green(), base.blue(), max(0, top_alpha // 5)))
    glow.setColorAt(1.0, QColor(theme.BACKGROUND))
    painter.fillRect(rect, glow)

    # Secondary blue light low and to the left for depth.
    side_radius = max(320.0, rect.width() * (0.48 + 0.03 * math.cos(angle)))
    side_center = QPointF(
        rect.width() * (0.12 + 0.02 * math.cos(angle + 1.2)),
        rect.height() * (0.86 + 0.02 * math.sin(angle)),
    )
    side = QRadialGradient(side_center, side_radius)
    side.setColorAt(0.0, QColor(secondary.red(), secondary.green(), secondary.blue(), side_alpha))
    side.setColorAt(1.0, QColor(theme.BACKGROUND))
    painter.fillRect(rect, side)

    # A barely-there vertical wash keeps the very top and bottom from flattening.
    wash = QLinearGradient(0, 0, 0, rect.height())
    wash.setColorAt(0.0, QColor(255, 255, 255, 5 if not light else 10))
    wash.setColorAt(0.45, QColor(255, 255, 255, 0))
    wash.setColorAt(1.0, QColor(0, 0, 0, 14 if not light else 3))
    painter.fillRect(rect, wash)


class AmbientBackground(QObject):
    """Very slow ambient movement for a page; stops whenever it is hidden."""

    changed = Signal()

    def __init__(self, widget: QWidget, parent: QObject | None = None) -> None:
        super().__init__(parent or widget)
        self.widget = widget
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(220)
        self._timer.timeout.connect(self._tick)
        widget.installEventFilter(self)

    @property
    def phase(self) -> float:
        return self._phase

    def refresh(self) -> None:
        self._sync()
        self.widget.update()

    def _sync(self) -> None:
        if _ambient_enabled and motion.animations_enabled() and self.widget.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _tick(self) -> None:
        if not (_ambient_enabled and motion.animations_enabled() and self.widget.isVisible()):
            self._timer.stop()
            return
        self._phase = (self._phase + 0.007) % 1.0
        self.widget.update()
        self.changed.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if watched is self.widget:
            if event.type() == QEvent.Type.Show:
                QTimer.singleShot(0, self._sync)
            elif event.type() == QEvent.Type.Hide:
                self._timer.stop()
        return False


class ActivityDot(QWidget):
    """A small status dot with a soft pulse for genuine processing states."""

    def __init__(self, state: str = "idle", diameter: int = 8, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._diameter = max(4, int(diameter))
        self._state = "idle"
        self._pulse = 0.0
        self.setFixedSize(self._diameter + 8, self._diameter + 8)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(1500)
        self._animation.setLoopCount(-1)
        self._animation.valueChanged.connect(self._on_pulse)
        self.set_state(state)

    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        self._state = str(state or "idle")
        active = self._state in {"processing", "running", "thinking", "focused", "planning"}
        if active and self.isVisible() and motion.animations_enabled():
            self._animation.start()
        else:
            self._animation.stop()
            self._pulse = 0.0
        self.setToolTip(self._state.title())
        self.update()

    def _on_pulse(self, value: Any) -> None:
        self._pulse = float(value)
        self.update()

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        self.set_state(self._state)

    def hideEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        self._animation.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: ANN001 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor(theme.state_color(self._state))
        center = QPointF(self.width() / 2.0, self.height() / 2.0)
        radius = self._diameter / 2.0
        if self._animation.state() == QAbstractAnimation.State.Running:
            halo = QColor(color)
            halo.setAlpha(int(46 * (1.0 - self._pulse)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            halo_radius = radius + 2.0 + 2.0 * (1.0 - self._pulse)
            painter.drawEllipse(center, halo_radius, halo_radius)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(center, radius, radius)
        painter.end()


class Toast(QFrame):
    """A small, reusable notification that fades/slides above the workspace."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 9, 16, 9)
        layout.setSpacing(8)
        self.dot = ActivityDot("success", 7, self)
        layout.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self.label = QLabel("", self)
        self.label.setObjectName("ToastText")
        self.label.setWordWrap(False)
        layout.addWidget(self.label, 1, Qt.AlignmentFlag.AlignVCenter)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._dismiss)
        self.hide()

    def show_message(self, text: str, duration_ms: int = 3200, state: str = "success") -> None:
        self._timer.stop()
        self.label.setText(text)
        self.dot.set_state(state)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        motion.fade_slide_in(self, offset=12, base_duration=motion.FAST)
        self._timer.start(max(900, int(duration_ms)))

    def _place(self) -> None:
        window = self.parentWidget()
        if window is None:
            return
        width = max(220, min(520, self.sizeHint().width() + 8))
        height = max(34, self.sizeHint().height())
        self.resize(width, height)
        x = max(12, (window.width() - width) // 2)
        y = max(12, window.height() - height - 36)
        self.move(x, y)

    def _dismiss(self) -> None:
        if not self.isVisible():
            return
        motion.fade_out(self, motion.FAST, self.hide)


def show_toast(window: QWidget, text: str, duration_ms: int = 3200, state: str = "success") -> None:
    toast = getattr(window, "_rp_toast", None)
    if not isinstance(toast, Toast) or toast.parentWidget() is not window:
        toast = Toast(window)
        window._rp_toast = toast  # type: ignore[attr-defined]
    toast.show_message(text, duration_ms, state)
