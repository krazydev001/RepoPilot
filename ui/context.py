"""Shared services and application state for the desktop interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from repopilot.build import BuildService
from repopilot.chat import ChatService
from repopilot.config import CONTEXT_CHARS, DB_PATH
from repopilot.db import Database
from repopilot.defaults import DEFAULT_MODE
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
    build: BuildService
    models: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    active_project_id: str | None = None

    def setting(self, key: str, default: str = "") -> str:
        return self.db.get_setting(key, default)

    def setting_int(self, key: str, default: int) -> int:
        try:
            return int(self.db.get_setting(key, str(default)) or default)
        except (TypeError, ValueError):
            return default

    def enabled_providers(self) -> list[dict[str, Any]]:
        return [provider for provider in self.db.list_providers() if provider.get("enabled")]

    def active_model(self) -> tuple[dict[str, Any] | None, str]:
        """Return the single selected provider and model for this session."""

        provider_id, model = self.db.selected_model()
        if not provider_id:
            connected = self.enabled_providers()
            if connected:
                provider = connected[0]
                provider_id = str(provider["id"])
                model = str((provider.get("config") or {}).get("default_model") or "")
                # Auto-choose: if no default, try first cached model
                if not model:
                    try:
                        import json
                        raw = self.db.get_setting(f"models_{provider_id}", "")
                        if raw:
                            arr = json.loads(raw)
                            if isinstance(arr, list) and arr:
                                model = str(arr[0].get("id") or "")
                    except Exception:
                        pass
            else:
                return None, ""
        provider = self.db.get_provider(provider_id)
        if not provider or not provider.get("enabled"):
            return None, ""
        if not model:
            model = str((provider.get("config") or {}).get("default_model") or "")
            if not model:
                try:
                    import json
                    raw = self.db.get_setting(f"models_{provider_id}", "")
                    if raw:
                        arr = json.loads(raw)
                        if isinstance(arr, list) and arr:
                            model = str(arr[0].get("id") or "")
                except Exception:
                    pass
        return provider, model

    def set_active_model(self, provider_id: str, model: str) -> None:
        self.db.set_selected_model(provider_id, model)

    def task_mode(self) -> str:
        mode = str(self.setting("task_mode", DEFAULT_MODE) or DEFAULT_MODE)
        return mode if mode in {"research", "manual", "autonomous"} else DEFAULT_MODE

    def set_task_mode(self, mode: str) -> None:
        self.db.set_settings({"task_mode": mode})

    def secret_backend(self) -> str:
        return self.secrets.backend_name()

    def build_engine(self):
        """One build engine wired with the shared services.

        The Build workspace and a build started from chat must use the same
        engine configuration, so it is constructed here instead of per page.
        """

        from repopilot.build_engine import BuildEngine

        return BuildEngine(
            self.db,
            self.secrets,
            self.mcp,
            self.indexer,
            self.test_runner,
            context_engine=self.context_engine,
        )


def build_context(db_path=DB_PATH) -> AppContext:
    db = Database(db_path)
    secrets = SecretStore()
    context_engine = ContextEngine(CONTEXT_CHARS)
    indexer = ProjectIndexer(db)
    chat = ChatService(db, secrets, context_engine)
    tests = TestRunner(db)
    mcp = MCPManager(db)
    return AppContext(db, secrets, context_engine, indexer, chat, tests, mcp, BuildService(db))
