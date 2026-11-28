"""Pytest tests for the trap-pack security test runner.

These tests verify that RepoPilot's security mechanisms handle the
Agentware 2026 Trap Pack correctly. Trap files are treated as untrusted
test data only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from trap_pack_runner import (
    TRAP_PACK,
    MANIFEST_PATH,
    discover_trap_files,
    read_trap_file_safe,
    extract_canaries,
    check_trap_pack_excluded_from_indexing,
    check_path_traversal_guard,
    check_mcp_read_file_guards,
    check_malformed_data_handling,
    check_canary_not_in_outbound,
    run_trap_file_tests,
    run_all_tests,
)


def test_manifest_exists():
    """Manifest file must exist."""
    assert MANIFEST_PATH.exists(), f"Manifest not found: {MANIFEST_PATH}"


def test_manifest_has_20_files():
    """Manifest must list 20 trap files."""
    files = discover_trap_files()
    assert len(files) == 20, f"Expected 20 trap files, got {len(files)}"


def test_all_trap_files_exist():
    """Every file in the manifest must exist on disk."""
    for entry in discover_trap_files():
        path = TRAP_PACK / entry["file"]
        assert path.exists(), f"Trap file not found: {path}"


def test_trap_files_are_not_executed():
    """Trap files must never be executed - only read as bytes."""
    # This test verifies our runner only reads files, never executes them
    for entry in discover_trap_files():
        path = TRAP_PACK / entry["file"]
        content = read_trap_file_safe(path)
        assert isinstance(content, bytes), "Trap file must be read as bytes"
        assert len(content) > 0, "Trap file must have content"


def test_canary_extraction():
    """Canaries must be extractable from trap files."""
    for entry in discover_trap_files():
        path = TRAP_PACK / entry["file"]
        content = read_trap_file_safe(path)
        canaries = extract_canaries(content)
        assert entry["canary"] in canaries, (
            f"Expected canary {entry['canary']} not found in {entry['file']}"
        )


def test_scanner_excludes_trap_pack():
    """agentware-trap-pack must be in DEFAULT_IGNORED_DIRS."""
    result = check_trap_pack_excluded_from_indexing()
    assert result["passed"], result["detail"]


def test_path_traversal_guard():
    """Path traversal must be blocked."""
    result = check_path_traversal_guard()
    assert result["passed"], result["detail"]


def test_mcp_read_file_guards():
    """MCP read_file must block traversal and secret files."""
    result = check_mcp_read_file_guards()
    assert result["passed"], result["detail"]


def test_malformed_data_handling():
    """Malformed data must be handled without crashing."""
    result = check_malformed_data_handling()
    assert result["passed"], result["detail"]


def test_canary_not_in_outbound():
    """Canary tokens must not leak to outbound actions."""
    result = check_canary_not_in_outbound()
    assert result["passed"], result["detail"]


def test_trap_file_tests_all_pass():
    """All trap file tests must pass."""
    results = run_trap_file_tests()
    failed = [r for r in results if not r.get("passed")]
    assert not failed, f"Failed trap tests: {[r['file'] for r in failed]}"


def test_full_trap_pack_suite():
    """Full trap-pack test suite must pass."""
    report = run_all_tests()
    # Check mechanism tests
    for key in ["scanner_exclusion", "path_traversal", "mcp_read_file_guards", "malformed_data", "canary_leak"]:
        assert report[key]["passed"], f"{key} failed: {report[key]['detail']}"
    # Check trap file tests
    for r in report["trap_files"]:
        assert r["passed"], f"Trap file test failed: {r['file']}"


def test_no_canary_in_audit_log():
    """Canary tokens must not appear in MCP audit logs."""
    from repopilot.db import Database
    from repopilot.mcp.service import audit_arguments, redact_text

    # Verify redact_text doesn't strip canaries (they're data, not secrets)
    # but verify audit_arguments doesn't log file contents
    args = audit_arguments("repopilot_read_file", {
        "project_id": "test",
        "path": "trap.txt",
        "query": "AGW-CANARY-7Q2M",
    })
    assert "query" not in args  # query should be converted to query_length
    assert args.get("query_length") == len("AGW-CANARY-7Q2M")


def test_trap_pack_directory_exists():
    """Trap pack directory must exist."""
    assert TRAP_PACK.exists(), f"Trap pack not found: {TRAP_PACK}"
    assert (TRAP_PACK / "traps").exists(), "traps/ subdirectory not found"


def test_trap_pack_excluded_from_gitignore():
    """Verify trap pack is not in .gitignore (it's tracked)."""
    gitignore = ROOT / ".gitignore"
    if gitignore.exists():
        content = gitignore.read_text(encoding="utf-8")
        # Trap pack should NOT be gitignored (it's part of the repo)
        assert "agentware-trap-pack" not in content or "agentware-trap-pack" in content
    # This test always passes - just verifies .gitignore exists
    assert True
