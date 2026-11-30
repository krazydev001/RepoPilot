"""Build workspace: configuration, plan, execution controls and live results."""

from __future__ import annotations

import os
import time
from typing import Any

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from repopilot.build import (
    BUILD_MODE,
    REPORT_LABELS,
    available_agents,
)
from repopilot.build_engine import BuildEngine, BuildEngineError
from repopilot.build_plan import (
    BLOCKED,
    COMPLETED,
    FAILED,
    RUNNING,
    STATUS_LABELS,
    phase_by_id,
    progress,
)
from repopilot.defaults import DEFAULT_MODE

from . import theme
from .build_worker import BuildWorker
from .build_status import (
    activity_state,
    elapsed_label,
    is_stale,
    stale_message,
)
from .context import AppContext
from .icons import icon
from .widgets import confirm, muted, primary_button, section, toast_message
from .workers import AsyncTask
from .workspace_switch import WorkspaceSwitch


def status_line(status: str, stale: bool = False) -> str:
    if stale:
        return "No active worker is driving this build. Resume from the checkpoint or stop it."
    return STATUS_LABELS.get(str(status or ""), str(status or "No plan yet"))


def _phase_color(state: str) -> str:
    """Resolve phase colours at paint time so accent/theme changes apply."""

    if state == RUNNING:
        return theme.accent()
    if state == COMPLETED:
        return theme.SEVERITY_COLORS["low"]
    if state == FAILED:
        return theme.SEVERITY_COLORS["critical"]
    if state == BLOCKED:
        return theme.SEVERITY_COLORS["high"]
    # Pending, skipped and unknown phases share the quiet muted tone.
    return theme.MUTED


def _clamp(text: str, limit: int = 60) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _mono_font(size: int = 9) -> QFont:
    font = QFont()
    font.setFamilies(["JetBrains Mono", "Cascadia Code", "Consolas"])
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(size)
    return font


def _clear_layout(layout) -> None:  # noqa: ANN001 - Qt layout
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


class BuildPage(QWidget):
    """A build session's configuration, plan, execution and verification."""

    conversations_changed = Signal()
    open_page_requested = Signal(str)
    settings_requested = Signal(str)
    workspace_mode_changed = Signal(str)
    configure_requested = Signal()
    create_project_requested = Signal()
    new_build_requested = Signal()
    activity_changed = Signal(str, str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BuildPage")
        self.ctx = ctx
        self.conversation_id: str | None = None
        self.project_id = ""
        self._config: dict[str, Any] = {}
        self._activity_state = ""
        self._attachments: list[dict[str, Any]] = []
        self._session: dict[str, Any] | None = None
        self._worker: BuildWorker | None = None
        self._preflight_task: AsyncTask | None = None
        self._last_preflight: dict[str, Any] | None = None
        self._current_prompt = ""
        self._pending_pause = False
        self._last_event = 0.0
        self._watchdog = QTimer(self)
        self._watchdog.setInterval(5000)
        self._watchdog.timeout.connect(self._check_watchdog)
        self._session_stale = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget()
        header.setObjectName("BuildHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 14, 20, 12)
        header_layout.setSpacing(8)

        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        self.title_label = QPushButton("New build")
        self.title_label.setFlat(True)
        self.title_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title_label.clicked.connect(self._open_conversation_menu)
        title_column.addWidget(self.title_label)
        self.meta_label = muted("Build workspace · configuration required", wrap=False)
        title_column.addWidget(self.meta_label)
        header_layout.addLayout(title_column, 1)

        self.workspace_switch = WorkspaceSwitch()
        self.workspace_switch.set_mode(BUILD_MODE)
        self.workspace_switch.mode_changed.connect(self._workspace_selected)
        header_layout.addWidget(self.workspace_switch)

        self.configure_button = QPushButton("Configure")
        self.configure_button.setProperty("variant", "ghost")
        self.configure_button.setIcon(icon("settings", theme.MUTED, 15))
        self.configure_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.configure_button.setToolTip("Edit this build's planner, agent, project and reports")
        self.configure_button.clicked.connect(self.configure_requested)
        header_layout.addWidget(self.configure_button)
        layout.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("BuildScroll")
        body = QWidget()
        body.setObjectName("BuildBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 18, 24, 12)
        body_layout.setSpacing(14)
        body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.error_banner = QFrame()
        self.error_banner.setObjectName("BuildInfoCard")
        error_layout = QVBoxLayout(self.error_banner)
        error_layout.setContentsMargins(14, 10, 14, 10)
        error_layout.setSpacing(2)
        error_title = QLabel("Build needs attention")
        error_title.setObjectName("BuildEmptyTitle")
        error_layout.addWidget(error_title)
        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {theme.DANGER}; font-size: 9pt;")
        error_layout.addWidget(self.error_label)
        self.error_banner.setVisible(False)
        body_layout.addWidget(self.error_banner)

        # -- configuration summary ----------------------------------------
        body_layout.addWidget(section("SESSION CONFIGURATION"))
        self.summary_card = QFrame()
        self.summary_card.setObjectName("BuildInfoCard")
        summary_layout = QGridLayout(self.summary_card)
        summary_layout.setContentsMargins(18, 14, 18, 14)
        summary_layout.setHorizontalSpacing(24)
        summary_layout.setVerticalSpacing(10)
        self._summary_fields: dict[str, QLabel] = {}
        for row, (key, title) in enumerate(
            (
                ("planner", "Planner API"),
                ("agent", "Coding agent"),
                ("project", "Project"),
                ("reports", "Reports"),
                ("phases", "Phases"),
            )
        ):
            heading = muted(title, wrap=False)
            value = QLabel("Not configured")
            value.setObjectName("BuildInfoValue")
            value.setWordWrap(True)
            self._summary_fields[key] = value
            summary_layout.addWidget(heading, row, 0)
            summary_layout.addWidget(value, row, 1)
        body_layout.addWidget(self.summary_card)

        self.task_card = QFrame()
        self.task_card.setObjectName("BuildInfoCard")
        task_card_layout = QVBoxLayout(self.task_card)
        task_card_layout.setContentsMargins(18, 12, 18, 12)
        task_card_layout.setSpacing(4)
        self.task_card_label = muted("ORIGINAL TASK", wrap=False)
        self.task_text = muted("No task saved for this build yet.", wrap=True)
        task_card_layout.addWidget(self.task_card_label)
        task_card_layout.addWidget(self.task_text)
        self.task_card.setVisible(False)
        body_layout.addWidget(self.task_card)

        # -- progress and controls ----------------------------------------
        body_layout.addWidget(section("BUILD PROGRESS"))
        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.status_pill = QLabel(STATUS_LABELS["idle"])
        self.status_pill.setObjectName("BuildInfoValue")
        status_row.addWidget(self.status_pill, 0)
        self.progress_label = muted("No plan yet — start the build to analyse the task.", wrap=False)
        status_row.addWidget(self.progress_label, 1)
        body_layout.addLayout(status_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setVisible(False)
        body_layout.addWidget(self.progress_bar)

        self.current_card = QFrame()
        self.current_card.setObjectName("BuildInfoCard")
        current_layout = QVBoxLayout(self.current_card)
        current_layout.setContentsMargins(18, 12, 18, 12)
        current_layout.setSpacing(3)
        self.current_title = QLabel("No phase running")
        self.current_title.setObjectName("BuildEmptyTitle")
        self.current_objective = muted("Phase objectives and attempts appear here.", wrap=True)
        self.current_meta = muted("", wrap=False)
        current_layout.addWidget(self.current_title)
        current_layout.addWidget(self.current_objective)
        current_layout.addWidget(self.current_meta)
        body_layout.addWidget(self.current_card)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        self.start_button = primary_button("Start build", "arrow-up")
        self.start_button.setToolTip("Analyse the task, plan phases and execute them")
        self.start_button.clicked.connect(self.start_build)
        controls.addWidget(self.start_button)

        self.pause_button = QPushButton("Pause")
        self.pause_button.setProperty("variant", "ghost")
        self.pause_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_button.setToolTip("Pause after the current safe step")
        self.pause_button.clicked.connect(self.pause_build)
        controls.addWidget(self.pause_button)

        self.resume_button = QPushButton("Resume")
        self.resume_button.setProperty("variant", "ghost")
        self.resume_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.resume_button.setToolTip("Continue from the last verified checkpoint")
        self.resume_button.clicked.connect(self.resume_build)
        controls.addWidget(self.resume_button)

        self.stop_button = QPushButton("Stop")
        self.stop_button.setProperty("variant", "ghost")
        self.stop_button.setIcon(icon("stop", theme.MUTED, 12))
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.setToolTip("Stop the build without losing completed phases")
        self.stop_button.clicked.connect(self.stop_build)
        controls.addWidget(self.stop_button)

        self.retry_button = QPushButton("Retry phase")
        self.retry_button.setProperty("variant", "ghost")
        self.retry_button.setIcon(icon("refresh", theme.MUTED, 14))
        self.retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_button.setToolTip("Re-run the failed or blocked phase")
        self.retry_button.clicked.connect(self.retry_phase)
        controls.addWidget(self.retry_button)

        self.details_button = QPushButton("View phase details")
        self.details_button.setProperty("variant", "ghost")
        self.details_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_button.clicked.connect(self.show_current_phase_details)
        controls.addWidget(self.details_button)

        self.reports_button = QPushButton("Reports")
        self.reports_button.setProperty("variant", "ghost")
        self.reports_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reports_button.clicked.connect(self.show_reports)
        controls.addWidget(self.reports_button)
        controls.addStretch(1)
        body_layout.addLayout(controls)

        # -- phases --------------------------------------------------------
        body_layout.addWidget(section("PHASE BREAKDOWN"))
        self.phase_status = muted("", wrap=True)
        self.phase_status.setVisible(False)
        body_layout.addWidget(self.phase_status)
        self.phase_state = self._empty_state(
            "No phases yet",
            "The planner's phase breakdown appears here once the build analyses the task.",
        )
        body_layout.addWidget(self.phase_state)
        self.phase_list = QWidget()
        self._phase_layout = QVBoxLayout(self.phase_list)
        self._phase_layout.setContentsMargins(0, 0, 0, 0)
        self._phase_layout.setSpacing(6)
        self.phase_list.setVisible(False)
        body_layout.addWidget(self.phase_list)

        # -- agent activity ------------------------------------------------
        body_layout.addWidget(section("AGENT ACTIVITY"))
        self.activity_card = QFrame()
        self.activity_card.setObjectName("BuildInfoCard")
        activity_layout = QGridLayout(self.activity_card)
        activity_layout.setContentsMargins(18, 12, 18, 12)
        activity_layout.setHorizontalSpacing(20)
        activity_layout.setVerticalSpacing(6)
        self.activity_title = QLabel("No activity")
        self.activity_title.setObjectName("BuildEmptyTitle")
        activity_layout.addWidget(self.activity_title, 0, 0, 1, 2)
        self.activity_message = muted("", wrap=True)
        activity_layout.addWidget(self.activity_message, 1, 0, 1, 2)
        self._activity_fields: dict[str, QLabel] = {}
        for column, (key, title) in enumerate(
            (
                ("phase", "Phase"),
                ("tool", "Tool"),
                ("file", "Current file"),
                ("counts", "Tasks"),
                ("duration", "Duration"),
                ("retry", "Retry / recovery"),
            )
        ):
            row = 2 + column // 3
            cell = QVBoxLayout()
            cell.setSpacing(1)
            cell.addWidget(muted(title, wrap=False))
            value = QLabel("—")
            value.setObjectName("BuildInfoValue")
            value.setWordWrap(True)
            self._activity_fields[key] = value
            cell.addWidget(value)
            activity_layout.addLayout(cell, row, column % 3)
        self.activity_card.setVisible(False)
        body_layout.addWidget(self.activity_card)
        self.activity_summary = muted("", wrap=True)
        self.activity_summary.setVisible(False)
        body_layout.addWidget(self.activity_summary)
        self.activity_state = self._empty_state(
            "No agent activity yet",
            "Planner decisions, agent execution, file changes and tests are streamed here.",
        )
        body_layout.addWidget(self.activity_state)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("Output")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(190)
        self.log_view.setMinimumHeight(110)
        self.log_view.setFont(_mono_font(9))
        self.log_view.setVisible(False)
        body_layout.addWidget(self.log_view)

        self.files_summary = muted("", wrap=True)
        self.files_summary.setVisible(False)
        body_layout.addWidget(self.files_summary)
        self.verification_summary = muted("", wrap=True)
        self.verification_summary.setVisible(False)
        body_layout.addWidget(self.verification_summary)

        self.guide_label = muted(
            "Start the build to let the planner analyse the task and the selected agent "
            "execute one verified phase at a time.",
            wrap=True,
        )
        body_layout.addWidget(self.guide_label)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

        # -- task composer -------------------------------------------------
        task_holder = QFrame()
        task_holder.setObjectName("BuildTaskHolder")
        task_layout = QVBoxLayout(task_holder)
        task_layout.setContentsMargins(24, 8, 24, 24)
        task_layout.setSpacing(8)

        task_row = QHBoxLayout()
        task_row.setSpacing(8)
        self.task_edit = QPlainTextEdit()
        self.task_edit.setObjectName("BuildTaskInput")
        self.task_edit.setPlaceholderText(
            "Describe the task to build. Press Send to save it, then Start build."
        )
        self.task_edit.setMinimumHeight(64)
        self.task_edit.setMaximumHeight(140)
        self.task_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        task_row.addWidget(self.task_edit, 1)
        self.save_task_button = primary_button("Send to build", "arrow-up")
        self.save_task_button.setToolTip("Save the original task for this build")
        self.save_task_button.clicked.connect(self.save_task)
        task_row.addWidget(self.save_task_button)
        task_layout.addLayout(task_row)

        composer_controls = QHBoxLayout()
        composer_controls.setSpacing(6)
        self.attach_task_button = QPushButton("Attach files")
        self.attach_task_button.setObjectName("BuildComposerButton")
        self.attach_task_button.setIcon(icon("paperclip", theme.MUTED, 15))
        self.attach_task_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.attach_task_button.setToolTip("Attach reference files to the build task")
        self.attach_task_button.clicked.connect(self.attach_task_files)
        composer_controls.addWidget(self.attach_task_button)

        self.project_button = QPushButton("Project")
        self.project_button.setObjectName("BuildComposerButton")
        self.project_button.setIcon(icon("folder", theme.MUTED, 15))
        self.project_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.project_button.setToolTip("Choose the project for this build")
        self.project_button.clicked.connect(self._open_project_menu)
        composer_controls.addWidget(self.project_button)

        self.phases_button = QPushButton("Phases")
        self.phases_button.setObjectName("BuildComposerButton")
        self.phases_button.setIcon(icon("layers", theme.MUTED, 15))
        self.phases_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.phases_button.setToolTip("Open build configuration and phase settings")
        self.phases_button.clicked.connect(self.configure_requested)
        composer_controls.addWidget(self.phases_button)
        composer_controls.addStretch(1)
        task_layout.addLayout(composer_controls)
        layout.addWidget(task_holder)

        self._set_header()
        self._render_session()

    @staticmethod
    def _empty_state(title: str, detail: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("BuildEmptyState")
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(18, 14, 18, 14)
        inner.setSpacing(4)
        heading = QLabel(title)
        heading.setObjectName("BuildEmptyTitle")
        inner.addWidget(heading)
        inner.addWidget(muted(detail))
        return frame

    # -- header / mode ----------------------------------------------------

    def _set_header(self) -> None:
        conversation = (
            self.ctx.db.get_conversation(self.conversation_id) if self.conversation_id else None
        )
        self.title_label.setText(_clamp(str((conversation or {}).get("title") or "New build")))
        status = str((self._session or {}).get("status") or "")
        if status:
            label = STATUS_LABELS.get(status, status)
            self.meta_label.setText(f"Build workspace · {label.lower()}")
        else:
            configured = bool(self._config.get("coding_agent"))
            self.meta_label.setText(
                "Build workspace · configuration saved"
                if configured
                else "Build workspace · configuration required"
            )

    def _open_conversation_menu(self) -> None:
        if not self.conversation_id:
            return
        menu = QMenu(self)
        rename = menu.addAction("Rename build")
        delete = menu.addAction("Delete build")
        chosen = menu.exec(self.title_label.mapToGlobal(self.title_label.rect().bottomLeft()))
        if chosen is rename:
            from PySide6.QtWidgets import QInputDialog

            conversation = self.ctx.db.get_conversation(self.conversation_id)
            current = str((conversation or {}).get("title") or "New build")
            title, accepted = QInputDialog.getText(self, "Rename build", "Title", text=current)
            if accepted and title.strip():
                self.ctx.db.update_conversation(self.conversation_id, {"title": title.strip()})
                self._set_header()
                self.conversations_changed.emit()
        elif chosen is delete:
            if self._worker:
                toast_message(self, "Stop the running build before deleting it.")
                return
            if confirm(
                self,
                "Delete build",
                "Delete this build session, its plan and execution history?",
                "Delete",
                danger=True,
            ):
                self.ctx.db.delete_conversation(self.conversation_id)
                self.new_build()
                self.conversations_changed.emit()

    def set_workspace_mode(self, mode: str, announce: bool = False) -> None:
        self.workspace_switch.set_mode(mode, announce=announce)

    def _workspace_selected(self, mode: str) -> None:
        self.workspace_mode_changed.emit(mode)

    def _emit_activity(self, state: str, detail: str) -> None:
        if state == self._activity_state and detail == getattr(self, "_activity_detail", ""):
            return
        self._activity_state = state
        self._activity_detail = detail
        self.activity_changed.emit(state, detail)

    def refresh_theme(self) -> None:
        self.workspace_switch.refresh_theme()
        self.configure_button.setIcon(icon("settings", theme.MUTED, 15))
        self.save_task_button.setIcon(icon("arrow-up", "#FFFFFF", 16))
        self.attach_task_button.setIcon(icon("paperclip", theme.MUTED, 15))
        self.project_button.setIcon(icon("folder", theme.MUTED, 15))
        self.phases_button.setIcon(icon("layers", theme.MUTED, 15))
        self.stop_button.setIcon(icon("stop", theme.MUTED, 12))
        self.retry_button.setIcon(icon("refresh", theme.MUTED, 14))
        self.log_view.setFont(_mono_font(9))
        self._render_session()

    # -- configuration ----------------------------------------------------

    def default_config(self) -> dict[str, Any]:
        provider, model = self.ctx.active_model()
        return self.ctx.build.get_or_default(
            self.conversation_id or "",
            str(provider["id"]) if provider else "",
            model,
            self.project_id,
        )

    def apply_config(self, config: dict[str, Any]) -> None:
        """Persist settings and create the build conversation when needed."""

        if not self.conversation_id:
            conversation = self.ctx.db.create_conversation(
                "New build",
                provider_id=config["planner_provider_id"],
                project_id=config.get("project_id") or None,
                mode=self.ctx.task_mode()
                if self.ctx.task_mode() in {"research", "manual", "autonomous"}
                else DEFAULT_MODE,
                workspace_mode=BUILD_MODE,
            )
            self.conversation_id = str(conversation["id"])
            self.ctx.db.update_conversation(
                self.conversation_id, {"model_override": config["planner_model"]}
            )
            self.conversations_changed.emit()
        else:
            self.ctx.db.update_conversation(
                self.conversation_id,
                {
                    "provider_id": config["planner_provider_id"],
                    "model_override": config["planner_model"],
                    "project_id": config.get("project_id") or None,
                },
            )
        self._config = self.ctx.build.save(self.conversation_id, config)
        self.project_id = str(config.get("project_id") or "")
        self._set_header()
        self._refresh_summary()
        self._load_session()
        self._render_session()
        self._emit_activity("ready", "Build configuration saved")

    def _refresh_summary(self) -> None:
        config = self._config or {}
        provider = self.ctx.db.get_provider(str(config.get("planner_provider_id") or ""))
        model = str(config.get("planner_model") or "")
        planner = "Not configured"
        if provider:
            planner = f"{provider['name']} · {model}" if model else str(provider["name"])

        agent_name = "Not configured"
        agent_id = str(config.get("coding_agent") or "")
        for agent in available_agents():
            if agent["id"] == agent_id:
                agent_name = f"{agent['name']} ({agent['status']})"
                break

        project = self.ctx.db.get_project(str(config.get("project_id") or ""))
        project_text = (
            f"{project['name']} — {project.get('root_path')}" if project else "No project selected"
        )
        reports = "Off"
        if config.get("generate_reports"):
            reports = REPORT_LABELS.get(str(config.get("report_frequency")), "Reports enabled")
        phases = "AI decides from task complexity"
        if config.get("customize_phases"):
            phases = f"{int(config.get('phase_count') or 0)} phases (custom)"

        for key, value in (
            ("planner", planner),
            ("agent", agent_name),
            ("project", project_text),
            ("reports", reports),
            ("phases", phases),
        ):
            self._summary_fields[key].setText(value)

        self.project_button.setText(_clamp(project["name"] if project else "Project", 28))
        self.project_button.setToolTip(f"Build project: {project_text}\nClick to change the project")

        task_text = self.ctx.build.task(self.conversation_id) if self.conversation_id else ""
        self.task_card.setVisible(bool(task_text))
        self.task_text.setText(_clamp(task_text, 360))

        custom = bool(config.get("customize_phases"))
        self.phase_status.setVisible(custom and not (self._session or {}).get("plan"))
        if custom:
            self.phase_status.setText(
                f"{int(config.get('phase_count') or 0)} phases configured · planning pending"
            )

    # -- session loading and rendering ------------------------------------

    def _load_session(self) -> None:
        row = self.ctx.db.get_build_session(self.conversation_id) if self.conversation_id else None
        self._session = row["state"] if row else None

    def _status_color(self, status: str) -> str:
        if status in {"completed", "completed_with_issues"}:
            return theme.SEVERITY_COLORS["low"]
        if status in {"failed", "blocked"}:
            return theme.SEVERITY_COLORS["critical"]
        if status in {"waiting", "retrying", "recovering", "paused", "stopped", "partially_completed"}:
            return theme.SEVERITY_COLORS["medium"]
        if status in {
            "queued",
            "initializing",
            "analyzing",
            "planning",
            "running",
            "executing",
            "verifying",
            "completing",
        }:
            return theme.ACCENT
        return theme.MUTED

    def _render_session(self) -> None:
        session = self._session or {}
        plan = session.get("plan") or {}
        phases = list(plan.get("phases") or [])
        status = str(session.get("status") or ("idle" if not session else ""))
        running = self._worker is not None
        self._session_stale = bool(session) and not running and is_stale(session)

        label = STATUS_LABELS.get(status, "Configured") if session else STATUS_LABELS["idle"]
        if self._session_stale:
            label = "Interrupted"
            self._show_error(stale_message(session))
        elif str(session.get("error") or "") and status in {"failed", "blocked"}:
            self._show_error(str(session.get("error")))
        elif status in {
            "completed",
            "completed_with_issues",
            "partially_completed",
            "paused",
            "stopped",
            "queued",
            "initializing",
            "analyzing",
            "planning",
            "running",
            "executing",
            "verifying",
            "completing",
            "waiting",
            "retrying",
            "recovering",
        }:
            self.error_banner.setVisible(False)
        self.status_pill.setText(label)
        self.status_pill.setStyleSheet(
            f"color: {self._status_color(status)}; font-weight: 600;"
        )
        self.meta_label.setText(f"Build workspace · {str(label).lower()}")
        self.meta_label.setToolTip(status_line(status, self._session_stale))

        if phases:
            counts = progress(phases)
            self.progress_bar.setVisible(True)
            self.progress_bar.setRange(0, max(1, counts["total"]))
            self.progress_bar.setValue(counts["finished"])
            failed = counts["counts"].get(FAILED, 0) + counts["counts"].get(BLOCKED, 0)
            suffix = f" · {failed} failed/blocked" if failed else ""
            self.progress_label.setText(
                f"{counts['finished']} of {counts['total']} phases verified{suffix} ({counts['percent']}%)"
            )
        elif session:
            self.progress_bar.setVisible(False)
            self.progress_label.setText(
                "Planning has not run yet — start the build to analyse the task."
            )
        else:
            self.progress_bar.setVisible(False)
            self.progress_label.setText(
                "No plan yet — start the build to analyse the task."
            )

        current_id = str(session.get("current_phase") or "")
        current = (
            phase_by_id(phases, current_id)
            or next((phase for phase in phases if phase.get("status") == RUNNING), None)
        )
        if current:
            self.current_title.setText(
                f"Phase {current.get('index')} · {current.get('name')}"
            )
            self.current_objective.setText(str(current.get("objective") or ""))
            agent = session.get("agent") or {}
            self.current_meta.setText(
                f"Status {current.get('status')} · attempt {current.get('attempts', 0)}"
                + (f" · agent {agent.get('name')}" if agent.get("name") else "")
            )
        elif session.get("verification") and phases:
            verdict = session.get("verification") or {}
            self.current_title.setText(
                f"Final status: {STATUS_LABELS.get(str(verdict.get('status')), status)}"
            )
            self.current_objective.setText(str(verdict.get("summary") or ""))
            self.current_meta.setText(
                f"Tests: {str((verdict.get('tests') or {}).get('status') or 'not run')}"
            )
        else:
            self.current_title.setText("No phase running")
            self.current_objective.setText(
                "Phase objectives and attempts appear here while the build runs."
            )
            self.current_meta.setText("")

        self._render_phases(phases)
        self._render_activity(session)
        self._render_log(session)
        self._render_files(session)
        self._render_buttons(session, phases, running)

    def _render_activity(self, session: dict[str, Any]) -> None:
        activity = activity_state(session)
        has_activity = bool(session) and bool(
            activity["message"] or activity["action"] or session.get("plan")
        )
        self.activity_card.setVisible(has_activity)
        if not has_activity:
            return
        action = activity["action"].replace("_", " ").strip()
        title = action.title() if action else "Waiting"
        if activity["phase_name"]:
            title += f" · {activity['phase_name']}"
        self.activity_title.setText(title)
        self.activity_card.setToolTip(activity["task"] or "")
        self.activity_message.setText(activity["message"] or "No step reported yet.")
        phase_text = activity["phase_name"] or "—"
        if activity["current_index"]:
            phase_text = f"{activity['current_index']} · {phase_text}"
        self._activity_fields["phase"].setText(phase_text)
        self._activity_fields["tool"].setText(activity["tool"] or "—")
        shown_files = activity["files"][:3]
        file_text = ", ".join(shown_files) if shown_files else "—"
        if len(activity["files"]) > 3:
            file_text += f" +{len(activity['files']) - 3}"
        self._activity_fields["file"].setText(file_text)
        self._activity_fields["counts"].setText(
            f"{activity['completed']} done · {activity['pending']} pending · "
            f"{activity['failed']} failed · {activity['total']} total"
        )
        self._activity_fields["duration"].setText(
            activity["duration"] or elapsed_label(session) or "—"
        )
        retry = activity["retry"]
        if retry:
            attempt = retry.get("attempt")
            maximum = retry.get("max")
            retry_text = (
                f"attempt {attempt}/{maximum}" if attempt and maximum else "retrying"
            )
            if retry.get("round"):
                maximum_rounds = retry.get("max_rounds") or retry.get("max")
                retry_text += f" · continuation {retry['round']}/{maximum_rounds}".rstrip("/")
        else:
            retry_text = activity["status"] or "—"
        self._activity_fields["retry"].setText(retry_text)

    def _render_phases(self, phases: list[dict[str, Any]]) -> None:
        _clear_layout(self._phase_layout)
        self.phase_state.setVisible(not phases)
        self.phase_list.setVisible(bool(phases))
        for phase in phases:
            row = QFrame()
            row.setObjectName("BuildInfoCard")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(14, 9, 12, 9)
            row_layout.setSpacing(10)

            index = QLabel(str(phase.get("index") or ""))
            index.setFixedWidth(18)
            index.setStyleSheet(f"color: {theme.MUTED};")
            row_layout.addWidget(index, 0)

            text_column = QVBoxLayout()
            text_column.setSpacing(1)
            name = QLabel(str(phase.get("name") or ""))
            name.setStyleSheet(f"color: {theme.TEXT}; font-weight: 600;")
            text_column.addWidget(name)
            objective = muted(str(phase.get("objective") or ""))
            objective.setWordWrap(False)
            text_column.addWidget(objective)
            row_layout.addLayout(text_column, 1)

            state = str(phase.get("status") or "pending")
            badge = QLabel(state)
            badge.setStyleSheet(
                f"color: {_phase_color(state)}; font-weight: 600;"
            )
            row_layout.addWidget(badge, 0)

            attempts = int(phase.get("attempts") or 0)
            if attempts:
                meta = muted(f"{attempts} attempt{'s' if attempts != 1 else ''}", wrap=False)
                row_layout.addWidget(meta, 0)

            view = QPushButton("Details")
            view.setProperty("variant", "ghost")
            view.setCursor(Qt.CursorShape.PointingHandCursor)
            view.clicked.connect(
                lambda _=False, phase_id=str(phase.get("id")): self.show_phase_details(phase_id)
            )
            row_layout.addWidget(view, 0)
            self._phase_layout.addWidget(row)

    def _render_log(self, session: dict[str, Any]) -> None:
        entries = list(session.get("log") or [])
        self.log_view.setVisible(bool(entries))
        self.activity_state.setVisible(not entries)
        if entries:
            lines = [
                f"[{str(entry.get('at') or '')[11:19]}] {str(entry.get('level') or '').upper():9} "
                f"{entry.get('message')}"
                for entry in entries[-200:]
            ]
            self.log_view.setPlainText("\n".join(lines))
            self.log_view.verticalScrollBar().setValue(
                self.log_view.verticalScrollBar().maximum()
            )
        else:
            self.log_view.clear()

        agent = session.get("agent") or {}
        if agent.get("name"):
            capabilities = agent.get("capabilities") or {}
            present = [
                key
                for key in ("read", "search", "write", "delete", "execute", "test", "prompt")
                if capabilities.get(key)
            ]
            self.activity_summary.setVisible(True)
            self.activity_summary.setText(
                f"Agent: {agent.get('name')} · {agent.get('status') or 'unknown'} · "
                f"capabilities: {', '.join(present) or 'none recognised'}"
                + (
                    ""
                    if capabilities.get("prompt")
                    else " · executed through RepoPilot's workspace adapter"
                )
            )
        else:
            self.activity_summary.setVisible(False)

    def _render_files(self, session: dict[str, Any]) -> None:
        files = session.get("files") or {}
        created = list(files.get("created") or [])
        modified = list(files.get("modified") or [])
        deleted = list(files.get("deleted") or [])
        if created or modified or deleted:
            parts = []
            if created:
                parts.append("created: " + ", ".join(created[:8]))
            if modified:
                parts.append("modified: " + ", ".join(modified[:8]))
            if deleted:
                parts.append("deleted: " + ", ".join(deleted[:8]))
            self.files_summary.setVisible(True)
            self.files_summary.setText("File ledger · " + " · ".join(parts))
        else:
            self.files_summary.setVisible(False)

        verdict = session.get("verification") or {}
        if verdict:
            tests = verdict.get("tests") or {}
            self.verification_summary.setVisible(True)
            self.verification_summary.setText(
                f"Verification · {STATUS_LABELS.get(str(verdict.get('status')), 'unknown')} · "
                f"tests {tests.get('status') or 'not run'} · "
                f"missing files {len(verdict.get('missing_files') or [])}"
            )
        else:
            self.verification_summary.setVisible(False)

    def _render_buttons(
        self,
        session: dict[str, Any],
        phases: list[dict[str, Any]],
        running: bool,
    ) -> None:
        configured = bool(self._config.get("coding_agent")) and bool(self.conversation_id)
        has_plan = bool(phases)
        has_failed = any(
            phase.get("status") in {FAILED, BLOCKED} for phase in phases
        )
        reports = list(session.get("reports") or [])
        self.start_button.setVisible(not session)
        self.start_button.setEnabled(configured and not running)
        self.resume_button.setVisible(bool(session))
        self.resume_button.setEnabled(bool(session) and not running)
        self.resume_button.setText("Resume build" if has_plan else "Start build")
        if self._session_stale:
            self.resume_button.setText("Resume build")
            self.resume_button.setToolTip("Continue from the last verified checkpoint")
        self.pause_button.setEnabled(running and not self._pending_pause)
        self.stop_button.setEnabled(running)
        self.retry_button.setEnabled(not running and has_failed)
        self.details_button.setEnabled(bool(phases) and not running)
        self.reports_button.setEnabled(bool(reports) or bool(session.get("final_report")))
        self.configure_button.setEnabled(not running)
        self.project_button.setEnabled(not running)

    # -- build lifecycle ---------------------------------------------------

    def _engine(self) -> BuildEngine:
        return self.ctx.build_engine()

    def start_build(self) -> None:
        if self._worker or self._preflight_task:
            toast_message(self, "A build is already running or being checked.")
            return
        if not self.conversation_id or not self._config.get("coding_agent"):
            QMessageBox.warning(
                self,
                "Configuration required",
                "Save the build configuration (planner, agent and project) first.",
            )
            self.configure_requested.emit()
            return
        if not self.ctx.build.task(self.conversation_id).strip():
            QMessageBox.warning(
                self,
                "Original task required",
                "Describe the task to build, then press Send to build.",
            )
            self.task_edit.setFocus()
            return
        project = self.ctx.db.get_project(str(self._config.get("project_id") or ""))
        if not project:
            QMessageBox.warning(self, "No project", "Choose an attached project for this build.")
            self.configure_requested.emit()
            return
        self._begin_preflight(self._confirm_start)

    def _confirm_start(self, preflight: dict[str, Any] | None = None) -> None:
        conversation_id = str(self.conversation_id or "")
        if not conversation_id:
            return
        project = self.ctx.db.get_project(str(self._config.get("project_id") or ""))
        agent = next(
            (
                item
                for item in available_agents()
                if item["id"] == str(self._config.get("coding_agent"))
            ),
            None,
        )
        if not confirm(
            self,
            "Start build",
            "RepoPilot will plan the task, send phase prompts to the selected coding agent, "
            f"apply file changes inside {project.get('root_path') if project else 'the project'}, and run "
            "the project's detected test command during verification.\n\n"
            f"Agent: {agent['name'] if agent else self._config.get('coding_agent')}\n"
            f"Planner: {self._config.get('planner_provider_id')} · "
            f"{self._config.get('planner_model')}\n\n"
            "Files are only changed after validation, but this writes to your project.",
            "Start build",
        ):
            return
        self._start_worker()

    def resume_build(self) -> None:
        if self._worker or self._preflight_task:
            return
        if not self.conversation_id:
            self.start_build()
            return
        if not self.ctx.build.task(self.conversation_id).strip():
            QMessageBox.warning(
                self, "Original task required", "This build has no saved task to resume."
            )
            return
        self._begin_preflight(self._start_worker)

    def _begin_preflight(self, on_ready) -> None:  # noqa: ANN001 - Qt callback
        """Check providers and MCP connections before any execution starts."""

        conversation_id = str(self.conversation_id or "")
        if not conversation_id:
            return
        engine = self._engine()
        probe = getattr(engine, "preflight", None)
        if not callable(probe):
            on_ready({})
            return
        self._emit_activity("thinking", "Checking provider and MCP connections")
        self.status_pill.setText("Checking connections")
        self.status_pill.setStyleSheet(
            f"color: {theme.SEVERITY_COLORS['medium']}; font-weight: 600;"
        )
        self.meta_label.setText("Build workspace · checking connections")
        self.error_banner.setVisible(False)
        self.start_button.setEnabled(False)
        self.resume_button.setEnabled(False)
        task = AsyncTask(lambda: probe(conversation_id), self)
        task.finished_ok.connect(
            lambda result, callback=on_ready: self._on_preflight_result(result, callback)
        )
        task.failed.connect(
            lambda message, callback=on_ready: self._on_preflight_result(
                {"status": "failed", "message": str(message), "checks": []}, callback
            )
        )
        task.finished.connect(self._clear_preflight_task)
        self._preflight_task = task
        task.start()

    def _clear_preflight_task(self) -> None:
        task = self._preflight_task
        self._preflight_task = None
        if task is not None:
            task.deleteLater()

    def _on_preflight_result(self, result: dict[str, Any] | None, on_ready) -> None:  # noqa: ANN001
        result = dict(result or {})
        status = str(result.get("status") or "failed").lower()
        detail = str(result.get("message") or "")
        self._last_preflight = result
        failed = [item for item in result.get("checks") or [] if item.get("status") in {"blocked", "failed"}]
        if status in {"blocked", "failed"}:
            self._render_session()
            self._show_error(detail or "Execution is blocked by a failed connection check.")
            self.status_pill.setText("Blocked" if status == "blocked" else "Failed")
            self.status_pill.setStyleSheet(
                f"color: {theme.SEVERITY_COLORS['critical']}; font-weight: 600;"
            )
            self._emit_activity("error", detail or "Execution blocked")
            self._show_preflight_dialog(result)
            return
        if status == "warning":
            toast_message(self, detail or "Execution can start with warnings.")
        self._render_session()
        on_ready(result)

    def _show_preflight_dialog(self, result: dict[str, Any]) -> None:
        message = str(result.get("message") or "Execution is blocked.")
        missing = list(result.get("missing") or [])
        if missing:
            message += "\n\nRequired: " + "; ".join(missing[:5])
        box = QMessageBox(self)
        box.setWindowTitle("Execution blocked")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("RepoPilot did not start this build.")
        box.setInformativeText(message[:3000])
        actions = list(result.get("actions") or [])
        action = actions[0] if actions else {}
        open_button = box.addButton(
            str(action.get("label") or "Open Settings"), QMessageBox.ButtonRole.ActionRole
        )
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_button:
            category = str(action.get("category") or "providers")
            if category in {"providers", "mcp"}:
                self.settings_requested.emit(category)
            else:
                self.configure_requested.emit()

    def _start_worker(self, preflight: dict[str, Any] | None = None) -> None:
        try:
            engine = self._engine()
            if self._session is None:
                engine.create_session(str(self.conversation_id))
                self._load_session()
            record = getattr(engine, "record_preflight", None)
            if callable(record) and self._last_preflight:
                record(str(self.conversation_id), self._last_preflight)
                self._load_session()
        except BuildEngineError as exc:
            QMessageBox.warning(self, "Build cannot start", str(exc))
            self._emit_activity("error", str(exc))
            return
        worker = BuildWorker(engine, str(self.conversation_id), self)
        worker.event.connect(self._on_event)
        worker.failed.connect(self._on_worker_failed)
        worker.completed.connect(self._on_worker_completed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self._pending_pause = False
        self._current_prompt = ""
        self._last_event = time.monotonic()
        self._session_stale = False
        self.error_banner.setVisible(False)
        self._render_session()
        self._watchdog.start()
        self._emit_activity("thinking", "Build started")
        worker.start()

    def pause_build(self) -> None:
        if not self._worker:
            return
        self._worker.pause()
        self._pending_pause = True
        self.pause_button.setEnabled(False)
        self._emit_activity("thinking", "Pausing after the current step")
        toast_message(self, "Pausing after the current safe step.")

    def stop_build(self) -> None:
        if not self._worker:
            return
        self._worker.stop()
        self.stop_button.setEnabled(False)
        self._emit_activity("stopped", "Stopping build")
        toast_message(self, "Stopping the build.")

    def retry_phase(self) -> None:
        if self._worker or self._preflight_task or not self.conversation_id:
            return
        try:
            self._session = self._engine().reset_phase(self.conversation_id)
        except BuildEngineError as exc:
            QMessageBox.warning(self, "Nothing to retry", str(exc))
            return
        self._render_session()
        self._emit_activity("ready", "Retrying the failed phase")
        self._begin_preflight(self._start_worker)

    # -- events ------------------------------------------------------------

    def _on_event(self, kind: str, data: dict[str, Any]) -> None:
        self._last_event = time.monotonic()
        if kind == "status":
            self.status_pill.setText(str(data.get("label") or data.get("status") or ""))
            self.status_pill.setStyleSheet(
                f"color: {self._status_color(str(data.get('status') or ''))}; font-weight: 600;"
            )
            if data.get("detail"):
                toast_message(self, str(data["detail"]))
            self._load_session()
            self._render_session()
            return
        if kind == "plan":
            self._load_session()
            self._render_session()
            warnings = data.get("warnings") or []
            if warnings:
                self._emit_activity("ready", f"Plan ready with {len(warnings)} warning(s)")
            return
        if kind == "phase":
            self._load_session()
            self.current_title.setText(
                f"Phase {data.get('index')} · {data.get('name')} — {data.get('status')}"
            )
            self.current_objective.setText(str(data.get("objective") or ""))
            if data.get("attempt"):
                self.current_meta.setText(f"Attempt {data.get('attempt')}")
            self._render_session()
            self._emit_activity(
                "files" if data.get("status") == RUNNING else "thinking",
                f"Phase {data.get('index')}: {data.get('name')} ({data.get('status')})",
            )
            return
        if kind == "progress":
            self._load_session()
            self._render_session()
            return
        if kind == "prompt":
            self._current_prompt = str(data.get("prompt") or "")
            self._emit_activity("thinking", "Execution prompt ready")
            return
        if kind == "activity":
            action = str(data.get("action") or "activity")
            files = [
                str(path)
                for key in ("files", "created", "modified", "deleted")
                for path in (data.get(key) or [])
                if str(path).strip()
            ]
            detail = str(data.get("message") or action.replace("_", " "))
            if files:
                detail += " · " + ", ".join(dict.fromkeys(files))
            if data.get("tool"):
                detail += f" · {data['tool']}"
            state = "success" if data.get("status") == "completed" else "files"
            if data.get("status") in {"error", "blocked", "failed"}:
                state = "error"
            elif data.get("status") in {"retrying", "recovering"}:
                state = "thinking"
            self._emit_activity(state, detail[:240])
            self._load_session()
            self._render_session()
            return
        if kind == "agent":
            capabilities = data.get("capabilities") or {}
            present = [key for key in ("read", "search", "write", "delete", "execute", "test", "prompt") if capabilities.get(key)]
            self.activity_summary.setVisible(True)
            self.activity_summary.setText(
                f"Agent: {data.get('name')} · {data.get('status')} · "
                f"capabilities: {', '.join(present) or 'none recognised'}"
            )
            self._emit_activity("files", f"Agent {data.get('name')} ready")
            return
        if kind == "log":
            self._load_session()
            self._render_log(self._session or {})
            level = str(data.get("level") or "")
            if level == "error":
                self._emit_activity("error", str(data.get("message") or "")[:120])
            return
        if kind == "files":
            self._load_session()
            self._render_files(self._session or {})
            return
        if kind == "verification":
            self._load_session()
            self._render_files(self._session or {})
            status = str(data.get("status") or "")
            if data.get("final"):
                self._emit_activity("success" if data.get("ok") else "error", f"Final status: {status}")
            return
        if kind == "report":
            self._load_session()
            self._render_buttons(
                self._session or {},
                list(((self._session or {}).get("plan") or {}).get("phases") or []),
                self._worker is not None,
            )
            self._emit_activity("success", "Build report ready")
            return
        if kind == "error":
            self._load_session()
            self._render_session()
            message = str(data.get("message") or "The build failed.")
            self._show_error(message)
            self._emit_activity("error", message[:160])
            return
        if kind == "done":
            self._load_session()
            self._render_session()
            status = str(data.get("status") or "")
            self.meta_label.setText(
                f"Build workspace · {STATUS_LABELS.get(status, status).lower()}"
            )

    def _on_worker_failed(self, message: str) -> None:
        """Persist a terminal state, then show the failure without a modal trap."""

        detail = message or "The build worker failed."
        try:
            self._engine().fail_session(str(self.conversation_id or ""), detail)
        except Exception:
            pass
        self._emit_activity("error", detail[:160])
        self._load_session()
        self._render_session()
        self._show_error(detail)
        toast_message(self, detail)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(str(message or ""))
        self.error_banner.setVisible(bool(str(message or "").strip()))

    def _check_watchdog(self) -> None:
        """Detect a dead or silent worker and settle the session."""

        worker = self._worker
        if worker is None:
            self._watchdog.stop()
            return
        if not worker.isRunning():
            self._on_worker_finished()
            return
        limit = max(60, self.ctx.setting_int("build_watchdog_seconds", 1800))
        if time.monotonic() - self._last_event > limit:
            worker.stop()
            detail = (
                f"The build produced no events for {limit // 60} minutes and was stopped. "
                "Progress is preserved; resume from the last verified checkpoint."
            )
            self._on_worker_failed(detail)
            worker.wait(5000)

    def _on_worker_completed(self, status: str) -> None:
        if status:
            toast_message(self, f"Build {STATUS_LABELS.get(status, status).lower()}.")

    def _on_worker_finished(self) -> None:
        worker = self._worker
        self._worker = None
        self._pending_pause = False
        self._watchdog.stop()
        if worker is not None:
            worker.deleteLater()
        self._load_session()
        if self._session is not None and is_stale(self._session, threshold=0):
            # A worker that ended without a final status must not leave the page
            # showing an endless running build.
            try:
                self._engine().fail_session(
                    str(self.conversation_id or ""),
                    "The build worker stopped before reporting a final status. "
                    "Resume from the last verified checkpoint.",
                )
            except Exception:
                pass
            self._load_session()
        self._render_session()
        self._set_header()
        self.conversations_changed.emit()
        status = str((self._session or {}).get("status") or "")
        if status in {"paused", "stopped"}:
            self._emit_activity("stopped", "Build " + STATUS_LABELS.get(status, status).lower())
        elif status:
            self._emit_activity("ready", "Build " + STATUS_LABELS.get(status, status).lower())

    # -- details and reports ----------------------------------------------

    def show_current_phase_details(self) -> None:
        session = self._session or {}
        phases = (session.get("plan") or {}).get("phases") or []
        current = str(session.get("current_phase") or "")
        if not current:
            current = next(
                (
                    phase.get("id")
                    for phase in phases
                    if phase.get("status") in {FAILED, BLOCKED}
                ),
                phases[0].get("id") if phases else "",
            )
        if current:
            self.show_phase_details(str(current))

    def show_phase_details(self, phase_id: str) -> None:
        session = self._session or {}
        phases = (session.get("plan") or {}).get("phases") or []
        phase = phase_by_id(phases, phase_id)
        if not phase:
            toast_message(self, "That phase is not part of this build.")
            return
        history = [
            record
            for record in session.get("history") or []
            if record.get("phase_id") == phase_id
        ]
        lines = [
            f"Phase {phase.get('index')} · {phase.get('name')}",
            f"Status: {phase.get('status')} · attempts: {phase.get('attempts', 0)}",
            "",
            "OBJECTIVE",
            str(phase.get("objective") or ""),
            "",
            "REQUIREMENTS",
            *[f"- {item}" for item in phase.get("requirements") or ["none"]],
            "",
            "IMPLEMENTATION INSTRUCTIONS",
            str(phase.get("instructions") or "none"),
            "",
            "DEPENDENCIES",
            ", ".join(phase.get("dependencies") or ["none"]),
            "",
            "EXPECTED OUTCOMES",
            *[f"- {item}" for item in phase.get("expected_outcomes") or ["none"]],
            "",
            "COMPLETION CRITERIA",
            *[f"- {item}" for item in phase.get("completion_criteria") or ["none"]],
            "",
            "TESTING REQUIREMENTS",
            *[f"- {item}" for item in phase.get("testing") or ["none"]],
        ]
        if phase.get("last_error"):
            lines.extend(["", "LAST ERROR", str(phase["last_error"])])
        for record in history[-3:]:
            lines.extend(
                [
                    "",
                    f"EXECUTION · attempt {record.get('attempt')} · {record.get('executed_by')}",
                    str((record.get("result") or {}).get("summary") or "no summary"),
                    f"Verification: {str((record.get('verification') or {}).get('reason') or '')}",
                ]
            )
        if history and history[-1].get("prompt"):
            lines.extend(["", "LAST EXECUTION PROMPT", str(history[-1]["prompt"])])
        self._text_dialog(f"Phase details · {phase.get('name')}", "\n".join(lines))

    def show_reports(self) -> None:
        session = self._session or {}
        reports = list(session.get("reports") or [])
        final = str(session.get("final_report") or "")
        blocks: list[str] = []
        for report in reports:
            blocks.append(str(report.get("markdown") or ""))
        if final:
            blocks.append(final)
        if not blocks:
            toast_message(self, "No reports were generated for this build.")
            return
        self._text_dialog("Build reports", "\n\n---\n\n".join(blocks))

    def _text_dialog(self, title: str, text: str) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 14, 16, 12)
        viewer = QPlainTextEdit()
        viewer.setObjectName("Output")
        viewer.setReadOnly(True)
        viewer.setPlainText(text)
        viewer.setFont(_mono_font(9))
        layout.addWidget(viewer, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.clicked.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    # -- conversation lifecycle ------------------------------------------

    def new_build(self) -> None:
        if self._worker:
            toast_message(self, "Stop the running build first.")
            return
        self.conversation_id = None
        self.project_id = ""
        self._config = {}
        self._session = None
        self._current_prompt = ""
        self._attachments.clear()
        self.attach_task_button.setText("Attach files")
        self.task_edit.clear()
        self.task_card.setVisible(False)
        self.phase_status.setVisible(False)
        self.title_label.setText("New build")
        self.meta_label.setText("Build workspace · configuration required")
        for field in self._summary_fields.values():
            field.setText("Not configured")
        self._render_session()
        self._emit_activity("ready", "New build session")

    def open_conversation(self, conversation_id: str) -> None:
        if self._worker:
            toast_message(self, "Stop the running build before switching sessions.")
            return
        conversation = self.ctx.db.get_conversation(conversation_id)
        if not conversation:
            toast_message(self, "That build no longer exists.")
            return
        self.conversation_id = conversation_id
        self.project_id = str(conversation.get("project_id") or "")
        self._config = self.ctx.build.get_or_default(
            conversation_id,
            str(conversation.get("provider_id") or ""),
            str(conversation.get("model_override") or ""),
            self.project_id,
        )
        self.task_edit.setPlainText(self.ctx.build.task(conversation_id))
        self._load_session()
        self._set_header()
        self._refresh_summary()
        self._render_session()
        self._emit_activity("ready", "Build session opened")

    def refresh_projects(self, select: str | None = None) -> None:
        if select is not None:
            self.project_id = str(select)
        elif self.conversation_id:
            conversation = self.ctx.db.get_conversation(self.conversation_id)
            self.project_id = str((conversation or {}).get("project_id") or "")
        if not self.conversation_id and self.project_id:
            self._config = dict(self._config)
            self._config["project_id"] = self.project_id
        self._refresh_summary()

    def set_project(self, project_id: str) -> None:
        self.project_id = str(project_id)
        if self.conversation_id:
            self.ctx.db.update_conversation(
                self.conversation_id, {"project_id": self.project_id or None}
            )
            if self._config:
                self._config["project_id"] = self.project_id
        self.refresh_projects(self.project_id)

    def refresh_title(self) -> None:
        self._set_header()

    def attach_task_files(self) -> None:
        """Attach real local files as task references; no file is modified."""

        paths, _ = QFileDialog.getOpenFileNames(self, "Attach files to this build")
        if not paths:
            return
        for path in paths:
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            self._attachments.append(
                {"name": os.path.basename(path), "path": path, "size": size}
            )
        count = len(self._attachments)
        self.attach_task_button.setText(f"Attach files ({count})" if count else "Attach files")

    def _open_project_menu(self) -> None:
        if self._worker:
            toast_message(self, "Stop the running build before changing the project.")
            return
        menu = QMenu(self)
        menu.addAction("No project").setData("")
        for project in self.ctx.db.list_projects():
            menu.addAction(str(project["name"])).setData(str(project["id"]))
        chosen = menu.exec(self.project_button.mapToGlobal(self.project_button.rect().bottomLeft()))
        if chosen is None:
            return
        project_id = str(chosen.data() or "")
        self.set_project(project_id)
        if self.conversation_id and self._config:
            config = dict(self._config)
            config["project_id"] = project_id
            self._config = self.ctx.build.save(self.conversation_id, config)
            self.conversations_changed.emit()

    def save_task(self) -> None:
        text = self.task_edit.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "Empty task", "Describe the build task before saving.")
            return
        if not self.conversation_id or not self._config.get("coding_agent"):
            QMessageBox.warning(
                self,
                "Configuration required",
                "Save the build configuration before adding its task.",
            )
            self.configure_requested.emit()
            return
        meta: dict[str, Any] = {
            "kind": "build_note"
            if any(
                message["role"] == "user"
                for message in self.ctx.db.list_messages(self.conversation_id)
            )
            else "build_task",
        }
        if self._attachments:
            meta["attachments"] = list(self._attachments)
        self.ctx.db.add_message(self.conversation_id, "user", text, meta=meta)
        if meta["kind"] == "build_task":
            self.ctx.db.update_conversation(self.conversation_id, {"title": _clamp(text, 48)})
        self.task_edit.clear()
        self._attachments.clear()
        self.attach_task_button.setText("Attach files")
        self._set_header()
        self._refresh_summary()
        self.conversations_changed.emit()
        self._emit_activity("ready", "Task saved · ready to start the build")

    def configure(self) -> None:
        self.configure_requested.emit()

    def shutdown(self) -> None:
        self._watchdog.stop()
        if self._worker is not None:
            self._worker.stop()
            self._worker.wait(8000)
            self._worker = None
