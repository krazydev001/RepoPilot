"""Project scanning and safe file access.

The scanner never follows symlinks outside the selected root and never reads
secret-looking files into project context. It records metadata for every
readable file, detects languages/frameworks/dependencies/tests, and builds a
file tree for the UI.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

DEFAULT_IGNORED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "build",
    "dist",
    ".idea",
    ".vscode",
    ".next",
    ".turbo",
    "target",
    "bin",
    "obj",
    "coverage",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "vendor",
    ".cache",
    ".parcel-cache",
    ".svelte-kit",
    ".repopilot",
    ".venv",
    # The bundled evaluation pack contains deliberate prompt-injection traps.
    # It is never project material, so it is never scanned or sent to a model.
    "agentware-trap-pack",
}

DEFAULT_IGNORED_FILES = {
    ".env",
    ".env.local",
    ".env.production",
    "*.pem",
    "*.key",
    "id_rsa",
    "*.pfx",
    "*.p12",
    "*.crt",
    "*.log",
    "Thumbs.db",
    ".DS_Store",
}

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".bmp",
    ".tif",
    ".tiff",
    ".svgz",
    ".mp3",
    ".wav",
    ".ogg",
    ".flac",
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".webm",
    ".zip",
    ".gz",
    ".tar",
    ".bz2",
    ".7z",
    ".rar",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".ttf",
    ".otf",
    ".woff",
    ".woff2",
    ".eot",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".bin",
    ".o",
    ".obj",
    ".a",
    ".lib",
    ".class",
    ".jar",
    ".war",
    ".pyc",
    ".pyo",
    ".wasm",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".mdb",
    ".DS_Store",
}

LANGUAGE_BY_EXT = {
    ".py": "Python",
    ".pyw": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".hh": "C++",
    ".cs": "C#",
    ".rs": "Rust",
    ".go": "Go",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sass": "Sass",
    ".less": "Less",
    ".json": "JSON",
    ".jsonc": "JSON",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".md": "Markdown",
    ".mdx": "MDX",
    ".xml": "XML",
    ".sql": "SQL",
    ".sh": "Shell",
    ".bash": "Shell",
    ".zsh": "Shell",
    ".ps1": "PowerShell",
    ".bat": "Batch",
    ".cmd": "Batch",
    ".rb": "Ruby",
    ".php": "PHP",
    ".swift": "Swift",
    ".dart": "Dart",
    ".lua": "Lua",
    ".r": "R",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".toml": "TOML",
    ".ini": "INI",
    ".cfg": "INI",
    ".conf": "Config",
    ".properties": "Properties",
    ".gradle": "Gradle",
    ".csproj": "XML",
    ".sln": "Solution",
    ".dockerfile": "Dockerfile",
    ".tf": "Terraform",
    ".hcl": "HCL",
    ".proto": "Protobuf",
    ".graphql": "GraphQL",
    ".gql": "GraphQL",
    ".txt": "Text",
    ".csv": "CSV",
    ".lock": "Lockfile",
}

CONFIG_NAMES = {
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lockb",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "setup.py",
    "setup.cfg",
    "Pipfile",
    "poetry.lock",
    "Cargo.toml",
    "Cargo.lock",
    "go.mod",
    "go.sum",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "composer.json",
    "Gemfile",
    "Gemfile.lock",
    "CMakeLists.txt",
    "Makefile",
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    ".gitignore",
    ".dockerignore",
    "tsconfig.json",
    "vite.config.ts",
    "vite.config.js",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
    "angular.json",
    "svelte.config.js",
    "nuxt.config.ts",
    "nuxt.config.js",
    "pytest.ini",
    "tox.ini",
    "jest.config.js",
    "jest.config.ts",
    "vitest.config.ts",
    "vitest.config.js",
    "playwright.config.ts",
    "playwright.config.js",
}

SECRET_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
}
SECRET_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".crt"}

MAX_INDEX_FILES = 10_000
MAX_CONTENT_INDEX_BYTES = 1_000_000
MAX_IMPORT_BYTES = 300_000
MAX_HASH_BYTES = 2_000_000


class ProjectScanError(RuntimeError):
    pass


def _split_setting(value: str | Iterable[str] | None) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {part.strip() for part in value.split(",") if part.strip()}
    return {str(part).strip() for part in value if str(part).strip()}


def _matches(name: str, patterns: set[str]) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern.lower()) for pattern in patterns)


def _is_secret(name: str) -> bool:
    lowered = name.lower()
    if lowered in SECRET_NAMES:
        return True
    return any(lowered.endswith(suffix) for suffix in SECRET_SUFFIXES)


def _language_for(path: Path) -> str:
    if path.name.lower() in {"dockerfile", "makefile", "gemfile", "rakefile", "procfile"}:
        return path.name.title()
    return LANGUAGE_BY_EXT.get(path.suffix.lower(), "Other")


def _read_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        return handle.read(limit)


def _decode_text(data: bytes) -> str | None:
    if not data:
        return ""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in data[:8192]:
        return None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _looks_binary(path: Path, extension: str) -> bool:
    if extension in BINARY_EXTENSIONS:
        return True
    try:
        sample = _read_bytes(path, 8192)
    except OSError:
        return True
    return b"\x00" in sample


def _imports_for(path: Path, text: str) -> list[str]:
    suffix = path.suffix.lower()
    imports: set[str] = set()
    if suffix in {".py", ".pyw"}:
        for match in re.finditer(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", text, re.M):
            value = match.group(1) or match.group(2)
            if value:
                imports.add(value.split(".")[0])
    elif suffix in {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte"}:
        for match in re.finditer(r"""(?:from\s+|require\s*\(\s*)['"]([^'"]+)['"]""", text):
            value = match.group(1)
            if value:
                imports.add(value)
    elif suffix == ".go":
        for match in re.finditer(r'"([\w./-]+)"', text):
            value = match.group(1)
            if "/" in value:
                imports.add(value)
    elif suffix == ".rs":
        for match in re.finditer(r"^\s*use\s+([\w:]+)", text, re.M):
            imports.add(match.group(1).split("::")[0])
    elif suffix in {".java", ".kt", ".kts", ".cs"}:
        for match in re.finditer(r"^\s*import\s+([\w.]+);?", text, re.M):
            imports.add(match.group(1))
    return sorted(imports)[:80]


def _parse_json(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def _parse_toml(text: str) -> dict[str, Any]:
    try:
        value = tomllib.loads(text)
        return value if isinstance(value, dict) else {}
    except (ValueError, tomllib.TOMLDecodeError):
        return {}


def _dependency_names(values: Any) -> list[str]:
    if isinstance(values, dict):
        return sorted(str(key) for key in values.keys())
    if isinstance(values, list):
        result: list[str] = []
        for item in values:
            if isinstance(item, str):
                name = re.split(r"[<>=!~\[\s]", item.strip(), maxsplit=1)[0]
                if name:
                    result.append(name)
        return sorted(set(result))
    return []


def _detect_dependencies(configs: dict[str, str]) -> dict[str, list[str]]:
    dependencies: dict[str, list[str]] = {}
    package_text = configs.get("package.json")
    if package_text:
        package = _parse_json(package_text)
        names = set(_dependency_names(package.get("dependencies")))
        names.update(_dependency_names(package.get("devDependencies")))
        names.update(_dependency_names(package.get("peerDependencies")))
        if names:
            dependencies["npm"] = sorted(names)
    for name in ("requirements.txt", "requirements-dev.txt"):
        text = configs.get(name)
        if text:
            values: list[str] = []
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("-"):
                    continue
                dep = re.split(r"[<>=!~\[\s;]", line, maxsplit=1)[0]
                if dep:
                    values.append(dep)
            if values:
                dependencies.setdefault("pip", []).extend(values)
    pyproject = configs.get("pyproject.toml")
    if pyproject:
        parsed = _parse_toml(pyproject)
        project = parsed.get("project") or {}
        values = _dependency_names(project.get("dependencies"))
        optional = project.get("optional-dependencies") or {}
        if isinstance(optional, dict):
            for group in optional.values():
                values.extend(_dependency_names(group))
        poetry = (parsed.get("tool") or {}).get("poetry") or {}
        values.extend(_dependency_names(poetry.get("dependencies")))
        if values:
            dependencies.setdefault("pip", []).extend(values)
    cargo = configs.get("Cargo.toml")
    if cargo:
        parsed = _parse_toml(cargo)
        values = _dependency_names(parsed.get("dependencies"))
        values.extend(_dependency_names(parsed.get("dev-dependencies")))
        if values:
            dependencies["cargo"] = sorted(set(values))
    go_mod = configs.get("go.mod")
    if go_mod:
        values = re.findall(r"^\s*([\w./-]+\.[\w./-]+)\s+v", go_mod, re.M)
        if values:
            dependencies["go"] = sorted(set(values))
    pom = configs.get("pom.xml")
    if pom:
        values = re.findall(r"<artifactId>([^<]+)</artifactId>", pom)
        if values:
            dependencies["maven"] = sorted(set(values))
    composer = configs.get("composer.json")
    if composer:
        parsed = _parse_json(composer)
        values = _dependency_names(parsed.get("require"))
        values.extend(_dependency_names(parsed.get("require-dev")))
        if values:
            dependencies["composer"] = sorted(set(values))
    gemfile = configs.get("Gemfile")
    if gemfile:
        values = re.findall(r"""^\s*gem\s+['"]([^'"]+)['"]""", gemfile, re.M)
        if values:
            dependencies["bundler"] = sorted(set(values))
    for key, values in dependencies.items():
        dependencies[key] = sorted(set(values))
    return dependencies


def _detect_frameworks(files: list[dict[str, Any]], configs: dict[str, str], dependencies: dict[str, list[str]]) -> list[dict[str, str]]:
    found: dict[str, str] = {}
    all_deps = {name.lower() for values in dependencies.values() for name in values}
    paths = {file["path"].lower() for file in files}
    names = {Path(path).name.lower() for path in paths}

    def add(name: str, evidence: str) -> None:
        found.setdefault(name, evidence)

    if "next" in all_deps or any(name.startswith("next.config.") for name in names):
        add("Next.js", "next dependency/config")
    if "react" in all_deps:
        add("React", "react dependency")
    if "vue" in all_deps:
        add("Vue", "vue dependency")
    if "nuxt" in all_deps:
        add("Nuxt", "nuxt dependency")
    if "svelte" in all_deps or "@sveltejs/kit" in all_deps:
        add("Svelte", "svelte dependency")
    if "@angular/core" in all_deps or "angular.json" in names:
        add("Angular", "Angular dependency/config")
    if "vite" in all_deps or any(name.startswith("vite.config.") for name in names):
        add("Vite", "vite dependency/config")
    if "express" in all_deps:
        add("Express", "express dependency")
    if "@nestjs/core" in all_deps:
        add("NestJS", "NestJS dependency")
    if "fastapi" in all_deps:
        add("FastAPI", "fastapi dependency")
    if "django" in all_deps or "manage.py" in names:
        add("Django", "django dependency/manage.py")
    if "flask" in all_deps:
        add("Flask", "flask dependency")
    if "sqlalchemy" in all_deps:
        add("SQLAlchemy", "sqlalchemy dependency")
    if "pydantic" in all_deps:
        add("Pydantic", "pydantic dependency")
    if "streamlit" in all_deps:
        add("Streamlit", "streamlit dependency")
    if "pytest" in all_deps or "pytest.ini" in names:
        add("pytest", "pytest dependency/config")
    if "jest" in all_deps or any(name.startswith("jest.config.") for name in names):
        add("Jest", "jest dependency/config")
    if "vitest" in all_deps or any(name.startswith("vitest.config.") for name in names):
        add("Vitest", "vitest dependency/config")
    if "@playwright/test" in all_deps:
        add("Playwright", "playwright dependency")
    if "cypress" in all_deps:
        add("Cypress", "cypress dependency")
    if "spring-boot" in all_deps or "spring-boot-starter" in all_deps:
        add("Spring Boot", "Spring dependency")
    if "tokio" in all_deps and ("axum" in all_deps or "actix-web" in all_deps or "rocket" in all_deps):
        add("Rust web service", "tokio + web framework")
    if "gin-gonic/gin" in all_deps or any("gin-gonic" in dep for dep in all_deps):
        add("Gin", "gin dependency")
    if "laravel/framework" in all_deps:
        add("Laravel", "laravel dependency")
    if "rails" in all_deps:
        add("Rails", "rails dependency")
    if "dockerfile" in names:
        add("Docker", "Dockerfile")
    if any(path.startswith(".github/workflows/") for path in paths):
        add("GitHub Actions", ".github/workflows")
    return [{"name": key, "evidence": value} for key, value in sorted(found.items())]


def _detect_entry_points(files: list[dict[str, Any]], configs: dict[str, str]) -> list[str]:
    paths = [file["path"] for file in files]
    candidates = [
        "main.py",
        "app.py",
        "src/main.py",
        "src/app.py",
        "manage.py",
        "wsgi.py",
        "asgi.py",
        "index.js",
        "index.ts",
        "src/index.js",
        "src/index.ts",
        "src/main.ts",
        "src/main.tsx",
        "src/App.tsx",
        "src/App.jsx",
        "server.js",
        "server.ts",
        "main.go",
        "cmd/main.go",
        "src/main.rs",
        "Program.cs",
        "src/Program.cs",
        "Main.java",
        "src/Main.java",
    ]
    found: list[str] = [candidate for candidate in candidates if candidate in paths]
    package_text = configs.get("package.json")
    if package_text:
        package = _parse_json(package_text)
        for key in ("main", "module", "bin"):
            value = package.get(key)
            if isinstance(value, str) and value in paths and value not in found:
                found.append(value)
            elif isinstance(value, dict):
                for item in value.values():
                    if isinstance(item, str) and item in paths and item not in found:
                        found.append(item)
    pyproject = configs.get("pyproject.toml")
    if pyproject:
        parsed = _parse_toml(pyproject)
        scripts = (parsed.get("project") or {}).get("scripts") or {}
        if isinstance(scripts, dict):
            for value in scripts.values():
                if isinstance(value, str):
                    module = value.split(":")[0].replace(".", "/")
                    for suffix in (".py", "/__main__.py"):
                        candidate = module + suffix
                        if candidate in paths and candidate not in found:
                            found.append(candidate)
    return found[:20]


def _detect_tests(files: list[dict[str, Any]]) -> list[str]:
    result: list[str] = []
    for file in files:
        path = file["path"]
        name = Path(path).name.lower()
        lowered = path.lower()
        if (
            "/tests/" in f"/{lowered}"
            or "/test/" in f"/{lowered}"
            or "/__tests__/" in f"/{lowered}"
            or name.startswith("test_")
            or name.endswith("_test.py")
            or ".test." in name
            or ".spec." in name
            or name.endswith("test.java")
        ):
            result.append(path)
    return sorted(set(result))[:200]


def _build_tree(root_name: str, files: list[dict[str, Any]]) -> dict[str, Any]:
    root: dict[str, Any] = {
        "name": root_name,
        "path": "",
        "type": "directory",
        "children": {},
    }
    for file in files:
        parts = [part for part in file["path"].split("/") if part]
        node = root
        for index, part in enumerate(parts):
            is_file = index == len(parts) - 1
            if is_file:
                node["children"][part] = {
                    "name": part,
                    "path": file["path"],
                    "type": "file",
                    "size": file["size"],
                    "language": file["language"],
                    "binary": file["binary"],
                    "too_large": file["too_large"],
                }
            else:
                child = node["children"].get(part)
                if not child:
                    child = {
                        "name": part,
                        "path": "/".join(parts[: index + 1]),
                        "type": "directory",
                        "children": {},
                    }
                    node["children"][part] = child
                node = child

    def finalize(node: dict[str, Any]) -> dict[str, Any]:
        children = list(node.get("children", {}).values())
        for child in children:
            if child.get("type") == "directory":
                finalize(child)
        children.sort(key=lambda item: (item.get("type") != "directory", item.get("name", "").lower()))
        node["children"] = children
        return node

    return finalize(root)


def _architecture(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for file in files:
        parts = file["path"].split("/")
        key = parts[0] if len(parts) > 1 else "(root)"
        bucket = buckets.setdefault(key, {"name": key, "files": 0, "bytes": 0, "languages": {}})
        bucket["files"] += 1
        bucket["bytes"] += file["size"]
        language = file["language"]
        bucket["languages"][language] = bucket["languages"].get(language, 0) + 1
    return sorted(buckets.values(), key=lambda item: item["files"], reverse=True)[:30]


def _summary(index: dict[str, Any]) -> str:
    stats = index["stats"]
    languages = index["language_stats"]
    top_languages = sorted(languages.items(), key=lambda item: item[1]["bytes"], reverse=True)[:8]
    frameworks = [item["name"] for item in index["frameworks"]]
    dependencies = index["dependencies"]
    dep_parts = [f"{manager}: {', '.join(names[:12])}" for manager, names in dependencies.items() if names]
    lines = [
        f"# Project: {index['name']}",
        f"Root: {index['root_path']}",
        f"Files: {stats['total_files']} total, {stats['text_files']} text, {stats['binary_files']} binary, {stats['too_large_files']} too large.",
        f"Size: {stats['total_bytes']:,} bytes.",
        f"Languages: " + (", ".join(f"{name} ({data['files']} files)" for name, data in top_languages) or "none detected"),
        f"Frameworks: " + (", ".join(frameworks) or "none detected"),
        f"Entry points: " + (", ".join(index["entry_points"]) or "none detected"),
        f"Tests: {len(index['tests'])} test files detected.",
        f"Dependencies: " + ("; ".join(dep_parts) or "none detected"),
        "Architecture: " + ("; ".join(f"{item['name']} ({item['files']} files)" for item in index["architecture"][:10]) or "flat project"),
    ]
    if index["duplicates"]:
        lines.append(f"Duplicate groups: {len(index['duplicates'])}.")
    if index["errors"]:
        lines.append(f"Scan warnings: {len(index['errors'])} unreadable paths.")
    return "\n".join(lines)


def _configs_from_files(root: Path, files: list[dict[str, Any]]) -> dict[str, str]:
    configs: dict[str, str] = {}
    for file in files:
        name = Path(file["path"]).name
        if name not in CONFIG_NAMES and not file["path"].startswith(".github/workflows/"):
            continue
        if file["binary"] or file["too_large"]:
            continue
        target = (root / file["path"]).resolve()
        try:
            data = _read_bytes(target, 60_000)
        except OSError:
            continue
        text = _decode_text(data)
        if text is not None:
            configs[name] = text
    return configs


def scan_project(root_path: str, settings: dict[str, str] | None = None) -> dict[str, Any]:
    settings = settings or {}
    ignored_dirs = DEFAULT_IGNORED_DIRS | _split_setting(settings.get("ignored_dirs"))
    ignored_files = DEFAULT_IGNORED_FILES | _split_setting(settings.get("ignored_files"))
    try:
        max_file_bytes = int(settings.get("max_file_bytes") or MAX_CONTENT_INDEX_BYTES)
    except ValueError:
        max_file_bytes = MAX_CONTENT_INDEX_BYTES
    max_file_bytes = max(1024, min(max_file_bytes, 10_000_000))

    root = Path(root_path).expanduser()
    try:
        root = root.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ProjectScanError(f"Project path is invalid or inaccessible: {root_path}") from exc
    if not root.is_dir():
        raise ProjectScanError(f"Project path is not a directory: {root}")

    files: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    total_bytes = 0
    language_stats: dict[str, dict[str, int]] = {}
    hashes: dict[str, list[dict[str, Any]]] = {}

    for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = [
            name
            for name in dirnames
            if name not in ignored_dirs and not name.startswith(".git")
        ]
        current_path = Path(current)
        for name in filenames:
            if _matches(name, ignored_files):
                continue
            target = current_path / name
            try:
                if target.is_symlink():
                    resolved = target.resolve()
                    if not resolved.is_relative_to(root):
                        continue
                    target = resolved
                stat = target.stat()
            except (OSError, RuntimeError) as exc:
                errors.append({"path": str(target), "error": str(exc)[:300]})
                continue
            if not target.is_file():
                continue
            relative = target.relative_to(root).as_posix()
            extension = target.suffix.lower()
            language = _language_for(target)
            binary = _looks_binary(target, extension)
            too_large = stat.st_size > max_file_bytes
            text: str | None = None
            if not binary and not too_large:
                try:
                    data = _read_bytes(target, max_file_bytes + 1)
                except OSError as exc:
                    errors.append({"path": relative, "error": str(exc)[:300]})
                    data = b""
                text = _decode_text(data)
                if text is None:
                    binary = True
            if binary:
                too_large = False
            lines = text.count("\n") + 1 if text is not None else 0
            imports: list[str] = []
            if text is not None and stat.st_size <= MAX_IMPORT_BYTES:
                imports = _imports_for(target, text)
            digest: str | None = None
            if stat.st_size <= MAX_HASH_BYTES:
                try:
                    digest = hashlib.sha256(_read_bytes(target, MAX_HASH_BYTES)).hexdigest()
                except OSError:
                    digest = None
            file_record = {
                "path": relative,
                "name": name,
                "size": stat.st_size,
                "language": language,
                "binary": binary,
                "too_large": too_large,
                "lines": lines,
                "imports": imports,
                "sha256": digest,
            }
            files.append(file_record)
            total_bytes += stat.st_size
            bucket = language_stats.setdefault(language, {"files": 0, "bytes": 0})
            bucket["files"] += 1
            bucket["bytes"] += stat.st_size
            if digest:
                hashes.setdefault(digest, []).append(file_record)
            if len(files) >= MAX_INDEX_FILES:
                errors.append(
                    {
                        "path": str(root),
                        "error": f"File limit {MAX_INDEX_FILES} reached; scan stopped early.",
                    }
                )
                break
        if len(files) >= MAX_INDEX_FILES:
            break

    files.sort(key=lambda item: item["path"].lower())
    configs = _configs_from_files(root, files)
    dependencies = _detect_dependencies(configs)
    frameworks = _detect_frameworks(files, configs, dependencies)
    entry_points = _detect_entry_points(files, configs)
    tests = _detect_tests(files)
    duplicates = [
        {
            "sha256": digest,
            "size": items[0]["size"],
            "paths": [item["path"] for item in items],
        }
        for digest, items in hashes.items()
        if len(items) > 1
    ]
    duplicates.sort(key=lambda item: item["size"], reverse=True)
    important = list(dict.fromkeys(entry_points + tests[:10] + [path for path in configs if path in {Path(f["path"]).name for f in files}]))
    for file in sorted(files, key=lambda item: item["lines"], reverse=True):
        if file["language"] not in {"Text", "JSON", "YAML", "Markdown", "Other", "Lockfile"} and file["path"] not in important:
            important.append(file["path"])
        if len(important) >= 30:
            break

    index: dict[str, Any] = {
        "name": root.name,
        "root_path": str(root),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": files,
        "file_tree": _build_tree(root.name, files),
        "stats": {
            "total_files": len(files),
            "text_files": sum(1 for file in files if not file["binary"]),
            "binary_files": sum(1 for file in files if file["binary"]),
            "too_large_files": sum(1 for file in files if file["too_large"]),
            "total_bytes": total_bytes,
            "total_lines": sum(file["lines"] for file in files),
        },
        "language_stats": dict(sorted(language_stats.items(), key=lambda item: item[1]["bytes"], reverse=True)),
        "dependencies": dependencies,
        "frameworks": frameworks,
        "entry_points": entry_points,
        "tests": tests,
        "important_files": important,
        "architecture": _architecture(files),
        "duplicates": duplicates[:100],
        "errors": errors[:50],
        "config_files": sorted(configs.keys()),
        "truncated": len(files) >= MAX_INDEX_FILES,
    }
    index["summary"] = _summary(index)
    return index


def _safe_target(project: dict[str, Any], relative_path: str) -> Path:
    root = Path(str(project["root_path"])).resolve()
    candidate = (root / relative_path).resolve()
    if not candidate.is_relative_to(root):
        raise ProjectScanError("Path escapes the selected project directory.")
    return candidate


def read_project_file(project: dict[str, Any], relative_path: str, max_chars: int = 200_000) -> dict[str, Any]:
    relative_path = relative_path.replace("\\", "/").lstrip("/")
    if _is_secret(Path(relative_path).name):
        raise ProjectScanError("Secret-looking files are not read into context.")
    target = _safe_target(project, relative_path)
    if not target.is_file():
        raise ProjectScanError(f"File not found: {relative_path}")
    if target.stat().st_size > max(2_000_000, max_chars * 4):
        raise ProjectScanError("File is too large to open safely.")
    try:
        data = _read_bytes(target, max_chars * 4)
    except OSError as exc:
        raise ProjectScanError(f"Could not read {relative_path}: {exc}") from exc
    text = _decode_text(data)
    if text is None:
        raise ProjectScanError("This looks like a binary file.")
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars] + "\n\n[truncated]"
    return {
        "path": relative_path,
        "content": text,
        "size": target.stat().st_size,
        "language": _language_for(target),
        "lines": text.count("\n") + 1,
        "truncated": truncated,
    }


def search_project(project: dict[str, Any], query: str, limit: int = 50) -> list[dict[str, Any]]:
    query = query.strip()
    if not query:
        return []
    lowered = query.lower()
    matches: list[dict[str, Any]] = []
    files = (project.get("index") or {}).get("files") or []
    for file in files:
        if len(matches) >= limit:
            break
        if file.get("binary") or file.get("too_large"):
            continue
        try:
            content = read_project_file(project, file["path"], max_chars=500_000)["content"]
        except ProjectScanError:
            continue
        for line_number, line in enumerate(content.splitlines(), start=1):
            if lowered in line.lower():
                matches.append(
                    {
                        "path": file["path"],
                        "line": line_number,
                        "snippet": line.strip()[:400],
                        "language": file.get("language", "Text"),
                    }
                )
                if len(matches) >= limit:
                    break
    return matches
