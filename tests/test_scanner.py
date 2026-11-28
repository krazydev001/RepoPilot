from __future__ import annotations

import json
from pathlib import Path

import pytest

from repopilot.projects.scanner import ProjectScanError, read_project_file, scan_project, search_project


def make_project(root: Path) -> None:
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text(
        "from fastapi import FastAPI\n\napp = FastAPI()\n",
        encoding="utf-8",
    )
    (root / "src" / "App.tsx").write_text(
        "import React from 'react';\nexport default function App() { return <main />; }\n",
        encoding="utf-8",
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_app.py").write_text(
        "def test_ok():\n    assert True\n",
        encoding="utf-8",
    )
    (root / "node_modules").mkdir()
    (root / "node_modules" / "ignored.js").write_text("ignored\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=do-not-read\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        "[project]\nname='sample'\ndependencies=['fastapi', 'pytest']\n",
        encoding="utf-8",
    )
    (root / "package.json").write_text(
        json.dumps(
            {
                "name": "sample",
                "scripts": {"test": "vitest run"},
                "dependencies": {"react": "^18.0.0", "vite": "^6.0.0"},
                "devDependencies": {"vitest": "^2.0.0"},
            }
        ),
        encoding="utf-8",
    )
    (root / "image.bin").write_bytes(b"\x00\x01\x02binary")


def test_scan_detects_files_and_skips_exclusions(tmp_path):
    make_project(tmp_path)
    index = scan_project(str(tmp_path))

    paths = {file["path"] for file in index["files"]}
    assert "src/app.py" in paths
    assert "tests/test_app.py" in paths
    assert "package.json" in paths
    assert "node_modules/ignored.js" not in paths
    assert ".env" not in paths
    assert index["stats"]["binary_files"] == 1
    assert index["stats"]["total_files"] == len(index["files"])

    assert "tests/test_app.py" in index["tests"]
    frameworks = {item["name"] for item in index["frameworks"]}
    assert {"FastAPI", "React", "Vite", "pytest"} <= frameworks
    assert "src/App.tsx" in index["entry_points"]
    assert index["dependencies"]["pip"]
    assert index["dependencies"]["npm"]


def test_scan_detects_duplicates(tmp_path):
    (tmp_path / "a.txt").write_text("same content", encoding="utf-8")
    (tmp_path / "b.txt").write_text("same content", encoding="utf-8")
    index = scan_project(str(tmp_path))
    assert len(index["duplicates"]) == 1
    assert index["duplicates"][0]["paths"] == ["a.txt", "b.txt"]


def test_read_file_rejects_traversal_and_secrets(tmp_path):
    make_project(tmp_path)
    index = scan_project(str(tmp_path))
    project = {"root_path": str(tmp_path), "index": index}

    with pytest.raises(ProjectScanError):
        read_project_file(project, "../outside.txt")
    with pytest.raises(ProjectScanError):
        read_project_file(project, ".env")

    content = read_project_file(project, "src/app.py")
    assert "FastAPI" in content["content"]
    assert content["language"] == "Python"


def test_search_is_limited_to_project(tmp_path):
    make_project(tmp_path)
    index = scan_project(str(tmp_path))
    project = {"root_path": str(tmp_path), "index": index}

    matches = search_project(project, "FastAPI")
    assert matches
    assert all(match["path"] in {file["path"] for file in index["files"]} for match in matches)


def test_scan_rejects_missing_directory(tmp_path):
    with pytest.raises(ProjectScanError):
        scan_project(str(tmp_path / "missing"))
