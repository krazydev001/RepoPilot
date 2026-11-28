"""Small, reduced-motion-aware Qt animations.

Every animation here is short (150–300 ms), uses opacity or width only and has
no timer loop. Offscreen test runs and systems requesting reduced motion get
instant state changes instead.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEasingCurve, QParallelAnimationGroup, QPropertyAnimation
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QPushButton, QWidget

from . import theme

FAST = 150
NORMAL = 200
SLOW = 280

_override: bool | None = None


def set_enabled(enabled: bool) -> None:
    """Apply the user's motion preference (None restores system detection)."""

    global _override
    _override = bool(enabled)


def animations_enabled() -> bool:
    """Return whether subtle UI animation should run."""

    if _override is False:
        return False
    if os.getenv("QT_REDUCED_MOTION", "").strip().lower() in {"1", "true", "yes"}:
        return False
    app = QApplication.instance()
    if app is None:
        return False
    # Headless UI runs should be deterministic; visible desktop sessions animate.
    if os.getenv("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return False
    hints = app.styleHints()
    for name in ("animationDuration", "hasAnimation"):
        value = getattr(hints, name, None)
        if callable(value):
            try:
                if int(value()) <= 0:
                    return False
            except (TypeError, ValueError):
                pass
    return True


def _effect(widget: QWidget) -> QGraphicsOpacityEffect:
    effect = widget.graphicsEffect()
    if isinstance(effect, QGraphicsOpacityEffect):
        return effect
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    return effect


def _opacity(widget: QWidget, start: float, end: float, duration: int) -> None:
    if not animations_enabled():
        return
    effect = _effect(widget)
    effect.setOpacity(start)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(duration)
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.finished.connect(lambda: widget.setGraphicsEffect(None))
    animation.start()


def fade_in(widget: QWidget, duration: int = NORMAL) -> None:
    _opacity(widget, 0.0, 1.0, duration)


def fade_to(widget: QWidget, opacity: float, duration: int = FAST) -> None:
    _opacity(widget, 1.0 if widget.graphicsEffect() is None else 0.85, opacity, duration)


def animate_width(widget: QWidget, target: int, duration: int = NORMAL) -> None:
    """Animate a fixed-width widget to ``target`` without changing its content."""

    if not animations_enabled() or widget.width() == target:
        widget.setFixedWidth(target)
        return
    previous = widget.property("widthAnimation")
    if previous is not None:
        try:
            previous.stop()
        except RuntimeError:
            pass
    group = QParallelAnimationGroup(widget)
    for name in (b"minimumWidth", b"maximumWidth"):
        animation = QPropertyAnimation(widget, name)
        animation.setDuration(duration)
        animation.setStartValue(widget.width())
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(animation)
    group.finished.connect(lambda: widget.setFixedWidth(target))
    widget.setProperty("widthAnimation", group)
    group.start()


class PressFeedbackButton(QPushButton):
    """Button with a short opacity dip on press, skipped for reduced motion."""

    def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003 - Qt constructors
        super().__init__(*args, **kwargs)

    def mousePressEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self.isEnabled() and animations_enabled():
            effect = _effect(self)
            effect.setOpacity(0.78)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if isinstance(self.graphicsEffect(), QGraphicsOpacityEffect):
            effect = self.graphicsEffect()
            animation = QPropertyAnimation(effect, b"opacity", self)
            animation.setDuration(FAST)
            animation.setEndValue(1.0)
            animation.finished.connect(lambda: self.setGraphicsEffect(None))
            animation.start()
        super().mouseReleaseEvent(event)


def repolish(widget: QWidget) -> None:
    theme.refresh_styles(widget)
