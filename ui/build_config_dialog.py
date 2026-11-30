"""Build session settings: planner, agent, project, reports and phases."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.build import (
    MAX_PHASE_COUNT,
    REPORT_FREQUENCIES,
    REPORT_LABELS,
    BuildConfigError,
    available_agents,
    normalize_build_config,
)

from . import theme
from .context import AppContext
from .icons import icon
from .models import discover_models, provider_model_choices, provider_status
from .widgets import icon_button, muted, section
from .workers import AsyncTask


class BuildConfigDialog(QDialog):
    """Configuration for one build conversation.

    Only real providers, projects and locally detected agents are offered. The
    dialog validates and returns a plain dict; it never claims execution.
    """

    create_project_requested = Signal()
    agent_settings_requested = Signal()

    def __init__(
        self,
        ctx: AppContext,
        config: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._values = dict(config or {})
        self._updating_style = False
        if not self._values.get("planner_provider_id") or not self._values.get("planner_model"):
            active, model = ctx.active_model()
            if active:
                self._values.setdefault("planner_provider_id", str(active["id"]))
                self._values.setdefault("planner_model", model)
        self._model_task: AsyncTask | None = None
        self.setWindowTitle("Build configuration")
        self.setMinimumWidth(520)
        self.setObjectName("BuildConfigDialog")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(12)

        intro = muted(
            "Saved with this build only. The planner prepares the phases and "
            "instructions; the coding agent executes them one verified phase at a time."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        # -- planner API ---------------------------------------------------
        planner = QWidget()
        planner_layout = QHBoxLayout(planner)
        planner_layout.setContentsMargins(0, 0, 0, 0)
        planner_layout.setSpacing(6)
        self.provider_combo = QComboBox()
        self.provider_combo.setObjectName("BuildSelect")
        self.provider_combo.setMinimumWidth(180)
        self.provider_combo.currentIndexChanged.connect(self._provider_index_changed)
        planner_layout.addWidget(self.provider_combo, 1)

        self.model_combo = QComboBox()
        self.model_combo.setObjectName("BuildSelect")
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(180)
        self.model_combo.lineEdit().setPlaceholderText("Model identifier")
        planner_layout.addWidget(self.model_combo, 1)

        self.refresh_button = icon_button("refresh", "Discover models from this provider", size=16)
        self.refresh_button.clicked.connect(self._discover_models)
        planner_layout.addWidget(self.refresh_button)
        form.addRow("Planner API", planner)

        # -- coding agent --------------------------------------------------
        agent_row = QWidget()
        agent_layout = QHBoxLayout(agent_row)
        agent_layout.setContentsMargins(0, 0, 0, 0)
        agent_layout.setSpacing(6)
        self.agent_combo = QComboBox()
        self.agent_combo.setObjectName("BuildSelect")
        self.agent_combo.setMinimumWidth(280)
        agent_layout.addWidget(self.agent_combo, 1)
        self.agent_settings_button = icon_button(
            "settings", "Configure coding agents in MCP settings", size=16
        )
        self.agent_settings_button.clicked.connect(self.agent_settings_requested)
        agent_layout.addWidget(self.agent_settings_button)
        form.addRow("Coding agent", agent_row)

        # -- project -------------------------------------------------------
        project_row = QWidget()
        project_layout = QHBoxLayout(project_row)
        project_layout.setContentsMargins(0, 0, 0, 0)
        project_layout.setSpacing(6)
        self.project_combo = QComboBox()
        self.project_combo.setObjectName("BuildSelect")
        self.project_combo.setMinimumWidth(280)
        project_layout.addWidget(self.project_combo, 1)
        self.new_project_button = icon_button("folder-plus", "Create a new project folder", size=16)
        self.new_project_button.clicked.connect(self.create_project_requested)
        project_layout.addWidget(self.new_project_button)
        form.addRow("Project", project_row)
        content_layout.addLayout(form)

        # -- reports -------------------------------------------------------
        content_layout.addWidget(section("REPORTS"))
        self.reports_check = QCheckBox("Generate reports for this build")
        self.reports_check.setToolTip(
            "Reports are written during the build, after each phase or once at the end."
        )
        content_layout.addWidget(self.reports_check)

        self.report_widget = QWidget()
        report_layout = QHBoxLayout(self.report_widget)
        report_layout.setContentsMargins(24, 0, 0, 0)
        report_layout.setSpacing(14)
        self._report_group = QButtonGroup(self.report_widget)
        self._report_buttons: dict[str, QRadioButton] = {}
        for key in REPORT_FREQUENCIES:
            button = QRadioButton(REPORT_LABELS[key])
            button.setProperty("frequency", key)
            self._report_group.addButton(button)
            self._report_buttons[key] = button
            report_layout.addWidget(button)
        report_layout.addStretch(1)
        self.report_widget.setEnabled(False)
        content_layout.addWidget(self.report_widget)

        # -- phases --------------------------------------------------------
        content_layout.addWidget(section("PHASES"))
        self.phases_check = QCheckBox("Customize the number of phases")
        content_layout.addWidget(self.phases_check)
        phase_row = QHBoxLayout()
        phase_row.setContentsMargins(24, 0, 0, 0)
        phase_row.setSpacing(8)
        self.phase_spin = QSpinBox()
        self.phase_spin.setRange(1, MAX_PHASE_COUNT)
        self.phase_spin.setValue(6)
        self.phase_spin.setEnabled(False)
        self.phase_hint = muted("AI decides the phase count from task complexity.", wrap=True)
        phase_row.addWidget(self.phase_spin)
        phase_row.addWidget(self.phase_hint, 1)
        content_layout.addLayout(phase_row)

        self.reports_check.toggled.connect(self._reports_toggled)
        self.phases_check.toggled.connect(self._phases_toggled)

        notice = muted(
            "Phase breakdown, file changes and agent activity stream into the build "
            "workspace while it runs. No work is started by saving this form; the build "
            "only writes inside the selected project after you confirm Start build."
        )
        notice.setWordWrap(True)
        content_layout.addWidget(notice)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._load_providers()
        self._load_agents()
        self.refresh_projects()
        self._apply_values(self._values)

    # -- loading ----------------------------------------------------------

    def _load_providers(self) -> None:
        providers = self.ctx.enabled_providers()
        # Move Ollama to the front if available
        ollama_provider = None
        other_providers = []
        for provider in providers:
            if str(provider.get("kind") or "") == "ollama":
                ollama_provider = provider
            else:
                other_providers.append(provider)
        providers = ([ollama_provider] if ollama_provider else []) + other_providers

        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for provider in providers:
            self.provider_combo.addItem(str(provider["name"]), str(provider["id"]))
        selected = str(self._values.get("planner_provider_id") or "")
        if not selected:
            active, _model = self.ctx.active_model()
            selected = str(active["id"]) if active else ""
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for provider in providers:
            self.provider_combo.addItem(str(provider["name"]), str(provider["id"]))
        index = self.provider_combo.findData(selected)
        if index >= 0:
            self.provider_combo.setCurrentIndex(index)
        self.provider_combo.blockSignals(False)
        if not providers:
            self.provider_combo.addItem("No connected providers", "")
        self._update_provider_hint()

    def _model_choices(self, provider_id: str, additional: str = "") -> list[str]:
        return provider_model_choices(self.ctx, provider_id, additional)

    def _set_models(self, provider_id: str, selected: str = "") -> None:
        models = self._model_choices(provider_id, selected)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        self.model_combo.lineEdit().setText(selected or (models[0] if models else ""))
        self.model_combo.blockSignals(False)
        self.refresh_button.setEnabled(bool(provider_id))

    def _load_agents(self) -> None:
        selected = str(self._values.get("coding_agent") or "")
        self.agent_combo.clear()
        for agent in available_agents():
            suffix = {"detected": "detected", "configured": "configured"}.get(
                str(agent["status"]), "available"
            )
            self.agent_combo.addItem(f"{agent['name']} · {suffix}", str(agent["id"]))
        index = self.agent_combo.findData(selected)
        if index >= 0:
            self.agent_combo.setCurrentIndex(index)
        if not self.agent_combo.count():
            self.agent_combo.addItem("No supported agents found", "")

    def refresh_projects(self, select: str | None = None) -> None:
        """Reload projects after a new folder has been attached."""

        current = str(select if select is not None else self._values.get("project_id") or "")
        projects = self.ctx.db.list_projects()
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        self.project_combo.addItem("No project", "")
        for project in projects:
            self.project_combo.addItem(
                str(project["name"]), str(project["id"])
            )
        index = self.project_combo.findData(current)
        self.project_combo.setCurrentIndex(index if index >= 0 else 0)
        self.project_combo.blockSignals(False)
        self.project_combo.setToolTip(
            "\n".join(str(project.get("root_path") or "") for project in projects)
        )

    def _apply_values(self, config: dict[str, Any]) -> None:
        provider_id = str(config.get("planner_provider_id") or "")
        model = str(config.get("planner_model") or "")
        self._set_models(provider_id, model)
        self.reports_check.setChecked(bool(config.get("generate_reports")))
        frequency = str(config.get("report_frequency") or "final")
        button = self._report_buttons.get(frequency)
        if button is not None:
            button.setChecked(True)
        custom = bool(config.get("customize_phases"))
        self.phases_check.setChecked(custom)
        count = int(config.get("phase_count") or 6)
        self.phase_spin.setValue(max(1, min(MAX_PHASE_COUNT, count)))
        self._reports_toggled(self.reports_check.isChecked())
        self._phases_toggled(custom)

    def _reports_toggled(self, checked: bool) -> None:
        self.report_widget.setEnabled(checked)
        if checked and not any(button.isChecked() for button in self._report_buttons.values()):
            self._report_buttons["final"].setChecked(True)

    def _phases_toggled(self, checked: bool) -> None:
        self.phase_spin.setEnabled(checked)
        self.phase_hint.setVisible(not checked)

    def _provider_index_changed(self, _index: int) -> None:
        self._update_provider_hint()
        self._set_models(self.provider_combo.currentData() or "")

    def _update_provider_hint(self) -> None:
        """Show the live connection state for the selected planner API."""

        provider_id = str(self.provider_combo.currentData() or "")
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        status = provider_status(self.ctx, provider)
        if provider is None:
            self.provider_combo.setToolTip("Connect an AI provider in Settings → AI Providers")
            self.refresh_button.setToolTip("No provider selected")
            return
        detail = {
            "connected": "key saved, models can be discovered",
            "key required": "add an API key before discovering models",
            "disconnected": "provider is disabled",
        }.get(status, status)
        self.provider_combo.setToolTip(f"{provider['name']} · {detail}")
        self.refresh_button.setToolTip(f"Discover models · {detail}")

    def _discover_models(self) -> None:
        provider_id = str(self.provider_combo.currentData() or "")
        if not provider_id:
            QMessageBox.warning(self, "No provider", "Connect an AI provider first.")
            return
        self.refresh_button.setEnabled(False)
        task = AsyncTask(lambda: discover_models(self.ctx, provider_id), self)
        task.finished_ok.connect(
            lambda models: self._models_discovered(models, provider_id)
        )
        task.failed.connect(self._models_failed)
        task.finished.connect(task.deleteLater)
        self._model_task = task
        task.start()

    def _models_discovered(self, models: list[dict[str, Any]], provider_id: str) -> None:
        if str(self.provider_combo.currentData() or "") != provider_id:
            return
        ids = [str(item.get("id")) for item in models if item.get("id")]
        current = self.model_combo.currentText().strip()
        self._set_models(provider_id, current)
        for value in ids:
            if self.model_combo.findText(value) < 0:
                self.model_combo.addItem(value)
        self.refresh_button.setEnabled(True)

    def _models_failed(self, message: str) -> None:
        self.refresh_button.setEnabled(True)
        QMessageBox.warning(self, "Model discovery failed", message)

    # -- result -----------------------------------------------------------

    def config(self) -> dict[str, Any]:
        if not str(self.project_combo.currentData() or ""):
            raise BuildConfigError("Choose a project, or create a new one for this build.")
        return normalize_build_config(
            {
                "planner_provider_id": self.provider_combo.currentData() or "",
                "planner_model": self.model_combo.currentText().strip(),
                "coding_agent": self.agent_combo.currentData() or "",
                "project_id": self.project_combo.currentData() or "",
                "generate_reports": self.reports_check.isChecked(),
                "report_frequency": next(
                    (
                        key
                        for key, button in self._report_buttons.items()
                        if button.isChecked()
                    ),
                    "",
                ),
                "customize_phases": self.phases_check.isChecked(),
                "phase_count": self.phase_spin.value(),
            }
        )

    def accept(self) -> None:
        try:
            self._values = self.config()
        except BuildConfigError as exc:
            QMessageBox.warning(self, "Build configuration", str(exc))
            return
        super().accept()

    def values(self) -> dict[str, Any]:
        return dict(self._values)

    def changeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().changeEvent(event)
        if event.type() == event.Type.PaletteChange and not self._updating_style:
            self._updating_style = True
            try:
                self.setStyleSheet(theme.stylesheet())
            finally:
                self._updating_style = False
