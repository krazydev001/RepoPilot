"""Chat page: quiet header, transcript and the streaming lifecycle."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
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

from repopilot.providers.registry import key_is_optional

from . import theme
from .attachments import AttachmentError, read_attachment
from .chat_view import ChatView, MessageWidget
from .chat_worker import ChatWorker
from .composer import Composer
from .context import AppContext
from .icons import icon
from .models import cached_models, discover_models
from .widgets import icon_button, muted, toast_message
from .workers import AsyncTask


def _clamp(text: str, limit: int = 34) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


class ChatPage(QWidget):
    conversations_changed = Signal()
    open_page_requested = Signal(str)
    folder_scan_requested = Signal(str)
    attach_folder_requested = Signal()
    browse_files_requested = Signal(str)
    review_requested = Signal(str)
    testing_requested = Signal(str)
    rescan_requested = Signal(str)
    manage_agents_requested = Signal()
    rename_requested = Signal()
    delete_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.conversation_id: str | None = None
        self.project_id = ""
        self._worker: ChatWorker | None = None
        self._stream_widget: MessageWidget | None = None
        self._buffer = ""
        self._pending_error: dict[str, Any] | None = None
        self._stream_done = False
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
        header_layout.setContentsMargins(24, 10, 18, 10)
        header_layout.setSpacing(8)

        title_column = QVBoxLayout()
        title_column.setSpacing(1)
        self.title_label = QPushButton("New chat")
        self.title_label.setFlat(True)
        self.title_label.setCursor(Qt.CursorShape.ArrowCursor)
        self.title_label.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0;"
            " text-align: left; font-size: 12pt; font-weight: 600; }"
        )
        self.title_label.setEnabled(True)
        self.title_label.clicked.connect(self._open_conversation_menu)
        title_column.addWidget(self.title_label)
        self.meta_label = muted("No agent selected", wrap=False)
        self.meta_label.setStyleSheet("font-size: 8pt; color: #6E6E76;")
        title_column.addWidget(self.meta_label)
        header_layout.addLayout(title_column, 1)

        self.project_button = QPushButton("No project")
        self.project_button.setProperty("variant", "ghost")
        self.project_button.setIcon(icon("folder", theme.MUTED, 15))
        self.project_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.project_button.setMaximumWidth(240)
        self.project_button.setToolTip("Project context")
        self.project_button.clicked.connect(self._open_project_menu)
        header_layout.addWidget(self.project_button)

        self.agent_button = QPushButton("No agent")
        self.agent_button.setProperty("variant", "ghost")
        self.agent_button.setIcon(icon("bot", theme.MUTED, 15))
        self.agent_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.agent_button.setMaximumWidth(320)
        self.agent_button.setToolTip("Agent and model")
        self.agent_button.clicked.connect(self._open_agent_menu)
        header_layout.addWidget(self.agent_button)

        self.more_button = icon_button("more", "Conversation options")
        self.more_button.clicked.connect(self._open_more_menu)
        header_layout.addWidget(self.more_button)

        layout.addWidget(header)

        self.transcript = ChatView(self)
        self.transcript.regenerate_requested.connect(self.regenerate)
        self.transcript.retry_requested.connect(self.retry)
        self.transcript.edit_requested.connect(self.edit_message)
        self.transcript.open_page_requested.connect(self.open_page_requested)
        self.transcript.suggestion_requested.connect(self._suggestion)
        layout.addWidget(self.transcript, 1)

        composer_holder = QWidget()
        composer_holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        holder_layout = QHBoxLayout(composer_holder)
        holder_layout.setContentsMargins(24, 4, 24, 16)
        holder_layout.setSpacing(0)
        holder_layout.addStretch(1)
        self.composer = Composer(self)
        self.composer.setMaximumWidth(880)
        self.composer.setMinimumWidth(320)
        self.composer.send_requested.connect(self.send)
        self.composer.stop_requested.connect(self.stop)
        self.composer.attach_files_requested.connect(self.attach_files)
        self.composer.attach_folder_requested.connect(self.attach_folder)
        self.composer.agent_changed.connect(self._agent_changed)
        self.composer.model_changed.connect(self._model_changed)
        self.composer.refresh_models_requested.connect(self.refresh_models)
        holder_layout.addWidget(self.composer, 4)
        holder_layout.addStretch(1)
        layout.addWidget(composer_holder, 0)

        self.refresh_agents()
        self.refresh_projects()

    # -- data loading ----------------------------------------------------

    def refresh_agents(self, preferred: str = "") -> None:
        agents = self.ctx.enabled_agents()
        current = preferred or self.composer.current_agent_id()
        if not current:
            current = (
                (self.ctx.db.get_conversation(self.conversation_id) or {}).get("agent_id")
                if self.conversation_id
                else ""
            ) or self.ctx.db.get_setting("default_agent_id", "")
        if not current and agents:
            current = str(agents[0]["id"])
        self.composer.set_agents(agents, current)
        if current:
            self._agent_changed(current)
        else:
            self._set_header(None, "")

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

    def _set_header(self, agent: dict[str, Any] | None, model: str) -> None:
        conversation = (
            self.ctx.db.get_conversation(self.conversation_id) if self.conversation_id else None
        )
        if conversation:
            self.title_label.setText(_clamp(str(conversation.get("title") or "New chat"), 60))
        else:
            self.title_label.setText("New chat")
        if not agent:
            self.meta_label.setText("No agent selected · open Settings → Agents")
            self.agent_button.setText("No agent")
            return
        provider = self.ctx.db.get_provider(agent.get("provider_id") or "")
        provider_name = str((provider or {}).get("name") or "no provider")
        connected = bool((provider or {}).get("enabled"))
        status = "connected" if connected else "disconnected"
        model = model or "no model"
        self.meta_label.setText(f"{provider_name} · {status}")
        self.agent_button.setText(_clamp(f"{agent.get('name')} · {model}", 36))
        self.agent_button.setToolTip(
            f"{agent.get('name')}\n{provider_name} · {model}\n{status}"
        )

    # -- header menus ----------------------------------------------------

    def _open_conversation_menu(self) -> None:
        if not self.conversation_id:
            return
        menu = QMenu(self)
        rename_action = menu.addAction("Rename conversation")
        delete_action = menu.addAction("Delete conversation")
        chosen = menu.exec(
            self.title_label.mapToGlobal(self.title_label.rect().bottomLeft())
        )
        if chosen is rename_action:
            self.rename_requested.emit()
        elif chosen is delete_action:
            self.delete_requested.emit()

    def _open_more_menu(self) -> None:
        menu = QMenu(self)
        rename_action = menu.addAction("Rename conversation")
        delete_action = menu.addAction("Delete conversation")
        rename_action.setEnabled(bool(self.conversation_id))
        delete_action.setEnabled(bool(self.conversation_id))
        menu.addSeparator()
        agents_action = menu.addAction("Manage agents…")
        chosen = menu.exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))
        if chosen is rename_action:
            self.rename_requested.emit()
        elif chosen is delete_action:
            self.delete_requested.emit()
        elif chosen is agents_action:
            self.manage_agents_requested.emit()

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
        chosen = menu.exec(
            self.project_button.mapToGlobal(self.project_button.rect().bottomLeft())
        )
        if chosen is attach:
            self.attach_folder_requested.emit()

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

    def _open_agent_menu(self) -> None:
        menu = QMenu(self)
        agents = self.ctx.db.list_agents()
        current_id = self.composer.current_agent_id()
        for agent in agents:
            provider = self.ctx.db.get_provider(agent.get("provider_id") or "")
            model = str(agent.get("model") or "no model")
            status = self._provider_status(provider)
            label = (
                f"{agent.get('name')} · {provider['name'] if provider else 'no provider'}"
                f" · {model} · {status}"
            )
            action = menu.addAction(_clamp(label, 62))
            action.setCheckable(True)
            action.setChecked(str(agent.get("id")) == current_id)
            if not agent.get("enabled"):
                action.setEnabled(False)
                action.setText(action.text() + " (off)")
            action.triggered.connect(
                lambda _=False, aid=str(agent["id"]): self._choose_agent(aid)
            )
        menu.addSeparator()
        models_menu = menu.addMenu("Model")
        agent = self.ctx.db.get_agent(current_id) if current_id else None
        model_ids: list[str] = []
        if agent:
            model_ids = [
                str(item.get("id"))
                for item in cached_models(self.ctx, str(agent.get("provider_id") or ""))
                if item.get("id")
            ]
            if agent.get("model") and agent["model"] not in model_ids:
                model_ids.insert(0, str(agent["model"]))
        for model in model_ids[:30]:
            action = models_menu.addAction(model)
            action.setCheckable(True)
            action.setChecked(model == self.composer.current_model())
            action.triggered.connect(lambda _=False, m=model: self._choose_model(m))
        if not model_ids:
            empty = models_menu.addAction("No models discovered yet")
            empty.setEnabled(False)
        models_menu.addSeparator()
        custom = models_menu.addAction("Custom model…")
        custom.triggered.connect(self._choose_custom_model)
        menu.addSeparator()
        manage = menu.addAction("Manage agents…")
        chosen = menu.exec(
            self.agent_button.mapToGlobal(self.agent_button.rect().bottomLeft())
        )
        if chosen is manage:
            self.manage_agents_requested.emit()

    def _choose_agent(self, agent_id: str) -> None:
        if agent_id == self.composer.current_agent_id():
            return
        self.composer.set_agent_id(agent_id)
        self._agent_changed(agent_id)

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

    # -- conversation lifecycle ------------------------------------------

    def new_chat(self) -> None:
        if self._worker:
            return
        self.conversation_id = None
        self.transcript.clear()
        self.transcript.show_transcript([])
        self.title_label.setText("New chat")
        self.refresh_agents()
        self.refresh_projects("")
        self._set_header(
            self.ctx.db.get_agent(self.composer.current_agent_id()),
            self.composer.current_model(),
        )
        self.composer.focus_input()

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

        agent_id = str(conversation.get("agent_id") or "") or self.ctx.db.get_setting(
            "default_agent_id", ""
        )
        self.composer.set_agent_id(agent_id)
        agent = self.ctx.db.get_agent(agent_id)
        override = str(conversation.get("model_override") or "")
        self._populate_models(agent, override)
        self.refresh_projects(str(conversation.get("project_id") or ""))
        self._set_header(agent, self.composer.current_model())
        self.composer.clear_attachments()
        self.composer.set_streaming(False)

    def _agent_changed(self, agent_id: str) -> None:
        agent = self.ctx.db.get_agent(agent_id)
        if not agent:
            return
        conversation = (
            self.ctx.db.get_conversation(self.conversation_id) if self.conversation_id else None
        )
        if self.conversation_id and conversation and conversation.get("agent_id") != agent_id:
            self.ctx.db.update_conversation(self.conversation_id, {"agent_id": agent_id})
        override = ""
        if conversation and conversation.get("agent_id") == agent_id:
            override = str(conversation.get("model_override") or "")
        self._populate_models(agent, override)
        self._set_header(agent, self.composer.current_model())

    def _populate_models(self, agent: dict[str, Any] | None, override: str = "") -> None:
        if not agent:
            self.composer.set_models([], "")
            return
        provider_id = str(agent.get("provider_id") or "")
        discovered = [str(item.get("id")) for item in cached_models(self.ctx, provider_id)]
        models: list[str] = []
        for value in discovered + [str(agent.get("model") or ""), override]:
            if value and value not in models:
                models.append(value)
        current = override or str(agent.get("model") or "") or (models[0] if models else "")
        self.composer.set_models(models, current)

    def _model_changed(self, model: str) -> None:
        if self.conversation_id:
            self.ctx.db.update_conversation(self.conversation_id, {"model_override": model})
        agent = self.ctx.db.get_agent(self.composer.current_agent_id())
        self._set_header(agent, model)

    # -- sending ---------------------------------------------------------

    def send(self, text: str) -> None:
        if self._worker:
            return
        agent_id = self.composer.current_agent_id()
        agent = self.ctx.db.get_agent(agent_id) if agent_id else None
        if not agent:
            QMessageBox.warning(
                self,
                "No agent selected",
                "Create or enable an agent in Settings → Agents before sending a message.",
            )
            return
        model = self.composer.current_model()
        if not model:
            QMessageBox.warning(
                self,
                "No model selected",
                "Choose a model in the composer, or discover models in Settings → AI Providers.",
            )
            return
        project_id = self.project_id
        attachments = self.composer.attachments()

        if not self.conversation_id:
            conversation = self.ctx.db.create_conversation(
                "New chat", agent_id=agent_id, project_id=project_id or None
            )
            self.conversation_id = str(conversation["id"])
            if model:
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
            "agent_id": agent_id,
            "model": model,
            "project_id": project_id,
        }
        self._start(payload, agent, model)

    def _start(self, payload: dict[str, Any], agent: dict[str, Any], model: str) -> None:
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
                "meta": {"agent_name": agent.get("name"), "model": model},
            }
        )
        self._stream_widget.regenerate_requested.connect(self.regenerate)
        self._stream_widget.retry_requested.connect(self.retry)

        worker = ChatWorker(self.ctx.chat, self.conversation_id, payload, self)
        worker.event.connect(self._on_event)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self.composer.set_streaming(True)
        self._set_header(agent, model)
        worker.start()

    def _on_event(self, event_type: str, data: dict[str, Any]) -> None:
        if event_type == "delta":
            self._buffer += str(data.get("text") or "")
            if not self._render_timer.isActive():
                self._render_timer.start()
            return
        if event_type == "meta":
            if self._stream_widget is not None:
                agent = data.get("agent") or {}
                meta = self._stream_widget.meta()
                meta.update(
                    {"agent_name": agent.get("name"), "model": data.get("model")}
                )
                self._stream_widget.message["meta"] = meta
            return
        if event_type == "context":
            if self._stream_widget is not None:
                meta = self._stream_widget.meta()
                meta["context_files"] = data.get("files") or []
                self._stream_widget.message["meta"] = meta
                self._stream_widget.set_content(self._buffer, streaming=True)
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
            self._refresh_title()

    def _on_worker_failed(self, message: str) -> None:
        self._render_timer.stop()
        self._stream_done = True
        if self._stream_widget is not None:
            error = {"message": message or "The response failed unexpectedly."}
            self._stream_widget.finish(self._buffer, error=error)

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
            toast_message(self, "Stopping generation…")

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
        agent = self.ctx.db.get_agent(self.composer.current_agent_id())
        model = self.composer.current_model()
        if not agent or not model:
            QMessageBox.warning(self, "Agent or model missing", "Select an agent and model first.")
            return
        payload.setdefault("agent_id", str(agent["id"]))
        payload.setdefault("model", model)
        payload.setdefault("project_id", self.project_id)
        self._start(payload, agent, model)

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

    # -- models ----------------------------------------------------------

    def refresh_models(self) -> None:
        agent = self.ctx.db.get_agent(self.composer.current_agent_id())
        if not agent or not agent.get("provider_id"):
            toast_message(self, "Select an agent with a provider first.")
            return
        provider_id = str(agent["provider_id"])
        provider = self.ctx.db.get_provider(provider_id)
        if not provider:
            toast_message(self, "That provider no longer exists.")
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

    def _models_failed(self, message: str) -> None:
        self.composer.refresh_models_button.setEnabled(True)
        QMessageBox.warning(self, "Model discovery failed", message)

    # -- housekeeping ----------------------------------------------------

    def shutdown(self) -> None:
        if self._worker:
            self._worker.stop()
            self._worker.wait(4000)
