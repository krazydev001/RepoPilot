"""Tests for the shared motion system, ambient effects and toast notifications.

Everything runs offscreen, where animation itself is intentionally disabled;
these tests therefore assert the preference plumbing and the observable
end states rather than frame-by-frame animation.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


@pytest.fixture(autouse=True)
def restore_motion():
    """Each test starts from the application defaults and restores them."""

    from ui import effects, motion

    motion.set_enabled(None)
    motion.set_intensity("balanced")
    effects.set_ambient_enabled(True)
    yield
    motion.set_enabled(None)
    motion.set_intensity("balanced")
    effects.set_ambient_enabled(True)


def test_headless_sessions_never_start_animations(qapp):
    from ui import motion

    motion.set_enabled(True)
    assert motion.animations_enabled() is False
    assert motion.headless_session() is True


def test_preferences_apply_intensity_and_reduced_motion_wins():
    from ui import motion

    motion.apply_preferences(animations=True, intensity_value="subtle", reduce_motion=False)
    assert motion.intensity() == "subtle"
    assert motion.duration(motion.NORMAL) < motion.NORMAL

    motion.apply_preferences(animations=True, intensity_value="balanced", reduce_motion=True)
    assert motion.intensity() == "balanced"
    # Reduced motion overrides the animations switch, never the other way round.
    assert motion.animations_enabled() is False


def test_unknown_intensity_falls_back_to_balanced():
    from ui import motion

    assert motion.set_intensity("extreme") == "balanced"
    assert motion.duration(motion.FAST) >= 90


def test_appearance_page_persists_motion_preferences(qapp, tmp_path):
    from ui import effects, motion
    from ui.appearance_page import AppearancePage
    from ui.context import build_context

    ctx = build_context(tmp_path / "motion.db")
    page = AppearancePage(ctx)
    try:
        page.animations_check.setChecked(False)
        page.glow_check.setChecked(False)
        page.motion_check.setChecked(True)
        page.intensity_combo.setCurrentIndex(page.intensity_combo.findData("subtle"))
        page.apply()

        assert ctx.db.get_setting("animations") == "false"
        assert ctx.db.get_setting("reduce_motion") == "true"
        assert ctx.db.get_setting("animation_intensity") == "subtle"
        assert ctx.db.get_setting("ambient_effects") == "false"
        assert ctx.db.get_setting("background_glow") == "false"
        assert effects.ambient_enabled() is False
        assert motion.intensity() == "subtle"
        assert motion.animations_enabled() is False

        # A fresh page reads the saved preferences back, not the defaults.
        page.reload()
        assert page.animations_check.isChecked() is False
        assert page.motion_check.isChecked() is True
        assert page.glow_check.isChecked() is False
        assert page.intensity_combo.currentData() == "subtle"
        # Intensity is disabled while motion cannot run.
        assert page.intensity_combo.isEnabled() is False
    finally:
        page.deleteLater()


def test_animations_switch_re_enables_intensity_control(qapp, tmp_path):
    from ui.appearance_page import AppearancePage
    from ui.context import build_context

    ctx = build_context(tmp_path / "motion-switch.db")
    page = AppearancePage(ctx)
    try:
        page.motion_check.setChecked(True)
        assert page.intensity_combo.isEnabled() is False
        page.motion_check.setChecked(False)
        assert page.intensity_combo.isEnabled() is True
        page.animations_check.setChecked(False)
        assert page.intensity_combo.isEnabled() is False
    finally:
        page.deleteLater()


def test_page_transition_and_fades_are_safe_when_disabled(qapp):
    from PySide6.QtWidgets import QWidget

    from ui import motion

    widget = QWidget()
    widget.resize(200, 100)
    widget.show()
    qapp.processEvents()
    try:
        motion.page_transition(widget)
        motion.fade_in(widget)
        motion.pulse(widget)
        motion.staggered_reveal([widget])
        motion.animate_width(widget, 160)
        assert widget.width() == 160
        assert widget.graphicsEffect() is None
    finally:
        widget.deleteLater()


def test_state_colors_cover_success_warning_error_and_info(qapp):
    from ui import theme

    states = ("success", "warning", "error", "info", "running", "idle")
    colors = {state: theme.state_color(state) for state in states}
    assert all(value.startswith("#") for value in colors.values())
    assert colors["success"] != colors["error"]
    assert colors["warning"] != colors["info"]


def test_toast_shows_each_state_and_replaces_its_message(qapp):
    from PySide6.QtWidgets import QWidget

    from ui.effects import Toast

    host = QWidget()
    host.resize(800, 600)
    host.show()
    qapp.processEvents()
    try:
        toast = Toast(host)
        for state in ("success", "warning", "error", "info"):
            toast.show_message(f"{state} message", duration_ms=5000, state=state)
            qapp.processEvents()
            assert toast.isVisible()
            assert toast.label.text() == f"{state} message"
            assert toast.dot.state() == state
        assert toast.width() <= host.width()
        assert toast.y() + toast.height() <= host.height()
        toast._dismiss()
        qapp.processEvents()
    finally:
        host.deleteLater()


def test_show_toast_reuses_one_toast_per_window(qapp):
    from PySide6.QtWidgets import QWidget

    from ui.effects import Toast, show_toast

    host = QWidget()
    host.resize(800, 600)
    host.show()
    qapp.processEvents()
    try:
        show_toast(host, "Saved", state="success")
        first = host._rp_toast
        assert isinstance(first, Toast)
        show_toast(host, "Still the same toast", state="info")
        assert host._rp_toast is first
        assert first.label.text() == "Still the same toast"
        assert first.dot.state() == "info"
    finally:
        host.deleteLater()
