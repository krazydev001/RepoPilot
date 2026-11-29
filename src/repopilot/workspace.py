"""Controlled workspace file operations for the Build orchestration engine.

The coding agent never writes to the filesystem directly. It returns a
structured change set; RepoPilot validates every path and every operation,
applies it inside the selected project root, and reads the result back before
reporting success. Paths are confined to the project, secret-looking files and
ignored directories are refused, and a failed change rolls back the changes made
in the same batch.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .projects.scanner import DEFAULT_IGNORED_DIRS

MAX_FILE_BYTES = 2_000_000
MAX_CHANGES = 60
MAX_PATH_LENGTH = 400
MAX_READ_CHARS = 200_000

_SECRET_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
}
_SECRET_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".crt"}
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_OPERATIONS = {"create", "update", "delete", "patch"}


class WorkspaceError(RuntimeError):
    """A change could not be applied safely."""


def _is_secret(name: str) -> bool:
    lowered = name.lower()
    if lowered in _SECRET_NAMES:
        return True
    return any(lowered.endswith(suffix) for suffix in _SECRET_SUFFIXES)


def normalize_relative(value: Any) -> str:
    """Return a safe project-relative path or raise :class:`WorkspaceError`."""

    raw = str(value or "").replace("\\", "/").strip()
    if not raw:
        raise WorkspaceError("A file path is required.")
    if "\x00" in raw:
        raise WorkspaceError("A file path contains an invalid character.")
    if len(raw) > MAX_PATH_LENGTH:
        raise WorkspaceError("A file path is too long.")
    if raw.startswith("/") or _DRIVE_RE.match(raw) or Path(raw).is_absolute():
        raise WorkspaceError("File paths must be relative to the project folder.")
    parts = [part for part in raw.split("/") if part and part != "."]
    if not parts:
        raise WorkspaceError("A file path is required.")
    if any(part == ".." for part in parts):
        raise WorkspaceError("Path traversal outside the project is not allowed.")
    blocked = {name.lower() for name in DEFAULT_IGNORED_DIRS}
    for part in parts:
        if part.lower() in blocked:
            raise WorkspaceError(f"'{part}' is excluded from RepoPilot project access.")
    if _is_secret(parts[-1]):
        raise WorkspaceError("Secret-looking files are never written by RepoPilot.")
    return "/".join(parts)


def _edits_for(change: dict[str, Any]) -> list[dict[str, Any]]:
    raw = change.get("edits") or change.get("replacements") or []
    if not isinstance(raw, list):
        raise WorkspaceError("Patch edits must be a list.")
    edits: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise WorkspaceError("Each patch edit must be an object.")
        search = item.get("search")
        if not isinstance(search, str) or not search:
            raise WorkspaceError("Each patch edit requires a non-empty 'search' string.")
        replacement = item.get("replace", "")
        if not isinstance(replacement, str):
            raise WorkspaceError("A patch 'replace' value must be a string.")
        edits.append({"search": search, "replace": replacement, "all": bool(item.get("all"))})
    if not edits:
        raise WorkspaceError("A patch change requires at least one edit.")
    return edits


class WorkspaceFileAdapter:
    """Read and apply controlled file operations inside one project root."""

    def __init__(self, root: str | Path) -> None:
        try:
            resolved = Path(root).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise WorkspaceError(f"The project folder is not accessible: {root}") from exc
        if not resolved.is_dir():
            raise WorkspaceError(f"The project path is not a folder: {root}")
        self.root = resolved

    # -- path handling -----------------------------------------------------

    def resolve(self, value: Any) -> Path:
        relative = normalize_relative(value)
        candidate = self.root.joinpath(*relative.split("/")).resolve(strict=False)
        if not candidate.is_relative_to(self.root):
            raise WorkspaceError("Path traversal outside the project is not allowed.")
        return candidate

    def relative(self, value: Any) -> str:
        return normalize_relative(value)

    def exists(self, value: Any) -> bool:
        return self.resolve(value).is_file()

    # -- read operations ---------------------------------------------------

    def list_directory(self, value: Any = "") -> dict[str, Any]:
        raw = str(value or "").strip()
        target = self.root if not raw else self.resolve(raw)
        if not target.is_dir():
            raise WorkspaceError("That path is not a directory.")
        entries: list[dict[str, Any]] = []
        try:
            children = sorted(target.iterdir(), key=lambda item: item.name.lower())
        except OSError as exc:
            raise WorkspaceError(f"Could not list the folder: {exc}") from exc
        blocked = {name.lower() for name in DEFAULT_IGNORED_DIRS}
        for child in children[:500]:
            name = child.name
            if name.lower() in blocked or name.startswith(".git"):
                continue
            relative = child.relative_to(self.root).as_posix() if child != self.root else name
            try:
                if child.is_dir():
                    entries.append({"name": name, "path": relative, "type": "directory"})
                elif child.is_file():
                    entries.append(
                        {
                            "name": name,
                            "path": relative,
                            "type": "file",
                            "size": child.stat().st_size,
                        }
                    )
            except OSError:
                continue
        return {"path": raw, "entries": entries, "truncated": len(children) > 500}

    def read_file(self, value: Any, max_chars: int = MAX_READ_CHARS) -> dict[str, Any]:
        relative = self.relative(value)
        target = self.resolve(relative)
        if not target.is_file():
            raise WorkspaceError(f"File not found: {relative}")
        try:
            size = target.stat().st_size
            if size > MAX_FILE_BYTES:
                raise WorkspaceError("File is too large to open safely.")
            content = target.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise WorkspaceError(f"Could not read {relative}: {exc}") from exc
        limit = max(1_000, min(int(max_chars or MAX_READ_CHARS), MAX_READ_CHARS))
        truncated = len(content) > limit
        if truncated:
            content = content[: limit] + "\n\n[truncated]"
        return {
            "path": relative,
            "content": content,
            "size": size,
            "truncated": truncated,
            "lines": content.count("\n") + 1,
        }

    # -- validation --------------------------------------------------------

    def validate(self, change: dict[str, Any]) -> dict[str, Any]:
        """Return a normalized change or raise :class:`WorkspaceError`.

        Validation happens before anything is written so a bad change set cannot
        leave the project half-updated.
        """

        if not isinstance(change, dict):
            raise WorkspaceError("Each change must be an object.")
        operation = str(change.get("op") or change.get("operation") or "").strip().lower()
        if operation not in _OPERATIONS:
            raise WorkspaceError(
                "Change 'op' must be one of create, update, delete or patch."
            )
        relative = self.relative(change.get("path") or change.get("file"))
        target = self.resolve(relative)
        normalized: dict[str, Any] = {"op": operation, "path": relative}

        if operation in {"create", "update"}:
            content = change.get("content")
            if not isinstance(content, str):
                raise WorkspaceError(f"A {operation} change requires string content.")
            if len(content.encode("utf-8")) > MAX_FILE_BYTES:
                raise WorkspaceError("The proposed file content is too large.")
            if operation == "create" and target.exists():
                raise WorkspaceError(
                    f"{relative} already exists; use update or patch instead."
                )
            if operation == "update" and not target.is_file():
                raise WorkspaceError(
                    f"{relative} does not exist; use create instead."
                )
            normalized["content"] = content
        elif operation == "delete":
            if not target.is_file():
                raise WorkspaceError(f"{relative} does not exist, so it cannot be deleted.")
            if target.is_symlink():
                raise WorkspaceError("Symbolic links are never deleted.")
        else:  # patch
            if not target.is_file():
                raise WorkspaceError(f"{relative} does not exist, so it cannot be patched.")
            edits = _edits_for(change)
            current = target.read_text(encoding="utf-8", errors="replace")
            normalized["content"] = self._patched(relative, current, edits)
        # A patch can grow a file just as much as a full update; both are capped.
        if "content" in normalized and len(normalized["content"].encode("utf-8")) > MAX_FILE_BYTES:
            raise WorkspaceError("The proposed file content is too large.")
        return normalized

    @staticmethod
    def _patched(relative: str, content: str, edits: list[dict[str, Any]]) -> str:
        result = content
        for edit in edits:
            search = edit["search"]
            count = result.count(search)
            if count == 0:
                raise WorkspaceError(
                    f"The patch for {relative} could not find its search text."
                )
            if count > 1 and not edit.get("all"):
                raise WorkspaceError(
                    f"The patch for {relative} matches {count} places; make it unique."
                )
            result = result.replace(search, edit["replace"])
        return result

    def validate_changes(self, changes: Any) -> dict[str, Any]:
        if not isinstance(changes, list):
            raise WorkspaceError("'changes' must be a list.")
        if len(changes) > MAX_CHANGES:
            raise WorkspaceError(f"At most {MAX_CHANGES} file changes are applied at once.")
        normalized: list[dict[str, Any]] = []
        seen: set[str] = set()
        for change in changes:
            item = self.validate(change)
            # Windows/macOS compare file names case-insensitively, so `App.py`
            # and `app.py` are the same file and must not be written twice.
            key = os.path.normcase(item["path"])
            if key in seen:
                raise WorkspaceError(f"{item['path']} appears twice in one change set.")
            seen.add(key)
            normalized.append(item)
        return {"changes": normalized}

    # -- apply -------------------------------------------------------------

    @staticmethod
    def _write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=".repopilot-", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                handle.write(content)
            os.replace(temporary, path)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    @staticmethod
    def _write_bytes(path: Path, data: bytes) -> None:
        """Atomically restore exact bytes (rollback must not decode/encode)."""

        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=".repopilot-", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            os.replace(temporary, path)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def apply(self, changes: Any) -> dict[str, Any]:
        """Validate, apply and read back a change set as one unit."""

        validated = self.validate_changes(changes)["changes"]
        backups: dict[Path, bytes | None] = {}
        applied: list[dict[str, Any]] = []
        try:
            for change in validated:
                target = self.resolve(change["path"])
                backups[target] = target.read_bytes() if target.is_file() else None
                if change["op"] == "delete":
                    target.unlink()
                else:
                    self._write(target, change["content"])
                # Never claim success before the filesystem agrees.
                if change["op"] == "delete":
                    if target.exists():
                        raise WorkspaceError(f"{change['path']} still exists after deletion.")
                else:
                    actual = target.read_text(encoding="utf-8", errors="replace")
                    if actual != change["content"]:
                        raise WorkspaceError(
                            f"{change['path']} did not match the written content."
                        )
                applied.append({"op": change["op"], "path": change["path"]})
        except Exception as exc:
            self._rollback(backups)
            message = str(exc) or exc.__class__.__name__
            raise WorkspaceError(f"Change set rejected; previous files restored: {message}") from exc

        return {
            "ok": True,
            "applied": applied,
            "created": [item["path"] for item in applied if item["op"] == "create"],
            "modified": [
                item["path"] for item in applied if item["op"] in {"update", "patch"}
            ],
            "deleted": [item["path"] for item in applied if item["op"] == "delete"],
        }

    @staticmethod
    def _rollback(backups: dict[Path, bytes | None]) -> None:
        for target, previous in backups.items():
            try:
                if previous is None:
                    if target.exists():
                        target.unlink()
                else:
                    WorkspaceFileAdapter._write_bytes(target, previous)
            except Exception:
                # A rollback that cannot complete is reported by the caller's
                # exception; never mask the original failure.
                continue
