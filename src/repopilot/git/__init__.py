"""Git integration built on GitPython with a Git CLI fallback for a few commands."""

from .repo import GitError, GitRepo, clone_repo, is_auth_error

__all__ = ["GitError", "GitRepo", "clone_repo", "is_auth_error"]
