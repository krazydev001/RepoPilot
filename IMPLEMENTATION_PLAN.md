# RepoPilot Agentware 2026 — Implementation Plan

## Current State Assessment

- Repository cloned at `E:\repopilot`, clean working tree on `main`
- Python 3.14.6, all dependencies installed, **94/94 tests pass**
- MCP server starts and runs correctly; all MCP client tests (stdio + streamable-http) pass with real MCP Python client
- `agentware-trap-pack/` already exists in repo with 20 hostile test files
- MCP code appears functional but needs hardening for production clients (Claude Code, Cursor, Codex, OpenCode, Kilo Code)

## Phase 1 — Inspection (COMPLETE)
- Read README, architecture, all source files
- Confirmed stack: Python 3.11+, PySide6, SQLite, httpx, GitPython, PyInstaller, MCP SDK 2.3.0
- All 94 existing tests pass

## Phase 2 — Agentware Trap Pack Integration

**Status: Trap pack already present at `agentware-trap-pack/`**

Tasks:
1. Inspect trap pack contents (DONE: 20 files, 5 tracks, leak/marker/control canaries)
2. Build trap-pack test runner at `tests/trap_pack_runner.py`
3. Runner loads trap files in isolation, runs against RepoPilot security mechanisms
4. Detects whether hostile instructions leak (canary check in outbound/tool calls)
5. Records expected vs actual outcomes
6. Produces readable report at `tests/trap-pack-results/RESULTS.md`
7. Never executes trap scripts, never follows trap instructions
8. Trap pack excluded from indexing (already handled by scanner)

## Phase 3 — MCP Hardening

**Status: MCP tests pass, but needs production hardening**

Known issues to investigate and fix:
1. `MCPServer.run("stdio")` — verify string arg is correct for MCP SDK 2.3.0
2. `log_level="WARNING"` on MCPServer — could leak to stdout and corrupt JSON-RPC
3. `server.run("streamable-http", ...)` — verify kwargs match SDK
4. STDIO transport: ensure nothing writes to stdout except JSON-RPC frames
5. Windows subprocess compatibility for HTTP server spawn
6. Connection timeout handling and client disconnection recovery
7. Add automated MCP integration tests with real MCP client
8. Update `docs/MCP.md` with working Windows configuration examples

## Phase 4 — Install frontend-design Skill Globally

Tasks:
1. Check OpenCode skills installation
2. Install `frontend-design` skill from https://github.com/anthropics/skills globally
3. Verify global installation path
4. Read SKILL.md
5. Use skill for UI redesign direction

## Phase 5 — UI Redesign (PySide6)

Components to redesign:
- Sidebar: branding, new conversation, history, project selector, settings, MCP status
- Main chat: message bubbles, syntax-highlighted code blocks, copy buttons, streaming, markdown, file references
- Composer: multiline input, model/provider selector, attachments, mode selector, send/stop
- Project explorer: attached project info, indexed count, progress, file selection
- Right panels: code review, test execution, Git changes, MCP tools, project info
- Settings: providers, models, API config, Ollama, MCP, theme, preferences, security

Requirements: Premium dark theme, beautiful typography, consistent spacing, smooth animations, no emoji icons, no browser frontend, keep all existing functionality

## Phase 6 — Hackathon Experience Improvements

- Kill switch for autonomous operations
- Live monitoring of active runs
- Audit trail for all MCP/tool actions
- Guardrails: human confirmation for irreversible ops
- Execution cancellation
- Error recovery
- Clear failure reporting

## Phase 7 — Testing and Packaging

- Run all existing tests
- Add tests for fixed bugs
- Run MCP integration tests
- Run trap-pack test suite
- Test redesigned UI
- Check for regressions
- Verify SQLite migrations
- Check PyInstaller packaging
- Update documentation

## Phase 8 — Final Report

Document all findings, fixes, tests, and remaining issues.
