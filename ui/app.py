"""Application bootstrap for the RepoPilot desktop client."""

from __future__ import annotations

import sys
import traceback

from PySide6.QtWidgets import QApplication, QMessageBox

from repopilot.config import APP_NAME, ensure_dirs
from repopilot.db import DatabaseInitializationError

from . import motion, theme
from .context import build_context
from .main_window import MainWindow


def use_dark_title_bar(window) -> bool:
    """Ask Windows for a dark native title bar so the chrome matches the app.

    Returns True when the DWM attribute was accepted. Any failure is harmless:
    the window simply keeps the system title-bar colour.
    """

    if sys.platform != "win32":
        return False
    try:
        import ctypes

        value = ctypes.c_int(1)
        handle = int(window.winId())
        if not handle:
            return False
        dwmapi = ctypes.windll.dwmapi
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            result = dwmapi.DwmSetWindowAttribute(
                handle,
                ctypes.c_uint(attribute),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if result == 0:
                return True
    except Exception:
        return False
    return False


def run(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    ensure_dirs()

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

    theme.apply_theme(
        app,
        ctx.setting("accent", theme.ACCENT),
        ctx.setting_int("font_size", 10),
    )
    motion.set_enabled(ctx.setting("reduce_motion", "false").strip().lower() != "true")

    window = MainWindow(ctx)
    window.show()
    use_dark_title_bar(window)
    return app.exec()
