"""MCP Server settings: status, clients, approvals, tools and audit logs."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.mcp.manager import (
    CLIENT_CONFIG_PATHS,
    CLIENTS,
    client_config,
    connection_prompt,
)
from repopilot.mcp.service import MCPService

from . import theme
from .context import AppContext
from .icons import logo_pixmap
from .paths import asset_path
from .widgets import (
    badge,
    card,
    danger_button,
    divider,
    dot,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)


def client_pixmap(filename: str, size: int = 30) -> QPixmap:
    pixmap = QPixmap(str(asset_path(f"icons/{filename}")))
    if pixmap.isNull():
        return logo_pixmap(size)
    return pixmap.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class MCPTestWorker(QThread):
    done = Signal(dict)

    def __init__(self, ctx: AppContext, transport: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.transport = transport

    def run(self) -> None:
        self.done.emit(self.ctx.mcp.test_connection(self.transport))


class MCPConnectorWorker(QThread):
    """Run one connector action off the GUI thread."""

    done = Signal(str, str, dict)

    def __init__(
        self,
        ctx: AppContext,
        key: str,
        action: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.key = key
        self.action = action

    def run(self) -> None:
        try:
            method = getattr(self.ctx.mcp, f"connector_{self.action}")
            result = method(self.key)
        except Exception as exc:  # pragma: no cover - defensive UI path
            result = {
                "ok": False,
                "message": f"{type(exc).__name__}: {exc}",
                "category": "unknown",
                "suggestion": "Check the connector configuration and MCP diagnostics log.",
            }
        self.done.emit(self.key, self.action, dict(result))


class MCPPage(QWidget):
    """The MCP Server section inside RepoPilot settings."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._task: MCPTestWorker | None = None
        self._connector_task: MCPConnectorWorker | None = None
        self._connector_busy_key = ""
        self._connector_keys: tuple[str, ...] = ()
        self._connector_labels: dict[str, dict[str, QLabel]] = {}
        self._connector_dots: dict[str, QLabel] = {}
        self._connector_buttons: dict[str, dict[str, object]] = {}
        self._detections: dict[str, dict[str, Any]] = {}
        self._busy = False
        self._cli_path = ""
        self._approval_signature: tuple[str, ...] | None = None
        self._local_signature: tuple[Any, ...] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title_column.addWidget(label("MCP Server", "title"))
        title_column.addWidget(
            muted(
                "Let Claude Code, Cursor, Codex, OpenCode and Kilo Code use RepoPilot's "
                "project tools through the official Model Context Protocol.",
                wrap=True,
            )
        )
        head.addLayout(title_column, 1)
        self.docs_button = ghost_button("Setup guide")
        self.docs_button.clicked.connect(self._open_docs)
        head.addWidget(self.docs_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        # -- status -------------------------------------------------------
        status_card = card()
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(18, 16, 18, 16)
        status_layout.setSpacing(10)

        status_head = QHBoxLayout()
        self.status_dot = dot(theme.MUTED, 9)
        status_head.addWidget(self.status_dot)
        self.status_label = label("Disabled", "subtitle")
        status_head.addWidget(self.status_label)
        self.mode_badge = badge("STDIO")
        status_head.addWidget(self.mode_badge)
        status_head.addStretch(1)
        self.status_detail = muted("", wrap=True)
        status_head.addWidget(self.status_detail, 1)
        status_layout.addLayout(status_head)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.enable_button = primary_button("Enable MCP Server")
        self.enable_button.clicked.connect(self._toggle_enabled)
        controls.addWidget(self.enable_button)

        self.start_button = ghost_button("Start server")
        self.start_button.clicked.connect(self._start_server)
        controls.addWidget(self.start_button)

        self.stop_button = ghost_button("Stop server")
        self.stop_button.clicked.connect(self._stop_server)
        controls.addWidget(self.stop_button)

        self.test_button = ghost_button("Test MCP Connection")
        self.test_button.clicked.connect(self._test_connection)
        controls.addWidget(self.test_button)

        self.copy_button = ghost_button("Copy MCP Configuration")
        self.copy_button.clicked.connect(self._copy_current)
        controls.addWidget(self.copy_button)
        controls.addStretch(1)
        status_layout.addLayout(controls)

        setup = QHBoxLayout()
        setup.setSpacing(8)
        setup.addWidget(muted("OpenCode CLI", wrap=False))
        self.cli_dot = dot(theme.MUTED, 7)
        setup.addWidget(self.cli_dot)
        self.cli_value = label("Checking installed CLI…", "faint")
        self.cli_value.setStyleSheet(
            "font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 8pt;"
        )
        setup.addWidget(self.cli_value, 1)
        self.copy_cli_button = ghost_button("Copy path", "copy")
        self.copy_cli_button.setToolTip("Copy the CLI path used by the connector check")
        self.copy_cli_button.clicked.connect(self._copy_cli_path)
        setup.addWidget(self.copy_cli_button)
        status_layout.addLayout(setup)

        form = QHBoxLayout()
        form.setSpacing(8)
        form.addWidget(muted("Transport", wrap=False))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("STDIO · client-managed", "stdio")
        self.mode_combo.addItem("Streamable HTTP · loopback", "http")
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        form.addWidget(self.mode_combo)
        form.addSpacing(10)
        self.port_label = muted("HTTP port", wrap=False)
        form.addWidget(self.port_label)
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setFixedWidth(92)
        self.port_spin.editingFinished.connect(self._port_changed)
        form.addWidget(self.port_spin)
        form.addStretch(1)
        status_layout.addLayout(form)

        self.result_label = muted("", wrap=True)
        status_layout.addWidget(self.result_label)
        layout.addWidget(status_card)

        # -- connector status ---------------------------------------------
        connectors_card = card()
        connectors_layout = QVBoxLayout(connectors_card)
        connectors_layout.setContentsMargins(18, 16, 18, 16)
        connectors_layout.setSpacing(8)
        connectors_head = QHBoxLayout()
        connectors_head.addWidget(section("Apps & connector connections"))
        connectors_head.addStretch(1)
        self.installed_badge = badge("Checking apps…")
        connectors_head.addWidget(self.installed_badge)
        self.detect_button = ghost_button("Check again")
        self.detect_button.setToolTip(
            "Re-scan PATH, common app folders and client config files on this computer"
        )
        self.detect_button.clicked.connect(self._rescan_detection)
        connectors_head.addWidget(self.detect_button)
        self.connector_badge = badge("0 connected")
        connectors_head.addWidget(self.connector_badge)
        connectors_layout.addLayout(connectors_head)
        connectors_layout.addWidget(
            muted(
                "RepoPilot checks this computer for each supported app's CLI, desktop "
                "installation and config files. Test is enabled for detected apps and runs "
                "a real MCP handshake; Connected appears only after initialization succeeds.",
                wrap=True,
            )
        )
        self.connectors_box = QVBoxLayout()
        self.connectors_box.setSpacing(6)
        connectors_layout.addLayout(self.connectors_box)
        layout.addWidget(connectors_card)

        # -- tools --------------------------------------------------------
        tools_card = card()
        tools_layout = QVBoxLayout(tools_card)
        tools_layout.setContentsMargins(18, 16, 18, 16)
        tools_layout.setSpacing(10)
        tools_head = QHBoxLayout()
        tools_head.addWidget(section("Available tools"))
        tools_head.addStretch(1)
        tools_head.addWidget(badge("9 tools"))
        tools_layout.addLayout(tools_head)
        tools_layout.addWidget(
            muted(
                "Read-only tools never modify your project. Test execution is the only "
                "state-changing operation and always needs your approval.",
                wrap=True,
            )
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(9)
        tools = self.ctx.mcp.tool_definitions()
        for index, tool in enumerate(tools):
            cell = QWidget()
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(1)
            name = label(tool["name"], "subtitle")
            name.setStyleSheet("font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 9pt;")
            cell_layout.addWidget(name)
            desc = muted(tool["description"], wrap=True)
            cell_layout.addWidget(desc)
            access = faint_access(tool["access"])
            cell_layout.addWidget(access)
            grid.addWidget(cell, index // 2, index % 2)
        tools_layout.addLayout(grid)
        layout.addWidget(tools_card)

        # -- available projects ------------------------------------------
        projects_card = card()
        projects_layout = QVBoxLayout(projects_card)
        projects_layout.setContentsMargins(18, 16, 18, 16)
        projects_layout.setSpacing(8)
        projects_head = QHBoxLayout()
        projects_head.addWidget(section("Available projects"))
        projects_head.addStretch(1)
        self.authorized_count = badge("0")
        projects_head.addWidget(self.authorized_count)
        projects_layout.addLayout(projects_head)
        projects_layout.addWidget(
            muted(
                "Every attached project is available to MCP automatically. With one attached "
                "project, clients can omit project_id. Only indexed files can be read.",
                wrap=True,
            )
        )
        self.projects_box = QVBoxLayout()
        self.projects_box.setSpacing(5)
        projects_layout.addLayout(self.projects_box)
        layout.addWidget(projects_card)

        # -- approvals ----------------------------------------------------
        approvals_card = card()
        approvals_layout = QVBoxLayout(approvals_card)
        approvals_layout.setContentsMargins(18, 16, 18, 16)
        approvals_layout.setSpacing(8)
        approvals_head = QHBoxLayout()
        approvals_head.addWidget(section("Pending test approvals"))
        approvals_head.addStretch(1)
        self.approvals_badge = badge("0")
        approvals_head.addWidget(self.approvals_badge)
        approvals_layout.addLayout(approvals_head)
        approvals_layout.addWidget(
            muted(
                "A tool call cannot run tests until you approve its exact detected command here. "
                "Approvals expire after 15 minutes and are single-use.",
                wrap=True,
            )
        )
        self.approvals_box = QVBoxLayout()
        self.approvals_box.setSpacing(7)
        approvals_layout.addLayout(self.approvals_box)
        layout.addWidget(approvals_card)

        # -- local apps ----------------------------------------------------
        local_card = card()
        local_layout = QVBoxLayout(local_card)
        local_layout.setContentsMargins(18, 16, 18, 16)
        local_layout.setSpacing(8)
        local_head = QHBoxLayout()
        local_head.addWidget(section("Local Apps"))
        local_head.addStretch(1)
        self.local_badge = badge("0 applications")
        local_head.addWidget(self.local_badge)
        self.add_local_button = primary_button("Add local app")
        self.add_local_button.clicked.connect(self._add_local_app)
        local_head.addWidget(self.add_local_button)
        local_layout.addLayout(local_head)
        local_layout.addWidget(
            muted(
                "Connect your own local AI application to RepoPilot's MCP tools. HTTP "
                "endpoints bind to 127.0.0.1 only; each application gets its own bearer "
                "token, shown once and revocable here. Applications still only reach "
                "projects you authorized above, and running tests always needs your approval.",
                wrap=True,
            )
        )
        self.require_token_box = QCheckBox("Require a token for HTTP MCP clients")
        self.require_token_box.toggled.connect(self._require_token_toggled)
        local_layout.addWidget(self.require_token_box)
        self.local_apps_box = QVBoxLayout()
        self.local_apps_box.setSpacing(6)
        local_layout.addLayout(self.local_apps_box)
        self.local_empty_label = muted(
            "No local applications yet. Add one to generate a copyable client configuration.",
            wrap=True,
        )
        self.local_apps_box.addWidget(self.local_empty_label)
        local_layout.addWidget(
            muted(
                "Troubleshooting: confirm the MCP server is enabled over Streamable HTTP, "
                "the application uses the exact URL and token, and its connection log below "
                "shows the refused request. Remove the application to revoke access immediately.",
                wrap=True,
            )
        )
        layout.addWidget(local_card)

        # -- clients ------------------------------------------------------
        clients_card = card()
        clients_layout = QVBoxLayout(clients_card)
        clients_layout.setContentsMargins(18, 16, 18, 16)
        clients_layout.setSpacing(8)
        clients_layout.addWidget(section("Supported clients"))
        clients_layout.addWidget(
            muted(
                "Copy the configuration for the client you use. STDIO is launched by the client; "
                "Streamable HTTP needs the server started above.",
                wrap=True,
            )
        )
        self.connected_label = muted("Connected clients: none recorded yet.", wrap=True)
        clients_layout.addWidget(self.connected_label)
        for client in CLIENTS:
            clients_layout.addWidget(self._client_row(client))
        layout.addWidget(clients_card)

        # -- configuration ------------------------------------------------
        config_card = card()
        config_layout = QVBoxLayout(config_card)
        config_layout.setContentsMargins(18, 16, 18, 16)
        config_layout.setSpacing(8)
        config_head = QHBoxLayout()
        config_head.addWidget(section("Server configuration"))
        config_head.addStretch(1)
        self.copy_preview_button = ghost_button("Copy")
        self.copy_preview_button.clicked.connect(self._copy_current)
        config_head.addWidget(self.copy_preview_button)
        config_layout.addLayout(config_head)
        config_layout.addWidget(
            muted(
                "The configuration contains no API keys. It points at this RepoPilot installation "
                "and the same local database.",
                wrap=True,
            )
        )
        self.config_view = QPlainTextEdit()
        self.config_view.setReadOnly(True)
        self.config_view.setMinimumHeight(180)
        self.config_view.setMaximumHeight(260)
        config_layout.addWidget(self.config_view)
        layout.addWidget(config_card)

        # -- audit --------------------------------------------------------
        logs_card = card()
        logs_layout = QVBoxLayout(logs_card)
        logs_layout.setContentsMargins(18, 16, 18, 16)
        logs_layout.setSpacing(8)
        logs_head = QHBoxLayout()
        logs_head.addWidget(section("Tool audit log"))
        logs_head.addStretch(1)
        self.refresh_logs_button = ghost_button("Refresh")
        self.refresh_logs_button.clicked.connect(self._refresh_logs)
        logs_head.addWidget(self.refresh_logs_button)
        self.clear_logs_button = danger_button("Clear")
        self.clear_logs_button.clicked.connect(self._clear_logs)
        logs_head.addWidget(self.clear_logs_button)
        logs_layout.addLayout(logs_head)
        logs_layout.addWidget(
            muted(
                "Every tool call is recorded with a timestamp, client, status and safe arguments. "
                "File contents, search text and secrets are never logged.",
                wrap=True,
            )
        )
        self.logs_view = QPlainTextEdit()
        self.logs_view.setReadOnly(True)
        self.logs_view.setMinimumHeight(160)
        self.logs_view.setMaximumHeight(260)
        logs_layout.addWidget(self.logs_view)
        logs_layout.addWidget(muted("Server process log", wrap=False))
        self.server_log_view = QPlainTextEdit()
        self.server_log_view.setReadOnly(True)
        self.server_log_view.setMinimumHeight(72)
        self.server_log_view.setMaximumHeight(140)
        logs_layout.addWidget(self.server_log_view)
        layout.addWidget(logs_card)
        layout.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setInterval(2500)
        self._timer.timeout.connect(self._tick)
        self.reload()

    # -- lifecycle --------------------------------------------------------

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        self._timer.start()
        self.reload()
        self._refresh_approvals()
        self._refresh_logs()

    def hideEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        self._timer.stop()
        super().hideEvent(event)

    def shutdown(self) -> None:
        """Let a running connection test or connector action finish cleanly."""
        self._timer.stop()
        for task in (self._task, self._connector_task):
            if task is not None and task.isRunning():
                task.wait(35_000)

    def _tick(self) -> None:
        if self._busy:
            return
        self._refresh_status()
        self._refresh_connectors()
        self._refresh_approvals()
        self._refresh_logs()
        self._refresh_clients()
        self._refresh_local_apps()

    # -- local apps -------------------------------------------------------

    def _refresh_local_apps(self) -> None:
        store = self.ctx.mcp.local_apps
        apps = store.list()
        signature = (
            store.require_token(),
            tuple(
                (
                    app["id"],
                    app["name"],
                    app["transport"],
                    app["port"],
                    app["enabled"],
                    app["status"],
                    app["last_seen"],
                    app["token_hint"],
                )
                for app in apps
            ),
        )
        if signature == self._local_signature:
            return
        self._local_signature = signature
        while self.local_apps_box.count():
            item = self.local_apps_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.local_badge.setText(
            f"{len(apps)} application" + ("" if len(apps) == 1 else "s")
        )
        self.require_token_box.blockSignals(True)
        self.require_token_box.setChecked(store.require_token())
        self.require_token_box.blockSignals(False)
        if not apps:
            self.local_apps_box.addWidget(
                muted(
                    "No local applications yet. Add one to generate a copyable client "
                    "configuration.",
                    wrap=True,
                )
            )
            return
        for app in apps:
            self.local_apps_box.addWidget(self._local_app_row(app))

    def _local_app_row(self, app: dict[str, Any]) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(9)
        color = {
            "connected": theme.SUCCESS,
            "waiting": theme.WARNING,
            "disabled": theme.FAINT,
        }.get(str(app.get("status")), theme.MUTED)
        layout.addWidget(dot(color, 8))
        info = QVBoxLayout()
        info.setSpacing(1)
        info.addWidget(label(str(app.get("name")), "subtitle"))
        transport = "Streamable HTTP" if app.get("transport") == "http" else "STDIO"
        address = (
            f"127.0.0.1:{app.get('port')}" if app.get("transport") == "http" else "client-launched"
        )
        seen = str(app.get("last_seen") or "").replace("T", " ").replace("+00:00", "")
        detail = f"{transport} · {address} · token ••••{app.get('token_hint', '')}"
        if seen:
            detail += f" · last seen {seen}"
        info.addWidget(muted(detail, wrap=False))
        layout.addLayout(info, 1)

        enabled = QCheckBox("Enabled")
        enabled.setChecked(bool(app.get("enabled")))
        enabled.toggled.connect(
            lambda checked, app_id=str(app.get("id")): self._local_app_enabled(app_id, checked)
        )
        layout.addWidget(enabled)

        config_button = ghost_button("Config")
        config_button.setToolTip("Copy the MCP client configuration for this application")
        config_button.clicked.connect(
            lambda _=False, value=dict(app): self._show_local_config(value)
        )
        layout.addWidget(config_button)

        token_button = ghost_button("New token")
        token_button.setToolTip("Issue a new token; the previous one stops working")
        token_button.clicked.connect(
            lambda _=False, app_id=str(app.get("id")): self._rotate_local_token(app_id)
        )
        layout.addWidget(token_button)

        remove_button = danger_button("Remove")
        remove_button.clicked.connect(
            lambda _=False, app_id=str(app.get("id")): self._remove_local_app(app_id)
        )
        layout.addWidget(remove_button)
        return row

    def _add_local_app(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Add local application")
        form = QFormLayout(dialog)
        form.setContentsMargins(18, 16, 18, 12)
        name_edit = QLineEdit()
        name_edit.setPlaceholderText("My local AI agent")
        form.addRow("Application name", name_edit)
        transport_combo = QComboBox()
        transport_combo.addItem("Streamable HTTP · loopback", "http")
        transport_combo.addItem("STDIO · application launches the server", "stdio")
        form.addRow("Transport", transport_combo)
        port_spin = QSpinBox()
        port_spin.setRange(1024, 65535)
        port_spin.setValue(self.ctx.mcp.port())
        form.addRow("Port", port_spin)
        form.addRow(
            muted(
                "The token is generated once and cannot be shown again. "
                "HTTP stays on 127.0.0.1.",
                wrap=True,
            )
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            app, token = self.ctx.mcp.local_apps.add(
                name_edit.text(), transport_combo.currentData(), port_spin.value()
            )
        except ValueError as exc:
            toast_message(self, str(exc))
            return
        # Adding the first application switches HTTP to token-protected mode;
        # an already-running listener must be restarted to pick that up.
        if self.ctx.mcp.is_running() and self.ctx.mcp.transport() == "http":
            ok, message = self.ctx.mcp.ensure_running("local app added")
            if not ok:
                toast_message(self, f"Restart the MCP server: {message}")
        self._refresh_local_apps()
        self._show_local_config(app, token)

    def _require_token_toggled(self, checked: bool) -> None:
        self.ctx.mcp.local_apps.set_require_token(bool(checked))
        restart = self.ctx.mcp.is_running() and self.ctx.mcp.transport() == "http"
        if restart:
            ok, message = self.ctx.mcp.ensure_running("local app token requirement changed")
            if not ok:
                toast_message(self, message)
        self._refresh_local_apps()

    def _local_app_enabled(self, app_id: str, enabled: bool) -> None:
        self.ctx.mcp.local_apps.set_enabled(app_id, bool(enabled))
        self._refresh_local_apps()

    def _remove_local_app(self, app_id: str) -> None:
        answer = QMessageBox.question(
            self,
            "Remove local application",
            "Remove this application? Its token stops working immediately.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.ctx.mcp.local_apps.remove(app_id)
        self._refresh_local_apps()

    def _rotate_local_token(self, app_id: str) -> None:
        answer = QMessageBox.question(
            self,
            "Issue a new token",
            "The current token stops working immediately. Continue?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            app, token = self.ctx.mcp.local_apps.rotate_token(app_id)
        except KeyError:
            toast_message(self, "That application no longer exists.")
            self._refresh_local_apps()
            return
        self._refresh_local_apps()
        self._show_local_config(app, token)

    def _show_local_config(self, app: dict[str, Any], token: str = "") -> None:
        store = self.ctx.mcp.local_apps
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Connection configuration · {app.get('name')}")
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 12)
        layout.setSpacing(8)
        layout.addWidget(
            muted(
                "A new token is shown only in this dialog. Paste it into your application's "
                "secret storage, never into source control."
                if token
                else "Existing tokens are never displayed. Issue a new token to get a full "
                "configuration with credentials.",
                wrap=True,
            )
        )
        text = store.config_text(app, token) + "\n\n" + store.connection_examples(app, token)
        view = QPlainTextEdit(text)
        view.setReadOnly(True)
        view.setMinimumSize(680, 420)
        view.setStyleSheet("font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 9pt;")
        layout.addWidget(view)
        buttons = QHBoxLayout()
        copy_button = ghost_button("Copy configuration")
        copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(text))
        buttons.addWidget(copy_button)
        buttons.addStretch(1)
        close_button = ghost_button("Close")
        close_button.clicked.connect(dialog.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        dialog.exec()

    def refresh_theme(self) -> None:
        """Rebuild connector rows so their inline colours follow the palette."""

        self._connector_keys = ()
        self._refresh_connectors()

    def reload(self) -> None:
        service = MCPService(self.ctx.db)
        self.mode_combo.blockSignals(True)
        self.mode_combo.setCurrentIndex(0 if self.ctx.mcp.transport() == "stdio" else 1)
        self.mode_combo.blockSignals(False)
        self.port_spin.blockSignals(True)
        self.port_spin.setValue(self.ctx.mcp.port())
        self.port_spin.blockSignals(False)
        self._refresh_detection()
        self._refresh_status()
        self._refresh_client_setup()
        self._refresh_connectors()
        self._refresh_projects()
        self._refresh_approvals()
        self._refresh_logs()
        self._refresh_config()
        self._refresh_clients()
        self._refresh_local_apps()

    def _refresh_client_setup(self) -> None:
        detector = getattr(self.ctx.mcp, "opencode_cli_path", None)
        path = str(detector()) if callable(detector) else "opencode"
        self._cli_path = path
        found = path != "opencode"
        color = theme.SUCCESS if found else theme.WARNING
        self.cli_dot.setStyleSheet(f"background-color: {color}; border-radius: 4px;")
        self.cli_value.setToolTip(path)
        text = f"Detected · {path}" if found else "Not detected — using opencode from PATH"
        metrics = QFontMetrics(self.cli_value.font())
        self.cli_value.setText(metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, 520))
        self.copy_cli_button.setEnabled(found)

    def _copy_cli_path(self) -> None:
        if not self._cli_path:
            return
        QGuiApplication.clipboard().setText(self._cli_path)
        toast_message(self, "Copied OpenCode CLI path")

    def _refresh_status(self) -> None:
        status = self.ctx.mcp.status()
        enabled = bool(status["enabled"])
        running = bool(status["running"])
        transport = str(status["transport"])
        if not enabled:
            text = "Disabled"
            color = theme.MUTED
            detail = "Enable MCP to expose the tools to local clients."
        elif transport == "http" and running:
            text = "Server running"
            color = theme.SUCCESS
            detail = f"{status['endpoint']} · PID {status['pid']} · loopback only"
        elif transport == "http":
            text = "Enabled · HTTP stopped"
            color = theme.WARNING
            detail = f"Start the server to listen at {status['endpoint']}."
        else:
            text = "Enabled · STDIO ready"
            color = theme.SUCCESS
            detail = "Each MCP client launches its own stdio server on demand."
        self.status_dot.setStyleSheet(
            f"background-color: {color}; border-radius: 5px;"
        )
        self.status_label.setText(text)
        self.status_detail.setText(detail)
        self.mode_badge.setText("HTTP" if transport == "http" else "STDIO")
        self.enable_button.setText("Disable MCP Server" if enabled else "Enable MCP Server")
        self.enable_button.setProperty("variant", "danger" if enabled else "primary")
        self.enable_button.style().unpolish(self.enable_button)
        self.enable_button.style().polish(self.enable_button)
        self.start_button.setEnabled(enabled and transport == "http" and not running and not self._busy)
        self.stop_button.setEnabled(running and not self._busy)
        self.test_button.setEnabled(enabled and not self._busy)
        self.mode_combo.setEnabled(not running)
        self.port_spin.setEnabled(transport == "http" and not running)
        self.port_spin.setVisible(transport == "http")
        self.port_label.setVisible(transport == "http")
        self._refresh_config()

    def _refresh_detection(self) -> None:
        detector = getattr(self.ctx.mcp, "detected_clients", None)
        rows: list[dict[str, Any]] = []
        if callable(detector):
            try:
                rows = [dict(row) for row in detector()]
            except Exception:
                rows = []
        self._detections = {
            str(row.get("key") or ""): row for row in rows if row.get("key")
        }
        if not rows:
            self.installed_badge.setText("Apps not checked")
            return
        installed = sum(1 for row in rows if row.get("installed"))
        configured = sum(1 for row in rows if row.get("status") == "configured")
        text = f"{installed} installed"
        if configured:
            text += f" · {configured} config only"
        self.installed_badge.setText(text)

    def _rescan_detection(self) -> None:
        self._refresh_detection()
        self._refresh_connectors()

    def _connector_row(self, key: str, name: str) -> QWidget:
        row = QFrame()
        row.setObjectName("ConnectorRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(14, 10, 10, 10)
        layout.setSpacing(12)

        client = next((item for item in CLIENTS if item["key"] == key), None)
        if client is not None:
            app_icon = QLabel()
            app_icon.setFixedSize(30, 30)
            app_icon.setPixmap(client_pixmap(str(client["icon"]), 26))
            app_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            app_icon.setStyleSheet("background-color: #F4F4F5; border-radius: 8px;")
            app_icon.setToolTip(name)
            layout.addWidget(app_icon, 0, Qt.AlignmentFlag.AlignTop)

        state_dot = dot(theme.MUTED, 8)
        layout.addWidget(state_dot, 0, Qt.AlignmentFlag.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = label(name, "subtitle")
        title_row.addWidget(title)
        status_label = QLabel("Disconnected")
        status_label.setStyleSheet(f"font-size: 8pt; color: {theme.MUTED};")
        title_row.addWidget(status_label)
        title_row.addStretch(1)
        info.addLayout(title_row)
        detected = QLabel("Checking installation…")
        detected.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
        info.addWidget(detected)
        meta = muted("0 tools · no handshake yet", wrap=False)
        meta.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT}; background: transparent;")
        info.addWidget(meta)
        detail = muted("", wrap=False)
        detail.setStyleSheet(f"font-size: 8pt; color: {theme.MUTED}; background: transparent;")
        detail.setVisible(False)
        info.addWidget(detail)
        layout.addLayout(info, 1)

        actions = QHBoxLayout()
        actions.setSpacing(2)
        buttons: dict[str, object] = {}
        for action, text in (
            ("connect", "Connect"),
            ("disconnect", "Disconnect"),
            ("reconnect", "Reconnect"),
            ("test", "Test"),
        ):
            button = ghost_button(text)
            button.setToolTip(f"{text} this connector")
            button.clicked.connect(
                lambda _checked=False, item_key=key, item_action=action: (
                    self._connector_action(item_key, item_action)
                )
            )
            buttons[action] = button
            actions.addWidget(button)
        layout.addLayout(actions)

        self._connector_labels[key] = {
            "name": title,
            "status": status_label,
            "detected": detected,
            "meta": meta,
            "detail": detail,
        }
        self._connector_dots[key] = state_dot
        self._connector_buttons[key] = buttons
        return row

    def _refresh_connectors(self) -> None:
        configs = self.ctx.mcp.connector_configs()
        keys = tuple(str(config["key"]) for config in configs)
        if keys != self._connector_keys:
            self._connector_labels = {}
            self._connector_buttons = {}
            self._connector_dots = {}
            while self.connectors_box.count():
                item = self.connectors_box.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
            for config in configs:
                self.connectors_box.addWidget(
                    self._connector_row(str(config["key"]), str(config["name"]))
                )
            self._connector_keys = keys

        states = {str(state["key"]): state for state in self.ctx.mcp.connector_states()}
        enabled = self.ctx.mcp.enabled()
        connected_count = 0
        colors = {
            "connected": theme.SUCCESS,
            "connecting": theme.WARNING,
            "reconnecting": theme.WARNING,
            "failed": theme.DANGER,
            "disconnecting": theme.MUTED,
            "disabled": theme.FAINT,
            "disconnected": theme.MUTED,
        }

        for key in self._connector_keys:
            state = states.get(key, {})
            status = str(state.get("status") or "disconnected")
            if not enabled:
                status = "disabled"
            labels = self._connector_labels.get(key)
            if labels is None:
                continue
            detected = self._detections.get(key)
            if detected is not None:
                installed = bool(detected.get("installed"))
                configured = bool(detected.get("configured"))
                evidence = str(detected.get("evidence") or "")
                if installed:
                    detection_text = f"Installed · {evidence}" if evidence else "Installed"
                    detection_color = theme.SUCCESS
                elif configured:
                    detection_text = "Config found · app or CLI not on PATH"
                    detection_color = theme.WARNING
                else:
                    detection_text = "Not installed on this computer"
                    detection_color = theme.FAINT
                metrics = QFontMetrics(labels["detected"].font())
                labels["detected"].setText(
                    metrics.elidedText(
                        detection_text, Qt.TextElideMode.ElideMiddle, 520
                    )
                )
                labels["detected"].setStyleSheet(
                    f"font-size: 8pt; color: {detection_color};"
                )
                detection_tip = str(detected.get("detail") or "")
                if evidence:
                    detection_tip += f"\n{evidence}"
                labels["detected"].setToolTip(detection_tip.strip())
                labels["detected"].setVisible(True)
            else:
                labels["detected"].setVisible(False)
            color = colors.get(status, theme.MUTED)
            if status == "connected":
                connected_count += 1
            last_success = str(state.get("last_success") or "")
            last_success = last_success.replace("T", " ").replace("+00:00", "")
            tools = [str(tool) for tool in state.get("tools") or []]
            result = dict(state.get("result") or {})
            message = str(result.get("message") or state.get("error") or "").strip()
            suggestion = str(result.get("suggestion") or "").strip()

            labels["status"].setText(status.replace("_", " ").title())
            labels["status"].setStyleSheet(f"font-size: 8pt; color: {color};")
            meta = f"{len(tools)} tool{'s' if len(tools) != 1 else ''}"
            meta += f" · last success {last_success}" if last_success else " · no handshake yet"
            labels["meta"].setText(meta)
            if tools:
                labels["meta"].setToolTip(", ".join(tools[:30]))
            labels["detail"].setText(message.replace("\n", " ")[:200])
            labels["detail"].setVisible(bool(message))
            labels["detail"].setStyleSheet(f"font-size: 8pt; color: {color};")
            tooltip = message
            if suggestion:
                tooltip = f"{message}\n\nRecovery: {suggestion}"
            for widget in (*labels.values(), self._connector_dots[key]):
                widget.setToolTip(tooltip)
            self._connector_dots[key].setStyleSheet(
                f"background-color: {color}; border-radius: 4px;"
            )

            busy_key = self._connector_busy_key == key
            missing = bool(detected) and not detected.get("installed")
            client = next((item for item in CLIENTS if item["key"] == key), None)
            client_name = str(client["name"]) if client else key
            for action, button in self._connector_buttons.get(key, {}).items():
                allowed = enabled and not busy_key and not self._busy
                if action == "test" and missing:
                    allowed = False
                    button.setToolTip(
                        f"{client_name} was not detected. Install it, then use Check again."
                    )
                elif action == "test":
                    button.setToolTip(f"Test the {client_name} MCP handshake")
                button.setEnabled(allowed)

        self.connector_badge.setText(f"{connected_count} connected")

    def _refresh_projects(self) -> None:
        while self.projects_box.count():
            item = self.projects_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        projects = self.ctx.db.list_projects()
        self.authorized_count.setText(str(len(projects)))
        if not projects:
            self.projects_box.addWidget(
                muted("No projects are attached yet. Attach one in Projects first.", wrap=True)
            )
            return
        for project in projects:
            row = QFrame()
            row.setObjectName("ProjectRow")
            row.setToolTip(str(project.get("root_path") or ""))
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(10, 7, 10, 7)
            row_layout.setSpacing(8)
            row_layout.addWidget(
                label(f"{project.get('name')}  ·  {project.get('file_count', 0)} files", "body")
            )
            row_layout.addStretch(1)
            row_layout.addWidget(badge("Auto"))
            self.projects_box.addWidget(row)

    def _refresh_approvals(self) -> None:
        approvals = self.ctx.mcp.approvals()
        signature = tuple(str(item.get("id")) for item in approvals)
        self.approvals_badge.setText(str(len(approvals)))
        if signature == self._approval_signature:
            return
        self._approval_signature = signature
        while self.approvals_box.count():
            item = self.approvals_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not approvals:
            self.approvals_box.addWidget(
                muted("No pending test approvals. MCP clients will request one when needed.", wrap=True)
            )
            return
        for approval in approvals:
            project = self.ctx.db.get_project(str(approval.get("project_id") or ""))
            project_name = project.get("name") if project else approval.get("project_id")
            row = QWidget()
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)
            top = QHBoxLayout()
            top.addWidget(label(approval.get("command", ""), "subtitle"), 1)
            approve = primary_button("Approve")
            approve.clicked.connect(
                lambda _checked=False, approval_id=approval["id"]: self._decide_approval(
                    approval_id, True
                )
            )
            deny = danger_button("Deny")
            deny.clicked.connect(
                lambda _checked=False, approval_id=approval["id"]: self._decide_approval(
                    approval_id, False
                )
            )
            top.addWidget(approve)
            top.addWidget(deny)
            row_layout.addLayout(top)
            row_layout.addWidget(
                muted(
                    f"Project: {project_name} · plan: {approval.get('plan_id')} · "
                    f"expires {approval.get('expires_at')}",
                    wrap=True,
                )
            )
            self.approvals_box.addWidget(row)
            self.approvals_box.addWidget(divider())

    def _refresh_config(self) -> None:
        self.config_view.setPlainText(self.ctx.mcp.configuration_preview())

    def _refresh_clients(self) -> None:
        clients = self.ctx.mcp.connected_clients()
        if clients:
            self.connected_label.setText("Connected clients: " + " · ".join(clients))
        else:
            self.connected_label.setText("Connected clients: none recorded yet.")

    def _refresh_logs(self) -> None:
        rows = self.ctx.db.list_mcp_audit(limit=60)
        lines: list[str] = []
        for row in rows:
            args = json.dumps(row.get("args") or {}, ensure_ascii=False)
            if len(args) > 220:
                args = args[:217] + "…"
            message = str(row.get("message") or "").replace("\n", " ")[:220]
            line = (
                f"{row.get('created_at', '')}  {row.get('status', ''):<16}  "
                f"{row.get('tool', ''):<30}  {row.get('client', '')}"
            )
            if message:
                line += f"\n    {message}"
            if args and args != "{}":
                line += f"\n    {args}"
            lines.append(line)
        self.logs_view.setPlainText("\n".join(lines) if lines else "No MCP tool calls recorded yet.")
        server_log = self.ctx.mcp.logs_tail(2500)
        self.server_log_view.setPlainText(
            server_log
            if server_log.strip()
            else "No HTTP server output yet. STDIO diagnostics are managed by the client."
        )

    # -- client rows ------------------------------------------------------

    def _client_row(self, client: dict[str, str]) -> QWidget:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 5, 0, 5)
        row_layout.setSpacing(10)
        icon_label = QLabel()
        icon_label.setFixedSize(34, 34)
        icon_label.setPixmap(client_pixmap(client["icon"], 30))
        icon_label.setScaledContents(False)
        icon_label.setStyleSheet("background-color: #F4F4F5; border-radius: 8px;")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row_layout.addWidget(icon_label)
        details = QVBoxLayout()
        details.setSpacing(1)
        details.addWidget(label(client["name"], "subtitle"))
        details.addWidget(muted(f"{client['config']} · {client['transports']}", wrap=True))
        row_layout.addLayout(details, 1)
        stdio = ghost_button("Copy STDIO")
        stdio.clicked.connect(
            lambda _checked=False, key=client["key"]: self._copy_client(key, "stdio")
        )
        http_button = ghost_button("Copy HTTP")
        http_button.clicked.connect(
            lambda _checked=False, key=client["key"]: self._copy_client(key, "http")
        )
        docs = ghost_button("Docs")
        docs.clicked.connect(lambda _checked=False, url=client["docs"]: self._open_url(url))
        row_layout.addWidget(stdio)
        row_layout.addWidget(http_button)
        if client["key"] in CLIENT_CONFIG_PATHS:
            install = primary_button("Install config")
            install.setToolTip("Add RepoPilot to this client's user config (STDIO)")
            install.clicked.connect(
                lambda _checked=False, key=client["key"]: self._install_config(key)
            )
            row_layout.addWidget(install)
        row_layout.addWidget(docs)
        return row

    # -- actions ----------------------------------------------------------

    def _toggle_enabled(self) -> None:
        enabled = self.ctx.mcp.enabled()
        if enabled:
            self.ctx.mcp.stop()
            self.ctx.mcp.set_enabled(False)
            self._set_result("MCP server disabled. Local clients can no longer call it.", theme.MUTED)
        else:
            self.ctx.mcp.set_enabled(True)
            # Auto-start HTTP server if not already running
            if self.ctx.mcp.transport() == "http" and not self.ctx.mcp.is_running():
                ok, message = self.ctx.mcp.start()
                self._set_result(message, theme.SUCCESS if ok else theme.DANGER)
            elif self.ctx.mcp.transport() == "http" and self.ctx.mcp.is_running():
                self._set_result("MCP Server is already running.", theme.SUCCESS)
            else:
                self._set_result(
                    "MCP enabled. STDIO is ready; clients launch the server on demand.",
                    theme.SUCCESS,
                )
        self.reload()

    def _start_server(self) -> None:
        if self._busy:
            return
        self._set_busy(True, "Starting MCP server…")
        ok, message = self.ctx.mcp.start()
        self._set_busy(False)
        self._set_result(message, theme.SUCCESS if ok else theme.DANGER)
        self.reload()
        if ok:
            toast_message(self, "MCP Streamable HTTP server started.")

    def _stop_server(self) -> None:
        self.ctx.mcp.stop()
        self._set_result("MCP Streamable HTTP server stopped.", theme.MUTED)
        self.reload()

    def _mode_changed(self) -> None:
        if self.ctx.mcp.is_running():
            self.ctx.mcp.stop()
        self.ctx.mcp.set_transport(str(self.mode_combo.currentData() or "stdio"))
        self.reload()

    def _port_changed(self) -> None:
        port = int(self.port_spin.value())
        if port != self.ctx.mcp.port():
            if self.ctx.mcp.is_running():
                self.ctx.mcp.stop()
            self.ctx.mcp.set_port(port)
            self.reload()

    def _decide_approval(self, approval_id: str, approved: bool) -> None:
        self.ctx.db.decide_mcp_approval(approval_id, approved)
        # A None signature forces a rebuild even when this was the last row.
        self._approval_signature = None
        self._refresh_approvals()
        self._set_result(
            "Test approval granted. The MCP client must retry with its approval_id."
            if approved
            else "Test approval denied.",
            theme.SUCCESS if approved else theme.WARNING,
        )

    def _copy_client(self, client: str, transport: str) -> None:
        QGuiApplication.clipboard().setText(
            client_config(client, transport, self.ctx.mcp.port())
        )
        toast_message(self, f"Copied {client} {transport.upper()} MCP configuration.")

    def _install_config(self, client: str) -> None:
        try:
            ok, message = self.ctx.mcp.install_client_config(client, "stdio")
        except Exception as exc:  # pragma: no cover - defensive UI path
            ok, message = False, f"Could not install config: {exc}"
        self._set_result(message, theme.SUCCESS if ok else theme.DANGER)
        toast_message(self, message)

    def _copy_current(self) -> None:
        QGuiApplication.clipboard().setText(
            self.ctx.mcp.config("claude", self.ctx.mcp.transport())
        )
        toast_message(self, "Copied Claude Code MCP configuration for the selected transport.")

    def _test_connection(self) -> None:
        if self._busy:
            return
        if not self.ctx.mcp.enabled():
            QMessageBox.information(self, "MCP disabled", "Enable the MCP server first.")
            return
        if not self.ctx.mcp.is_running():
            QMessageBox.information(self, "MCP not running", "Start the MCP server before testing the connection.")
            return
        self._set_busy(True, "Testing MCP connection…")
        task = MCPTestWorker(self.ctx, self.ctx.mcp.transport(), self)
        task.done.connect(self._test_done)
        task.finished.connect(lambda: self._clear_task(task))
        self._task = task
        task.start()

    def _test_done(self, result: dict[str, Any]) -> None:
        ok = bool(result.get("ok"))
        message = str(result.get("message") or "MCP test completed.")
        tools = result.get("tools") or []
        if tools:
            message += f"\n{len(tools)} tools available: " + ", ".join(str(item) for item in tools)
        self._set_result(message, theme.SUCCESS if ok else theme.DANGER)
        self._set_busy(False)
        self._refresh_status()
        self._refresh_logs()

    def _clear_task(self, task: MCPTestWorker) -> None:
        task.deleteLater()
        self._task = None
        self._set_busy(False)
        self._refresh_status()

    # -- connector actions ------------------------------------------------

    def _connector_name(self, key: str) -> str:
        for config in self.ctx.mcp.connector_configs():
            if str(config.get("key")) == key:
                return str(config.get("name") or key)
        return key

    def _show_connect_prompt(self, key: str) -> None:
        name = self._connector_name(key)
        maker = getattr(self.ctx.mcp, "connection_prompt", None)
        prompt = (
            str(maker(key))
            if callable(maker)
            else connection_prompt(key, "http", int(self.ctx.mcp.port()))
        )
        QGuiApplication.clipboard().setText(prompt)

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Connect {name}")
        dialog.setModal(True)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(label("Copied to clipboard — paste this in your agent.", "subtitle"))
        layout.addWidget(
            muted(
                "This prompt includes the HTTP config for this provider and asks the agent "
                "to report status after each verification step.",
                wrap=True,
            )
        )
        text = QPlainTextEdit(prompt)
        text.setReadOnly(True)
        text.setMinimumSize(560, 320)
        text.setStyleSheet(
            "font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 8pt;"
        )
        layout.addWidget(text, 1)

        buttons = QDialogButtonBox()
        copy_button = ghost_button("Copy again")
        copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(prompt))
        buttons.addButton(copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(680, 520)
        dialog.exec()

    def _connector_action(self, key: str, action: str) -> None:
        if self._connector_task is not None and self._connector_task.isRunning():
            return
        if not self.ctx.mcp.enabled():
            QMessageBox.information(self, "MCP disabled", "Enable MCP before using connectors.")
            return
        if action == "connect":
            self._show_connect_prompt(key)
        self._connector_busy_key = key
        self._refresh_connectors()
        label = {
            "connect": "Connecting",
            "disconnect": "Disconnecting",
            "reconnect": "Reconnecting",
            "test": "Testing connection",
        }.get(action, "Working")
        self._set_result(f"{label} for {key}…", theme.MUTED)
        task = MCPConnectorWorker(self.ctx, key, action, self)
        task.done.connect(self._connector_done)
        task.finished.connect(lambda: self._clear_connector_task(task))
        self._connector_task = task
        task.start()

    def _connector_done(self, key: str, action: str, result: dict[str, Any]) -> None:
        ok = bool(result.get("ok"))
        message = str(result.get("message") or "Connector action completed.")
        suggestion = str(result.get("suggestion") or "")
        if suggestion and not ok:
            message += f"\nRecovery: {suggestion}"
        color = theme.SUCCESS if ok else theme.DANGER
        if action == "disconnect" and ok:
            color = theme.MUTED
        self._set_result(message, color)
        self._refresh_status()
        self._refresh_connectors()
        self._refresh_logs()

    def _clear_connector_task(self, task: MCPConnectorWorker) -> None:
        task.deleteLater()
        if self._connector_task is task:
            self._connector_task = None
            self._connector_busy_key = ""
            self._refresh_connectors()

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        for button in (
            self.enable_button,
            self.start_button,
            self.stop_button,
            self.test_button,
        ):
            button.setEnabled(not busy)
        if message:
            self._set_result(message, theme.MUTED)
        self._refresh_connectors()
        if not busy:
            self._refresh_status()

    def _set_result(self, text: str, color: str = theme.MUTED) -> None:
        self.result_label.setText(text)
        self.result_label.setStyleSheet(f"color: {color};")

    def _clear_logs(self) -> None:
        if not self.ctx.db.list_mcp_audit(1):
            return
        self.ctx.db.clear_mcp_audit()
        self._refresh_logs()
        self._refresh_clients()
        toast_message(self, "MCP audit log cleared.")

    def _open_docs(self) -> None:
        path = self.ctx.mcp.docs_path()
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            QMessageBox.information(
                self,
                "MCP setup guide",
                "The setup guide is at docs/MCP.md in the RepoPilot folder.",
            )

    @staticmethod
    def _open_url(url: str) -> None:
        QDesktopServices.openUrl(QUrl(url))


def faint_access(access: str) -> QLabel:
    widget = QLabel(access)
    widget.setStyleSheet(
        f"color: {theme.WARNING if 'approval' in access else theme.FAINT}; font-size: 8pt;"
    )
    return widget
