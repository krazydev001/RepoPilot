"""Launch the RepoPilot desktop application.

Usage:
    python main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for entry in (ROOT, ROOT / "src"):
    value = str(entry)
    if value not in sys.path:
        sys.path.insert(0, value)

if __name__ == "__main__":
    # Frozen builds re-execute this executable for the MCP server; the bootloader
    # ignores "-m module", so dispatch the flag before importing Qt.
    if "--mcp-server" in sys.argv:
        from repopilot.mcp.server import main as mcp_main

        arguments = [value for value in sys.argv[1:] if value != "--mcp-server"]
        raise SystemExit(mcp_main(arguments))

    from ui.app import run

    raise SystemExit(run())
