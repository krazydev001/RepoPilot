"""Storage & data: where RepoPilot keeps its local database and how to manage it."""

from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.db import DatabaseInitializationError, create_database

from .context import AppContext
from .widgets import (
    card,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)


def _human_size(size: int) -> str:
    value = float(max(0, int(size)))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


class StoragePage(QWidget):
    settings_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(label("Storage & Data", "title"))
        layout.addWidget(
            muted(
                "RepoPilot keeps everything in one local SQLite file. API keys are never "
                "stored here — they stay in the Windows Credential Manager.",
                wrap=True,
            )
        )

        self.location_card = card()
        location_layout = QVBoxLayout(self.location_card)
        location_layout.setContentsMargins(20, 16, 20, 18)
        location_layout.setSpacing(8)
        location_layout.addWidget(section("Location"))
        self.folder_label = muted("", wrap=True)
        location_layout.addWidget(self.folder_label)
        self.database_label = muted("", wrap=True)
        location_layout.addWidget(self.database_label)
        self.backend_label = muted("", wrap=True)
        location_layout.addWidget(self.backend_label)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.open_button = primary_button("Open data folder", "folder")
        self.open_button.clicked.connect(self.open_data_folder)
        buttons.addWidget(self.open_button)
        self.reload_button = ghost_button("Refresh", "refresh")
        self.reload_button.clicked.connect(self.reload)
        buttons.addWidget(self.reload_button)
        buttons.addStretch(1)
        location_layout.addLayout(buttons)
        layout.addWidget(self.location_card)

        stats_card = card()
        stats_layout = QVBoxLayout(stats_card)
        stats_layout.setContentsMargins(20, 16, 20, 18)
        stats_layout.setSpacing(10)
        stats_layout.addWidget(section("What is stored"))
        self.stats_label = muted("", wrap=True)
        stats_layout.addWidget(self.stats_label)
        self.stats_grid = QHBoxLayout()
        self.stats_grid.setSpacing(18)
        stats_layout.addLayout(self.stats_grid)
        layout.addWidget(stats_card)

        maintenance = card()
        maintenance_layout = QVBoxLayout(maintenance)
        maintenance_layout.setContentsMargins(20, 16, 20, 18)
        maintenance_layout.setSpacing(10)
        maintenance_layout.addWidget(section("Maintenance"))
        maintenance_layout.addWidget(
            muted(
                "Create a fresh database if the current one is damaged. The existing file "
                "is renamed with a timestamp next to the new one, never deleted."
            )
        )
        maintenance_row = QHBoxLayout()
        maintenance_row.setSpacing(8)
        self.create_button = ghost_button("Create new database")
        self.create_button.clicked.connect(self.create_database)
        maintenance_row.addWidget(self.create_button)
        maintenance_row.addStretch(1)
        maintenance_layout.addLayout(maintenance_row)
        layout.addWidget(maintenance)
        layout.addStretch(1)

        self.reload()

    def reload(self) -> None:
        path = self.ctx.db.path
        size = path.stat().st_size if path.exists() else 0
        version_row = self.ctx.db.query_one("PRAGMA user_version") or {}
        version = version_row.get("user_version", "?")
        self.folder_label.setText(f"Data folder: {path.parent}")
        self.database_label.setText(
            f"Database: {path} · schema v{version} · {_human_size(size)}"
        )
        self.backend_label.setText(f"Secrets: {self.ctx.secret_backend()}")
        conversations = self.ctx.db.query_one("SELECT COUNT(*) AS total FROM conversations") or {}
        projects = self.ctx.db.query_one("SELECT COUNT(*) AS total FROM projects") or {}
        messages = self.ctx.db.query_one("SELECT COUNT(*) AS total FROM messages") or {}
        self.stats_label.setText(
            "Conversations, projects and messages live in this database. Project files "
            "are never copied into it — only their index."
        )
        while self.stats_grid.count():
            item = self.stats_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for title, value in (
            ("Conversations", int(conversations.get("total") or 0)),
            ("Messages", int(messages.get("total") or 0)),
            ("Projects", int(projects.get("total") or 0)),
        ):
            self.stats_grid.addWidget(self._stat(title, value))
        self.stats_grid.addStretch(1)

    @staticmethod
    def _stat(title: str, value: int) -> QFrame:
        box = QFrame()
        box.setObjectName("StatBox")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(2)
        number = label(f"{value:,}", "subtitle")
        number.setStyleSheet("font-size: 15pt; font-weight: 650;")
        layout.addWidget(number)
        layout.addWidget(muted(title, wrap=False))
        return box

    def open_data_folder(self) -> None:
        folder = self.ctx.db.path.parent
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def create_database(self) -> None:
        path = self.ctx.db.path
        exists = path.exists() and path.stat().st_size > 0
        if exists:
            answer = QMessageBox.question(
                self,
                "Create a new database",
                "RepoPilot will rename the current database to a timestamped backup "
                f"in {path.parent} and create an empty one in its place.\n\n"
                "Conversations, projects, settings and MCP approvals start empty. "
                "API keys stay in the Windows Credential Manager.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            result = create_database(path)
        except DatabaseInitializationError as exc:
            QMessageBox.critical(self, "Could not create the database", str(exc))
            return
        lines = [
            "Database created.",
            "",
            f"File: {result['path']}",
            f"Schema: v{result['schema_version']} · {len(result['tables'])} tables · "
            f"{result['providers']} providers seeded",
        ]
        if result["backup"]:
            lines += ["", f"Previous database kept as: {result['backup']}"]
        lines += ["", "Restart RepoPilot to work with the new database."]
        QMessageBox.information(self, "Database created", "\n".join(lines))
        self.reload()
        self.settings_changed.emit()
        toast_message(self, "New database created; restart RepoPilot to use it.")
