"""Code review engine.

Two independent sources are used:

* deterministic static checks (always available, no API key required)
* an optional model review grounded in selected file excerpts

Findings are never presented as confirmed unless the static rule or the model's
evidence supports it. Model findings that reference files outside the supplied
context are dropped rather than trusted.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any

from .defaults import compose_system_prompt
from .projects.context import ContextEngine
from .projects.scanner import ProjectScanError, read_project_file
from .providers.base import ProviderAdapter, ProviderError

SEVERITIES = ("critical", "high", "medium", "low", "info")
CATEGORIES = (
    "code_quality",
    "bugs",
    "logic",
    "performance",
    "security",
    "architecture",
    "dependencies",
    "maintainability",
    "error_handling",
    "best_practices",
)

CATEGORY_LABELS = {
    "code_quality": "Code Quality",
    "bugs": "Bugs and Errors",
    "logic": "Logic Issues",
    "performance": "Performance",
    "security": "Security",
    "architecture": "Architecture",
    "dependencies": "Dependencies",
    "maintainability": "Maintainability",
    "error_handling": "Error Handling",
    "best_practices": "Best Practices",
}


def _redact(text: str) -> str:
    text = re.sub(
        r"(?i)(api[_-]?key|secret|token|password|passwd|authorization)\s*[:=]\s*['\"][^'\"]{6,}['\"]",
        r"\1 = '[redacted]'",
        text,
    )
    text = re.sub(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*", "[redacted private key]", text, flags=re.S)
    return text[:500]


STATIC_RULES: list[dict[str, Any]] = [
    {
        "id": "py-eval",
        "pattern": r"\beval\s*\(",
        "severity": "critical",
        "category": "security",
        "title": "Use of eval() can execute arbitrary code",
        "explanation": "eval() executes a string as Python code. If any part of that string is influenced by a user, request or file, an attacker can run arbitrary code.",
        "impact": "Remote code execution, data theft, or full process compromise.",
        "suggestion": "Replace eval() with an explicit parser, a lookup table, or ast.literal_eval() for literal data only.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-exec",
        "pattern": r"\bexec\s*\(",
        "severity": "high",
        "category": "security",
        "title": "Use of exec() executes dynamic code",
        "explanation": "exec() runs arbitrary Python statements. Treat it as a code-execution primitive, not a normal function call.",
        "impact": "Arbitrary code execution if the input is not fully trusted.",
        "suggestion": "Remove exec() or replace it with a constrained data-driven design.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-shell-true",
        "pattern": r"subprocess\.(?:run|Popen|call|check_output|check_call)\s*\([^)]*shell\s*=\s*True",
        "severity": "critical",
        "category": "security",
        "title": "Subprocess runs through a shell",
        "explanation": "shell=True passes a command string to the operating system shell. Arguments containing shell metacharacters can become new commands.",
        "impact": "Command injection when any part of the command is user-controlled.",
        "suggestion": "Pass an argument list and leave shell=False. Validate or allow-list values that must be dynamic.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-os-system",
        "pattern": r"\bos\.system\s*\(",
        "severity": "high",
        "category": "security",
        "title": "os.system() invokes the shell",
        "explanation": "os.system() runs a command through the platform shell and does not separate arguments from shell syntax.",
        "impact": "Command injection and platform-dependent behavior.",
        "suggestion": "Use subprocess.run([...], shell=False) with an explicit argument list.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-pickle",
        "pattern": r"\bpickle\.loads?\s*\(",
        "severity": "high",
        "category": "security",
        "title": "Unsafe pickle deserialization",
        "explanation": "Pickle can execute code while loading data. It is not safe for untrusted input, even when the payload looks like a simple object.",
        "impact": "Code execution or data tampering from a malicious payload.",
        "suggestion": "Use JSON or another data-only format for untrusted input. If pickle is unavoidable, verify authenticity and isolate the parser.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-yaml-load",
        "pattern": r"\byaml\.load\s*\((?![^)]*SafeLoader)",
        "severity": "high",
        "category": "security",
        "title": "YAML loaded without SafeLoader",
        "explanation": "yaml.load() can construct arbitrary Python objects when the loader is not restricted.",
        "impact": "Code execution from a malicious YAML document.",
        "suggestion": "Use yaml.safe_load() or pass Loader=yaml.SafeLoader.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-bare-except",
        "pattern": r"^\s*except\s*:\s*$",
        "severity": "medium",
        "category": "error_handling",
        "title": "Bare except catches every exception",
        "explanation": "A bare except also catches KeyboardInterrupt and SystemExit, and hides programming errors that should be visible.",
        "impact": "Failures become silent, making debugging and shutdown behavior unreliable.",
        "suggestion": "Catch the specific exception types you can handle, and log or re-raise the rest.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-except-pass",
        "pattern": r"except\s+(?:Exception|BaseException)\s*:\s*pass",
        "severity": "medium",
        "category": "error_handling",
        "title": "Exception is swallowed with pass",
        "explanation": "The handler discards the exception without logging, returning a fallback, or re-raising it.",
        "impact": "Operational failures and data corruption can go unnoticed.",
        "suggestion": "Log the exception, return an explicit fallback, or re-raise it.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-none-compare",
        "pattern": r"==\s*None|!=\s*None",
        "severity": "low",
        "category": "code_quality",
        "title": "Comparison to None uses equality",
        "explanation": "The identity operators 'is' and 'is not' express a None check and avoid invoking custom equality methods.",
        "impact": "Mostly readability; custom __eq__ implementations can produce surprising results.",
        "suggestion": "Use 'is None' and 'is not None'.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-verify-false",
        "pattern": r"verify\s*=\s*False",
        "severity": "high",
        "category": "security",
        "title": "TLS certificate verification is disabled",
        "explanation": "verify=False accepts any certificate, so a network attacker can impersonate the server.",
        "impact": "Credential theft and man-in-the-middle modification of responses.",
        "suggestion": "Remove verify=False. If a private CA is needed, pass its CA bundle explicitly.",
        "languages": {"Python"},
        "confidence": "confirmed",
    },
    {
        "id": "py-debug-true",
        "pattern": r"\bdebug\s*=\s*True",
        "severity": "medium",
        "category": "security",
        "title": "Debug mode is enabled in code",
        "explanation": "Debug mode can expose stack traces, interactive debuggers, or internal configuration depending on the framework.",
        "impact": "Information disclosure and, for some frameworks, remote code execution through the debugger.",
        "suggestion": "Drive debug mode from a development-only environment setting and keep it off by default.",
        "languages": {"Python"},
        "confidence": "possible",
    },
    {
        "id": "py-hardcoded-secret",
        "pattern": r"(?i)(api[_-]?key|secret|token|password|passwd)\s*=\s*['\"][^'\"]{8,}['\"]",
        "severity": "critical",
        "category": "security",
        "title": "Possible hardcoded credential",
        "explanation": "A secret-looking value is embedded directly in source. Secrets in source are copied into history, logs, and builds.",
        "impact": "Credential compromise if the repository or artifact is exposed.",
        "suggestion": "Move the value to an OS keychain or environment variable, rotate it, and keep it out of source control.",
        "languages": {"Python", "JavaScript", "TypeScript", "Java", "C#", "Go", "Rust", "Ruby", "PHP"},
        "confidence": "confirmed",
        "redact": True,
    },
    {
        "id": "js-eval",
        "pattern": r"\beval\s*\(",
        "severity": "critical",
        "category": "security",
        "title": "Use of eval() can execute arbitrary JavaScript",
        "explanation": "eval() interprets a string as code. Dynamic input turns it into a code-execution sink.",
        "impact": "Cross-site scripting or arbitrary code execution in the page or server process.",
        "suggestion": "Remove eval(). Use JSON.parse() for data and explicit dispatch for behavior.",
        "languages": {"JavaScript", "TypeScript"},
        "confidence": "confirmed",
    },
    {
        "id": "js-child-exec",
        "pattern": r"child_process\.(?:exec|execSync)\s*\(",
        "severity": "high",
        "category": "security",
        "title": "Child process command uses a shell",
        "explanation": "exec() and execSync() run a command string through a shell, which is vulnerable to command injection.",
        "impact": "Command injection when arguments are influenced by users or files.",
        "suggestion": "Use execFile() or spawn() with an argument array and shell disabled.",
        "languages": {"JavaScript", "TypeScript"},
        "confidence": "confirmed",
    },
    {
        "id": "js-dangerous-html",
        "pattern": r"dangerouslySetInnerHTML",
        "severity": "high",
        "category": "security",
        "title": "Raw HTML is injected into React",
        "explanation": "dangerouslySetInnerHTML bypasses React's escaping. Any untrusted value can inject markup and scripts.",
        "impact": "Cross-site scripting and session compromise.",
        "suggestion": "Render text normally or sanitize with a maintained allow-list sanitizer before using this escape hatch.",
        "languages": {"JavaScript", "TypeScript"},
        "confidence": "confirmed",
    },
    {
        "id": "js-inner-html",
        "pattern": r"\.innerHTML\s*=",
        "severity": "medium",
        "category": "security",
        "title": "innerHTML assignment can introduce XSS",
        "explanation": "Assigning user-influenced content to innerHTML parses it as HTML rather than text.",
        "impact": "Cross-site scripting if the value is not sanitized.",
        "suggestion": "Use textContent for text, or sanitize with a maintained allow-list sanitizer.",
        "languages": {"JavaScript", "TypeScript"},
        "confidence": "possible",
    },
    {
        "id": "js-token-storage",
        "pattern": r"localStorage\.setItem\s*\([^)]*(?:token|secret|api[_-]?key)",
        "severity": "high",
        "category": "security",
        "title": "Sensitive value stored in localStorage",
        "explanation": "localStorage is readable by any script in the origin, so an XSS bug becomes a token theft bug.",
        "impact": "Session or credential theft after a script injection.",
        "suggestion": "Keep long-lived secrets out of browser storage. Prefer an HttpOnly, Secure cookie or a server-side secret store.",
        "languages": {"JavaScript", "TypeScript"},
        "confidence": "confirmed",
    },
    {
        "id": "private-key",
        "pattern": r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        "severity": "critical",
        "category": "security",
        "title": "Private key material is present in a source file",
        "explanation": "A private key is embedded in the repository. Anyone with the file can impersonate the key owner.",
        "impact": "Full compromise of the associated identity or service.",
        "suggestion": "Remove the key, rotate it, and load the replacement from a secret store at runtime.",
        "languages": {"*"},
        "confidence": "confirmed",
        "redact": True,
    },
    {
        "id": "todo",
        "pattern": r"(?:#|//|/\*|\*|<!--)\s*(?:TODO|FIXME|XXX)\b",
        "severity": "info",
        "category": "maintainability",
        "title": "Unresolved TODO/FIXME marker",
        "explanation": "The code records an unfinished or known-problem area.",
        "impact": "Low by itself, but unresolved markers often hide correctness or maintenance gaps.",
        "suggestion": "Resolve the item, or convert it into a tracked issue with a clear owner and acceptance criteria.",
        "languages": {"*"},
        "confidence": "possible",
    },
]


def _line_for(text: str, position: int) -> tuple[int, str]:
    line_number = text.count("\n", 0, position) + 1
    lines = text.splitlines()
    line = lines[line_number - 1].strip() if 0 <= line_number - 1 < len(lines) else ""
    return line_number, line


def _in_string_or_comment(text: str, position: int) -> bool:
    """Return True when ``position`` is inside a string literal or comment.

    A lightweight scanner is enough here. It prevents the static rules from
    flagging their own pattern definitions (for example the text ``eval(`` in
    a regex string) while still allowing rules that intentionally inspect
    string contents, such as hardcoded-secret and private-key detection.
    """

    state = "normal"
    index = 0
    limit = min(max(position, 0), len(text))
    while index < limit:
        char = text[index]
        next_char = text[index + 1] if index + 1 < len(text) else ""
        if state == "normal":
            if char == "#":
                state = "line_comment"
                index += 1
                continue
            if char == "/" and next_char == "/":
                state = "line_comment"
                index += 2
                continue
            if char == "/" and next_char == "*":
                state = "block_comment"
                index += 2
                continue
            if char in {"'", '"'}:
                if text[index : index + 3] == char * 3:
                    state = "triple_single" if char == "'" else "triple_double"
                    index += 3
                    continue
                state = "single" if char == "'" else "double"
                index += 1
                continue
            if char == "`":
                state = "template"
                index += 1
                continue
            index += 1
            continue
        if state == "line_comment":
            if char in "\r\n":
                state = "normal"
            index += 1
            continue
        if state == "block_comment":
            if char == "*" and next_char == "/":
                state = "normal"
                index += 2
                continue
            index += 1
            continue
        if state in {"single", "double", "template"}:
            if char == "\\":
                index += 2
                continue
            if (state == "single" and char == "'") or (state == "double" and char == '"') or (
                state == "template" and char == "`"
            ):
                state = "normal"
            index += 1
            continue
        if state in {"triple_single", "triple_double"}:
            marker = "'''" if state == "triple_single" else '"""'
            if text[index : index + 3] == marker:
                state = "normal"
                index += 3
                continue
            index += 1
            continue
        index += 1
    return state != "normal"


def _should_skip_match(rule: dict[str, Any], text: str, position: int) -> bool:
    # These rules deliberately inspect literal values. Everything else should
    # ignore examples and patterns inside strings or comments.
    if rule.get("id") in {"private-key", "py-hardcoded-secret", "todo"}:
        return False
    return _in_string_or_comment(text, position)


def static_findings(project: dict[str, Any], max_files: int = 800) -> list[dict[str, Any]]:
    index = project.get("index") or {}
    files = [file for file in index.get("files") or [] if not file.get("binary") and not file.get("too_large")]
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    for file in files[:max_files]:
        language = file.get("language", "Other")
        try:
            content = read_project_file(project, file["path"], max_chars=250_000)["content"]
        except ProjectScanError:
            continue
        for rule in STATIC_RULES:
            languages = rule.get("languages") or {"*"}
            if "*" not in languages and language not in languages:
                continue
            try:
                matches = list(re.finditer(rule["pattern"], content, re.M))
            except re.error:
                continue
            for match in matches[:8]:
                if _should_skip_match(rule, content, match.start()):
                    continue
                line_number, line = _line_for(content, match.start())
                key = (file["path"], line_number, rule["id"])
                if key in seen:
                    continue
                seen.add(key)
                code = _redact(line) if rule.get("redact") else line[:500]
                findings.append(
                    {
                        "id": f"static-{len(findings) + 1}",
                        "title": rule["title"],
                        "severity": rule["severity"],
                        "category": rule["category"],
                        "file": file["path"],
                        "line": line_number,
                        "explanation": rule["explanation"],
                        "impact": rule["impact"],
                        "suggestion": rule["suggestion"],
                        "code": code,
                        "confidence": rule.get("confidence", "possible"),
                        "source": "static",
                        "rule": rule["id"],
                    }
                )
    return findings


def _normalize_severity(value: Any) -> str:
    lowered = str(value or "medium").strip().lower()
    aliases = {"informational": "info", "moderate": "medium", "warning": "medium", "error": "high"}
    lowered = aliases.get(lowered, lowered)
    return lowered if lowered in SEVERITIES else "medium"


def _normalize_category(value: Any) -> str:
    lowered = str(value or "best_practices").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "bug": "bugs",
        "error": "bugs",
        "errors": "bugs",
        "logic_issue": "logic",
        "performance_problem": "performance",
        "security_concern": "security",
        "dependency": "dependencies",
        "error_handling_issue": "error_handling",
        "best_practice": "best_practices",
        "quality": "code_quality",
    }
    lowered = aliases.get(lowered, lowered)
    return lowered if lowered in CATEGORIES else "best_practices"


def _extract_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start : end + 1])
        return value if isinstance(value, dict) else None
    except ValueError:
        return None


async def model_review(
    project: dict[str, Any],
    model_config: dict[str, Any] | None,
    adapter: ProviderAdapter,
    categories: list[str],
    max_files: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    context = ContextEngine().select_for_review(project, categories, max_files=max_files)
    allowed_paths = {item["path"] for item in context["files"]}
    category_text = ", ".join(CATEGORY_LABELS.get(item, item) for item in categories) if categories else "all review categories"
    prompt = f"""Perform a code review of the supplied project context.

Categories to emphasize: {category_text}

Return ONLY valid JSON (no markdown fence, no prose outside it) with this exact shape:
{{
  "summary": "short overall assessment",
  "findings": [
    {{
      "title": "short issue title",
      "severity": "critical|high|medium|low|info",
      "category": "code_quality|bugs|logic|performance|security|architecture|dependencies|maintainability|error_handling|best_practices",
      "file": "exact path from the context",
      "line": 1,
      "explanation": "what the code does and why it is a problem",
      "impact": "why it matters",
      "suggestion": "concrete fix",
      "code": "suggested corrected snippet, or empty string",
      "confidence": "confirmed|possible"
    }}
  ]
}}

Rules:
- Only reference paths that appear in the supplied context.
- Do not invent line numbers. Use 0 when the exact line is unknown.
- Use "confirmed" only when the supplied code proves the issue; otherwise use "possible".
- Do not report test results. You did not run tests.
- If you see a secret, redact it in your finding and warn the user.
- Keep the findings focused and actionable. Do not pad the list.

PROJECT CONTEXT:
{context['text']}
"""
    system = compose_system_prompt("research") + "\n\nYou are now producing a structured code review JSON object."
    response = ""
    try:
        async for chunk in adapter.stream_chat(
            model=str((model_config or {}).get("model") or ""),
            messages=[{"role": "user", "content": prompt}],
            system=system,
            temperature=0.1,
            max_tokens=4096,
        ):
            if chunk.type == "delta":
                response += chunk.text
    except ProviderError as exc:
        return [], {"model_used": False, "model_error": exc.message, "context_files": context["files"]}
    except Exception as exc:  # pragma: no cover - defensive
        return [], {"model_used": False, "model_error": f"Model review failed: {exc}", "context_files": context["files"]}

    payload = _extract_json(response)
    if not payload:
        return [], {
            "model_used": False,
            "model_error": "The model response was not valid JSON, so only static findings are shown.",
            "context_files": context["files"],
        }
    raw_findings = payload.get("findings")
    if not isinstance(raw_findings, list):
        raw_findings = []
    findings: list[dict[str, Any]] = []
    dropped = 0
    for item in raw_findings[:100]:
        if not isinstance(item, dict):
            continue
        file = str(item.get("file") or "").replace("\\", "/").lstrip("/")
        if file not in allowed_paths:
            dropped += 1
            continue
        line = item.get("line")
        try:
            line_number = max(0, int(line))
        except (TypeError, ValueError):
            line_number = 0
        findings.append(
            {
                "id": f"model-{len(findings) + 1}",
                "title": str(item.get("title") or "Model finding")[:300],
                "severity": _normalize_severity(item.get("severity")),
                "category": _normalize_category(item.get("category")),
                "file": file,
                "line": line_number,
                "explanation": str(item.get("explanation") or "")[:4000],
                "impact": str(item.get("impact") or "")[:2000],
                "suggestion": str(item.get("suggestion") or "")[:3000],
                "code": str(item.get("code") or "")[:4000],
                "confidence": "confirmed" if str(item.get("confidence")).lower() == "confirmed" else "possible",
                "source": "model",
                "rule": "",
            }
        )
    return findings, {
        "model_used": True,
        "model_error": None,
        "model_summary": str(payload.get("summary") or "")[:4000],
        "context_files": context["files"],
        "dropped_unknown_paths": dropped,
    }


def build_report(
    project: dict[str, Any],
    model_config: dict[str, Any] | None,
    findings: list[dict[str, Any]],
    categories: list[str],
    model_meta: dict[str, Any],
    summary: str = "",
) -> dict[str, Any]:
    counts = {severity: 0 for severity in SEVERITIES}
    by_category = {category: 0 for category in CATEGORIES}
    for finding in findings:
        counts[finding["severity"]] = counts.get(finding["severity"], 0) + 1
        by_category[finding["category"]] = by_category.get(finding["category"], 0) + 1
    return {
        "project_id": project.get("id"),
        "project_name": project.get("name"),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_info": {
            "provider": (model_config or {}).get("provider_name"),
            "model": (model_config or {}).get("model"),
        },
        "categories": categories or list(CATEGORIES),
        "summary": summary
        or model_meta.get("model_summary")
        or ("Static analysis completed. Connect a provider to add model-assisted review." if not model_meta.get("model_used") else "Review completed."),
        "counts": counts,
        "by_category": by_category,
        "findings": findings,
        "model_used": bool(model_meta.get("model_used")),
        "model_error": model_meta.get("model_error"),
        "static_analysis": True,
        "context_files": model_meta.get("context_files", []),
        "dropped_unknown_paths": model_meta.get("dropped_unknown_paths", 0),
    }


async def run_review(
    project: dict[str, Any],
    model_config: dict[str, Any] | None,
    adapter: ProviderAdapter | None,
    categories: list[str],
    max_files: int = 40,
) -> dict[str, Any]:
    static = await asyncio.to_thread(static_findings, project)
    model_findings: list[dict[str, Any]] = []
    model_meta: dict[str, Any] = {
        "model_used": False,
        "model_error": None,
        "context_files": [],
    }
    if adapter and model_config and model_config.get("model"):
        model_findings, model_meta = await model_review(
            project, model_config, adapter, categories, max_files
        )
    combined: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    for finding in static + model_findings:
        key = (finding["file"], finding["line"], finding["title"].strip().lower())
        if key in seen:
            continue
        seen.add(key)
        combined.append(finding)
    combined.sort(
        key=lambda item: (
            SEVERITIES.index(item["severity"]) if item["severity"] in SEVERITIES else 99,
            item["file"],
            item["line"],
        )
    )
    for index, finding in enumerate(combined, start=1):
        finding["id"] = f"finding-{index}"
    return build_report(project, model_config, combined, categories, model_meta)
