"""Main window: sidebar, page stack and cross-page coordination."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QWidget,
)

from repopilot.build import BUILD_MODE, CHAT_MODE, WORKSPACE_MODES
from repopilot.config import APP_NAME

from . import effects, motion, theme
from .build_config_dialog import BuildConfigDialog
from .build_page import BuildPage
from .chat_page import ChatPage
from .context import AppContext
from .file_browser import FileBrowserDialog
from .icon_rail import IconRail
from .project_details import ProjectDetailsPage
from .project_panel import ProjectPanel
from .settings_window import SettingsWindow
from .setup_page import SetupPage
from .sidebar import Sidebar
from .system_info import format_system_info, gather_system_info
from .terminal_page import TerminalPage
from .widgets import confirm, toast_message


class MCPAutostartWorker(QThread):
    """Start the loopback MCP server without blocking the first paint."""

    done = Signal(bool, str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

    def run(self) -> None:
        try:
            ok, message = self.ctx.mcp.autostart()
        except Exception as exc:  # pragma: no cover - defensive startup
            ok, message = False, f"MCP autostart failed: {exc}"
        self.done.emit(ok, message)


class PanelBackdrop(QWidget):
    """Dimmed layer behind centred in-window panels such as Settings."""

    clicked = Signal()

    def mousePressEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        self.clicked.emit()
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        motion.apply_preferences(
            animations=ctx.setting("animations", "true").strip().lower() != "false",
            intensity_value=ctx.setting("animation_intensity", "balanced"),
            reduce_motion=ctx.setting("reduce_motion", "false").strip().lower() == "true",
        )
        effects.set_ambient_enabled(
            ctx.setting(
                "ambient_effects", ctx.setting("background_glow", "true")
            ).strip().lower()
            != "false"
        )
        theme.set_dynamic_accents(
            ctx.setting("dynamic_accents", "true").strip().lower() != "false"
        )
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.app_icon())
        self.setMinimumSize(900, 600)
        self.resize(1440, 920)
        self.settings_window: SettingsWindow | None = None
        self._mcp_autostart: MCPAutostartWorker | None = None
        self._build_config_dialog: BuildConfigDialog | None = None
        self._workspace_mode = CHAT_MODE

        central = QWidget()
        central.setObjectName("Root")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Dimmed layer used by in-window panels (Settings) so they open in the
        # middle of the workspace instead of as a separate top-level window.
        self._panel_backdrop = PanelBackdrop(central)
        self._panel_backdrop.setObjectName("PanelBackdrop")
        self._panel_backdrop.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True
        )
        self._panel_backdrop.hide()
        self._panel_backdrop.clicked.connect(self._close_settings_panel)

        # Persistent left taskbar: navigation, projects and chat history.
        # The legacy icon rail remains as a hidden compatibility object; the
        # full sidebar is the actual left navigation surface.
        self.icon_rail = IconRail()
        self.icon_rail.hide()
        self.sidebar = Sidebar()
        self.stack = QStackedWidget()
        self.shell = self.stack
        # Setup sits in front of the workspace until a provider is usable. The
        # page stack below keeps its own navigation so opening setup never
        # disturbs the chat, project or terminal that was already there.
        self.setup_page = SetupPage(ctx)
        self.root_stack = QStackedWidget()
        self.root_stack.setObjectName("RootStack")
        self.root_stack.addWidget(self.setup_page)
        self.root_stack.addWidget(self.stack)
        self.root_stack.setCurrentWidget(self.stack)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.root_stack)
        # The sidebar is part of the workspace only: the setup screen should be
        # a quiet, full-width first-run page without the left taskbar.
        self.root_stack.currentChanged.connect(self._sync_sidebar_visibility)
        self.setCentralWidget(central)

        self.chat_page = ChatPage(ctx)
        self.build_page = BuildPage(ctx)
        self.terminal_page = TerminalPage(ctx)
        self.projects_page = ProjectPanel(ctx)
        self.project_details = ProjectDetailsPage(ctx)

        # Builds run inline in chat; there is no separate Build workspace to
        # navigate to. The page object remains only as a hidden backend for the
        # build configuration dialog.
        self.build_page.hide()
        for page in (
            self.chat_page,
            self.terminal_page,
            self.projects_page,
            self.project_details,
        ):
            self.stack.addWidget(page)
        self._pages = {
            "chat": self.chat_page,
            "terminal": self.terminal_page,
            "projects": self.projects_page,
            "project": self.project_details,
        }

        self._connect()
        # The reference design has no status strip; feedback is surfaced in the
        # sidebar activity pill instead, so keep the status bar out of the way.
        self.statusBar().setVisible(False)
        self.statusBar().showMessage("Ready")
        self._restore_geometry()

        collapsed = self.ctx.setting("sidebar_collapsed", "false") == "true"
        self.sidebar.set_collapsed(collapsed)
        self.sidebar.collapse_toggled.connect(self._sidebar_toggled)
        self._update_providers()

        self.refresh_conversations()
        conversations = self.ctx.db.list_conversations()
        stored_mode = self.ctx.setting("workspace_mode", CHAT_MODE)
        self._set_workspace_mode(stored_mode, show=False)
        preferred = [
            conversation
            for conversation in conversations
            if str(conversation.get("workspace_mode") or CHAT_MODE) == self._workspace_mode
        ]
        candidates = preferred or conversations
        if candidates:
            self.open_conversation(str(candidates[0]["id"]))
        else:
            self.new_chat()
        self.chat_page.apply_mode(self.ctx.task_mode(), announce=False)
        self._sync_project_status()
        QTimer.singleShot(0, self._start_mcp_autostart)

    # -- wiring -----------------------------------------------------------

    def _connect(self) -> None:
        self.icon_rail.nav_requested.connect(self._rail_nav)
        self.icon_rail.new_chat_requested.connect(self.new_chat)
        self.icon_rail.settings_requested.connect(lambda: self.open_settings("general"))
        self.icon_rail.theme_toggled.connect(self.toggle_theme)
        self.icon_rail.collapse_toggled.connect(self._toggle_sidebar)

        self.sidebar.new_chat_requested.connect(self.new_chat)
        self.sidebar.new_build_requested.connect(self.new_build)
        self.sidebar.new_project_requested.connect(self.new_project)
        self.sidebar.project_opened.connect(self.open_project)
        self.sidebar.conversation_selected.connect(self.open_conversation)
        self.sidebar.conversation_deleted.connect(self.delete_conversation)
        self.sidebar.conversation_renamed.connect(self.rename_conversation)
        self.sidebar.nav_requested.connect(self.show_page)
        self.sidebar.settings_requested.connect(lambda: self.open_settings("general"))
        self.sidebar.mcp_requested.connect(lambda: self.open_settings("mcp"))
        self.sidebar.pc_info_requested.connect(self.show_pc_info)
        self.sidebar.providers_requested.connect(lambda: self.open_settings("providers"))
        self.sidebar.project_requested.connect(lambda: self.show_page("projects"))
        self.sidebar.theme_toggled.connect(self.toggle_theme)

        self.chat_page.conversations_changed.connect(self.refresh_conversations)
        self.chat_page.open_page_requested.connect(self.show_page)
        self.chat_page.settings_requested.connect(self.open_settings)
        self.chat_page.folder_scan_requested.connect(self.attach_folder_path)
        self.chat_page.attach_folder_requested.connect(self.attach_folder)
        self.chat_page.browse_files_requested.connect(self.browse_files)
        self.chat_page.rescan_requested.connect(self.rescan_project)
        self.chat_page.rename_requested.connect(self.rename_current_conversation)
        self.chat_page.delete_requested.connect(self.delete_current_conversation)
        self.chat_page.mode_changed.connect(self._mode_changed)
        self.chat_page.workspace_mode_changed.connect(self._workspace_mode_changed)
        self.chat_page.activity_changed.connect(self._activity_changed)
        self.chat_page.build_session_opened.connect(self._open_build_session)
        self.chat_page.build_config_requested.connect(self.open_build_config)
        self.chat_page.setup_requested.connect(self.show_setup)

        self.setup_page.finished.connect(self._setup_finished)
        self.setup_page.skipped.connect(self._setup_skipped)
        self.setup_page.settings_requested.connect(
            lambda: self.open_settings("providers")
        )

        self.terminal_page.activity_changed.connect(self._activity_changed)

        self.build_page.conversations_changed.connect(self.refresh_conversations)
        self.build_page.open_page_requested.connect(self.show_page)
        self.build_page.settings_requested.connect(self.open_settings)
        self.build_page.workspace_mode_changed.connect(self._workspace_mode_changed)
        self.build_page.configure_requested.connect(self.open_build_config)
        self.build_page.create_project_requested.connect(self._create_project_for_build)
        self.build_page.new_build_requested.connect(self.new_build)
        self.build_page.activity_changed.connect(self._activity_changed)

        self.projects_page.project_added.connect(self._project_added)
        self.projects_page.projects_changed.connect(self._projects_changed)
        self.projects_page.project_open_requested.connect(self.open_project)
        self.projects_page.back_requested.connect(lambda: self.show_page("chat"))
        self.terminal_page.back_requested.connect(lambda: self.show_page("chat"))
        self.project_details.chat_requested.connect(self.start_chat_for_project)
        self.project_details.build_requested.connect(self.start_build_for_project)
        self.project_details.project_removed.connect(self._project_removed)
        self.project_details.projects_changed.connect(self._projects_changed)
        self.project_details.back_requested.connect(lambda: self.show_page("projects"))

        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_chat)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=self.new_build)
        QShortcut(QKeySequence("Ctrl+1"), self, activated=lambda: self.show_page("chat"))
        QShortcut(QKeySequence("Ctrl+2"), self, activated=self.new_build)
        QShortcut(QKeySequence("Ctrl+3"), self, activated=lambda: self.show_page("projects"))
        QShortcut(QKeySequence("Ctrl+4"), self, activated=lambda: self.show_page("terminal"))
        QShortcut(QKeySequence("Ctrl+`"), self, activated=lambda: self.show_page("terminal"))
        QShortcut(QKeySequence("Escape"), self, activated=lambda: self.show_page("chat"))
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.chat_page._open_tools_menu)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.open_settings("general"))

    def toggle_theme(self) -> None:
        """Switch between the light and dark appearance and restyle live windows."""

        mode = theme.toggle_theme_mode()
        self.ctx.db.set_settings({"theme_mode": mode})
        app = QApplication.instance()
        if app is not None:
            theme.apply_theme(
                app,
                self.ctx.setting("accent", theme.ACCENT),
                self.ctx.setting_int("font_size", 10),
            )
            theme.refresh_widgets()
        self.chat_page.refresh_appearance()
        self.setup_page.refresh_theme()
        self.build_page.refresh_theme()
        self.icon_rail.refresh_theme()
        theme.apply_native_title_bar(self)
        if self.settings_window is not None:
            theme.apply_native_title_bar(self.settings_window)
        toast_message(self, "Light appearance on." if theme.is_light() else "Dark appearance on.")

    # -- navigation -------------------------------------------------------

    def show_setup(self) -> None:
        """Show the provider setup screen in front of the workspace."""

        self.setup_page.reload()
        self.root_stack.setCurrentWidget(self.setup_page)
        self.setWindowTitle(f"Set up {APP_NAME}")
        self.setup_page.focus_key()

    def _setup_finished(self) -> None:
        self._providers_changed()
        provider_id, model = self.ctx.db.selected_model()
        if provider_id:
            self.chat_page.refresh_models(provider_id, model)
        self.root_stack.setCurrentWidget(self.stack)
        self.chat_page._set_header()
        toast_message(self, "RepoPilot is ready.")

    def _setup_skipped(self) -> None:
        self.ctx.db.set_settings({"setup_dismissed": "1"})
        self.root_stack.setCurrentWidget(self.stack)
        self.chat_page._set_header()
        toast_message(self, "You can finish setup from the menu in the composer.")

    def show_page(self, key: str) -> None:
        if self.root_stack.currentWidget() is self.setup_page:
            self.root_stack.setCurrentWidget(self.stack)
        if key == "build":
            self.chat_page.composer.set_intent("build")
            key = "chat"
        page = self._pages.get(key)
        if page is None:
            return
        if self.stack.currentWidget() is not page:
            self.stack.setCurrentWidget(page)
            motion.page_transition(page, offset=10, base_duration=motion.NORMAL)
        if key == "projects":
            self.projects_page.refresh_projects()
        elif key == "project":
            pass
        elif key == "chat":
            self.refresh_conversations()
            self._sync_project_status()
            self.chat_page.composer.focus_input()
        elif key == "terminal":
            self.terminal_page.refresh_projects()
            self.terminal_page.focus_input()
            self._sync_project_status()

    def _rail_nav(self, key: str) -> None:
        if key in WORKSPACE_MODES:
            self._workspace_mode_changed(key)
            return
        self.show_page(key)

    def _set_workspace_mode(self, mode: str, show: bool = True) -> None:
        selected = str(mode) if str(mode) in WORKSPACE_MODES else CHAT_MODE
        self._workspace_mode = selected
        self.chat_page.composer.set_intent(
            "build" if selected == BUILD_MODE else "chat"
        )
        self.ctx.db.set_settings({"workspace_mode": selected})
        if show:
            self.stack.setCurrentWidget(self.chat_page)

    def _workspace_mode_changed(self, mode: str) -> None:
        self._set_workspace_mode(mode)

    def _toggle_sidebar(self) -> None:
        self.sidebar.toggle_collapsed()

    def _open_build_session(self, conversation_id: str) -> None:
        """Show the chat that owns a build; its process block is the details."""

        self.show_page("chat")
        if conversation_id:
            self.chat_page.open_conversation(conversation_id)
        self._sync_project_status()

    def open_project(self, project_id: str) -> None:
        project = self.ctx.db.get_project(project_id)
        if not project:
            toast_message(self, "That project is no longer attached.")
            return
        self.project_details.open_project(project_id)
        if self.stack.currentWidget() is not self.project_details:
            self.stack.setCurrentWidget(self.project_details)
            motion.page_transition(self.project_details, offset=10, base_duration=motion.NORMAL)
        self.sidebar.set_active_nav("projects")
        self.icon_rail.set_active_nav("projects")
        self.sidebar.set_active_project(project_id)
        self._sync_project_status()

    def start_chat_for_project(self, project_id: str) -> None:
        project = self.ctx.db.get_project(project_id)
        if not project:
            toast_message(self, "That project is no longer attached.")
            return
        self._set_workspace_mode(CHAT_MODE)
        self.chat_page.new_chat()
        self.chat_page.set_project(project_id)
        self.refresh_conversations()
        self._sync_project_status()
        toast_message(self, f"New chat with {project['name']}")

    def start_build_for_project(self, project_id: str) -> None:
        project = self.ctx.db.get_project(project_id)
        if not project:
            toast_message(self, "That project is no longer attached.")
            return
        self.show_page("chat")
        self.chat_page.new_chat()
        self.chat_page.set_project(project_id)
        self.chat_page.composer.set_intent("build")
        self.refresh_conversations()
        self._sync_project_status()
        toast_message(self, f"Code is ready for {project['name']}")

    def new_chat(self) -> None:
        self._set_workspace_mode(CHAT_MODE)
        self.chat_page.new_chat()
        self.refresh_conversations()
        self._sync_project_status()
        toast_message(self, "New chat")

    def new_build(self) -> None:
        self.show_page("chat")
        self.chat_page.new_chat()
        self.chat_page.composer.set_intent("build")
        self._workspace_mode = BUILD_MODE
        self.ctx.db.set_settings({"workspace_mode": BUILD_MODE})
        self.refresh_conversations()
        self._sync_project_status()
        toast_message(self, "Code mode on — describe what to build.")

    def new_project(self) -> None:
        self.show_page("projects")
        self.projects_page.attach_folder()

    def open_build_config(self) -> None:
        """Configure Code for the current chat without opening a build page."""

        conversation_id = self.chat_page.conversation_id
        provider_id, model = self.chat_page._current_pair()
        if conversation_id:
            config = self.ctx.build.get_or_default(
                conversation_id, provider_id, model, self.chat_page.project_id
            )
        else:
            config = self.build_page.default_config()
        dialog = BuildConfigDialog(self.ctx, config, self)
        dialog.create_project_requested.connect(lambda: self._create_project_for_build(dialog))
        dialog.agent_settings_requested.connect(lambda: self.open_settings("mcp"))
        self._build_config_dialog = dialog
        if dialog.exec():
            values = dialog.values()
            if conversation_id:
                self.ctx.build.save(conversation_id, values)
                self.chat_page.composer.set_intent("build")
                toast_message(self, "Code settings saved for this chat.")
            else:
                self.build_page.apply_config(values)
        self._build_config_dialog = None

    def _create_project_for_build(self, dialog: BuildConfigDialog) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder for the new project")
        if not path:
            return
        if self.projects_page._scan_task is not None:
            toast_message(self, "A project scan is already running.")
            return
        self._build_config_dialog = dialog
        self.projects_page.attach_folder_path(path)

    def open_conversation(self, conversation_id: str) -> None:
        conversation = self.ctx.db.get_conversation(conversation_id)
        if not conversation:
            toast_message(self, "That conversation no longer exists.")
            return
        self.stack.setCurrentWidget(self.chat_page)
        self.chat_page.open_conversation(conversation_id)
        self.sidebar.set_active_conversation(conversation_id)
        self._sync_project_status()

    # -- diagnostics ------------------------------------------------------

    def show_pc_info(self) -> None:
        """Display real local machine and application facts."""

        try:
            rows = gather_system_info(self.ctx)
            detail = format_system_info(rows)
        except Exception as exc:  # pragma: no cover - diagnostics must not crash UI
            detail = f"Diagnostics could not be collected: {exc}"
        box = QMessageBox(self)
        box.setWindowTitle("PC Information")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText("Local machine and RepoPilot workspace details")
        box.setDetailedText(detail)
        box.addButton("Close", QMessageBox.ButtonRole.AcceptRole)
        box.exec()

    # -- settings ---------------------------------------------------------

    def open_settings(self, category: str = "general") -> None:
        if self.settings_window is None:
            window = SettingsWindow(self.ctx, self.centralWidget())
            window.providers_changed.connect(self._providers_changed)
            window.settings_changed.connect(self._settings_changed)
            window.appearance_changed.connect(self._appearance_changed)
            window.projects_changed.connect(self._projects_changed_from_settings)
            window.open_git_requested.connect(self._open_git)
            self.settings_window = window
        self._show_settings_panel(category)

    def _show_settings_panel(self, category: str) -> None:
        """Open Settings as a rounded panel centred inside the workspace."""

        panel = self.settings_window
        if panel is None:
            return
        central = self.centralWidget()
        self._panel_backdrop.setGeometry(central.rect())
        self._panel_backdrop.setStyleSheet(
            f"background-color: {theme.with_alpha('#000000', 120)};"
        )
        self._panel_backdrop.show()
        self._panel_backdrop.raise_()
        panel.show_category(category)
        self._center_settings_panel()
        panel.show()
        panel.raise_()
        panel.setFocus()

    def _center_settings_panel(self) -> None:
        panel = self.settings_window
        if panel is None:
            return
        central = self.centralWidget()
        width = max(320, min(1160, central.width() - 96))
        height = max(320, min(800, central.height() - 96))
        panel.resize(width, height)
        panel.move(
            max(0, (central.width() - width) // 2),
            max(0, (central.height() - height) // 2),
        )
        panel.apply_rounding()

    def _close_settings_panel(self) -> None:
        if self.settings_window is not None:
            self.settings_window.hide()
        self._panel_backdrop.hide()

    def _sync_sidebar_visibility(self, _index: int = 0) -> None:
        showing_setup = self.root_stack.currentWidget() is self.setup_page
        self.sidebar.setVisible(not showing_setup)

    # -- conversations ----------------------------------------------------

    def rename_current_conversation(self) -> None:
        active = self.build_page if self.stack.currentWidget() is self.build_page else self.chat_page
        conversation_id = active.conversation_id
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
        active = self.build_page if self.stack.currentWidget() is self.build_page else self.chat_page
        conversation_id = active.conversation_id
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
        if self.build_page.conversation_id == conversation_id:
            self.build_page.refresh_title()
        self.refresh_conversations()
        toast_message(self, "Conversation renamed")

    def delete_conversation(self, conversation_id: str) -> None:
        if self.chat_page.conversation_id == conversation_id and self.chat_page._worker:
            toast_message(self, "Stop the current response before deleting this chat.")
            return
        self.ctx.db.delete_conversation(conversation_id)
        if self.chat_page.conversation_id == conversation_id:
            self.chat_page.new_chat()
        if self.build_page.conversation_id == conversation_id:
            self.build_page.new_build()
        self.refresh_conversations()
        toast_message(self, "Conversation deleted")

    def refresh_conversations(self) -> None:
        conversations = self.ctx.db.list_conversations()[:200]
        projects = self.ctx.db.list_projects()
        self.sidebar.set_projects(projects)
        if self.project_details.project_id:
            self.sidebar.set_active_project(self.project_details.project_id)
        self.sidebar.set_conversations(
            conversations, self.chat_page.conversation_id or ""
        )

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

    def _open_git(self, project_id: str) -> None:
        if self.settings_window is not None:
            self.settings_window.hide()
        self.open_project(project_id)
        self.project_details.tabs.setCurrentWidget(self.project_details.git_panel)

    def _project_added(self, project_id: str) -> None:
        self.chat_page.refresh_projects(project_id)
        self.chat_page.set_project(project_id)
        self.build_page.refresh_projects(project_id)
        if self._build_config_dialog is not None:
            self._build_config_dialog.refresh_projects(project_id)
        self.project_details.refresh_if_current()
        self.refresh_conversations()
        self._sync_project_status()
        toast_message(self, "Project indexed")

    def _project_removed(self, project_id: str) -> None:
        self.chat_page.refresh_projects()
        self.build_page.refresh_projects()
        self.refresh_conversations()
        self.show_page("projects")
        self._sync_project_status()
        toast_message(self, "Project removed from RepoPilot")

    def _projects_changed(self) -> None:
        self._refresh_project_views()
        self._refresh_settings_projects()

    def _projects_changed_from_settings(self) -> None:
        self._refresh_project_views()
        if not self.projects_page._scan_task:
            self.projects_page.refresh_projects()
        self._update_providers()

    def _start_mcp_autostart(self) -> None:
        worker = MCPAutostartWorker(self.ctx, self)
        self._mcp_autostart = worker
        worker.done.connect(self._mcp_autostart_done)
        worker.finished.connect(lambda: self._clear_mcp_autostart(worker))
        worker.start()

    def _mcp_autostart_done(self, ok: bool, message: str) -> None:
        if not ok and message and "not enabled" not in message.lower():
            toast_message(self, f"MCP: {message}")

    def _clear_mcp_autostart(self, worker: MCPAutostartWorker) -> None:
        if self._mcp_autostart is worker:
            self._mcp_autostart = None
        worker.deleteLater()

    def _refresh_project_views(self) -> None:
        self.chat_page.refresh_projects()
        self.build_page.refresh_projects()
        self.terminal_page.refresh_projects()
        self.project_details.refresh_if_current()
        self.refresh_conversations()
        self._sync_project_status()
        if self.settings_window is not None:
            self.settings_window.git_page.reload_projects()

    def _refresh_settings_projects(self) -> None:
        if self.settings_window is not None:
            self.settings_window.projects_page.reload()
            self.settings_window.git_page.reload_projects()
            self.settings_window.mcp_page.reload()

    # -- providers, models and modes --------------------------------------

    def _providers_changed(self) -> None:
        # Provider edits can change keys, defaults and enabled state, so drop the
        # shared model cache before any selector rebuilds its list.
        from .models import invalidate_models

        invalidate_models(self.ctx)
        self.chat_page.refresh_models()
        self.setup_page.reload()
        self.build_page._refresh_summary()
        self._update_providers()

    def _settings_changed(self) -> None:
        self.chat_page.refresh_models()
        self.chat_page.apply_mode(self.ctx.task_mode(), announce=False)
        self.build_page._refresh_summary()

    def _mode_changed(self, mode: str) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply_mode(app, mode)
        self.sidebar.set_mode(mode)
        self.ctx.set_task_mode(mode)

    def _activity_changed(self, state: str, detail: str) -> None:
        self.sidebar.set_activity(state, detail)
        if state in {"error", "stopped"}:
            toast_message(self, detail or "Stopped")

    def _update_providers(self) -> None:
        providers = self.ctx.db.list_providers()
        enabled = [provider for provider in providers if provider.get("enabled")]
        self.sidebar.set_providers(len(enabled), len(providers))

    def _sync_project_status(self) -> None:
        if self.stack.currentWidget() is self.project_details:
            project_id = self.project_details.project_id
        else:
            project_id = self.chat_page.project_id
        project = self.ctx.db.get_project(project_id) if project_id else None
        self.sidebar.set_project(project)

    def _appearance_changed(self) -> None:
        self.setup_page.refresh_theme()
        theme.apply_native_title_bar(self)
        if self.settings_window is not None:
            self.settings_window.apply_rounding()
        self.chat_page.refresh_appearance()
        self.build_page.refresh_theme()
        self.icon_rail.refresh_theme()
        theme.refresh_widgets()
        if self.chat_page._worker is not None:
            return
        if self.chat_page.conversation_id:
            self.chat_page.open_conversation(self.chat_page.conversation_id)
        else:
            self.chat_page.new_chat()

    # -- window state -----------------------------------------------------

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        if hasattr(self, "_panel_backdrop") and self._panel_backdrop.isVisible():
            self._panel_backdrop.setGeometry(self.centralWidget().rect())
            self._center_settings_panel()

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
            self.build_page.shutdown()
            self.terminal_page.shutdown()
            self.projects_page.shutdown()
            self.project_details.shutdown()
            if self.settings_window is not None:
                self.settings_window.mcp_page.shutdown()
            worker = self._mcp_autostart
            if worker is not None and worker.isRunning():
                worker.wait(15_000)
            self.ctx.mcp.close()
            if self.settings_window is not None:
                self.settings_window.close()
            encoded = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self.ctx.db.set_settings({"window_geometry": encoded})
        except Exception:
            pass
        super().closeEvent(event)
