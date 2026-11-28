"""Background worker that streams one chat response into the interface."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from PySide6.QtCore import QThread, Signal

from repopilot.chat import ChatService


class ChatWorker(QThread):
    """Runs ChatService on its own event loop, emitting each event."""

    event = Signal(str, dict)
    failed = Signal(str)

    def __init__(
        self,
        service: ChatService,
        conversation_id: str,
        payload: dict[str, Any],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._conversation_id = conversation_id
        self._payload = payload
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def stopped(self) -> bool:
        return self._stop.is_set()

    def run(self) -> None:  # noqa: D401 - QThread entry point
        async def consume() -> None:
            try:
                async for item in self._service.stream(
                    self._conversation_id,
                    should_stop=self._stop.is_set,
                    **self._payload,
                ):
                    self.event.emit(item.type, item.data)
            except asyncio.CancelledError:  # pragma: no cover - cleanup path
                raise

        try:
            asyncio.run(consume())
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            self.failed.emit(str(exc) or exc.__class__.__name__)
