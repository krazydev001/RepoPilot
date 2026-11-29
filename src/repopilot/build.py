"""Build-session configuration and coding-agent discovery.

Phase 1 deliberately stops at configuration and persistence: the planner and
coding agent are *selected* here, but no agent is launched and no phase is
executed. Keeping that boundary in one module makes the future orchestration
engine able to consume a validated, saved session without UI changes.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .db import Database
from .mcp.manager import CLIENTS

CHAT_MODE = "chat"
BUILD_MODE = "build"
WORKSPACE_MODES = (CHAT_MODE, BUILD_MODE)

REPORT_FREQUENCIES = ("phase", "final")
REPORT_LABELS = {"phase": "After every phase", "final": "One final report"}

DEFAULT_PHASE_COUNT = 6
MAX_PHASE_COUNT = 50

# Executables and user-level config files are the only evidence of an agent
# available on this machine. Nothing here launches the agent.
AGENT_COMMANDS = {
    "claude": "claude",
    "cursor": "cursor",
    "codex": "codex",
    "opencode": "opencode",
    "kilo": "kilocode",
}
AGENT_CONFIG_FILES = {
    "claude": (".claude.json", ".claude/settings.json"),
    "cursor": (".cursor/mcp.json",),
    "codex": (".codex/config.toml",),
    "opencode": ("opencode.json", "opencode.jsonc", ".config/opencode/opencode.json"),
    "kilo": ("kilo.jsonc", ".config/kilo/kilo.jsonc"),
}

_SUPPORTED_AGENTS = {str(client["key"]) for client in CLIENTS}


class BuildConfigError(ValueError):
    """Raised when a build session cannot be saved with the given settings."""


def available_agents(home: Path | None = None, which=None) -> list[dict[str, Any]]:
    """List supported coding agents with honest local-detection information.

    ``which`` defaults to :func:`shutil.which` at call time so detection can be
    replaced (tests, alternative PATH probes) without rebinding this module.
    """

    which = which or shutil.which
    root = Path(home or Path.home())
    agents: list[dict[str, Any]] = []
    for client in CLIENTS:
        key = str(client["key"])
        command = str(AGENT_COMMANDS.get(key, key))
        on_path = which(command) is not None
        configured = any((root / name).exists() for name in AGENT_CONFIG_FILES.get(key, ()))
        if on_path:
            status, detail = "detected", f"{command} found on PATH"
        elif configured:
            status, detail = "configured", "user configuration found"
        else:
            status, detail = "available", "set up this agent to use it for builds"
        agents.append(
            {
                "id": key,
                "name": str(client["name"]),
                "status": status,
                "detected": on_path or configured,
                "detail": detail,
                "docs": str(client.get("docs") or ""),
            }
        )
    return agents


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def normalize_build_config(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Validate user settings and return only persistable build fields."""

    data = dict(payload or {})
    agent = str(data.get("coding_agent") or "").strip()
    if not agent:
        raise BuildConfigError("Choose the coding agent for this build.")
    if agent not in _SUPPORTED_AGENTS:
        raise BuildConfigError(f"Unsupported coding agent: {agent}")

    config: dict[str, Any] = {
        "planner_provider_id": str(data.get("planner_provider_id") or "").strip(),
        "planner_model": str(data.get("planner_model") or "").strip(),
        "coding_agent": agent,
        "project_id": str(data.get("project_id") or "").strip(),
        "generate_reports": _flag(data.get("generate_reports")),
        "report_frequency": str(data.get("report_frequency") or "").strip(),
        "customize_phases": _flag(data.get("customize_phases")),
        "phase_count": 0,
    }
    if not config["planner_provider_id"]:
        raise BuildConfigError("Choose a planner API provider.")
    if not config["planner_model"]:
        raise BuildConfigError("Choose or enter a planner model.")
    if config["generate_reports"]:
        if config["report_frequency"] not in REPORT_FREQUENCIES:
            raise BuildConfigError("Choose when reports should be generated.")
    else:
        config["report_frequency"] = ""
    if config["customize_phases"]:
        try:
            count = int(data.get("phase_count") or 0)
        except (TypeError, ValueError):
            raise BuildConfigError("Enter a valid phase count.") from None
        if count < 1 or count > MAX_PHASE_COUNT:
            raise BuildConfigError(f"Phase count must be between 1 and {MAX_PHASE_COUNT}.")
        config["phase_count"] = count
    return config


def default_config(
    provider_id: str = "", model: str = "", project_id: str = ""
) -> dict[str, Any]:
    """Pre-fill a build form from real shared state, without inventing values."""

    detected = [agent for agent in available_agents() if agent["detected"]]
    return {
        "planner_provider_id": provider_id,
        "planner_model": model,
        "coding_agent": detected[0]["id"] if detected else "",
        "project_id": project_id,
        "generate_reports": False,
        "report_frequency": "",
        "customize_phases": False,
        "phase_count": 0,
    }


class BuildService:
    """Persistence boundary for build sessions (no execution)."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, conversation_id: str) -> dict[str, Any] | None:
        return self.db.get_build_config(conversation_id)

    def get_or_default(
        self, conversation_id: str, provider_id: str = "", model: str = "", project_id: str = ""
    ) -> dict[str, Any]:
        saved = self.get(conversation_id)
        if saved is not None:
            return saved
        return default_config(provider_id, model, project_id)

    def save(self, conversation_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        config = normalize_build_config(payload)
        return self.db.save_build_config(conversation_id, config)

    def task(self, conversation_id: str) -> str:
        """Return the original task saved as the first user message."""

        for message in self.db.list_messages(conversation_id):
            if message["role"] == "user":
                return str(message.get("content") or "")
        return ""
