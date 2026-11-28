"""RepoPilot's Model Context Protocol server.

This is a real MCP server built on the official Python SDK. It speaks the
standard stdio and Streamable HTTP transports and exposes the nine RepoPilot
tools documented in :mod:`repopilot.mcp.service`.

Run it from a client (stdio)::

    python -m repopilot.mcp.server --transport stdio

or start the loopback HTTP endpoint (Streamable HTTP)::

    python -m repopilot.mcp.server --transport streamable-http --port 8765

The HTTP endpoint is always bound to loopback. The desktop app's MCP Manager
starts and stops the HTTP process for you.
"""

from __future__ import annotations

import argparse
import inspect
import logging
import re
import signal
import sys
import time
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError as SDKToolError

from ..config import (
    APP_NAME,
    APP_VERSION,
    DB_PATH,
    MCP_DEFAULT_PORT,
    MCP_ENDPOINT,
    MCP_HOST,
    loopback_host,
    valid_mcp_port,
)
from ..db import Database
from .service import (
    MCPService,
    MCPToolError,
    audit_arguments,
    redact_text,
)

INSTRUCTIONS = """RepoPilot exposes local project intelligence to MCP clients.

Every project attached in RepoPilot is available to MCP automatically; no manual
authorization step is needed. Pass a project_id to choose one. When exactly one
project is attached you can omit project_id and that project is selected for you.
There is no arbitrary filesystem path access. All tools are read-only except
repopilot_run_tests, which requires a per-run approval by a human in the RepoPilot
desktop app. Provider API keys are never available to MCP clients.

If a test tool returns approval_required, show the project, command and
approval_id to the user, ask them to approve it in RepoPilot, then call the tool
again with the approval_id. Never claim tests passed unless the tool result
reports a completed run.
"""


def _safe_client_name(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"[^A-Za-z0-9 ._@/+\-]", "", text)
    return text[:120]


def client_label(ctx: Context) -> str:
    """Best-effort client identity; never used as an authorization factor."""
    name = ""
    version = ""
    try:
        params = getattr(ctx.session, "client_params", None)
        info = getattr(params, "client_info", None)
        name = _safe_client_name(getattr(info, "name", ""))
        version = _safe_client_name(getattr(info, "version", ""))
    except Exception:
        pass
    transport = "http" if getattr(ctx, "headers", None) else "stdio"
    label = f"{name} {version}".strip() or "MCP client"
    return f"{label} · {transport}"


def _audit_failure(
    db: Database,
    tool: str,
    project_id: str,
    arguments: dict[str, Any],
    client: str,
    started: float,
    status: str,
    message: str,
) -> None:
    try:
        db.record_mcp_audit(
            tool=tool,
            project_id=project_id or None,
            args=audit_arguments(tool, arguments),
            status=status,
            message=redact_text(message, 800),
            duration_ms=int((time.perf_counter() - started) * 1000),
            client=client,
        )
    except Exception:
        # Auditing must never turn a successful tool call into a crash. The
        # database is local and normally healthy; a failure is visible on stderr.
        print("RepoPilot MCP: could not write audit log", file=sys.stderr)


async def _audited(
    db: Database,
    tool: str,
    project_id: str,
    arguments: dict[str, Any],
    ctx: Context,
    operation,
    *,
    test_status: bool = False,
) -> Any:
    started = time.perf_counter()
    client = client_label(ctx)
    try:
        result = operation()
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, dict):
            status = str(result.get("status") or "ok")
            if test_status:
                status = str(result.get("test_status") or status)
            message = str(result.get("message") or result.get("summary") or "")[:500]
        else:
            status = "ok"
            message = ""
        try:
            db.record_mcp_audit(
                tool=tool,
                project_id=project_id or None,
                args=audit_arguments(tool, arguments),
                status=status,
                message=message,
                duration_ms=int((time.perf_counter() - started) * 1000),
                client=client,
            )
        except Exception:
            print("RepoPilot MCP: could not write audit log", file=sys.stderr)
        return result
    except MCPToolError as exc:
        _audit_failure(
            db,
            tool,
            project_id,
            arguments,
            client,
            started,
            "denied" if exc.code in {"not_authorized", "server_disabled"} else "error",
            exc.message,
        )
        # The SDK uses its own ToolError for an expected, user-facing failure.
        # Raising MCPToolError directly would be logged as an unexpected crash
        # and the client would lose the safe message.
        raise SDKToolError(exc.message) from None
    except Exception as exc:  # pragma: no cover - defensive boundary
        message = f"{type(exc).__name__}: {exc}"
        _audit_failure(db, tool, project_id, arguments, client, started, "error", message)
        raise SDKToolError(
            "The RepoPilot tool failed safely. Check the MCP audit log for details."
        ) from None


def build_server(db: Database | None = None) -> MCPServer:
    """Register all RepoPilot tools on an official SDK server."""
    db = db or Database(DB_PATH)
    service = MCPService(db)
    server = MCPServer(
        name=APP_NAME,
        title="RepoPilot MCP Server",
        description="Local project scanning, review, search, Git and approved test execution.",
        instructions=INSTRUCTIONS,
        version=APP_VERSION,
        log_level="WARNING",
    )

    @server.tool(
        name="repopilot_scan_project",
        title="Scan RepoPilot project",
        description=(
            "Rescan and re-index an attached RepoPilot project. Use this after files change. "
            "Returns a compact index summary, not the full file tree."
        ),
    )
    async def repopilot_scan_project(ctx: Context, project_id: str = "") -> dict[str, Any]:
        arguments = {"project_id": project_id}
        return await _audited(
            db,
            "repopilot_scan_project",
            project_id,
            arguments,
            ctx,
            lambda: service.scan_project(project_id),
        )

    @server.tool(
        name="repopilot_review_code",
        title="Review RepoPilot project code",
        description=(
            "Run reproducible static analysis over an attached project and return findings with "
            "severity, file, line and suggested fix. Static only; no API keys or model calls."
        ),
    )
    async def repopilot_review_code(
        ctx: Context,
        project_id: str = "",
        categories: list[str] | None = None,
        max_files: int = 80,
    ) -> dict[str, Any]:
        arguments = {
            "project_id": project_id,
            "categories": categories or [],
            "max_files": max_files,
        }
        return await _audited(
            db,
            "repopilot_review_code",
            project_id,
            arguments,
            ctx,
            lambda: service.review_code(project_id, categories, max_files),
        )

    @server.tool(
        name="repopilot_find_bugs",
        title="Find likely bugs",
        description=(
            "Focus static analysis on bugs, logic, error handling and security. Evidence-based "
            "findings only; never a guarantee that a project is bug-free."
        ),
    )
    async def repopilot_find_bugs(
        ctx: Context,
        project_id: str = "",
        max_files: int = 120,
    ) -> dict[str, Any]:
        arguments = {"project_id": project_id, "max_files": max_files}
        return await _audited(
            db,
            "repopilot_find_bugs",
            project_id,
            arguments,
            ctx,
            lambda: service.find_bugs(project_id, max_files),
        )

    @server.tool(
        name="repopilot_run_tests",
        title="Run project tests with approval",
        description=(
            "Detect a project test plan and run it only after a human approves the exact command "
            "in RepoPilot. First call without approval_id returns plans or an approval_id; call "
            "again with approval_id after approval. Tests run isolated by default."
        ),
    )
    async def repopilot_run_tests(
        ctx: Context,
        project_id: str = "",
        plan_id: str = "",
        approval_id: str = "",
        isolated: bool = True,
        timeout_seconds: int = 300,
        include_output: bool = False,
    ) -> dict[str, Any]:
        arguments = {
            "project_id": project_id,
            "plan_id": plan_id,
            "approval_id": approval_id,
            "isolated": isolated,
            "timeout_seconds": timeout_seconds,
            "include_output": include_output,
        }
        return await _audited(
            db,
            "repopilot_run_tests",
            project_id,
            arguments,
            ctx,
            lambda: service.run_tests(
                project_id,
                plan_id=plan_id,
                approval_id=approval_id,
                isolated=isolated,
                timeout_seconds=timeout_seconds,
                include_output=include_output,
            ),
            test_status=True,
        )

    @server.tool(
        name="repopilot_get_project_info",
        title="Get RepoPilot project information",
        description=(
            "Read the summary, index timestamp, languages, frameworks, dependencies, entry points "
            "and test files for an attached RepoPilot project."
        ),
    )
    async def repopilot_get_project_info(ctx: Context, project_id: str = "") -> dict[str, Any]:
        arguments = {"project_id": project_id}
        return await _audited(
            db,
            "repopilot_get_project_info",
            project_id,
            arguments,
            ctx,
            lambda: service.project_info(project_id),
        )

    @server.tool(
        name="repopilot_search_files",
        title="Search RepoPilot project files",
        description=(
            "Search indexed file paths and text inside an attached project. Returns bounded "
            "snippets; secret-looking files are excluded."
        ),
    )
    async def repopilot_search_files(
        ctx: Context,
        query: str,
        project_id: str = "",
        limit: int = 50,
    ) -> dict[str, Any]:
        arguments = {"project_id": project_id, "query": query, "limit": limit}
        return await _audited(
            db,
            "repopilot_search_files",
            project_id,
            arguments,
            ctx,
            lambda: service.search_files(project_id, query, limit),
        )

    @server.tool(
        name="repopilot_read_file",
        title="Read a RepoPilot project file",
        description=(
            "Read one indexed file from an attached project. Paths are relative, traversal is "
            "blocked, secret files are blocked, and output is capped."
        ),
    )
    async def repopilot_read_file(
        ctx: Context,
        path: str,
        project_id: str = "",
        max_chars: int = 100_000,
    ) -> dict[str, Any]:
        arguments = {"project_id": project_id, "path": path, "max_chars": max_chars}
        return await _audited(
            db,
            "repopilot_read_file",
            project_id,
            arguments,
            ctx,
            lambda: service.read_file(project_id, path, max_chars),
        )

    @server.tool(
        name="repopilot_git_status",
        title="Get RepoPilot Git status",
        description=(
            "Read Git branch, HEAD, remotes and staged/unstaged/untracked changes for an "
            "attached project. This tool never stages, commits, pulls or pushes."
        ),
    )
    async def repopilot_git_status(ctx: Context, project_id: str = "") -> dict[str, Any]:
        arguments = {"project_id": project_id}
        return await _audited(
            db,
            "repopilot_git_status",
            project_id,
            arguments,
            ctx,
            lambda: service.git_status(project_id),
        )

    @server.tool(
        name="repopilot_generate_report",
        title="Generate a RepoPilot report",
        description=(
            "Generate a Markdown project and static-review report. The report is returned as text; "
            "this tool does not write files."
        ),
    )
    async def repopilot_generate_report(
        ctx: Context,
        project_id: str = "",
        max_files: int = 120,
    ) -> dict[str, Any]:
        arguments = {"project_id": project_id, "max_files": max_files}
        return await _audited(
            db,
            "repopilot_generate_report",
            project_id,
            arguments,
            ctx,
            lambda: service.generate_report(project_id, max_files),
        )

    return server


def _port_from_setting(db: Database) -> int:
    value = db.get_setting("mcp_http_port", str(MCP_DEFAULT_PORT)) or str(MCP_DEFAULT_PORT)
    return int(value) if valid_mcp_port(value) else MCP_DEFAULT_PORT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the RepoPilot MCP server.")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default=MCP_HOST,
        help=f"Loopback host for Streamable HTTP (default: {MCP_HOST})",
    )
    parser.add_argument("--port", type=int, default=0, help="Port for Streamable HTTP")
    parser.add_argument(
        "--json-response",
        action="store_true",
        help="Use JSON responses instead of SSE for Streamable HTTP (some clients prefer this).",
    )
    args = parser.parse_args(argv)

    if not loopback_host(args.host):
        print(
            "RepoPilot MCP: HTTP is restricted to loopback addresses.", file=sys.stderr
        )
        return 2

    db = Database(DB_PATH)
    if not MCPService(db).enabled():
        print(
            "RepoPilot MCP is disabled. Enable it in RepoPilot → Settings → MCP Server.",
            file=sys.stderr,
        )
        return 2

    port = args.port or _port_from_setting(db)
    if not valid_mcp_port(port):
        print("RepoPilot MCP: port must be between 1024 and 65535.", file=sys.stderr)
        return 2

    # Ensure all logging goes to stderr, never stdout. In stdio mode, stdout is
    # exclusively for JSON-RPC frames; any log line on stdout corrupts the
    # protocol.
    for handler in list(logging.root.handlers):
        logging.root.removeHandler(handler)
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.root.addHandler(stderr_handler)
    logging.root.setLevel(logging.WARNING)
    # Also configure the MCP SDK's logger
    logging.getLogger("mcp").setLevel(logging.WARNING)
    logging.getLogger("mcp.server").setLevel(logging.WARNING)

    server = build_server(db)
    if args.transport == "stdio":
        # stdio must keep stdout exclusively for JSON-RPC frames. All diagnostics
        # go to stderr, which clients may surface in their MCP logs.
        print("RepoPilot MCP stdio server ready.", file=sys.stderr, flush=True)

        # Handle clean shutdown on SIGTERM/SIGINT
        def _signal_handler(signum, frame):
            print("RepoPilot MCP: shutting down.", file=sys.stderr, flush=True)
            raise SystemExit(0)

        try:
            signal.signal(signal.SIGTERM, _signal_handler)
            signal.signal(signal.SIGINT, _signal_handler)
        except (OSError, ValueError):
            pass  # Windows may not support all signals

        server.run("stdio")
    else:
        from .local_apps import LocalAppAuthMiddleware, LocalAppStore

        store = LocalAppStore(db)
        # Local application tokens apply only once an application exists and the
        # requirement is enabled, so a fresh install keeps working unchanged.
        guarded = store.require_token() and bool(store.enabled_http_apps())
        print(
            f"RepoPilot MCP Streamable HTTP listening on "
            f"http://{args.host}:{port}{MCP_ENDPOINT}"
            + (" · local app token required" if guarded else ""),
            file=sys.stderr,
            flush=True,
        )
        if guarded:
            import uvicorn

            asgi = server.streamable_http_app(
                streamable_http_path=MCP_ENDPOINT,
                json_response=bool(args.json_response),
                host=args.host,
            )
            uvicorn.run(
                LocalAppAuthMiddleware(asgi, store),
                host=args.host,
                port=port,
                log_level="warning",
            )
        else:
            run_kwargs = {
                "host": args.host,
                "port": port,
                "streamable_http_path": MCP_ENDPOINT,
            }
            if args.json_response:
                run_kwargs["json_response"] = True
            server.run("streamable-http", **run_kwargs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
