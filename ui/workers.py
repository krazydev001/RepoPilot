"""QThread helpers so the interface never blocks on IO or subprocesses."""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Coroutine

from PySide6.QtCore import QThread, Signal


class AsyncTask(QThread):
    """Run one coroutine on a private event loop and report the result."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, factory: Callable[[], Coroutine[Any, Any, Any]], parent=None) -> None:
        super().__init__(parent)
        self._factory = factory

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            result = asyncio.run(self._factory())
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            detail = str(exc) or exc.__class__.__name__
            self.failed.emit(detail)
            return
        self.finished_ok.emit(result)

class FunctionTask(QThread):
    """Run a blocking function (scan, Git, filesystem) off the UI thread."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, function: Callable[..., Any], *args, parent=None, **kwargs) -> None:
        super().__init__(parent)
        self._function = function
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            result = self._function(*self._args, **self._kwargs)
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            detail = str(exc) or exc.__class__.__name__
            self.failed.emit(detail)
            return
        self.finished_ok.emit(result)
