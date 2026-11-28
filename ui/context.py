"""Shared services and application state for the desktop interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from repopilot.chat import ChatService
from repopilot.config import CONTEXT_CHARS, DB_PATH
from repopilot.db import Database
from repopilot.mcp.manager import MCPManager
from repopilot.projects.context import ContextEngine
from repopilot.projects.indexer import ProjectIndexer
from repopilot.secrets_store import SecretStore
from repopilot.testing import TestRunner


@dataclass
class AppContext:
    """Everything the pages share. One instance per application window."""

    db: Database
    secrets: SecretStore
    context_engine: ContextEngine
    indexer: ProjectIndexer
    chat: ChatService
    test_runner: TestRunner
    mcp: MCPManager
    models: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    active_project_id: str | None = None

    def setting(self, key: str, default: str = "") -> str:
        return self.db.get_setting(key, default)

    def setting_int(self, key: str, default: int) -> int:
        try:
            return int(self.db.get_setting(key, str(default)) or default)
        except (TypeError, ValueError):
            return default

    def enabled_agents(self) -> list[dict[str, Any]]:
        return self.db.list_agents(enabled_only=True)

    def enabled_providers(self) -> list[dict[str, Any]]:
        return [provider for provider in self.db.list_providers() if provider.get("enabled")]

    def secret_backend(self) -> str:
        return self.secrets.backend_name()


def build_context(db_path=DB_PATH) -> AppContext:
    db = Database(db_path)
    secrets = SecretStore()
    context_engine = ContextEngine(
        int(db.get_setting("context_chars", str(CONTEXT_CHARS)) or CONTEXT_CHARS)
    )
    indexer = ProjectIndexer(db)
    chat = ChatService(db, secrets, context_engine)
    tests = TestRunner(db)
    mcp = MCPManager(db)
    return AppContext(db, secrets, context_engine, indexer, chat, tests, mcp=mcp)
