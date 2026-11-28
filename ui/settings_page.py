"""General settings stored in SQLite, plus data folder access."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.config import DATA_DIR, DB_PATH, ensure_dirs
from repopilot.db import DatabaseInitializationError, create_database
from repopilot.defaults import DEFAULT_MODE, MODE_LABELS, MODES

from .context import AppContext
from .widgets import card, divider, ghost_button, label, muted, primary_button, section, toast_message


class SettingsPage(QWidget):
    settings_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label("General settings", "title"))
        layout.addWidget(
            muted(
                "These values are stored in SQLite and applied the next time a request runs. "
                "API keys are not here — they live only in the Windows Credential Manager.",
                wrap=True,
            )
        )

        body = card()
        form = QFormLayout(body)
        form.setContentsMargins(20, 18, 20, 18)
        form.setSpacing(12)

        self.context_spin = QSpinBox()
        self.context_spin.setRange(4_000, 400_000)
        self.context_spin.setSingleStep(5_000)
        self.context_spin.setSuffix(" chars")
        form.addRow("Context budget", self.context_spin)

        self.review_files_spin = QSpinBox()
        self.review_files_spin.setRange(1, 200)
        form.addRow("Review files per run", self.review_files_spin)

        self.test_timeout_spin = QSpinBox()
        self.test_timeout_spin.setRange(10, 3600)
        self.test_timeout_spin.setSuffix(" s")
        form.addRow("Test timeout", self.test_timeout_spin)

        self.ignored_dirs_edit = QLineEdit()
        self.ignored_dirs_edit.setPlaceholderText("comma-separated directory names")
        form.addRow("Ignored folders", self.ignored_dirs_edit)

        self.ignored_files_edit = QLineEdit()
        self.ignored_files_edit.setPlaceholderText("comma-separated file names or globs")
        form.addRow("Ignored files", self.ignored_files_edit)

        self.default_mode_combo = QComboBox()
        self.default_mode_combo.setMinimumWidth(260)
        for mode in MODES:
            self.default_mode_combo.addItem(MODE_LABELS[mode], mode)
        form.addRow("Default mode", self.default_mode_combo)

        self.auto_scan_check = QCheckBox("Rescan a project when it is re-attached")
        form.addRow("Scanning", self.auto_scan_check)

        layout.addWidget(body)

        storage = card()
        storage_layout = QVBoxLayout(storage)
        storage_layout.setContentsMargins(20, 16, 20, 18)
        storage_layout.setSpacing(8)
        storage_layout.addWidget(section("Storage"))
        self.storage_label = muted("")
        storage_layout.addWidget(self.storage_label)
        storage_row = QHBoxLayout()
        self.open_folder_button = ghost_button("Open data folder")
        self.open_folder_button.clicked.connect(self.open_data_folder)
        storage_row.addWidget(self.open_folder_button)
        self.create_db_button = ghost_button("Create database")
        self.create_db_button.setToolTip(
            "Create a fresh local database; an existing one is kept as a backup"
        )
        self.create_db_button.clicked.connect(self.create_database)
        storage_row.addWidget(self.create_db_button)
        storage_row.addStretch(1)
        storage_layout.addLayout(storage_row)
        storage_layout.addWidget(
            muted(
                "Creating a database never deletes the current one: it is renamed "
                "with a timestamp next to the new file. Restart RepoPilot afterwards.",
                wrap=True,
            )
        )
        layout.addWidget(storage)

        layout.addWidget(divider())

        actions = QHBoxLayout()
        self.save_button = primary_button("Save settings")
        self.save_button.clicked.connect(self.save)
        actions.addWidget(self.save_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)

        self.reload()

    def reload(self) -> None:
        self.context_spin.setValue(self.ctx.setting_int("context_chars", 60_000))
        self.review_files_spin.setValue(self.ctx.setting_int("review_max_files", 40))
        self.test_timeout_spin.setValue(self.ctx.setting_int("test_timeout", 300))
        self.ignored_dirs_edit.setText(self.ctx.setting("ignored_dirs", ""))
        self.ignored_files_edit.setText(self.ctx.setting("ignored_files", ""))
        self.auto_scan_check.setChecked(self.ctx.setting("auto_scan", "true") == "true")

        mode = self.ctx.task_mode() or DEFAULT_MODE
        index = self.default_mode_combo.findData(mode)
        self.default_mode_combo.setCurrentIndex(max(0, index))

        version_row = self.ctx.db.query_one("PRAGMA user_version")
        version = (version_row or {}).get("user_version", "?")
        size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
        self.storage_label.setText(
            f"Data folder: {DATA_DIR}\n"
            f"Database: {DB_PATH} · schema v{version} · {self._human_size(size)} · "
            f"{self.ctx.secret_backend()}"
        )

    @staticmethod
    def _human_size(size: int) -> str:
        value = float(max(0, int(size)))
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
            value /= 1024
        return f"{value:.1f} GB"

    def create_database(self) -> None:
        """Create a fresh database, keeping the current one as a backup."""

        exists = DB_PATH.exists() and DB_PATH.stat().st_size > 0
        if exists:
            answer = QMessageBox.question(
                self,
                "Create a new database",
                "RepoPilot will rename the current database to a timestamped backup "
                f"in {DB_PATH.parent} and create an empty one in its place.\n\n"
                "Conversations, projects, settings and MCP approvals start empty. "
                "API keys stay in the Windows Credential Manager.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            result = create_database(DB_PATH)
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

    def save(self) -> None:
        values: dict[str, Any] = {
            "context_chars": str(self.context_spin.value()),
            "review_max_files": str(self.review_files_spin.value()),
            "test_timeout": str(self.test_timeout_spin.value()),
            "ignored_dirs": self.ignored_dirs_edit.text().strip(),
            "ignored_files": self.ignored_files_edit.text().strip(),
            "task_mode": str(self.default_mode_combo.currentData() or DEFAULT_MODE),
            "auto_scan": "true" if self.auto_scan_check.isChecked() else "false",
        }
        try:
            self.ctx.db.set_settings(values)
        except Exception as exc:  # pragma: no cover - defensive
            QMessageBox.critical(self, "Could not save settings", str(exc))
            return
        self.ctx.context_engine.default_budget = int(values["context_chars"])
        self.settings_changed.emit()
        toast_message(self, "Settings saved.")

    def open_data_folder(self) -> None:
        ensure_dirs()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA_DIR)))
