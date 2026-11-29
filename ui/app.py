"""Application bootstrap for the RepoPilot desktop client."""

from __future__ import annotations

import sys
import traceback

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from repopilot.config import APP_NAME, DATA_DIR, ensure_dirs
from repopilot.db import DatabaseInitializationError

from . import effects, motion, theme
from .context import build_context
from .main_window import MainWindow
from .setup_page import setup_is_needed


def use_dark_title_bar(window, dark: bool | None = None) -> bool:
    """Ask Windows for a title bar that matches the active appearance.

    Returns True when the DWM attribute was accepted. Any failure is harmless:
    the window simply keeps the system title-bar colour.
    """

    return theme.apply_native_title_bar(window, dark)


def run(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    ensure_dirs()

    # One GUI instance per data directory: stale locks from a crash are reclaimed
    # once the recorded process is gone.
    instance_lock = QLockFile(str(DATA_DIR / "repopilot.lock"))
    instance_lock.setStaleLockTime(30_000)
    if not instance_lock.tryLock(100):
        QMessageBox.information(
            None,
            APP_NAME,
            f"{APP_NAME} is already running. Switch to its window instead of "
            "starting a second copy.",
        )
        return 0
    app._instance_lock = instance_lock

    try:
        ctx = build_context()
    except Exception as exc:  # pragma: no cover - startup failure path
        theme.apply_theme(app)
        if isinstance(exc, DatabaseInitializationError):
            heading = "The local database could not be opened safely."
            detail = exc.suggestion or "Restore the database from a backup."
        else:
            heading = f"An unexpected startup error occurred: {type(exc).__name__}."
            detail = traceback.format_exc(limit=3)
        QMessageBox.critical(
            None,
            f"{APP_NAME} could not start",
            f"{heading}\n\n{exc}\n\n{detail}",
        )
        return 1

    theme.set_theme_mode(ctx.setting("theme_mode", "light"))
    theme.set_dynamic_accents(
        ctx.setting("dynamic_accents", "true").strip().lower() != "false"
    )
    theme.apply_theme(
        app,
        ctx.setting("accent", theme.ACCENT),
        ctx.setting_int("font_size", 10),
    )
    motion.apply_preferences(
        animations=ctx.setting("animations", "true").strip().lower() != "false",
        intensity_value=ctx.setting("animation_intensity", "balanced"),
        reduce_motion=ctx.setting("reduce_motion", "false").strip().lower() == "true",
    )
    effects.set_ambient_enabled(
        ctx.setting(
            "ambient_effects", ctx.setting("background_glow", "true")
        ).strip().lower()
        != "false"
    )

    window = MainWindow(ctx)
    if setup_is_needed(ctx):
        window.show_setup()
    window.show()
    use_dark_title_bar(window)
    return app.exec()
