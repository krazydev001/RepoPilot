from __future__ import annotations

from types import SimpleNamespace

from repopilot.db import Database
from repopilot.mcp.lifecycle import MCPServerLifecycle


class DummyProcess:
    def __init__(self):
        self.pid = 4242
        self.terminated = False
        self.killed = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


def make_lifecycle(tmp_path, monkeypatch):
    db = Database(tmp_path / "data" / "repopilot.db")
    db.set_settings(
        {"mcp_enabled": "1", "mcp_transport": "http", "mcp_http_port": "18765"}
    )
    lifecycle = MCPServerLifecycle(db)
    monkeypatch.setattr("repopilot.mcp.lifecycle.time.sleep", lambda _seconds: None)
    return lifecycle


def test_start_refuses_occupied_port_without_spawning(monkeypatch, tmp_path):
    lifecycle = make_lifecycle(tmp_path, monkeypatch)
    monkeypatch.setattr("repopilot.mcp.lifecycle.port_available", lambda _port: False)
    monkeypatch.setattr(
        "repopilot.mcp.connections.MCPConnectionManager.probe",
        lambda *args, **kwargs: SimpleNamespace(ok=False),
    )

    def unexpected_popen(*args, **kwargs):
        raise AssertionError("must not spawn a duplicate server")

    monkeypatch.setattr("repopilot.mcp.lifecycle.subprocess.Popen", unexpected_popen)

    ok, message = lifecycle.start()

    assert not ok
    assert "port" in message.lower()
    assert lifecycle.status()["running"] is False


def test_start_waits_for_real_mcp_health(monkeypatch, tmp_path):
    lifecycle = make_lifecycle(tmp_path, monkeypatch)
    monkeypatch.setattr("repopilot.mcp.lifecycle.port_available", lambda _port: True)
    monkeypatch.setattr(
        "repopilot.mcp.lifecycle.subprocess.Popen", lambda *args, **kwargs: DummyProcess()
    )
    probes = []

    def fake_probe(*args, **kwargs):
        probes.append(1)
        return SimpleNamespace(ok=len(probes) >= 2, message="healthy")

    monkeypatch.setattr(
        "repopilot.mcp.connections.MCPConnectionManager.probe", fake_probe
    )

    ok, message = lifecycle.start()

    assert ok
    assert len(probes) >= 2
    assert lifecycle.status()["running"] is True
    lifecycle.stop()


def test_stale_pid_file_does_not_block_startup(monkeypatch, tmp_path):
    lifecycle = make_lifecycle(tmp_path, monkeypatch)
    lifecycle.pid_path.write_text("999999", encoding="ascii")
    monkeypatch.setattr("repopilot.mcp.lifecycle.pid_alive", lambda _pid: False)
    monkeypatch.setattr("repopilot.mcp.lifecycle.port_available", lambda _port: True)
    monkeypatch.setattr(
        "repopilot.mcp.lifecycle.subprocess.Popen", lambda *args, **kwargs: DummyProcess()
    )
    monkeypatch.setattr(
        "repopilot.mcp.connections.MCPConnectionManager.probe",
        lambda *args, **kwargs: SimpleNamespace(ok=True, message="healthy"),
    )

    ok, _message = lifecycle.start()

    assert ok
    lifecycle.stop()


def test_healthy_existing_server_is_adopted_without_spawn(monkeypatch, tmp_path):
    lifecycle = make_lifecycle(tmp_path, monkeypatch)
    monkeypatch.setattr("repopilot.mcp.lifecycle.port_available", lambda _port: False)
    monkeypatch.setattr(
        "repopilot.mcp.connections.MCPConnectionManager.probe",
        lambda *args, **kwargs: SimpleNamespace(ok=True, message="healthy"),
    )

    def unexpected_popen(*args, **kwargs):
        raise AssertionError("a healthy existing server must be adopted")

    monkeypatch.setattr("repopilot.mcp.lifecycle.subprocess.Popen", unexpected_popen)

    ok, message = lifecycle.start()

    assert ok
    assert "Adopted" in message
    assert lifecycle.status()["adopted"] is True
    lifecycle.stop()


def test_ensure_running_restarts_unhealthy_server(monkeypatch, tmp_path):
    lifecycle = make_lifecycle(tmp_path, monkeypatch)
    monkeypatch.setattr("repopilot.mcp.lifecycle.port_available", lambda _port: True)
    spawned = []

    def popen(*args, **kwargs):
        process = DummyProcess()
        spawned.append(process)
        return process

    monkeypatch.setattr("repopilot.mcp.lifecycle.subprocess.Popen", popen)
    results = iter(
        [
            SimpleNamespace(ok=True, message="healthy"),
            SimpleNamespace(ok=False, message="unhealthy"),
            SimpleNamespace(ok=True, message="healthy"),
        ]
    )
    monkeypatch.setattr(
        "repopilot.mcp.connections.MCPConnectionManager.probe",
        lambda *args, **kwargs: next(results),
    )

    assert lifecycle.start()[0]
    ok, _message = lifecycle.ensure_running(reason="watchdog restart")

    assert ok
    assert len(spawned) == 2
    assert spawned[0].terminated is True
    assert lifecycle.status()["running"] is True
    lifecycle.stop()
