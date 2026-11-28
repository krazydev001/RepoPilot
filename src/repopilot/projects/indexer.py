"""Project indexing service."""

from __future__ import annotations

from typing import Any

from ..db import Database
from .scanner import ProjectScanError, read_project_file, scan_project, search_project


class ProjectIndexer:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _settings(self) -> dict[str, str]:
        return self.db.get_settings()

    def scan(self, path: str) -> dict[str, Any]:
        index = scan_project(path, self._settings())
        existing = self.db.find_project_by_path(index["root_path"])
        payload = {
            "name": index["name"],
            "root_path": index["root_path"],
            "summary": index["summary"],
            "index": index,
            "language_stats": index["language_stats"],
            "file_count": index["stats"]["total_files"],
        }
        if existing:
            project = self.db.update_project(existing["id"], payload)
        else:
            project = self.db.create_project(payload)
        if not project:
            raise ProjectScanError("Could not save the project index.")
        return project

    def rescan(self, project_id: str) -> dict[str, Any]:
        project = self.db.get_project(project_id)
        if not project:
            raise ProjectScanError("Project not found.")
        return self.scan(project["root_path"])

    def read_file(self, project: dict[str, Any], path: str, max_chars: int = 200_000) -> dict[str, Any]:
        return read_project_file(project, path, max_chars=max_chars)

    def search(self, project: dict[str, Any], query: str, limit: int = 50) -> list[dict[str, Any]]:
        return search_project(project, query, limit=limit)
