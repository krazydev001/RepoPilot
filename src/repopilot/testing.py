"""Test framework detection, permission-gated execution and result parsing."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

from .db import Database, now_iso
from .permissions import PermissionDenied, require_test_approval
from .projects.scanner import ProjectScanError, read_project_file

MAX_OUTPUT = 1_000_000


def _which(name: str) -> str | None:
    return shutil.which(name)


def _read_named(project: dict[str, Any], name: str) -> str:
    index = project.get("index") or {}
    for file in index.get("files") or []:
        if Path(file["path"]).name == name and not file.get("binary") and not file.get("too_large"):
            try:
                return read_project_file(project, file["path"], max_chars=200_000)["content"]
            except ProjectScanError:
                return ""
    return ""


def _has_file(project: dict[str, Any], name: str) -> bool:
    index = project.get("index") or {}
    return any(Path(file["path"]).name == name for file in index.get("files") or [])


def _has_test_files(project: dict[str, Any], suffixes: set[str] | None = None) -> bool:
    index = project.get("index") or {}
    for file in index.get("files") or []:
        path = file["path"].lower()
        if suffixes and Path(path).suffix.lower() not in suffixes:
            continue
        name = Path(path).name
        if (
            "/tests/" in f"/{path}"
            or "/test/" in f"/{path}"
            or "/__tests__/" in f"/{path}"
            or name.startswith("test_")
            or name.endswith("_test.py")
            or ".test." in name
            or ".spec." in name
            or name.endswith("test.java")
        ):
            return True
    return False


def _plan(
    *,
    language: str,
    framework: str,
    command: str,
    argv: list[str],
    available: bool,
    reason: str,
    shell: bool = False,
    notes: str = "",
    requires_install: bool = False,
) -> dict[str, Any]:
    return {
        "id": f"{language.lower().replace(' ', '-')}-{framework.lower().replace(' ', '-')}",
        "language": language,
        "framework": framework,
        "command": command,
        "argv": argv,
        "shell": shell,
        "available": available,
        "reason": reason,
        "notes": notes,
        "requires_install": requires_install,
    }


def detect_test_plans(project: dict[str, Any]) -> dict[str, Any]:
    plans: list[dict[str, Any]] = []
    notes: list[str] = []
    index = project.get("index") or {}
    files = index.get("files") or []
    names = {Path(file["path"]).name for file in files}

    python_tests = _has_test_files(project, {".py"})
    pytest_config = "pytest.ini" in names or "tox.ini" in names
    pyproject = _read_named(project, "pyproject.toml")
    requirements = _read_named(project, "requirements.txt") + "\n" + _read_named(project, "requirements-dev.txt")
    pytest_evidence = (
        "pytest" in pyproject.lower()
        or "pytest" in requirements.lower()
        or pytest_config
    )
    if pytest_evidence:
        plans.append(
            _plan(
                language="Python",
                framework="pytest",
                command="python -m pytest -q",
                argv=[sys.executable, "-m", "pytest", "-q"],
                available=Path(sys.executable).exists(),
                reason="pytest dependency or configuration detected.",
                notes="Dependencies are not installed automatically.",
            )
        )
    elif python_tests:
        plans.append(
            _plan(
                language="Python",
                framework="unittest",
                command="python -m unittest discover -v",
                argv=[sys.executable, "-m", "unittest", "discover", "-v"],
                available=Path(sys.executable).exists(),
                reason="Python test files detected; pytest is not configured.",
            )
        )

    package_text = _read_named(project, "package.json")
    if package_text:
        try:
            package = json.loads(package_text)
        except ValueError:
            package = {}
        scripts = package.get("scripts") if isinstance(package, dict) else {}
        if isinstance(scripts, dict) and scripts.get("test"):
            manager = "npm"
            if "pnpm-lock.yaml" in names:
                manager = "pnpm"
            elif "yarn.lock" in names:
                manager = "yarn"
            elif "bun.lockb" in names:
                manager = "bun"
            command = f"{manager} test" if manager != "bun" else "bun test"
            plans.append(
                _plan(
                    language="JavaScript/TypeScript",
                    framework=manager,
                    command=command,
                    argv=[manager, "test"] if manager != "bun" else ["bun", "test"],
                    available=_which(manager) is not None,
                    reason=(
                        f"package.json defines a test script and {manager} is the detected "
                        "package manager."
                    ),
                    shell=True,
                    notes=(
                        "The test script is project-defined. It can modify files; review it "
                        "before approving."
                    ),
                    requires_install=not _has_file(project, "node_modules"),
                )
            )
        elif _has_test_files(project, {".js", ".jsx", ".ts", ".tsx"}):
            notes.append("JavaScript test files exist but package.json has no test script.")
        elif "jest" in (package_text + json.dumps(scripts)).lower():
            plans.append(
                _plan(
                    language="JavaScript/TypeScript",
                    framework="Jest",
                    command="npx jest",
                    argv=["npx", "jest"],
                    available=_which("npx") is not None,
                    reason="Jest dependency detected without a test script.",
                    shell=True,
                )
            )

    if "pom.xml" in names:
        plans.append(
            _plan(
                language="Java",
                framework="Maven",
                command="mvn test",
                argv=["mvn", "test"],
                available=_which("mvn") is not None,
                reason="pom.xml detected.",
                shell=True,
            )
        )
    if "gradlew" in names or "gradlew.bat" in names:
        wrapper = "gradlew.bat" if os.name == "nt" and "gradlew.bat" in names else "gradlew"
        plans.append(
            _plan(
                language="Java/Kotlin",
                framework="Gradle",
                command=f"{wrapper} test",
                argv=[wrapper, "test"],
                available=True,
                reason="Gradle wrapper detected.",
                shell=True,
            )
        )
    elif "build.gradle" in names or "build.gradle.kts" in names:
        plans.append(
            _plan(
                language="Java/Kotlin",
                framework="Gradle",
                command="gradle test",
                argv=["gradle", "test"],
                available=_which("gradle") is not None,
                reason="Gradle build file detected.",
                shell=True,
            )
        )

    if "Cargo.toml" in names:
        plans.append(
            _plan(
                language="Rust",
                framework="Cargo",
                command="cargo test",
                argv=["cargo", "test"],
                available=_which("cargo") is not None,
                reason="Cargo.toml detected.",
            )
        )
    if "go.mod" in names:
        plans.append(
            _plan(
                language="Go",
                framework="go test",
                command="go test ./...",
                argv=["go", "test", "./..."],
                available=_which("go") is not None,
                reason="go.mod detected.",
            )
        )
    if any(name.endswith((".sln", ".csproj")) for name in names):
        plans.append(
            _plan(
                language="C#",
                framework="dotnet test",
                command="dotnet test",
                argv=["dotnet", "test"],
                available=_which("dotnet") is not None,
                reason=".NET solution/project detected.",
            )
        )
    if "CMakeLists.txt" in names:
        plans.append(
            _plan(
                language="C/C++",
                framework="CTest",
                command="ctest --output-on-failure",
                argv=["ctest", "--output-on-failure"],
                available=_which("ctest") is not None,
                reason="CMakeLists.txt detected. Build the test binaries first if they are not built.",
            )
        )
    makefile = _read_named(project, "Makefile")
    if makefile and re.search(r"^test\s*:", makefile, re.M):
        plans.append(
            _plan(
                language="C/C++/Other",
                framework="Make",
                command="make test",
                argv=["make", "test"],
                available=_which("make") is not None,
                reason="Makefile has a test target.",
                shell=True,
            )
        )
    if "Rakefile" in names:
        plans.append(
            _plan(
                language="Ruby",
                framework="Rake",
                command="bundle exec rake test",
                argv=["bundle", "exec", "rake", "test"],
                available=_which("bundle") is not None,
                reason="Rakefile detected.",
                shell=True,
            )
        )
    elif "Gemfile" in names and _has_test_files(project, {".rb"}):
        plans.append(
            _plan(
                language="Ruby",
                framework="RSpec",
                command="bundle exec rspec",
                argv=["bundle", "exec", "rspec"],
                available=_which("bundle") is not None,
                reason="Gemfile and Ruby specs detected.",
                shell=True,
            )
        )
    if "phpunit.xml" in names or "phpunit.xml.dist" in names:
        plans.append(
            _plan(
                language="PHP",
                framework="PHPUnit",
                command="vendor/bin/phpunit",
                argv=["vendor/bin/phpunit"],
                available=True,
                reason="PHPUnit configuration detected.",
                shell=True,
            )
        )
    composer_text = _read_named(project, "composer.json")
    if composer_text:
        try:
            composer = json.loads(composer_text)
        except ValueError:
            composer = {}
        scripts = composer.get("scripts") if isinstance(composer, dict) else {}
        if isinstance(scripts, dict) and scripts.get("test"):
            plans.append(
                _plan(
                    language="PHP",
                    framework="Composer",
                    command="composer test",
                    argv=["composer", "test"],
                    available=_which("composer") is not None,
                    reason="composer.json defines a test script.",
                    shell=True,
                )
            )

    if not plans:
        notes.append(
            "No supported test configuration was detected. Add tests or a test script before running the test dashboard."
        )
    return {"plans": plans, "notes": notes, "project_id": project.get("id")}


def _safe_env() -> dict[str, str]:
    blocked = re.compile(
        r"(API_KEY|APIKEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|REPOPILOT|OPENAI|ANTHROPIC|GEMINI|DEEPSEEK|OPENROUTER|GROQ|MISTRAL|XAI|NVIDIA)",
        re.I,
    )
    env = {key: value for key, value in os.environ.items() if not blocked.search(key)}
    env.update({"CI": "1", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1", "TERM": "dumb"})
    return env


def _argv_for(plan: dict[str, Any]) -> list[str]:
    if os.name == "nt" and plan.get("shell"):
        return ["cmd.exe", "/d", "/s", "/c", plan["command"]]
    return list(plan["argv"])


def _ignore_for_copy(project: dict[str, Any], db: Database) -> Any:
    ignored = {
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
        "target",
        "coverage",
        ".pytest_cache",
    }
    for value in (db.get_setting("ignored_dirs", "") or "").split(","):
        if value.strip():
            ignored.add(value.strip())

    def ignore(directory: str, names: list[str]) -> list[str]:
        return [name for name in names if name in ignored or name.startswith(".git")]

    return ignore


def parse_test_output(output: str, framework: str, duration: float) -> dict[str, Any]:
    counts = {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    failed_tests: list[str] = []
    parsed = False
    parsed_duration = duration

    def number(pattern: str, default: int = 0) -> int:
        match = re.search(pattern, output, re.I | re.M)
        return int(match.group(1)) if match else default

    if framework in {"pytest", "unittest"} or "pytest" in output.lower():
        passed = number(r"(\d+)\s+passed")
        failed = number(r"(\d+)\s+failed")
        skipped = number(r"(\d+)\s+skipped")
        errors = number(r"(\d+)\s+(?:error|errors)")
        ran = re.search(r"Ran\s+(\d+)\s+tests?\s+in\s+([\d.]+)s", output)
        if ran:
            counts["total"] = int(ran.group(1))
            parsed_duration = float(ran.group(2))
        if passed or failed or skipped or errors:
            counts["passed"] = passed
            counts["failed"] = failed
            counts["skipped"] = skipped
            counts["errors"] = errors
            counts["total"] = counts["total"] or passed + failed + skipped + errors
            parsed = True
        elif ran:
            # unittest prints "Ran N tests" followed by "OK" or
            # "FAILED (failures=..., errors=...)" rather than "N passed".
            failure_match = re.search(r"failures=(\d+)", output, re.I)
            error_match = re.search(r"errors=(\d+)", output, re.I)
            skipped_match = re.search(r"skipped=(\d+)", output, re.I)
            counts["failed"] = int(failure_match.group(1)) if failure_match else 0
            counts["errors"] = int(error_match.group(1)) if error_match else 0
            counts["skipped"] = int(skipped_match.group(1)) if skipped_match else 0
            counts["passed"] = max(
                0,
                counts["total"] - counts["failed"] - counts["errors"] - counts["skipped"],
            )
            parsed = True
        failed_tests = re.findall(r"^(?:FAILED|ERROR)\s+(\S+)", output, re.M)
        failed_tests += re.findall(r"^(?:FAIL|ERROR):\s+(\S+)", output, re.M)
        duration_match = re.search(r"in\s+([\d.]+)s", output)
        if duration_match:
            parsed_duration = float(duration_match.group(1))
    elif framework in {"Jest", "Vitest", "npm", "pnpm", "yarn", "bun"} or "Tests:" in output:
        tests_match = re.search(
            r"Tests:\s+(?:(\d+)\s+failed,\s*)?(?:(\d+)\s+skipped,\s*)?(?:(\d+)\s+passed,\s*)?(\d+)\s+total",
            output,
            re.I,
        )
        if tests_match:
            counts["failed"] = int(tests_match.group(1) or 0)
            counts["skipped"] = int(tests_match.group(2) or 0)
            counts["passed"] = int(tests_match.group(3) or 0)
            counts["total"] = int(tests_match.group(4) or 0)
            parsed = True
        else:
            passed = number(r"Tests\s+(\d+)\s+passed")
            failed = number(r"Tests\s+(\d+)\s+failed")
            if passed or failed:
                counts.update({"passed": passed, "failed": failed, "total": passed + failed})
                parsed = True
        failed_tests = re.findall(r"^\s*(?:●|✕|×)\s+(.+)$", output, re.M)[:100]
        time_match = re.search(r"Time:\s+([\d.]+)\s*s", output, re.I)
        if time_match:
            parsed_duration = float(time_match.group(1))
    elif framework == "Cargo":
        match = re.search(
            r"test result:\s+(\w+)\.\s+(\d+)\s+passed;\s+(\d+)\s+failed;\s+(\d+)\s+ignored",
            output,
            re.I,
        )
        if match:
            counts.update(
                {
                    "passed": int(match.group(2)),
                    "failed": int(match.group(3)),
                    "skipped": int(match.group(4)),
                    "total": int(match.group(2)) + int(match.group(3)) + int(match.group(4)),
                }
            )
            parsed = True
        failed_tests = re.findall(r"^----\s+(.+?)\s+stdout\s+----", output, re.M)
        time_match = re.search(r"finished in ([\d.]+)s", output, re.I)
        if time_match:
            parsed_duration = float(time_match.group(1))
    elif framework == "go test":
        passed = len(re.findall(r"^--- PASS:", output, re.M))
        failed = len(re.findall(r"^--- FAIL:", output, re.M))
        skipped = len(re.findall(r"^--- SKIP:", output, re.M))
        if passed or failed or skipped:
            counts.update(
                {
                    "passed": passed,
                    "failed": failed,
                    "skipped": skipped,
                    "total": passed + failed + skipped,
                }
            )
            parsed = True
        failed_tests = re.findall(r"^--- FAIL:\s+(\S+)", output, re.M)
        time_match = re.search(r"\s([\d.]+)s\s*$", output, re.M)
        if time_match:
            parsed_duration = float(time_match.group(1))
    elif framework == "dotnet test":
        match = re.search(
            r"Failed:\s*(\d+),\s*Passed:\s*(\d+),\s*Skipped:\s*(\d+),\s*Total:\s*(\d+)",
            output,
            re.I,
        )
        if match:
            counts.update(
                {
                    "failed": int(match.group(1)),
                    "passed": int(match.group(2)),
                    "skipped": int(match.group(3)),
                    "total": int(match.group(4)),
                }
            )
            parsed = True
        failed_tests = re.findall(r"^\s*Failed\s+(\S+)", output, re.M)
    if not parsed:
        failed_tests = failed_tests[:100]
    return {
        "counts": counts,
        "failed_tests": list(dict.fromkeys(failed_tests))[:100],
        "duration_seconds": round(parsed_duration, 2),
        "parsed": parsed,
        "raw_only": not parsed,
        "framework": framework,
    }


class TestRunner:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._runs: dict[str, dict[str, Any]] = {}

    async def start(
        self,
        project: dict[str, Any],
        plan: dict[str, Any],
        approved: bool,
        isolated: bool,
        timeout: int,
    ) -> dict[str, Any]:
        require_test_approval(approved)
        if not plan.get("available"):
            raise PermissionDenied(
                f"The command for {plan.get('framework')} is not installed or not available on PATH. "
                "Install it first; RepoPilot does not install dependencies automatically."
            )
        run = self.db.create_test_run(project["id"], plan["command"])
        state = {
            "task": None,
            "proc": None,
            "stop": asyncio.Event(),
            "project": project,
            "plan": plan,
        }
        self._runs[run["id"]] = state
        state["task"] = asyncio.create_task(
            self._execute(run["id"], project, plan, isolated, timeout, state)
        )
        return run

    async def _kill(self, state: dict[str, Any]) -> None:
        proc = state.get("proc")
        if not proc or proc.returncode is not None:
            return
        try:
            if os.name == "nt":
                await asyncio.to_thread(
                    subprocess.run,
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True,
                )
            else:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass

    async def stop(self, run_id: str) -> bool:
        state = self._runs.get(run_id)
        if not state:
            return False
        state["stop"].set()
        await self._kill(state)
        return True

    async def _execute(
        self,
        run_id: str,
        project: dict[str, Any],
        plan: dict[str, Any],
        isolated: bool,
        timeout: int,
        state: dict[str, Any],
    ) -> None:
        workdir = Path(project["root_path"])
        temp_dir: Path | None = None
        output_parts: list[str] = []
        output_size = 0
        started = time.perf_counter()
        timed_out = False
        stopped = False
        exit_code: int | None = None
        try:
            if isolated:
                temp_dir = Path(tempfile.mkdtemp(prefix="repopilot-test-"))
                target = temp_dir / workdir.name
                await asyncio.to_thread(
                    shutil.copytree,
                    workdir,
                    target,
                    ignore=_ignore_for_copy(project, self.db),
                    dirs_exist_ok=True,
                )
                workdir = target
            argv = _argv_for(plan)
            env = _safe_env()
            creationflags = 0
            if os.name == "nt":
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(workdir),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                creationflags=creationflags,
                start_new_session=os.name != "nt",
            )
            state["proc"] = proc
            deadline = started + timeout
            line_count = 0
            assert proc.stdout is not None
            while True:
                if state["stop"].is_set():
                    stopped = True
                    await self._kill(state)
                    break
                if time.perf_counter() > deadline:
                    timed_out = True
                    await self._kill(state)
                    break
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if not line:
                    break
                text = line.decode("utf-8", errors="replace")
                line_count += 1
                if output_size < MAX_OUTPUT:
                    output_parts.append(text)
                    output_size += len(text)
                if line_count % 20 == 0:
                    self.db.update_test_run(run_id, output="".join(output_parts))
            try:
                exit_code = await asyncio.wait_for(proc.wait(), timeout=10)
            except asyncio.TimeoutError:
                await self._kill(state)
                exit_code = proc.returncode
        except Exception as exc:  # pragma: no cover - defensive
            output_parts.append(f"\n[RepoPilot] Test runner error: {exc}\n")
            output_parts.append(traceback.format_exc())
        finally:
            if temp_dir:
                await asyncio.to_thread(shutil.rmtree, temp_dir, True)
            output = "".join(output_parts)
            duration = time.perf_counter() - started
            parsed = parse_test_output(output, plan.get("framework", ""), duration)
            counts = parsed["counts"]
            if stopped:
                status = "stopped"
            elif timed_out:
                status = "timeout"
            elif exit_code == 0 and counts.get("failed", 0) == 0 and counts.get("errors", 0) == 0:
                status = "passed"
            else:
                status = "failed"
            report = {
                "run_id": run_id,
                "project_id": project.get("id"),
                "command": plan.get("command"),
                "framework": plan.get("framework"),
                "language": plan.get("language"),
                "status": status,
                "exit_code": exit_code,
                "duration_seconds": round(duration, 2),
                "counts": counts,
                "failed_tests": parsed["failed_tests"],
                "parsed": parsed["parsed"],
                "raw_only": parsed["raw_only"],
                "isolated": isolated,
                "cwd": str(workdir),
                "timed_out": timed_out,
                "stopped": stopped,
                "finished_at": now_iso(),
                "note": (
                    "The runner could not parse test totals from this output; the raw terminal output is shown."
                    if parsed["raw_only"]
                    else ""
                ),
            }
            self.db.update_test_run(
                run_id,
                status=status,
                report=report,
                output=output,
                finished=True,
            )
            self._runs.pop(run_id, None)
