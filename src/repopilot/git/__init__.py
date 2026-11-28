"""Git integration built on GitPython with a Git CLI fallback for a few commands."""

from .repo import GitError, GitRepo

__all__ = ["GitError", "GitRepo"]
