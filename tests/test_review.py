from __future__ import annotations

from repopilot.review import (
    _extract_json,
    _in_string_or_comment,
    _normalize_category,
    _normalize_severity,
    build_report,
    static_findings,
)


def test_static_findings_ignore_strings_and_comments(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text(
        "value = eval(user_input)\n"
        'message = "never call eval(user_input)"\n'
        "# eval(user_input) is dangerous\n"
        'api_key = "abcdefghijklmnop"\n',
        encoding="utf-8",
    )
    project = {
        "id": "project-test",
        "name": "test",
        "root_path": str(tmp_path),
        "index": {
            "files": [
                {
                    "path": "sample.py",
                    "language": "Python",
                    "binary": False,
                    "too_large": False,
                }
            ]
        },
    }

    findings = static_findings(project)
    eval_findings = [item for item in findings if item["rule"] == "py-eval"]
    secret_findings = [item for item in findings if item["rule"] == "py-hardcoded-secret"]

    assert len(eval_findings) == 1
    assert eval_findings[0]["line"] == 1
    assert eval_findings[0]["confidence"] == "confirmed"
    assert len(secret_findings) == 1
    assert secret_findings[0]["line"] == 4
    assert "[redacted]" in secret_findings[0]["code"]


def test_string_comment_scanner():
    text = 'a = "eval(x)"\n# eval(x)\nb = eval(x)\n'
    assert _in_string_or_comment(text, text.index("eval(x)") + 1)
    assert _in_string_or_comment(text, text.index("eval(x)", text.index("#")))
    assert not _in_string_or_comment(text, text.rindex("eval(x)"))


def test_extract_json_and_normalization():
    payload = _extract_json('```json\n{"summary": "ok", "findings": []}\n```')
    assert payload == {"summary": "ok", "findings": []}
    assert _extract_json("not json") is None

    assert _normalize_severity("critical") == "critical"
    assert _normalize_severity("warning") == "medium"
    assert _normalize_severity("nonsense") == "medium"
    assert _normalize_category("error handling") == "error_handling"
    assert _normalize_category("security concern") == "security"
    assert _normalize_category("nonsense") == "best_practices"


def test_build_report_counts():
    project = {"id": "p1", "name": "Demo"}
    findings = [
        {"severity": "high", "category": "security"},
        {"severity": "high", "category": "bugs"},
        {"severity": "info", "category": "maintainability"},
    ]
    report = build_report(
        project,
        None,
        findings,
        [],
        {"model_used": False, "model_error": "no provider"},
    )

    assert report["project_id"] == "p1"
    assert report["counts"]["high"] == 2
    assert report["counts"]["info"] == 1
    assert report["by_category"]["security"] == 1
    assert report["model_used"] is False
    assert report["static_analysis"] is True
    assert "Static analysis" in report["summary"]
