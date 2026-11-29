"""Background worker that runs one terminal command and streams its output."""

from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from repopilot.terminal import CommandError, CommandResult, run_command


class TerminalWorker(QThread):
    """Run a command off the UI thread.

    ``completed`` replaces Qt's own ``finished`` signal name on purpose: QThread
    already emits ``finished`` and the page needs the real result.
    """

    line = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        command: str,
        cwd: str,
        timeout: float = 900,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._command = command
        self._cwd = cwd
        self._timeout = timeout
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def stopped(self) -> bool:
        return self._stop.is_set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            result = run_command(
                self._command,
                self._cwd,
                on_line=self.line.emit,
                should_stop=self._stop.is_set,
                timeout=self._timeout,
            )
        except CommandError as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # pragma: no cover - defensive
            self.failed.emit(str(exc) or exc.__class__.__name__)
            return
        self.completed.emit(result)


def result_summary(result: CommandResult) -> str:
    """Stable, human-readable one-liner shared with tests."""

    return result.summary()
