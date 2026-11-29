"""Non-interactive command runner for the integrated terminal.

The runner executes one already-parsed command with :mod:`subprocess` in an
explicit working directory.  It never wraps the command in a shell, never asks
for a password and never edits a file: the interface shows stdout/stderr, the
exit code and whether the user stopped it.

The implementation upgrades cleanly to a PTY later: the UI only depends on the
``run_command`` contract (streamed lines, a final :class:`CommandResult` and a
cooperative stop flag).
"""

from __future__ import annotations

import os
import queue
import shlex
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

DEFAULT_TIMEOUT = 900
MAX_OUTPUT_LINES = 4000


class CommandError(RuntimeError):
    """The command cannot be run as given (empty, unparsable, bad folder)."""


@dataclass
class CommandResult:
    """The observed outcome of one command; nothing here is inferred."""

    command: str
    cwd: str
    exit_code: int | None
    duration: float
    stopped: bool = False
    timed_out: bool = False
    truncated: bool = False
    output: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.stopped and not self.timed_out and self.exit_code == 0

    def state(self) -> str:
        if self.timed_out:
            return "timed_out"
        if self.stopped:
            return "stopped"
        if self.exit_code is None:
            return "failed"
        return "completed" if self.exit_code == 0 else "failed"

    def summary(self) -> str:
        parts = [self.state().replace("_", " ").capitalize()]
        if self.exit_code is not None:
            parts.append(f"exit {self.exit_code}")
        parts.append(f"{self.duration:.1f}s")
        if self.truncated:
            parts.append("output truncated")
        return " · ".join(parts)


def split_command(command: str) -> list[str]:
    """Split one command line into an argv list without invoking a shell.

    Quotes group arguments (and are removed); backslashes are preserved, which
    matters for Windows paths.  Newlines are rejected because the terminal runs
    exactly one command per line.
    """

    raw = str(command or "").strip()
    if not raw:
        raise CommandError("Enter a command to run.")
    if "\n" in raw or "\r" in raw:
        raise CommandError(
            "Run one command per line. The terminal does not wrap commands in a shell."
        )
    if "\x00" in raw:
        raise CommandError("The command contains an invalid character.")
    try:
        lexer = shlex.shlex(raw, posix=False)
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError as exc:
        raise CommandError(f"Could not parse the command: {exc}") from exc
    cleaned: list[str] = []
    for token in tokens:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
            token = token[1:-1]
        if token:
            cleaned.append(token)
    if not cleaned:
        raise CommandError("Enter a command to run.")
    return cleaned


def resolve_cwd(path: str | os.PathLike[str] | None) -> str:
    """Validate and return an explicit working directory."""

    raw = str(path or "").strip()
    if not raw:
        raise CommandError(
            "Choose a working directory before running a command (attach a project first)."
        )
    try:
        target = Path(raw).expanduser()
    except (OSError, ValueError) as exc:
        raise CommandError(f"The working directory is not valid: {raw}") from exc
    if not target.exists():
        raise CommandError(f"The working directory does not exist: {target}")
    if not target.is_dir():
        raise CommandError(f"The working directory is not a folder: {target}")
    try:
        return str(target.resolve())
    except OSError as exc:
        raise CommandError(f"The working directory is not accessible: {exc}") from exc


def _creation_flags() -> int:
    if os.name != "nt":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    # Keep child Python processes on UTF-8 so streamed output is not mojibake.
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return env


def stop_process(process: subprocess.Popen) -> None:
    """Terminate a process (and its children) without waiting forever."""

    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                check=False,
                timeout=10,
                creationflags=_creation_flags(),
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        process.terminate()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass


def run_command(
    command: str,
    cwd: str | os.PathLike[str] | None,
    on_line: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_lines: int = MAX_OUTPUT_LINES,
) -> CommandResult:
    """Run ``command`` in ``cwd``, streaming output to ``on_line``.

    ``should_stop`` is polled between output lines; when it returns True the
    process tree is terminated and the result records ``stopped=True``.
    """

    argv = split_command(command)
    workdir = resolve_cwd(cwd)
    started = time.monotonic()
    should_stop = should_stop or (lambda: False)
    try:
        process = subprocess.Popen(
            argv,
            cwd=workdir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
            env=_child_env(),
            creationflags=_creation_flags(),
        )
    except FileNotFoundError as exc:
        raise CommandError(
            f"Command not found: {argv[0]}. Check the executable name or PATH."
        ) from exc
    except (OSError, ValueError) as exc:
        raise CommandError(f"The command could not start: {exc}") from exc

    stream: queue.Queue[str | None] = queue.Queue()

    def read_output() -> None:
        stdout = process.stdout
        if stdout is None:
            stream.put(None)
            return
        try:
            for line in stdout:
                stream.put(line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            try:
                stdout.close()
            except OSError:
                pass
            stream.put(None)

    reader = threading.Thread(target=read_output, name="repopilot-terminal", daemon=True)
    reader.start()

    output: list[str] = []
    stopped = False
    timed_out = False
    truncated = False
    finished = False

    def emit(line: str) -> None:
        nonlocal truncated
        if len(output) >= max_lines:
            truncated = True
            return
        output.append(line)
        if on_line is not None:
            try:
                on_line(line)
            except Exception:  # a display callback must never break the runner
                pass

    while True:
        if should_stop():
            stopped = True
            stop_process(process)
        try:
            line = stream.get(timeout=0.1)
        except queue.Empty:
            line = ""
            if time.monotonic() - started > timeout:
                timed_out = True
                stop_process(process)
        if line is None:
            finished = True
            break
        if line:
            emit(line)
        if stopped or timed_out:
            # Drain what the process already wrote, then stop reading.
            while True:
                try:
                    pending = stream.get_nowait()
                except queue.Empty:
                    break
                if pending:
                    emit(pending)
                if pending is None:
                    finished = True
                    break
            break

    if not finished:
        # Give the reader a bounded moment to flush the final lines.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                pending = stream.get(timeout=0.05)
            except queue.Empty:
                if process.poll() is not None:
                    break
                continue
            if pending is None:
                break
            if pending:
                emit(pending)

    try:
        exit_code = process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        stop_process(process)
        exit_code = process.poll()

    return CommandResult(
        command=command,
        cwd=workdir,
        exit_code=exit_code,
        duration=time.monotonic() - started,
        stopped=stopped,
        timed_out=timed_out,
        truncated=truncated,
        output=output,
    )
