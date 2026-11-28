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
    QVBoxLayout,
    QWidget,
)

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
    ("reviews", "Code Reviews", "shield"),
    ("testing", "Testing", "flask"),
]

MODE_META = {
    "research": ("Research", "search"),
    "manual": ("Manual", "pencil"),
    "autonomous": ("Autonomous", "sparkles"),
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

EXPANDED_WIDTH = 260
COLLAPSED_WIDTH = 64


class Sidebar(QWidget):
    new_chat_requested = Signal()
    conversation_selected = Signal(str)
    conversation_deleted = Signal(str)
    conversation_renamed = Signal(str, str)
    nav_requested = Signal(str)
    settings_requested = Signal()
    providers_requested = Signal()
    project_requested = Signal()
    search_toggled = Signal(bool)
    collapse_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self._collapsed = False
        self._mode = "manual"
        self._nav_buttons: dict[str, QPushButton] = {}
        self._titles: dict[str, str] = {}

        self.setFixedWidth(EXPANDED_WIDTH)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 14, 12, 12)
        root.setSpacing(10)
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
        self.brand_label.setStyleSheet(
            "font-size: 12pt; font-weight: 700; letter-spacing: -0.2px;"
        )
        top.addWidget(self.brand_label)
        top.addStretch(1)
        self.search_button = icon_button("search", "Search conversations")
        self.search_button.setObjectName("SidebarSearch")
        self.search_button.clicked.connect(self._toggle_search)
        top.addWidget(self.search_button)
        self.collapse_button = icon_button("panel-left", "Collapse sidebar")
        self.collapse_button.clicked.connect(self._toggle_collapsed)
        top.addWidget(self.collapse_button)
        root.addLayout(top)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search chats")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.setVisible(False)
        root.addWidget(self.search)

        # -- primary actions ----------------------------------------------
        self.new_chat_button = nav_button("New chat", "plus")
        self.new_chat_button.setCheckable(False)
        self.new_chat_button.setMinimumHeight(36)
        self.new_chat_button.clicked.connect(self.new_chat_requested)
        root.addWidget(self.new_chat_button)

        nav = QVBoxLayout()
        nav.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for key, text, icon_name in NAV_ITEMS:
            button = nav_button(text, icon_name)
            button.clicked.connect(lambda _=False, k=key: self.nav_requested.emit(k))
            button.toggled.connect(lambda checked, b=button: selected_icon(b, checked))
            self._group.addButton(button)
            nav.addWidget(button)
            self._nav_buttons[key] = button
        root.addLayout(nav)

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
        status_row.setContentsMargins(8, 2, 8, 2)
        status_row.setSpacing(8)
        self.mode_dot = dot(theme.mode_accent("manual"), 7)
        self.mode_label = QLabel("Manual mode")
        self.mode_label.setObjectName("ModeDescription")
        status_row.addWidget(self.mode_dot)
        status_row.addWidget(self.mode_label, 1)
        root.addLayout(status_row)

        activity_row = QHBoxLayout()
        activity_row.setContentsMargins(8, 0, 8, 2)
        activity_row.setSpacing(8)
        self.activity_dot = dot(theme.FAINT, 7)
        self.activity_dot.setObjectName("ActivityDot")
        self.activity_label = QLabel("Ready")
        self.activity_label.setObjectName("ActivityChip")
        activity_row.addWidget(self.activity_dot)
        activity_row.addWidget(self.activity_label, 1)
        root.addLayout(activity_row)
        self._status_rows = (status_row, activity_row)

        # -- recents -------------------------------------------------------
        self.recents_header = QHBoxLayout()
        self.recents_label = label("RECENT", "section")
        self.recents_header.addWidget(self.recents_label)
        self.recents_header.addStretch(1)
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

        self.settings_button = nav_button("Settings", "settings")
        self.settings_button.setCheckable(False)
        self.settings_button.clicked.connect(self.settings_requested)
        root.addWidget(self.settings_button)

        self.provider_row = QWidget()
        provider_layout = QHBoxLayout(self.provider_row)
        provider_layout.setContentsMargins(10, 4, 10, 4)
        provider_layout.setSpacing(8)
        self.provider_dot = dot(theme.FAINT, 7)
        provider_layout.addWidget(self.provider_dot)
        self.provider_button = QPushButton("Checking providers…")
        self.provider_button.setProperty("variant", "ghost")
        self.provider_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.provider_button.setStyleSheet(
            "QPushButton { padding: 0; text-align: left; color: #A1A1AA; font-size: 9pt; }"
            "QPushButton:hover { color: #F5F5F5; }"
        )
        self.provider_button.clicked.connect(self.providers_requested)
        provider_layout.addWidget(self.provider_button, 1)
        root.addWidget(self.provider_row)

        profile = QHBoxLayout()
        profile.setContentsMargins(8, 4, 6, 2)
        profile.setSpacing(9)
        avatar = QLabel("RP")
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setFixedSize(26, 26)
        avatar.setStyleSheet(
            f"background-color: {theme.SURFACE}; color: {theme.TEXT}; border-radius: 13px;"
            "font-size: 8pt; font-weight: 700;"
        )
        profile.addWidget(avatar)
        profile_text = QVBoxLayout()
        profile_text.setSpacing(0)
        self.profile_name = QLabel("Local workspace")
        self.profile_name.setStyleSheet("font-size: 9pt; font-weight: 600;")
        profile_text.addWidget(self.profile_name)
        self.profile_detail = muted("On-device data", wrap=False)
        self.profile_detail.setStyleSheet("font-size: 8pt; color: #6E6E76;")
        profile_text.addWidget(self.profile_detail)
        profile.addLayout(profile_text)
        profile.addStretch(1)
        self.profile_row = QWidget()
        self.profile_row.setLayout(profile)
        root.addWidget(self.profile_row)

        self.set_active_nav("chat")
        self.set_mode("manual")
        self.set_activity("ready", "Ready")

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

    def set_busy_nav(self, key: str | None) -> None:
        if key is None:
            self.set_active_nav("chat")

    # -- collapse ---------------------------------------------------------

    def set_collapsed(self, collapsed: bool) -> None:
        """Apply the collapsed state immediately (used by UI tests)."""

        self._apply_collapsed(collapsed, animate=False)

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
            self._root_layout.setContentsMargins(8, 12, 8, 10)
            self._root_layout.setSpacing(4)
            self._logo.setFixedSize(20, 20)
            logo = logo_pixmap(20)
            if not logo.isNull():
                self._logo.setPixmap(logo)
            self.collapse_button.setFixedSize(24, 24)
            self.collapse_button.setIconSize(QSize(16, 16))
        else:
            self._root_layout.setContentsMargins(12, 14, 12, 12)
            self._root_layout.setSpacing(10)
            self._logo.setFixedSize(22, 22)
            logo = logo_pixmap(22)
            if not logo.isNull():
                self._logo.setPixmap(logo)
            self.collapse_button.setFixedSize(30, 30)
            self.collapse_button.setIconSize(QSize(18, 18))
        self.brand_label.setVisible(not collapsed)
        self.search_button.setVisible(not collapsed)
        self.recents_label.setVisible(not collapsed)
        self.list.setVisible(not collapsed)
        self.search.setVisible(False if collapsed else self.search.isVisible())
        self.project_card.setVisible(not collapsed)
        self.profile_name.setVisible(not collapsed)
        self.profile_detail.setVisible(not collapsed)
        self.provider_button.setVisible(not collapsed)
        self.provider_row.layout().setContentsMargins(
            14 if collapsed else 10, 4, 10, 4
        )
        for layout in self._status_rows:
            layout.setContentsMargins(12 if collapsed else 8, 2, 8, 2)
            for index in (1,):
                item = layout.itemAt(index)
                if item is not None and item.widget() is not None:
                    item.widget().setVisible(not collapsed)
        self.project_title.setVisible(not collapsed)
        self.project_meta.setVisible(not collapsed)
        self.mode_label.setVisible(not collapsed)
        self.activity_label.setVisible(not collapsed)

        self.new_chat_button.setText("" if collapsed else "New chat")
        self.new_chat_button.setToolTip("New chat")
        for key, text, icon_name in NAV_ITEMS:
            button = self._nav_buttons[key]
            button.setText("" if collapsed else text)
            button.setToolTip(text)
        self.settings_button.setText("" if collapsed else "Settings")
        self.settings_button.setToolTip("Settings")

        for button in (self.new_chat_button, self.settings_button, *self._nav_buttons.values()):
            if collapsed:
                button.setFixedHeight(36)
                button.setIconSize(QSize(19, 19))
            else:
                button.setMinimumHeight(34)
                button.setMaximumHeight(16777215)
                button.setIconSize(QSize(18, 18))
        self.collapse_button.setToolTip("Expand sidebar" if collapsed else "Collapse sidebar")
        self.collapse_button.setIcon(icon("panel-left", theme.MUTED, 16 if collapsed else 18))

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
            text = f"{connected} provider{'s' if connected != 1 else ''} connected"
            self.provider_dot.setStyleSheet(
                f"background-color: {theme.SUCCESS}; border-radius: 4px;"
            )
        else:
            text = "No providers connected"
            self.provider_dot.setStyleSheet(
                f"background-color: {theme.FAINT}; border-radius: 4px;"
            )
        self.provider_button.setText(text)
        self.provider_button.setToolTip(
            f"{connected} of {total} providers enabled · Settings → AI Providers"
        )

    def set_mode(self, mode: str) -> None:
        selected = str(mode) if str(mode) in MODE_META else "manual"
        self._mode = selected
        text, icon_name = MODE_META[selected]
        accent = theme.mode_accent(selected)
        self.mode_label.setText(f"{text} mode")
        self.mode_label.setStyleSheet(f"color: {accent}; font-size: 8pt;")
        self.mode_dot.setStyleSheet(
            f"background-color: {accent}; border-radius: 4px;"
        )
        self.mode_dot.setToolTip(MODE_DESCRIPTION.get(selected, text))
        self.mode_label.setToolTip(MODE_DESCRIPTION.get(selected, text))
        self.project_card.setStyleSheet(
            "QPushButton#ProjectCard { background-color: transparent; border: 1px solid "
            f"{theme.BORDER}; border-radius: 10px; }}"
            "QPushButton#ProjectCard:hover { border-color: "
            f"{theme.BORDER_STRONG}; background-color: {theme.SURFACE}; }}"
        )

    def set_activity(self, state: str, detail: str = "") -> None:
        text, color = ACTIVITY_META.get(str(state), (str(state).title() or "Ready", theme.FAINT))
        self.activity_label.setText(text)
        self.activity_label.setToolTip(detail or text)
        self.activity_label.setStyleSheet(f"color: {color}; font-size: 8pt;")
        self.activity_dot.setStyleSheet(
            f"background-color: {color}; border-radius: 4px;"
        )

    def set_project(self, project: dict[str, Any] | None) -> None:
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

    def set_conversations(self, conversations: list[dict[str, Any]], active_id: str = "") -> None:
        self._titles = {}
        self.list.blockSignals(True)
        self.list.clear()
        for conversation in conversations:
            title = str(conversation.get("title") or "New chat")
            conversation_id = str(conversation.get("id") or "")
            self._titles[conversation_id] = title
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, conversation_id)
            count = conversation.get("message_count", 0)
            item.setToolTip(f"{title}\n{count} message{'s' if count != 1 else ''}")
            item.setSizeHint(QSize(0, 32))
            self.list.addItem(item)
            if conversation.get("id") == active_id:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self._filter(self.search.text())
        if active_id:
            self.set_active_conversation(active_id)

    def set_active_conversation(self, conversation_id: str | None) -> None:
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == conversation_id:
                self.list.blockSignals(True)
                self.list.setCurrentRow(row)
                self.list.blockSignals(False)
                return
        self.list.clearSelection()

    def _filter(self, text: str) -> None:
        needle = (text or "").strip().lower()
        for row in range(self.list.count()):
            item = self.list.item(row)
            item.setHidden(bool(needle) and needle not in item.text().lower())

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


MODE_DESCRIPTION = {
    "research": "Investigate only · no changes",
    "manual": "Review proposed changes",
    "autonomous": "Plan and verify fixes",
}
