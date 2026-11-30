"""Settings: a categorized desktop workspace built from real, working controls."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainterPath, QRegion, QShortcut
from PySide6.QtWidgets import (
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
from .about_page import AboutPage
from .advanced_page import AdvancedPage
from .appearance_page import AppearancePage
from .context import AppContext
from .git_settings_page import GitSettingsPage
from .icons import icon, logo_pixmap
from .mcp_page import MCPPage
from .storage_page import StoragePage


from .project_settings_page import ProjectSettingsPage
from .provider_settings import ProviderSettingsPage
from .settings_page import SettingsPage
# group, key, label, icon
CATEGORIES = [
    ("Application", "general", "General", "settings"),
    ("Application", "appearance", "Appearance", "moon"),
    ("AI & Providers", "providers", "Providers", "key"),
    ("Agents & MCP", "mcp", "MCP & Agents", "server"),
    ("Workspace", "projects", "Projects", "folder"),
    ("Workspace", "git", "Git", "git-branch"),
    ("System", "storage", "Storage & Data", "database"),
    ("System", "advanced", "Advanced", "sliders"),
    ("System", "about", "About RepoPilot", "info"),
]

GROUP_ORDER = ("Application", "AI & Providers", "Agents & MCP", "Workspace", "System")

# key: (heading, description, extra search words)
CATEGORY_META = {
    "general": (
        "General",
        "Workspace defaults and how much project context each request may use.",
        "startup mode scan context budget",
    ),
    "appearance": (
        "Appearance",
        "Theme, accent colour, text size, motion and interface options.",
        "dark light accent font density animation sidebar",
    ),
    "providers": (
        "Providers",
        "API connections, credentials and connection tests. Keys stay in the "
        "Credential Manager.",
        "api key endpoint connection credentials",
    ),


    "mcp": (
        "MCP & Agents",
        "MCP server status, coding agents, tool availability and approvals.",
        "agent tools connector approvals server",
    ),
    "projects": (
        "Projects",
        "Attached project folders, project settings, re-indexing and removal.",
        "workspace folder attach index",
    ),
    "git": (
        "Git",
        "Repository diagnostics and the identity RepoPilot commits with.",
        "branch commit remote repository",
    ),
    "storage": (
        "Storage & Data",
        "Database location, stored counts and creating a fresh database.",
        "database data folder backup history cache",
    ),
    "advanced": (
        "Advanced",
        "Scanning ignores, test timeout and lower-level behaviour.",
        "ignored folders test timeout developer",
    ),
    "about": (
        "About RepoPilot",
        "Version, runtime and local diagnostics for this installation.",
        "version license update python qt",
    ),
}

DEFAULT_CATEGORY = "general"


class SettingsWindow(QWidget):
    providers_changed = Signal()
    settings_changed = Signal()
    appearance_changed = Signal()
    projects_changed = Signal()
    open_git_requested = Signal(str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._current_key = DEFAULT_CATEGORY
        self.setObjectName("SettingsPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("Settings")
        self.setMinimumSize(720, 520)
        self.resize(1120, 760)
        self._escape = QShortcut(QKeySequence("Escape"), self)
        self._escape.activated.connect(self.close)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_rail())

        content = QWidget()
        content.setObjectName("SettingsContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        context_bar = QFrame()
        context_bar.setObjectName("SettingsContextBar")
        context_layout = QVBoxLayout(context_bar)
        context_layout.setContentsMargins(28, 14, 20, 13)
        context_layout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        breadcrumb = QLabel("Settings")
        breadcrumb.setObjectName("SettingsBreadcrumb")
        top_row.addWidget(breadcrumb)
        self.current_crumb = QLabel("General")
        self.current_crumb.setObjectName("SettingsCurrent")
        top_row.addWidget(self.current_crumb)
        top_row.addStretch(1)

        self.context_dot = QLabel()
        self.context_dot.setObjectName("SettingsStatusDot")
        self.context_dot.setFixedSize(7, 7)
        top_row.addWidget(self.context_dot)
        self.context_status = QLabel("MCP off")
        self.context_status.setObjectName("SettingsStatusChip")
        top_row.addWidget(self.context_status)
        context_layout.addLayout(top_row)

        self.current_description = QLabel("")
        self.current_description.setObjectName("SettingsDescription")
        self.current_description.setWordWrap(True)
        context_layout.addWidget(self.current_description)
        content_layout.addWidget(context_bar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("SettingsStack")
        content_layout.addWidget(self.stack, 1)
        layout.addWidget(content, 1)

        self.pages: dict[str, QWidget] = {}
        self.providers_page = ProviderSettingsPage(ctx)


        self.appearance_page = AppearancePage(ctx)
        self.general_page = SettingsPage(ctx)
        self.projects_page = ProjectSettingsPage(ctx)
        self.mcp_page = MCPPage(ctx)
        self.git_page = GitSettingsPage(ctx)
        self.storage_page = StoragePage(ctx)
        self.advanced_page = AdvancedPage(ctx)
        self.about_page = AboutPage(ctx)

        self.scrolls: dict[str, QScrollArea] = {}
        for key, page in (
            ("general", self.general_page),
            ("appearance", self.appearance_page),
            ("providers", self.providers_page),
            ("mcp", self.mcp_page),
            ("projects", self.projects_page),
            ("git", self.git_page),
            ("storage", self.storage_page),
            ("advanced", self.advanced_page),
            ("about", self.about_page),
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
        self.advanced_page.settings_changed.connect(self.settings_changed)
        self.appearance_page.appearance_changed.connect(self.appearance_changed)


        self.projects_page.projects_changed.connect(self.projects_changed)

        self._build_nav()
        self.show_category(DEFAULT_CATEGORY)

    # -- rail -------------------------------------------------------------

    def _build_rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("SettingsRail")
        rail.setFixedWidth(268)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(18, 20, 14, 16)
        rail_layout.setSpacing(10)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        pixmap = logo_pixmap(26)
        if not pixmap.isNull():
            logo.setPixmap(pixmap)
        logo.setFixedSize(26, 26)
        brand_row.addWidget(logo)
        brand_column = QVBoxLayout()
        brand_column.setSpacing(0)
        brand = QLabel("RepoPilot")
        brand.setObjectName("SettingsBrand")
        brand_column.addWidget(brand)
        sub = QLabel("Settings")
        sub.setObjectName("SettingsBrandSub")
        brand_column.addWidget(sub)
        brand_row.addLayout(brand_column, 1)
        rail_layout.addLayout(brand_row)
        rail_layout.addSpacing(4)

        self.search = QLineEdit()
        self.search.setObjectName("SettingsSearch")
        self.search.setPlaceholderText("Search settings")
        self.search.setClearButtonEnabled(True)
        self.search.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.search.textChanged.connect(self._build_nav)
        self.search.returnPressed.connect(self._focus_first_match)
        rail_layout.addWidget(self.search)

        self.nav = QListWidget()
        self.nav.setObjectName("SettingsNav")
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.nav.setSpacing(2)
        self.nav.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.nav.currentRowChanged.connect(self._page_changed)
        rail_layout.addWidget(self.nav, 1)

        footer = QLabel(
            "Everything here stays on this machine.\nKeys are stored in Credential Manager."
        )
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
            matches = []
            for item in CATEGORIES:
                if item[0] != group:
                    continue
                meta = CATEGORY_META.get(item[1], ("", "", ""))
                haystack = f"{item[2]} {meta[1]} {meta[2]}".casefold()
                if not needle or needle in haystack:
                    matches.append(item)
            if not matches:
                continue
            header = QListWidgetItem(group.upper())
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
        if first_row < 0 and needle:
            empty = QListWidgetItem("No matching settings")
            empty.setData(Qt.ItemDataRole.UserRole, "header")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            empty.setSizeHint(QSize(0, 34))
            self.nav.addItem(empty)
        target = current_row if current_row >= 0 else first_row
        if target >= 0:
            self.nav.setCurrentRow(target)
        self.nav.blockSignals(False)

    # -- navigation -------------------------------------------------------

    def _focus_first_match(self) -> None:
        row = self.nav.currentRow()
        item = self.nav.item(row)
        if item is None or item.data(Qt.ItemDataRole.UserRole) in (None, "header"):
            return
        self.nav.setCurrentRow(row)
        self.nav.setFocus()
        self._page_changed(row)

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
        page = self.pages.get(key)
        for name in ("reload", "reload_projects"):
            method = getattr(page, name, None)
            if callable(method):
                method()
                return

    def _refresh_context(self, key: str) -> None:
        meta = CATEGORY_META.get(key, ("Settings", "", ""))
        self.current_crumb.setText(meta[0])
        self.current_description.setText(meta[1])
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
        key = key if key in self.pages else DEFAULT_CATEGORY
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
        self.apply_rounding()
        self._refresh_context(self._current_key)
        self._reload(self._current_key)

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        self.apply_rounding()

    def apply_rounding(self) -> None:
        """Clip the panel to a soft rounded rectangle instead of sharp corners."""

        rect = self.rect()
        if rect.width() < 2 or rect.height() < 2:
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 22.0, 22.0)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def closeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        host = self.window()
        hide = getattr(host, "_close_settings_panel", None)
        if callable(hide):
            hide()
        super().closeEvent(event)

    def _providers_changed(self) -> None:
        self.providers_page.reload()
        self.providers_changed.emit()
