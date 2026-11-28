"""One settings window: grouped navigation and a page per area."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .appearance_page import AppearancePage
from .context import AppContext
from .git_settings_page import GitSettingsPage
from .icons import icon, logo_pixmap
from .mcp_page import MCPPage
from .models_page import ModelsPage
from .project_settings_page import ProjectSettingsPage
from .provider_settings import ProviderSettingsPage
from .settings_page import SettingsPage
from .widgets import icon_button

# group, key, label, icon
CATEGORIES = [
    ("Connected tools", "providers", "AI Providers", "key"),
    ("Connected tools", "mcp", "MCP Server", "server"),
    ("Connected tools", "models", "Models", "layers"),
    ("Connected tools", "git", "Git Integration", "git-branch"),
    ("Workspace", "projects", "Projects", "folder"),
    ("Application", "appearance", "Appearance", "moon"),
    ("Application", "general", "General", "settings"),
]

GROUP_ORDER = ("Connected tools", "Workspace", "Application")


class SettingsWindow(QDialog):
    providers_changed = Signal()
    settings_changed = Signal()
    appearance_changed = Signal()
    projects_changed = Signal()
    open_git_requested = Signal(str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._current_key = "providers"
        self.setWindowTitle("Settings")
        self.setMinimumSize(980, 660)
        self.resize(1100, 740)
        self.setModal(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_rail())

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        context_bar = QFrame()
        context_bar.setObjectName("SettingsContextBar")
        context_layout = QHBoxLayout(context_bar)
        context_layout.setContentsMargins(24, 12, 20, 12)
        context_layout.setSpacing(10)

        breadcrumb = QLabel("Settings")
        breadcrumb.setObjectName("SettingsBreadcrumb")
        context_layout.addWidget(breadcrumb)
        self.current_crumb = QLabel("AI Providers")
        self.current_crumb.setObjectName("SettingsCurrent")
        context_layout.addWidget(self.current_crumb)
        context_layout.addStretch(1)

        self.context_dot = QLabel()
        self.context_dot.setObjectName("SettingsStatusDot")
        self.context_dot.setFixedSize(7, 7)
        context_layout.addWidget(self.context_dot)
        self.context_status = QLabel("MCP off")
        self.context_status.setObjectName("SettingsStatusChip")
        context_layout.addWidget(self.context_status)
        context_layout.addSpacing(8)
        close_button = icon_button("x", "Close settings", size=15, button_size=28)
        close_button.setObjectName("SettingsClose")
        close_button.clicked.connect(self.close)
        context_layout.addWidget(close_button)
        content_layout.addWidget(context_bar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("SettingsStack")
        content_layout.addWidget(self.stack, 1)
        layout.addWidget(content, 1)

        self.pages: dict[str, QWidget] = {}
        self.providers_page = ProviderSettingsPage(ctx)
        self.mcp_page = MCPPage(ctx)
        self.models_page = ModelsPage(ctx)
        self.appearance_page = AppearancePage(ctx)
        self.general_page = SettingsPage(ctx)
        self.git_page = GitSettingsPage(ctx)
        self.projects_page = ProjectSettingsPage(ctx)

        self.scrolls: dict[str, QScrollArea] = {}
        for key, page in (
            ("providers", self.providers_page),
            ("mcp", self.mcp_page),
            ("models", self.models_page),
            ("appearance", self.appearance_page),
            ("general", self.general_page),
            ("git", self.git_page),
            ("projects", self.projects_page),
        ):
            self.pages[key] = page
            scroll = QScrollArea()
            scroll.setObjectName("SettingsScroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.scrolls[key] = scroll
            self.stack.addWidget(scroll)

        self.providers_page.providers_changed.connect(self._providers_changed)
        self.general_page.settings_changed.connect(self.settings_changed)
        self.appearance_page.appearance_changed.connect(self.appearance_changed)
        self.models_page.models_changed.connect(self.providers_changed)
        self.projects_page.projects_changed.connect(self.projects_changed)
        self.git_page.open_git_requested.connect(self.open_git_requested)

        self._build_nav()
        self.show_category("providers")

    # -- construction -----------------------------------------------------

    def _build_rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("SettingsRail")
        rail.setFixedWidth(248)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(18, 20, 14, 14)
        rail_layout.setSpacing(12)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        pixmap = logo_pixmap(24)
        if not pixmap.isNull():
            logo.setPixmap(pixmap)
        logo.setFixedSize(24, 24)
        brand_row.addWidget(logo)
        brand_column = QVBoxLayout()
        brand_column.setSpacing(0)
        brand = QLabel("RepoPilot")
        brand.setObjectName("SettingsBrand")
        brand_column.addWidget(brand)
        sub = QLabel("Workspace settings")
        sub.setObjectName("SettingsBrandSub")
        brand_column.addWidget(sub)
        brand_row.addLayout(brand_column, 1)
        rail_layout.addLayout(brand_row)

        self.search = QLineEdit()
        self.search.setObjectName("SettingsSearch")
        self.search.setPlaceholderText("Find a setting")
        self.search.setClearButtonEnabled(True)
        self.search.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.search.textChanged.connect(self._build_nav)
        rail_layout.addWidget(self.search)

        self.nav = QListWidget()
        self.nav.setObjectName("SettingsNav")
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.nav.setSpacing(1)
        self.nav.currentRowChanged.connect(self._page_changed)
        rail_layout.addWidget(self.nav, 1)

        footer = QLabel("Everything here stays on this machine.\nKeys are stored in Credential Manager.")
        footer.setObjectName("SettingsFooter")
        footer.setWordWrap(True)
        rail_layout.addWidget(footer)
        return rail

    def _build_nav(self, query: str = "") -> None:
        needle = query.strip().casefold()
        current_key = self._current_key
        self.nav.blockSignals(True)
        self.nav.clear()
        first_row = -1
        current_row = -1
        for group in GROUP_ORDER:
            matches = [
                item
                for item in CATEGORIES
                if item[0] == group and (not needle or needle in item[2].casefold() or needle in item[1])
            ]
            if not matches:
                continue
            header = QListWidgetItem(group)
            header.setData(Qt.ItemDataRole.UserRole, "header")
            header.setFlags(Qt.ItemFlag.ItemIsEnabled)
            header.setSizeHint(QSize(0, 26))
            self.nav.addItem(header)
            for _, key, text, icon_name in matches:
                item = QListWidgetItem(icon(icon_name, theme.MUTED, 18), text)
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setSizeHint(QSize(0, 38))
                self.nav.addItem(item)
                row = self.nav.count() - 1
                if first_row < 0:
                    first_row = row
                if key == current_key:
                    current_row = row
        target = current_row if current_row >= 0 else first_row
        if target >= 0:
            self.nav.setCurrentRow(target)
        self.nav.blockSignals(False)

    # -- navigation -------------------------------------------------------

    def _row_for(self, key: str) -> int:
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == key:
                return row
        return -1

    def _page_changed(self, row: int) -> None:
        item = self.nav.item(row)
        if item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key or key == "header":
            return
        target_key = str(key)
        if target_key == self._current_key and self.stack.currentWidget() is not None:
            self._refresh_context(target_key)
            return
        self._current_key = target_key
        scroll = self.scrolls.get(target_key)
        if scroll is None:
            return
        self.stack.setCurrentWidget(scroll)
        self._refresh_context(target_key)
        self._reload(target_key)

    def _reload(self, key: str) -> None:
        if key == "providers":
            self.providers_page.reload()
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

    def _refresh_context(self, key: str) -> None:
        label = next((text for _, item_key, text, _ in CATEGORIES if item_key == key), "Settings")
        self.current_crumb.setText(label)
        try:
            status = self.ctx.mcp.status()
            enabled = bool(status.get("enabled"))
            running = bool(status.get("running"))
            stdio = str(status.get("transport")) == "stdio"
        except Exception:  # pragma: no cover - defensive UI path
            enabled = running = False
            stdio = False
        if running:
            text, color = "MCP running", theme.SUCCESS
        elif enabled and stdio:
            text, color = "MCP ready", theme.SUCCESS
        elif enabled:
            text, color = "MCP stopped", theme.WARNING
        else:
            text, color = "MCP off", theme.MUTED
        self.context_status.setText(text)
        self.context_dot.setStyleSheet(f"background-color: {color}; border-radius: 4px;")

    def show_category(self, key: str) -> None:
        self._current_key = key
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        self._build_nav()
        row = self._row_for(key)
        if row >= 0:
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(row)
            self.nav.blockSignals(False)
        scroll = self.scrolls.get(key)
        if scroll is not None:
            self.stack.setCurrentWidget(scroll)
        self._refresh_context(key)
        self._reload(key)

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        self._refresh_context(self._current_key)
        self._reload(self._current_key)

    def _providers_changed(self) -> None:
        self.models_page.reload()
        self.providers_changed.emit()
