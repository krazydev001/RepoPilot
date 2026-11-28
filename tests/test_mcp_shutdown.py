"""Shutdown lifecycle regression tests.

The desktop app closes the MCP connection manager from the window close handler
and again during context teardown. Scheduling work on an already-stopped loop
used to leave ``_close_all_async`` un-awaited (RuntimeWarning + leaked session).
"""

from __future__ import annotations

import gc
import warnings

import pytest

from repopilot.mcp.connections import ConnectorConfig, MCPConnectionManager


def test_close_is_idempotent_and_awaits_shutdown_coroutine():
    manager = MCPConnectionManager(None)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        manager.close()
        manager.close()
        gc.collect()
    messages = [str(item.message) for item in caught]
    assert not [text for text in messages if "never awaited" in text], messages
    assert not manager._thread.is_alive()


def test_operations_after_close_fail_cleanly():
    manager = MCPConnectionManager(None)
    manager.close()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(RuntimeError, match="closed"):
            manager.connect("claude")
        gc.collect()
    messages = [str(item.message) for item in caught]
    assert not [text for text in messages if "never awaited" in text], messages


def test_close_stops_connected_runtime_sessions():
    """close() must stop runtimes that still hold a live client session."""

    class FakeClient:
        def __init__(self) -> None:
            self.exited = False

        async def __aexit__(self, *args) -> None:
            self.exited = True

    manager = MCPConnectionManager(None)
    client = FakeClient()
    manager.register(
        ConnectorConfig(key="demo", name="Demo", transport="stdio", command="python"),
        persist=False,
    )
    try:
        import asyncio

        async def attach() -> None:
            from repopilot.mcp.connections import _Runtime

            runtime = _Runtime(
                config=manager.config("demo"), client=client  # type: ignore[arg-type]
            )
            manager._runtimes["demo"] = runtime
            runtime.task = asyncio.create_task(manager._watch("demo", runtime))

        manager._call(attach())
        manager.close()
        assert client.exited is True
    finally:
        manager.close()
