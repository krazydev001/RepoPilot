"""Filesystem locations for bundled assets and runtime data."""

from __future__ import annotations

import sys
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def asset_path(relative: str) -> Path:
    relative = relative.replace("\\", "/").lstrip("/")
    bundled = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", "") else None
    if bundled:
        candidate = bundled / "assets" / relative
        if candidate.exists():
            return candidate
    return project_root() / "assets" / relative
