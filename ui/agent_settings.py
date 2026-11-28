"""Connected agents: create, edit, duplicate, disable and delete."""

from __future__ import annotations


from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from repopilot.agents.manager import TOOL_OPTIONS, duplicate_agent
from repopilot.defaults import AGENT_TYPES

from .context import AppContext
from .dialogs.agent_dialog import AgentDialog
from .widgets import (
    badge,
    card,
    confirm,
    danger_button,
    divider,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)


class AgentSettingsPage(QWidget):
    agents_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        head = QHBoxLayout()
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title_column.addWidget(label("Connected agents", "title"))
        title_column.addWidget(
            muted(
                "Agents combine a provider, a model, a system prompt, tools and permissions. "
                "Providers and models stay separate so one connection can back many agents.",
                wrap=True,
            )
        )
        head.addLayout(title_column, 1)
        self.new_button = primary_button("New agent")
        self.new_button.clicked.connect(self.create_agent)
        head.addWidget(self.new_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)
        left_layout.addWidget(section("Agents"))
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMaximumWidth(280)
        self.list.currentRowChanged.connect(self._show_agent)
        left_layout.addWidget(self.list, 1)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        detail = card()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(18, 16, 18, 18)
        detail_layout.setSpacing(10)

        header = QHBoxLayout()
        self.name_label = label("Select an agent", "subtitle")
        header.addWidget(self.name_label)
        self.type_badge = badge("")
        header.addWidget(self.type_badge)
        self.status_badge = badge("")
        header.addWidget(self.status_badge)
        header.addStretch(1)
        detail_layout.addLayout(header)

        self.connection_label = muted("")
        detail_layout.addWidget(self.connection_label)
        self.description_label = muted("")
        detail_layout.addWidget(self.description_label)

        detail_layout.addWidget(divider())
        detail_layout.addWidget(section("System instructions"))
        self.prompt_view = QPlainTextEdit()
        self.prompt_view.setReadOnly(True)
        self.prompt_view.setMinimumHeight(96)
        self.prompt_view.setMaximumHeight(130)
        detail_layout.addWidget(self.prompt_view)

        detail_layout.addWidget(divider())
        self.tools_label = muted("")
        detail_layout.addWidget(self.tools_label)
        self.permissions_label = muted("")
        detail_layout.addWidget(self.permissions_label)
        self.limits_label = muted("")
        detail_layout.addWidget(self.limits_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.edit_button = primary_button("Edit")
        self.edit_button.clicked.connect(self.edit_agent)
        actions.addWidget(self.edit_button)
        self.duplicate_button = ghost_button("Duplicate")
        self.duplicate_button.clicked.connect(self.duplicate)
        actions.addWidget(self.duplicate_button)
        self.toggle_button = ghost_button("Disable")
        self.toggle_button.clicked.connect(self.toggle_enabled)
        actions.addWidget(self.toggle_button)
        actions.addStretch(1)
        self.delete_button = danger_button("Delete")
        self.delete_button.clicked.connect(self.delete_agent)
        actions.addWidget(self.delete_button)
        detail_layout.addLayout(actions)

        right_layout.addWidget(detail)
        right_layout.addStretch(1)
        splitter.addWidget(right)
        splitter.setSizes([220, 560])
        splitter.setStretchFactor(1, 1)

        self.error_label = QLabel()
        self.error_label.setProperty("role", "error")
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        self.reload()

    # -- state -----------------------------------------------------------

    def reload(self, select: str = "") -> None:
        current = select or self.current_id()
        self.list.blockSignals(True)
        self.list.clear()
        agents = self.ctx.db.list_agents()
        for agent in agents:
            provider = self.ctx.db.get_provider(agent.get("provider_id") or "")
            suffix = "" if agent.get("enabled") else " · off"
            item = QListWidgetItem(f"{agent['name']}{suffix}")
            item.setToolTip(
                f"{agent['name']}\n"
                f"{provider['name'] if provider else 'No provider'} · {agent.get('model') or 'no model'}"
            )
            item.setData(Qt.ItemDataRole.UserRole, agent["id"])
            self.list.addItem(item)
            if current and agent["id"] == current:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        if self.list.currentRow() < 0 and self.list.count():
            self.list.setCurrentRow(0)
        if not agents:
            self._show_agent(-1)

    def current_id(self) -> str:
        item = self.list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else ""

    def _show_agent(self, _row: int) -> None:
        agent = self.ctx.db.get_agent(self.current_id()) if self.current_id() else None
        has_agent = agent is not None
        for widget in (
            self.edit_button,
            self.duplicate_button,
            self.toggle_button,
            self.delete_button,
        ):
            widget.setEnabled(has_agent)
        if not agent:
            self.name_label.setText("No agent selected")
            self.type_badge.setText("")
            self.status_badge.setText("")
            self.connection_label.setText("")
            self.description_label.setText("")
            self.prompt_view.setPlainText("")
            self.tools_label.setText("")
            self.permissions_label.setText("")
            self.limits_label.setText("")
            return

        provider = self.ctx.db.get_provider(agent.get("provider_id") or "")
        self.name_label.setText(str(agent["name"]))
        self.type_badge.setText(AGENT_TYPES.get(str(agent.get("agent_type")), "Agent"))
        self.status_badge.setText("enabled" if agent.get("enabled") else "disabled")
        connection = (
            f"{provider['name']} · {agent.get('model') or 'no model'}"
            if provider
            else "No provider configured"
        )
        if provider and not provider.get("enabled"):
            connection += " · provider disconnected"
        self.connection_label.setText(connection)
        self.description_label.setText(str(agent.get("description") or "No description."))
        self.prompt_view.setPlainText(
            str(agent.get("system_prompt") or "No extra system instructions.")
        )
        tools = [TOOL_OPTIONS.get(key, key) for key in (agent.get("tools") or [])]
        self.tools_label.setText("Tools: " + (", ".join(tools) or "none"))
        permissions = agent.get("permissions") or {}
        allowed = [key for key, value in permissions.items() if value]
        self.permissions_label.setText(
            "Permissions: " + (", ".join(allowed) if allowed else "read-only chat")
        )
        temperature = agent.get("temperature")
        self.limits_label.setText(
            f"Temperature: {temperature if temperature is not None else 'default'} · "
            f"Max tokens: {agent.get('max_tokens') or 'default'}"
        )
        self.toggle_button.setText("Disable" if agent.get("enabled") else "Enable")

    # -- actions ---------------------------------------------------------

    def create_agent(self) -> None:
        dialog = AgentDialog(self.ctx, None, self)
        if dialog.exec() and dialog.result():
            self.reload()
            self.agents_changed.emit()
            toast_message(self, "Agent created.")

    def edit_agent(self) -> None:
        agent = self.ctx.db.get_agent(self.current_id()) if self.current_id() else None
        if not agent:
            return
        dialog = AgentDialog(self.ctx, agent, self)
        if dialog.exec():
            self.reload(str(agent["id"]))
            self.agents_changed.emit()
            toast_message(self, "Agent saved.")

    def duplicate(self) -> None:
        agent_id = self.current_id()
        if not agent_id:
            return
        try:
            copy = duplicate_agent(self.ctx.db, agent_id)
        except Exception as exc:
            QMessageBox.critical(self, "Could not duplicate the agent", str(exc))
            return
        self.reload(str(copy["id"]))
        self.agents_changed.emit()
        toast_message(self, f"Created “{copy['name']}”.")

    def toggle_enabled(self) -> None:
        agent = self.ctx.db.get_agent(self.current_id()) if self.current_id() else None
        if not agent:
            return
        enabled = not bool(agent.get("enabled"))
        self.ctx.db.update_agent(str(agent["id"]), {"enabled": enabled})
        self.reload(str(agent["id"]))
        self.agents_changed.emit()
        toast_message(self, f"{agent['name']} {'enabled' if enabled else 'disabled'}.")

    def delete_agent(self) -> None:
        agent = self.ctx.db.get_agent(self.current_id()) if self.current_id() else None
        if not agent:
            return
        if not confirm(
            self,
            "Delete agent",
            f"Delete “{agent['name']}”? Conversations keep their history, but the agent "
            "configuration is removed permanently.",
            "Delete",
            danger=True,
        ):
            return
        self.ctx.db.delete_agent(str(agent["id"]))
        self.reload()
        self.agents_changed.emit()
        toast_message(self, "Agent deleted.")
