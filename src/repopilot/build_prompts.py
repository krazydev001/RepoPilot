"""Prompt contracts for the Build orchestration engine.

Every prompt asks the planner or executor for strict JSON because RepoPilot
parses the answer, validates it against the project, and applies changes itself.
Nothing here runs a command or touches a file.
"""

from __future__ import annotations

from typing import Any

PLANNER_RULES = """You are the planning half of RepoPilot Build. RepoPilot is a local desktop
coding workspace. You receive the user's real request and real project context.
Never invent files, dependencies, test results or line numbers. If the context does not
prove something, state it as an assumption instead of a fact. Return JSON only, with no
Markdown fences and no commentary outside the JSON object."""

EXECUTOR_RULES = """You are the implementation half of RepoPilot Build. You receive one phase of an
approved plan and the real content of the files you may change. RepoPilot applies your
changes through a validated workspace adapter, so describe them exactly and never claim
that you already wrote, ran or tested anything. Return JSON only."""

VERIFIER_RULES = """You are the verification half of RepoPilot Build. You receive the execution
result an agent reported plus the evidence RepoPilot actually observed on disk and from
the test runner. The evidence is authoritative: if the agent claims a change that is not
in the evidence, the phase did not succeed. Return JSON only."""


def plan_request(
    task: str,
    project_context: str,
    *,
    requested_phase_count: int = 0,
    project_name: str = "",
    correction: str = "",
) -> str:
    if requested_phase_count:
        count_rule = (
            f"The user enabled a custom phase count of {requested_phase_count}. "
            f"Return exactly {requested_phase_count} phases. Distribute the work "
            "logically; do not add filler phases or merge unrelated work to hit the number."
        )
    else:
        count_rule = (
            "Choose the number of phases from the real complexity of the task. "
            "Most tasks need between 2 and 8 phases. Never invent phases that implement "
            "nothing."
        )
    return "\n\n".join(
        part
        for part in (
            "## Original user request",
            task.strip() or "(empty request)",
            "## Project",
            f"Name: {project_name or 'not attached'}",
            project_context.strip() or "(no project context was selected)",
            "## Phase count rule",
            count_rule,
            "## Required analysis",
            "Work out the complete objective, existing technologies and frameworks, "
            "dependencies and requirements, a safe implementation order, and the real "
            "conflicts or blockers you can see in the supplied context.",
            "## Output schema (JSON object)",
            '{"summary": "one paragraph", '
            '"technologies": ["..."], "dependencies": ["..."], '
            '"risks": ["..."], "blockers": ["..."], "decisions": ["..."], '
            '"phases": [{"name": "...", "objective": "...", '
            '"requirements": ["..."], "instructions": "...", '
            '"dependencies": ["phase-1"], "expected_outcomes": ["..."], '
            '"completion_criteria": ["..."], "testing": ["..."]}]}',
            "Use phase ids phase-1, phase-2, ... in `dependencies` (earlier phases only). "
            "Each phase must be independently executable by a coding agent and must state "
            "how completion is proven.",
            correction.strip(),
        )
        if part.strip()
    )


def phase_prompt_request(
    task: str,
    plan_summary: str,
    phase: dict[str, Any],
    phases: list[dict[str, Any]],
    previous_results: str,
    project_context: str,
    decisions: list[str],
    known_errors: list[str],
    failure_context: str = "",
) -> str:
    requirements = "\n".join(f"- {item}" for item in phase.get("requirements") or [])
    criteria = "\n".join(f"- {item}" for item in phase.get("completion_criteria") or [])
    testing = "\n".join(f"- {item}" for item in phase.get("testing") or [])
    outcomes = "\n".join(f"- {item}" for item in phase.get("expected_outcomes") or [])
    dependencies = ", ".join(phase.get("dependencies") or []) or "none"
    decision_text = "\n".join(f"- {item}" for item in decisions[-12:]) or "- none recorded"
    error_text = "\n".join(f"- {item}" for item in known_errors[-12:]) or "- none recorded"
    remaining = [
        f"{item.get('id')}: {item.get('name')} ({item.get('status')})"
        for item in phases
        if item.get("id") != phase.get("id")
    ]
    return "\n\n".join(
        part
        for part in (
            "## Original user request",
            task.strip(),
            "## Development plan summary",
            plan_summary.strip(),
            "## All phases",
            "\n".join(remaining) or "(this is the only phase)",
            "## Current phase",
            f"ID: {phase.get('id')}\nName: {phase.get('name')}",
            f"Objective: {phase.get('objective')}",
            f"Depends on: {dependencies}",
            "### Requirements",
            requirements or "- none listed",
            "### Expected outcomes",
            outcomes or "- none listed",
            "### Completion criteria",
            criteria or "- none listed",
            "### Testing requirements",
            testing or "- none listed",
            "### Planner instructions",
            str(phase.get("instructions") or ""),
            "## Previous phase results",
            previous_results.strip() or "(no earlier phase has run)",
            "## Project context",
            project_context.strip() or "(no project attached)",
            "## Implementation decisions so far",
            decision_text,
            "## Known errors and unresolved issues",
            error_text,
            "## Retry context",
            failure_context.strip(),
            "## Write the execution prompt",
            "Produce a self-contained instruction for a coding agent that implements only "
            "this phase. Explain what to implement, how it must work, which requirements are "
            "mandatory, what existing behaviour must be preserved, the files/components that "
            "may change, what must not be changed, how to validate the work, and exactly what "
            "to return afterwards. Return JSON only: "
            '{"prompt": "the full agent prompt", "files_in_scope": ["..."], '
            '"must_not_change": ["..."], "validation_steps": ["..."]}',
        )
        if part.strip()
    )


def execution_request(
    phase_prompt: str,
    phase: dict[str, Any],
    files: dict[str, str],
    observed_state: str,
    failure_context: str = "",
) -> str:
    file_block = "\n\n".join(
        f"--- FILE: {path} ---\n{content}" for path, content in files.items()
    ) or "(no file content supplied; only create new files)"
    return "\n\n".join(
        part
        for part in (
            "## Phase",
            f"{phase.get('id')} · {phase.get('name')}",
            "## Execution prompt",
            phase_prompt.strip(),
            "## Current file contents",
            file_block,
            "## Observed project state",
            observed_state.strip() or "(no summary available)",
            "## Previous attempt failed",
            failure_context.strip(),
            "## Output schema (JSON object)",
            '{"status": "completed" | "failed" | "partial", '
            '"summary": "what you implemented", '
            '"changes": [{"op": "create" | "update" | "delete" | "patch", '
            '"path": "relative/path.ext", "content": "full file text", '
            '"edits": [{"search": "exact text", "replace": "new text"}]}], '
            '"commands": ["commands you recommend the user run"], '
            '"tests": [{"name": "...", "result": "...", "passed": true}], '
            '"errors": ["..."], "unresolved": ["..."], "remaining": ["..."], '
            '"decisions": ["..."]}',
            "Rules: use `create` only for new files, `update` with the complete new file "
            "content, `patch` with unique search/replace edits, `delete` only for files this "
            "phase removes. Paths are relative to the project root. Never touch .env, "
            "credentials, keys or dependency folders. Do not claim a change you did not "
            "include. If the phase cannot be implemented with the supplied files, return "
            'status "failed" and explain why.',
        )
        if part.strip()
    )


def verification_request(
    phase: dict[str, Any],
    result: dict[str, Any],
    evidence: dict[str, Any],
) -> str:
    return "\n\n".join(
        (
            "## Phase under verification",
            f"{phase.get('id')} · {phase.get('name')}\nObjective: {phase.get('objective')}\n"
            "Completion criteria:\n"
            + ("\n".join(f"- {item}" for item in phase.get("completion_criteria") or []) or "- none"),
            "## What the agent reported",
            str(result)[:12000],
            "## Evidence observed by RepoPilot",
            str(evidence)[:20000],
            "## Decide",
            "Report whether the phase is actually complete, whether its requirements were "
            "followed, whether the expected changes exist, whether the tests that ran passed, "
            "and whether unresolved errors block the next phase. Trust the evidence over the "
            "claim. Return JSON only: "
            '{"phase_completed": true, "requirements_followed": true, '
            '"changes_confirmed": ["..."], "changes_missing": ["..."], '
            '"tests_passed": true, "unresolved_errors": ["..."], '
            '"can_continue": true, "reason": "...", '
            '"plan_adjustments": ["changes to future phases, if any"]}',
        )
    )


def final_verification_request(
    task: str,
    plan_summary: str,
    phases: list[dict[str, Any]],
    evidence: dict[str, Any],
) -> str:
    completed = [
        {"id": item.get("id"), "name": item.get("name"), "status": item.get("status")}
        for item in phases
    ]
    return "\n\n".join(
        (
            "## Original user request",
            task.strip(),
            "## Plan summary",
            plan_summary.strip(),
            "## Phase results",
            str(completed)[:8000],
            "## Final evidence",
            str(evidence)[:20000],
            "## Task",
            "Judge the finished build against the original request, not against the phase "
            "list alone. Identify incomplete requirements, integration gaps and any errors "
            "introduced. Return JSON only: "
            '{"status": "completed" | "completed_with_issues" | "partially_completed" | '
            '"failed", "summary": "...", "incomplete_requirements": ["..."], '
            '"integration_notes": ["..."], "errors": ["..."], '
            '"recommendations": ["..."]}',
        )
    )


def phase_report_request(
    phase: dict[str, Any],
    result: dict[str, Any],
    verification: dict[str, Any],
    files: dict[str, Any],
    tests: dict[str, Any],
) -> str:
    return "\n\n".join(
        (
            "## Phase",
            f"{phase.get('id')} · {phase.get('name')}\nObjective: {phase.get('objective')}",
            "## Agent result",
            str(result)[:8000],
            "## Verification",
            str(verification)[:6000],
            "## File changes applied",
            str(files)[:4000],
            "## Tests",
            str(tests)[:4000],
            "Write a compact Markdown phase report with these sections: Phase objective, "
            "Work completed, Files created or modified, Problems encountered, Tests performed, "
            "Results, Remaining work. Report only what the evidence supports. Return JSON only: "
            '{"markdown": "..."}',
        )
    )


def final_report_request(
    task: str,
    plan_summary: str,
    phases: list[dict[str, Any]],
    history: list[dict[str, Any]],
    files: dict[str, Any],
    tests: dict[str, Any],
    status: str,
) -> str:
    return "\n\n".join(
        (
            "## Original user request",
            task.strip(),
            "## Development plan",
            plan_summary.strip(),
            "## Phases",
            str(
                [
                    {
                        "id": item.get("id"),
                        "name": item.get("name"),
                        "status": item.get("status"),
                        "attempts": item.get("attempts"),
                    }
                    for item in phases
                ]
            )[:6000],
            "## Execution history",
            str(history)[-16000:],
            "## Files created and modified",
            str(files)[:6000],
            "## Tests",
            str(tests)[:4000],
            "## Verified build status",
            status,
            "Write the final Markdown build report with: Original request, Development plan, "
            "Completed phases, Files created and modified, Important implementation decisions, "
            "Tests and results, Errors and unresolved issues, Final project status. Do not "
            "inflate the result: the verified status is authoritative. Return JSON only: "
            '{"markdown": "..."}',
        )
    )
