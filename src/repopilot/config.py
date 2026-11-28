"""Local configuration for the desktop application.

RepoPilot is a local-first desktop app. Data lives in ``.repopilot/`` next to
the repository unless ``REPOPILOT_DATA_DIR`` says otherwise. API keys never
live in this directory; they go to the Windows Credential Manager through
``keyring``.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "RepoPilot"
APP_VERSION = "2.0.0"

ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = Path(
    os.getenv("REPOPILOT_DATA_DIR", str(ROOT / ".repopilot"))
).expanduser().resolve()
DB_PATH = DATA_DIR / "repopilot.db"

KEYRING_SERVICE = "repopilot"

CONTEXT_CHARS = int(os.getenv("REPOPILOT_CONTEXT_CHARS", "60000"))
MAX_ATTACHMENT_BYTES = int(os.getenv("REPOPILOT_MAX_ATTACHMENT_BYTES", "512000"))
MAX_ATTACHMENTS = int(os.getenv("REPOPILOT_MAX_ATTACHMENTS", "10"))

REQUEST_TIMEOUT = 300.0


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
