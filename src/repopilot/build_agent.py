"""Coding-agent channels for the Build orchestration engine.

RepoPilot already owns an MCP connection manager. This module inspects the tools
that a selected connector really exposes, decides which capabilities exist, and
uses whichever of them can carry an execution prompt.

Two honest channels exist:

``mcp``
    The selected connector exposes a prompt/agent tool. RepoPilot sends the phase
    prompt through that tool and parses the structured answer it returns.

``repopilot-workspace``
    The connector has no prompt tool (RepoPilot's own MCP server is read-only).
    RepoPilot's configured planner model produces the structured change set and
    RepoPilot applies it through :mod:`repopilot.workspace`. The executed-by
    label always reports this, so agent work is never misattributed.

Neither channel can silently change files: everything goes through validation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .mcp.connections import ConnectionResult
from .providers.base import ProviderError
from .providers.registry import get_adapter, key_is_optional
from .secrets_store import SecretStoreError

MCP_SOURCE = "mcp"
WORKSPACE_SOURCE = "repopilot-workspace"

_READ_HINTS = (
    "read file",
    "read_file",
    "file read",
    "get file",
    "open file",
    "cat file",
    "view file",
    "read",
)
_SEARCH_HINTS = ("search", "grep", "find", "glob", "list files", "list directory", "ls")
_WRITE_HINTS = (
    "write file",
    "write_file",
    "create file",
    "create_file",
    "edit file",
    "edit_file",
    "apply patch",
    "apply_patch",
    "patch file",
    "str replace",
    "str_replace",
    "replace in file",
    "insert code",
    "file write",
    "mkdir",
    "create directory",
)
_DELETE_HINTS = ("delete file", "delete_file", "remove file", "unlink", "delete")
_EXECUTE_HINTS = ("bash", "shell", "terminal", "exec", "command", "run command", "process")
_TEST_HINTS = ("test", "tests", "testing", "pytest", "jest", "unittest", "spec")
_PROMPT_HINTS = (
    "prompt",
    "run agent",
    "run_agent",
    "agent task",
    "delegate",
    "dispatch",
    "execute task",
    "chat completion",
    "complete prompt",
    "send message",
    "invoke agent",
    "coding agent",
)
_PROMPT_ARGUMENTS = (
    "prompt",
    "task",
    "message",
    "input",
    "instruction",
    "instructions",
    "query",
    "text",
    "request",
    "content",
)


class AgentError(RuntimeError):
    """The coding agent could not be used for this phase."""


class MCPAgentError(AgentError):
    """An MCP prompt invocation failed, with its classified failure reason."""

    def __init__(self, message: str, category: str = "unknown") -> None:
        super().__init__(message)
        self.category = str(category or "unknown").lower()


def _normalized(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()


def _matches(name: str, hints: tuple[str, ...]) -> bool:
    padded = f" {name} "
    for hint in hints:
        token = hint if " " in hint else f" {hint} "
        if token in padded or name.endswith(f" {hint}"):
            return True
    return False


@dataclass
class AgentCapabilities:
    read: bool = False
    search: bool = False
    write: bool = False
    delete: bool = False
    execute: bool = False
    test: bool = False
    prompt: bool = False
    prompt_tools: list[str] = field(default_factory=list)
    write_tools: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "read": self.read,
            "search": self.search,
            "write": self.write,
            "delete": self.delete,
            "execute": self.execute,
            "test": self.test,
            "prompt": self.prompt,
            "prompt_tools": list(self.prompt_tools),
            "write_tools": list(self.write_tools),
            "tools": list(self.tools),
        }

    def summary(self) -> str:
        present = [
            label
            for label, value in (
                ("read", self.read),
                ("search", self.search),
                ("write", self.write),
                ("delete", self.delete),
                ("execute", self.execute),
                ("tests", self.test),
                ("agent prompt", self.prompt),
            )
            if value
        ]
        return ", ".join(present) if present else "no recognised capabilities"


def analyze_tools(tools: list[str], schemas: dict[str, Any] | None = None) -> AgentCapabilities:
    """Classify real tool names; no capability is assumed without a matching tool."""

    capabilities = AgentCapabilities()
    names = [str(name) for name in tools or [] if str(name or "").strip()]
    capabilities.tools = names
    for name in names:
        normalized = _normalized(name)
        if _matches(normalized, _READ_HINTS):
            capabilities.read = True
        if _matches(normalized, _SEARCH_HINTS):
            capabilities.search = True
        if _matches(normalized, _WRITE_HINTS):
            capabilities.write = True
            capabilities.write_tools.append(name)
        if _matches(normalized, _DELETE_HINTS):
            capabilities.delete = True
        if _matches(normalized, _EXECUTE_HINTS):
            capabilities.execute = True
        if _matches(normalized, _TEST_HINTS):
            capabilities.test = True
        if _matches(normalized, _PROMPT_HINTS):
            capabilities.prompt = True
            capabilities.prompt_tools.append(name)
    # A tool that only reads a file must not be mistaken for a writing tool.
    capabilities.write = capabilities.write and bool(capabilities.write_tools)
    return capabilities


def _text_from_result(data: Any) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        for key in ("text", "content", "prompt", "output", "result", "answer", "message"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value
        return json.dumps(data, ensure_ascii=False)
    if data is None:
        return ""
    return str(data)


class MCPAgentChannel:
    """Inspect and use the connector selected as the coding agent."""

    def __init__(self, manager: Any) -> None:
        self.manager = manager

    @property
    def connections(self) -> Any:
        return getattr(self.manager, "connections", None)

    def _config(self, key: str) -> Any:
        connections = self.connections
        if connections is None:
            return None
        try:
            return connections.config(key)
        except Exception:
            return None

    def profile(self, key: str, connect: bool = True) -> dict[str, Any]:
        """Return real capabilities for the selected agent connector."""

        config = self._config(key)
        if config is None:
            return {
                "available": False,
                "key": key,
                "name": key or "No agent",
                "status": "unregistered",
                "message": (
                    "The selected coding agent is not a registered MCP connector any more. "
                    "Choose another agent in the build configuration."
                ),
                "tools": [],
                "capabilities": AgentCapabilities().as_dict(),
                "can_prompt": False,
                "source": MCP_SOURCE,
            }
        if not getattr(config, "enabled", True):
            return {
                "available": False,
                "key": key,
                "name": getattr(config, "name", key),
                "status": "disabled",
                "message": (
                    f"{getattr(config, 'name', key)} is disabled in MCP settings. "
                    "Enable it before running a build."
                ),
                "tools": [],
                "capabilities": AgentCapabilities().as_dict(),
                "can_prompt": False,
                "source": MCP_SOURCE,
            }

        connections = self.connections
        result: ConnectionResult | None = None
        status = "disconnected"
        try:
            state = connections.state(key)
        except KeyError:
            state = None
        if state is not None:
            status = state.status
            if status == "connected" and isinstance(state.result, ConnectionResult):
                result = state.result
        if result is None and connect:
            try:
                result = connections.connect(key)
            except Exception as exc:
                return self._unavailable(config, key, f"Could not connect: {exc}")
            status = "connected" if result.ok else "failed"

        tools = list(getattr(result, "tools", []) or []) if result else []
        schemas = dict(getattr(result, "tool_schemas", {}) or {}) if result else {}
        capabilities = analyze_tools(tools, schemas)
        available = bool(result and result.ok)
        return {
            "available": available,
            "key": key,
            "name": getattr(config, "name", key),
            "status": status,
            "message": (
                str(getattr(result, "message", "") or "")
                if result
                else "The connector has not been connected yet."
            ),
            "tools": tools,
            "tool_schemas": schemas,
            "capabilities": capabilities.as_dict(),
            "can_prompt": bool(available and capabilities.prompt),
            "source": MCP_SOURCE,
            "transport": getattr(config, "transport", ""),
        }

    @staticmethod
    def _unavailable(config: Any, key: str, message: str) -> dict[str, Any]:
        return {
            "available": False,
            "key": key,
            "name": getattr(config, "name", key),
            "status": "failed",
            "message": message,
            "tools": [],
            "capabilities": AgentCapabilities().as_dict(),
            "can_prompt": False,
            "source": MCP_SOURCE,
        }

    @staticmethod
    def _arguments_for(schema: dict[str, Any], prompt: str) -> dict[str, Any]:
        properties = dict((schema or {}).get("properties") or {})
        required = [str(item) for item in (schema or {}).get("required") or []]
        candidates = [
            name for name in _PROMPT_ARGUMENTS if name in properties or name in required
        ]
        if candidates:
            return {candidates[0]: prompt}
        for name in required:
            entry = properties.get(name) or {}
            if str(entry.get("type") or "") == "string":
                return {name: prompt}
        return {"prompt": prompt}

    def send_prompt(self, key: str, prompt: str, profile: dict[str, Any] | None = None) -> str:
        """Send one execution prompt through the agent's own prompt tool."""

        current = profile or self.profile(key)
        tool = (current.get("capabilities") or {}).get("prompt_tools") or []
        if not current.get("available") or not tool:
            raise AgentError(
                current.get("message")
                or "The selected coding agent exposes no tool that accepts a prompt."
            )
        name = str(tool[0])
        schema = dict((current.get("tool_schemas") or {}).get(name) or {})
        arguments = self._arguments_for(schema, prompt)
        connections = self.connections
        if connections is None:
            raise AgentError("The MCP connection manager is unavailable.")
        result = connections.call_tool(key, name, arguments)
        if not result.ok:
            category = getattr(result.category, "value", result.category) or "unknown"
            detail = str(result.message or f"Tool {name} failed.")
            # Tool errors sometimes carry a permission denial in their content
            # rather than the MCP transport category. Preserve that distinction
            # so callers never try to route around an explicit restriction.
            evidence = f"{detail} {result.data or ''}".lower()
            if any(
                word in evidence
                for word in (
                    "permission",
                    "not permitted",
                    "not allowed",
                    "forbidden",
                    "approval required",
                    "requires approval",
                    "blocked",
                    "unauthorized",
                    "access denied",
                )
            ):
                category = "permission"
            raise MCPAgentError(detail, str(category))
        text = _text_from_result(result.data)
        if not text.strip():
            raise MCPAgentError(f"Tool {name} returned no text.", "invalid_response")
        return text


class ModelExecutor:
    """Produce a structured change set with the configured model.

    This is the RepoPilot-managed execution path: a real provider request whose
    answer RepoPilot validates and applies itself. It is never presented as work
    done by the MCP connector.
    """

    def __init__(self, secrets: SecretStore, adapter_factory=get_adapter) -> None:
        self.secrets = secrets
        self.adapter_factory = adapter_factory

    def _api_key(self, provider: dict[str, Any]) -> str | None:
        try:
            key = self.secrets.get_key(str(provider.get("id") or ""))
        except SecretStoreError as exc:
            raise AgentError(str(exc)) from exc
        if not key and not key_is_optional(provider):
            raise AgentError(
                f"No API key is saved for {provider.get('name') or 'the planner provider'}."
            )
        return key

    async def complete(
        self,
        provider: dict[str, Any],
        model: str,
        system: str,
        prompt: str,
        max_tokens: int = 8000,
    ) -> str:
        api_key = self._api_key(provider)
        try:
            adapter = self.adapter_factory(provider, api_key)
        except ProviderError as exc:
            raise AgentError(exc.message) from exc
        parts: list[str] = []
        try:
            async for chunk in adapter.stream_chat(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                system=system,
                temperature=0.1,
                max_tokens=max_tokens,
            ):
                if chunk.type == "delta" and chunk.text:
                    parts.append(chunk.text)
                elif chunk.type == "done":
                    break
        except ProviderError as exc:
            raise AgentError(exc.message) from exc
        except Exception as exc:  # pragma: no cover - defensive
            raise AgentError(f"The model request failed: {exc}") from exc
        text = "".join(parts).strip()
        if not text:
            raise AgentError("The model returned an empty response.")
        return text
