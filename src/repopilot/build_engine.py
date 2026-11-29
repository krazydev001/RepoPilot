"""Autonomous Build orchestration for RepoPilot.

The engine owns the whole loop: it plans with the selected planner API, generates
one execution prompt per phase, sends it to the selected coding agent (or the
RepoPilot-managed workspace executor when the agent has no prompt tool), applies
the returned changes through :mod:`repopilot.workspace`, verifies the real
filesystem and test results, asks the planner to judge the phase, retries when it
is safe to retry, and records every step in the build session.

Nothing here reports success before it has been observed on disk or in a test
run, and every step is checkpointed so a paused, crashed or closed session can be
resumed from the last valid phase.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from .build import BuildService
from .build_agent import (
    WORKSPACE_SOURCE,
    AgentError,
    MCPAgentChannel,
    ModelExecutor,
)
from .build_plan import (
    BLOCKED,
    COMPLETED,
    FAILED,
    PENDING,
    RUNNING,
    STATUS_LABELS,
    PlanError,
    extract_json,
    final_report_markdown,
    next_action,
    parse_plan,
    phase_by_id,
    phase_report_markdown,
    progress,
)
from .build_prompts import (
    EXECUTOR_RULES,
    PLANNER_RULES,
    VERIFIER_RULES,
    execution_request,
    final_report_request,
    final_verification_request,
    phase_prompt_request,
    phase_report_request,
    plan_request,
    verification_request,
)
from .db import Database, new_id, now_iso
from .projects.context import ContextEngine
from .providers.base import ProviderError
from .providers.registry import get_adapter
from .testing import TestRunner, detect_test_plans
from .workspace import WorkspaceError, WorkspaceFileAdapter

MAX_PHASE_ATTEMPTS = 3
LOG_LIMIT = 400
PROJECT_CONTEXT_BUDGET = 45_000
FILE_CONTEXT_BUDGET = 60_000
MAX_RESULT_RECORDS = 60

# A single model request may not hang the loop forever. Provider hiccups are
# retried with backoff and are always logged, never swallowed silently.
MODEL_TIMEOUT_SECONDS = 240.0
RETRY_ATTEMPTS = 3
RETRY_BASE_DELAY = 1.0

_TRANSIENT_MARKERS = (
    "timeout",
    "timed out",
    "connection",
    "network",
    "temporarily",
    "overloaded",
    "rate limit",
    "too many requests",
    "429",
    "500",
    "502",
    "503",
    "504",
)

_FILE_TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./\\-]*\.[A-Za-z0-9]{1,10}")
_FINAL_STATUSES = {"completed", "completed_with_issues", "partially_completed", "failed"}


@dataclass
class BuildControls:
    """Cooperative pause/stop flags checked between every engine step."""

    pause: Callable[[], bool] = lambda: False
    stop: Callable[[], bool] = lambda: False


@dataclass
class BuildEvent:
    """One real orchestration event for the interface."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)


class BuildEngineError(RuntimeError):
    """The session cannot run with its current configuration."""


def _event(event_type: str, **data: Any) -> BuildEvent:
    return BuildEvent(event_type, data)


def _clean(value: Any, limit: int = 4000) -> str:
    return " ".join(str(value or "").split())[:limit]


def _items(value: Any, limit: int = 40) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        return [text[:500]] if text else []
    if isinstance(value, (list, tuple)):
        result: list[str] = []
        for item in value:
            text = _clean(item, 500)
            if text and text not in result:
                result.append(text)
        return result[:limit]
    return []


def _parse_execution(text: str) -> dict[str, Any]:
    """Validate an agent's structured execution result."""

    payload = extract_json(text)
    if isinstance(payload, list):
        payload = {"changes": payload}
    if not isinstance(payload, dict):
        raise PlanError("The execution result is not a JSON object.")
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"completed", "failed", "partial"}:
        status = "completed" if (payload.get("changes") and not payload.get("errors")) else status
    if status not in {"completed", "failed", "partial"}:
        status = "partial" if payload.get("changes") else "failed"
    changes: list[dict[str, Any]] = []
    for item in payload.get("changes") or payload.get("files") or []:
        if not isinstance(item, dict):
            raise PlanError("Every change must be a JSON object.")
        operation = str(item.get("op") or item.get("operation") or "").strip().lower()
        if operation not in {"create", "update", "delete", "patch"}:
            raise PlanError(f"Unsupported change operation: {operation or '(missing)'}.")
        changes.append(item)
    tests = [
        item if isinstance(item, dict) else {"name": _clean(item, 200), "result": ""}
        for item in payload.get("tests") or []
        if isinstance(item, (dict, str))
    ]
    return {
        "status": status,
        "summary": _clean(payload.get("summary"), 6000),
        "changes": changes,
        "commands": _items(payload.get("commands")),
        "tests": tests,
        "errors": _items(payload.get("errors")),
        "unresolved": _items(payload.get("unresolved")),
        "remaining": _items(payload.get("remaining")),
        "decisions": _items(payload.get("decisions")),
        "claimed_files": [str(item.get("path") or item.get("file") or "") for item in changes],
    }


class BuildEngine:
    """Run one Build session to a verified conclusion."""

    def __init__(
        self,
        db: Database,
        secrets: Any,
        mcp: Any,
        indexer: Any,
        test_runner: TestRunner | None = None,
        *,
        context_engine: ContextEngine | None = None,
        adapter_factory=get_adapter,
        max_attempts: int = MAX_PHASE_ATTEMPTS,
        auto_run_tests: bool = True,
        model_timeout: float = MODEL_TIMEOUT_SECONDS,
        retry_attempts: int = RETRY_ATTEMPTS,
        retry_base_delay: float = RETRY_BASE_DELAY,
    ) -> None:
        self.db = db
        self.secrets = secrets
        self.mcp = mcp
        self.indexer = indexer
        self.test_runner = test_runner or TestRunner(db)
        self.context = context_engine or ContextEngine(PROJECT_CONTEXT_BUDGET)
        self.max_attempts = max(1, int(max_attempts))
        self.auto_run_tests = bool(auto_run_tests)
        self.agent = MCPAgentChannel(mcp)
        self.model_executor = ModelExecutor(secrets, adapter_factory)
        self._build = BuildService(db)
        self.model_timeout = max(5.0, float(model_timeout))
        self.retry_attempts = max(1, int(retry_attempts))
        self.retry_base_delay = max(0.0, float(retry_base_delay))
        self._pending_events: list[BuildEvent] = []

    # -- session state -----------------------------------------------------

    def session(self, conversation_id: str) -> dict[str, Any] | None:
        row = self.db.get_build_session(conversation_id)
        return row["state"] if row else None

    def create_session(self, conversation_id: str) -> dict[str, Any]:
        """Load the conversation's saved settings into a fresh build session."""

        conversation = self.db.get_conversation(conversation_id)
        if not conversation:
            raise BuildEngineError("That build conversation no longer exists.")
        config = self.db.get_build_config(conversation_id)
        if not config:
            raise BuildEngineError(
                "This build has no saved configuration. Choose a planner, agent and project first."
            )
        task = self._build.task(conversation_id)
        if not task.strip():
            raise BuildEngineError("This build has no original task yet.")
        project = self.db.get_project(str(config.get("project_id") or ""))
        if not project:
            raise BuildEngineError("The project selected for this build is no longer attached.")
        state: dict[str, Any] = {
            "session_id": new_id("build-"),
            "conversation_id": conversation_id,
            "task": task,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "config": {
                "planner_provider_id": str(config.get("planner_provider_id") or ""),
                "planner_model": str(config.get("planner_model") or ""),
                "coding_agent": str(config.get("coding_agent") or ""),
                "project_id": str(config.get("project_id") or ""),
                "generate_reports": bool(config.get("generate_reports")),
                "report_frequency": str(config.get("report_frequency") or ""),
                "customize_phases": bool(config.get("customize_phases")),
                "phase_count": int(config.get("phase_count") or 0),
            },
            "project": {
                "id": project.get("id"),
                "name": project.get("name"),
                "root_path": project.get("root_path"),
            },
            "agent": {},
            "plan": None,
            "current_phase": "",
            "current_prompt": "",
            "status": "idle",
            "history": [],
            "files": {"created": [], "modified": [], "deleted": []},
            "decisions": [],
            "known_errors": [],
            "reports": [],
            "final_report": "",
            "retry_counts": {},
            "checkpoint": {},
            "log": [],
            "error": "",
            "verification": {},
        }
        self._save(state)
        return state

    def reset_phase(self, conversation_id: str, phase_id: str = "") -> dict[str, Any]:
        """Mark a failed or blocked phase runnable again, keeping its history."""

        state = self.session(conversation_id)
        if state is None:
            raise BuildEngineError("This build has no session to retry.")
        phases = list((state.get("plan") or {}).get("phases") or [])
        target = phase_by_id(phases, phase_id) if phase_id else None
        if target is None:
            target = next(
                (phase for phase in phases if phase.get("status") in {FAILED, BLOCKED}),
                None,
            )
        if target is None:
            raise BuildEngineError("There is no failed or blocked phase to retry.")
        target["status"] = PENDING
        target["last_error"] = ""
        target["attempts"] = 0
        state["retry_counts"][str(target["id"])] = 0
        state["current_phase"] = str(target["id"])
        state["status"] = "paused"
        state["error"] = ""
        self._save(state)
        return state

    def _refresh_config(self, state: dict[str, Any]) -> None:
        """Re-read the conversation's saved settings without losing progress."""

        conversation_id = str(state.get("conversation_id") or "")
        config = self.db.get_build_config(conversation_id)
        if not config:
            raise BuildEngineError(
                "This build has no saved configuration. Choose a planner, agent and project first."
            )
        project = self.db.get_project(str(config.get("project_id") or ""))
        if not project:
            raise BuildEngineError("The project selected for this build is no longer attached.")
        state["config"] = {
            "planner_provider_id": str(config.get("planner_provider_id") or ""),
            "planner_model": str(config.get("planner_model") or ""),
            "coding_agent": str(config.get("coding_agent") or ""),
            "project_id": str(config.get("project_id") or ""),
            "generate_reports": bool(config.get("generate_reports")),
            "report_frequency": str(config.get("report_frequency") or ""),
            "customize_phases": bool(config.get("customize_phases")),
            "phase_count": int(config.get("phase_count") or 0),
        }
        state["task"] = self._build.task(conversation_id) or str(state.get("task") or "")
        state["project"] = {
            "id": project.get("id"),
            "name": project.get("name"),
            "root_path": project.get("root_path"),
        }
        # Older or partially written sessions must never break the loop.
        for key, default in (
            ("history", []),
            ("files", {"created": [], "modified": [], "deleted": []}),
            ("decisions", []),
            ("known_errors", []),
            ("reports", []),
            ("retry_counts", {}),
            ("log", []),
        ):
            state.setdefault(key, default)

    def _save(self, state: dict[str, Any]) -> None:
        state["updated_at"] = now_iso()
        self.db.save_build_session(str(state["conversation_id"]), state)

    def _log(self, state: dict[str, Any], level: str, message: str) -> BuildEvent:
        entry = {"at": now_iso(), "level": level, "message": str(message)[:2000]}
        log = list(state.get("log") or [])
        log.append(entry)
        state["log"] = log[-LOG_LIMIT:]
        return _event("log", **entry)

    def _status(self, state: dict[str, Any], status: str, detail: str = "") -> BuildEvent:
        state["status"] = status
        self._save(state)
        return _event(
            "status", status=status, label=STATUS_LABELS.get(status, status), detail=detail
        )

    def _progress(self, state: dict[str, Any]) -> BuildEvent:
        phases = (state.get("plan") or {}).get("phases") or []
        return _event("progress", **progress(phases))

    # -- model calls: timeout, retry and visible retry status ---------------

    async def _complete(
        self,
        state: dict[str, Any] | None,
        provider: dict[str, Any],
        model: str,
        system: str,
        prompt: str,
        max_tokens: int,
        *,
        attempts: int | None = None,
    ) -> str:
        """Call the planner model with a timeout and bounded retry/backoff.

        Transient failures (timeouts, network and provider 5xx/429 answers) are
        retried; each retry is recorded as a log event so the interface shows
        that the build is waiting rather than stuck.
        """

        total = max(1, int(attempts if attempts is not None else self.retry_attempts))
        last: Exception | None = None
        for attempt in range(1, total + 1):
            try:
                return await asyncio.wait_for(
                    self.model_executor.complete(
                        provider, model, system, prompt, max_tokens
                    ),
                    timeout=self.model_timeout,
                )
            except asyncio.TimeoutError:
                last = AgentError(
                    f"The model request timed out after {self.model_timeout:.0f}s."
                )
            except (AgentError, ProviderError) as exc:
                last = exc
                if not self._is_transient(exc):
                    raise
            if attempt >= total:
                break
            delay = min(8.0, self.retry_base_delay * (2 ** (attempt - 1)))
            if state is not None:
                self._pending_events.append(
                    self._log(
                        state,
                        "warn",
                        f"Model request failed ({last}); retrying {attempt + 1}/{total} "
                        f"in {delay:.1f}s.",
                    )
                )
            if delay:
                await asyncio.sleep(delay)
        raise last or AgentError("The model request failed.")

    @staticmethod
    def _is_transient(error: Exception) -> bool:
        message = str(error or "").strip().lower()
        return any(marker in message for marker in _TRANSIENT_MARKERS)

    def _take_retry_events(self) -> list[BuildEvent]:
        events, self._pending_events = self._pending_events, []
        return events

    # -- recovery ----------------------------------------------------------

    def fail_session(
        self,
        conversation_id: str,
        message: str,
        phase_id: str = "",
    ) -> dict[str, Any] | None:
        """Persist a clean, final failure so the UI can never stay "running"."""

        state = self.session(conversation_id)
        if state is None:
            return None
        detail = str(message or "The build failed.").strip()[:2000]
        log = list(state.get("log") or [])
        log.append({"at": now_iso(), "level": "error", "message": detail})
        state["log"] = log[-LOG_LIMIT:]
        state["error"] = detail
        state["status"] = "failed"
        state["current_phase"] = ""
        phases = list((state.get("plan") or {}).get("phases") or [])
        target = phase_by_id(phases, phase_id) if phase_id else None
        if target is None:
            target = next(
                (phase for phase in phases if phase.get("status") == RUNNING), None
            )
        if target is not None:
            target["status"] = BLOCKED if target.get("attempts") else FAILED
            target["last_error"] = detail[:1200]
        state["checkpoint"] = {
            "phase_id": str((target or {}).get("id") or ""),
            "attempt": int((target or {}).get("attempts") or 0),
            "at": now_iso(),
            "status": "failed",
        }
        self._save(state)
        return state

    # -- public loop -------------------------------------------------------

    async def run(
        self, conversation_id: str, controls: BuildControls | None = None
    ) -> AsyncIterator[BuildEvent]:
        """Yield orchestration events until the build stops, pauses or finishes.

        This wrapper guarantees that an unexpected engine error still produces a
        final ``done`` event and a persisted terminal status, so a worker crash
        can never leave the interface showing an endless running build.
        """

        controls = controls or BuildControls()
        try:
            async for event in self._run_session(conversation_id, controls):
                yield event
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive recovery path
            detail = f"The build stopped unexpectedly: {str(exc) or exc.__class__.__name__}"
            state = self.session(conversation_id)
            if state is None:
                yield _event("error", message=detail)
                yield _event("done", status="failed", summary=detail)
                return
            self.fail_session(conversation_id, detail)
            yield _event("error", message=detail)
            yield self._progress(state)
            yield _event("done", status="failed", summary=detail)

    async def _run_session(
        self, conversation_id: str, controls: BuildControls
    ) -> AsyncIterator[BuildEvent]:
        """The real orchestration loop used by :meth:`run`."""
        try:
            state = self.session(conversation_id) or self.create_session(conversation_id)
            self._refresh_config(state)
        except BuildEngineError as exc:
            yield _event("error", message=str(exc))
            yield _event("done", status="failed", summary=str(exc))
            return

        state["error"] = ""
        config = state.get("config") or {}
        provider = self.db.get_provider(str(config.get("planner_provider_id") or ""))
        if not provider or not provider.get("enabled"):
            message = (
                "The planner provider saved for this build is missing or disabled. "
                "Reconnect it in Settings → AI Providers and configure the build again."
            )
            self.fail_session(conversation_id, message)
            yield self._status(state, "failed")
            yield _event("error", message=message)
            yield _event("done", status="failed", summary=message)
            return
        model = str(config.get("planner_model") or "").strip()
        if not model:
            message = "This build has no planner model saved."
            self.fail_session(conversation_id, message)
            yield self._status(state, "failed")
            yield _event("error", message=message)
            yield _event("done", status="failed", summary=message)
            return
        project = self.db.get_project(str(config.get("project_id") or ""))
        if not project:
            message = "The project for this build is no longer attached."
            self.fail_session(conversation_id, message)
            yield self._status(state, "failed")
            yield _event("error", message=message)
            yield _event("done", status="failed", summary=message)
            return
        try:
            WorkspaceFileAdapter(project["root_path"])
        except WorkspaceError as exc:
            self.fail_session(conversation_id, str(exc))
            yield self._status(state, "failed")
            yield _event("error", message=str(exc))
            yield _event("done", status="failed", summary=str(exc))
            return

        yield self._status(state, "planning" if not state.get("plan") else "running")
        yield self._log(
            state,
            "planner",
            f"Session {state['session_id']} · planner {provider['name']} · {model} · agent {config.get('coding_agent')}",
        )

        if not state.get("plan"):
            try:
                plan = await self._build_plan(state, provider, model, project)
            except (AgentError, PlanError, ProviderError) as exc:
                for event in self._take_retry_events():
                    yield event
                message = f"Planning failed: {exc}"
                self.fail_session(conversation_id, message)
                state["error"] = str(exc)
                yield self._status(state, "failed")
                yield _event("error", message=message)
                yield _event("done", status="failed", summary=message)
                return
            for event in self._take_retry_events():
                yield event
            state["plan"] = plan
            state["status"] = "running"
            self._save(state)
            yield _event(
                "plan",
                phases=plan["phases"],
                summary=plan.get("summary"),
                warnings=plan.get("warnings") or [],
                phase_count=plan.get("phase_count"),
            )
            yield self._log(
                state, "planner", f"Plan ready with {plan['phase_count']} phase(s)."
            )
        else:
            plan = state["plan"]
            yield _event(
                "plan",
                phases=plan.get("phases") or [],
                summary=plan.get("summary"),
                warnings=plan.get("warnings") or [],
                phase_count=plan.get("phase_count"),
            )
            yield self._progress(state)
            yield self._log(
                state,
                "planner",
                f"Resuming at checkpoint {state.get('checkpoint', {}).get('phase_id') or 'start'}.",
            )

        while True:
            if controls.stop():
                state["current_phase"] = ""
                yield self._status(state, "stopped", "Build stopped by the user.")
                yield _event("done", status="stopped", summary="Build stopped.")
                return
            if controls.pause():
                yield self._status(state, "paused", "Build paused after the last safe step.")
                yield _event("done", status="paused", summary="Build paused.")
                return

            action = next_action(list(plan.get("phases") or []))
            if action["phase"] is None:
                if action["reason"] == "blocked":
                    state["status"] = "blocked"
                    self._save(state)
                    yield self._log(
                        state,
                        "error",
                        "Dependent phases are waiting on a blocked phase; stopping the loop.",
                    )
                break

            phase = action["phase"]
            state["current_phase"] = str(phase["id"])
            yield _event(
                "phase",
                phase_id=phase["id"],
                name=phase["name"],
                objective=phase["objective"],
                index=phase.get("index"),
                total=len(plan.get("phases") or []),
                status=phase.get("status"),
            )
            async for event in self._run_phase(state, phase, provider, model, project, controls):
                yield event
            if controls.stop() or controls.pause():
                continue
            yield self._progress(state)

        async for event in self._final_verification(state, provider, model, project):
            yield event
        yield _event(
            "done",
            status=state.get("status"),
            summary=(state.get("verification") or {}).get("summary")
            or STATUS_LABELS.get(str(state.get("status")), ""),
        )

    # -- planning ----------------------------------------------------------

    async def _build_plan(
        self,
        state: dict[str, Any],
        provider: dict[str, Any],
        model: str,
        project: dict[str, Any],
    ) -> dict[str, Any]:
        config = state.get("config") or {}
        requested = int(config.get("phase_count") or 0) if config.get("customize_phases") else 0
        context = self.context.select(project, str(state.get("task") or ""))
        prompt = plan_request(
            str(state.get("task") or ""),
            context["text"],
            requested_phase_count=requested,
            project_name=str(project.get("name") or ""),
        )
        text = await self._complete(state, provider, model, PLANNER_RULES, prompt, 8000)
        plan = parse_plan(text, requested)
        if requested and plan["phase_count"] != requested:
            correction = (
                f"Your previous answer had {plan['phase_count']} phases but exactly "
                f"{requested} are required. Return the complete plan again with exactly "
                f"{requested} phases and the same JSON schema."
            )
            try:
                retried = await self._complete(
                    state,
                    provider,
                    model,
                    PLANNER_RULES,
                    plan_request(
                        str(state.get("task") or ""),
                        context["text"],
                        requested_phase_count=requested,
                        project_name=str(project.get("name") or ""),
                        correction=correction,
                    ),
                    8000,
                )
                alternative = parse_plan(retried, requested)
                if abs(alternative["phase_count"] - requested) < abs(
                    plan["phase_count"] - requested
                ):
                    plan = alternative
            except (AgentError, PlanError):
                pass
            if plan["phase_count"] != requested:
                plan["warnings"].append(
                    f"The planner returned {plan['phase_count']} phases instead of the "
                    f"requested {requested}; the returned plan was kept because it is valid."
                )
        plan["project_analysis"] = {
            "technologies": plan.get("technologies") or [],
            "dependencies": plan.get("dependencies") or [],
            "risks": plan.get("risks") or [],
            "blockers": plan.get("blockers") or [],
            "context_files": [item.get("path") for item in context.get("files") or []],
        }
        return plan

    # -- one phase (with bounded retries) ---------------------------------

    async def _run_phase(
        self,
        state: dict[str, Any],
        phase: dict[str, Any],
        provider: dict[str, Any],
        model: str,
        project: dict[str, Any],
        controls: BuildControls,
    ) -> AsyncIterator[BuildEvent]:
        config = state.get("config") or {}
        try:
            workspace = WorkspaceFileAdapter(project["root_path"])
        except WorkspaceError as exc:
            phase["status"] = BLOCKED
            phase["last_error"] = str(exc)
            self._save(state)
            yield _event("error", message=str(exc))
            return

        profile = await asyncio.to_thread(
            self.agent.profile, str(config.get("coding_agent") or "")
        )
        state["agent"] = {
            "id": config.get("coding_agent"),
            "name": profile.get("name"),
            "status": profile.get("status"),
            "capabilities": profile.get("capabilities"),
            "message": profile.get("message"),
            "source": profile.get("source"),
        }
        self._save(state)
        capabilities = profile.get("capabilities") or {}
        yield _event(
            "agent",
            name=profile.get("name"),
            status=profile.get("status"),
            available=profile.get("available"),
            can_prompt=profile.get("can_prompt"),
            capabilities=capabilities,
            tools=profile.get("tools") or [],
            message=profile.get("message") or "",
        )
        channel_note = (
            f"Agent {profile.get('name')}: {self._capability_summary(capabilities)}."
            if profile.get("available")
            else f"Agent {profile.get('name')} is not available: {profile.get('message')}"
        )
        yield self._log(state, "agent", channel_note)

        failure_context = ""
        phase_prompt = ""
        attempt = 0
        while True:
            if controls.stop():
                phase["status"] = PENDING
                state["current_phase"] = ""
                yield self._status(state, "stopped", "Stopped before the next attempt.")
                return
            if controls.pause():
                phase["status"] = PENDING
                self._save(state)
                yield self._status(state, "paused", "Paused before the next attempt.")
                return
            attempt += 1
            phase["attempts"] = attempt
            phase["status"] = RUNNING
            retries = state.setdefault("retry_counts", {})
            retries[str(phase["id"])] = attempt - 1
            self._save(state)
            yield _event(
                "phase",
                phase_id=phase["id"],
                name=phase["name"],
                objective=phase["objective"],
                index=phase.get("index"),
                total=len((state.get("plan") or {}).get("phases") or []),
                status=RUNNING,
                attempt=attempt,
            )
            yield self._log(
                state,
                "planner",
                f"Phase {phase['id']} attempt {attempt}/{self.max_attempts}: generating the execution prompt.",
            )

            result: dict[str, Any] = {}
            applied: dict[str, Any] = {}
            evidence: dict[str, Any] = {}
            verification: dict[str, Any] = {}
            source = WORKSPACE_SOURCE
            last_error = ""
            try:
                phase_prompt = await self._generate_prompt(
                    state, phase, provider, model, project, failure_context
                )
                for event in self._take_retry_events():
                    yield event
                yield _event(
                    "prompt",
                    phase_id=phase["id"],
                    prompt=phase_prompt,
                    attempt=attempt,
                )
                if profile.get("can_prompt"):
                    yield self._log(
                        state,
                        "agent",
                        f"Sending the phase prompt to {profile.get('name')} through its MCP tool.",
                    )
                else:
                    yield self._log(
                        state,
                        "agent",
                        f"{profile.get('name')} exposes no prompt tool; RepoPilot is executing "
                        "this phase with its own workspace executor.",
                    )
                source, agent_text = await self._execute_prompt(
                    state, phase, phase_prompt, profile, provider, model, project
                )
                for event in self._take_retry_events():
                    yield event
                result = _parse_execution(agent_text)
                yield self._log(
                    state,
                    "agent",
                    f"Execution result received from {source} (reported status: {result['status']}).",
                )
                applied = await asyncio.to_thread(
                    self._apply_changes, workspace, result, state
                )
                if applied.get("applied"):
                    try:
                        project = await asyncio.to_thread(self.indexer.rescan, project["id"])
                    except Exception as exc:  # a rescan failure must not fake success
                        yield self._log(
                            state, "error", f"Project rescan after changes failed: {exc}"
                        )
            except (AgentError, WorkspaceError, PlanError, ProviderError) as exc:
                last_error = str(exc)
                result = {
                    "status": "failed",
                    "summary": "",
                    "changes": [],
                    "commands": [],
                    "tests": [],
                    "errors": [last_error],
                    "unresolved": [],
                    "remaining": [],
                    "decisions": [],
                    "claimed_files": [],
                }
                yield self._log(state, "error", f"Phase attempt failed: {last_error}")

            if applied.get("error"):
                last_error = str(applied["error"])
                result.setdefault("errors", []).append(last_error)

            tests = await self._run_tests(project, state)
            evidence = self._evidence(project, result, applied, tests, workspace)
            if last_error and last_error not in (result.get("errors") or []):
                result.setdefault("errors", []).append(last_error)

            yield _event(
                "files",
                created=applied.get("created") or [],
                modified=applied.get("modified") or [],
                deleted=applied.get("deleted") or [],
                rejected=applied.get("error") or "",
            )
            yield self._log(
                state,
                "agent",
                "Changes applied: "
                f"{len(applied.get('created') or [])} created, "
                f"{len(applied.get('modified') or [])} modified, "
                f"{len(applied.get('deleted') or [])} deleted.",
            )

            yield self._log(state, "planner", "Verifying the observed result.")
            verification = await self._verify_phase(state, phase, result, evidence, provider, model)
            for event in self._take_retry_events():
                yield event
            phase["verification"] = verification
            yield _event(
                "verification",
                phase_id=phase["id"],
                ok=bool(verification.get("phase_completed")),
                reason=str(verification.get("reason") or ""),
                tests=tests,
                missing=verification.get("changes_missing") or [],
                errors=verification.get("unresolved_errors") or [],
            )

            record = {
                "phase_id": phase["id"],
                "phase_name": phase["name"],
                "attempt": attempt,
                "executed_by": source,
                "prompt": phase_prompt[:8000],
                "finished_at": now_iso(),
                "result": result,
                "applied": {
                    key: applied.get(key) or []
                    for key in ("created", "modified", "deleted")
                },
                "tests": tests,
                "verification": verification,
            }
            history = list(state.get("history") or [])
            history.append(record)
            state["history"] = history[-MAX_RESULT_RECORDS:]
            decisions = state.setdefault("decisions", [])
            for decision in _items(result.get("decisions")):
                if decision not in decisions:
                    decisions.append(decision)
            known_errors = state.setdefault("known_errors", [])
            for problem in _items(result.get("unresolved")) + _items(result.get("errors")):
                if problem not in known_errors:
                    known_errors.append(problem)
            self._merge_files(state, applied)
            state["checkpoint"] = {
                "phase_id": phase["id"],
                "attempt": attempt,
                "at": now_iso(),
                "status": verification.get("phase_completed") and COMPLETED or FAILED,
            }
            self._save(state)

            tests_failed = str(tests.get("status") or "") == "failed"
            succeeded = (
                bool(verification.get("phase_completed"))
                and bool(verification.get("can_continue", True))
                and not tests_failed
                and not applied.get("error")
                and not last_error
            )
            if succeeded:
                phase["status"] = COMPLETED
                phase["last_error"] = ""
                state["current_phase"] = ""
                self._save(state)
                yield _event(
                    "phase",
                    phase_id=phase["id"],
                    name=phase["name"],
                    objective=phase["objective"],
                    index=phase.get("index"),
                    total=len((state.get("plan") or {}).get("phases") or []),
                    status=COMPLETED,
                    attempt=attempt,
                )
                yield self._log(
                    state, "success", f"Phase {phase['id']} verified complete."
                )
                async for event in self._maybe_phase_report(state, phase, result, applied, verification):
                    yield event
                return

            failure_context = self._failure_context(result, verification, tests, last_error)
            phase["status"] = FAILED if attempt < self.max_attempts else BLOCKED
            phase["last_error"] = failure_context[:1200]
            if attempt >= self.max_attempts:
                for problem in verification.get("unresolved_errors") or []:
                    if problem not in state["known_errors"]:
                        state["known_errors"].append(problem)
                state["checkpoint"] = {
                    "phase_id": phase["id"],
                    "attempt": attempt,
                    "at": now_iso(),
                    "status": BLOCKED,
                }
                state["current_phase"] = ""
                self._save(state)
                yield _event(
                    "phase",
                    phase_id=phase["id"],
                    name=phase["name"],
                    objective=phase["objective"],
                    index=phase.get("index"),
                    total=len((state.get("plan") or {}).get("phases") or []),
                    status=BLOCKED,
                    attempt=attempt,
                )
                yield self._log(
                    state,
                    "error",
                    f"Phase {phase['id']} is blocked after {attempt} attempt(s): {failure_context[:300]}",
                )
                return
            self._save(state)
            yield _event(
                "phase",
                phase_id=phase["id"],
                name=phase["name"],
                objective=phase["objective"],
                index=phase.get("index"),
                total=len((state.get("plan") or {}).get("phases") or []),
                status=FAILED,
                attempt=attempt,
            )
            yield self._log(
                state,
                "error",
                f"Phase {phase['id']} attempt {attempt} did not verify; revising the prompt.",
            )

    # -- prompt generation -------------------------------------------------

    async def _generate_prompt(
        self,
        state: dict[str, Any],
        phase: dict[str, Any],
        provider: dict[str, Any],
        model: str,
        project: dict[str, Any],
        failure_context: str,
    ) -> str:
        plan = state.get("plan") or {}
        context = self.context.select(
            project,
            f"{phase.get('name')} {phase.get('objective')} {phase.get('instructions')}",
            budget_chars=PROJECT_CONTEXT_BUDGET,
        )
        previous = "\n\n".join(
            f"{record.get('phase_id')} ({record.get('executed_by')}): "
            f"{(record.get('result') or {}).get('summary') or 'no summary'}; "
            f"verified={bool((record.get('verification') or {}).get('phase_completed'))}"
            for record in (state.get("history") or [])[-6:]
        )
        prompt = phase_prompt_request(
            str(state.get("task") or ""),
            str(plan.get("summary") or ""),
            phase,
            list(plan.get("phases") or []),
            previous,
            context["text"],
            [*state.get("decisions", []), *[f"Plan adjustment: {item}" for item in plan.get("adjustments") or []]],
            state.get("known_errors") or [],
            failure_context,
        )
        text = await self._complete(state, provider, model, PLANNER_RULES, prompt, 8000)
        payload = extract_json(text)
        if not isinstance(payload, dict) or not str(payload.get("prompt") or "").strip():
            if isinstance(payload, str) and payload.strip():
                return payload.strip()
            raise PlanError("The planner did not return an execution prompt.")
        prompt_text = str(payload.get("prompt") or "").strip()
        must_not = _items(payload.get("must_not_change"))
        validation = _items(payload.get("validation_steps"))
        extra = ""
        if must_not:
            extra += "\n\nMust not change:\n" + "\n".join(f"- {item}" for item in must_not)
        if validation:
            extra += "\n\nValidation steps:\n" + "\n".join(f"- {item}" for item in validation)
        return prompt_text + extra

    # -- execution ---------------------------------------------------------

    async def _execute_prompt(
        self,
        state: dict[str, Any],
        phase: dict[str, Any],
        prompt: str,
        profile: dict[str, Any],
        provider: dict[str, Any],
        model: str,
        project: dict[str, Any],
    ) -> tuple[str, str]:
        if profile.get("can_prompt"):
            text = await asyncio.to_thread(
                self.agent.send_prompt,
                str(profile.get("key") or ""),
                prompt,
                profile,
            )
            return f"mcp:{profile.get('key')}", text

        files = self._files_in_scope(project, phase)
        observed = self._observed_state(project)
        request = execution_request(
            prompt,
            phase,
            files,
            observed,
            "" if phase.get("attempts", 0) <= 1 else str(phase.get("last_error") or ""),
        )
        text = await self._complete(state, provider, model, EXECUTOR_RULES, request, 12000)
        return WORKSPACE_SOURCE, text

    def _apply_changes(
        self, workspace: WorkspaceFileAdapter, result: dict[str, Any], state: dict[str, Any]
    ) -> dict[str, Any]:
        changes = result.get("changes") or []
        if not changes:
            return {"created": [], "modified": [], "deleted": [], "applied": [], "error": ""}
        try:
            return workspace.apply(changes)
        except WorkspaceError as exc:
            return {
                "created": [],
                "modified": [],
                "deleted": [],
                "applied": [],
                "error": str(exc),
            }

    # -- context helpers ---------------------------------------------------

    @staticmethod
    def _capability_summary(capabilities: dict[str, Any]) -> str:
        labels = [
            label
            for label, key in (
                ("read", "read"),
                ("search", "search"),
                ("write", "write"),
                ("delete", "delete"),
                ("execute", "execute"),
                ("tests", "test"),
                ("agent prompt", "prompt"),
            )
            if capabilities.get(key)
        ]
        return ", ".join(labels) if labels else "no recognised capabilities"

    @staticmethod
    def _merge_files(state: dict[str, Any], applied: dict[str, Any]) -> None:
        ledger = state.setdefault("files", {"created": [], "modified": [], "deleted": []})
        for key in ("created", "modified", "deleted"):
            values = ledger.setdefault(key, [])
            for path in applied.get(key) or []:
                if path not in values:
                    values.append(path)
            # A file created earlier and modified later stays under created.
        for path in applied.get("deleted") or []:
            for key in ("created", "modified"):
                if path in ledger.get(key, []):
                    ledger[key].remove(path)

    def _files_in_scope(
        self, project: dict[str, Any], phase: dict[str, Any]
    ) -> dict[str, str]:
        index = project.get("index") or {}
        paths = [
            str(file.get("path"))
            for file in index.get("files") or []
            if not file.get("binary") and not file.get("too_large")
        ]
        lowered = [path.lower() for path in paths]
        text = " ".join(
            [
                str(phase.get("instructions") or ""),
                " ".join(phase.get("requirements") or []),
                " ".join(phase.get("expected_outcomes") or []),
                str(phase.get("objective") or ""),
            ]
        )
        selected: list[str] = []
        for token in _FILE_TOKEN.findall(text):
            candidate = token.replace("\\", "/").lstrip("./").lower()
            for path, low in zip(paths, lowered):
                if path in selected:
                    continue
                if low == candidate or low.endswith("/" + candidate):
                    selected.append(path)
        if not selected:
            important = [path for path in index.get("important_files") or [] if path in paths]
            selected = important[:4]
        try:
            workspace = WorkspaceFileAdapter(project["root_path"])
        except WorkspaceError:
            return {}
        files: dict[str, str] = {}
        used = 0
        for path in selected[:8]:
            remaining = FILE_CONTEXT_BUDGET - used
            if remaining < 1000:
                break
            try:
                content = workspace.read_file(path, max_chars=min(24_000, remaining))["content"]
            except WorkspaceError:
                continue
            files[path] = content
            used += len(content)
        return files

    @staticmethod
    def _observed_state(project: dict[str, Any]) -> str:
        index = project.get("index") or {}
        stats = index.get("stats") or {}
        languages = list((index.get("language_stats") or {}).keys())[:6]
        frameworks = [str(item.get("name")) for item in index.get("frameworks") or []][:8]
        return "\n".join(
            [
                f"Project: {project.get('name')} ({project.get('root_path')})",
                f"Files indexed: {stats.get('total_files', project.get('file_count', 0))}",
                f"Languages: {', '.join(languages) or 'none detected'}",
                f"Frameworks: {', '.join(frameworks) or 'none detected'}",
                f"Test files: {len(index.get('tests') or [])}",
                f"Entry points: {', '.join((index.get('entry_points') or [])[:6]) or 'none detected'}",
            ]
        )

    # -- evidence, tests and verification ---------------------------------

    def _evidence(
        self,
        project: dict[str, Any],
        result: dict[str, Any],
        applied: dict[str, Any],
        tests: dict[str, Any],
        workspace: WorkspaceFileAdapter,
    ) -> dict[str, Any]:
        claimed = [str(path) for path in result.get("claimed_files") or [] if str(path).strip()]
        created = list(applied.get("created") or [])
        modified = list(applied.get("modified") or [])
        deleted = list(applied.get("deleted") or [])
        observed = set(created) | set(modified) | set(deleted)
        missing = []
        for path in claimed:
            normalized = path.replace("\\", "/").lstrip("./")
            if normalized not in observed:
                missing.append(normalized)
        present: dict[str, bool] = {}
        for path in created + modified:
            try:
                present[path] = workspace.exists(path)
            except WorkspaceError:
                present[path] = False
        return {
            "reported_status": result.get("status"),
            "claimed_files": claimed,
            "claimed_files_missing": missing,
            "applied": {"created": created, "modified": modified, "deleted": deleted},
            "files_present_after_apply": present,
            "apply_error": applied.get("error") or "",
            "agent_tests": result.get("tests") or [],
            "errors": result.get("errors") or [],
            "unresolved": result.get("unresolved") or [],
            "tests": tests,
        }

    @staticmethod
    def _syntax_check(root: str, files: dict[str, Any]) -> dict[str, Any]:
        """Compile changed source files without importing or running them."""

        checked: list[str] = []
        failed: list[dict[str, str]] = []
        skipped: list[str] = []
        paths = [
            *(files.get("created") or []),
            *(files.get("modified") or []),
        ][:20]
        base = Path(root)
        for relative in paths:
            target = base / str(relative)
            suffix = target.suffix.lower()
            try:
                if suffix == ".py":
                    compile(target.read_text(encoding="utf-8"), str(target), "exec")
                    checked.append(str(relative))
                elif suffix in {".js", ".mjs", ".cjs"}:
                    node = shutil.which("node")
                    if node is None:
                        skipped.append(str(relative))
                        continue
                    completed = subprocess.run(
                        [node, "--check", str(target)],
                        capture_output=True,
                        text=True,
                        timeout=20,
                        check=False,
                    )
                    if completed.returncode == 0:
                        checked.append(str(relative))
                    else:
                        failed.append(
                            {
                                "path": str(relative),
                                "error": (completed.stderr or "syntax check failed").strip()[:400],
                            }
                        )
                else:
                    skipped.append(str(relative))
            except SyntaxError as exc:
                failed.append(
                    {
                        "path": str(relative),
                        "error": f"{exc.msg} (line {exc.lineno})",
                    }
                )
            except (OSError, subprocess.SubprocessError) as exc:
                skipped.append(f"{relative} ({exc})")
        return {"checked": checked, "failed": failed, "skipped": skipped}

    async def _run_tests(self, project: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        if not self.auto_run_tests:
            return {
                "status": "not_run",
                "reason": "Automatic test runs were not enabled for this build.",
            }
        try:
            plans = detect_test_plans(project).get("plans") or []
        except Exception as exc:  # pragma: no cover - defensive
            return {"status": "error", "reason": f"Test detection failed: {exc}"}
        available = [plan for plan in plans if plan.get("available")]
        if not available:
            return {
                "status": "no_tests",
                "reason": "No runnable test configuration was detected for this project.",
                "detected": [plan.get("framework") for plan in plans],
            }
        plan = available[0]
        timeout = 300
        try:
            timeout = int(self.db.get_setting("test_timeout", "300") or 300)
        except (TypeError, ValueError):
            timeout = 300
        try:
            run = await self.test_runner.start(
                project, plan, approved=True, isolated=False, timeout=timeout
            )
            run_id = str(run["id"])
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout + 20
            latest: dict[str, Any] = run
            while latest.get("status") == "running" and loop.time() < deadline:
                await asyncio.sleep(0.25)
                latest = self.db.get_test_run(run_id) or latest
            if latest.get("status") == "running":
                await self.test_runner.stop(run_id)
                latest = self.db.get_test_run(run_id) or latest
        except Exception as exc:
            return {"status": "error", "command": plan.get("command"), "reason": str(exc)}
        report = latest.get("report") or {}
        counts = report.get("counts") or {}
        return {
            "status": latest.get("status") or "unknown",
            "command": report.get("command") or plan.get("command"),
            "framework": report.get("framework") or plan.get("framework"),
            "exit_code": report.get("exit_code"),
            "passed": counts.get("passed", 0),
            "failed": counts.get("failed", 0),
            "errors": counts.get("errors", 0),
            "total": counts.get("total", 0),
            "failed_tests": (report.get("failed_tests") or [])[:20],
            "parsed": report.get("parsed", False),
        }

    async def _verify_phase(
        self,
        state: dict[str, Any],
        phase: dict[str, Any],
        result: dict[str, Any],
        evidence: dict[str, Any],
        provider: dict[str, Any],
        model: str,
    ) -> dict[str, Any]:
        fallback = self._evidence_verdict(result, evidence)
        try:
            text = await self._complete(
                state,
                provider,
                model,
                VERIFIER_RULES,
                verification_request(phase, result, evidence),
                4000,
                attempts=2,
            )
            payload = extract_json(text)
            if not isinstance(payload, dict):
                raise PlanError("The verification answer is not an object.")
        except (AgentError, PlanError, ProviderError) as exc:
            fallback["reason"] = (
                f"{fallback.get('reason')} (model verification unavailable: {exc})"
            )
            return fallback

        verdict = {
            "phase_completed": bool(payload.get("phase_completed")),
            "requirements_followed": bool(payload.get("requirements_followed")),
            "changes_confirmed": _items(payload.get("changes_confirmed")),
            "changes_missing": _items(payload.get("changes_missing")),
            "tests_passed": payload.get("tests_passed"),
            "unresolved_errors": _items(payload.get("unresolved_errors")),
            "can_continue": bool(payload.get("can_continue")),
            "reason": _clean(payload.get("reason"), 1200),
            "plan_adjustments": _items(payload.get("plan_adjustments")),
        }
        # The model may not overrule hard evidence.
        if evidence.get("claimed_files_missing"):
            verdict["phase_completed"] = False
            verdict["changes_missing"] = _items(evidence["claimed_files_missing"])
        if evidence.get("apply_error"):
            verdict["phase_completed"] = False
            verdict.setdefault("unresolved_errors", []).append(str(evidence["apply_error"]))
        if str((evidence.get("tests") or {}).get("status")) == "failed":
            verdict["tests_passed"] = False
            verdict["phase_completed"] = False
            verdict["can_continue"] = False
        if not any(evidence.get("files_present_after_apply", {}).values()) and evidence.get(
            "claimed_files"
        ):
            verdict["phase_completed"] = False
        if verdict["plan_adjustments"]:
            plan = state.setdefault("plan", {})
            adjustments = list(plan.get("adjustments") or [])
            for item in verdict["plan_adjustments"]:
                if item not in adjustments:
                    adjustments.append(item)
            plan["adjustments"] = adjustments[-20:]
        return verdict

    @staticmethod
    def _evidence_verdict(result: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any]:
        tests_status = str((evidence.get("tests") or {}).get("status") or "")
        problems: list[str] = []
        if evidence.get("claimed_files_missing"):
            problems.append(
                "These reported changes were not applied: "
                + ", ".join(evidence["claimed_files_missing"])
            )
        if evidence.get("apply_error"):
            problems.append(str(evidence["apply_error"]))
        if tests_status == "failed":
            problems.append("The project test run failed.")
        present = evidence.get("files_present_after_apply") or {}
        if present and not any(present.values()):
            problems.append("The modified files are not present after applying the changes.")
        completed = (
            result.get("status") == "completed"
            and not problems
            and not evidence.get("errors")
        )
        return {
            "phase_completed": completed,
            "requirements_followed": completed,
            "changes_confirmed": [
                path for path, exists in present.items() if exists
            ],
            "changes_missing": list(evidence.get("claimed_files_missing") or []),
            "tests_passed": None if tests_status in {"not_run", "no_tests"} else tests_status == "passed",
            "unresolved_errors": problems or list(evidence.get("errors") or []),
            "can_continue": completed,
            "reason": "Evidence-based check only (planner verification was unavailable).",
            "plan_adjustments": [],
        }

    @staticmethod
    def _failure_context(
        result: dict[str, Any],
        verification: dict[str, Any],
        tests: dict[str, Any],
        last_error: str,
    ) -> str:
        parts = [
            f"Reported status: {result.get('status')}",
            f"Verification: {'passed' if verification.get('phase_completed') else 'not confirmed'}",
            f"Reason: {verification.get('reason') or 'none'}",
        ]
        if verification.get("changes_missing"):
            parts.append("Missing changes: " + ", ".join(verification["changes_missing"]))
        if verification.get("unresolved_errors"):
            parts.append("Unresolved: " + "; ".join(verification["unresolved_errors"]))
        if tests.get("status"):
            parts.append(f"Tests: {tests.get('status')} ({tests.get('failed', 0)} failed)")
        if last_error:
            parts.append(f"Error: {last_error}")
        return " | ".join(parts)

    # -- reports -----------------------------------------------------------

    async def _maybe_phase_report(
        self,
        state: dict[str, Any],
        phase: dict[str, Any],
        result: dict[str, Any],
        applied: dict[str, Any],
        verification: dict[str, Any],
    ) -> AsyncIterator[BuildEvent]:
        config = state.get("config") or {}
        if not config.get("generate_reports") or config.get("report_frequency") != "phase":
            return
        files = {key: applied.get(key) or [] for key in ("created", "modified", "deleted")}
        markdown = ""
        try:
            text = await self._complete(
                state,
                self.db.get_provider(str(config.get("planner_provider_id") or "")) or {},
                str(config.get("planner_model") or ""),
                PLANNER_RULES,
                phase_report_request(phase, result, verification, files, result.get("tests")),
                3000,
                attempts=1,
            )
            payload = extract_json(text)
            if isinstance(payload, dict):
                markdown = str(payload.get("markdown") or "")
        except Exception:
            markdown = ""
        for event in self._take_retry_events():
            yield event
        if not markdown.strip():
            markdown = phase_report_markdown(phase, result, verification, files)
        state.setdefault("reports", []).append(
            {
                "kind": "phase",
                "phase_id": phase["id"],
                "phase_name": phase["name"],
                "created_at": now_iso(),
                "markdown": markdown,
            }
        )
        self._save(state)
        yield _event("report", kind="phase", phase_id=phase["id"], markdown=markdown)

    # -- final verification and report ------------------------------------

    async def _final_verification(
        self,
        state: dict[str, Any],
        provider: dict[str, Any],
        model: str,
        project: dict[str, Any],
    ) -> AsyncIterator[BuildEvent]:
        plan = state.get("plan") or {}
        phases = list(plan.get("phases") or [])
        yield self._log(state, "planner", "Running final verification.")
        refreshed = project
        try:
            refreshed = await asyncio.to_thread(self.indexer.rescan, project["id"])
        except Exception as exc:
            yield self._log(state, "error", f"Project rescan failed during final verification: {exc}")

        tests = await self._run_tests(refreshed, state)
        files = state.get("files") or {}
        root = str(refreshed.get("root_path") or project.get("root_path") or "")
        syntax = await asyncio.to_thread(self._syntax_check, root, files)
        syntax_failed = bool(syntax.get("failed"))
        missing_files = []
        try:
            final_adapter = WorkspaceFileAdapter(root)
        except WorkspaceError:
            final_adapter = None
        for path in [*(files.get("created") or []), *(files.get("modified") or [])]:
            try:
                if final_adapter is None or not final_adapter.exists(path):
                    missing_files.append(path)
            except WorkspaceError:
                missing_files.append(path)
        unfinished = [
            {"id": item.get("id"), "name": item.get("name"), "status": item.get("status")}
            for item in phases
            if item.get("status") != COMPLETED
        ]
        finished_all = not unfinished
        tests_failed = str(tests.get("status") or "") == "failed"
        tests_ok = not tests_failed
        fallback_detail = {
            "status": (
                "completed"
                if finished_all and tests_ok and not missing_files and not syntax_failed
                else "completed_with_issues"
                if finished_all
                else "partially_completed"
                if any(item.get("status") == COMPLETED for item in phases)
                else "failed"
            ),
            "summary": (
                f"{sum(1 for item in phases if item.get('status') == COMPLETED)} of "
                f"{len(phases)} phases verified complete; tests: {tests.get('status') or 'not run'}."
            ),
            "incomplete_requirements": [
                f"{item['id']}: {item['name']} ({item['status']})" for item in unfinished
            ],
            "integration_notes": (
                [f"Missing after build: {path}" for path in missing_files]
                + list((((refreshed.get("index") or {}).get("errors")) or []))[:5]
            ),
            "errors": list(state.get("known_errors") or [])[-10:],
            "recommendations": [],
        }
        evidence = {
            "phases": unfinished,
            "tests": tests,
            "syntax_check": syntax,
            "files": files,
            "missing_files": missing_files,
            "rescan_indexed_files": ((refreshed.get("index") or {}).get("stats") or {}).get(
                "total_files"
            ),
            "master_errors": list(state.get("known_errors") or [])[-10:],
        }
        verdict = dict(fallback_detail)
        try:
            text = await self._complete(
                state,
                provider,
                model,
                VERIFIER_RULES,
                final_verification_request(
                    str(state.get("task") or ""), str(plan.get("summary") or ""), phases, evidence
                ),
                4000,
                attempts=2,
            )
            payload = extract_json(text)
            if isinstance(payload, dict):
                reported = str(payload.get("status") or "").strip().lower()
                verdict.update(
                    {
                        "status": reported if reported in _FINAL_STATUSES else fallback_detail["status"],
                        "summary": _clean(payload.get("summary"), 3000)
                        or fallback_detail["summary"],
                        "incomplete_requirements": _items(
                            payload.get("incomplete_requirements")
                        )
                        or fallback_detail["incomplete_requirements"],
                        "integration_notes": _items(payload.get("integration_notes")),
                        "errors": _items(payload.get("errors"))
                        or fallback_detail["errors"],
                        "recommendations": _items(payload.get("recommendations")),
                    }
                )
        except (AgentError, PlanError, ProviderError) as exc:
            verdict["integration_notes"] = [
                *verdict["integration_notes"],
                f"Final model judgement unavailable: {exc}",
            ]
        for event in self._take_retry_events():
            yield event

        # Verified facts always win over an optimistic model answer.
        any_completed = any(item.get("status") == COMPLETED for item in phases)
        if verdict["status"] == "completed" and (not finished_all or not tests_ok or missing_files):
            if not finished_all:
                verdict["status"] = (
                    "partially_completed" if any_completed else "failed"
                )
            else:
                verdict["status"] = "completed_with_issues"
        if missing_files:
            verdict["incomplete_requirements"] = list(
                dict.fromkeys(
                    [f"Missing file after build: {path}" for path in missing_files]
                    + list(verdict["incomplete_requirements"])
                )
            )
        if syntax_failed:
            failures = [
                f"{item.get('path')}: {item.get('error')}" for item in syntax["failed"]
            ]
            verdict["errors"] = list(dict.fromkeys([*verdict.get("errors", []), *failures]))
            if verdict["status"] == "completed":
                verdict["status"] = "completed_with_issues"
        verdict["tests"] = tests
        verdict["syntax"] = syntax
        verdict["files"] = files
        verdict["missing_files"] = missing_files

        state["verification"] = verdict
        state["status"] = verdict["status"]
        state["current_phase"] = ""
        state["checkpoint"] = {
            "phase_id": "",
            "attempt": 0,
            "at": now_iso(),
            "status": verdict["status"],
        }
        self._save(state)
        yield _event(
            "verification",
            phase_id="",
            ok=verdict["status"] in {"completed", "completed_with_issues"},
            reason=verdict.get("summary") or "",
            tests=tests,
            missing=missing_files,
            errors=verdict.get("errors") or [],
            final=True,
            status=verdict["status"],
        )
        yield self._log(
            state, "success", f"Final status: {STATUS_LABELS.get(verdict['status'], verdict['status'])}."
        )

        config = state.get("config") or {}
        if config.get("generate_reports") and config.get("report_frequency") == "final":
            markdown = ""
            try:
                text = await self._complete(
                    state,
                    provider,
                    model,
                    PLANNER_RULES,
                    final_report_request(
                        str(state.get("task") or ""),
                        str(plan.get("summary") or ""),
                        phases,
                        list(state.get("history") or []),
                        files,
                        tests,
                        verdict["status"],
                    ),
                    6000,
                )
                payload = extract_json(text)
                if isinstance(payload, dict):
                    markdown = str(payload.get("markdown") or "")
            except Exception:
                markdown = ""
            for event in self._take_retry_events():
                yield event
            if not markdown.strip():
                markdown = final_report_markdown(state, verdict, tests)
            state["final_report"] = markdown
            self._save(state)
            yield _event("report", kind="final", phase_id="", markdown=markdown)
