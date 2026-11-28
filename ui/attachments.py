"""Reading local files for chat attachments without leaking secrets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from repopilot.config import MAX_ATTACHMENT_BYTES
from repopilot.security.guard import is_secret_path


class AttachmentError(RuntimeError):
    pass


def _decode(data: bytes) -> str | None:
    if b"\x00" in data[:8192]:
        return None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def read_attachment(path: str, max_bytes: int = MAX_ATTACHMENT_BYTES) -> dict[str, Any]:
    """Read one user-chosen file as a text attachment."""

    target = Path(path)
    if is_secret_path(target.name):
        raise AttachmentError(
            f"“{target.name}” looks like a credential file and is never attached."
        )
    try:
        if not target.is_file():
            raise AttachmentError(f"Not a file: {target}")
        size = target.stat().st_size
        if size > max_bytes:
            raise AttachmentError(
                f"“{target.name}” is {size / 1024:.0f} KB; the attachment limit is "
                f"{max_bytes // 1024} KB."
            )
        data = target.read_bytes()
    except AttachmentError:
        raise
    except OSError as exc:
        raise AttachmentError(f"Could not read {target.name}: {exc}") from exc

    text = _decode(data)
    if text is None:
        raise AttachmentError(f"“{target.name}” looks like a binary file.")
    return {
        "name": target.name,
        "path": str(target.resolve()),
        "content": text[:max_bytes],
        "size": size,
        "language": target.suffix.lstrip(".") or None,
    }
