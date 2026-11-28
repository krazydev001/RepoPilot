"""Secret detection used by the Git commit guard and the interface.

The checks are deliberately conservative: a false positive only asks the user
to unstage a file, while a missed key leaks a credential into history.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

SECRET_FILENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.test",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
    "service-account.json",
}

SECRET_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".crt", ".keystore")

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("OpenAI/Anthropic style key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b")),
    ("assigned credential", re.compile(
        r"(?i)\b(?:api[_-]?key|apikey|secret|token|password|passwd|authorization)\b"
        r"\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"
    )),
]


def _normalise(path: str) -> str:
    return str(path or "").replace("\\", "/").strip()


def is_secret_path(path: str) -> bool:
    """Return True when a file must never be committed or read into context."""

    name = _normalise(path).rsplit("/", 1)[-1].lower()
    if name in SECRET_FILENAMES:
        return True
    return name.endswith(SECRET_SUFFIXES) or name.startswith(".env.")


def redact(text: str, limit: int = 200) -> str:
    """Remove secret values from a snippet before showing or logging it."""

    value = str(text or "")
    value = re.sub(
        r"(?i)(api[_-]?key|apikey|secret|token|password|passwd|authorization)"
        r"(\s*[:=]\s*)(['\"]?)[^'\"\s]{6,}\3",
        r"\1\2\3[redacted]\3",
        value,
    )
    value = re.sub(r"\bsk-[A-Za-z0-9_\-]{8,}\b", "sk-[redacted]", value)
    value = re.sub(r"\bAKIA[0-9A-Z]{16}\b", "AKIA[redacted]", value)
    value = re.sub(r"\bgh[pousr]_[A-Za-z0-9]{8,}\b", "gh[redacted]", value)
    return value[:limit]


def scan_text(text: str, path: str = "") -> list[dict[str, Any]]:
    """Scan text for credential-looking values."""

    findings: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for number, line in enumerate(str(text or "").splitlines(), start=1):
        if not line.strip():
            continue
        for rule, pattern in SECRET_PATTERNS:
            if not pattern.search(line):
                continue
            key = (number, rule)
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                {
                    "path": _normalise(path),
                    "line": number,
                    "rule": rule,
                    "preview": redact(line.strip()),
                }
            )
    return findings


def scan_staged(paths: Iterable[str], diff_text: str = "") -> list[dict[str, Any]]:
    """Inspect staged paths and their diff before a commit.

    Returns findings for secret-looking filenames and for key material found in
    added diff lines. The caller must refuse the commit when the list is not
    empty.
    """

    findings: list[dict[str, Any]] = []
    for path in paths:
        if is_secret_path(path):
            findings.append(
                {
                    "path": _normalise(path),
                    "line": 0,
                    "rule": "secret file name",
                    "preview": "This file name is reserved for credentials.",
                }
            )
    current_path = ""
    line_number = 0
    for line in str(diff_text or "").splitlines():
        if line.startswith("+++ "):
            current_path = _normalise(line[4:].strip())
            if current_path.startswith("b/"):
                current_path = current_path[2:]
            continue
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            line_number = int(match.group(1)) if match else 0
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added = line[1:]
        for rule, pattern in SECRET_PATTERNS:
            if pattern.search(added):
                findings.append(
                    {
                        "path": current_path,
                        "line": line_number,
                        "rule": rule,
                        "preview": redact(added.strip()),
                    }
                )
        line_number += 1
    # Deduplicate identical findings produced by overlapping patterns.
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    for finding in findings:
        key = (finding["path"], int(finding["line"]), finding["rule"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(finding)
    return unique
