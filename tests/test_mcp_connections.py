from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

import pytest

from repopilot.mcp.connections import (
    ConnectionCategory,
    ConnectorConfig,
    MCPConnectionManager,
)


def make_manager(monkeypatch, fake_client):
    monkeypatch.setattr("repopilot.mcp.connections.Client", fake_client)
    manager = MCPConnectionManager()
    manager.register(
        ConnectorConfig(
            key="good",
            name="Good connector",
            transport="http",
            url="http://127.0.0.1:19999/mcp",
        )
    )
    manager.register(
        ConnectorConfig(
            key="bad",
            name="Bad connector",
            transport="http",
            url="http://127.0.0.1:19998/mcp",
            retries=0,
        )
    )
    return manager


class FakeClient:
    calls: list[str] = []

    def __init__(self, target, **kwargs):
        self.target = target
        self.calls = []

    async def __aenter__(self):
        if "19998" in str(self.target):
            raise ConnectionRefusedError("Connection refused: 127.0.0.1:19998")
        return self

    async def __aexit__(self, *args):
        return None

    async def list_tools(self):
        self.calls.append("list_tools")
        return SimpleNamespace(tools=[SimpleNamespace(name="repopilot_scan_project")])

    async def call_tool(self, name, arguments):
        self.calls.append(f"call_tool:{name}")
        raise RuntimeError("transport closed")

    @property
    def protocol_version(self):
        return "2026-07-28"

    @property
    def server_info(self):
        return SimpleNamespace(name="RepoPilot")

    @property
    def server_capabilities(self):
        return SimpleNamespace(tools=SimpleNamespace())


def test_connector_validation_rejects_incomplete_configs():
    with pytest.raises(ValueError, match="command"):
        ConnectorConfig(key="stdio", name="Stdio", transport="stdio")
    with pytest.raises(ValueError, match="url"):
        ConnectorConfig(key="http", name="HTTP", transport="http")
    with pytest.raises(ValueError, match="transport"):
        ConnectorConfig(key="x", name="X", transport="websocket")


def test_connectors_are_isolated_when_one_fails(monkeypatch):
    manager = make_manager(monkeypatch, FakeClient)
    try:
        good = manager.connect("good")
        bad = manager.connect("bad")

        assert good.ok
        assert good.tools == ["repopilot_scan_project"]
        assert manager.state("good").status == "connected"
        assert not bad.ok
        assert bad.category is ConnectionCategory.SERVER_UNAVAILABLE
        assert manager.state("bad").status == "failed"
        assert manager.state("good").status == "connected"
    finally:
        manager.close()


def test_tool_calls_are_never_automatically_retried(monkeypatch):
    calls: list[str] = []

    class ToolClient(FakeClient):
        async def call_tool(self, name, arguments):
            calls.append(name)
            raise RuntimeError("transport closed")

    manager = MCPConnectionManager()
    monkeypatch.setattr("repopilot.mcp.connections.Client", ToolClient)
    manager.register(
        ConnectorConfig(
            key="tool",
            name="Tool connector",
            transport="http",
            url="http://127.0.0.1:19997/mcp",
            retries=3,
        )
    )
    try:
        assert manager.connect("tool").ok
        result = manager.call_tool("tool", "repopilot_scan_project", {})
        assert not result.ok
        assert calls == ["repopilot_scan_project"]
    finally:
        manager.close()


def test_probe_discovers_tools_without_calling_them(monkeypatch):
    class ProbeClient(FakeClient):
        async def call_tool(self, name, arguments):
            raise AssertionError("probe must not call tools")

    monkeypatch.setattr("repopilot.mcp.connections.Client", ProbeClient)
    result = MCPConnectionManager.probe(
        ConnectorConfig(
            key="probe",
            name="Probe",
            transport="http",
            url="http://127.0.0.1:19996/mcp",
        )
    )
    assert result.ok
    assert result.tools == ["repopilot_scan_project"]


def test_agent_switch_disconnects_previous_before_connecting_next(monkeypatch):
    events: list[str] = []

    class SwitchingClient(FakeClient):
        async def __aenter__(self):
            name = "claude" if "19995" in str(self.target) else "codex"
            events.append(f"connect:{name}")
            return self

        async def __aexit__(self, *args):
            name = "claude" if "19995" in str(self.target) else "codex"
            events.append(f"disconnect:{name}")
            return None

    monkeypatch.setattr("repopilot.mcp.connections.Client", SwitchingClient)
    manager = MCPConnectionManager()
    manager.register(ConnectorConfig("claude", "Claude Code", "http", url="http://127.0.0.1:19995/mcp"))
    manager.register(ConnectorConfig("codex", "Codex", "http", url="http://127.0.0.1:19994/mcp"))
    try:
        assert manager.connect("claude").ok
        assert manager.state("claude").active
        assert manager.connect("codex").ok
        assert events.index("disconnect:claude") < events.index("connect:codex")
        assert manager.state("claude").status == "disconnected"
        assert not manager.state("claude").active
        assert manager.state("codex").status == "connected"
        assert manager.state("codex").active

        assert manager.connect("codex").ok  # repeated selection is idempotent
        assert events.count("connect:codex") == 1
        assert manager.connect("claude").ok
        assert manager.state("claude").active
        assert not manager.state("codex").active
    finally:
        manager.close()


def test_simultaneous_agent_connects_leave_only_one_active(monkeypatch):
    class SwitchingClient(FakeClient):
        async def __aenter__(self):
            await asyncio.sleep(0.03)
            return self

    monkeypatch.setattr("repopilot.mcp.connections.Client", SwitchingClient)
    manager = MCPConnectionManager()
    manager.register(ConnectorConfig("claude", "Claude Code", "http", url="http://127.0.0.1:19995/mcp"))
    manager.register(ConnectorConfig("codex", "Codex", "http", url="http://127.0.0.1:19994/mcp"))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(manager.connect, key) for key in ("claude", "codex")]
            assert all(future.result(timeout=5).ok for future in futures)
        active = [key for key in ("claude", "codex") if manager.state(key).active]
        connected = [key for key in ("claude", "codex") if manager.state(key).status == "connected"]
        assert len(active) == 1
        assert connected == active
    finally:
        manager.close()


def test_failed_cleanup_blocks_switch_to_another_agent(monkeypatch):
    entered: list[str] = []

    class CannotCloseClient(FakeClient):
        async def __aenter__(self):
            entered.append("claude" if "19995" in str(self.target) else "codex")
            return self

        async def __aexit__(self, *args):
            if "19995" in str(self.target):
                raise RuntimeError("session refused to close")
            return None

    monkeypatch.setattr("repopilot.mcp.connections.Client", CannotCloseClient)
    manager = MCPConnectionManager()
    manager.register(ConnectorConfig("claude", "Claude Code", "http", url="http://127.0.0.1:19995/mcp"))
    manager.register(ConnectorConfig("codex", "Codex", "http", url="http://127.0.0.1:19994/mcp"))
    try:
        assert manager.connect("claude").ok
        switched = manager.connect("codex")
        assert not switched.ok
        assert entered == ["claude"]
        assert "claude" in manager._runtimes
        assert manager.state("codex").status == "disconnected"
    finally:
        # The deliberately uncloseable fake is removed for manager shutdown.
        runtime = manager._runtimes.get("claude")
        if runtime:
            runtime.client.__aexit__ = lambda *args: None
        manager.close()


def test_agent_switch_waits_for_inflight_tool_call(monkeypatch):
    call_started = threading.Event()
    allow_call_to_finish = threading.Event()
    events: list[str] = []

    class InFlightClient(FakeClient):
        async def __aenter__(self):
            name = "claude" if "19995" in str(self.target) else "codex"
            events.append(f"connect:{name}")
            return self

        async def __aexit__(self, *args):
            name = "claude" if "19995" in str(self.target) else "codex"
            events.append(f"disconnect:{name}")
            return None

        async def call_tool(self, name, arguments):
            call_started.set()
            await asyncio.to_thread(allow_call_to_finish.wait)
            events.append("tool-complete:claude")
            return SimpleNamespace(
                is_error=False,
                content=[SimpleNamespace(text='{"done": true}')],
            )

    monkeypatch.setattr("repopilot.mcp.connections.Client", InFlightClient)
    manager = MCPConnectionManager()
    manager.register(ConnectorConfig("claude", "Claude Code", "http", url="http://127.0.0.1:19995/mcp"))
    manager.register(ConnectorConfig("codex", "Codex", "http", url="http://127.0.0.1:19994/mcp"))
    try:
        assert manager.connect("claude").ok
        with ThreadPoolExecutor(max_workers=2) as pool:
            tool_future = pool.submit(manager.call_tool, "claude", "agent_prompt", {})
            assert call_started.wait(2)
            switch_future = pool.submit(manager.connect, "codex")
            assert not switch_future.done()
            allow_call_to_finish.set()
            assert tool_future.result(timeout=5).ok
            assert switch_future.result(timeout=5).ok
        assert events.index("tool-complete:claude") < events.index("disconnect:claude")
        assert events.index("disconnect:claude") < events.index("connect:codex")
    finally:
        allow_call_to_finish.set()
        manager.close()
