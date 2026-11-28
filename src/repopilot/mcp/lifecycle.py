"""Reliable lifecycle management for RepoPilot's own Streamable HTTP server.

The desktop app owns the server process. It checks the port before spawning,
waits for a real MCP handshake instead of a raw TCP connect, keeps a PID/lock
file to prevent duplicates, and restarts a process that exits unexpectedly.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from ..config import (
    MCP_DEFAULT_PORT,
    MCP_ENDPOINT,
    MCP_HOST,
    ROOT,
    loopback_host,
    valid_mcp_port,
)
from .connections import ConnectorConfig, MCPConnectionManager
from .logging_utils import log_event

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db import Database


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError, OSError) as exc:
        return isinstance(exc, PermissionError)
    return True


def port_available(port: int) -> bool:
    """Return True only when a loopback bind succeeds right now."""

    if not valid_mcp_port(port):
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def endpoint_url(port: int) -> str:
    host = MCP_HOST
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}{MCP_ENDPOINT}"


class MCPServerLifecycle:
    """Start, adopt, monitor and stop the local MCP HTTP process."""

    STARTUP_TIMEOUT_SECONDS = 12.0
    WATCHDOG_INTERVAL_SECONDS = 5.0
    MAX_RESTARTS_PER_MINUTE = 3

    def __init__(self, db: "Database") -> None:
        self.db = db
        self.data_dir = db.path.parent
        self.pid_path = self.data_dir / "mcp-server.pid"
        self.lock_path = self.data_dir / "mcp-server.lock"
        self.log_path = self.data_dir / "mcp-server.log"
        self.process: subprocess.Popen[bytes] | None = None
        self.adopted = False
        self.adopted_pid = 0
        self.started_at = ""
        self._lock_handle: Any = None
        self._stop_event = threading.Event()
        self._watchdog: threading.Thread | None = None
        self._restart_times: list[float] = []
        self._thread_lock = threading.RLock()

    # -- status -----------------------------------------------------------

    def _enabled(self) -> bool:
        return self.db.get_setting("mcp_enabled", "0") == "1"

    def _transport(self) -> str:
        return (self.db.get_setting("mcp_transport", "stdio") or "stdio").strip().lower()

    def _port(self) -> int:
        raw = self.db.get_setting("mcp_http_port", str(MCP_DEFAULT_PORT))
        return int(raw) if valid_mcp_port(raw) else MCP_DEFAULT_PORT

    def is_running(self) -> bool:
        with self._thread_lock:
            if self.process is not None and self.process.poll() is None:
                return True
            return self.adopted

    def status(self) -> dict[str, Any]:
        with self._thread_lock:
            return {
                "enabled": self._enabled(),
                "transport": self._transport(),
                "port": self._port(),
                "host": MCP_HOST,
                "endpoint": endpoint_url(self._port()),
                "running": self.is_running(),
                "adopted": self.adopted,
                "pid": (self.process.pid if self.process else self.adopted_pid),
                "started_at": self.started_at,
                "log_path": str(self.log_path),
            }

    # -- health -----------------------------------------------------------

    def _health_config(self, port: int | None = None) -> ConnectorConfig:
        return ConnectorConfig(
            key="server-health",
            name="RepoPilot MCP server",
            transport="http",
            url=endpoint_url(port or self._port()),
            timeout_seconds=3,
            retries=0,
        )

    def _probe(self, port: int | None = None) -> Any:
        return MCPConnectionManager.probe(self._health_config(port))

    def _log_tail(self, limit: int = 12) -> str:
        if not self.log_path.exists():
            return "no server log output"
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return "server log could not be read"
        return "\n".join(lines[-limit:])

    # -- instance lock ----------------------------------------------------

    def _acquire_lock(self) -> bool:
        self._release_lock()
        handle = self.lock_path.open("a+b")
        try:
            handle.seek(0)
            if not handle.read(1):
                handle.seek(0)
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover - POSIX branch
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._lock_handle = handle
        return True

    def _release_lock(self) -> None:
        handle = self._lock_handle
        self._lock_handle = None
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover - POSIX branch
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            handle.close()

    def _live_pid(self) -> int:
        try:
            pid = int(self.pid_path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            return 0
        if pid_alive(pid):
            return pid
        try:
            self.pid_path.unlink()
        except OSError:
            pass
        return 0

    # -- start ------------------------------------------------------------

    def start(self) -> tuple[bool, str]:
        with self._thread_lock:
            if not self._enabled():
                return False, "MCP is disabled."
            transport = self._transport()
            if transport not in {"http", "streamable-http"}:
                return (
                    False,
                    "HTTP server startup requires the Streamable HTTP transport in MCP settings.",
                )
            if self.is_running():
                return True, "MCP server is already running."

            port = self._port()
            endpoint = endpoint_url(port)
            if not valid_mcp_port(port) or not loopback_host(MCP_HOST):
                return False, "The configured MCP host or port is invalid."

            if not port_available(port):
                health = self._probe(port)
                if bool(getattr(health, "ok", False)):
                    self._adopt(port)
                    return True, f"Adopted an already running MCP server at {endpoint}."
                return (
                    False,
                    f"Port {port} is already in use by a process that is not a healthy "
                    f"RepoPilot MCP server. Stop it or choose another port.",
                )

            if not self._acquire_lock():
                health = self._probe(port)
                if bool(getattr(health, "ok", False)):
                    self._adopt(port)
                    return True, f"Adopted an already running MCP server at {endpoint}."
                return (
                    False,
                    "Another RepoPilot process is starting the MCP server. Retry shortly.",
                )

            live_pid = self._live_pid()
            if live_pid:
                health = self._probe(port)
                if bool(getattr(health, "ok", False)):
                    self._adopt(port, pid=live_pid)
                    return True, f"Adopted an already running MCP server at {endpoint}."
                self._release_lock()
                return (
                    False,
                    f"A stale MCP server PID ({live_pid}) exists but {endpoint} is not healthy. "
                    f"Inspect {self.log_path} before starting another instance.",
                )

            try:
                process = self._spawn(port)
            except Exception as exc:
                self._release_lock()
                log_event("server_start_failed", port=port, error=str(exc))
                return False, f"MCP server could not start: {exc}"

            self.process = process
            try:
                self.pid_path.write_text(str(process.pid), encoding="ascii")
            except OSError:
                pass
            log_event(
                "server_starting",
                port=port,
                host=MCP_HOST,
                endpoint=endpoint,
                pid=process.pid,
                transport="streamable-http",
            )

            deadline = time.monotonic() + self.STARTUP_TIMEOUT_SECONDS
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    tail = self._log_tail()
                    self._cleanup_after_failure()
                    log_event("server_process_exited", port=port, log_tail=tail)
                    return False, f"MCP server exited during startup.\n{tail}"
                health = self._probe(port)
                if bool(getattr(health, "ok", False)):
                    from datetime import datetime, timezone

                    self.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    self._start_watchdog()
                    log_event(
                        "server_ready",
                        port=port,
                        endpoint=endpoint,
                        pid=process.pid,
                        handshake="ok",
                    )
                    return True, f"MCP server is ready at {endpoint}."
                time.sleep(0.15)

            tail = self._log_tail()
            self._cleanup_after_failure()
            log_event("server_start_timeout", port=port, log_tail=tail)
            return False, f"MCP server did not become healthy in time.\n{tail}"

    def _spawn(self, port: int) -> subprocess.Popen[bytes]:
        self._rotate_log()
        log_handle = self.log_path.open("ab")
        environment = dict(os.environ)
        source = str(ROOT / "src")
        environment["PYTHONPATH"] = (
            source + os.pathsep + environment.get("PYTHONPATH", "") if environment.get("PYTHONPATH") else source
        )
        environment["REPOPILOT_DATA_DIR"] = str(self.data_dir)
        environment["PYTHONUTF8"] = "1"
        environment["PYTHONUNBUFFERED"] = "1"
        command = [
            sys.executable,
            "-m",
            "repopilot.mcp.server",
            "--transport",
            "streamable-http",
            "--host",
            MCP_HOST,
            "--port",
            str(port),
        ]
        kwargs: dict[str, Any] = {
            "cwd": str(ROOT),
            "env": environment,
            "stdin": subprocess.DEVNULL,
            "stdout": log_handle,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "nt":  # pragma: no cover - platform branch
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:  # pragma: no cover - platform branch
            kwargs["start_new_session"] = True
        process = subprocess.Popen(command, **kwargs)
        log_handle.close()
        return process

    def _rotate_log(self) -> None:
        if not self.log_path.exists():
            return
        try:
            if self.log_path.stat().st_size < 1_000_000:
                return
            backup = self.log_path.with_suffix(".log.1")
            if backup.exists():
                backup.unlink()
            self.log_path.rename(backup)
        except OSError:
            pass

    def _adopt(self, port: int, pid: int = 0) -> None:
        self.adopted = True
        self.adopted_pid = pid
        self.started_at = self.started_at or ""
        self._stop_event.clear()
        log_event("server_adopted", port=port, endpoint=endpoint_url(port), pid=pid)

    def _cleanup_after_failure(self) -> None:
        self.process = None
        self.adopted = False
        self._release_lock()
        try:
            self.pid_path.unlink()
        except OSError:
            pass

    # -- monitoring -------------------------------------------------------

    def _start_watchdog(self) -> None:
        self._stop_event.clear()
        if self._watchdog and self._watchdog.is_alive():
            return
        self._watchdog = threading.Thread(
            target=self._watchdog_loop, name="repopilot-mcp-watchdog", daemon=True
        )
        self._watchdog.start()

    def _watchdog_loop(self) -> None:
        while not self._stop_event.wait(self.WATCHDOG_INTERVAL_SECONDS):
            with self._thread_lock:
                process = self.process
                if process is not None and process.poll() is not None:
                    log_event("server_process_exited_unexpectedly", pid=process.pid)
                    self.process = None
                    self._release_lock()
                elif self.adopted:
                    continue
                else:
                    continue
            self.ensure_running(reason="watchdog restart")

    def ensure_running(self, *, reason: str = "autostart") -> tuple[bool, str]:
        with self._thread_lock:
            if not self._enabled() or self._transport() not in {"http", "streamable-http"}:
                return False, "HTTP MCP server is not enabled."
            if self.is_running():
                health = self._probe()
                if bool(getattr(health, "ok", False)):
                    return True, "MCP server is healthy."
                log_event("server_unhealthy_restart", reason=reason)
                self.stop()
            window = [stamp for stamp in self._restart_times if time.time() - stamp < 60]
            if len(window) >= self.MAX_RESTARTS_PER_MINUTE:
                return False, "MCP server restarted too often; manual intervention is required."
            self._restart_times = window + [time.time()]
        return self.start()

    def autostart(self) -> tuple[bool, str]:
        if not self._enabled() or self._transport() not in {"http", "streamable-http"}:
            log_event("server_autostart_skipped", reason="disabled or stdio transport")
            return False, "HTTP MCP server is not enabled."
        return self.ensure_running(reason="application startup")

    # -- stop -------------------------------------------------------------

    def stop(self) -> None:
        with self._thread_lock:
            self._stop_event.set()
            watchdog = self._watchdog
            self._watchdog = None
            process = self.process
            self.process = None
            adopted = self.adopted
            self.adopted = False
            pid = process.pid if process else self.adopted_pid
            self.adopted_pid = 0
            self.started_at = ""

            if process is not None:
                try:
                    process.terminate()
                except (OSError, AttributeError):
                    pass
                try:
                    process.wait(timeout=4)
                except Exception:
                    try:
                        process.kill()
                    except (OSError, AttributeError):
                        pass
                    try:
                        process.wait(timeout=2)
                    except Exception:
                        pass
            self._release_lock()
            try:
                self.pid_path.unlink()
            except OSError:
                pass
            if process or adopted:
                log_event("server_stopped", pid=pid, adopted=adopted)

        if watchdog and watchdog.is_alive() and watchdog is not threading.current_thread():
            watchdog.join(timeout=2)

    def close(self) -> None:
        self.stop()
