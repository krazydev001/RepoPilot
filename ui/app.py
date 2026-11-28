"""Application bootstrap for the RepoPilot desktop client."""

from __future__ import annotations

import sys
import traceback

from PySide6.QtWidgets import QApplication, QMessageBox

from repopilot.config import APP_NAME, ensure_dirs
from repopilot.db import DatabaseInitializationError

from . import theme
from .context import build_context
from .main_window import MainWindow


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

    window = MainWindow(ctx)
    window.show()
    return app.exec()
