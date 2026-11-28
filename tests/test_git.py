from __future__ import annotations

from pathlib import Path

import pytest

from repopilot.git import GitError, GitRepo


def make_repo(path: Path) -> Path:
    git = pytest.importorskip("git")
    repo = git.Repo.init(path)
    with repo.config_writer() as config:
        config.set_value("user", "name", "RepoPilot Test")
        config.set_value("user", "email", "test@example.com")
    (path / "app.py").write_text("print('hello')\n", encoding="utf-8")
    repo.index.add(["app.py"])
    repo.index.commit("Initial commit")
    return path


def test_status_stage_commit_and_log(tmp_path):
    make_repo(tmp_path)
    repo = GitRepo(tmp_path)

    status = repo.status()
    assert status["clean"] is True
    assert status["root"] == str(tmp_path.resolve())

    (tmp_path / "feature.py").write_text("value = 1\n", encoding="utf-8")
    status = repo.status()
    assert status["clean"] is False
    assert [item["path"] for item in status["untracked"]] == ["feature.py"]

    repo.stage(["feature.py"])
    assert "feature.py" in repo.staged_paths()
    assert repo.status()["staged"]

    result = repo.commit("Add feature")
    assert len(result["sha"]) == 10
    assert repo.status()["clean"] is True
    assert repo.log()[0]["summary"] == "Add feature"


def test_commit_requires_message_and_staged_changes(tmp_path):
    make_repo(tmp_path)
    repo = GitRepo(tmp_path)
    with pytest.raises(GitError):
        repo.commit("")
    with pytest.raises(GitError):
        repo.commit("Nothing staged")


def test_commit_blocks_secret_files(tmp_path):
    make_repo(tmp_path)
    repo = GitRepo(tmp_path)
    (tmp_path / ".env").write_text("API_KEY=abcdef12345678\n", encoding="utf-8")
    repo.stage([".env"])
    with pytest.raises(GitError) as error:
        repo.commit("Add env file")
    assert "secret" in str(error.value).lower()


def test_unstage_returns_file_to_unstaged(tmp_path):
    make_repo(tmp_path)
    repo = GitRepo(tmp_path)
    (tmp_path / "notes.txt").write_text("notes\n", encoding="utf-8")
    repo.stage(["notes.txt"])
    repo.unstage(["notes.txt"])
    status = repo.status()
    assert not status["staged"]
    assert any(item["path"] == "notes.txt" for item in status["untracked"])


def test_push_and_pull_with_a_local_remote(tmp_path):
    bare_path = tmp_path / "remote.git"
    git = pytest.importorskip("git")
    git.Repo.init(bare_path, bare=True)

    work = tmp_path / "work"
    work.mkdir()
    make_repo(work)
    repo = GitRepo(work)
    repo._repo.create_remote("origin", str(bare_path))

    output = repo.push()
    assert isinstance(output, str)
    assert repo.status()["upstream"]

    pulled = repo.pull()
    assert "Already up to date" in pulled or "up to date" in pulled.lower()
    assert GitRepo(work).remote_urls()


def test_detect_and_errors(tmp_path):
    assert GitRepo.detect(tmp_path) is False
    with pytest.raises(GitError):
        GitRepo(tmp_path / "missing")
    make_repo(tmp_path)
    assert GitRepo.detect(tmp_path) is True
    repo = GitRepo(tmp_path)
    with pytest.raises(GitError):
        repo.push()
