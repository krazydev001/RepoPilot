"""Left sidebar: brand, new chat, navigation, recents and workspace status."""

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

from . import theme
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
    ("agents", "Agents", "bot"),
    ("reviews", "Code Reviews", "shield"),
    ("testing", "Testing", "flask"),
]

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
    search_toggled = Signal(bool)
    collapse_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self._collapsed = False
        self._nav_buttons: dict[str, QPushButton] = {}
        self._titles: dict[str, str] = {}

        self.setFixedWidth(EXPANDED_WIDTH)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 14, 12, 12)
        root.setSpacing(10)
        self._root_layout = root

        # -- brand row ----------------------------------------------------
        top = QHBoxLayout()
        top.setSpacing(8)
        self._logo = QLabel()
        pixmap = logo_pixmap(22)
        if not pixmap.isNull():
            self._logo.setPixmap(pixmap)
        self._logo.setFixedSize(22, 22)
        top.addWidget(self._logo)
        self.brand_label = QLabel("RepoPilot")
        self.brand_label.setStyleSheet("font-size: 12pt; font-weight: 700; letter-spacing: -0.2px;")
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

        # -- new chat -----------------------------------------------------
        self.new_chat_button = nav_button("New chat", "plus")
        self.new_chat_button.setCheckable(False)
        self.new_chat_button.setMinimumHeight(36)
        self.new_chat_button.clicked.connect(self.new_chat_requested)
        root.addWidget(self.new_chat_button)

        # -- navigation ---------------------------------------------------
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

        # -- recents ------------------------------------------------------
        self.recents_header = QHBoxLayout()
        self.recents_label = label("RECENT", "section")
        self.recents_header.addWidget(self.recents_label)
        self.recents_header.addStretch(1)
        root.addSpacing(4)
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

        # -- footer -------------------------------------------------------
        root.addWidget(self._footer_divider())

        self.settings_button = nav_button("Settings", "settings")
        self.settings_button.setCheckable(False)
        self.settings_button.clicked.connect(self.settings_requested)
        root.addWidget(self.settings_button)

        self.provider_row = QWidget()
        provider_layout = QHBoxLayout(self.provider_row)
        provider_layout.setContentsMargins(10, 4, 10, 4)
        provider_layout.setSpacing(8)
        self.provider_dot = dot(theme.FAINT)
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

    # -- construction helpers --------------------------------------------

    @staticmethod
    def _footer_divider() -> QFrame:
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background-color: #1A1A1A; border: none;")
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

    def set_collapsed(self, collapsed: bool) -> None:
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        self.setFixedWidth(COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH)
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
        self.profile_name.setVisible(not collapsed)
        self.profile_detail.setVisible(not collapsed)
        self.provider_button.setVisible(not collapsed)
        self.provider_row.layout().setContentsMargins(
            14 if collapsed else 10, 4, 10, 4
        )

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
        self.collapse_button.setIcon(icon("panel-left", theme.MUTED, 18 if not collapsed else 16))

    def _toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)
        self.collapse_toggled.emit(self._collapsed)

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
        self.provider_button.setToolTip(f"{connected} of {total} providers enabled · Settings → AI Providers")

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
