"""Background worker that runs the Build orchestration engine."""

from __future__ import annotations

import asyncio
import threading

from PySide6.QtCore import QThread, Signal

from repopilot.build_engine import BuildControls, BuildEngine


class BuildWorker(QThread):
    """Run one build session on its own event loop, emitting real events."""

    event = Signal(str, dict)
    failed = Signal(str)
    completed = Signal(str)

    def __init__(
        self, engine: BuildEngine, conversation_id: str, parent=None
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._conversation_id = conversation_id
        self._pause = threading.Event()
        self._stop = threading.Event()

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    def stop(self) -> None:
        self._stop.set()

    def stopped(self) -> bool:
        return self._stop.is_set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        async def consume() -> str:
            status = ""
            controls = BuildControls(pause=self._pause.is_set, stop=self._stop.is_set)
            async for item in self._engine.run(self._conversation_id, controls):
                self.event.emit(item.type, item.data)
                if item.type == "done":
                    status = str(item.data.get("status") or "")
            return status

        try:
            status = asyncio.run(consume())
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            self.failed.emit(str(exc) or exc.__class__.__name__)
            return
        self.completed.emit(status)
