from __future__ import annotations

from types import SimpleNamespace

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
