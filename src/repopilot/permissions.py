"""Small, explicit permission gate for destructive actions."""

from __future__ import annotations


class PermissionDenied(RuntimeError):
    pass


def require_test_approval(approved: bool) -> None:
    if not approved:
        raise PermissionDenied(
            "Running tests requires explicit approval. Review the command and approve it first."
        )


def require_command_allowlist(command: str, allowed: set[str]) -> None:
    if command not in allowed:
        raise PermissionDenied(
            "That command was not produced by the project test detector and will not be run."
        )
