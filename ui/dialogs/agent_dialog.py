"""Create or edit an agent configuration."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.agents.manager import DEFAULT_PERMISSIONS, TOOL_OPTIONS
from repopilot.defaults import AGENT_TYPES

from ..context import AppContext
from ..models import cached_models
from ..widgets import muted


class AgentDialog(QDialog):
    def __init__(
        self,
        ctx: AppContext,
        agent: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.agent = agent
        self.setWindowTitle("Edit agent" if agent else "New agent")
        self.setMinimumWidth(560)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Release reviewer")
        form.addRow("Name", self.name_edit)

        self.description_edit = QLineEdit()
        self.description_edit.setPlaceholderText("What this agent is for")
        form.addRow("Description", self.description_edit)

        self.type_combo = QComboBox()
        for key, label_text in AGENT_TYPES.items():
            self.type_combo.addItem(label_text, key)
        form.addRow("Agent type", self.type_combo)

        self.provider_combo = QComboBox()
        self.provider_combo.addItem("No provider", "")
        for provider in ctx.db.list_providers():
            suffix = "" if provider.get("enabled") else " (disconnected)"
            self.provider_combo.addItem(f"{provider['name']}{suffix}", provider["id"])
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        form.addRow("Provider", self.provider_combo)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(260)
        form.addRow("Model", self.model_combo)

        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText(
            "Extra system instructions. The built-in rules and agent-type prompt are always included."
        )
        self.prompt_edit.setMinimumHeight(110)
        form.addRow("System instructions", self.prompt_edit)

        numbers = QHBoxLayout()
        numbers.setSpacing(12)
        self.temperature_spin = QDoubleSpinBox()
        self.temperature_spin.setRange(0.0, 2.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setDecimals(2)
        self.temperature_spin.setValue(0.4)
        numbers.addWidget(self.temperature_spin)
        numbers.addWidget(muted("Temperature", wrap=False))
        numbers.addSpacing(16)
        self.max_tokens_spin = QSpinBox()
        self.max_tokens_spin.setRange(1, 200_000)
        self.max_tokens_spin.setSingleStep(256)
        self.max_tokens_spin.setValue(4096)
        numbers.addWidget(self.max_tokens_spin)
        numbers.addWidget(muted("Max tokens", wrap=False))
        numbers.addStretch(1)
        form.addRow("Limits", self._wrap(numbers))

        self.enabled_check = QCheckBox("Enabled")
        self.enabled_check.setChecked(True)
        form.addRow("Status", self.enabled_check)

        layout.addLayout(form)

        tools_group = QGroupBox("Available tools")
        tools_layout = QHBoxLayout(tools_group)
        tools_layout.setContentsMargins(12, 14, 12, 12)
        tools_layout.setSpacing(14)
        self.tool_checks: dict[str, QCheckBox] = {}
        for key, label_text in TOOL_OPTIONS.items():
            check = QCheckBox(label_text)
            self.tool_checks[key] = check
            tools_layout.addWidget(check)
        tools_layout.addStretch(1)
        layout.addWidget(tools_group)

        permissions_group = QGroupBox("Permissions")
        permissions_layout = QHBoxLayout(permissions_group)
        permissions_layout.setContentsMargins(12, 14, 12, 12)
        permissions_layout.setSpacing(14)
        self.permission_checks: dict[str, QCheckBox] = {}
        for key, label_text in (
            ("project_read", "Read project files"),
            ("run_tests", "Run tests"),
            ("install_deps", "Install dependencies"),
            ("write_files", "Write files"),
        ):
            check = QCheckBox(label_text)
            self.permission_checks[key] = check
            permissions_layout.addWidget(check)
        permissions_layout.addStretch(1)
        layout.addWidget(permissions_group)
        layout.addWidget(
            muted(
                "Chat, review and test runs are always explicit actions in the interface; "
                "these flags document what an agent is allowed to do.",
                wrap=True,
            )
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._load()

    @staticmethod
    def _wrap(layout) -> QWidget:
        widget = QWidget()
        widget.setLayout(layout)
        return widget

    def _load(self) -> None:
        agent = self.agent
        if not agent:
            self._provider_changed()
            for key in ("chat", "project_read", "file_search"):
                if key in self.tool_checks:
                    self.tool_checks[key].setChecked(True)
            for key, value in DEFAULT_PERMISSIONS.items():
                if key in self.permission_checks:
                    self.permission_checks[key].setChecked(value)
            return
        self.name_edit.setText(str(agent.get("name") or ""))
        self.description_edit.setText(str(agent.get("description") or ""))
        index = self.type_combo.findData(str(agent.get("agent_type") or "general"))
        self.type_combo.setCurrentIndex(max(0, index))
        provider_index = self.provider_combo.findData(str(agent.get("provider_id") or ""))
        self.provider_combo.setCurrentIndex(max(0, provider_index))
        self._provider_changed()
        self.model_combo.setCurrentText(str(agent.get("model") or ""))
        self.prompt_edit.setPlainText(str(agent.get("system_prompt") or ""))
        if agent.get("temperature") is not None:
            self.temperature_spin.setValue(float(agent["temperature"]))
        if agent.get("max_tokens"):
            self.max_tokens_spin.setValue(int(agent["max_tokens"]))
        self.enabled_check.setChecked(bool(agent.get("enabled", True)))
        for key, check in self.tool_checks.items():
            check.setChecked(key in (agent.get("tools") or []))
        for key, check in self.permission_checks.items():
            check.setChecked(bool((agent.get("permissions") or {}).get(key, False)))

    def _provider_changed(self, _index: int = -1) -> None:
        provider_id = self.provider_combo.currentData()
        current_text = self.model_combo.currentText().strip()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        models: list[str] = []
        if provider_id:
            for item in cached_models(self.ctx, str(provider_id)):
                model_id = str(item.get("id") or "")
                if model_id and model_id not in models:
                    models.append(model_id)
            provider = self.ctx.db.get_provider(str(provider_id))
            default = str(((provider or {}).get("config") or {}).get("default_model") or "")
            if default and default not in models:
                models.insert(0, default)
        self.model_combo.addItems(models)
        if current_text:
            self.model_combo.setCurrentText(current_text)
        elif models:
            self.model_combo.setCurrentText(models[0])
        self.model_combo.blockSignals(False)

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Name required", "Give the agent a name.")
            return
        model = self.model_combo.currentText().strip()
        provider_id = str(self.provider_combo.currentData() or "")
        if provider_id and not model:
            QMessageBox.warning(
                self,
                "Model required",
                "Choose or type a model for this agent, or discover models in Provider Settings.",
            )
            return
        payload = {
            "name": name,
            "description": self.description_edit.text().strip(),
            "provider_id": provider_id or None,
            "model": model,
            "system_prompt": self.prompt_edit.toPlainText().strip(),
            "agent_type": str(self.type_combo.currentData() or "general"),
            "tools": [key for key, check in self.tool_checks.items() if check.isChecked()],
            "permissions": {
                key: check.isChecked() for key, check in self.permission_checks.items()
            },
            "temperature": float(self.temperature_spin.value()),
            "max_tokens": int(self.max_tokens_spin.value()),
            "enabled": self.enabled_check.isChecked(),
        }
        try:
            if self.agent:
                saved = self.ctx.db.update_agent(str(self.agent["id"]), payload)
            else:
                saved = self.ctx.db.create_agent(payload)
        except Exception as exc:  # pragma: no cover - defensive
            QMessageBox.critical(self, "Could not save the agent", str(exc))
            return
        if not saved:
            QMessageBox.critical(self, "Could not save the agent", "The database rejected the change.")
            return
        self.accept()
