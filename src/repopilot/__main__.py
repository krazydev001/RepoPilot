"""``python -m repopilot`` starts the desktop application."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    for entry in (root, root / "src"):
        value = str(entry)
        if value not in sys.path:
            sys.path.insert(0, value)
    from ui.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
