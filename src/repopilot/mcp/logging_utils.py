"""Structured, credential-safe logging for every MCP connection path."""

from __future__ import annotations

import json
import logging
import re
from enum import Enum
from pathlib import Path
from typing import Any

from .service import redact_text

LOGGER_NAME = "repopilot.mcp"
logger = logging.getLogger(LOGGER_NAME)
logger.setLevel(logging.INFO)
SECRET_KEY_RE = re.compile(r"(?i)(token|secret|password|authorization|api[_-]?key)")


class ConnectionCategory(str, Enum):
    CONFIGURATION = "configuration"
    PREFLIGHT = "preflight"
    SERVER_UNAVAILABLE = "server_unavailable"
    PORT_IN_USE = "port_in_use"
    AUTHENTICATION = "authentication"
    TIMEOUT = "timeout"
    HANDSHAKE = "handshake"
    TOOL_DISCOVERY = "tool_discovery"
    INVALID_RESPONSE = "invalid_response"
    DISCONNECTED = "disconnected"
    UNKNOWN = "unknown"


def configure_mcp_logging(log_path: Path | str | None = None) -> None:
    """Attach one rotating file handler; never duplicate handlers on reload."""

    if log_path is None:
        return
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for handler in list(logger.handlers):
        if isinstance(handler, logging.FileHandler):
            if Path(getattr(handler, "baseFilename", "")).resolve() == path.resolve():
                return
            logger.removeHandler(handler)
            handler.close()
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        path, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _sanitize(value: Any, key: str = "", depth: int = 0) -> Any:
    if depth > 6:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            str(child_key): _sanitize(child_value, str(child_key), depth + 1)
            for child_key, child_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, key, depth + 1) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, str):
        if SECRET_KEY_RE.search(key) and value:
            return "[set]"
        return redact_text(value, 1000)
    return value


def log_event(event: str, **fields: Any) -> None:
    """Emit one JSON line with redacted values."""

    payload = {"event": event, **{key: _sanitize(value, key) for key, value in fields.items()}}
    logger.info(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _contains(text: str, *needles: str) -> bool:
    lowered = text.lower()
    return any(needle.lower() in lowered for needle in needles)


def classify_exception(exc: BaseException | str) -> tuple[
    ConnectionCategory, str, str, bool
]:
    """Return category, user message, recovery suggestion, and retry safety."""

    text = redact_text(str(exc), 1200)
    lowered = text.lower()

    if _contains(text, "database is not empty and has no session table"):
        return (
            ConnectionCategory.PREFLIGHT,
            "OpenCode's CLI database schema does not match its service database.",
            "Use the OpenCode CLI version that matches the running 2.x service, or "
            "give the CLI a separate data directory. RepoPilot did not modify that database.",
            False,
        )
    if _contains(text, "address already in use", "winerror 10048", "10048"):
        return (
            ConnectionCategory.PORT_IN_USE,
            "The configured port is already in use.",
            "Stop the process holding the port or choose another port in MCP settings.",
            False,
        )
    if _contains(
        text,
        "connection refused",
        "winerror 10061",
        "10061",
        "no connection could be made",
        "actively refused",
    ):
        return (
            ConnectionCategory.SERVER_UNAVAILABLE,
            "The MCP server refused the connection.",
            "Start the RepoPilot HTTP server, confirm the configured port, then reconnect.",
            True,
        )
    if _contains(text, "timed out", "timeout", "deadline exceeded"):
        return (
            ConnectionCategory.TIMEOUT,
            "The MCP connection timed out.",
            "Check that the server is responsive and increase the connector timeout if needed.",
            True,
        )
    if _contains(
        text,
        "401",
        "403",
        "unauthorized",
        "forbidden",
        "invalid token",
        "authentication",
        "credential",
    ):
        return (
            ConnectionCategory.AUTHENTICATION,
            "The MCP endpoint rejected the credentials.",
            "Check the token or Authorization header for this connector; retries are disabled "
            "until credentials change.",
            False,
        )
    if _contains(
        text, "handshake", "initialize", "protocol version", "server/discover", "negotiat"
    ):
        return (
            ConnectionCategory.HANDSHAKE,
            "The MCP initialization handshake failed.",
            "Confirm the endpoint speaks MCP and supports the negotiated protocol version.",
            True,
        )
    if _contains(text, "tools/list", "list_tools", "tool discovery", "capabilit"):
        return (
            ConnectionCategory.TOOL_DISCOVERY,
            "MCP tool discovery failed.",
            "Check the server's tools capability and retry the connection.",
            True,
        )
    if _contains(text, "validation", "schema", "json", "decode", "invalid response"):
        return (
            ConnectionCategory.INVALID_RESPONSE,
            "The MCP server returned an invalid response.",
            "Check the server logs and update the connector or server implementation.",
            False,
        )
    if _contains(text, "transport closed", "disconnected", "broken pipe", "session terminated"):
        return (
            ConnectionCategory.DISCONNECTED,
            "The MCP connection was closed.",
            "Reconnect the connector. The request was not retried automatically.",
            False,
        )
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return (
            ConnectionCategory.CONFIGURATION,
            "The connector configuration is invalid.",
            "Check the transport, command, arguments, endpoint and environment settings.",
            False,
        )
    if lowered.startswith("winerror") or isinstance(exc, OSError):
        return (
            ConnectionCategory.SERVER_UNAVAILABLE,
            "The MCP endpoint could not be reached.",
            "Check the endpoint or command, then retry the connection.",
            True,
        )
    return (
        ConnectionCategory.UNKNOWN,
        f"MCP connection failed: {text or type(exc).__name__}",
        "Check the connector diagnostics and server log, then retry.",
        False,
    )
