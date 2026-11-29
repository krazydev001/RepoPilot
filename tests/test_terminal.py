from __future__ import annotations

import sys
import threading
import time

import pytest

from repopilot.terminal import CommandError, resolve_cwd, run_command, split_command


def test_split_command_preserves_windows_paths_and_strips_quotes():
    assert split_command("python -m pytest -q") == ["python", "-m", "pytest", "-q"]
    assert split_command(r'"C:\Program Files\Python\python.exe" -V') == [
        r"C:\Program Files\Python\python.exe",
        "-V",
    ]
    assert split_command(r'"C:\tools\run.cmd" --flag "a b"') == [
        r"C:\tools\run.cmd",
        "--flag",
        "a b",
    ]


def test_split_command_rejects_empty_and_multiline_commands():
    with pytest.raises(CommandError):
        split_command("   ")
    with pytest.raises(CommandError, match="one command per line"):
        split_command("echo one\necho two")


def test_run_command_streams_output_and_exit_code(tmp_path):
    lines: list[str] = []
    result = run_command(
        f'"{sys.executable}" -c "print(1 + 1)"',
        tmp_path,
        on_line=lines.append,
        timeout=60,
    )

    assert result.exit_code == 0
    assert lines == ["2"]
    assert result.ok is True
    assert result.state() == "completed"
    assert result.cwd == str(tmp_path.resolve())
    assert "exit 0" in result.summary()


def test_run_command_reports_a_failing_exit_code(tmp_path):
    result = run_command(
        f'"{sys.executable}" -c "import sys; sys.exit(3)"',
        tmp_path,
        timeout=60,
    )

    assert result.exit_code == 3
    assert result.ok is False
    assert result.state() == "failed"
    assert result.stopped is False


def test_run_command_explains_a_missing_executable(tmp_path):
    with pytest.raises(CommandError, match="not found"):
        run_command("definitely-not-a-real-command-xyz", tmp_path)


def test_resolve_cwd_requires_an_existing_folder(tmp_path):
    assert resolve_cwd(tmp_path) == str(tmp_path.resolve())
    with pytest.raises(CommandError, match="does not exist"):
        resolve_cwd(tmp_path / "missing")
    with pytest.raises(CommandError, match="Choose a working directory"):
        resolve_cwd("")


def test_run_command_stop_terminates_a_long_running_command(tmp_path):
    lines: list[str] = []
    stop = threading.Event()
    results: list[object] = []

    def worker() -> None:
        results.append(
            run_command(
                f'"{sys.executable}" -u -c "import time; print(\'started\'); time.sleep(30)"',
                tmp_path,
                on_line=lines.append,
                should_stop=stop.is_set,
                timeout=120,
            )
        )

    thread = threading.Thread(target=worker, daemon=True)
    started = time.monotonic()
    thread.start()
    deadline = started + 20
    while time.monotonic() < deadline and "started" not in lines:
        time.sleep(0.05)
    assert "started" in lines
    stop.set()
    thread.join(timeout=20)

    assert not thread.is_alive()
    assert results, "the command never returned"
    result = results[0]
    assert result.stopped is True
    assert result.timed_out is False
    assert result.state() == "stopped"
    assert time.monotonic() - started < 25


def test_run_command_timeout_is_reported(tmp_path):
    result = run_command(
        f'"{sys.executable}" -c "import time; time.sleep(20)"',
        tmp_path,
        timeout=1,
    )

    assert result.timed_out is True
    assert result.state() == "timed_out"
    assert result.ok is False
