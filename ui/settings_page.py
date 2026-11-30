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

from repopilot.config import CONTEXT_CHARS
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

DEFAULTS = {
    "task_mode": DEFAULT_MODE,
    "auto_scan": True,
    "context_chars": CONTEXT_CHARS,
}

# Keep the same floor as ContextEngine.select() so a saved value is always
# usable. The ceiling is generous enough for large repositories while still
# preventing an accidental multi-million-character request.
CONTEXT_MIN = 4_000
CONTEXT_MAX = 400_000
CONTEXT_STEP = 1_000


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

        self.context_spin = QSpinBox()
        self.context_spin.setRange(CONTEXT_MIN, CONTEXT_MAX)
        self.context_spin.setSingleStep(CONTEXT_STEP)
        self.context_spin.setSuffix(" chars")
        self.context_spin.setMinimumWidth(180)
        self.context_spin.setAccessibleName("Project context budget")
        self.context_spin.setToolTip(
            "Maximum characters of project context attached to each chat request. "
            f"Allowed range: {CONTEXT_MIN:,}–{CONTEXT_MAX:,}."
        )
        form.addRow("Context budget", self.context_spin)
        workspace_layout.addLayout(form)
        layout.addWidget(workspace)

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
        self.auto_scan_check.setChecked(self.ctx.setting("auto_scan", "true") == "true")
        mode = self.ctx.task_mode() or DEFAULT_MODE
        index = self.default_mode_combo.findData(mode)
        self.default_mode_combo.setCurrentIndex(max(0, index))
        self.context_spin.setValue(
            self.ctx.setting_int("context_chars", DEFAULTS["context_chars"])
        )

    def save(self) -> None:
        values = {
            "task_mode": str(self.default_mode_combo.currentData() or DEFAULT_MODE),
            "auto_scan": "true" if self.auto_scan_check.isChecked() else "false",
            "context_chars": str(self.context_spin.value()),
        }
        try:
            self.ctx.db.set_settings(values)
        except Exception as exc:  # pragma: no cover - defensive
            toast_message(self, f"Could not save settings: {exc}")
            return
        self.settings_changed.emit()
        toast_message(self, "General settings saved.")

    def reset(self) -> None:
        self.auto_scan_check.setChecked(DEFAULTS["auto_scan"])
        index = self.default_mode_combo.findData(DEFAULTS["task_mode"])
        self.default_mode_combo.setCurrentIndex(max(0, index))
        self.context_spin.setValue(DEFAULTS["context_chars"])
        self.save()
