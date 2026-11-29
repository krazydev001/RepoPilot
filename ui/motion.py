"""Reusable, reduced-motion-aware motion for the whole interface.

The module is deliberately small: every effect is an opacity, colour or short
geometry transition, there are no background timer loops, and headless test
runs (or systems asking for reduced motion) switch instantly.  Pages, widgets
and dialogs should use these helpers instead of creating one-off animations.
"""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QSequentialAnimationGroup,
    QTimer,
    Property,
    Qt,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QPushButton,
    QScrollArea,
    QWidget,
)

from . import theme

# Timing tokens.  ``NORMAL`` is the default for panels and page changes;
# ``FAST`` is for feedback that should feel immediate.
FAST = 140
NORMAL = 200
SLOW = 280

INTENSITY_FACTORS = {"subtle": 0.72, "balanced": 1.0}

_override: bool | None = None
_intensity = "balanced"


def set_enabled(enabled: bool) -> None:
    """Apply the user's motion preference (None restores system detection)."""

    global _override
    _override = bool(enabled)


def headless_session() -> bool:
    """True for deterministic offscreen runs where animation is pointless."""

    return os.getenv("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"


def system_reduced_motion() -> bool:
    """Respect the operating system/accessibility reduced-motion preference."""

    if os.getenv("QT_REDUCED_MOTION", "").strip().lower() in {"1", "true", "yes"}:
        return True
    app = QApplication.instance()
    if app is None:
        return False
    hints = app.styleHints()
    # Qt exposes the platform animation duration; 0 means animations are off.
    value = getattr(hints, "animationDuration", None)
    if callable(value):
        try:
            return int(value()) <= 0
        except (TypeError, ValueError):
            return False
    return False


def animations_enabled() -> bool:
    """Return whether subtle UI animation should run."""

    # Accessibility and headless runs always win: an explicit "animations on"
    # preference must never start timers in deterministic/offscreen sessions.
    if _override is False or system_reduced_motion() or headless_session():
        return False
    if _override is not None:
        return True
    if QApplication.instance() is None:
        return False
    return True


def apply_preferences(
    animations: bool = True,
    intensity_value: str = "balanced",
    reduce_motion: bool = False,
) -> None:
    """Apply the saved appearance preferences in one call.

    Reduced motion always wins over the animations switch so an accessibility
    preference can never be overridden by a stale boolean.
    """

    set_enabled(bool(animations) and not bool(reduce_motion))
    set_intensity(intensity_value)


def set_intensity(intensity: str) -> str:
    """Set the global motion intensity: ``subtle`` or ``balanced``."""

    global _intensity
    selected = str(intensity or "").strip().lower()
    _intensity = selected if selected in INTENSITY_FACTORS else "balanced"
    return _intensity


def intensity() -> str:
    return _intensity


def duration(base: int) -> int:
    """Scale a timing token by the selected intensity."""

    return max(90, int(round(int(base) * INTENSITY_FACTORS.get(_intensity, 1.0))))


def _effect(widget: QWidget) -> QGraphicsOpacityEffect:
    effect = widget.graphicsEffect()
    if isinstance(effect, QGraphicsOpacityEffect):
        return effect
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    return effect


def _finish_opacity(widget: QWidget, animation: QPropertyAnimation) -> None:
    if widget.property("opacityAnimation") is animation:
        widget.setGraphicsEffect(None)
        widget.setProperty("opacityAnimation", None)


def _animate_opacity(
    widget: QWidget,
    start: float,
    end: float,
    base_duration: int,
    on_finished: Callable[[], None] | None = None,
) -> None:
    if not animations_enabled():
        if on_finished is not None:
            on_finished()
        return
    previous = widget.property("opacityAnimation")
    if isinstance(previous, QPropertyAnimation):
        previous.stop()
    effect = _effect(widget)
    effect.setOpacity(start)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(duration(base_duration))
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.finished.connect(lambda: _finish_opacity(widget, animation))
    if on_finished is not None:
        animation.finished.connect(on_finished)
    widget.setProperty("opacityAnimation", animation)
    animation.start()


def fade_in(widget: QWidget, base_duration: int = NORMAL) -> None:
    # Animating a hidden widget would leave a stale effect behind; callers show
    # the widget first and animate from its showEvent instead.
    if not widget.isVisible():
        return
    _animate_opacity(widget, 0.0, 1.0, base_duration)


def fade_to(widget: QWidget, opacity: float, base_duration: int = FAST) -> None:
    effect = widget.graphicsEffect()
    current = effect.opacity() if isinstance(effect, QGraphicsOpacityEffect) else 1.0
    _animate_opacity(widget, current, max(0.0, min(1.0, opacity)), base_duration)


def fade_out(
    widget: QWidget,
    base_duration: int = FAST,
    on_finished: Callable[[], None] | None = None,
) -> None:
    _animate_opacity(widget, 1.0, 0.0, base_duration, on_finished)


def fade_slide_in(widget: QWidget, offset: int = 8, base_duration: int = NORMAL) -> None:
    """Fade a widget in while giving it a tiny upward settle.

    Only the widget itself moves; its parent layout stays untouched.  When the
    widget is not visible yet (the usual case for messages created just before
    insertion) callers should invoke this from ``showEvent``.
    """

    if not animations_enabled() or not widget.isVisible():
        return
    target = widget.geometry()
    if target.width() <= 1 or target.height() <= 1 or offset == 0:
        fade_in(widget, base_duration)
        return
    previous = widget.property("slideAnimation")
    if isinstance(previous, QParallelAnimationGroup):
        previous.stop()
    effect = _effect(widget)
    effect.setOpacity(0.0)
    widget.move(target.x(), target.y() + offset)

    group = QParallelAnimationGroup(widget)
    opacity = QPropertyAnimation(effect, b"opacity")
    opacity.setDuration(duration(base_duration))
    opacity.setStartValue(0.0)
    opacity.setEndValue(1.0)
    opacity.setEasingCurve(QEasingCurve.Type.OutCubic)
    group.addAnimation(opacity)

    position = QPropertyAnimation(widget, b"pos")
    position.setDuration(duration(base_duration))
    position.setStartValue(QPoint(target.x(), target.y() + offset))
    position.setEndValue(target.topLeft())
    position.setEasingCurve(QEasingCurve.Type.OutCubic)
    group.addAnimation(position)

    def finished() -> None:
        if widget.property("slideAnimation") is group:
            widget.setGeometry(target)
            widget.setGraphicsEffect(None)
            widget.setProperty("slideAnimation", None)

    group.finished.connect(finished)
    widget.setProperty("slideAnimation", group)
    group.start()


def page_transition(widget: QWidget, offset: int = 10, base_duration: int = NORMAL) -> None:
    """Shared page/panel switch: a short fade with a tiny upward settle.

    One helper is used by the page stack and the project workspace so both
    views feel identical and only ever run one transition at a time.
    """

    if not animations_enabled() or not widget.isVisible():
        return
    fade_slide_in(widget, offset=offset, base_duration=base_duration)


def staggered_reveal(
    widgets: list[QWidget],
    step: int = 24,
    offset: int = 5,
    base_duration: int = FAST,
) -> None:
    """Reveal a short list of widgets one after another.

    Used for phase rows and attachment chips: bounded, one-shot timers only, so
    nothing keeps repainting after the reveal is over.
    """

    if not animations_enabled():
        return
    for index, widget in enumerate(widgets):
        if widget is None:
            continue
        QTimer.singleShot(
            max(0, index * int(step)),
            lambda item=widget: fade_slide_in(item, offset=offset, base_duration=base_duration),
        )


def stop_animations(widget: QWidget) -> None:
    """Stop every animation this module attached to ``widget``.

    Called by widgets that are hidden or rebuilt so no timer or animation object
    outlives the visual it belongs to.
    """

    for name in ("opacityAnimation", "slideAnimation", "pulseAnimation", "widthAnimation"):
        animation = widget.property(name)
        if animation is not None:
            try:
                animation.stop()
            except RuntimeError:
                pass
            widget.setProperty(name, None)
    if isinstance(widget.graphicsEffect(), QGraphicsOpacityEffect):
        widget.graphicsEffect().setOpacity(1.0)
        widget.setGraphicsEffect(None)


def pulse(widget: QWidget, base_duration: int = SLOW, strength: float = 0.72) -> None:
    """A short opacity pulse used for success/copy/phase feedback."""

    if not animations_enabled() or not widget.isVisible():
        return
    previous = widget.property("pulseAnimation")
    if isinstance(previous, QSequentialAnimationGroup):
        previous.stop()
    effect = _effect(widget)
    effect.setOpacity(1.0)
    group = QSequentialAnimationGroup(widget)
    for start, end in ((1.0, strength), (strength, 1.0)):
        animation = QPropertyAnimation(effect, b"opacity")
        animation.setDuration(max(60, duration(base_duration) // 2))
        animation.setStartValue(start)
        animation.setEndValue(end)
        animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        group.addAnimation(animation)

    def finished() -> None:
        if widget.property("pulseAnimation") is group:
            widget.setGraphicsEffect(None)
            widget.setProperty("pulseAnimation", None)

    group.finished.connect(finished)
    widget.setProperty("pulseAnimation", group)
    group.start()


def animate_width(widget: QWidget, target: int, base_duration: int = NORMAL) -> None:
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
        animation.setDuration(duration(base_duration))
        animation.setStartValue(widget.width())
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(animation)
    group.finished.connect(lambda: widget.setFixedWidth(target))
    widget.setProperty("widthAnimation", group)
    group.start()


def animate_progress(bar, target: int, base_duration: int = SLOW) -> None:
    """Animate a real progress value; never used to invent progress."""

    value = max(0, int(target))
    if not animations_enabled() or bar.value() == value:
        bar.setValue(value)
        return
    previous = bar.property("progressAnimation")
    if isinstance(previous, QPropertyAnimation):
        previous.stop()
    animation = QPropertyAnimation(bar, b"value", bar)
    animation.setDuration(duration(base_duration))
    animation.setStartValue(bar.value())
    animation.setEndValue(value)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.finished.connect(
        lambda: bar.setProperty("progressAnimation", None)
        if bar.property("progressAnimation") is animation
        else None
    )
    bar.setProperty("progressAnimation", animation)
    animation.start()


def animate_scroll(scroll: QScrollArea, target: int | None = None, base_duration: int = SLOW) -> None:
    """Ease a scroll area to a value (the bottom by default)."""

    bar = scroll.verticalScrollBar()
    end = bar.maximum() if target is None else max(bar.minimum(), min(bar.maximum(), int(target)))
    if not animations_enabled() or bar.value() == end:
        bar.setValue(end)
        return
    previous = bar.property("scrollAnimation")
    if isinstance(previous, QPropertyAnimation):
        previous.stop()
    animation = QPropertyAnimation(bar, b"value", bar)
    animation.setDuration(duration(base_duration))
    animation.setStartValue(bar.value())
    animation.setEndValue(end)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.finished.connect(
        lambda: bar.setProperty("scrollAnimation", None)
        if bar.property("scrollAnimation") is animation
        else None
    )
    bar.setProperty("scrollAnimation", animation)
    animation.start()


def animate_popup(menu: QWidget) -> None:
    """Fade a menu/popover the first time it is shown."""

    if not animations_enabled() or getattr(menu, "_rp_fade_attached", False):
        return
    menu.setProperty("_rp_fade_attached", True)
    about_to_show = getattr(menu, "aboutToShow", None)
    if about_to_show is not None:
        # aboutToShow fires before the popup has a size; defer one event-loop
        # turn so the fade starts from the real geometry.
        about_to_show.connect(lambda: QTimer.singleShot(0, lambda: fade_in(menu, FAST)))


def attach_tree_animation(tree) -> None:
    """Give tree expansion a subtle reveal without animating every row.

    A low-strength viewport pulse is cheap (one repaint) and reads as a smooth
    expand/collapse, unlike animating dozens of individual rows.
    """

    if not animations_enabled() or getattr(tree, "_rp_tree_animation", False):
        return
    tree.setProperty("_rp_tree_animation", True)
    tree.itemExpanded.connect(lambda _item: pulse(tree.viewport(), FAST, 0.96))
    tree.itemCollapsed.connect(lambda _item: pulse(tree.viewport(), FAST, 0.96))


class PressFeedbackButton(QPushButton):
    """Button with a smooth hover tint and a short press opacity dip."""

    def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003 - Qt constructors
        super().__init__(*args, **kwargs)
        self._hover_progress = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def _get_hover_progress(self) -> float:
        return self._hover_progress

    def _set_hover_progress(self, value: float) -> None:
        self._hover_progress = float(value)
        self.update()

    hoverProgress = Property(float, _get_hover_progress, _set_hover_progress)

    def _animate_hover(self, target: float) -> None:
        if not animations_enabled():
            self._set_hover_progress(target)
            return
        previous = self.property("hoverAnimation")
        if isinstance(previous, QPropertyAnimation):
            previous.stop()
        animation = QPropertyAnimation(self, b"hoverProgress", self)
        animation.setDuration(duration(FAST))
        animation.setStartValue(self._hover_progress)
        animation.setEndValue(float(target))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(
            lambda: self.setProperty("hoverAnimation", None)
            if self.property("hoverAnimation") is animation
            else None
        )
        self.setProperty("hoverAnimation", animation)
        animation.start()

    def enterEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self.isEnabled():
            self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().paintEvent(event)
        if not self.isEnabled() or self._hover_progress <= 0.01:
            return
        variant = str(self.property("variant") or "")
        color = QColor("#FFFFFF") if variant in {"primary", "send", "stop"} else QColor(theme.accent())
        color.setAlpha(int((10 if variant in {"primary", "send", "stop"} else 16) * self._hover_progress))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        radius = 16.0 if variant in {"send", "stop"} else 9.0
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self.isEnabled() and animations_enabled():
            effect = _effect(self)
            effect.setOpacity(0.78)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if isinstance(self.graphicsEffect(), QGraphicsOpacityEffect):
            effect = self.graphicsEffect()
            animation = QPropertyAnimation(effect, b"opacity", self)
            animation.setDuration(duration(FAST))
            animation.setEndValue(1.0)
            animation.finished.connect(lambda: self.setGraphicsEffect(None))
            animation.start()
        super().mouseReleaseEvent(event)


def repolish(widget: QWidget) -> None:
    theme.refresh_styles(widget)
