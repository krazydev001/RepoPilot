"""Chat page: quiet header, transcript and the real streaming lifecycle."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from repopilot.defaults import (
    DEFAULT_MODE,
    MODE_DESCRIPTIONS,
    MODE_LABELS,
    MODES,
)
from repopilot.providers.registry import key_is_optional

from . import theme
from .attachments import AttachmentError, read_attachment
from .chat_view import ChatView, MessageWidget
from .chat_worker import ChatWorker
from .composer import Composer
from .context import AppContext
from .icons import icon
from .models import cached_models, discover_models
from .widgets import muted, toast_message
from .workers import AsyncTask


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
    review_requested = Signal(str)
    testing_requested = Signal(str)
    rescan_requested = Signal(str)
    rename_requested = Signal()
    delete_requested = Signal()
    mode_changed = Signal(str)
    activity_changed = Signal(str, str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._glow = str(ctx.setting("background_glow", "true")).strip().lower() != "false"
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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget()
        header.setObjectName("ChatHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(28, 16, 22, 14)
        header_layout.setSpacing(10)

        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        self.title_label = QPushButton("New Chat")
        self.title_label.setFlat(True)
        self.title_label.setCursor(Qt.CursorShape.ArrowCursor)
        self.title_label.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0;"
            f" text-align: left; font-size: 13pt; font-weight: 600; color: {theme.TEXT}; }}"
        )
        self.title_label.setEnabled(True)
        self.title_label.clicked.connect(self._open_conversation_menu)
        title_column.addWidget(self.title_label)
        self.meta_label = muted("Review proposed changes", wrap=False)
        self.meta_label.setStyleSheet(f"font-size: 9pt; color: {theme.MUTED};")
        title_column.addWidget(self.meta_label)
        header_layout.addLayout(title_column, 1)

        self.project_button = QPushButton("No project")
        self.project_button.setProperty("variant", "ghost")
        self.project_button.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 6px 8px;"
            f" color: {theme.MUTED}; font-size: 9pt; }}"
            f"QPushButton:hover {{ color: {theme.TEXT}; }}"
        )
        self.project_button.setIcon(icon("folder", theme.MUTED, 15))
        self.project_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.project_button.setMaximumWidth(240)
        self.project_button.setToolTip("Project context")
        self.project_button.clicked.connect(self._open_project_menu)
        header_layout.addWidget(self.project_button)

        self.model_button = QPushButton("No provider")
        self.model_button.setProperty("variant", "ghost")
        self.model_button.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 6px 8px;"
            f" color: {theme.accent()}; font-size: 9pt; }}"
            f"QPushButton:hover {{ color: {theme.TEXT}; }}"
        )
        self.model_button.setIcon(icon("layers", theme.accent(), 15))
        self.model_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.model_button.setMaximumWidth(330)
        self.model_button.setToolTip("Active provider and model")
        self.model_button.clicked.connect(self._open_model_menu)
        header_layout.addWidget(self.model_button)

        layout.addWidget(header)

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
        holder_layout.setContentsMargins(32, 4, 32, 58)
        holder_layout.setSpacing(0)
        holder_layout.addStretch(1)
        self.composer = Composer(self)
        self.composer.setMaximumWidth(720)
        self.composer.setMinimumWidth(320)
        self.composer.send_requested.connect(self.send)
        self.composer.stop_requested.connect(self.stop)
        self.composer.attach_files_requested.connect(self.attach_files)
        self.composer.attach_folder_requested.connect(self.attach_folder)
        self.composer.provider_changed.connect(self._provider_changed)
        self.composer.model_changed.connect(self._model_changed)
        self.composer.mode_changed.connect(self._mode_from_composer)
        self.composer.refresh_models_requested.connect(self.refresh_models_async)
        holder_layout.addWidget(self.composer, 4)
        holder_layout.addStretch(1)
        layout.addWidget(composer_holder, 0)

        self.refresh_models()
        self.refresh_projects()
        self.apply_mode(self.ctx.task_mode(), announce=False)
        self._emit_activity("ready", "Ready")

    # -- backdrop ---------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        """Near-black canvas with an optional soft violet glow."""

        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.BACKGROUND))
        if self._glow:
            glow = QRadialGradient(
                QPointF(self.width() * 0.62, -60), max(self.width(), 900) * 0.9
            )
            glow.setColorAt(0.0, QColor(124, 92, 246, 30))
            glow.setColorAt(0.55, QColor(124, 92, 246, 8))
            glow.setColorAt(1.0, QColor(theme.BACKGROUND))
            painter.fillRect(self.rect(), glow)
            hero = QRadialGradient(
                QPointF(self.width() * 0.5, self.height() * 0.34),
                max(320, self.width() * 0.34),
            )
            hero.setColorAt(0.0, QColor(109, 74, 255, 22))
            hero.setColorAt(1.0, QColor(theme.BACKGROUND))
            painter.fillRect(self.rect(), hero)
        painter.end()

    def refresh_appearance(self) -> None:
        """Re-read appearance settings that are painted rather than styled."""

        self._glow = str(self.ctx.setting("background_glow", "true")).strip().lower() != "false"
        self.update()

    def refresh_theme(self) -> None:
        """Re-colour header labels, icons and the composer after a palette change."""

        self.title_label.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0;"
            f" text-align: left; font-size: 13pt; font-weight: 600; color: {theme.TEXT}; }}"
        )
        self.meta_label.setStyleSheet(f"font-size: 9pt; color: {theme.MUTED};")
        self.project_button.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 6px 8px;"
            f" color: {theme.MUTED}; font-size: 9pt; }}"
            f"QPushButton:hover {{ color: {theme.TEXT}; }}"
        )
        self.project_button.setIcon(icon("folder", theme.MUTED, 15))
        self.model_button.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 6px 8px;"
            f" color: {theme.accent()}; font-size: 9pt; }}"
            f"QPushButton:hover {{ color: {theme.TEXT}; }}"
        )
        self.model_button.setIcon(icon("layers", theme.accent(), 15))
        composer = getattr(self, "composer", None)
        if composer is not None:
            composer.refresh_theme()
        self.transcript.refresh_theme()
        self.update()

    # -- data loading ----------------------------------------------------

    def _models_for(self, provider_id: str, override: str = "") -> list[str]:
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        models: list[str] = []
        values = [
            *[str(item.get("id")) for item in cached_models(self.ctx, provider_id) if item.get("id")],
            str((provider.get("config") or {}).get("default_model") or "") if provider else "",
            str(override or ""),
        ]
        for value in values:
            if value and value not in models:
                models.append(value)
        return models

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
            text = _clamp(f"Project: {project['name']}", 28)
            self.project_button.setText(text)
            self.project_button.setToolTip(
                f"{project['name']}\n{project.get('file_count', 0)} files\n{project.get('root_path')}"
            )
        else:
            self.project_button.setText("No project")
            self.project_button.setToolTip("Attach a project for code-aware answers")

    def set_project(self, project_id: str) -> None:
        self.refresh_projects(project_id)
        if self.conversation_id:
            self.ctx.db.update_conversation(
                self.conversation_id, {"project_id": self.project_id or None}
            )

    def _provider_status(self, provider: dict[str, Any] | None) -> str:
        if not provider:
            return "no provider"
        if not provider.get("enabled"):
            return "disconnected"
        try:
            if provider.get("config", {}).get("key_optional") or key_is_optional(provider):
                return "connected"
            return "connected" if self.ctx.secrets.has_key(str(provider["id"])) else "key required"
        except Exception:
            return "key status unknown"

    def _set_header(self) -> None:
        conversation = (
            self.ctx.db.get_conversation(self.conversation_id) if self.conversation_id else None
        )
        self.title_label.setText(_clamp(str((conversation or {}).get("title") or "New Chat"), 60))
        mode = self.ctx.task_mode()
        self.meta_label.setText(
            f"{MODE_LABELS.get(mode, MODE_LABELS[DEFAULT_MODE])} · {MODE_SHORT.get(mode, MODE_SHORT[DEFAULT_MODE])}"
        )
        provider_id = self.composer.current_provider_id()
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        model = self.composer.current_model()
        if not provider:
            self.model_button.setText("No provider")
            self.model_button.setToolTip("Connect a provider in Settings → AI Providers")
            return
        status = self._provider_status(provider)
        self.model_button.setText(_clamp(f"{provider['name']} · {model or 'no model'}", 42))
        self.model_button.setToolTip(
            f"Provider: {provider['name']}\nModel: {model or 'none'}\nStatus: {status}\n"
            f"Mode: {MODE_LABELS.get(mode, mode)}"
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
        menu = QMenu(self)
        current_provider = self.composer.current_provider_id()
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
            review = menu.addAction("Review project")
            tests = menu.addAction("Test project")
            refresh = menu.addAction("Refresh project index")
            menu.addSeparator()
            detach = menu.addAction("Detach project")
            chosen = menu.exec(
                self.project_button.mapToGlobal(self.project_button.rect().bottomLeft())
            )
            if chosen is browse:
                self.browse_files_requested.emit(self.project_id)
            elif chosen is review:
                self.review_requested.emit(self.project_id)
            elif chosen is tests:
                self.testing_requested.emit(self.project_id)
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
        self.conversation_id = None
        self.transcript.clear()
        self.transcript.show_transcript([])
        self.title_label.setText("New chat")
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
        conversation = self.ctx.db.get_conversation(conversation_id)
        if not conversation:
            toast_message(self, "That conversation no longer exists.")
            return
        self.conversation_id = conversation_id
        messages = self.ctx.db.list_messages(conversation_id)
        self.transcript.show_transcript(messages)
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
        self._emit_activity("ready", "Conversation opened")

    # -- sending ---------------------------------------------------------

    def _current_pair(self) -> tuple[str, str]:
        return self.composer.current_provider_id(), self.composer.current_model().strip()

    def send(self, text: str) -> None:
        if self._worker:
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
        if self._worker:
            return
        messages = [
            message
            for message in self.ctx.db.list_messages(self.conversation_id)
            if int(message["seq"]) <= keep_until_seq
        ]
        self.transcript.show_transcript(messages)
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
        if kind in {"review", "tests"} and not self.project_id:
            toast_message(self, "Attach a project first — it takes one click in Projects.")
            self.open_page_requested.emit("projects")
            return
        if kind == "review" and self.project_id:
            self.review_requested.emit(self.project_id)
            return
        if kind == "tests" and self.project_id:
            self.testing_requested.emit(self.project_id)
            return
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
        self.send(prompts.get(kind, kind))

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
        current_model = self.composer.current_model()
        ids = [str(item.get("id")) for item in models if item.get("id")]
        self.composer.set_models(ids, current_model)
        toast_message(self, f"Discovered {len(models)} models for {provider_id}.")
        self._emit_activity("success", f"Discovered {len(models)} models")

    def _models_failed(self, message: str) -> None:
        self.composer.refresh_models_button.setEnabled(True)
        QMessageBox.warning(self, "Model discovery failed", message)
        self._emit_activity("error", "Model discovery failed")

    # -- housekeeping ----------------------------------------------------

    def shutdown(self) -> None:
        if self._worker:
            self._worker.stop()
            self._worker.wait(4000)
