"""Background test execution using the existing permission-gated TestRunner."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from PySide6.QtCore import QThread, Signal

from repopilot.testing import TestRunner


class TestRunWorker(QThread):
    """Owns an event loop for one test run and streams captured output."""

    output = Signal(str)
    reported = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        runner: TestRunner,
        project: dict[str, Any],
        plan: dict[str, Any],
        isolated: bool,
        timeout: int,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.runner = runner
        self.project = project
        self.plan = plan
        self.isolated = isolated
        self.timeout = timeout
        self.run_id = ""
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_ready = threading.Event()
        self._stop_requested = threading.Event()

    def request_stop(self) -> None:
        self._stop_requested.set()
        loop = self._loop
        if loop is not None and self.run_id:
            loop.call_soon_threadsafe(
                lambda: asyncio.ensure_future(self.runner.stop(self.run_id))
            )

    def run(self) -> None:  # noqa: D401 - QThread entry point
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        self._loop_ready.set()
        try:
            loop.run_until_complete(self._main())
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            self.failed.emit(str(exc) or exc.__class__.__name__)
        finally:
            try:
                loop.close()
            finally:
                self._loop = None

    async def _main(self) -> None:
        run = await self.runner.start(
            self.project,
            self.plan,
            approved=True,
            isolated=self.isolated,
            timeout=self.timeout,
        )
        self.run_id = str(run["id"])
        emitted = 0
        while True:
            row = self.runner.db.get_test_run(self.run_id)
            if row is None:
                self.failed.emit("The test run record disappeared.")
                return
            output = str(row.get("output") or "")
            if len(output) > emitted:
                self.output.emit(output[emitted:])
                emitted = len(output)
            if row.get("status") != "running":
                self.reported.emit(dict(row.get("report") or {}))
                return
            await asyncio.sleep(0.2)
