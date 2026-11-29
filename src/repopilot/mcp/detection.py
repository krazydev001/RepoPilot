"""Detect which supported MCP clients are installed on this computer.

The check is deliberately local and read-only: it looks for the client's CLI
on PATH, common desktop-app locations, and known configuration files. It does
not launch a client or connect to it.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Callable, Mapping

CLIENT_COMMANDS: dict[str, str] = {
    "claude": "claude",
    "cursor": "cursor",
    "codex": "codex",
    "opencode": "opencode",
    "kilo": "kilocode",
}

CLIENT_CONFIG_FILES: dict[str, tuple[str, ...]] = {
    "claude": (".claude.json", ".claude/settings.json"),
    "cursor": (".cursor/mcp.json",),
    "codex": (".codex/config.toml",),
    "opencode": (
        "opencode.json",
        "opencode.jsonc",
        ".config/opencode/opencode.json",
    ),
    "kilo": ("kilo.jsonc", ".config/kilo/kilo.jsonc"),
}

# Relative app paths checked below the environment variable named first.
CLIENT_APP_PATHS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "claude": (
        ("LOCALAPPDATA", ("AnthropicClaude", "claude.exe")),
        ("LOCALAPPDATA", ("Programs", "Claude", "Claude.exe")),
        ("PROGRAMFILES", ("Claude", "Claude.exe")),
    ),
    "cursor": (
        ("LOCALAPPDATA", ("Programs", "cursor", "Cursor.exe")),
        ("LOCALAPPDATA", ("Programs", "Cursor", "Cursor.exe")),
        ("PROGRAMFILES", ("Cursor", "Cursor.exe")),
    ),
    "codex": (
        ("LOCALAPPDATA", ("Programs", "Codex", "Codex.exe")),
        ("LOCALAPPDATA", ("Programs", "codex", "Codex.exe")),
    ),
    "opencode": (
        ("LOCALAPPDATA", ("Programs", "ai.opencode.desktop", "OpenCode.exe")),
        (
            "LOCALAPPDATA",
            ("Programs", "ai.opencode.desktop", "resources", "opencode-cli.exe"),
        ),
        ("LOCALAPPDATA", ("Programs", "opencode", "opencode.exe")),
    ),
    "kilo": (
        ("LOCALAPPDATA", ("Programs", "Kilo Code", "Kilo Code.exe")),
        ("PROGRAMFILES", ("Kilo Code", "Kilo Code.exe")),
    ),
}

CLIENT_MAC_APPS: dict[str, tuple[str, ...]] = {
    "claude": ("/Applications/Claude.app",),
    "cursor": ("/Applications/Cursor.app",),
    "codex": ("/Applications/Codex.app",),
    "opencode": ("/Applications/OpenCode.app",),
    "kilo": ("/Applications/Kilo Code.app",),
}


def _app_paths(key: str, env: Mapping[str, str]) -> list[Path]:
    paths: list[Path] = []
    for variable, parts in CLIENT_APP_PATHS.get(key, ()):
        base = env.get(variable)
        if base:
            paths.append(Path(base).joinpath(*parts))
    if sys.platform == "darwin":
        paths.extend(Path(path) for path in CLIENT_MAC_APPS.get(key, ()))
    return paths


def _config_paths(key: str, home: Path, env: Mapping[str, str]) -> list[Path]:
    paths = [home / relative for relative in CLIENT_CONFIG_FILES.get(key, ())]
    if key == "opencode" and env.get("APPDATA"):
        paths.append(Path(env["APPDATA"]) / "opencode" / "opencode.json")
    return [path for path in paths if path.is_file()]


def detect_installed_clients(
    home: Path | str | None = None,
    which: Callable[[str], str | None] | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[dict[str, object]]:
    """Return one detection row per supported MCP client.

    ``status`` is ``installed`` when an executable or desktop app is present,
    ``configured`` when only a client config file exists, and ``missing`` when
    there is no local evidence. ``installed`` is true only for the first case.
    """

    home_path = Path(home) if home is not None else Path.home()
    env = dict(os.environ if environ is None else environ)
    finder = which or shutil.which
    rows: list[dict[str, object]] = []

    for key, command in CLIENT_COMMANDS.items():
        command_path = finder(command) or ""
        app_path = next((path for path in _app_paths(key, env) if path.is_file()), None)
        config_paths = _config_paths(key, home_path, env)

        if command_path:
            status = "installed"
            detail = f"{command} found on PATH"
            evidence = command_path
        elif app_path is not None:
            status = "installed"
            detail = "Desktop application found"
            evidence = str(app_path)
        elif config_paths:
            status = "configured"
            detail = "Configuration found, but the app or CLI was not found"
            evidence = str(config_paths[0])
        else:
            status = "missing"
            detail = "No app, CLI or configuration was found on this computer"
            evidence = ""

        rows.append(
            {
                "key": key,
                "command": command,
                "status": status,
                "installed": status == "installed",
                "configured": bool(config_paths),
                "command_path": command_path,
                "app_path": str(app_path) if app_path is not None else "",
                "config_paths": [str(path) for path in config_paths],
                "evidence": evidence,
                "detail": detail,
            }
        )

    return rows
