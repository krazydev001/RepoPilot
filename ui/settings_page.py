"""General settings: workspace defaults and the context budget."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.defaults import DEFAULT_MODE, MODE_LABELS, MODES

from .context import AppContext
from .widgets import (
    card,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
    ToggleSwitch,
)

DEFAULTS = {"context_chars": 60_000, "task_mode": DEFAULT_MODE, "auto_scan": True}


class SettingsPage(QWidget):
    settings_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(label("General", "title"))
        layout.addWidget(
            muted(
                "Defaults used when you start a chat, attach a folder or send a request. "
                "Everything is stored in the local database.",
                wrap=True,
            )
        )

        workspace = card()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(20, 16, 20, 18)
        workspace_layout.setSpacing(10)
        workspace_layout.addWidget(section("Workspace"))
        workspace_layout.addWidget(
            muted("These choices apply to new conversations; open chats keep their own mode.")
        )
        form = QFormLayout()
        form.setContentsMargins(0, 4, 0, 0)
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(12)

        self.default_mode_combo = QComboBox()
        self.default_mode_combo.setMinimumWidth(240)
        for mode in MODES:
            self.default_mode_combo.addItem(MODE_LABELS[mode], mode)
        form.addRow("Default task mode", self.default_mode_combo)

        self.auto_scan_check = ToggleSwitch()
        self.auto_scan_check.setAccessibleName("Re-index a project when it is re-attached")
        form.addRow("Re-index on re-attach", self.auto_scan_check)
        workspace_layout.addLayout(form)
        layout.addWidget(workspace)

        context_card = card()
        context_layout = QVBoxLayout(context_card)
        context_layout.setContentsMargins(20, 16, 20, 18)
        context_layout.setSpacing(10)
        context_layout.addWidget(section("Context"))
        context_layout.addWidget(
            muted(
                "The maximum amount of project source RepoPilot may send with one request. "
                "Larger budgets cost more tokens."
            )
        )
        context_form = QFormLayout()
        context_form.setContentsMargins(0, 4, 0, 0)
        context_form.setHorizontalSpacing(24)
        context_form.setVerticalSpacing(12)
        self.context_spin = QSpinBox()
        self.context_spin.setRange(4_000, 400_000)
        self.context_spin.setSingleStep(5_000)
        self.context_spin.setSuffix(" characters")
        self.context_spin.setMinimumWidth(200)
        context_form.addRow("Context budget", self.context_spin)
        context_layout.addLayout(context_form)
        layout.addWidget(context_card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.save_button = primary_button("Save changes")
        self.save_button.clicked.connect(self.save)
        actions.addWidget(self.save_button)
        self.reset_button = ghost_button("Reset defaults")
        self.reset_button.clicked.connect(self.reset)
        actions.addWidget(self.reset_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)

        self.reload()

    def reload(self) -> None:
        self.context_spin.setValue(
            self.ctx.setting_int("context_chars", DEFAULTS["context_chars"])
        )
        self.auto_scan_check.setChecked(self.ctx.setting("auto_scan", "true") == "true")
        mode = self.ctx.task_mode() or DEFAULT_MODE
        index = self.default_mode_combo.findData(mode)
        self.default_mode_combo.setCurrentIndex(max(0, index))

    def save(self) -> None:
        values = {
            "context_chars": str(self.context_spin.value()),
            "task_mode": str(self.default_mode_combo.currentData() or DEFAULT_MODE),
            "auto_scan": "true" if self.auto_scan_check.isChecked() else "false",
        }
        try:
            self.ctx.db.set_settings(values)
        except Exception as exc:  # pragma: no cover - defensive
            toast_message(self, f"Could not save settings: {exc}")
            return
        self.ctx.context_engine.default_budget = int(values["context_chars"])
        self.settings_changed.emit()
        toast_message(self, "General settings saved.")

    def reset(self) -> None:
        self.context_spin.setValue(DEFAULTS["context_chars"])
        self.auto_scan_check.setChecked(DEFAULTS["auto_scan"])
        index = self.default_mode_combo.findData(DEFAULTS["task_mode"])
        self.default_mode_combo.setCurrentIndex(max(0, index))
        self.save()
