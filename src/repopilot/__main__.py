"""``python -m repopilot`` starts the desktop application.

``python -m repopilot --create-db [path]`` creates or resets the local database
without opening the interface, using the same code path as the desktop app.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    for entry in (root, root / "src"):
        value = str(entry)
        if value not in sys.path:
            sys.path.insert(0, value)
    if "--create-db" in sys.argv:
        from main import create_database_cli

        return create_database_cli(
            [value for value in sys.argv[1:] if value != "--create-db"]
        )
    from ui.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
