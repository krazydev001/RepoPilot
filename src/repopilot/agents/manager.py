"""Agent management helpers shared by the settings interface."""

from __future__ import annotations

from typing import Any

from ..db import Database
from ..defaults import AGENT_TYPES

DEFAULT_PERMISSIONS: dict[str, bool] = {
    "project_read": True,
    "run_tests": False,
    "install_deps": False,
    "write_files": False,
}

TOOL_OPTIONS: dict[str, str] = {
    "chat": "Chat",
    "project_read": "Read project files",
    "file_search": "Search files",
    "code_review": "Code review",
    "run_tests": "Run tests (needs permission)",
}


def duplicate_agent(db: Database, agent_id: str) -> dict[str, Any]:
    """Create an editable copy of an existing agent."""

    agent = db.get_agent(agent_id)
    if not agent:
        raise ValueError("Agent not found.")
    payload = {
        "name": f"{agent['name']} copy",
        "description": agent.get("description", ""),
        "provider_id": agent.get("provider_id"),
        "model": agent.get("model", ""),
        "system_prompt": agent.get("system_prompt", ""),
        "agent_type": agent.get("agent_type", "general"),
        "tools": list(agent.get("tools") or []),
        "permissions": dict(agent.get("permissions") or DEFAULT_PERMISSIONS),
        "temperature": agent.get("temperature"),
        "max_tokens": agent.get("max_tokens"),
        "enabled": True,
    }
    return db.create_agent(payload)


__all__ = ["AGENT_TYPES", "DEFAULT_PERMISSIONS", "TOOL_OPTIONS", "duplicate_agent"]
