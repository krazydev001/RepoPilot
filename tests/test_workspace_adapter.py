from __future__ import annotations

import pytest

from repopilot.workspace import WorkspaceError, WorkspaceFileAdapter, normalize_relative


@pytest.fixture()
def adapter(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    return WorkspaceFileAdapter(root)


def test_apply_creates_updates_patches_and_deletes_real_files(adapter):
    result = adapter.apply(
        [
            {"op": "create", "path": "pkg/helper.py", "content": "def helper():\n    return 2\n"},
            {
                "op": "patch",
                "path": "app.py",
                "edits": [{"search": "VALUE = 1", "replace": "VALUE = 2"}],
            },
        ]
    )

    assert result["created"] == ["pkg/helper.py"]
    assert result["modified"] == ["app.py"]
    assert (adapter.root / "pkg" / "helper.py").read_text(encoding="utf-8").startswith("def helper")
    assert (adapter.root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"

    updated = adapter.apply(
        [
            {"op": "update", "path": "pkg/helper.py", "content": "def helper():\n    return 3\n"},
            {"op": "delete", "path": "app.py"},
        ]
    )
    assert updated["modified"] == ["pkg/helper.py"]
    assert updated["deleted"] == ["app.py"]
    assert not (adapter.root / "app.py").exists()

    listing = adapter.list_directory("")
    assert any(entry["name"] == "pkg" and entry["type"] == "directory" for entry in listing["entries"])
    assert adapter.read_file("pkg/helper.py")["content"] == "def helper():\n    return 3\n"


def test_rejects_path_traversal_absolute_paths_and_secret_files(adapter):
    for path in ("../escape.txt", "/etc/passwd", "C:/Windows/system.ini", ".git/config", "node_modules/x.js"):
        with pytest.raises(WorkspaceError):
            normalize_relative(path)
    with pytest.raises(WorkspaceError):
        normalize_relative(".env")
    with pytest.raises(WorkspaceError):
        adapter.resolve("a/../../outside.txt")
    with pytest.raises(WorkspaceError):
        adapter.apply([{"op": "create", "path": "..\\escape.txt", "content": "x"}])
    assert not (adapter.root.parent / "escape.txt").exists()


def test_invalid_change_set_is_rejected_before_anything_is_written(adapter):
    with pytest.raises(WorkspaceError) as excinfo:
        adapter.apply(
            [
                {"op": "update", "path": "app.py", "content": "VALUE = 9\n"},
                {"op": "create", "path": "app.py", "content": "duplicate\n"},
            ]
        )
    assert "already exists" in str(excinfo.value)
    # The first change was not applied because validation failed first.
    assert (adapter.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"


def test_failed_write_rolls_back_earlier_changes_in_the_batch(adapter, monkeypatch):
    original_write = WorkspaceFileAdapter._write

    def failing_write(path, content):
        if path.name == "second.py":
            raise OSError("disk full")
        return original_write(path, content)

    monkeypatch.setattr(WorkspaceFileAdapter, "_write", staticmethod(failing_write))
    with pytest.raises(WorkspaceError, match="previous files restored"):
        adapter.apply(
            [
                {"op": "update", "path": "app.py", "content": "VALUE = 7\n"},
                {"op": "create", "path": "second.py", "content": "broken\n"},
            ]
        )
    assert (adapter.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    assert not (adapter.root / "second.py").exists()


def test_patch_requires_a_unique_match_and_existing_files(adapter):
    with pytest.raises(WorkspaceError, match="could not find"):
        adapter.apply(
            [{"op": "patch", "path": "app.py", "edits": [{"search": "MISSING", "replace": "x"}]}]
        )
    with pytest.raises(WorkspaceError, match="does not exist"):
        adapter.apply([{"op": "patch", "path": "ghost.py", "edits": [{"search": "a", "replace": "b"}]}])
    with pytest.raises(WorkspaceError, match="does not exist"):
        adapter.apply([{"op": "delete", "path": "ghost.py"}])

    (adapter.root / "dup.py").write_text("x = 1\nx = 1\n", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="matches 2 places"):
        adapter.apply(
            [{"op": "patch", "path": "dup.py", "edits": [{"search": "x = 1", "replace": "x = 2"}]}]
        )
    applied = adapter.apply(
        [
            {
                "op": "patch",
                "path": "dup.py",
                "edits": [{"search": "x = 1", "replace": "x = 2", "all": True}],
            }
        ]
    )
    assert applied["modified"] == ["dup.py"]
    assert (adapter.root / "dup.py").read_text(encoding="utf-8") == "x = 2\nx = 2\n"


def test_read_and_list_stay_inside_the_project(adapter):
    with pytest.raises(WorkspaceError):
        adapter.read_file("../outside.txt")
    with pytest.raises(WorkspaceError):
        adapter.list_directory("..")
    assert adapter.read_file("app.py")["truncated"] is False


def test_rollback_restores_exact_bytes_for_non_utf8_files(adapter, monkeypatch):
    latin = adapter.root / "latin.py"
    original = b"VALUE = 1  # caf\xe9\n"
    latin.write_bytes(original)

    original_write = WorkspaceFileAdapter._write

    def failing_write(path, content):
        if path.name == "second.py":
            raise OSError("disk full")
        return original_write(path, content)

    monkeypatch.setattr(WorkspaceFileAdapter, "_write", staticmethod(failing_write))
    with pytest.raises(WorkspaceError, match="previous files restored"):
        adapter.apply(
            [
                {"op": "update", "path": "latin.py", "content": "VALUE = 2\n"},
                {"op": "create", "path": "second.py", "content": "broken\n"},
            ]
        )
    # A decode/encode round-trip would corrupt the invalid UTF-8 byte.
    assert latin.read_bytes() == original


def test_patch_output_is_size_capped(adapter, monkeypatch):
    import repopilot.workspace as workspace

    monkeypatch.setattr(workspace, "MAX_FILE_BYTES", 10)
    with pytest.raises(WorkspaceError, match="too large"):
        adapter.apply(
            [{"op": "update", "path": "app.py", "content": "VALUE = 1234567890\n"}]
        )
    with pytest.raises(WorkspaceError, match="too large"):
        adapter.apply(
            [
                {
                    "op": "patch",
                    "path": "app.py",
                    "edits": [{"search": "VALUE = 1", "replace": "VALUE = 1234567890"}],
                }
            ]
        )
    assert (adapter.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"


def test_case_variant_paths_are_rejected_on_case_insensitive_filesystems(adapter):
    import os

    if os.path.normcase("App.py") != os.path.normcase("app.py"):
        pytest.skip("case-sensitive filesystem")
    with pytest.raises(WorkspaceError, match="appears twice"):
        adapter.apply(
            [
                {"op": "patch", "path": "app.py", "edits": [{"search": "1", "replace": "2"}]},
                {"op": "update", "path": "APP.py", "content": "VALUE = 3\n"},
            ]
        )
    assert (adapter.root / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"
