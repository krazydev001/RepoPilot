"""Pure presentation logic for a build session.

Everything here maps real build-engine state and events onto the short strings
and control states the interface shows.  It imports no Qt symbols so the same
mapping can be unit-tested without a display, and so the Build page, the chat
transcript process block and the worker watchdog all describe a session the
same way.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from repopilot.build_plan import (
    BLOCKED,
    COMPLETED,
    FAILED,
    PENDING,
    RUNNING,
    SKIPPED,
    STATUS_LABELS,
    progress,
)

# Sessions in these states are expected to have a live worker driving them.
ACTIVE_STATUSES = (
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
)

# These states are final: the UI must never show a spinner for them.
FINAL_STATUSES = (
    "completed",
    "completed_with_issues",
    "partially_completed",
    "failed",
    "paused",
    "stopped",
    "blocked",
)

# A running session whose state has not changed for this long, with no worker
# attached, is stale: the worker died without writing a final status.
STALE_AFTER_SECONDS = 120

PHASE_LABELS = {
    PENDING: "queued",
    RUNNING: "running",
    COMPLETED: "done",
    FAILED: "failed",
    BLOCKED: "blocked",
    SKIPPED: "skipped",
}


def status_label(status: str) -> str:
    key = str(status or "").strip().lower()
    if not key:
        return "Ready to plan"
    return STATUS_LABELS.get(key, key.replace("_", " ").title())


def is_active(session: dict[str, Any] | None) -> bool:
    return str((session or {}).get("status") or "") in ACTIVE_STATUSES


def is_final(session: dict[str, Any] | None) -> bool:
    return str((session or {}).get("status") or "") in FINAL_STATUSES


def tone(session: dict[str, Any] | None) -> str:
    """Return a semantic state name understood by :func:`ui.theme.state_color`."""

    status = str((session or {}).get("status") or "").strip().lower()
    if status in {"completed", "completed_with_issues"}:
        return "completed"
    if status == "partially_completed":
        return "warning"
    if status in {"failed"}:
        return "failed"
    if status == "blocked":
        return "blocked"
    if status in {"paused", "stopped"}:
        return "paused"
    if status in {
        "queued",
        "initializing",
        "analyzing",
        "planning",
        "executing",
        "verifying",
        "completing",
    }:
        return "processing"
    if status in {"waiting", "retrying", "recovering"}:
        return "processing"
    if status == "running":
        return "running"
    return "idle"


def headline(session: dict[str, Any] | None, running: bool = False) -> str:
    """The one-line title of a build process block."""

    if not session:
        return "Build" if running else "Build not started"
    status = str(session.get("status") or "")
    label = status_label(status)
    if running or status in ACTIVE_STATUSES:
        return f"Build {label.lower()}"
    if status in {"paused", "stopped"}:
        return f"Build {label.lower()}"
    return f"Build {label.lower()}"


def phases(session: dict[str, Any] | None) -> list[dict[str, Any]]:
    return list(((session or {}).get("plan") or {}).get("phases") or [])


def active_phase(session: dict[str, Any] | None) -> dict[str, Any] | None:
    items = phases(session)
    current = str((session or {}).get("current_phase") or "")
    match = next((phase for phase in items if str(phase.get("id")) == current), None)
    if match is not None:
        return match
    return next(
        (phase for phase in items if phase.get("status") in {RUNNING, FAILED, BLOCKED}),
        None,
    )


def progress_summary(session: dict[str, Any] | None) -> dict[str, Any]:
    """Counts and a short sentence built only from stored phase statuses."""

    items = phases(session)
    counts = progress(items)
    current = active_phase(session)
    failed = counts["counts"].get(FAILED, 0) + counts["counts"].get(BLOCKED, 0)
    if not items:
        line = "No plan yet."
    else:
        line = f"{counts['finished']} of {counts['total']} phases done · {counts['percent']}%"
        if failed:
            line += f" · {failed} failed/blocked"
    return {
        **counts,
        "failed": failed,
        "current": current,
        "current_index": int((current or {}).get("index") or 0),
        "current_name": str((current or {}).get("name") or ""),
        "attempt": int((current or {}).get("attempts") or 0),
        "line": line,
    }


def progress_line(session: dict[str, Any] | None) -> str:
    summary = progress_summary(session)
    parts = [summary["line"]]
    if summary["current_name"]:
        parts.append(f"Phase {summary['current_index']} · {summary['current_name']}")
    if summary["attempt"]:
        parts.append(f"attempt {summary['attempt']}")
    status = str((session or {}).get("status") or "")
    if status in ACTIVE_STATUSES and not summary["current_name"]:
        parts.append(status_label(status))
    return " · ".join(part for part in parts if part)


def phase_entries(session: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Compact phase rows for the inline process block."""

    entries: list[dict[str, Any]] = []
    for phase in phases(session):
        state = str(phase.get("status") or PENDING)
        entries.append(
            {
                "id": str(phase.get("id") or ""),
                "index": int(phase.get("index") or 0),
                "name": str(phase.get("name") or ""),
                "status": state,
                "label": PHASE_LABELS.get(state, state),
                "attempt": int(phase.get("attempts") or 0),
                "current": state == RUNNING,
            }
        )
    return entries


def controls_state(session: dict[str, Any] | None, running: bool) -> dict[str, bool]:
    """Which controls are safe to enable for the current real state."""

    status = str((session or {}).get("status") or "")
    items = phases(session)
    has_failed = any(
        phase.get("status") in {FAILED, BLOCKED} for phase in items
    )
    has_session = bool(session)
    return {
        "pause": bool(running) and status in ACTIVE_STATUSES,
        "resume": has_session
        and not running
        and (status in {"paused", "stopped", "failed", "blocked"} or is_stale(session)),
        "stop": bool(running),
        "retry": has_session and not running and has_failed,
        "details": has_session and bool(items),
        "open": has_session,
    }


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def clock(value: Any) -> str:
    parsed = _parse_time(value)
    return parsed.astimezone().strftime("%H:%M") if parsed else ""


def is_stale(
    session: dict[str, Any] | None,
    now: datetime | None = None,
    threshold: int = STALE_AFTER_SECONDS,
) -> bool:
    """A running/planning session with no recent state change has no worker."""

    if not session or not is_active(session):
        return False
    stamp = _parse_time(session.get("updated_at")) or _parse_time(session.get("created_at"))
    if stamp is None:
        return True
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return (current - stamp).total_seconds() > max(1, int(threshold))


def stale_message(session: dict[str, Any] | None) -> str:
    if not session:
        return ""
    phase = active_phase(session)
    where = f" during phase {phase.get('index')}" if phase else ""
    return (
        f"The build stopped responding{where}: no worker is running and its state has not "
        "changed. Use Resume to continue from the last verified checkpoint, or Stop to close it."
    )


def session_note(session: dict[str, Any] | None, running: bool) -> str:
    """A short, honest explanation shown above the controls."""

    if not session:
        return "Start a build to plan, execute and verify the task."
    status = str(session.get("status") or "")
    if running and status in ACTIVE_STATUSES:
        return "Live build events stream here."
    if is_stale(session):
        return stale_message(session)
    if status in {"paused", "stopped"}:
        return "Resume continues from the last verified checkpoint."
    if status in {"failed", "blocked"}:
        return "Retry re-runs the failed or blocked phase with the stored plan."
    if status in {"completed", "completed_with_issues", "partially_completed"}:
        verdict = session.get("verification") or {}
        return str(verdict.get("summary") or f"Build {status_label(status).lower()}.")
    error = str(session.get("error") or "")
    return error[:300]


def _format_seconds(seconds: float) -> str:
    value = max(0, int(round(seconds)))
    if value < 60:
        return f"{value}s"
    minutes, rest = divmod(value, 60)
    return f"{minutes}m {rest:02d}s" if rest else f"{minutes}m"


def event_entry(
    kind: str, data: dict[str, Any] | None = None, at: Any = ""
) -> dict[str, str] | None:
    """Map one engine event to a log line, or ``None`` when it has no display."""

    payload = dict(data or {})
    level = "info"
    if kind == "status":
        status = str(payload.get("status") or "")
        text = f"Status: {status_label(status)}"
        if payload.get("detail"):
            text += f" · {payload['detail']}"
        if status == "failed":
            level = "error"
        elif status in {"completed", "completed_with_issues"}:
            level = "success"
        elif status in {"paused", "stopped"}:
            level = "warn"
    elif kind == "plan":
        count = int(payload.get("phase_count") or len(payload.get("phases") or []))
        text = f"Plan ready · {count} phase{'s' if count != 1 else ''}"
        warnings = list(payload.get("warnings") or [])
        if warnings:
            text += f" · {len(warnings)} warning{'s' if len(warnings) != 1 else ''}"
            level = "warn"
    elif kind == "phase":
        index = payload.get("index") or "?"
        total = payload.get("total") or "?"
        status = str(payload.get("status") or "")
        text = f"Phase {index}/{total} · {payload.get('name') or ''} — {status or 'updated'}"
        if payload.get("attempt"):
            text += f" (attempt {payload['attempt']})"
        if status == COMPLETED:
            level = "success"
        elif status in {FAILED, BLOCKED}:
            level = "error"
    elif kind == "progress":
        text = (
            f"Progress {payload.get('finished', 0)}/{payload.get('total', 0)} "
            f"({payload.get('percent', 0)}%)"
        )
    elif kind == "prompt":
        text = f"Execution prompt ready for {payload.get('phase_id') or 'the phase'}"
        if payload.get("attempt"):
            text += f" (attempt {payload['attempt']})"
    elif kind == "agent":
        text = f"Agent {payload.get('name') or 'unknown'} · {payload.get('status') or 'unknown'}"
        if payload.get("message"):
            text += f" · {payload['message']}"
    elif kind == "activity":
        text = str(payload.get("message") or payload.get("action") or "Agent activity")
        paths = [
            str(path)
            for key in ("files", "created", "modified", "deleted")
            for path in (payload.get(key) or [])
            if str(path).strip()
        ]
        if paths:
            text += " · " + ", ".join(dict.fromkeys(paths))
        if payload.get("tool"):
            text += f" · tool {payload['tool']}"
        if payload.get("status") == "completed":
            level = "success"
        elif payload.get("status") in {"error", "blocked", "failed"}:
            level = "error"
        elif payload.get("status") in {"retrying", "recovering"} or payload.get("action") == "retrying":
            level = "warn"
    elif kind == "log":
        text = str(payload.get("message") or "")
        level = str(payload.get("level") or "info")
        if level in {"warn", "warning"}:
            level = "warn"
        elif level not in {"error", "success"}:
            level = "info"
    elif kind == "files":
        created = payload.get("created") or []
        modified = payload.get("modified") or []
        deleted = payload.get("deleted") or []
        text = (
            f"Changes · {len(created)} created · {len(modified)} modified · "
            f"{len(deleted)} deleted"
        )
        details = [
            f"{action}: {', '.join(paths)}"
            for paths, action in ((created, "created"), (modified, "modified"), (deleted, "deleted"))
            if paths
        ]
        if details:
            text += " · " + " · ".join(details)
        if payload.get("rejected"):
            text += f" · rejected: {payload['rejected']}"
            level = "error"
    elif kind == "verification":
        prefix = "Final verification" if payload.get("final") else "Verification"
        reason = str(payload.get("reason") or "").strip()
        text = f"{prefix} · {'passed' if payload.get('ok') else 'not confirmed'}"
        if payload.get("status"):
            text += f" ({status_label(str(payload['status']))})"
        if reason:
            text += f" · {reason}"
        level = "success" if payload.get("ok") else "warn"
    elif kind == "report":
        text = f"{'Final' if payload.get('kind') == 'final' else 'Phase'} report ready"
        level = "success"
    elif kind == "error":
        text = str(payload.get("message") or "The build reported an error.")
        level = "error"
    elif kind == "done":
        status = str(payload.get("status") or "")
        text = f"Build finished · {status_label(status)}"
        summary = str(payload.get("summary") or "").strip()
        if summary:
            text += f" · {summary}"
        level = "error" if status == "failed" else "success"
    else:
        return None
    text = " ".join(text.split())
    if not text:
        return None
    stamp = _parse_time(at)
    return {
        "level": level,
        "text": text,
        "at": stamp.astimezone().strftime("%H:%M:%S") if stamp else "",
    }


def elapsed_label(session: dict[str, Any] | None, now: datetime | None = None) -> str:
    """Elapsed time from the session's own timestamps."""

    if not session:
        return ""
    start = _parse_time(session.get("created_at"))
    if start is None:
        return ""
    end = _parse_time(session.get("updated_at")) if is_final(session) else None
    current = end or now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return _format_seconds((current - start).total_seconds())


def activity_state(session: dict[str, Any] | None) -> dict[str, Any]:
    """Normalise persisted activity plus real phase counts for the UI."""

    activity = dict((session or {}).get("activity") or {})
    summary = progress_summary(session)
    counts = summary.get("counts") or {}
    activity_started = _parse_time(activity.get("started_at"))
    duration = ""
    if activity_started is not None:
        end = (
            _parse_time((session or {}).get("updated_at"))
            if is_final(session)
            else None
        ) or datetime.now(timezone.utc)
        duration = _format_seconds(max(0.0, (end - activity_started).total_seconds()))
    return {
        "task": str(activity.get("task") or (session or {}).get("task") or ""),
        "phase_id": str(activity.get("phase_id") or ""),
        "phase_name": str(activity.get("phase_name") or summary.get("current_name") or ""),
        "action": str(activity.get("action") or ""),
        "message": str(activity.get("message") or ""),
        "files": [str(item) for item in activity.get("files") or []],
        "tool": str(activity.get("tool") or ""),
        "status": str(activity.get("status") or ""),
        "retry": dict(activity.get("retry") or {}),
        "duration": duration,
        "completed": int(counts.get(COMPLETED, 0)),
        "pending": int(counts.get(PENDING, 0)),
        "failed": int(counts.get(FAILED, 0) + counts.get(BLOCKED, 0)),
        "total": int(summary.get("total") or 0),
        "current_index": int(summary.get("current_index") or 0),
    }
