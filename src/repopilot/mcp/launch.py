"""Build the command that starts the MCP server.

A frozen build must not be launched with ``-m repopilot.mcp.server``: the
PyInstaller bootloader ignores module arguments and starts the GUI again, which
then autostarts another MCP server and another GUI. Packaged builds therefore
use a dedicated ``--mcp-server`` flag that ``main.py`` dispatches before Qt.
"""

from __future__ import annotations

import sys

FROZEN_FLAG = "--mcp-server"


def server_command(
    transport: str = "stdio",
    host: str = "",
    port: int | None = None,
) -> list[str]:
    """Return argv for the MCP server, correct for source and frozen runs."""

    if getattr(sys, "frozen", False):
        parts = [sys.executable, FROZEN_FLAG]
    else:
        parts = [sys.executable, "-m", "repopilot.mcp.server"]
    parts += ["--transport", transport]
    if host:
        parts += ["--host", host]
    if port is not None:
        parts += ["--port", str(port)]
    return parts


def stdio_command() -> list[str]:
    return server_command("stdio")


__all__ = ["FROZEN_FLAG", "server_command", "stdio_command"]
