"""One settings window: category navigation and a page per area."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .agent_settings import AgentSettingsPage
from .appearance_page import AppearancePage
from .context import AppContext
from .git_settings_page import GitSettingsPage
from .icons import icon
from .mcp_page import MCPPage
from .models_page import ModelsPage
from .project_settings_page import ProjectSettingsPage
from .provider_settings import ProviderSettingsPage
from .settings_page import SettingsPage

CATEGORIES = [
    ("providers", "AI Providers", "key"),
    ("agents", "Agents", "bot"),
    ("mcp", "MCP Server", "server"),
    ("models", "Models", "layers"),
    ("appearance", "Appearance", "moon"),
    ("general", "General", "settings"),
    ("git", "Git Integration", "git-branch"),
    ("projects", "Projects", "folder"),
]


class SettingsWindow(QDialog):
    providers_changed = Signal()
    agents_changed = Signal()
    settings_changed = Signal()
    appearance_changed = Signal()
    projects_changed = Signal()
    open_git_requested = Signal(str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Settings")
        self.setMinimumSize(940, 640)
        self.resize(1060, 720)
        self.setModal(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        rail = QWidget()
        rail.setFixedWidth(228)
        rail.setStyleSheet(
            "background-color: #0B0B0B; border-right: 1px solid #1A1A1A;"
        )
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(14, 18, 14, 14)
        rail_layout.setSpacing(12)

        rail_title = QLabel("Settings")
        rail_title.setStyleSheet("font-size: 14pt; font-weight: 700;")
        rail_layout.addWidget(rail_title)

        self.nav = QListWidget()
        self.nav.setObjectName("SettingsNav")
        self.nav.setIconSize(QSize(17, 17))
        self.nav.currentRowChanged.connect(self._page_changed)
        for key, text, icon_name in CATEGORIES:
            item = QListWidgetItem(icon(icon_name, theme.MUTED, 17), text)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setSizeHint(QSize(0, 36))
            self.nav.addItem(item)
        rail_layout.addWidget(self.nav, 1)
        footer = QLabel("Settings are stored locally.\nAPI keys use the Windows Credential Manager.")
        footer.setWordWrap(True)
        footer.setStyleSheet("font-size: 8pt; color: #5C5C64;")
        rail_layout.addWidget(footer)
        layout.addWidget(rail)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.pages: dict[str, QWidget] = {}
        self.providers_page = ProviderSettingsPage(ctx)
        self.agents_page = AgentSettingsPage(ctx)
        self.mcp_page = MCPPage(ctx)
        self.models_page = ModelsPage(ctx)
        self.appearance_page = AppearancePage(ctx)
        self.general_page = SettingsPage(ctx)
        self.git_page = GitSettingsPage(ctx)
        self.projects_page = ProjectSettingsPage(ctx)

        self.scrolls: dict[str, QScrollArea] = {}
        for key, page in (
            ("providers", self.providers_page),
            ("agents", self.agents_page),
            ("mcp", self.mcp_page),
            ("models", self.models_page),
            ("appearance", self.appearance_page),
            ("general", self.general_page),
            ("git", self.git_page),
            ("projects", self.projects_page),
        ):
            self.pages[key] = page
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.scrolls[key] = scroll
            self.stack.addWidget(scroll)

        self.providers_page.providers_changed.connect(self._providers_changed)
        self.agents_page.agents_changed.connect(self.agents_changed)
        self.general_page.settings_changed.connect(self.settings_changed)
        self.appearance_page.appearance_changed.connect(self.appearance_changed)
        self.models_page.models_changed.connect(self.providers_changed)
        self.projects_page.projects_changed.connect(self.projects_changed)
        self.git_page.open_git_requested.connect(self.open_git_requested)

        self.show_category("providers")

    # -- navigation -------------------------------------------------------

    def _row_for(self, key: str) -> int:
        for row in range(self.nav.count()):
            if self.nav.item(row).data(Qt.ItemDataRole.UserRole) == key:
                return row
        return 0

    def _page_changed(self, row: int) -> None:
        item = self.nav.item(row)
        key = str(item.data(Qt.ItemDataRole.UserRole)) if item else "providers"
        scroll = self.scrolls.get(key)
        if scroll is None:
            return
        self.stack.setCurrentWidget(scroll)
        self._reload(key)

    def _reload(self, key: str) -> None:
        if key == "providers":
            self.providers_page.reload()
        elif key == "agents":
            self.agents_page.reload()
        elif key == "mcp":
            self.mcp_page.reload()
        elif key == "models":
            self.models_page.reload()
        elif key == "appearance":
            self.appearance_page.reload()
        elif key == "general":
            self.general_page.reload()
        elif key == "git":
            self.git_page.reload_projects()
        elif key == "projects":
            self.projects_page.reload()

    def show_category(self, key: str) -> None:
        row = self._row_for(key)
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(row)
        self.nav.blockSignals(False)
        scroll = self.scrolls.get(key)
        if scroll is not None:
            self.stack.setCurrentWidget(scroll)
        self._reload(key)

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if event is not None:
            super().showEvent(event)
        item = self.nav.currentItem()
        if item is not None:
            self._reload(str(item.data(Qt.ItemDataRole.UserRole)))

    def _providers_changed(self) -> None:
        self.models_page.reload()
        self.providers_changed.emit()
