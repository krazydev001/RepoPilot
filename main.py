"""Launch the RepoPilot desktop application.

Usage:
    python main.py
    python main.py --create-db [path]
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for entry in (ROOT, ROOT / "src"):
    value = str(entry)
    if value not in sys.path:
        sys.path.insert(0, value)


def create_database_cli(arguments: list[str]) -> int:
    """Create or reset the local database without starting the interface."""

    from repopilot.config import DB_PATH
    from repopilot.db import DatabaseInitializationError, create_database

    target = Path(arguments[0]).expanduser() if arguments else DB_PATH
    try:
        result = create_database(target)
    except DatabaseInitializationError as exc:
        print(f"Could not create the database: {exc}")
        return 1
    print(f"Created database: {result['path']}")
    print(
        f"schema v{result['schema_version']} | {len(result['tables'])} tables | "
        f"{result['providers']} providers seeded | {result['size_bytes']} bytes"
    )
    if result["backup"]:
        print(f"Previous database kept as: {result['backup']}")
    return 0


if __name__ == "__main__":
    # Frozen builds re-execute this executable for the MCP server; the bootloader
    # ignores "-m module", so dispatch the flag before importing Qt.
    if "--mcp-server" in sys.argv:
        from repopilot.mcp.server import main as mcp_main

        arguments = [value for value in sys.argv[1:] if value != "--mcp-server"]
        raise SystemExit(mcp_main(arguments))

    if "--create-db" in sys.argv:
        raise SystemExit(
            create_database_cli([value for value in sys.argv[1:] if value != "--create-db"])
        )

    from ui.app import run

    raise SystemExit(run())
