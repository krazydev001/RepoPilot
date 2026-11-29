# RepoPilot — Development Status

Last updated: 2026-11-29 (independent audit pass)

This document records the state of the repository, what was already present,
what was fixed during the current session, and what remains. Claims below are
limited to work that was actually run and observed.

## Stack and layout

- Python 3.11+ (this machine runs 3.14.7), PySide6 (Qt 6), SQLite, httpx,
  GitPython, Pygments, official MCP Python SDK.
- Entry point: `main.py` → `ui/app.py:run()`; alternate CLI flags
  `--create-db` and `--mcp-server`.
- `src/repopilot/` — backend: `db.py` (schema v4, migrations, build configs and
  build sessions), `build*.py` (config, planner schema/prompts/agent channels,
  orchestration engine), `chat.py`, `testing.py` (internal test engine),
  `workspace.py` (validated file adapter), `providers/`, `mcp/`, `projects/`,
  `security/`, `permissions.py`.
- `ui/` — PySide6 interface: `main_window.py` (shell + routing), `icon_rail.py`,
  `sidebar.py`, `chat_page.py`, `chat_view.py`, `composer.py`, `build_page.py`,
  `build_worker.py`, `build_config_dialog.py`, settings pages, `theme.py`,
  `motion.py`, `effects.py`, `widgets.py`.
- `tests/` — pytest suite, PySide6 widgets tested offscreen.

## What already existed before this session

The repository already contained a complete Build workflow and motion system at
commit `90b3e38` ("Add build workflow and cohesive UI motion system"). This
session audited that work rather than duplicating it:

- **Build dashboard**: `ui/build_page.py` with session configuration summary,
  original task, status pill, real progress bar, phase breakdown, agent
  capabilities, execution log, file-change ledger summary, verification summary,
  phase details and report viewer.
- **Planner**: `build_prompts.py` + `build_plan.parse_plan()` — strict JSON
  validation, dependency repair, phase-count correction retry, blockers/risks.
- **Execution engine**: `build_engine.py` — sequential phases, prompt generation,
  MCP agent prompt channel when available, RepoPilot workspace executor fallback,
  validated file application, bounded retries, pause/stop flags, checkpoints.
- **Verification**: test-framework detection through `repopilot.testing`, real
  test runs, syntax checks, model + evidence verdicts, final report.
- **Persistence**: SQLite tables `build_configs` and `build_sessions`
  (`state_json`), resume from the last verified checkpoint.
- **Motion**: `ui/motion.py` (fade/slide/page transitions, pulse, width, progress,
  scroll, press/hover feedback), `ui/effects.py` (ambient background, activity
  dot, toasts), reduced-motion and headless handling.
- **Appearance controls**: `ui/appearance_page.py` with animations, ambient
  effects, animation intensity, dynamic accents, reduce motion, collapsed
  sidebar; persisted in SQLite settings and applied at startup.
- **Testing UI removal**: navigation is Chat / Build / Projects only. The
  standalone Testing page is gone from `main_window`, `icon_rail` and `sidebar`,
  while `repopilot.testing` and approval checks remain available internally and
  to Build verification.

## What was broken

- `tests/test_build.py::test_available_agents_reports_real_detection` failed on a
  clean run (182 passed, 1 failed). `available_agents()` bound `shutil.which` as a
  default argument at import time, so detection could not be substituted and the
  test's monkeypatch had no effect. This was a real testability defect in the
  detection path, not just a stale test.

## What was implemented / changed in this session

1. `src/repopilot/build.py` — `available_agents(..., which=None)` now resolves
   `shutil.which` at call time. Detection remains honest (PATH probe plus user
   config files) and is now substitutable.
2. `tests/test_ui_motion.py` (new, 9 tests) — motion preference plumbing
   (intensity scaling, reduced motion override), offscreen no-animation
   behaviour, Appearance persistence and reload, intensity control enablement,
   disabled-transition safety, state colours, toast states/reuse/placement.
3. `tests/test_build_engine.py` — added a recovery test: a build stopped after a
   verified phase is resumed by a **new** engine instance from the database; the
   completed phase is not re-executed, its files stay, and the checkpoint is only
   cleared after final verification.
4. `DEVELOPMENT_STATUS.md` — this document.

No UI redesign, module rewrite, dependency change, or provider/MCP change was
made. Existing architecture was preserved.

## Database / migrations

No schema change and no version bump. Schema stays at version 4; the build
tables (`build_configs`, `build_sessions`) were already created by the existing
migration path, and `tests/test_migrations.py` still passes.

## Tests executed

Command: `QT_QPA_PLATFORM=offscreen ./.venv/Scripts/python.exe -m pytest -q`

- Before the first pass: **182 passed, 1 failed** (the detection test above).
- After: **196 passed** (0 failed) in ~168 s (193 after the first pass, plus three
  workspace-hardening regression tests from the audit).

Focused runs during the work: `tests/test_ui_motion.py`, `tests/test_build.py`,
`tests/test_build_engine.py` (25 passed after the fix) and
`tests/test_workspace_adapter.py` (9 passed).

Application launch check: `main.py` was started offscreen and was still running
after 9 seconds with empty stderr, confirming the window, pages, MCP autostart
worker and database initialisation start without a traceback.

## Verification performed

- Offscreen `MainWindow` construction and routing: Chat, Build, Projects and
  project details pages are present; icon rail exposes Chat / Build / Projects;
  `show_page` switches correctly.
- Full automated suite, including Build planner, engine, pause/resume, retry,
  checkpoint/recovery, persistence, verification, failure handling, layout,
  navigation, settings, chat/composer and Testing-removal assertions.

## Not verified (honest limitations)

- No live AI provider request was made (no API keys configured here), so real
  model planning/execution was exercised only through the scripted adapters, the
  local OpenAI-compatible SSE test server, and the existing tests.
- The GUI was launched offscreen only; it was not clicked through on a visible
  desktop, and screenshots were not taken in this session.
- Third-party MCP clients (Claude Code, Cursor, Codex, OpenCode, Kilo Code) are
  not installed here, so agent prompt-tool execution was verified through the
  official SDK/fakes, not each client binary.
- Build runs execute the project's detected test command after the single
  confirmation dialog in `BuildPage.start_build`; there is no per-command
  approval prompt in the Build flow (the MCP-facing test tool keeps its
  single-use approval requirement).

## Quality audit (independent pass, 2026-11-29)

Findings from a full review of the source, tests, database and Git state:

1. **Workspace rollback could corrupt non-UTF-8 files (high).** A failed change
   batch restored backups by decoding them as UTF-8 text with replacement
   characters. Rollback now writes the exact original bytes atomically
   (`_write_bytes`). Regression test: `test_rollback_restores_exact_bytes_for_non_utf8_files`.
2. **Patch output was not size-limited (medium).** `MAX_FILE_BYTES` applied to
   `create`/`update` only, so a patch could write an unbounded file. The cap now
   applies to every operation that produces content. Test:
   `test_patch_output_is_size_capped`.
3. **Case-variant duplicate paths bypassed validation (medium, Windows/macOS).**
   A change set could contain both `app.py` and `APP.py`; validation compared
   exact strings. Duplicates are now compared with `os.path.normcase`. Test:
   `test_case_variant_paths_are_rejected_on_case_insensitive_filesystems`.
4. **Agent detection could not be substituted (low).** `available_agents()` bound
   `shutil.which` at import time; it now resolves at call time.
5. **Build phase badge colours were frozen at import (low).** The accent colour
   and severity palette were captured in a module constant, so the running-phase
   badge kept the startup accent after an appearance change. Colours are now
   resolved per render (`_phase_color`); the `SKIPPED` import became unused and
   was removed.
6. **`info` state had no colour (low).** `theme.state_color("info")` fell through
   to the accent; `STATE_COLORS["info"]` is now explicit.
7. **Stale build-configuration copy (low).** The dialog still described the
   orchestration engine as "future" work; the text now describes the shipped
   behaviour.
8. **Local tooling could be committed (repository safety).** `/.tools/` (a bundled
   MinGit tree used on this machine) was untracked and not ignored. It is now in
   `.gitignore` and was not staged.

Re-reviewed and found correct: conversation deletion cascades to messages,
build configs and build sessions (foreign keys on, verified at runtime); no
secrets or `.db` files are tracked; imports, compilation and startup are clean;
settings persist through SQLite and are re-applied on launch.

## Remaining issues

- A build requires a configured, enabled planner provider before it can start;
  with no credentials the UI correctly refuses with a message.
- Build file context is chosen from indexed files with a token budget; large
  projects may need the model to read additional files on retry.
- The checkpoint is intentionally cleared after final verification (its status is
  recorded in `checkpoint.status`); resume is designed for interrupted sessions,
  not for re-running a completed build.
- Closing the window while a provider request is still in flight waits up to four
  seconds for the chat worker; a request that ignores cancellation could outlive
  that wait. The build worker waits up to eight seconds.
- Build sessions execute the project's detected test command after the single
  start confirmation; there is no per-command approval inside Build (the MCP test
  tool keeps its own single-use approval).
