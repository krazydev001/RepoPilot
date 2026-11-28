"""Main window: sidebar, page stack and cross-page coordination."""

from __future__ import annotations

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from repopilot.config import APP_NAME

from .agent_settings import AgentSettingsPage
from .chat_page import ChatPage
from .context import AppContext
from .file_browser import FileBrowserDialog
from .project_panel import ProjectPanel
from .settings_window import SettingsWindow
from .sidebar import Sidebar
from .theme import app_icon
from .tool_pages import ProjectToolPage
from .widgets import confirm, toast_message


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.setMinimumSize(980, 640)
        self.resize(1400, 900)
        self.settings_window: SettingsWindow | None = None

        central = QWidget()
        central.setObjectName("Root")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = Sidebar()
        layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.chat_page = ChatPage(ctx)
        self.projects_page = ProjectPanel(ctx)
        self.review_page = ProjectToolPage(
            ctx,
            "reviews",
            "Code Reviews",
            "Find concrete bugs, security gaps and risky patterns. Findings are saved locally "
            "and can be exported as a Markdown report.",
        )
        self.testing_page = ProjectToolPage(
            ctx,
            "testing",
            "Testing",
            "Detect, approve and run project tests locally. Nothing executes without your "
            "confirmation.",
        )
        self.agents_page = AgentSettingsPage(ctx)

        for page in (
            self.chat_page,
            self.projects_page,
            self.review_page,
            self.testing_page,
            self.agents_page,
        ):
            self.stack.addWidget(page)
        self._pages = {
            "chat": self.chat_page,
            "projects": self.projects_page,
            "reviews": self.review_page,
            "testing": self.testing_page,
            "agents": self.agents_page,
        }

        self._connect()
        self.statusBar().showMessage("Ready")
        self._restore_geometry()

        collapsed = self.ctx.setting("sidebar_collapsed", "false") == "true"
        self.sidebar.set_collapsed(collapsed)
        self.sidebar.collapse_toggled.connect(self._sidebar_toggled)
        self._update_providers()

        self.refresh_conversations()
        conversations = self.ctx.db.list_conversations()
        if conversations:
            self.chat_page.open_conversation(str(conversations[0]["id"]))
        else:
            self.chat_page.new_chat()
        self.sidebar.set_active_nav("chat")

    # -- wiring -----------------------------------------------------------

    def _connect(self) -> None:
        self.sidebar.new_chat_requested.connect(self.new_chat)
        self.sidebar.conversation_selected.connect(self.open_conversation)
        self.sidebar.conversation_deleted.connect(self.delete_conversation)
        self.sidebar.conversation_renamed.connect(self.rename_conversation)
        self.sidebar.nav_requested.connect(self.show_page)
        self.sidebar.settings_requested.connect(lambda: self.open_settings("general"))
        self.sidebar.providers_requested.connect(lambda: self.open_settings("providers"))

        self.chat_page.conversations_changed.connect(self.refresh_conversations)
        self.chat_page.open_page_requested.connect(self.show_page)
        self.chat_page.folder_scan_requested.connect(self.attach_folder_path)
        self.chat_page.attach_folder_requested.connect(self.attach_folder)
        self.chat_page.browse_files_requested.connect(self.browse_files)
        self.chat_page.review_requested.connect(self.open_review)
        self.chat_page.testing_requested.connect(self.open_testing)
        self.chat_page.rescan_requested.connect(self.rescan_project)
        self.chat_page.manage_agents_requested.connect(lambda: self.show_page("agents"))
        self.chat_page.rename_requested.connect(self.rename_current_conversation)
        self.chat_page.delete_requested.connect(self.delete_current_conversation)

        self.projects_page.project_added.connect(self._project_added)
        self.projects_page.projects_changed.connect(self._projects_changed)
        self.agents_page.agents_changed.connect(self._agents_changed)

        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_chat)
        QShortcut(QKeySequence("Ctrl+1"), self, activated=lambda: self.show_page("chat"))
        QShortcut(QKeySequence("Ctrl+2"), self, activated=lambda: self.show_page("projects"))
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.sidebar.search_button.click)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.open_settings("general"))

    # -- navigation -------------------------------------------------------

    def show_page(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        self.sidebar.set_active_nav(key)
        if key == "projects":
            self.projects_page.refresh_projects()
        elif key == "reviews":
            self.review_page.refresh_projects()
        elif key == "testing":
            self.testing_page.refresh_projects()
        elif key == "agents":
            self.agents_page.reload()
        elif key == "chat":
            self.refresh_conversations()
            self.chat_page.composer.focus_input()

    def new_chat(self) -> None:
        self.stack.setCurrentWidget(self.chat_page)
        self.sidebar.set_active_nav("chat")
        self.chat_page.new_chat()
        self.refresh_conversations()
        self.statusBar().showMessage("New chat", 2500)

    def open_conversation(self, conversation_id: str) -> None:
        self.stack.setCurrentWidget(self.chat_page)
        self.sidebar.set_active_nav("chat")
        self.chat_page.open_conversation(conversation_id)
        self.sidebar.set_active_conversation(conversation_id)

    # -- settings ---------------------------------------------------------

    def open_settings(self, category: str = "general") -> None:
        if self.settings_window is None:
            window = SettingsWindow(self.ctx, self)
            window.providers_changed.connect(self._providers_changed)
            window.agents_changed.connect(self._agents_changed)
            window.settings_changed.connect(self._settings_changed)
            window.appearance_changed.connect(self._appearance_changed)
            window.projects_changed.connect(self._projects_changed_from_settings)
            window.open_git_requested.connect(self._open_git)
            self.settings_window = window
        self.settings_window.show_category(category)
        self.settings_window.show()
        self.settings_window.raise_()
        self.settings_window.activateWindow()

    # -- conversations ----------------------------------------------------

    def rename_current_conversation(self) -> None:
        conversation_id = self.chat_page.conversation_id
        if not conversation_id:
            return
        conversation = self.ctx.db.get_conversation(conversation_id)
        current = str((conversation or {}).get("title") or "New chat")
        title, accepted = QInputDialog.getText(
            self, "Rename conversation", "Title", text=current
        )
        if accepted and title.strip() and title.strip() != current:
            self.rename_conversation(conversation_id, title.strip())

    def delete_current_conversation(self) -> None:
        conversation_id = self.chat_page.conversation_id
        if not conversation_id:
            return
        if not confirm(
            self,
            "Delete conversation",
            "Delete this conversation and all of its messages?",
            "Delete",
            danger=True,
        ):
            return
        self.delete_conversation(conversation_id)

    def rename_conversation(self, conversation_id: str, title: str) -> None:
        self.ctx.db.update_conversation(conversation_id, {"title": title})
        if self.chat_page.conversation_id == conversation_id:
            self.chat_page.refresh_title()
        self.refresh_conversations()
        self.statusBar().showMessage("Conversation renamed", 2500)

    def delete_conversation(self, conversation_id: str) -> None:
        if self.chat_page.conversation_id == conversation_id and self.chat_page._worker:
            toast_message(self, "Stop the current response before deleting this chat.")
            return
        self.ctx.db.delete_conversation(conversation_id)
        if self.chat_page.conversation_id == conversation_id:
            self.chat_page.new_chat()
        self.refresh_conversations()
        self.statusBar().showMessage("Conversation deleted", 3000)

    def refresh_conversations(self) -> None:
        conversations = self.ctx.db.list_conversations()[:200]
        self.sidebar.set_conversations(conversations, self.chat_page.conversation_id or "")

    # -- projects ---------------------------------------------------------

    def attach_folder(self) -> None:
        self.show_page("projects")
        self.projects_page.attach_folder()

    def attach_folder_path(self, path: str) -> None:
        self.show_page("projects")
        self.projects_page.attach_folder_path(path)

    def browse_files(self, project_id: str) -> None:
        project = self.ctx.db.get_project(project_id)
        if project:
            FileBrowserDialog(project, self).exec()

    def rescan_project(self, project_id: str) -> None:
        self.show_page("projects")
        self.projects_page.rescan_project(project_id)

    def open_review(self, project_id: str) -> None:
        self.show_page("reviews")
        self.review_page.set_project(project_id)
        self.sidebar.set_active_nav("reviews")

    def open_testing(self, project_id: str) -> None:
        self.show_page("testing")
        self.testing_page.set_project(project_id)
        self.sidebar.set_active_nav("testing")

    def _open_git(self, project_id: str) -> None:
        if self.settings_window is not None:
            self.settings_window.hide()
        self.show_page("projects")
        self.projects_page.tabs.setCurrentWidget(self.projects_page.git_tab)
        project = self.ctx.db.get_project(project_id)
        if project:
            self.projects_page.git_tab.set_project(project)

    def _project_added(self, project_id: str) -> None:
        self.chat_page.refresh_projects(project_id)
        self.chat_page.set_project(project_id)
        self.review_page.refresh_projects(project_id)
        self.review_page.set_project(project_id)
        self.testing_page.refresh_projects(project_id)
        self.testing_page.set_project(project_id)
        self.statusBar().showMessage("Project indexed", 3500)

    def _projects_changed(self) -> None:
        self._refresh_project_views()
        self._refresh_settings_projects()

    def _projects_changed_from_settings(self) -> None:
        self._refresh_project_views()
        if not self.projects_page._scan_task:
            self.projects_page.refresh_projects()
        self._update_providers()

    def _refresh_project_views(self) -> None:
        self.chat_page.refresh_projects()
        self.review_page.refresh_projects()
        self.testing_page.refresh_projects()
        if self.settings_window is not None:
            self.settings_window.git_page.reload_projects()

    def _refresh_settings_projects(self) -> None:
        if self.settings_window is not None:
            self.settings_window.projects_page.reload()
            self.settings_window.git_page.reload_projects()
            self.settings_window.mcp_page.reload()

    # -- providers and agents ---------------------------------------------

    def _agents_changed(self) -> None:
        self.chat_page.refresh_agents()
        self.review_page.refresh_agents()
        self.testing_page.refresh_agents()
        self.agents_page.reload()
        if self.settings_window is not None:
            self.settings_window.agents_page.reload()

    def _providers_changed(self) -> None:
        self.chat_page.refresh_agents()
        self.review_page.refresh_agents()
        self.testing_page.refresh_agents()
        self._update_providers()

    def _settings_changed(self) -> None:
        self.chat_page.refresh_agents()
        self.review_page.refresh_agents()
        self.testing_page.refresh_agents()

    def _update_providers(self) -> None:
        providers = self.ctx.db.list_providers()
        enabled = [provider for provider in providers if provider.get("enabled")]
        self.sidebar.set_providers(len(enabled), len(providers))

    def _appearance_changed(self) -> None:
        if self.chat_page._worker is not None:
            return
        if self.chat_page.conversation_id:
            self.chat_page.open_conversation(self.chat_page.conversation_id)
        else:
            self.chat_page.new_chat()

    # -- window state -----------------------------------------------------

    def _sidebar_toggled(self, collapsed: bool) -> None:
        self.ctx.db.set_settings(
            {"sidebar_collapsed": "true" if collapsed else "false"}
        )

    def _restore_geometry(self) -> None:
        encoded = self.ctx.db.get_setting("window_geometry", "")
        if not encoded:
            return
        try:
            geometry = QByteArray.fromBase64(encoded.encode("ascii"))
            if not geometry.isEmpty():
                self.restoreGeometry(geometry)
        except Exception:
            return

    def closeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        try:
            if self.chat_page._worker:
                self.chat_page.shutdown()
            self.projects_page.shutdown()
            self.review_page.shutdown()
            self.testing_page.shutdown()
            if self.settings_window is not None:
                self.settings_window.mcp_page.shutdown()
            self.ctx.mcp.stop()
            if self.settings_window is not None:
                self.settings_window.close()
            encoded = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self.ctx.db.set_settings({"window_geometry": encoded})
        except Exception:
            pass
        super().closeEvent(event)
