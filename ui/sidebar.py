"""Left sidebar: brand, navigation, workspace status and recent chats."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from repopilot.build import BUILD_MODE

from . import motion, theme
from .icons import icon, logo_pixmap
from .widgets import (
    confirm,
    dot,
    icon_button,
    label,
    muted,
    nav_button,
    selected_icon,
)

NAV_ITEMS = [
    ("projects", "Projects", "folder"),
]

MODE_META = {
    "research": ("Research", "search"),
    "manual": ("Manual", "pencil"),
    "autonomous": ("Autonomous", "bot"),
}

ACTIVITY_META = {
    "ready": ("Ready", theme.FAINT),
    "thinking": ("Thinking", "#5B9DFF"),
    "files": ("Reading files", "#5B9DFF"),
    "responding": ("Writing", "#5B9DFF"),
    "fixing": ("Preparing fix", "#E39A63"),
    "success": ("Complete", theme.SUCCESS),
    "stopped": ("Stopped", theme.FAINT),
    "error": ("Needs attention", theme.DANGER),
}

EXPANDED_WIDTH = 320
COLLAPSED_WIDTH = 76




class Sidebar(QWidget):
    new_chat_requested = Signal()
    new_build_requested = Signal()
    new_project_requested = Signal()
    project_opened = Signal(str)
    conversation_selected = Signal(str)
    conversation_deleted = Signal(str)
    conversation_renamed = Signal(str, str)
    nav_requested = Signal(str)
    settings_requested = Signal()
    mcp_requested = Signal()
    pc_info_requested = Signal()
    providers_requested = Signal()
    project_requested = Signal()
    search_toggled = Signal(bool)
    collapse_toggled = Signal(bool)
    theme_toggled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self._collapsed = False
        self._mode = "manual"
        self._nav_buttons: dict[str, QPushButton] = {}
        self._titles: dict[str, str] = {}
        self._activity_state = "ready"
        self._activity_detail = ""
        self._workspace_mode = "chat"
        self._conversations: list[dict[str, Any]] = []
        self._projects: list[dict[str, Any]] = []
        self._active_project = ""

        self.setFixedWidth(EXPANDED_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 16, 14, 12)
        root.setSpacing(8)
        self._root_layout = root

        # -- brand ---------------------------------------------------------
        top = QHBoxLayout()
        top.setSpacing(8)
        self._logo = QLabel()
        pixmap = logo_pixmap(22)
        if not pixmap.isNull():
            self._logo.setPixmap(pixmap)
        self._logo.setFixedSize(22, 22)
        top.addWidget(self._logo)
        self.brand_label = QLabel("RepoPilot")
        self.brand_label.setObjectName("BrandLabel")
        top.addWidget(self.brand_label)
        self.workspace_badge = QLabel("CHAT")
        self.workspace_badge.setObjectName("WorkspaceBadge")
        self.workspace_badge.setToolTip("Active workspace")
        top.addWidget(self.workspace_badge)
        top.addStretch(1)
        root.addLayout(top)

        # Secondary app controls live in the icon rail. Keep these objects alive
        # for existing integrations, but out of the cramped brand row.
        self.theme_button = icon_button(self._theme_icon(), self._theme_tooltip())
        self.theme_button.setObjectName("ThemeToggle")
        self.theme_button.clicked.connect(self.theme_toggled)
        self.theme_button.setVisible(False)
        self.search_button = icon_button("search", "Search conversations", button_size=26)
        self.search_button.setObjectName("SidebarSearch")
        self.search_button.clicked.connect(self._toggle_search)
        self.search_button.setVisible(False)
        self.collapse_button = icon_button("panel-left", "Collapse sidebar")
        self.collapse_button.clicked.connect(self._toggle_collapsed)
        top.addWidget(self.collapse_button)

        self.search = QLineEdit()
        self.search.setObjectName("SettingsSearch")
        self.search.setPlaceholderText("Search chats…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.setFixedHeight(30)
        root.addWidget(self.search)

        # -- primary actions ----------------------------------------------
        self.new_chat_button = nav_button("New Chat", "plus")
        self.new_chat_button.setObjectName("NewChatButton")
        self.new_chat_button.setCheckable(False)
        self.new_chat_button.setMinimumHeight(36)
        self.new_chat_button.setIcon(icon("plus", "#FFFFFF", 17))
        self.new_chat_button.clicked.connect(self.new_chat_requested)
        root.addWidget(self.new_chat_button)

        self.new_build_button = nav_button("New Build", "bot")
        self.new_build_button.setObjectName("NewBuildButton")
        self.new_build_button.setCheckable(False)
        self.new_build_button.setToolTip("Start a configured build session")
        self.new_build_button.clicked.connect(self.new_build_requested)
        root.addWidget(self.new_build_button)

        self.new_project_button = nav_button("New Project", "folder-plus")
        self.new_project_button.setObjectName("NewProjectButton")
        self.new_project_button.setCheckable(False)
        self.new_project_button.setToolTip("Attach a new project folder")
        self.new_project_button.clicked.connect(self.new_project_requested)
        root.addWidget(self.new_project_button)

        root.addSpacing(6)
        nav = QVBoxLayout()
        nav.setSpacing(6)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for key, text, icon_name in NAV_ITEMS:
            button = nav_button(text, icon_name)
            button.clicked.connect(lambda _=False, k=key: self.nav_requested.emit(k))
            button.toggled.connect(lambda checked, b=button: selected_icon(b, checked))
            self._group.addButton(button)
            nav.addWidget(button)
            self._nav_buttons[key] = button
        # Navigation moved to the far-left icon rail; keep the buttons alive so
        # existing integrations and checks can still drive page selection.
        self._nav_host = QWidget(self)
        self._nav_host.setLayout(nav)
        self._nav_host.setVisible(False)
        root.addWidget(self._nav_host)

        # -- workspace status ---------------------------------------------
        self.project_card = QPushButton()
        self.project_card.setObjectName("ProjectCard")
        self.project_card.setProperty("variant", "ghost")
        self.project_card.setCursor(Qt.CursorShape.PointingHandCursor)
        self.project_card.setToolTip("Open projects")
        self.project_card.clicked.connect(self.project_requested)
        project_layout = QVBoxLayout(self.project_card)
        project_layout.setContentsMargins(10, 8, 10, 8)
        project_layout.setSpacing(2)
        self.project_title = QLabel("No project attached")
        self.project_title.setObjectName("ProjectCardTitle")
        self.project_meta = QLabel("Chat uses no project context")
        self.project_meta.setObjectName("ProjectCardMeta")
        project_layout.addWidget(self.project_title)
        project_layout.addWidget(self.project_meta)
        root.addWidget(self.project_card)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(8, 4, 8, 4)
        status_row.setSpacing(8)
        self.mode_dot = dot("#F472B6", 7)
        self.mode_label = QLabel("Manual mode")
        self.mode_label.setObjectName("ModeDescription")
        status_row.addWidget(self.mode_dot)
        status_row.addWidget(self.mode_label, 1)
        self.mode_pips: dict[str, QLabel] = {}
        for key, color in PIP_COLORS.items():
            pip = QLabel()
            pip.setFixedSize(7, 7)
            pip.setStyleSheet(f"background-color: {color}; border-radius: 2px;")
            pip.setToolTip(f"{MODE_META[key][0]} mode")
            self.mode_pips[key] = pip
            status_row.addWidget(pip)
        # The composer already owns mode selection; keep this row built for the
        # public API but out of the layout so the sidebar stays quiet.
        self._mode_host = QWidget(self)
        self._mode_host.setLayout(status_row)
        self._mode_host.setVisible(False)
        root.addWidget(self._mode_host)

        self.activity_pill = QFrame()
        self.activity_pill.setObjectName("ReadyPill")
        self.activity_pill.setStyleSheet(
            "QFrame#ReadyPill { background: transparent; border: none; }"
        )
        activity_row = QHBoxLayout(self.activity_pill)
        activity_row.setContentsMargins(8, 0, 8, 0)
        activity_row.setSpacing(8)
        self.activity_dot = dot(theme.SUCCESS, 7)
        self.activity_dot.setObjectName("ActivityDot")
        self.activity_label = QLabel("Ready")
        self.activity_label.setObjectName("ActivityChip")
        self.activity_label.setStyleSheet(
            f"border: none; padding: 0; color: {theme.MUTED}; font-size: 8pt;"
        )
        activity_row.addWidget(self.activity_dot)
        activity_row.addWidget(self.activity_label, 1)
        root.addWidget(self.activity_pill)
        self._status_rows = (activity_row,)

        # -- projects ------------------------------------------------------
        self.projects_header = QHBoxLayout()
        self.projects_label = label("PROJECTS", "section")
        self.projects_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.projects_header.addWidget(self.projects_label)
        self.projects_header.setSpacing(4)
        root.addSpacing(2)
        root.addLayout(self.projects_header)

        self.project_list = QListWidget()
        self.project_list.setObjectName("ProjectList")
        self.project_list.setMinimumHeight(44)
        self.project_list.setMaximumHeight(190)
        self.project_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.project_list.setToolTip("Open an attached project")
        self.project_list.itemClicked.connect(self._activate_project)
        self.project_list.itemActivated.connect(self._activate_project)
        root.addWidget(self.project_list)

        # -- recents -------------------------------------------------------
        self.recents_header = QHBoxLayout()
        self.recents_label = label("CONVERSATIONS", "section")
        self.recents_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.recents_header.addWidget(self.recents_label)
        self.recents_header.addWidget(self.search_button)
        root.addSpacing(2)
        root.addLayout(self.recents_header)

        self.list = QListWidget()
        self.list.setObjectName("ConversationList")
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self.list.itemActivated.connect(self._activate_item)
        self.list.itemClicked.connect(self._activate_item)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setWordWrap(False)
        root.addWidget(self.list, 1)

        # -- footer --------------------------------------------------------
        root.addWidget(self._footer_divider())

        self.terminal_button = nav_button("Terminal", "terminal")
        self.terminal_button.setObjectName("SidebarTerminalButton")
        self.terminal_button.setCheckable(True)
        self.terminal_button.setToolTip("Open the integrated terminal (Ctrl+4)")
        self.terminal_button.clicked.connect(lambda: self.nav_requested.emit("terminal"))
        root.addWidget(self.terminal_button)

        self.models_button = nav_button("Models & API", "layers")
        self.models_button.setObjectName("SidebarModelsButton")
        self.models_button.setCheckable(False)
        self.models_button.setToolTip("Providers, API keys and model discovery")
        self.models_button.clicked.connect(self.providers_requested)
        root.addWidget(self.models_button)

        self.mcp_button = nav_button("MCP & Agents", "server")
        self.mcp_button.setObjectName("SidebarMCPButton")
        self.mcp_button.setCheckable(False)
        self.mcp_button.setToolTip("MCP server setup, coding agents and connectors")
        self.mcp_button.clicked.connect(self.mcp_requested)
        root.addWidget(self.mcp_button)

        self.settings_button = nav_button("Settings", "settings")
        self.settings_button.setCheckable(False)
        self.settings_button.clicked.connect(self.settings_requested)
        root.addWidget(self.settings_button)

        self.pc_info_button = nav_button("PC Information", "device")
        self.pc_info_button.setObjectName("SystemInfoButton")
        self.pc_info_button.setCheckable(False)
        self.pc_info_button.setToolTip("Local machine and application diagnostics")
        self.pc_info_button.clicked.connect(self.pc_info_requested)
        root.addWidget(self.pc_info_button)

        self.provider_row = QFrame()
        self.provider_row.setObjectName("ConnectionStrip")
        provider_layout = QHBoxLayout(self.provider_row)
        provider_layout.setContentsMargins(10, 7, 10, 7)
        provider_layout.setSpacing(8)
        self.provider_dot = dot(theme.FAINT, 7)
        provider_layout.addWidget(self.provider_dot)
        self.provider_button = QPushButton("Checking providers…")
        self.provider_button.setObjectName("ProviderButton")
        self.provider_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.provider_button.clicked.connect(self.providers_requested)
        provider_layout.addWidget(self.provider_button, 1)
        root.addWidget(self.provider_row)

        self.profile_row = QFrame()
        self.profile_row.setObjectName("WorkspaceCard")
        profile = QHBoxLayout(self.profile_row)
        profile.setContentsMargins(10, 8, 10, 8)
        profile.setSpacing(9)
        folder = QLabel()
        folder.setPixmap(icon("folder", theme.FAINT, 15).pixmap(15, 15))
        profile.addWidget(folder)
        profile_text = QVBoxLayout()
        profile_text.setSpacing(1)
        self.profile_name = QLabel("Local workspace")
        self.profile_name.setStyleSheet("font-size: 9pt; font-weight: 600;")
        profile_text.addWidget(self.profile_name)
        self.profile_detail = muted("On-device data", wrap=False)
        self.profile_detail.setStyleSheet("font-size: 8pt; background: transparent;")
        profile_text.addWidget(self.profile_detail)
        profile.addLayout(profile_text)
        profile.addStretch(1)
        root.addWidget(self.profile_row)

        self.set_active_nav("chat")
        self.set_mode("manual")
        self.set_activity("ready", "Ready")
        self.project_card.setVisible(False)
        self.projects_label.setVisible(False)
        self.project_list.setVisible(False)
        self.set_workspace_mode("chat")

    # -- construction helpers --------------------------------------------

    @staticmethod
    def _footer_divider() -> QFrame:
        line = QFrame()
        line.setObjectName("SoftDivider")
        line.setFixedHeight(1)
        return line

    # -- navigation -------------------------------------------------------

    def set_active_nav(self, key: str) -> None:
        self._group.setExclusive(False)
        for name, button in self._nav_buttons.items():
            button.setChecked(name == key)
            selected_icon(button, name == key)
        self._group.setExclusive(True)
        if hasattr(self, "terminal_button"):
            self.terminal_button.setChecked(key == "terminal")
            self.terminal_button.setIcon(
                icon("terminal", theme.TEXT if key == "terminal" else theme.MUTED, 18)
            )

    def set_busy_nav(self, key: str | None) -> None:
        if key is None:
            self.set_active_nav("chat")

    # -- collapse ---------------------------------------------------------

    def set_collapsed(self, collapsed: bool) -> None:
        """Apply the collapsed state immediately (used by UI tests)."""

        self._apply_collapsed(collapsed, animate=False)

    def toggle_collapsed(self) -> None:
        """Toggle the sidebar from an external control such as the icon rail."""

        self._toggle_collapsed()

    def _toggle_collapsed(self) -> None:
        target = not self._collapsed
        self._apply_collapsed(target, animate=True)
        self.collapse_toggled.emit(self._collapsed)

    def _apply_collapsed(self, collapsed: bool, animate: bool) -> None:
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        width = COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH
        if animate:
            motion.animate_width(self, width)
        else:
            self.setFixedWidth(width)

        if collapsed:
            self._root_layout.setContentsMargins(8, 14, 8, 10)
            self._root_layout.setSpacing(5)
            self._logo.setFixedSize(22, 22)
            logo = logo_pixmap(22)
            if not logo.isNull():
                self._logo.setPixmap(logo)
        else:
            self._root_layout.setContentsMargins(14, 16, 14, 12)
            self._root_layout.setSpacing(8)
            self._logo.setFixedSize(24, 24)
            logo = logo_pixmap(24)
            if not logo.isNull():
                self._logo.setPixmap(logo)

        has_projects = self.project_list.count() > 0
        has_conversations = self.list.count() > 0
        self.brand_label.setVisible(not collapsed)
        self.workspace_badge.setVisible(not collapsed)
        self.projects_label.setVisible(not collapsed and has_projects)
        self.project_list.setVisible(not collapsed and has_projects)
        self.recents_label.setVisible(not collapsed and has_conversations)
        self.search_button.setVisible(not collapsed and has_conversations)
        self.list.setVisible(not collapsed)
        self.search.setVisible(False if collapsed else self.search.isVisible())
        self.project_card.setVisible(
            not collapsed and self.project_title.text() != "No project attached"
        )
        self.profile_name.setVisible(not collapsed)
        self.profile_detail.setVisible(not collapsed)
        self.provider_button.setVisible(not collapsed)
        self.provider_dot.setVisible(True)
        self.provider_row.layout().setContentsMargins(11 if collapsed else 10, 6, 8, 6)
        for layout in self._status_rows:
            layout.setContentsMargins(10 if collapsed else 8, 2, 8, 2)
            item = layout.itemAt(1)
            if item is not None and item.widget() is not None:
                item.widget().setVisible(not collapsed)
        for widget in (self.project_title, self.project_meta, self.mode_label, self.activity_label):
            widget.setVisible(not collapsed)

        self.new_chat_button.setText("" if collapsed else "New Chat")
        self.new_build_button.setText("" if collapsed else "New Build")
        self.new_project_button.setText("" if collapsed else "New Project")
        self.new_chat_button.setToolTip("New chat")
        self.new_build_button.setToolTip("New build")
        self.new_project_button.setToolTip("Attach a new project folder")
        for key, text, _icon_name in NAV_ITEMS:
            button = self._nav_buttons[key]
            button.setText("" if collapsed else text)
            button.setToolTip(text)
        self.settings_button.setText("" if collapsed else "Settings")
        self.settings_button.setToolTip("Settings")
        self.terminal_button.setText("" if collapsed else "Terminal")
        self.terminal_button.setToolTip("Open the integrated terminal (Ctrl+4)")
        self.models_button.setText("" if collapsed else "Models & API")
        self.models_button.setToolTip("Providers, API keys and model discovery")
        self.mcp_button.setText("" if collapsed else "MCP & Agents")
        self.mcp_button.setToolTip("MCP server setup, coding agents and connectors")
        self.pc_info_button.setText("" if collapsed else "PC Information")
        self.pc_info_button.setToolTip("Local machine and application diagnostics")

        for button in (
            self.new_chat_button,
            self.new_build_button,
            self.new_project_button,
            self.terminal_button,
            self.models_button,
            self.mcp_button,
            self.settings_button,
            self.pc_info_button,
            *self._nav_buttons.values(),
        ):
            if collapsed:
                button.setFixedHeight(36)
                button.setIconSize(QSize(19, 19))
            else:
                button.setMinimumHeight(34)
                button.setMaximumHeight(40)
                button.setIconSize(QSize(18, 18))
        if collapsed:
            self.collapse_button.setToolTip("Expand sidebar")
            self.collapse_button.setIcon(icon("panel-left", theme.MUTED, 16))

    def _toggle_search(self) -> None:
        if self._collapsed:
            self.set_collapsed(False)
            self.collapse_toggled.emit(False)
        visible = not self.search.isVisible()
        self.search.setVisible(visible)
        self.search_toggled.emit(visible)
        if visible:
            self.search.setFocus()

    # -- status -----------------------------------------------------------

    def set_providers(self, connected: int, total: int) -> None:
        if connected:
            text = "Connected"
            self.provider_dot.setStyleSheet(
                f"background-color: {theme.SUCCESS}; border-radius: 4px;"
            )
        else:
            text = "No connection"
            self.provider_dot.setStyleSheet(
                f"background-color: {theme.FAINT}; border-radius: 4px;"
            )
        # Keep the strip narrow; the detail lives in the tooltip and settings.
        self.provider_button.setText(text)
        self.provider_button.setToolTip(
            f"{connected} of {total} providers enabled · click to manage APIs"
        )

    def set_mode(self, mode: str) -> None:
        selected = str(mode) if str(mode) in MODE_META else "manual"
        self._mode = selected
        text, icon_name = MODE_META[selected]
        accent = theme.mode_accent(selected)
        self.mode_label.setText(f"{text} mode")
        self.mode_label.setStyleSheet(f"color: {theme.MUTED}; font-size: 8pt;")
        self.mode_dot.setStyleSheet("background-color: #F472B6; border-radius: 3px;")
        for key, pip in self.mode_pips.items():
            active = key == selected
            pip.setFixedSize(7, 7)
            pip.setStyleSheet(
                f"background-color: {PIP_COLORS[key]}; border-radius: 2px;"
                f" border: {'1px solid ' + theme.TEXT if active else '1px solid transparent'};"
            )
        self.mode_dot.setToolTip(MODE_DESCRIPTION.get(selected, text))
        self.mode_label.setToolTip(MODE_DESCRIPTION.get(selected, text))
        self.project_card.setStyleSheet(
            "QPushButton#ProjectCard { background-color: transparent; border: 1px solid "
            f"{theme.BORDER}; border-radius: 10px; }}"
            "QPushButton#ProjectCard:hover { border-color: "
            f"{theme.BORDER_STRONG}; background-color: {theme.SURFACE}; }}"
        )

    def set_workspace_mode(self, mode: str) -> None:
        """Reflect the active Chat/Build workspace in the sidebar badge."""

        self._workspace_mode = BUILD_MODE if str(mode) == BUILD_MODE else "chat"
        label_text = "BUILD" if self._workspace_mode == BUILD_MODE else "CHAT"
        self.workspace_badge.setText(label_text)
        self.workspace_badge.setToolTip(f"{label_text.title()} workspace")

    def set_activity(self, state: str, detail: str = "") -> None:
        text, color = ACTIVITY_META.get(str(state), (str(state).title() or "Ready", theme.FAINT))
        self._activity_state = str(state)
        self._activity_detail = detail
        self.activity_label.setText(text)
        self.activity_label.setToolTip(detail or text)
        self.activity_label.setStyleSheet(
            f"color: {color if state != 'ready' else theme.SUCCESS}; font-size: 9pt;"
            " border: none; padding: 0; background: transparent;"
        )
        self.activity_dot.setStyleSheet(
            f"background-color: {color if state != 'ready' else theme.SUCCESS}; border-radius: 3px;"
        )

    def set_project(self, project: dict[str, Any] | None) -> None:
        # The header carries the project selector; the sidebar card only
        # appears once there is a project, keeping the empty state quiet.
        self.project_card.setVisible(project is not None and not self._collapsed)
        if project is None:
            self.project_title.setText("No project attached")
            self.project_meta.setText("Chat uses no project context")
            self.project_card.setToolTip("No project attached · open Projects")
            return
        name = str(project.get("name") or "Untitled project")
        stats = (project.get("index") or {}).get("stats") or {}
        count = stats.get("total_files", project.get("file_count", 0))
        self.project_title.setText(name)
        self.project_meta.setText(f"{count} files indexed")
        self.project_card.setToolTip(
            f"{name}\n{project.get('root_path') or ''}\nClick to open Projects"
        )

    # -- conversations ----------------------------------------------------

    def set_projects(self, projects: list[dict[str, Any]], active_id: str = "") -> None:
        """Render only attached projects as a compact, clickable list."""

        self._projects = list(projects)
        self._active_project = str(active_id or self._active_project or "")
        self.project_list.blockSignals(True)
        self.project_list.clear()
        for project in self._projects:
            project_id = str(project.get("id") or "")
            item = QListWidgetItem(
                icon("folder", theme.ACCENT, 15),
                str(project.get("name") or "Untitled project"),
            )
            item.setData(Qt.ItemDataRole.UserRole, project_id)
            count = int(project.get("file_count") or 0)
            item.setToolTip(
                f"{project.get('root_path') or ''}\n{count} indexed files · click to open"
            )
            item.setSizeHint(QSize(0, 34))
            self.project_list.addItem(item)
            if project_id and project_id == self._active_project:
                self.project_list.setCurrentItem(item)
        self.project_list.blockSignals(False)
        self.projects_label.setVisible(bool(projects) and not self._collapsed)
        self.project_list.setVisible(bool(projects) and not self._collapsed)
        self._apply_filters()

    def set_active_project(self, project_id: str) -> None:
        self._active_project = str(project_id or "")
        for row in range(self.project_list.count()):
            item = self.project_list.item(row)
            if str(item.data(Qt.ItemDataRole.UserRole) or "") == self._active_project:
                self.project_list.blockSignals(True)
                self.project_list.setCurrentRow(row)
                self.project_list.blockSignals(False)
                return

    def set_conversations(self, conversations: list[dict[str, Any]], active_id: str = "") -> None:
        self._conversations = list(conversations)
        self._titles = {}
        self.recents_label.setVisible(bool(conversations) and not self._collapsed)
        self.list.blockSignals(True)
        self.list.clear()
        for conversation in conversations:
            title = str(conversation.get("title") or "New chat")
            conversation_id = str(conversation.get("id") or "")
            is_build = str(conversation.get("workspace_mode") or "chat") == BUILD_MODE
            listed = f"Build · {title}" if is_build else title
            self._titles[conversation_id] = title
            item = QListWidgetItem(listed)
            item.setData(Qt.ItemDataRole.UserRole, conversation_id)
            count = conversation.get("message_count", 0)
            item.setToolTip(
                f"{'Build' if is_build else 'Chat'}: {title}\n"
                f"{count} message{'s' if count != 1 else ''}"
            )
            item.setSizeHint(QSize(0, 32))
            self.list.addItem(item)
            if conversation.get("id") == active_id:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self._apply_filters()
        if active_id:
            self.set_active_conversation(active_id)

    def _activate_project(self, item: QListWidgetItem) -> None:
        project_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not project_id:
            return
        self._active_project = project_id
        self.project_opened.emit(project_id)

    def _apply_filters(self) -> None:
        needle = (self.search.text() or "").strip().lower()
        for row in range(self.list.count()):
            item = self.list.item(row)
            hidden = bool(needle) and needle not in item.text().lower()
            item.setHidden(hidden)

    def set_active_conversation(self, conversation_id: str | None) -> None:
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == conversation_id:
                self.list.blockSignals(True)
                self.list.setCurrentRow(row)
                self.list.blockSignals(False)
                return
        self.list.clearSelection()

    def _filter(self, _text: str) -> None:
        self._apply_filters()

    def _activate_item(self, item: QListWidgetItem) -> None:
        conversation_id = item.data(Qt.ItemDataRole.UserRole)
        if conversation_id:
            self.conversation_selected.emit(str(conversation_id))

    def _context_menu(self, position) -> None:
        item = self.list.itemAt(position)
        if not item:
            return
        conversation_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not conversation_id:
            return
        menu = QMenu(self)
        rename_action = menu.addAction("Rename")
        menu.addSeparator()
        delete_action = menu.addAction("Delete")
        chosen = menu.exec(self.list.mapToGlobal(position))
        if chosen is rename_action:
            current = self._titles.get(conversation_id, item.text())
            title, accepted = QInputDialog.getText(
                self, "Rename conversation", "Title", text=current
            )
            if accepted and title.strip() and title.strip() != current:
                self.conversation_renamed.emit(conversation_id, title.strip())
        elif chosen is delete_action:
            if confirm(
                self,
                "Delete conversation",
                f"Delete “{item.text()}” and all of its messages?",
                "Delete",
                danger=True,
            ):
                self.conversation_deleted.emit(conversation_id)

    def refresh_font(self) -> None:
        self.brand_label.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))

    # -- appearance -------------------------------------------------------

    @staticmethod
    def _theme_icon() -> str:
        return "moon" if theme.is_light() else "sun"

    def _theme_tooltip(self) -> str:
        return "Switch to dark mode" if theme.is_light() else "Switch to light mode"

    def refresh_theme(self) -> None:
        """Re-colour icons and inline styles after a palette change."""

        self.theme_button.setIcon(icon(self._theme_icon(), theme.MUTED, 18))
        self.theme_button.setToolTip(self._theme_tooltip())
        self.search_button.setIcon(icon("search", theme.MUTED, 18))
        self.collapse_button.setIcon(
            icon("panel-left", theme.MUTED, 16 if self._collapsed else 18)
        )
        self.settings_button.setIcon(icon("settings", theme.MUTED, 18))
        self.terminal_button.setIcon(icon("terminal", theme.MUTED, 18))
        self.models_button.setIcon(icon("layers", theme.MUTED, 18))
        self.pc_info_button.setIcon(icon("device", theme.MUTED, 18))
        self.new_build_button.setIcon(icon("bot", theme.MUTED, 18))
        self.new_project_button.setIcon(icon("folder-plus", theme.MUTED, 18))
        for name, button in self._nav_buttons.items():
            selected_icon(button, button.isChecked())
            button.setIcon(
                icon(
                    next(i for k, _t, i in NAV_ITEMS if k == name),
                    theme.TEXT if button.isChecked() else theme.MUTED,
                    18,
                )
            )
        self.mode_label.setStyleSheet(f"color: {theme.MUTED}; font-size: 8pt;")
        self.activity_label.setStyleSheet(
            f"color: {theme.MUTED}; border: none; padding: 0; background: transparent;"
        )
        self.set_mode(self._mode)
        self.set_activity(self._activity_state, self._activity_detail)
        self.update()


PIP_COLORS = {
    "research": "#34D399",
    "manual": "#A78BFA",
    "autonomous": "#F472B6",
}


MODE_DESCRIPTION = {
    "research": "Investigate only · no changes",
    "manual": "Review proposed changes",
    "autonomous": "Plan and verify fixes",
}
