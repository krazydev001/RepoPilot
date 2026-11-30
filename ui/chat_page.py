"""Chat page: quiet header, transcript and the real streaming lifecycle."""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from repopilot.build import BUILD_MODE, available_agents
from repopilot.build_engine import BuildEngineError
from repopilot.config import APP_NAME
from repopilot.providers.registry import key_is_optional
from repopilot.defaults import (
    DEFAULT_MODE,
    MODE_LABELS,
    MODES,
)

from . import build_status, effects, motion, theme
from .attachments import AttachmentError, read_attachment
from .build_process import BuildProcessBlock
from .build_worker import BuildWorker
from .chat_view import ChatView, MessageWidget, WelcomeView
from .chat_worker import ChatWorker
from .composer import Composer
from .context import AppContext
from .icons import icon
from .models import discover_models, provider_status, provider_model_choices
from .widgets import icon_button, muted, toast_message
from .workers import AsyncTask
from .workspace_switch import WorkspaceSwitch


def _clamp(text: str, limit: int = 34) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


MODE_SHORT = {
    "research": "Investigate only · no changes",
    "manual": "Review proposed changes",
    "autonomous": "Plan and verify fixes",
}


class ChatPage(QWidget):
    conversations_changed = Signal()
    open_page_requested = Signal(str)
    settings_requested = Signal(str)
    folder_scan_requested = Signal(str)
    attach_folder_requested = Signal()
    browse_files_requested = Signal(str)
    rescan_requested = Signal(str)
    rename_requested = Signal()
    delete_requested = Signal()
    mode_changed = Signal(str)
    workspace_mode_changed = Signal(str)
    activity_changed = Signal(str, str)
    build_session_opened = Signal(str)
    build_config_requested = Signal()
    setup_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._glow = effects.ambient_enabled()
        self._ambient = effects.AmbientBackground(self)
        self.conversation_id: str | None = None
        self.project_id = ""
        self._worker: ChatWorker | None = None
        self._stream_widget: MessageWidget | None = None
        self._buffer = ""
        self._pending_error: dict[str, Any] | None = None
        self._stream_done = False
        self._activity_state = ""
        self._refreshing_models = False
        self._render_timer = QTimer(self)
        self._render_timer.setInterval(70)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self._flush_stream)
        self._model_task: AsyncTask | None = None
        self._build_worker: BuildWorker | None = None
        self._build_preflight_task: AsyncTask | None = None
        self._build_last_preflight: dict[str, Any] | None = None
        self._build_block: BuildProcessBlock | None = None
        self._build_session: dict[str, Any] | None = None
        self._build_last_event = 0.0
        self._build_watchdog = QTimer(self)
        self._build_watchdog.setInterval(5000)
        self._build_watchdog.timeout.connect(self._check_build_watchdog)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Deliberately no header: the screen is the wordmark, the transcript and
        # one composer. Conversation actions live in the small app menu below.
        self.title_label = QLabel("New Chat")
        self.title_label.hide()
        self.meta_label = muted("", wrap=False)
        self.meta_label.hide()
        self.workspace_switch = None
        self.new_chat_button = None
        self._workspace_mode = "chat"

        self._top_space = QWidget()
        self._top_space.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        layout.addWidget(self._top_space, 1)

        self._hero = WelcomeView(self)
        layout.addWidget(self._hero, 0)

        self.transcript = ChatView(self)
        self.transcript.regenerate_requested.connect(self.regenerate)
        self.transcript.retry_requested.connect(self.retry)
        self.transcript.edit_requested.connect(self.edit_message)
        self.transcript.open_page_requested.connect(self.open_page_requested)
        self.transcript.suggestion_requested.connect(self._suggestion)
        layout.addWidget(self.transcript, 1)

        composer_holder = QWidget()
        composer_holder.setObjectName("ComposerHolder")
        composer_holder.setStyleSheet("QWidget#ComposerHolder { background: transparent; }")
        composer_holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        holder_layout = QHBoxLayout(composer_holder)
        holder_layout.setContentsMargins(24, 8, 24, 8)
        holder_layout.setSpacing(0)
        self._composer_layout = holder_layout
        self.composer = Composer(self)
        self.composer.setMaximumWidth(880)
        self.composer.setMinimumWidth(320)
        self.composer.send_requested.connect(self.send)
        self.composer.stop_requested.connect(self.stop)
        self.composer.attach_files_requested.connect(self.attach_files)
        self.composer.attach_folder_requested.connect(self.attach_folder)
        self.composer.provider_changed.connect(self._provider_changed)
        self.composer.model_changed.connect(self._model_changed)
        self.composer.mode_changed.connect(self._mode_from_composer)
        self.composer.refresh_models_requested.connect(self.refresh_models_async)
        self.composer.model_requested.connect(self._open_model_menu)
        self.composer.intent_changed.connect(self._intent_changed)
        self.model_button = self.composer.api_model_button
        holder_layout.addWidget(self.composer)
        layout.addWidget(composer_holder, 0)

        status_holder = QWidget()
        status_holder.setObjectName("StatusHolder")
        status_outer = QHBoxLayout(status_holder)
        status_outer.setContentsMargins(24, 2, 24, 14)
        status_outer.setSpacing(0)
        self._status_outer = status_outer
        self.status_row = QFrame()
        self.status_row.setObjectName("ComposerStatus")
        self.status_row.setMinimumWidth(320)
        self.status_row.setMaximumWidth(880)
        self.status_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        status = QHBoxLayout(self.status_row)
        status.setContentsMargins(4, 4, 4, 0)
        status.setSpacing(10)

        self.project_button = QPushButton("No project")
        self.project_button.setObjectName("ProjectStatusButton")
        self.project_button.setProperty("variant", "chrome")
        self.project_button.setIcon(icon("folder", theme.MUTED, 13))
        self.project_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.project_button.setMaximumWidth(220)
        self.project_button.setToolTip("Project context for this conversation")
        self.project_button.clicked.connect(self._open_project_menu)
        status.addWidget(self.project_button, 0)

        self._branch_icon = QLabel()
        self._branch_icon.setPixmap(icon("git-branch", theme.FAINT, 13).pixmap(13, 13))
        status.addWidget(self._branch_icon, 0)
        self.branch_label = QLabel("No branch")
        self.branch_label.setObjectName("StatusBranch")
        status.addWidget(self.branch_label, 0)

        status.addStretch(1)
        self.path_label = QLabel("")
        self.path_label.setObjectName("StatusPath")
        self.path_label.setMinimumWidth(0)
        self.path_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        status.addWidget(self.path_label, 1)

        self.tools_button = icon_button(
            "more-horizontal", "Chats, projects, terminal and settings", size=16, button_size=26
        )
        self.tools_button.setObjectName("ToolsButton")
        self.tools_button.clicked.connect(self._open_tools_menu)
        status.addWidget(self.tools_button, 0)

        status_outer.addWidget(self.status_row)
        layout.addWidget(status_holder, 0)

        self._bottom_space = QWidget()
        self._bottom_space.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        layout.addWidget(self._bottom_space, 1)

        # A persistent gear sits in the real bottom-left corner of the chat,
        # outside the centred composer, so Settings is always one click away.
        self.settings_button = icon_button(
            "settings", "Settings (Ctrl+,)", size=16, button_size=30
        )
        self.settings_button.setObjectName("CornerSettingsButton")
        self.settings_button.setParent(self)
        self.settings_button.clicked.connect(
            lambda: self.settings_requested.emit("general")
        )
        self.settings_button.raise_()

        self.mcp_button = icon_button(
            "server", "MCP server, detected apps and tests", size=16, button_size=30
        )
        self.mcp_button.setObjectName("CornerMCPButton")
        self.mcp_button.setParent(self)
        self.mcp_button.clicked.connect(lambda: self.settings_requested.emit("mcp"))
        self.mcp_button.raise_()
        self._position_settings_button()

        self._set_conversation_view(False)
        self.refresh_models()
        self.refresh_projects()
        self.apply_mode(self.ctx.task_mode(), announce=False)
        self._emit_activity("ready", "Ready")

    # -- backdrop ---------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        """A flat canvas: the wordmark and composer carry the screen."""

        super().paintEvent(event)

    def refresh_appearance(self) -> None:
        """Re-read appearance settings that are painted rather than styled."""

        self._glow = (
            self.ctx.setting(
                "ambient_effects", self.ctx.setting("background_glow", "true")
            ).strip().lower()
            != "false"
        )
        effects.set_ambient_enabled(self._glow)
        self._ambient.refresh()
        self.update()

    def refresh_theme(self) -> None:
        """Re-colour the wordmark, status row and composer after a palette change."""

        self.settings_button.setIcon(icon("settings", theme.MUTED, 16))
        self.mcp_button.setIcon(icon("server", theme.MUTED, 16))
        self.project_button.setIcon(icon("folder", theme.MUTED, 13))
        self._branch_icon.setPixmap(icon("git-branch", theme.FAINT, 13).pixmap(13, 13))
        self.tools_button.setIcon(icon("more-horizontal", theme.FAINT, 16))
        self._hero.refresh_theme()
        composer = getattr(self, "composer", None)
        if composer is not None:
            composer.refresh_theme()
        self.transcript.refresh_theme()
        if self._build_block is not None:
            self._build_block.refresh_theme()
        self.update()

    # -- data loading ----------------------------------------------------

    def _models_for(self, provider_id: str, override: str = "") -> list[str]:
        return provider_model_choices(self.ctx, provider_id, override)

    def _current_model_choice(self, provider_id: str) -> str:
        current = self.composer.current_model()
        if current and current in self._models_for(provider_id):
            return current
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        return str((provider.get("config") or {}).get("default_model") or "")

    def refresh_models(self, preferred_provider: str = "", preferred_model: str = "") -> None:
        """Rebuild enabled-provider and model lists without losing the active pair."""

        self._refreshing_models = True
        conversation = (
            self.ctx.db.get_conversation(self.conversation_id) if self.conversation_id else None
        )
        active_provider, active_model = self.ctx.active_model()
        if preferred_provider:
            current_provider = str(preferred_provider)
        else:
            current_provider = (
                self.composer.current_provider_id()
                or (str(conversation.get("provider_id") or "") if conversation else "")
                or (str(active_provider["id"]) if active_provider else "")
            )
        providers = self.ctx.enabled_providers()
        valid = {str(provider["id"]) for provider in providers}
        if current_provider not in valid:
            current_provider = next(iter(valid), "")
        self.composer.set_providers(providers, current_provider)

        if current_provider:
            current_model = (
                preferred_model
                or self.composer.current_model()
                or (conversation.get("model_override") if conversation else "")
                or (active_model if active_provider and active_provider["id"] == current_provider else "")
            )
            models = self._models_for(current_provider, current_model)
            if current_model not in models:
                current_model = models[0] if models else ""
            self.composer.set_models(models, current_model)
            if current_model:
                self.ctx.set_active_model(current_provider, current_model)
                if conversation:
                    self.ctx.db.update_conversation(
                        self.conversation_id,
                        {"provider_id": current_provider, "model_override": current_model},
                    )
        else:
            self.composer.set_models([], "")
        self._refreshing_models = False
        self._set_header()

    def refresh_projects(self, select: str | None = None) -> None:
        projects = self.ctx.db.list_projects()
        valid = {str(project["id"]) for project in projects}
        current = select if select is not None else self.project_id
        if current not in valid:
            current = ""
        self.project_id = current
        project = self.ctx.db.get_project(current) if current else None
        if project:
            self.project_button.setText(_clamp(str(project["name"]), 24))
            self.project_button.setToolTip(
                f"{project['name']}\n{project.get('file_count', 0)} files\n{project.get('root_path')}"
            )
        else:
            self.project_button.setText("No project")
            self.project_button.setToolTip("Attach a folder to give this chat project context")
        self._refresh_repo_status()

    def _refresh_repo_status(self) -> None:
        """Show the real folder and Git branch for the active project."""

        project = self.ctx.db.get_project(self.project_id) if self.project_id else None
        self._repo_root = str((project or {}).get("root_path") or "")
        branch = ""
        if self._repo_root:
            try:
                from repopilot.git.repo import GitRepo

                branch = GitRepo(self._repo_root).branch
            except Exception:
                branch = ""
        self.branch_label.setText(branch or "No branch")
        self.branch_label.setToolTip(
            f"Git branch: {branch}" if branch else "This project is not a Git repository"
        )
        self._elide_path()

    def _elide_path(self) -> None:
        root = str(getattr(self, "_repo_root", "") or "")
        if not root:
            self.path_label.setText("No folder attached")
            self.path_label.setToolTip("")
            return
        available = max(120, self.path_label.width() - 6)
        self.path_label.setText(
            self.path_label.fontMetrics().elidedText(
                root, Qt.TextElideMode.ElideMiddle, available
            )
        )
        self.path_label.setToolTip(root)

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        if hasattr(self, "path_label"):
            self._align_chrome()

    def _align_chrome(self) -> None:
        """Keep the composer and its status line on one centred measure."""

        margin = max(24, (self.width() - 880) // 2)
        self._composer_layout.setContentsMargins(margin, 8, margin, 8)
        # Leave the bottom-left corner to the MCP and settings buttons on narrow windows.
        self._status_outer.setContentsMargins(max(52, margin), 2, margin, 14)
        self._position_settings_button()
        self._elide_path()

    def _position_settings_button(self) -> None:
        if not hasattr(self, "settings_button"):
            return
        self.settings_button.move(14, max(8, self.height() - 44))
        self.settings_button.raise_()
        if hasattr(self, "mcp_button"):
            self.mcp_button.move(14, max(8, self.height() - 80))
            self.mcp_button.raise_()

    def _set_conversation_view(self, filled: bool) -> None:
        """Center the wordmark and composer before a chat, then show the log."""

        self.transcript.setVisible(bool(filled))
        self._top_space.setVisible(not filled)
        self._bottom_space.setVisible(not filled)
        self._hero.setVisible(not filled)

    def set_project(self, project_id: str) -> None:
        self.refresh_projects(project_id)
        if self.conversation_id:
            self.ctx.db.update_conversation(
                self.conversation_id, {"project_id": self.project_id or None}
            )

    def _provider_status(self, provider: dict[str, Any] | None) -> str:
        return provider_status(self.ctx, provider)

    def _set_header(self) -> None:
        """Refresh the hidden title and the quiet model menu state."""

        conversation = (
            self.ctx.db.get_conversation(self.conversation_id) if self.conversation_id else None
        )
        title = str((conversation or {}).get("title") or "New Chat")
        self.title_label.setText(_clamp(title, 60))
        window = self.window()
        if window is not None:
            window.setWindowTitle(
                f"{_clamp(title, 60)} — {APP_NAME}" if self.conversation_id else APP_NAME
            )

        provider_id = self.composer.current_provider_id()
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        model = self.composer.current_model()
        if not provider:
            self.composer.set_model_label("No provider")
            self.model_button.setToolTip("Click to set up a provider for RepoPilot.")
            self.meta_label.setText("No provider")
            return
        status = self._provider_status(provider)
        self.composer.set_model_label(model or f"{provider['name']} · no model")
        self.model_button.setToolTip(
            f"Provider: {provider['name']}\nModel: {model or 'none'}\nStatus: {status}\n"
            "Click to switch provider or model."
        )
        mode = self.ctx.task_mode()
        self.meta_label.setText(
            f"{provider['name']} · {status} · {MODE_LABELS.get(mode, mode)}"
        )

    # -- header menus ----------------------------------------------------

    def _open_conversation_menu(self) -> None:
        if not self.conversation_id:
            return
        menu = QMenu(self)
        rename_action = menu.addAction("Rename conversation")
        delete_action = menu.addAction("Delete conversation")
        chosen = menu.exec(self.title_label.mapToGlobal(self.title_label.rect().bottomLeft()))
        if chosen is rename_action:
            self.rename_requested.emit()
        elif chosen is delete_action:
            self.delete_requested.emit()

    def _open_model_menu(self) -> None:
        if not self.composer.current_provider_id():
            self.setup_requested.emit()
            return
        menu = QMenu(self)
        current_provider = self.composer.current_provider_id()
        heading = menu.addAction("PROVIDER")
        heading.setEnabled(False)
        for provider in self.ctx.enabled_providers():
            status = self._provider_status(provider)
            action = menu.addAction(
                _clamp(f"{provider['name']} · {status}", 58)
            )
            action.setCheckable(True)
            action.setChecked(str(provider["id"]) == current_provider)
            action.triggered.connect(
                lambda _=False, pid=str(provider["id"]): self._choose_provider(pid)
            )
        if not self.ctx.enabled_providers():
            empty = menu.addAction("No connected providers")
            empty.setEnabled(False)
        menu.addSeparator()

        models_menu = menu.addMenu("Model")
        model_heading = models_menu.addAction(
            f"Current: {self.composer.current_model() or 'none'}"
        )
        model_heading.setEnabled(False)
        models_menu.addSeparator()
        for model in self._models_for(current_provider)[:30]:
            action = models_menu.addAction(model)
            action.setCheckable(True)
            action.setChecked(model == self.composer.current_model())
            action.triggered.connect(lambda _=False, m=model: self._choose_model(m))
        if models_menu.isEmpty():
            empty = models_menu.addAction("No models discovered yet")
            empty.setEnabled(False)
        models_menu.addSeparator()
        custom = models_menu.addAction("Custom model…")
        custom.triggered.connect(self._choose_custom_model)
        discover = models_menu.addAction("Discover models…")
        discover.triggered.connect(self.refresh_models_async)
        menu.addSeparator()
        manage = menu.addAction("Manage AI providers…")
        chosen = menu.exec(self.model_button.mapToGlobal(self.model_button.rect().bottomLeft()))
        if chosen is manage:
            self.settings_requested.emit("providers")

    def _choose_provider(self, provider_id: str) -> None:
        if provider_id == self.composer.current_provider_id():
            return
        self.composer.set_provider_id(provider_id)
        self._provider_changed(provider_id)

    def _choose_model(self, model: str) -> None:
        self.composer.set_model_text(model)
        self._model_changed(model)

    def _choose_custom_model(self) -> None:
        current = self.composer.current_model()
        model, accepted = QInputDialog.getText(
            self, "Custom model", "Model identifier", text=current
        )
        if accepted and model.strip():
            self._choose_model(model.strip())

    def _open_tools_menu(self) -> None:
        """One small menu for everything the minimal screen does not show."""

        menu = QMenu(self)
        new_action = menu.addAction("New chat")
        new_action.triggered.connect(self.new_chat)

        chats = menu.addMenu("Recent chats")
        conversations = self.ctx.db.list_conversations()[:12]
        if conversations:
            for conversation in conversations:
                title = _clamp(str(conversation.get("title") or "Untitled chat"), 44)
                action = chats.addAction(title)
                action.setCheckable(True)
                action.setChecked(str(conversation.get("id")) == self.conversation_id)
                action.triggered.connect(
                    lambda _=False, cid=str(conversation["id"]): self.open_conversation(cid)
                )
        else:
            empty = chats.addAction("No chats yet")
            empty.setEnabled(False)

        if self.conversation_id:
            menu.addSeparator()
            rename = menu.addAction("Rename chat…")
            rename.triggered.connect(lambda: self.rename_requested.emit())
            delete = menu.addAction("Delete chat")
            delete.triggered.connect(lambda: self.delete_requested.emit())

        menu.addSeparator()
        modes = menu.addMenu("Task mode")
        for mode in MODES:
            action = modes.addAction(MODE_LABELS[mode])
            action.setCheckable(True)
            action.setChecked(self.ctx.task_mode() == mode)
            action.triggered.connect(
                lambda _=False, chosen=mode: self.apply_mode(chosen, announce=True)
            )

        menu.addSeparator()
        projects = menu.addAction("Projects")
        projects.triggered.connect(lambda: self.open_page_requested.emit("projects"))
        terminal = menu.addAction("Terminal")
        terminal.triggered.connect(lambda: self.open_page_requested.emit("terminal"))

        menu.addSeparator()
        models = menu.addAction("Models & API")
        models.triggered.connect(lambda: self.settings_requested.emit("providers"))
        code_setup = menu.addAction("Code setup…")
        code_setup.triggered.connect(lambda: self.build_config_requested.emit())
        setup = menu.addAction("Set up RepoPilot")
        setup.triggered.connect(lambda: self.setup_requested.emit())

        menu.exec(self.tools_button.mapToGlobal(self.tools_button.rect().topLeft()))

    def _provider_changed(self, provider_id: str) -> None:
        if self._refreshing_models or not provider_id:
            return
        provider = self.ctx.db.get_provider(provider_id)
        if not provider:
            return
        model = self._current_model_choice(provider_id) or str(
            (provider.get("config") or {}).get("default_model") or ""
        )
        self.ctx.set_active_model(provider_id, model)
        if self.conversation_id:
            self.ctx.db.update_conversation(
                self.conversation_id,
                {"provider_id": provider_id, "model_override": model},
            )
        self.composer.set_models(self._models_for(provider_id, model), model)
        self._set_header()
        self._emit_activity("thinking", f"Switched to {provider['name']}")

    def _model_changed(self, model: str) -> None:
        if self._refreshing_models or not model:
            return
        provider_id = self.composer.current_provider_id()
        self.ctx.set_active_model(provider_id, model)
        if self.conversation_id:
            self.ctx.db.update_conversation(self.conversation_id, {"model_override": model})
        self._set_header()
        self._emit_activity("ready", f"Model set to {model}")

    def _open_project_menu(self) -> None:
        menu = QMenu(self)
        project = self.ctx.db.get_project(self.project_id) if self.project_id else None
        if project:
            index = project.get("index") or {}
            stats = index.get("stats") or {}
            raw_languages = index.get("languages") or index.get("language_stats") or []
            if isinstance(raw_languages, dict):
                language_values = [str(name) for name in raw_languages.keys()]
            else:
                language_values = [
                    str(item.get("name") if isinstance(item, dict) else item)
                    for item in raw_languages
                ]
            language_names = ", ".join(value for value in language_values[:5] if value)
            frameworks = ", ".join(
                str(item.get("name")) for item in (index.get("frameworks") or [])[:4]
            )
            generated = str(index.get("generated_at") or "")
            indexed = f"Indexed {generated[:16]}" if generated else "Not indexed yet"
            info = [
                str(project["name"]),
                f"{stats.get('total_files', project.get('file_count', 0))} files"
                + (f" · {language_names}" if language_names else ""),
                frameworks or "no frameworks detected",
                indexed,
                str(project.get("root_path")),
            ]
            for line in info:
                action = menu.addAction(_clamp(line, 58))
                action.setEnabled(False)
            menu.addSeparator()
            browse = menu.addAction("Browse files…")
            refresh = menu.addAction("Refresh project index")
            menu.addSeparator()
            detach = menu.addAction("Detach project")
            chosen = menu.exec(
                self.project_button.mapToGlobal(self.project_button.rect().bottomLeft())
            )
            if chosen is browse:
                self.browse_files_requested.emit(self.project_id)
            elif chosen is refresh:
                self.rescan_requested.emit(self.project_id)
            elif chosen is detach:
                self.set_project("")
            return

        attach = menu.addAction("Attach a folder…")
        projects = self.ctx.db.list_projects()
        if projects:
            menu.addSeparator()
            for item in projects[:8]:
                action = menu.addAction(f"Use {item['name']}")
                action.triggered.connect(
                    lambda _=False, pid=str(item["id"]): self.set_project(pid)
                )
        chosen = menu.exec(self.project_button.mapToGlobal(self.project_button.rect().bottomLeft()))
        if chosen is attach:
            self.attach_folder_requested.emit()

    # -- modes and activity ----------------------------------------------

    def apply_mode(self, mode: str, announce: bool = True) -> None:
        selected = str(mode) if str(mode) in MODES else DEFAULT_MODE
        self.composer.set_mode(selected)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply_mode(app, selected)
        else:  # pragma: no cover - only outside a live Qt application
            theme.set_mode(selected)
        self._set_header()
        self.transcript.refresh_markdown()
        if self.conversation_id:
            self.ctx.db.update_conversation(self.conversation_id, {"mode": selected})
        if announce:
            self._emit_activity("ready", f"{MODE_LABELS[selected]} mode")
            self.mode_changed.emit(selected)

    def _mode_from_composer(self, mode: str) -> None:
        self.apply_mode(mode, announce=True)

    def set_workspace_mode(self, mode: str, announce: bool = False) -> None:
        """Compatibility entry point: Chat and Code share one screen."""

        self._workspace_mode = str(mode or "chat")
        self.composer.set_intent("build" if self._workspace_mode == BUILD_MODE else "chat", announce=announce)

    def _workspace_selected(self, mode: str) -> None:
        self.workspace_mode_changed.emit(mode)

    def _emit_activity(self, state: str, detail: str) -> None:
        if state == self._activity_state and detail == getattr(self, "_activity_detail", ""):
            return
        self._activity_state = state
        self._activity_detail = detail
        self.activity_changed.emit(state, detail)

    def _set_stream_activity(self, state: str, detail: str) -> None:
        if self._stream_widget is not None:
            self._stream_widget.set_activity(state, detail)
        self._emit_activity(state, detail)

    # -- conversation lifecycle ------------------------------------------

    def new_chat(self) -> None:
        if self._worker:
            return
        if self._build_worker:
            toast_message(self, "Stop the running build before starting a new chat.")
            return
        self._build_block = None
        self._build_session = None
        self.conversation_id = None
        self.transcript.clear()
        self.transcript.show_transcript([])
        self._set_conversation_view(False)
        self.composer.set_intent("chat")
        self.title_label.setText("New Chat")
        active_provider, model = self.ctx.active_model()
        self.refresh_models(
            str(active_provider["id"]) if active_provider else "", model
        )
        self.refresh_projects("")
        self._set_header()
        self.composer.focus_input()
        self._emit_activity("ready", "New chat")

    def open_conversation(self, conversation_id: str) -> None:
        if self._worker:
            toast_message(self, "Stop the current response before switching chats.")
            return
        if self._build_worker:
            toast_message(self, "Stop the running build before switching chats.")
            return
        conversation = self.ctx.db.get_conversation(conversation_id)
        if not conversation:
            toast_message(self, "That conversation no longer exists.")
            return
        self.conversation_id = conversation_id
        self._build_block = None
        messages = self.ctx.db.list_messages(conversation_id)
        has_build = bool(self.ctx.db.get_build_session(conversation_id)) or (
            str(conversation.get("workspace_mode") or "") == BUILD_MODE
        )
        self.composer.set_intent("build" if has_build else "chat")
        self.transcript.show_transcript(messages)
        self._set_conversation_view(bool(messages))
        self.title_label.setText(_clamp(str(conversation.get("title") or "New chat"), 60))

        mode = str(conversation.get("mode") or "")
        if mode in MODES and mode != self.ctx.task_mode():
            self.apply_mode(mode, announce=True)
        provider_id = str(conversation.get("provider_id") or "")
        override = str(conversation.get("model_override") or "")
        active_provider, active_model = self.ctx.active_model()
        self.refresh_models(
            provider_id or (active_provider["id"] if active_provider else ""),
            override or (active_model if active_provider else ""),
        )
        self.refresh_projects(str(conversation.get("project_id") or ""))
        self._set_header()
        self.composer.clear_attachments()
        self.composer.set_streaming(False)
        self.composer.set_locked(False)
        self._render_stored_build()
        self._emit_activity("ready", "Conversation opened")

    # -- sending ---------------------------------------------------------

    def _current_pair(self) -> tuple[str, str]:
        return self.composer.current_provider_id(), self.composer.current_model().strip()

    def send(self, text: str) -> None:
        if self._worker or self._build_worker:
            return
        if self.composer.build_intent:
            self.start_build_task(text)
            return
        provider_id, model = self._current_pair()
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        if not provider:
            QMessageBox.warning(
                self,
                "No provider connected",
                "Connect an AI provider in Settings → AI Providers before sending a message.",
            )
            self._emit_activity("error", "No provider connected")
            return
        if not model:
            QMessageBox.warning(
                self,
                "No model selected",
                "Choose a model in the composer, or discover models in Settings → Models.",
            )
            self._emit_activity("error", "No model selected")
            return

        project_id = self.project_id
        attachments = self.composer.attachments()
        if not self.conversation_id:
            conversation = self.ctx.db.create_conversation(
                "New chat",
                provider_id=provider_id,
                project_id=project_id or None,
                mode=self.ctx.task_mode(),
            )
            self.conversation_id = str(conversation["id"])
            self.ctx.db.update_conversation(self.conversation_id, {"model_override": model})
            self.conversations_changed.emit()

        self.transcript.add_message(
            {
                "id": "",
                "role": "user",
                "content": text or "(attached files)",
                "meta": {"attachments": attachments},
            }
        )
        self._set_conversation_view(True)
        self.composer.consume_input()
        self.composer.clear_attachments()

        payload = {
            "content": text,
            "attachments": attachments,
            "provider_id": provider_id,
            "model": model,
            "mode": self.ctx.task_mode(),
            "project_id": project_id,
        }
        self._start(payload, provider, model)

    def _start(self, payload: dict[str, Any], provider: dict[str, Any], model: str) -> None:
        if not self.conversation_id:
            return
        self._buffer = ""
        self._pending_error = None
        self._stream_done = False
        self._stream_widget = self.transcript.add_message(
            {
                "id": "",
                "role": "assistant",
                "_streaming": True,
                "content": "",
                "meta": {
                    "provider_name": provider.get("name"),
                    "model": model,
                    "mode": self.ctx.task_mode(),
                },
            }
        )
        self._stream_widget.regenerate_requested.connect(self.regenerate)
        self._stream_widget.retry_requested.connect(self.retry)
        self._set_stream_activity("thinking", "Preparing request…")

        worker = ChatWorker(self.ctx.chat, self.conversation_id, payload, self)
        worker.event.connect(self._on_event)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self.composer.set_streaming(True)
        self._set_header()
        worker.start()

    def _on_event(self, event_type: str, data: dict[str, Any]) -> None:
        if event_type == "delta":
            self._buffer += str(data.get("text") or "")
            if not self._render_timer.isActive():
                self._render_timer.start()
            if self._activity_state not in {"responding", "fixing"}:
                mode = self.ctx.task_mode()
                state = "fixing" if mode in {"manual", "autonomous"} else "responding"
                detail = (
                    "Preparing a reviewable fix"
                    if state == "fixing"
                    else "Writing the report"
                )
                self._set_stream_activity(state, detail)
            return
        if event_type == "meta":
            if self._stream_widget is not None:
                meta = self._stream_widget.meta()
                provider = data.get("provider") or {}
                meta.update(
                    {
                        "provider_name": provider.get("name"),
                        "model": data.get("model"),
                        "mode": data.get("mode"),
                    }
                )
                self._stream_widget.message["meta"] = meta
            name = str((data.get("provider") or {}).get("name") or "provider")
            self._set_stream_activity("thinking", f"Using {name} · {data.get('model') or 'model'}")
            return
        if event_type == "context":
            if self._stream_widget is not None:
                meta = self._stream_widget.meta()
                meta["context_files"] = data.get("files") or []
                self._stream_widget.message["meta"] = meta
                self._stream_widget.set_content(self._buffer, streaming=True)
            count = len(data.get("files") or [])
            self._set_stream_activity(
                "files", "Reading attached files" if count else "No files needed for this request"
            )
            return
        if event_type == "usage":
            if self._stream_widget is not None:
                meta = self._stream_widget.meta()
                meta["usage"] = data
                self._stream_widget.message["meta"] = meta
            return
        if event_type == "error":
            self._pending_error = data
            self._render_timer.stop()
            self._stream_done = True
            partial = str(data.get("partial") or self._buffer)
            if self._stream_widget is not None:
                meta = self._stream_widget.meta()
                meta["error"] = {
                    "message": data.get("message"),
                    "code": data.get("code"),
                    "retryable": data.get("retryable", False),
                }
                self._stream_widget.message["meta"] = meta
                self._stream_widget.finish(partial, meta, error=meta["error"])
                self._stream_widget.set_activity("error", "Request failed")
            self._emit_activity("error", str(data.get("message") or "Request failed"))
            return
        if event_type == "done":
            self._render_timer.stop()
            self._stream_done = True
            if self._stream_widget is not None:
                meta = self._stream_widget.meta()
                meta.update(
                    {
                        "model": data.get("model") or meta.get("model"),
                        "usage": data.get("usage") or meta.get("usage"),
                        "stopped": bool(data.get("stopped")),
                    }
                )
                content = str(data.get("content") or self._buffer)
                if not content and data.get("stopped"):
                    content = "_Generation stopped before any text arrived._"
                self._stream_widget.finish(content, meta)
                state = "stopped" if data.get("stopped") else "success"
                self._stream_widget.set_activity(state, "Stopped" if state == "stopped" else "Complete")
            self._refresh_title()
            self._emit_activity(
                "stopped" if data.get("stopped") else "success",
                "Generation stopped" if data.get("stopped") else "Response complete",
            )

    def _on_worker_failed(self, message: str) -> None:
        self._render_timer.stop()
        self._stream_done = True
        if self._stream_widget is not None:
            error = {"message": message or "The response failed unexpectedly."}
            self._stream_widget.finish(self._buffer, error=error)
            self._stream_widget.set_activity("error", "Request failed")
        self._emit_activity("error", message or "The response failed unexpectedly.")

    def _on_worker_finished(self) -> None:
        self._flush_stream()
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()
        self._stream_widget = None
        self._buffer = ""
        self._stream_done = False
        self.composer.set_streaming(False)
        self.composer.focus_input()
        self._refresh_title()
        self.conversations_changed.emit()
        self._emit_activity("ready", "Ready")

    def _flush_stream(self) -> None:
        if self._stream_widget is None or self._stream_done:
            return
        self._stream_widget.set_content(self._buffer, streaming=True)
        self.transcript.keep_in_view()

    def _refresh_title(self) -> None:
        if not self.conversation_id:
            return
        conversation = self.ctx.db.get_conversation(self.conversation_id)
        if conversation:
            self.title_label.setText(_clamp(str(conversation.get("title") or "New chat"), 60))

    def refresh_title(self) -> None:
        self._refresh_title()

    # -- chat / build intent ----------------------------------------------

    def _intent_changed(self, intent: str) -> None:
        self._set_header()
        if intent == "build":
            if not self.project_id:
                toast_message(self, "Choose a project before starting a build.")
            elif not self._coding_agent():
                toast_message(
                    self, "No coding agent detected. Configure one in Code setup."
                )
            else:
                self._emit_activity("ready", "Build intent · the next message starts a build")
        else:
            self._emit_activity("ready", "Chat intent")

    def _coding_agent(self) -> str:
        """The saved agent for this conversation, or the first detected one."""

        config = self.ctx.build.get(self.conversation_id) if self.conversation_id else None
        saved = str((config or {}).get("coding_agent") or "")
        if saved:
            return saved
        detected = [agent for agent in available_agents() if agent.get("detected")]
        return str(detected[0]["id"]) if detected else ""

    def _build_config_for_chat(self, provider_id: str, model: str) -> dict[str, Any]:
        """Reuse this conversation's build settings, otherwise seed them."""

        existing = (
            self.ctx.build.get(self.conversation_id) if self.conversation_id else None
        ) or {}
        config = {
            "planner_provider_id": provider_id,
            "planner_model": model,
            "coding_agent": str(existing.get("coding_agent") or self._coding_agent()),
            "project_id": self.project_id,
            "generate_reports": bool(existing.get("generate_reports")),
            "report_frequency": str(existing.get("report_frequency") or ""),
            "customize_phases": bool(existing.get("customize_phases")),
            "phase_count": int(existing.get("phase_count") or 0),
        }
        return config

    def start_build_task(self, text: str) -> None:
        """Start a real build in this chat and stream it as a process block."""

        if self._build_worker or self._worker:
            return
        task = str(text or "").strip()
        if not task:
            toast_message(self, "Describe the build task first.")
            return
        provider_id, model = self._current_pair()
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        if not provider:
            QMessageBox.warning(
                self,
                "No provider connected",
                "Connect an AI provider in Settings → AI Providers before starting a build.",
            )
            self._emit_activity("error", "No provider connected")
            return
        if not model:
            QMessageBox.warning(
                self,
                "No model selected",
                "Choose a model in the composer before starting a build.",
            )
            return
        project = self.ctx.db.get_project(self.project_id) if self.project_id else None
        if not project:
            QMessageBox.warning(
                self,
                "Project required for a build",
                "Builds change real files, so they need an attached project. Attach a folder, "
                "then start the build again.",
            )
            self.open_page_requested.emit("projects")
            return
        agent_id = self._coding_agent()
        if not agent_id:
            QMessageBox.information(
                self,
                "Coding agent required",
                "Builds run through a coding agent. Open Code setup, configure an "
                "agent, then return to this chat.",
            )
            self.open_page_requested.emit("build")
            return

        if not self.conversation_id:
            conversation = self.ctx.db.create_conversation(
                _clamp(task, 48),
                provider_id=provider_id,
                project_id=self.project_id or None,
                mode=self.ctx.task_mode(),
            )
            self.conversation_id = str(conversation["id"])
            self.ctx.db.update_conversation(
                self.conversation_id, {"model_override": model}
            )
            self.conversations_changed.emit()
        try:
            self.ctx.build.save(
                self.conversation_id, self._build_config_for_chat(provider_id, model)
            )
        except Exception as exc:
            QMessageBox.warning(self, "Build cannot start", str(exc))
            self._emit_activity("error", str(exc))
            return

        attachments = self.composer.attachments()
        message = self.ctx.db.add_message(
            self.conversation_id,
            "user",
            task,
            meta={"kind": "build_task", "attachments": attachments},
        )
        self.transcript.add_message(message)
        self.composer.consume_input()
        self.composer.clear_attachments()
        self._refresh_title()

        engine = self.ctx.build_engine()
        probe = getattr(engine, "preflight", None)
        if callable(probe):
            self._begin_build_preflight(engine)
            return
        self._continue_build_start(engine)

    def _begin_build_preflight(self, engine) -> None:  # noqa: ANN001 - engine protocol
        if not self.conversation_id or self._build_preflight_task is not None:
            return
        probe = getattr(engine, "preflight", None)
        if not callable(probe):
            self._continue_build_start(engine)
            return
        self.composer.set_locked(True)
        self._emit_activity("thinking", "Checking provider and MCP connections")
        task = AsyncTask(lambda: probe(str(self.conversation_id or "")), self)
        task.finished_ok.connect(
            lambda result, active=engine: self._on_build_preflight_result(result, active)
        )
        task.failed.connect(
            lambda message, active=engine: self._on_build_preflight_result(
                {"status": "failed", "message": str(message), "checks": []}, active
            )
        )
        task.finished.connect(self._clear_build_preflight_task)
        self._build_preflight_task = task
        task.start()

    def _clear_build_preflight_task(self) -> None:
        task = self._build_preflight_task
        self._build_preflight_task = None
        if task is not None:
            task.deleteLater()

    def _on_build_preflight_result(self, result: dict[str, Any] | None, engine) -> None:  # noqa: ANN001
        result = dict(result or {})
        status = str(result.get("status") or "failed").lower()
        detail = str(result.get("message") or "")
        self._build_last_preflight = result
        if status in {"blocked", "failed"}:
            self.composer.set_locked(False)
            self._emit_activity("error", detail or "Build blocked by a failed connection check")
            self._show_build_preflight_dialog(result)
            return
        if status == "warning":
            toast_message(self, detail or "Build can start with warnings.")
        self._continue_build_start(engine)

    def _show_build_preflight_dialog(self, result: dict[str, Any]) -> None:
        message = str(result.get("message") or "Execution is blocked.")
        missing = list(result.get("missing") or [])
        if missing:
            message += "\n\nRequired: " + "; ".join(missing[:5])
        box = QMessageBox(self)
        box.setWindowTitle("Build blocked")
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
                self.open_page_requested.emit("build")

    def _continue_build_start(self, engine) -> None:  # noqa: ANN001 - engine protocol
        if not self.conversation_id:
            return
        existing = self.ctx.db.get_build_session(self.conversation_id)
        session = existing["state"] if existing else None
        if session is None or build_status.is_final(session):
            try:
                session = engine.create_session(self.conversation_id)
            except BuildEngineError as exc:
                self.composer.set_locked(False)
                QMessageBox.warning(self, "Build cannot start", str(exc))
                self._emit_activity("error", str(exc))
                return
        record = getattr(engine, "record_preflight", None)
        if callable(record) and self._build_last_preflight:
            record(self.conversation_id, self._build_last_preflight)
            session = self._load_build_session() or session
        self._show_build_block(session)
        self._start_build_worker(engine)

    def _show_build_block(self, session: dict[str, Any] | None) -> BuildProcessBlock:
        self._build_session = session
        block = BuildProcessBlock(self.conversation_id or "", session)
        block.pause_requested.connect(self._pause_build)
        block.resume_requested.connect(self._resume_build)
        block.stop_requested.connect(self._stop_build)
        block.retry_requested.connect(self._retry_build_phase)
        block.details_requested.connect(lambda: self.build_session_opened.emit(self.conversation_id or ""))
        block.open_requested.connect(self._open_build_workspace)
        block.set_running(False)
        self.transcript.add_block(block)
        self._set_conversation_view(True)
        self._build_block = block
        self._set_header()
        return block

    def _open_build_workspace(self) -> None:
        if self.conversation_id and self._build_session:
            self.build_session_opened.emit(self.conversation_id)
            return
        self.open_page_requested.emit("build")

    def _start_build_worker(self, engine=None) -> None:
        if not self.conversation_id or self._build_worker is not None:
            return
        engine = engine or self.ctx.build_engine()
        worker = BuildWorker(engine, self.conversation_id, self)
        worker.event.connect(self._on_build_event)
        worker.failed.connect(self._on_build_failed)
        worker.completed.connect(self._on_build_completed)
        worker.finished.connect(self._on_build_finished)
        self._build_worker = worker
        self._build_last_event = time.monotonic()
        if self._build_block is not None:
            self._build_block.set_running(True)
            self._build_block.set_stale(False)
        self.composer.set_locked(True)
        self._build_watchdog.start()
        self._emit_activity("thinking", "Build started")
        worker.start()

    def _load_build_session(self) -> dict[str, Any] | None:
        row = self.ctx.db.get_build_session(self.conversation_id) if self.conversation_id else None
        self._build_session = row["state"] if row else None
        return self._build_session

    def _on_build_event(self, kind: str, data: dict[str, Any]) -> None:
        self._build_last_event = time.monotonic()
        if self._build_block is not None:
            self._build_block.apply_event(kind, data)
        session = self._load_build_session()
        if self._build_block is not None and session is not None:
            self._build_block.set_session(session)
            self._build_block.set_running(True)
        if kind == "status":
            status = str(data.get("status") or "")
            state = "thinking" if status in build_status.ACTIVE_STATUSES else build_status.tone(session)
            self._emit_activity(state, str(data.get("detail") or build_status.status_label(status)))
        elif kind == "activity":
            status = str(data.get("status") or "")
            state = "error" if status in {"error", "blocked", "failed"} else "thinking"
            detail = str(data.get("message") or data.get("action") or "Build activity")
            files = list(data.get("files") or [])
            if files:
                detail += " · " + ", ".join(str(item) for item in files[:3])
            self._emit_activity(state, detail[:240])
        elif kind == "phase":
            self._emit_activity(
                "files" if data.get("status") == "running" else "thinking",
                f"Phase {data.get('index')}/{data.get('total')}: {data.get('name')} ({data.get('status')})",
            )
        elif kind == "verification" and data.get("final"):
            self._emit_activity(
                "success" if data.get("ok") else "error",
                f"Final status: {build_status.status_label(str(data.get('status') or ''))}",
            )
        elif kind == "error":
            self._emit_activity("error", str(data.get("message") or "Build error")[:160])
        elif kind == "done":
            self._emit_activity(
                "stopped" if str(data.get("status")) in {"stopped", "paused"} else "success",
                f"Build {build_status.status_label(str(data.get('status') or '')).lower()}",
            )
        self._set_header()

    def _on_build_completed(self, status: str) -> None:
        if status:
            toast_message(self, f"Build {build_status.status_label(status).lower()}.")

    def _on_build_failed(self, message: str) -> None:
        """A crashed worker must leave a final, readable session state."""

        detail = message or "The build worker stopped unexpectedly."
        try:
            self.ctx.build_engine().fail_session(
                self.conversation_id or "", detail
            )
        except Exception:
            pass
        session = self._load_build_session()
        if self._build_block is not None:
            self._build_block.set_running(False)
            self._build_block.set_stale(False)
            if session is not None:
                self._build_block.set_session(session)
            self._build_block.push_line("error", detail)
        self._emit_activity("error", detail[:160])
        toast_message(self, detail)

    def _on_build_finished(self) -> None:
        worker = self._build_worker
        self._build_worker = None
        self._build_watchdog.stop()
        if worker is not None:
            worker.deleteLater()
        session = self._load_build_session()
        if session is not None and build_status.is_active(session):
            # The worker ended without reporting a final status: settle the
            # session so the block and the Build page can never keep spinning.
            try:
                self.ctx.build_engine().fail_session(
                    self.conversation_id or "",
                    "The build worker stopped before reporting a final status. "
                    "Resume from the last verified checkpoint.",
                )
            except Exception:
                pass
            session = self._load_build_session()
        if self._build_block is not None:
            self._build_block.set_running(False)
            if session is not None:
                self._build_block.set_session(session)
                self._build_block.set_stale(build_status.is_stale(session))
        self.composer.set_locked(False)
        self.composer.focus_input()
        self._set_header()
        self.conversations_changed.emit()
        status = str((session or {}).get("status") or "")
        if status in {"paused", "stopped"}:
            self._emit_activity("stopped", "Build " + build_status.status_label(status).lower())
        elif status:
            self._emit_activity("ready", "Build " + build_status.status_label(status).lower())
        else:
            self._emit_activity("ready", "Ready")

    def _check_build_watchdog(self) -> None:
        """Never leave a build showing as running with no worker behind it."""

        worker = self._build_worker
        if worker is None:
            self._build_watchdog.stop()
            return
        if not worker.isRunning():
            self._on_build_finished()
            return
        limit = max(60, self.ctx.setting_int("build_watchdog_seconds", 1800))
        if time.monotonic() - self._build_last_event > limit:
            worker.stop()
            message = (
                f"The build produced no events for {limit // 60} minutes and was stopped. "
                "Its progress is preserved; resume from the last verified checkpoint."
            )
            self._on_build_failed(message)
            worker.wait(5000)

    def _pause_build(self) -> None:
        if self._build_worker is not None:
            self._build_worker.pause()
            if self._build_block is not None:
                self._build_block.push_line("warn", "Pause requested · stops after the current safe step")
            self._emit_activity("thinking", "Pausing after the current step")

    def _resume_build(self) -> None:
        if self._build_worker is not None or self._build_preflight_task is not None or not self.conversation_id:
            return
        engine = self.ctx.build_engine()
        if callable(getattr(engine, "preflight", None)):
            self._begin_build_preflight(engine)
            return
        self._start_build_worker(engine)

    def _stop_build(self) -> None:
        if self._build_worker is not None:
            self._build_worker.stop()
            if self._build_block is not None:
                self._build_block.push_line("warn", "Stop requested")
            self._emit_activity("stopped", "Stopping the build")

    def _retry_build_phase(self) -> None:
        if self._build_worker is not None or self._build_preflight_task is not None or not self.conversation_id:
            return
        try:
            self.ctx.build_engine().reset_phase(self.conversation_id)
        except BuildEngineError as exc:
            toast_message(self, str(exc))
            return
        engine = self.ctx.build_engine()
        if callable(getattr(engine, "preflight", None)):
            self._begin_build_preflight(engine)
            return
        self._start_build_worker(engine)

    def _render_stored_build(self) -> None:
        """Reopen a conversation's build as a process block in the transcript."""

        session = self._load_build_session()
        if session is None:
            return
        block = self._show_build_block(session)
        block.set_stale(build_status.is_stale(session))
        block.set_running(False)
        self._set_header()

    # -- stop / regenerate / retry / edit --------------------------------

    def stop(self) -> None:
        if self._worker:
            self._worker.stop()
            self.composer.stop_button.setEnabled(False)
            self._emit_activity("stopped", "Stopping generation…")

    def _start_over(self, keep_until_seq: int, payload: dict[str, Any]) -> None:
        if not self.conversation_id:
            toast_message(self, "There is nothing to regenerate yet.")
            return
        if self._worker or self._build_worker:
            return
        messages = [
            message
            for message in self.ctx.db.list_messages(self.conversation_id)
            if int(message["seq"]) <= keep_until_seq
        ]
        self.transcript.show_transcript(messages)
        self._set_conversation_view(bool(messages))
        provider_id, model = self._current_pair()
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        if not provider or not model:
            QMessageBox.warning(self, "Provider or model missing", "Select a provider and model first.")
            return
        payload.setdefault("provider_id", provider_id)
        payload.setdefault("model", model)
        payload.setdefault("mode", self.ctx.task_mode())
        payload.setdefault("project_id", self.project_id)
        self._start(payload, provider, model)

    def regenerate(self, _message_id: str = "") -> None:
        if not self.conversation_id or self._worker:
            return
        messages = self.ctx.db.list_messages(self.conversation_id)
        last_user = next((m for m in reversed(messages) if m["role"] == "user"), None)
        if not last_user:
            toast_message(self, "There is no user message to regenerate.")
            return
        self._start_over(int(last_user["seq"]), {"regenerate": True})

    def retry(self, _message_id: str = "") -> None:
        self.regenerate(_message_id)

    def edit_message(self, message_id: str, content: str) -> None:
        if not self.conversation_id or self._worker:
            return
        message = self.ctx.db.get_message(message_id)
        if not message:
            toast_message(self, "That message no longer exists.")
            return
        self.ctx.db.update_message(message_id, content=content)
        self._start_over(
            int(message["seq"]),
            {"edit_message_id": message_id, "content": content},
        )

    # -- welcome suggestions ---------------------------------------------

    def _suggestion(self, kind: str) -> None:
        if kind in {"bugs", "explain"} and not self.project_id:
            toast_message(self, "Attach a project so RepoPilot can read the code.")
            self.open_page_requested.emit("projects")
            return
        prompts = {
            "bugs": (
                "Review the attached project for bugs. Point to concrete files and lines, "
                "explain why each issue is a defect, and suggest a fix."
            ),
            "explain": (
                "Explain this codebase: its architecture, main modules, data flow, and the "
                "files I should read first. Be concrete."
            ),
            "feature": (
                "Help me build a feature. Ask what I want to add, then inspect the attached "
                "code and propose a small implementation plan."
            ),
        }
        prompt = prompts.get(kind)
        if prompt:
            self.send(prompt)

    # -- attachments -----------------------------------------------------

    def attach_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach files to this message")
        added = 0
        for path in paths:
            try:
                attachment = read_attachment(path)
            except AttachmentError as exc:
                QMessageBox.warning(self, "Attachment skipped", str(exc))
                continue
            self.composer.add_attachment(attachment)
            added += 1
        if added:
            toast_message(self, f"Attached {added} file{'s' if added != 1 else ''}.")

    def attach_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Attach a project folder")
        if path:
            self.folder_scan_requested.emit(path)

    # -- model discovery -------------------------------------------------

    def refresh_models_async(self) -> None:
        """Discover models for the active provider from its models endpoint."""

        provider_id = self.composer.current_provider_id()
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        if not provider:
            toast_message(self, "Select a connected provider first.")
            return
        if not provider.get("enabled"):
            toast_message(self, "Enable the provider in Settings → AI Providers first.")
            return
        try:
            key = self.ctx.secrets.get_key(provider_id)
        except Exception as exc:
            toast_message(self, str(exc))
            return
        if not key and not key_is_optional(provider):
            toast_message(self, "Add an API key for this provider first.")
            return
        self.composer.refresh_models_button.setEnabled(False)
        self._emit_activity("thinking", f"Discovering models for {provider['name']}…")
        task = AsyncTask(lambda: discover_models(self.ctx, provider_id), self)
        task.finished_ok.connect(lambda models: self._models_ready(models, provider_id))
        task.failed.connect(self._models_failed)
        task.finished.connect(task.deleteLater)
        self._model_task = task
        task.start()

    def _models_ready(self, models: list[dict[str, Any]], provider_id: str) -> None:
        self.composer.refresh_models_button.setEnabled(True)
        current_model = self.composer.current_model().strip()
        # A custom model id is never dropped just because discovery returned a list.
        choices = provider_model_choices(self.ctx, provider_id, current_model)
        if not current_model:
            provider = self.ctx.db.get_provider(provider_id)
            current_model = str((provider or {}).get("config", {}).get("default_model") or "")
            if not current_model and choices:
                current_model = choices[0]
        self.composer.set_models(choices, current_model)
        if provider_id == self.composer.current_provider_id() and current_model:
            self.ctx.set_active_model(provider_id, current_model)
            if self.conversation_id:
                self.ctx.db.update_conversation(
                    self.conversation_id,
                    {"provider_id": provider_id, "model_override": current_model},
                )
        self._set_header()
        toast_message(self, f"Discovered {len(models)} models for {provider_id}.")
        self._emit_activity("success", f"Discovered {len(models)} models")

    def _models_failed(self, message: str) -> None:
        self.composer.refresh_models_button.setEnabled(True)
        toast_message(self, f"Model discovery failed: {message}")
        self._emit_activity("error", "Model discovery failed")

    # -- housekeeping ----------------------------------------------------

    def shutdown(self) -> None:
        if self._build_worker:
            self._build_watchdog.stop()
            self._build_worker.stop()
            self._build_worker.wait(8000)
            self._build_worker = None
        if self._worker:
            self._worker.stop()
            self._worker.wait(4000)
