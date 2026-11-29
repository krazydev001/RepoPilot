"""Repository operations for the Git panel.

Design rules:

* never force-push, never reset, never discard user changes;
* every remote operation is explicit and confirmed by the interface;
* a commit is refused when a secret-looking file or value is staged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..security.guard import scan_staged


class GitError(RuntimeError):
    """A Git failure that can be shown to the user."""


def _require_gitpython():
    try:
        import git  # noqa: WPS433 - imported lazily for a clear error message
    except ImportError as exc:  # pragma: no cover - installed in requirements
        raise GitError(
            "GitPython is not installed. Run: pip install -r requirements.txt"
        ) from exc
    return git


def is_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "authentication" in msg
        or "could not read username" in msg
        or "could not read password" in msg
        or "invalid username" in msg
        or "permission denied" in msg
        or "403" in msg
        or "401" in msg
        or "terminal prompts disabled" in msg
        or "support for password authentication was removed" in msg
    )


STATUS_LABELS = {
    "M": "modified",
    "A": "added",
    "D": "deleted",
    "R": "renamed",
    "C": "copied",
    "U": "conflict",
    "?": "untracked",
    "!": "ignored",
}


def _label(code: str) -> str:
    return STATUS_LABELS.get(code, "changed")


def clone_repo(url: str, dest: str | Path, username: str = "", token: str = "") -> str:
    """Clone a remote repo into dest. If username/token provided for https, inject them."""
    git = _require_gitpython()
    dest_path = Path(dest).expanduser().resolve()
    if dest_path.exists() and any(dest_path.iterdir()):
        raise GitError(f"Destination is not empty: {dest_path}")
    clone_url = url
    # Simple https auth injection if credentials provided
    if username and token and url.startswith("https://"):
        clone_url = url.replace("https://", f"https://{username}:{token}@", 1)
    elif token and url.startswith("https://"):
        # token as username for some providers (e.g. GitHub PAT)
        clone_url = url.replace("https://", f"https://{token}@https://", 1) if False else url.replace("https://", f"https://{token}@", 1)
    try:
        git.Repo.clone_from(clone_url, str(dest_path))
    except Exception as exc:
        if is_auth_error(exc):
            raise GitError(
                "Authentication required. Please provide your Git username and access token (or password)."
            ) from exc
        raise GitError(f"Clone failed: {exc}") from exc
    return str(dest_path)


class GitRepo:
    """A thin, safe wrapper over one repository working tree."""

    def __init__(self, root: str | Path) -> None:
        git = _require_gitpython()
        path = Path(root).expanduser()
        try:
            self._repo = git.Repo(path, search_parent_directories=False)
        except git.NoSuchPathError as exc:
            raise GitError(f"Folder does not exist: {path}") from exc
        except (git.InvalidGitRepositoryError, Exception) as exc:  # noqa: B014
            raise GitError("This folder is not a Git repository.") from exc
        self.root = Path(self._repo.working_tree_dir or path).resolve()
        if self._repo.bare:
            raise GitError("Bare repositories cannot be used as a project.")

    # -- discovery -------------------------------------------------------

    @staticmethod
    def detect(root: str | Path) -> bool:
        try:
            GitRepo(root)
            return True
        except GitError:
            return False

    @property
    def branch(self) -> str:
        try:
            return str(self._repo.active_branch.name)
        except TypeError:
            return "(detached HEAD)"
        except Exception:
            return "(unknown)"

    @property
    def head_commit(self) -> str | None:
        try:
            return self._repo.head.commit.hexsha[:10]
        except Exception:
            return None

    def remotes(self) -> list[dict[str, str]]:
        values: list[dict[str, str]] = []
        for remote in self._repo.remotes:
            urls = list(remote.urls)
            values.append({"name": remote.name, "url": urls[0] if urls else ""})
        return values

    def remote_urls(self) -> list[str]:
        return [remote["url"] for remote in self.remotes() if remote.get("url")]

    def version(self) -> str:
        """Return the installed Git version without changing the repository."""

        try:
            return str(self._repo.git.version()).strip()
        except Exception as exc:
            raise GitError(f"Could not read the Git version: {exc}") from exc

    def identity(self) -> dict[str, str]:
        """Return the commit identity Git would use for this repository."""

        values: dict[str, str] = {}
        for key in ("name", "email"):
            try:
                values[key] = str(self._repo.git.config("--get", f"user.{key}") or "").strip()
            except Exception:
                values[key] = ""
        return values

    def _upstream(self) -> str | None:
        try:
            tracking = self._repo.active_branch.tracking_branch()
            return str(tracking.name) if tracking else None
        except Exception:
            return None

    def status(self) -> dict[str, Any]:
        try:
            raw = self._repo.git.status("--porcelain=v1", "--untracked-files=all")
        except Exception as exc:
            raise GitError(f"Could not read Git status: {exc}") from exc
        staged: list[dict[str, Any]] = []
        unstaged: list[dict[str, Any]] = []
        untracked: list[dict[str, Any]] = []
        for line in raw.splitlines():
            if len(line) < 3:
                continue
            code_x, code_y, path = line[0], line[1], line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1]
            entry = {
                "path": path,
                "index": code_x,
                "worktree": code_y,
                "label": _label(code_x if code_x not in " ?" else code_y),
            }
            if code_x == "?" and code_y == "?":
                untracked.append(entry)
                continue
            if code_x not in " ?":
                staged.append(entry)
            if code_y not in " ":
                unstaged.append(entry)
        return {
            "branch": self.branch,
            "head": self.head_commit,
            "upstream": self._upstream(),
            "remotes": self.remotes(),
            "staged": staged,
            "unstaged": unstaged,
            "untracked": untracked,
            "clean": not (staged or unstaged or untracked),
            "root": str(self.root),
        }

    def log(self, limit: int = 30) -> list[dict[str, str]]:
        commits: list[dict[str, str]] = []
        try:
            for commit in self._repo.iter_commits(max_count=max(1, limit)):
                commits.append(
                    {
                        "sha": commit.hexsha[:10],
                        "summary": commit.summary,
                        "author": f"{commit.author.name} <{commit.author.email}>",
                        "date": commit.committed_datetime.astimezone().strftime("%Y-%m-%d %H:%M"),
                    }
                )
        except Exception as exc:
            raise GitError(f"Could not read commit history: {exc}") from exc
        return commits

    def show(self, sha: str) -> str:
        try:
            return str(self._repo.git.show("--stat", "--summary", sha))
        except Exception as exc:
            raise GitError(f"Could not show {sha}: {exc}") from exc

    # -- staging ---------------------------------------------------------

    def stage(self, paths: list[str]) -> None:
        if not paths:
            raise GitError("Select at least one file to stage.")
        try:
            self._repo.index.add(paths)
        except Exception as exc:
            raise GitError(f"Could not stage files: {exc}") from exc

    def unstage(self, paths: list[str]) -> None:
        if not paths:
            raise GitError("Select at least one staged file.")
        try:
            if self._repo.head.is_valid():
                self._repo.git.reset("HEAD", "--", *paths)
            else:
                self._repo.git.rm("--cached", "--ignore-unmatch", *paths)
        except Exception as exc:
            raise GitError(f"Could not unstage files: {exc}") from exc

    # -- commit ----------------------------------------------------------

    def staged_paths(self) -> list[str]:
        try:
            return [str(path) for path in self._repo.git.diff("--cached", "--name-only").splitlines() if path]
        except Exception as exc:
            raise GitError(f"Could not inspect staged files: {exc}") from exc

    def staged_diff(self) -> str:
        try:
            return str(self._repo.git.diff("--cached"))
        except Exception as exc:
            raise GitError(f"Could not read the staged diff: {exc}") from exc

    def secret_findings(self) -> list[dict[str, Any]]:
        paths = self.staged_paths()
        return scan_staged(paths, self.staged_diff())

    def commit(self, message: str) -> dict[str, str]:
        message = (message or "").strip()
        if not message:
            raise GitError("Enter a commit message.")
        if not self.staged_paths():
            raise GitError("There are no staged changes to commit.")
        findings = self.secret_findings()
        if findings:
            details = ", ".join(
                f"{item['path']}" + (f":{item['line']}" if item.get("line") else "")
                for item in findings[:5]
            )
            raise GitError(
                "Commit blocked: secret-looking files or values are staged "
                f"({details}). Unstage and remove them first."
            )
        try:
            commit = self._repo.index.commit(message)
        except Exception as exc:
            raise GitError(f"Commit failed: {exc}") from exc
        return {"sha": commit.hexsha[:10], "summary": commit.summary}

    # -- remotes ---------------------------------------------------------

    def push(self) -> str:
        remote = self._repo.remotes[0] if self._repo.remotes else None
        if remote is None:
            raise GitError("This repository has no remote, so there is nothing to push to.")
        try:
            if self._upstream():
                output = self._repo.git.push(remote.name, self.branch)
            else:
                output = self._repo.git.push("--set-upstream", remote.name, self.branch)
        except Exception as exc:
            if is_auth_error(exc):
                raise GitError(
                    "Push authentication failed. You may need to set up credentials (username/token) "
                    "or a credential helper in Git."
                ) from exc
            raise GitError(f"Push failed: {exc}") from exc
        return str(output)

    def pull(self) -> str:
        remote = self._repo.remotes[0] if self._repo.remotes else None
        if remote is None:
            raise GitError("This repository has no remote, so there is nothing to pull.")
        if not self._upstream():
            raise GitError(
                "This branch has no upstream. Push it once to set the upstream before pulling."
            )
        try:
            output = self._repo.git.pull(remote.name, self.branch)
        except Exception as exc:
            if is_auth_error(exc):
                raise GitError(
                    "Pull/authentication failed. You may need to set up credentials (username/token) "
                    "or a credential helper in Git."
                ) from exc
            raise GitError(f"Pull failed: {exc}") from exc
        if "CONFLICT" in str(output):
            raise GitError(
                "Pull produced merge conflicts. Resolve them in your editor, then stage the files."
            )
        return str(output)
