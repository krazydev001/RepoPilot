"""Security helpers: commit guards and secret detection."""

from .guard import is_secret_path, redact, scan_staged, scan_text

__all__ = ["is_secret_path", "redact", "scan_staged", "scan_text"]
