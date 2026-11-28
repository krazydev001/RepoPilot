"""Context retrieval for chat and review requests.

The project tree and summary are always small. File bodies are selected by
relevance and clipped to a character budget. Nothing is sent just because it is
in the folder.
"""

from __future__ import annotations

import re
from typing import Any

from .scanner import ProjectScanError, read_project_file

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "this",
    "that",
    "from",
    "what",
    "why",
    "how",
    "does",
    "did",
    "can",
    "you",
    "please",
    "project",
    "code",
    "file",
    "files",
    "about",
    "into",
    "your",
    "have",
    "has",
    "are",
    "was",
    "were",
    "will",
    "would",
    "could",
    "should",
    "there",
    "their",
    "them",
    "then",
    "than",
    "when",
    "where",
    "which",
    "while",
    "explain",
    "review",
    "find",
    "show",
    "look",
    "help",
    "make",
    "give",
    "tell",
    "need",
    "want",
}

SOURCE_LANGUAGES = {
    "Python",
    "JavaScript",
    "TypeScript",
    "Java",
    "Kotlin",
    "C",
    "C++",
    "C#",
    "Rust",
    "Go",
    "Ruby",
    "PHP",
    "Swift",
    "Dart",
    "Vue",
    "Svelte",
    "HTML",
    "CSS",
    "SCSS",
    "SQL",
    "Shell",
    "PowerShell",
}


def _terms(text: str) -> list[str]:
    values = re.findall(r"[A-Za-z_][A-Za-z0-9_.-]{2,}", text.lower())
    return [value for value in dict.fromkeys(values) if value not in STOPWORDS][:40]


def _tree_paths(index: dict[str, Any], limit: int = 400) -> list[str]:
    files = index.get("files") or []
    return [file["path"] for file in files[:limit]]


def _chunk_content(content: str, terms: list[str], limit: int) -> str:
    """Clip a large file around the lines that match the question.

    Whole files are never sent when a smaller excerpt is enough. Matching line
    windows are merged, kept within the budget and marked with their line
    ranges so the model does not mistake an excerpt for the whole file.
    """

    if len(content) <= limit:
        return content
    lines = content.splitlines()
    if not terms:
        return content[:limit] + "\n\n[truncated for context budget]"
    lowered_terms = [term.lower() for term in terms]
    hits = [
        number
        for number, line in enumerate(lines)
        if any(term in line.lower() for term in lowered_terms)
    ]
    if not hits:
        return content[:limit] + "\n\n[truncated for context budget]"

    windows: list[tuple[int, int]] = []
    for hit in hits:
        start = max(0, hit - 12)
        end = min(len(lines), hit + 13)
        if windows and start <= windows[-1][1] + 2:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))

    parts: list[str] = []
    used = 0
    for start, end in windows:
        block = "\n".join(lines[start:end])
        marker = f"\n... [lines {start + 1}-{end}] ...\n"
        if used + len(block) + len(marker) > limit and parts:
            break
        parts.append(marker + block)
        used += len(block) + len(marker)
        if used >= limit:
            break
    if not parts:
        return content[:limit] + "\n\n[truncated for context budget]"
    return "".join(parts) + "\n\n[excerpted around matching lines]"


class ContextEngine:
    def __init__(self, default_budget: int = 60_000) -> None:
        self.default_budget = default_budget

    def select(
        self,
        project: dict[str, Any] | None,
        question: str,
        attachments: list[dict[str, Any]] | None = None,
        budget_chars: int | None = None,
    ) -> dict[str, Any]:
        budget = max(4_000, budget_chars or self.default_budget)
        attachments = attachments or []
        parts: list[str] = []
        used_files: list[dict[str, Any]] = []
        used_chars = 0

        for attachment in attachments:
            content = str(attachment.get("content") or "")
            if not content:
                continue
            clipped = content[: min(20_000, max(1000, budget // 4))]
            header = f"--- ATTACHED FILE: {attachment.get('name')} ---"
            block = header + "\n" + clipped
            parts.append(block)
            used_chars += len(block)
            used_files.append(
                {
                    "path": attachment.get("name") or "attachment",
                    "chars": len(clipped),
                    "reason": "user attachment",
                }
            )

        if not project:
            text = "\n\n".join(parts)
            return {"text": text, "files": used_files, "approx_chars": len(text)}

        index = project.get("index") or {}
        summary = str(index.get("summary") or project.get("summary") or "")
        tree = _tree_paths(index)
        header = [
            "PROJECT CONTEXT",
            summary,
            "",
            "FILE TREE (paths only, not full contents):",
            "\n".join(tree),
            "",
            "The following file excerpts were selected for this question. "
            "Do not assume the contents of files that are not included.",
        ]
        base = "\n".join(header)
        parts.append(base)
        used_chars += len(base)

        terms = _terms(question)
        lowered_question = question.lower()
        files = [file for file in index.get("files") or [] if not file.get("binary") and not file.get("too_large")]
        important = set(index.get("important_files") or [])
        entry_points = set(index.get("entry_points") or [])
        tests = set(index.get("tests") or [])
        wants_tests = any(word in lowered_question for word in ("test", "pytest", "jest", "coverage", "spec"))
        wants_security = any(word in lowered_question for word in ("security", "vulnerab", "secret", "injection", "auth"))
        wants_architecture = any(word in lowered_question for word in ("architecture", "structure", "how does", "overview", "entry"))

        candidates: list[tuple[float, dict[str, Any], str]] = []
        for file in files[:3000]:
            path = file["path"]
            lowered_path = path.lower()
            score = 0.0
            if path in entry_points:
                score += 12
            if path in important:
                score += 6
            if wants_tests and path in tests:
                score += 15
            if wants_architecture and path in entry_points:
                score += 10
            if wants_security and any(token in lowered_path for token in ("auth", "security", "middleware", "config", "route")):
                score += 8
            for term in terms:
                if term in lowered_path:
                    score += 10
                if term in lowered_question and term in lowered_path:
                    score += 4
            if not terms and path in important:
                score += 5
            if file.get("language") in SOURCE_LANGUAGES:
                score += 1
            if score <= 0 and terms:
                continue
            try:
                content = read_project_file(project, path, max_chars=120_000)["content"]
            except ProjectScanError:
                continue
            if terms:
                content_lower = content.lower()
                hits = sum(min(content_lower.count(term), 12) for term in terms)
                score += min(hits * 2.0, 60.0)
            if score <= 0:
                continue
            candidates.append((score, file, content))

        candidates.sort(key=lambda item: item[0], reverse=True)
        for score, file, content in candidates:
            if used_chars >= budget:
                break
            per_file = min(14_000, max(2_000, budget - used_chars - 400))
            clipped = _chunk_content(content, terms, per_file)
            block = f"\n--- FILE: {file['path']} ---\n{clipped}\n"
            if used_chars + len(block) > budget and parts:
                continue
            parts.append(block)
            used_chars += len(block)
            used_files.append(
                {
                    "path": file["path"],
                    "chars": len(clipped),
                    "reason": f"relevance score {score:.1f}",
                }
            )

        text = "\n".join(parts)
        return {"text": text, "files": used_files, "approx_chars": len(text)}

    def select_for_review(
        self,
        project: dict[str, Any],
        categories: list[str] | None = None,
        max_files: int = 40,
        budget_chars: int = 120_000,
    ) -> dict[str, Any]:
        index = project.get("index") or {}
        categories = categories or []
        wants_tests = any("test" in category.lower() for category in categories)
        files = [file for file in index.get("files") or [] if not file.get("binary") and not file.get("too_large")]
        important = set(index.get("important_files") or [])
        entry_points = set(index.get("entry_points") or [])
        tests = set(index.get("tests") or [])

        def priority(file: dict[str, Any]) -> tuple[int, int, int]:
            path = file["path"]
            score = 0
            if path in entry_points:
                score += 40
            if path in important:
                score += 20
            if file.get("language") in SOURCE_LANGUAGES:
                score += 10
            if wants_tests and path in tests:
                score += 30
            if any(token in path.lower() for token in ("config", "settings", "auth", "security", "route", "api", "main", "app")):
                score += 8
            return (score, file.get("lines", 0), -len(path))

        selected = sorted(files, key=priority, reverse=True)
        parts = [
            "PROJECT REVIEW CONTEXT",
            str(index.get("summary") or project.get("summary") or ""),
            "",
            "Review only the files below. Do not invent code, line numbers or test results.",
            "Mark a finding confirmed only when the supplied code supports it; otherwise use possible.",
            "",
        ]
        used_chars = sum(len(part) for part in parts)
        used: list[dict[str, Any]] = []
        for file in selected:
            if len(used) >= max_files or used_chars >= budget_chars:
                break
            try:
                content = read_project_file(project, file["path"], max_chars=40_000)["content"]
            except ProjectScanError:
                continue
            per_file = min(20_000, max(2_000, budget_chars - used_chars - 500))
            clipped = content[:per_file]
            if len(content) > per_file:
                clipped += "\n\n[truncated]"
            block = f"\n--- FILE: {file['path']} ({file.get('language')}, {file.get('lines')} lines) ---\n{clipped}\n"
            if used_chars + len(block) > budget_chars and used:
                continue
            parts.append(block)
            used_chars += len(block)
            used.append({"path": file["path"], "chars": len(clipped)})
        return {"text": "\n".join(parts), "files": used, "approx_chars": used_chars}
