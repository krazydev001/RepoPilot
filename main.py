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

from ui.app import run  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(run())
