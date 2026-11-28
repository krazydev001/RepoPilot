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

        self.default_agent_combo = QComboBox()
        self.default_agent_combo.setMinimumWidth(260)
        form.addRow("Default agent", self.default_agent_combo)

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
        self.schema_label = muted("")
        storage_layout.addWidget(self.schema_label)
        storage_row = QHBoxLayout()
        self.open_folder_button = ghost_button("Open data folder")
        self.open_folder_button.clicked.connect(self.open_data_folder)
        storage_row.addWidget(self.open_folder_button)
        storage_row.addStretch(1)
        storage_layout.addLayout(storage_row)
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

        self.default_agent_combo.clear()
        self.default_agent_combo.addItem("None", "")
        for agent in self.ctx.db.list_agents():
            self.default_agent_combo.addItem(str(agent["name"]), agent["id"])
        index = self.default_agent_combo.findData(self.ctx.setting("default_agent_id", ""))
        self.default_agent_combo.setCurrentIndex(max(0, index))

        self.storage_label.setText(f"Data folder: {DATA_DIR}\nDatabase: {DB_PATH}")
        version_row = self.ctx.db.query_one("PRAGMA user_version")
        version = (version_row or {}).get("user_version", "?")
        self.schema_label.setText(
            f"Schema version: {version} · Secret backend: {self.ctx.secret_backend()}"
        )

    def save(self) -> None:
        values: dict[str, Any] = {
            "context_chars": str(self.context_spin.value()),
            "review_max_files": str(self.review_files_spin.value()),
            "test_timeout": str(self.test_timeout_spin.value()),
            "ignored_dirs": self.ignored_dirs_edit.text().strip(),
            "ignored_files": self.ignored_files_edit.text().strip(),
            "default_agent_id": str(self.default_agent_combo.currentData() or ""),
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
