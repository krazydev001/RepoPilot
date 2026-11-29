"""About RepoPilot: real versions, counts and local diagnostics."""

from __future__ import annotations

import platform
import sqlite3
import sys

import PySide6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from repopilot.config import APP_NAME, APP_VERSION

from .context import AppContext
from .icons import logo_pixmap
from .system_info import format_system_info, gather_system_info
from .widgets import (
    badge,
    card,
    ghost_button,
    label,
    muted,
    section,
)


class AboutPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)

        hero = card()
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(22, 20, 22, 20)
        hero_layout.setSpacing(14)
        logo = QLabel()
        pixmap = logo_pixmap(44)
        if not pixmap.isNull():
            logo.setPixmap(pixmap)
        logo.setFixedSize(44, 44)
        hero_layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        column.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = label(APP_NAME, "title")
        title_row.addWidget(title)
        title_row.addWidget(badge(f"v{APP_VERSION}"))
        title_row.addStretch(1)
        column.addLayout(title_row)
        column.addWidget(
            muted(
                "A local-first coding workspace: chat with your projects, run builds and "
                "keep every decision on this machine.",
                wrap=True,
            )
        )
        hero_layout.addLayout(column, 1)
        layout.addWidget(hero)

        runtime = card()
        runtime_layout = QVBoxLayout(runtime)
        runtime_layout.setContentsMargins(20, 16, 20, 18)
        runtime_layout.setSpacing(8)
        runtime_layout.addWidget(section("Runtime"))
        self.runtime_label = muted("", wrap=True)
        runtime_layout.addWidget(self.runtime_label)
        self.storage_label = muted("", wrap=True)
        runtime_layout.addWidget(self.storage_label)
        layout.addWidget(runtime)

        workspace = card()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(20, 16, 20, 18)
        workspace_layout.setSpacing(8)
        workspace_layout.addWidget(section("This workspace"))
        self.workspace_label = muted("", wrap=True)
        workspace_layout.addWidget(self.workspace_label)
        layout.addWidget(workspace)

        license_card = card()
        license_layout = QVBoxLayout(license_card)
        license_layout.setContentsMargins(20, 16, 20, 18)
        license_layout.setSpacing(8)
        license_layout.addWidget(section("License & updates"))
        license_layout.addWidget(
            muted(
                "RepoPilot is released under the MIT License; the full text ships in "
                "LICENSE next to the application. Updates are installed manually — "
                "RepoPilot does not contact an update service in the background.",
                wrap=True,
            )
        )
        layout.addWidget(license_card)

        diagnostics = card()
        diagnostics_layout = QVBoxLayout(diagnostics)
        diagnostics_layout.setContentsMargins(20, 16, 20, 18)
        diagnostics_layout.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(section("Diagnostics"))
        head.addStretch(1)
        self.refresh_button = ghost_button("Refresh", "refresh")
        self.refresh_button.clicked.connect(self.reload)
        head.addWidget(self.refresh_button)
        diagnostics_layout.addLayout(head)
        self.diagnostics = QPlainTextEdit()
        self.diagnostics.setReadOnly(True)
        self.diagnostics.setObjectName("Output")
        self.diagnostics.setMinimumHeight(180)
        diagnostics_layout.addWidget(self.diagnostics)
        layout.addWidget(diagnostics, 1)

        self.reload()

    def reload(self) -> None:
        version_row = self.ctx.db.query_one("PRAGMA user_version") or {}
        version = version_row.get("user_version", "?")
        self.runtime_label.setText(
            f"Python {platform.python_version()} · PySide6 {PySide6.__version__} · "
            f"SQLite {sqlite3.sqlite_version}\n"
            f"{platform.system()} {platform.release()} ({platform.machine()})"
        )
        self.storage_label.setText(
            f"Data folder: {self.ctx.db.path.parent}\nDatabase schema: v{version} · "
            f"{self.ctx.secret_backend()}"
        )
        providers = self.ctx.db.list_providers()
        enabled = [provider for provider in providers if provider.get("enabled")]
        projects = self.ctx.db.list_projects()
        conversations = self.ctx.db.list_conversations()
        try:
            mcp = self.ctx.mcp.status()
            mcp_text = "running" if mcp.get("running") else (
                "enabled" if mcp.get("enabled") else "off"
            )
        except Exception:
            mcp_text = "unavailable"
        self.workspace_label.setText(
            f"{len(enabled)} of {len(providers)} providers enabled · "
            f"{len(projects)} attached project(s) · {len(conversations)} conversation(s)\n"
            f"Local MCP server: {mcp_text}"
        )
        try:
            self.diagnostics.setPlainText(format_system_info(gather_system_info(self.ctx)))
        except Exception as exc:  # pragma: no cover - diagnostics must not crash
            self.diagnostics.setPlainText(f"Diagnostics could not be collected: {exc}")
