from __future__ import annotations

import asyncio
import json

import pytest

from repopilot.db import Database
from repopilot.permissions import PermissionDenied
from repopilot.projects.scanner import scan_project
from repopilot.testing import TestRunner as Runner
from repopilot.testing import detect_test_plans, parse_test_output


def test_parse_pytest_output():
    output = """============================= test session starts =============================
collected 3 items

tests/test_a.py .F.
tests/test_b.py s

=================================== FAILURES ===================================
_________________________________ test_broken _________________________________

    assert 1 == 2
E   assert 1 == 2

tests/test_a.py:10: AssertionError
FAILED tests/test_a.py::test_broken - assert 1 == 2
========================= 1 failed, 1 passed, 1 skipped in 0.12s ========================="""
    parsed = parse_test_output(output, "pytest", 0.2)
    assert parsed["counts"] == {
        "total": 3,
        "passed": 1,
        "failed": 1,
        "skipped": 1,
        "errors": 0,
    }
    assert parsed["failed_tests"] == ["tests/test_a.py::test_broken"]
    assert parsed["parsed"] is True
    assert parsed["raw_only"] is False
    assert parsed["duration_seconds"] == 0.12


def test_parse_unittest_output():
    output = """test_ok (test_sample.SampleTests.test_ok) ... ok

----------------------------------------------------------------------
Ran 1 test in 0.001s

OK
"""
    parsed = parse_test_output(output, "unittest", 0.01)
    assert parsed["counts"]["total"] == 1
    assert parsed["counts"]["passed"] == 1
    assert parsed["counts"]["failed"] == 0
    assert parsed["parsed"] is True


def test_parse_jest_output():
    output = """PASS src/App.test.tsx
FAIL src/math.test.ts
  x adds numbers (5 ms)

Tests:       1 failed, 1 skipped, 2 passed, 4 total
Time:        1.234 s
"""
    parsed = parse_test_output(output, "Jest", 1.5)
    assert parsed["counts"] == {
        "total": 4,
        "passed": 2,
        "failed": 1,
        "skipped": 1,
        "errors": 0,
    }
    assert parsed["parsed"] is True
    assert parsed["duration_seconds"] == 1.23


def test_parse_unrecognized_output_is_marked_raw_only():
    parsed = parse_test_output("some custom runner output", "unknown", 0.5)
    assert parsed["parsed"] is False
    assert parsed["raw_only"] is True
    assert parsed["counts"]["total"] == 0


def test_detect_test_plans_for_python_and_node(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname='sample'\ndependencies=['pytest']\n",
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "sample", "scripts": {"test": "vitest run"}}),
        encoding="utf-8",
    )
    (tmp_path / "test_sample.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    project = {
        "id": "project-test",
        "root_path": str(tmp_path),
        "index": scan_project(str(tmp_path)),
    }
    detected = detect_test_plans(project)
    frameworks = {plan["framework"] for plan in detected["plans"]}

    assert "pytest" in frameworks
    assert "npm" in frameworks
    assert all(plan["command"] for plan in detected["plans"])
    assert all(plan["argv"] for plan in detected["plans"])


def test_detect_test_plans_reports_no_supported_configuration(tmp_path):
    (tmp_path / "README.md").write_text("nothing to run\n", encoding="utf-8")
    project = {
        "id": "project-empty",
        "root_path": str(tmp_path),
        "index": scan_project(str(tmp_path)),
    }
    detected = detect_test_plans(project)
    assert detected["plans"] == []
    assert detected["notes"]


def test_runner_requires_explicit_approval(tmp_path):
    db = Database(tmp_path / "repopilot.db")
    runner = Runner(db)
    project = {"id": "p1", "root_path": str(tmp_path), "index": {"files": []}}
    plan = {
        "framework": "pytest",
        "command": "pytest",
        "argv": ["pytest"],
        "available": True,
        "language": "Python",
    }

    with pytest.raises(PermissionDenied):
        asyncio.run(runner.start(project, plan, False, True, 10))


@pytest.mark.asyncio
async def test_runner_executes_unittest_in_isolated_copy(tmp_path):
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "test_sample.py").write_text(
        """import unittest


class SampleTests(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(2 + 2, 4)
""",
        encoding="utf-8",
    )
    db = Database(tmp_path / "repopilot.db")
    index = scan_project(str(project_root))
    project = db.create_project(
        {
            "name": "runner-test",
            "root_path": str(project_root),
            "summary": index["summary"],
            "index": index,
            "language_stats": index["language_stats"],
            "file_count": index["stats"]["total_files"],
        }
    )
    plan = next(
        item for item in detect_test_plans(project)["plans"] if item["framework"] == "unittest"
    )
    runner = Runner(db)
    run = await runner.start(project, plan, approved=True, isolated=True, timeout=60)

    for _ in range(600):
        current = db.get_test_run(run["id"])
        if current["status"] != "running":
            break
        await asyncio.sleep(0.1)

    current = db.get_test_run(run["id"])
    assert current["status"] == "passed", current.get("output")
    assert current["report"]["counts"]["total"] == 1
    assert current["report"]["counts"]["passed"] == 1
    assert current["report"]["isolated"] is True
    assert str(project_root) not in current["report"]["cwd"]
    assert "Ran 1 test" in current["output"]
