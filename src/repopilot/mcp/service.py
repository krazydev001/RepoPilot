"""Business logic behind RepoPilot's MCP tools.

Every project-scoped operation takes a RepoPilot project ID, never an arbitrary
filesystem path. Every attached project is authorized for MCP automatically;
when only one project exists it is selected immediately. File reads are
limited to indexed project files and use the scanner's secret and traversal
guards.

The service deliberately does not import the desktop UI, provider adapters or
the credential store. MCP tools are read-only except for test execution, which
requires a short-lived approval created by a human in the RepoPilot interface.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ..config import DATA_DIR, DB_PATH
from ..db import Database, now_iso
from ..git.repo import GitError, GitRepo
from ..projects.indexer import ProjectIndexer
from ..projects.scanner import (
    DEFAULT_IGNORED_DIRS,
    ProjectScanError,
    read_project_file,
    search_project,
)
from ..review import CATEGORIES, SEVERITIES, run_review
from ..testing import TestRunner, detect_test_plans

MCP_NAME = "repopilot"
APPROVAL_MINUTES = 15
MAX_READ_CHARS = 120_000
MAX_REVIEW_FINDINGS = 100

TOOL_DEFINITIONS: list[dict[str, str]] = [
    {
        "name": "repopilot_scan_project",
        "label": "Scan project",
        "description": "Rescan and re-index an authorized RepoPilot project.",
        "access": "read-only",
    },
    {
        "name": "repopilot_review_code",
        "label": "Review code",
        "description": "Run deterministic static review and return findings.",
        "access": "read-only",
    },
    {
        "name": "repopilot_find_bugs",
        "label": "Find bugs",
        "description": "Focus the static review on bugs, logic, security and error handling.",
        "access": "read-only",
    },
    {
        "name": "repopilot_run_tests",
        "label": "Run tests",
        "description": "Detect a test plan and run it after approval in RepoPilot.",
        "access": "approval required",
    },
    {
        "name": "repopilot_get_project_info",
        "label": "Project info",
        "description": "Read the project summary, index status and metadata.",
        "access": "read-only",
    },
    {
        "name": "repopilot_search_files",
        "label": "Search files",
        "description": "Search indexed paths and text within an attached project.",
        "access": "read-only",
    },
    {
        "name": "repopilot_read_file",
        "label": "Read file",
        "description": "Read one indexed project file with traversal and secret guards.",
        "access": "read-only",
    },
    {
        "name": "repopilot_git_status",
        "label": "Git status",
        "description": "Read branch, remotes and working-tree changes; never mutates Git.",
        "access": "read-only",
    },
    {
        "name": "repopilot_generate_report",
        "label": "Generate report",
        "description": "Build a Markdown project and review report without writing files.",
        "access": "read-only",
    },
]

_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|secret|token|password|passwd|authorization)\s*[:=]\s*['\"][^'\"]{6,}['\"]"),
    re.compile(
        r"(?i)(api[_-]?key|secret|token|password|passwd|authorization)\s*[:=]\s*([^\s'\"]{6,})"
    ),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*", re.S),
)
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


class MCPToolError(RuntimeError):
    """A safe, user-facing MCP tool error."""

    def __init__(self, message: str, code: str = "tool_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class MCPDisabledError(MCPToolError):
    def __init__(self) -> None:
        super().__init__(
            "The RepoPilot MCP server is disabled. Enable it in Settings → MCP Server first.",
            code="server_disabled",
        )


class MCPAuthorizationError(MCPToolError):
    def __init__(self, project_id: str = "") -> None:
        suffix = f" ({project_id})" if project_id else ""
        super().__init__(
            "That project is not available for MCP access" + suffix + ". "
            "Attach it in RepoPilot first; attached projects are authorized automatically.",
            code="not_authorized",
        )


def redact_text(text: str, limit: int = 4000) -> str:
    """Keep audit/error text useful while stripping obvious credentials."""
    value = str(text or "")
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub("[redacted]", value)
    return value[:limit]


def audit_arguments(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Only persist bounded, non-secret fields; never log file contents/queries."""
    allowed = {
        "project_id",
        "path",
        "plan_id",
        "approval_id",
        "limit",
        "max_files",
        "max_chars",
        "isolated",
        "timeout_seconds",
        "include_output",
    }
    result: dict[str, Any] = {}
    for key in allowed:
        value = arguments.get(key)
        if value is None:
            continue
        if isinstance(value, (bool, int, float)):
            result[key] = value
        else:
            result[key] = redact_text(str(value), 300)
    if "query" in arguments:
        result["query_length"] = len(str(arguments.get("query") or ""))
    if "categories" in arguments:
        values = arguments.get("categories") or []
        result["categories"] = [str(item)[:40] for item in values][:20]
    return result


def _clean_remote(url: str) -> str:
    """Remove userinfo (which can contain a token) from a remote URL."""
    value = str(url or "")
    if "://" not in value:
        return value
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if parts.port:
            host += f":{parts.port}"
        # Query strings and fragments are not needed for Git status and are a
        # common place for access tokens to appear.
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except ValueError:
        return "[redacted remote]"


def _validate_id(value: str, label: str) -> str:
    text = str(value or "").strip()
    if not text or not _SAFE_ID.fullmatch(text):
        raise MCPToolError(f"{label} is invalid.", code="invalid_argument")
    return text


def _validate_relative_path(value: str) -> str:
    raw = str(value or "").replace("\\", "/").strip()
    if not raw or len(raw) > 500 or "\x00" in raw:
        raise MCPToolError("path is invalid.", code="invalid_argument")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise MCPToolError("path must be relative to the attached project.", code="invalid_argument")
    parts = [part for part in raw.split("/") if part]
    if not parts or any(part in {".", ".."} for part in parts):
        raise MCPToolError("path traversal is not allowed.", code="invalid_argument")
    ignored = {name.lower() for name in DEFAULT_IGNORED_DIRS}
    if any(part.lower() in ignored for part in parts[:-1]):
        raise MCPToolError("That path is excluded from RepoPilot project access.", code="not_authorized")
    return raw


class MCPService:
    """MCP-safe operations over one RepoPilot database."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.indexer = ProjectIndexer(db)
        self.test_runner = TestRunner(db)

    # -- settings and authorization -------------------------------------

    def enabled(self) -> bool:
        return self.db.get_setting("mcp_enabled", "0") == "1"

    def require_enabled(self) -> None:
        if not self.enabled():
            raise MCPDisabledError()

    def allowed_project_ids(self) -> set[str]:
        """All attached projects are allowed; keep the legacy setting in sync."""

        ids = {
            str(project["id"])
            for project in self.db.list_projects()
            if _SAFE_ID.fullmatch(str(project.get("id") or ""))
        }
        raw = ",".join(sorted(ids))
        if self.db.get_setting("mcp_allowed_project_ids", "") != raw:
            self.db.set_settings({"mcp_allowed_project_ids": raw})
        return ids

    def authorized_projects(self) -> list[dict[str, Any]]:
        return list(self.db.list_projects())

    def _project(self, project_id: str) -> dict[str, Any]:
        self.require_enabled()
        allowed = self.allowed_project_ids()
        if not project_id:
            if len(allowed) != 1:
                raise MCPToolError(
                    "Specify project_id. Leave it blank only when exactly one project "
                    "is attached; then that project is selected automatically.",
                    code="project_required",
                )
            project_id = next(iter(allowed))
        project_id = _validate_id(project_id, "project_id")
        if project_id not in allowed:
            raise MCPAuthorizationError(project_id)
        project = self.db.get_project(project_id)
        if not project:
            raise MCPToolError(
                "The attached project no longer exists in RepoPilot.",
                code="project_missing",
            )
        root = Path(str(project.get("root_path") or ""))
        if not root.is_dir():
            raise MCPToolError(
                "The attached project folder is missing or inaccessible.",
                code="project_missing",
            )
        return project

    # -- info and scanning ----------------------------------------------

    def project_info(self, project_id: str) -> dict[str, Any]:
        project = self._project(project_id)
        index = project.get("index") or {}
        stats = index.get("stats") or {}
        languages = index.get("language_stats") or project.get("language_stats") or {}
        frameworks = index.get("frameworks") or []
        dependencies = index.get("dependencies") or {}
        return {
            "status": "ok",
            "project": {
                "id": project["id"],
                "name": project.get("name"),
                "root_path": project.get("root_path"),
                "indexed_at": index.get("generated_at") or project.get("updated_at"),
                "file_count": project.get("file_count", stats.get("total_files", 0)),
            },
            "summary": project.get("summary") or index.get("summary") or "",
            "stats": stats,
            "languages": [
                {"name": name, **dict(values or {})} for name, values in list(languages.items())[:12]
            ],
            "frameworks": [
                item.get("name") if isinstance(item, dict) else str(item)
                for item in frameworks[:30]
            ],
            "dependencies": {
                key: list(values or [])[:40] for key, values in list(dependencies.items())[:10]
            },
            "entry_points": list(index.get("entry_points") or [])[:20],
            "test_files": list(index.get("tests") or [])[:50],
            "truncated": bool(index.get("truncated")),
        }

    def scan_project(self, project_id: str) -> dict[str, Any]:
        project = self._project(project_id)
        try:
            refreshed = self.indexer.rescan(project["id"])
        except (ProjectScanError, OSError) as exc:
            raise MCPToolError(f"Project scan failed: {exc}", code="scan_failed") from exc
        info = self.project_info(refreshed["id"])
        index = refreshed.get("index") or {}
        return {
            "status": "ok",
            "project_id": refreshed["id"],
            "scanned_at": index.get("generated_at"),
            "files_indexed": len(index.get("files") or []),
            "truncated": bool(index.get("truncated")),
            "warnings": list(index.get("errors") or [])[:10],
            "summary": info["summary"],
            "stats": info["stats"],
        }

    # -- review ----------------------------------------------------------

    @staticmethod
    def _normalize_categories(values: list[str] | None) -> list[str]:
        if not values:
            return []
        normalized: list[str] = []
        for value in values:
            key = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
            if key not in CATEGORIES:
                raise MCPToolError(
                    "Unknown review category. Use one of: " + ", ".join(CATEGORIES),
                    code="invalid_argument",
                )
            if key not in normalized:
                normalized.append(key)
        return normalized

    async def _review(
        self,
        project_id: str,
        categories: list[str] | None,
        max_files: int,
        *,
        save: bool,
    ) -> dict[str, Any]:
        project = self._project(project_id)
        selected = self._normalize_categories(categories) or list(CATEGORIES)
        if not isinstance(max_files, int) or not 1 <= max_files <= 200:
            raise MCPToolError("max_files must be between 1 and 200.", code="invalid_argument")
        try:
            report = await run_review(project, None, None, selected, max_files=max_files)
        except Exception as exc:
            raise MCPToolError(
                f"Static review failed: {redact_text(exc, 300)}",
                code="review_failed",
            ) from exc
        review_id = ""
        if save:
            saved = self.db.create_review(project["id"], report)
            review_id = saved["id"]
        findings = list(report.get("findings") or [])
        return {
            "status": "ok",
            "review_id": review_id,
            "project_id": project["id"],
            "project_name": project.get("name"),
            "summary": report.get("summary"),
            "counts": report.get("counts"),
            "categories": selected,
            "findings": findings[:MAX_REVIEW_FINDINGS],
            "findings_truncated": len(findings) > MAX_REVIEW_FINDINGS,
            "model_used": False,
            "note": "Static analysis only. MCP never uses or exposes provider API keys.",
        }

    async def review_code(
        self, project_id: str, categories: list[str] | None = None, max_files: int = 80
    ) -> dict[str, Any]:
        return await self._review(project_id, categories, max_files, save=True)

    async def find_bugs(self, project_id: str, max_files: int = 120) -> dict[str, Any]:
        result = await self._review(
            project_id,
            ["bugs", "logic", "error_handling", "security"],
            max_files,
            save=False,
        )
        allowed = {"bugs", "logic", "error_handling", "security"}
        result["findings"] = [
            finding for finding in result["findings"] if finding.get("category") in allowed
        ]
        result["counts"] = {
            severity: sum(
                1 for finding in result["findings"] if finding.get("severity") == severity
            )
            for severity in SEVERITIES
        }
        result["note"] = (
            "Static bug/security review only. Findings are evidence-based, not a guarantee "
            "that the project is bug-free."
        )
        return result

    # -- search and read -------------------------------------------------

    def search_files(self, project_id: str, query: str, limit: int = 50) -> dict[str, Any]:
        project = self._project(project_id)
        text = str(query or "").strip()
        if not text or len(text) > 200:
            raise MCPToolError("query must be between 1 and 200 characters.", code="invalid_argument")
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise MCPToolError("limit must be between 1 and 100.", code="invalid_argument")
        index = project.get("index") or {}
        lowered = text.lower()
        matches: list[dict[str, Any]] = []
        seen: set[str] = set()
        for file in index.get("files") or []:
            path = str(file.get("path") or "")
            if lowered in path.lower():
                matches.append(
                    {
                        "path": path,
                        "line": 0,
                        "match": "path",
                        "snippet": path,
                        "language": file.get("language", "Text"),
                    }
                )
                seen.add(path)
                if len(matches) >= limit:
                    break
        if len(matches) < limit:
            for item in search_project(project, text, limit=limit):
                if item["path"] in seen:
                    continue
                matches.append({**item, "match": "content"})
                if len(matches) >= limit:
                    break
        return {
            "status": "ok",
            "project_id": project["id"],
            "query": text,
            "limit": limit,
            "matches": matches,
            "truncated": len(matches) >= limit,
        }

    def read_file(self, project_id: str, path: str, max_chars: int = 100_000) -> dict[str, Any]:
        project = self._project(project_id)
        relative = _validate_relative_path(path)
        if not isinstance(max_chars, int) or not 1_000 <= max_chars <= MAX_READ_CHARS:
            raise MCPToolError(
                f"max_chars must be between 1000 and {MAX_READ_CHARS}.",
                code="invalid_argument",
            )
        indexed = {
            str(file.get("path")) for file in (project.get("index") or {}).get("files") or []
        }
        if relative not in indexed:
            raise MCPToolError(
                "Only indexed project files can be read. Rescan the project if the file is new.",
                code="not_indexed",
            )
        try:
            result = read_project_file(project, relative, max_chars=max_chars)
        except ProjectScanError as exc:
            raise MCPToolError(str(exc), code="file_blocked") from exc
        except OSError as exc:
            raise MCPToolError(f"Could not read the file: {exc}", code="read_failed") from exc
        return {
            "status": "ok",
            "project_id": project["id"],
            **result,
            "note": "Secret-looking files and paths outside the attached project are blocked.",
        }

    # -- git -------------------------------------------------------------

    def git_status(self, project_id: str) -> dict[str, Any]:
        project = self._project(project_id)
        try:
            repo = GitRepo(project["root_path"])
            status = repo.status()
        except GitError as exc:
            raise MCPToolError(str(exc), code="git_failed") from exc
        except Exception as exc:
            raise MCPToolError(
                f"Could not read Git status: {redact_text(exc, 300)}",
                code="git_failed",
            ) from exc
        remotes = [
            {"name": item.get("name"), "url": _clean_remote(item.get("url", ""))}
            for item in status.get("remotes") or []
        ]
        for key in ("staged", "unstaged", "untracked"):
            status[key] = list(status.get(key) or [])[:200]
        status["remotes"] = remotes
        status["truncated"] = any(
            len(status.get(key) or []) >= 200 for key in ("staged", "unstaged", "untracked")
        )
        return {
            "status": "ok",
            "project_id": project["id"],
            "project_name": project.get("name"),
            **status,
        }

    # -- tests and approval ---------------------------------------------

    def _plans(self, project: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            payload = detect_test_plans(project)
        except Exception as exc:
            raise MCPToolError(
                f"Could not detect test plans: {redact_text(exc, 300)}",
                code="test_detection_failed",
            ) from exc
        return list(payload.get("plans") or [])

    async def run_tests(
        self,
        project_id: str,
        plan_id: str = "",
        approval_id: str = "",
        isolated: bool = True,
        timeout_seconds: int = 300,
        include_output: bool = False,
    ) -> dict[str, Any]:
        project = self._project(project_id)
        if not isinstance(timeout_seconds, int) or not 10 <= timeout_seconds <= 600:
            raise MCPToolError(
                "timeout_seconds must be between 10 and 600.",
                code="invalid_argument",
            )
        if not isinstance(isolated, bool) or not isinstance(include_output, bool):
            raise MCPToolError("isolated and include_output must be booleans.", code="invalid_argument")
        plans = self._plans(project)
        if not plans:
            raise MCPToolError(
                "No supported test configuration was detected in this project.",
                code="no_test_plan",
            )
        selected_plan: dict[str, Any] | None = None
        requested_plan = str(plan_id or "").strip()
        if requested_plan:
            _validate_id(requested_plan, "plan_id")
            selected_plan = next((plan for plan in plans if plan.get("id") == requested_plan), None)
            if not selected_plan:
                raise MCPToolError(
                    "That test plan is no longer available. Call run_tests without plan_id to list plans.",
                    code="unknown_plan",
                )
        if not approval_id:
            if not requested_plan:
                available = [plan for plan in plans if plan.get("available")]
                if len(available) == 1:
                    selected_plan = available[0]
                else:
                    return {
                        "status": "plan_required",
                        "project_id": project["id"],
                        "plans": [
                            {
                                "id": plan.get("id"),
                                "framework": plan.get("framework"),
                                "language": plan.get("language"),
                                "command": plan.get("command"),
                                "available": bool(plan.get("available")),
                                "reason": plan.get("reason"),
                            }
                            for plan in plans
                        ],
                        "message": "Choose a plan_id and call run_tests again. No command has been run.",
                    }
            if selected_plan is None:
                selected_plan = next(
                    (plan for plan in plans if plan.get("id") == requested_plan), None
                )
            if selected_plan is None:
                raise MCPToolError("A test plan could not be selected.", code="unknown_plan")
            if not selected_plan.get("available"):
                raise MCPToolError(
                    f"{selected_plan.get('framework')} is detected but its command is not available on PATH.",
                    code="test_unavailable",
                )
            expires_at = (
                datetime.now(timezone.utc) + timedelta(minutes=APPROVAL_MINUTES)
            ).isoformat(timespec="seconds")
            approval = self.db.create_mcp_approval(
                project["id"],
                str(selected_plan.get("id")),
                str(selected_plan.get("command")),
                expires_at,
            )
            return {
                "status": "approval_required",
                "project_id": project["id"],
                "project_name": project.get("name"),
                "approval_id": approval["id"],
                "plan_id": approval["plan_id"],
                "framework": selected_plan.get("framework"),
                "language": selected_plan.get("language"),
                "command": approval["command"],
                "isolated": isolated,
                "expires_at": approval["expires_at"],
                "message": (
                    "A human must approve this exact command in RepoPilot → Settings → MCP Server "
                    "→ Pending test approvals. Then call run_tests again with this approval_id. "
                    "Nothing has run yet."
                ),
            }

        approval_id = _validate_id(approval_id, "approval_id")
        approval = self.db.get_mcp_approval(approval_id)
        if not approval:
            raise MCPToolError("Approval not found.", code="approval_invalid")
        if approval["project_id"] != project["id"]:
            raise MCPToolError("Approval belongs to a different project.", code="approval_invalid")
        if approval["status"] != "approved":
            raise MCPToolError(
                f"Approval is {approval['status']}; a human must approve it in RepoPilot first.",
                code="approval_required",
            )
        if approval["expires_at"] < now_iso():
            raise MCPToolError("The approval has expired. Request a new run.", code="approval_expired")
        if not selected_plan:
            selected_plan = next(
                (plan for plan in plans if plan.get("id") == approval["plan_id"]), None
            )
        if not selected_plan or selected_plan.get("command") != approval["command"]:
            raise MCPToolError(
                "The detected test command changed since approval; request a new approval.",
                code="approval_invalid",
            )
        if not selected_plan.get("available"):
            raise MCPToolError(
                f"{selected_plan.get('framework')} is not available on PATH.",
                code="test_unavailable",
            )
        if not self.db.consume_mcp_approval(approval_id):
            raise MCPToolError(
                "That approval was already used or expired. Request a new run.",
                code="approval_invalid",
            )
        run = await self.test_runner.start(
            project,
            selected_plan,
            approved=True,
            isolated=isolated,
            timeout=timeout_seconds,
        )
        run_id = run["id"]
        deadline = time.monotonic() + timeout_seconds + 20
        latest: dict[str, Any] = run
        while latest.get("status") == "running" and time.monotonic() < deadline:
            await asyncio.sleep(0.35)
            latest = self.db.get_test_run(run_id) or latest
        if latest.get("status") == "running":
            await self.test_runner.stop(run_id)
            latest = self.db.get_test_run(run_id) or latest
        report = latest.get("report") or {}
        counts = report.get("counts") or {}
        result: dict[str, Any] = {
            "status": "ok" if latest.get("status") in {"passed", "failed"} else latest.get("status"),
            "project_id": project["id"],
            "run_id": run_id,
            "approval_id": approval_id,
            "command": selected_plan.get("command"),
            "framework": selected_plan.get("framework"),
            "test_status": latest.get("status"),
            "exit_code": report.get("exit_code"),
            "duration_seconds": report.get("duration_seconds"),
            "counts": counts,
            "failed_tests": report.get("failed_tests") or [],
            "isolated": isolated,
            "message": report.get("note") or "",
        }
        if include_output:
            result["output_tail"] = redact_text(str(latest.get("output") or "")[-4000:])
        return result

    # -- report ----------------------------------------------------------

    async def generate_report(self, project_id: str, max_files: int = 120) -> dict[str, Any]:
        review = await self._review(project_id, None, max_files, save=True)
        project = self._project(project_id)
        info = self.project_info(project_id)
        lines = [
            f"# RepoPilot report: {project.get('name')}",
            "",
            f"Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
            f"Project: {project.get('name')} (`{project.get('root_path')}`)",
            f"Indexed files: {info['project'].get('file_count')}",
            f"Index timestamp: {info['project'].get('indexed_at')}",
            "",
            "## Summary",
            "",
            str(info.get("summary") or "No project summary is available."),
            "",
            "## Languages",
            "",
        ]
        lines.extend(
            f"- {item.get('name')}: {item.get('files', 0)} files"
            for item in info.get("languages") or []
        )
        if not info.get("languages"):
            lines.append("- None detected")
        lines.extend(["", "## Frameworks", ""])
        lines.extend(f"- {name}" for name in info.get("frameworks") or [])
        if not info.get("frameworks"):
            lines.append("- None detected")
        lines.extend(["", "## Static review", "", str(review.get("summary") or "")])
        counts = review.get("counts") or {}
        lines.append("")
        lines.append(
            "Severity counts: "
            + ", ".join(f"{key} {counts.get(key, 0)}" for key in SEVERITIES)
        )
        findings = review.get("findings") or []
        if findings:
            lines.extend(["", "### Findings", ""])
            for finding in findings[:MAX_REVIEW_FINDINGS]:
                lines.append(
                    f"- **{finding.get('severity', 'info')}** · {finding.get('title')} "
                    f"(`{finding.get('file')}`:{finding.get('line', 0)})"
                )
                if finding.get("suggestion"):
                    lines.append(f"  - Fix: {finding['suggestion']}")
        else:
            lines.extend(["", "No static findings were reported."])
        lines.extend(
            [
                "",
                "## Security notes",
                "",
                "- Generated read-only from an explicitly authorized RepoPilot project.",
                "- Static analysis only; no provider API keys were used.",
                "- No file was modified; this report is returned as text.",
                "",
            ]
        )
        filename = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{project.get('name')}-repopilot-report.md")
        return {
            "status": "ok",
            "project_id": project["id"],
            "review_id": review.get("review_id"),
            "filename": filename,
            "markdown": "\n".join(lines),
            "counts": counts,
            "note": "Report content only; no file was modified.",
        }


def default_database() -> Database:
    """Open the same database the desktop app uses."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return Database(DB_PATH)
