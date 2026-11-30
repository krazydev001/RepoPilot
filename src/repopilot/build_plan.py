"""Development-plan schema, parsing and phase bookkeeping.

The planner returns JSON; everything here validates it before it can drive
execution. Nothing in this module calls a model or touches a project.
"""

from __future__ import annotations

import json
import re
from typing import Any

MAX_PHASES = 50

PENDING = "pending"
RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"
BLOCKED = "blocked"
SKIPPED = "skipped"
PHASE_STATUSES = (PENDING, RUNNING, COMPLETED, FAILED, BLOCKED, SKIPPED)
FINISHED_STATUSES = (COMPLETED, SKIPPED)

BUILD_STATUSES = (
    "idle",
    "queued",
    "initializing",
    "analyzing",
    "planning",
    "running",
    "executing",
    "verifying",
    "completing",
    "waiting",
    "retrying",
    "recovering",
    "paused",
    "stopped",
    "blocked",
    "completed",
    "completed_with_issues",
    "partially_completed",
    "failed",
)

STATUS_LABELS = {
    "idle": "Ready to plan",
    "queued": "Queued",
    "initializing": "Initializing",
    "analyzing": "Analyzing",
    "planning": "Planning",
    "running": "Running",
    "executing": "Executing",
    "verifying": "Verifying",
    "completing": "Completing",
    "waiting": "Waiting",
    "retrying": "Retrying",
    "recovering": "Recovering",
    "paused": "Paused",
    "stopped": "Stopped",
    "blocked": "Blocked",
    "completed": "Completed",
    "completed_with_issues": "Completed with issues",
    "partially_completed": "Partially completed",
    "failed": "Failed",
}


class PlanError(ValueError):
    """The planner response could not be used as a development plan."""


def extract_json(text: str) -> Any:
    """Return the first JSON value in ``text`` or raise :class:`PlanError`."""

    raw = str(text or "").strip()
    if not raw:
        raise PlanError("The model returned an empty response.")
    fenced = re.search(r"```(?:json)?\s*(.+?)```", raw, re.S | re.I)
    candidate = fenced.group(1).strip() if fenced else raw
    try:
        return json.loads(candidate)
    except ValueError:
        pass
    start = candidate.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(candidate)):
            character = candidate[index]
            if in_string:
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == '"':
                    in_string = False
                continue
            if character == '"':
                in_string = True
            elif character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(candidate[start : index + 1])
                    except ValueError:
                        break
        start = candidate.find("{", start + 1)
    raise PlanError("The model did not return valid JSON.")


def _text(value: Any, limit: int = 4000) -> str:
    if isinstance(value, (list, tuple)):
        value = "\n".join(str(item) for item in value if item)
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    return " ".join(str(value or "").split())[:limit]


def _block(value: Any, limit: int = 6000) -> str:
    if isinstance(value, (list, tuple)):
        return "\n".join(f"- {_text(item, 400)}" for item in value if _text(item, 400))[:limit]
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, indent=1)[:limit]
    return str(value or "").strip()[:limit]


def _items(value: Any, limit: int = 40) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = [part.strip(" -*\t") for part in value.splitlines() if part.strip(" -*\t")]
        return parts[:limit] if len(parts) > 1 else ([value.strip()] if value.strip() else [])
    if isinstance(value, (list, tuple, set)):
        result: list[str] = []
        for item in value:
            text = _text(item, 500)
            if text and text not in result:
                result.append(text)
        return result[:limit]
    text = _text(value, 500)
    return [text] if text else []


def _slug_id(value: Any, index: int) -> str:
    text = re.sub(r"[^a-z0-9-]+", "-", str(value or "").strip().lower()).strip("-")
    return text[:40] or f"phase-{index}"


def parse_plan(text_or_object: Any, requested_phase_count: int = 0) -> dict[str, Any]:
    """Validate a planner response into the plan RepoPilot stores and runs."""

    payload = text_or_object
    if isinstance(payload, str):
        payload = extract_json(payload)
    if not isinstance(payload, dict):
        raise PlanError("The plan must be a JSON object.")
    raw_phases = payload.get("phases")
    if not isinstance(raw_phases, list) or not raw_phases:
        raise PlanError("The plan contains no phases.")
    if len(raw_phases) > MAX_PHASES:
        raise PlanError(f"The plan contains more than {MAX_PHASES} phases.")

    phases: list[dict[str, Any]] = []
    warnings: list[str] = []
    for index, item in enumerate(raw_phases, start=1):
        if not isinstance(item, dict):
            raise PlanError(f"Phase {index} is not an object.")
        name = _text(item.get("name") or item.get("title") or item.get("phase"), 200)
        objective = _text(item.get("objective") or item.get("goal") or item.get("purpose"), 2000)
        instructions = _block(
            item.get("instructions") or item.get("implementation") or item.get("details")
        )
        if not name:
            name = f"Phase {index}"
        if not objective and not instructions:
            raise PlanError(f"Phase {index} has neither an objective nor instructions.")
        phase_id = _slug_id(item.get("id") or item.get("phase_id"), index)
        phases.append(
            {
                "id": phase_id,
                "index": index,
                "name": name[:200],
                "objective": objective or name,
                "requirements": _items(item.get("requirements") or item.get("detailed_requirements")),
                "instructions": instructions,
                "dependencies": [],
                "expected_outcomes": _items(
                    item.get("expected_outcomes") or item.get("outcomes") or item.get("deliverables")
                ),
                "completion_criteria": _items(
                    item.get("completion_criteria") or item.get("done_when") or item.get("acceptance")
                ),
                "testing": _items(
                    item.get("testing") or item.get("testing_requirements") or item.get("tests")
                ),
                "status": PENDING,
                "attempts": 0,
                "last_error": "",
                "verification": {},
            }
        )

    seen: set[str] = set()
    for index, phase in enumerate(phases):
        if phase["id"] in seen:
            phase["id"] = f"{phase['id']}-{phase['index']}"
        seen.add(phase["id"])

    by_id = {phase["id"]: phase for phase in phases}
    by_name = {phase["name"].strip().lower(): phase["id"] for phase in phases}
    order = {phase["id"]: phase["index"] for phase in phases}
    for index, (raw_phase, phase) in enumerate(zip(raw_phases, phases)):
        raw_deps = raw_phase.get("dependencies") or raw_phase.get("depends_on") or []
        if isinstance(raw_deps, str):
            raw_deps = [part for part in re.split(r"[,\n]", raw_deps) if part.strip()]
        dependencies: list[str] = []
        for raw_dependency in raw_deps if isinstance(raw_deps, (list, tuple)) else []:
            text = str(raw_dependency or "").strip()
            if not text:
                continue
            dependency = text if text in by_id else ""
            if not dependency:
                match = re.search(r"(\d+)", text)
                if match and 1 <= int(match.group(1)) <= len(phases):
                    dependency = phases[int(match.group(1)) - 1]["id"]
            if not dependency:
                dependency = by_name.get(text.strip().lower(), "")
            if not dependency:
                warnings.append(f"Phase {phase['id']} references an unknown dependency '{text}'.")
                continue
            if dependency == phase["id"]:
                warnings.append(f"Phase {phase['id']} depended on itself; removed.")
                continue
            if order[dependency] >= order[phase["id"]]:
                warnings.append(
                    f"Phase {phase['id']} depended on later phase {dependency}; removed."
                )
                continue
            if dependency not in dependencies:
                dependencies.append(dependency)
        phase["dependencies"] = dependencies

    plan = {
        "summary": _text(payload.get("summary") or payload.get("overview"), 6000),
        "technologies": _items(payload.get("technologies")),
        "dependencies": _items(payload.get("dependencies")),
        "risks": _items(payload.get("risks") or payload.get("conflicts")),
        "blockers": _items(payload.get("blockers")),
        "decisions": _items(payload.get("decisions")),
        "phases": phases,
        "phase_count": len(phases),
        "requested_phase_count": int(requested_phase_count or 0),
        "warnings": warnings,
    }
    if not plan["summary"]:
        plan["summary"] = " ".join(
            f"{phase['index']}. {phase['name']}." for phase in phases
        )
    return plan


def phase_by_id(phases: list[dict[str, Any]], phase_id: str) -> dict[str, Any] | None:
    return next((phase for phase in phases if phase.get("id") == phase_id), None)


def progress(phases: list[dict[str, Any]]) -> dict[str, Any]:
    """Report real counts from stored phase statuses, never a simulated percent."""

    total = len(phases)
    counts = {status: 0 for status in PHASE_STATUSES}
    for phase in phases:
        counts[str(phase.get("status") or PENDING)] = (
            counts.get(str(phase.get("status") or PENDING), 0) + 1
        )
    finished = counts.get(COMPLETED, 0) + counts.get(SKIPPED, 0)
    return {
        "total": total,
        "finished": finished,
        "counts": counts,
        "percent": int(round(finished / total * 100)) if total else 0,
        "current": next(
            (phase.get("id") for phase in phases if phase.get("status") == RUNNING), ""
        ),
    }


def next_action(phases: list[dict[str, Any]]) -> dict[str, Any]:
    """Choose the next runnable phase or explain why the loop cannot continue."""

    unfinished = [
        phase for phase in phases if phase.get("status") not in FINISHED_STATUSES
    ]
    if not unfinished:
        return {"phase": None, "reason": "complete", "waiting": [], "blocked": []}

    blocked: list[str] = []
    waiting: list[str] = []
    for phase in unfinished:
        unmet = [
            dependency
            for dependency in phase.get("dependencies") or []
            if (phase_by_id(phases, dependency) or {}).get("status") not in FINISHED_STATUSES
        ]
        if not unmet:
            if phase.get("status") in {PENDING, FAILED}:
                return {
                    "phase": phase,
                    "reason": "retry" if phase.get("status") == FAILED else "",
                    "waiting": [],
                    "blocked": [],
                }
            continue
        waiting.append(phase.get("id") or "")
        if any(
            (phase_by_id(phases, dependency) or {}).get("status") in {BLOCKED, FAILED}
            for dependency in unmet
        ):
            blocked.append(phase.get("id") or "")
    if blocked:
        return {"phase": None, "reason": "blocked", "waiting": waiting, "blocked": blocked}
    if waiting:
        return {"phase": None, "reason": "waiting", "waiting": waiting, "blocked": []}
    return {"phase": None, "reason": "complete", "waiting": [], "blocked": []}


def phase_report_markdown(
    phase: dict[str, Any],
    result: dict[str, Any],
    verification: dict[str, Any],
    files: dict[str, Any],
) -> str:
    """Deterministic report built from observed data (no model required)."""

    def bullets(values: Any) -> str:
        items = _items(values)
        return "\n".join(f"- {item}" for item in items) if items else "- None"

    tests = result.get("tests") or []
    test_lines = (
        "\n".join(
            f"- {_text(item.get('name'), 200) if isinstance(item, dict) else _text(item, 200)}: "
            f"{_text(item.get('result'), 300) if isinstance(item, dict) else ''}".rstrip(": ")
            for item in tests
        )
        if tests
        else "- No agent-reported tests"
    )
    return "\n".join(
        [
            f"## Phase report · {phase.get('index')}. {phase.get('name')}",
            "",
            "**Phase objective**",
            "",
            str(phase.get("objective") or ""),
            "",
            "**Work completed**",
            "",
            str(result.get("summary") or "No summary was reported."),
            "",
            "**Files created or modified**",
            "",
            f"Created:\n{bullets(files.get('created'))}",
            "",
            f"Modified:\n{bullets(files.get('modified'))}",
            "",
            f"Deleted:\n{bullets(files.get('deleted'))}",
            "",
            "**Problems encountered**",
            "",
            bullets(result.get("errors") or result.get("unresolved")),
            "",
            "**Tests performed**",
            "",
            test_lines,
            "",
            "**Results**",
            "",
            f"- Phase status: {phase.get('status')}",
            f"- Verification: {'passed' if verification.get('phase_completed') else 'not confirmed'}",
            f"- Reason: {str(verification.get('reason') or 'not reported')}",
            f"- Unresolved errors: {len(_items(verification.get('unresolved_errors')))}",
            "",
            "**Remaining work**",
            "",
            bullets(result.get("remaining")),
            "",
        ]
    )


def final_report_markdown(
    session: dict[str, Any],
    verification: dict[str, Any],
    tests: dict[str, Any],
) -> str:
    """Deterministic final report built from the stored session."""

    plan = session.get("plan") or {}
    phases = plan.get("phases") or []
    files = session.get("files") or {}
    history = session.get("history") or []
    lines = [
        "# Build report",
        "",
        f"**Original request**",
        "",
        str(session.get("task") or ""),
        "",
        "**Development plan**",
        "",
        str(plan.get("summary") or ""),
        "",
        "**Phases**",
        "",
    ]
    for phase in phases:
        lines.append(
            f"- {phase.get('index')}. {phase.get('name')} — {phase.get('status')} "
            f"({phase.get('attempts', 0)} attempt(s))"
        )
    created = [f"- {path}" for path in files.get("created") or []] or ["- None"]
    modified = [f"- {path}" for path in files.get("modified") or []] or ["- None"]
    deleted = [f"- {path}" for path in files.get("deleted") or []] or ["- None"]
    lines.extend(
        [
            "",
            "**Files created and modified**",
            "",
            "Created:",
            *created,
            "Modified:",
            *modified,
            "Deleted:",
            *deleted,
            "",
            "**Important implementation decisions**",
            "",
            *[f"- {item}" for item in session.get("decisions") or []],
            "",
            "**Tests and results**",
            "",
            f"- Status: {tests.get('status') or 'not run'}",
            f"- Command: {tests.get('command') or 'none'}",
            f"- Passed: {tests.get('passed')} · Failed: {tests.get('failed')}",
            "",
            "**Errors and unresolved issues**",
            "",
            *[f"- {item}" for item in verification.get("errors") or []],
            "",
            "**Final project status**",
            "",
            str(verification.get("status") or session.get("status") or "unknown"),
            "",
            str(verification.get("summary") or ""),
            "",
            f"_Execution records: {len(history)}._",
            "",
        ]
    )
    return "\n".join(lines)
