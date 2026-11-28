"""Local configuration for the desktop application.

RepoPilot is a local-first desktop app. Data lives in ``.repopilot/`` next to
the repository unless ``REPOPILOT_DATA_DIR`` says otherwise. API keys never
live in this directory; they go to the Windows Credential Manager through
``keyring``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

APP_NAME = "RepoPilot"
APP_VERSION = "2.0.0"

ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = Path(
    os.getenv("REPOPILOT_DATA_DIR", str(ROOT / ".repopilot"))
).expanduser().resolve()
DB_PATH = DATA_DIR / "repopilot.db"

KEYRING_SERVICE = "repopilot"

CONTEXT_CHARS = int(os.getenv("REPOPILOT_CONTEXT_CHARS", "60000"))
MAX_ATTACHMENT_BYTES = int(os.getenv("REPOPILOT_MAX_ATTACHMENT_BYTES", "512000"))
MAX_ATTACHMENTS = int(os.getenv("REPOPILOT_MAX_ATTACHMENTS", "10"))

REQUEST_TIMEOUT = 300.0

# The local MCP endpoint is loopback-only. One source of truth prevents the
# server, lifecycle manager, client config generator and UI from disagreeing.
MCP_HOST = os.getenv("REPOPILOT_MCP_HOST", "127.0.0.1")
MCP_PORT_MIN = 1024
MCP_PORT_MAX = 65535
MCP_DEFAULT_PORT = int(os.getenv("REPOPILOT_MCP_PORT", "8765"))
if not MCP_PORT_MIN <= MCP_DEFAULT_PORT <= MCP_PORT_MAX:
    MCP_DEFAULT_PORT = 8765
MCP_ENDPOINT = f"/mcp"


def valid_mcp_port(value: Any) -> bool:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return False
    return MCP_PORT_MIN <= port <= MCP_PORT_MAX


def loopback_host(host: str) -> bool:
    return str(host).strip().lower() in {"127.0.0.1", "localhost", "::1"}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
