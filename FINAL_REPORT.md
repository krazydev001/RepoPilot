# RepoPilot — UI Redesign, Bug Fixing and MCP Upgrade

This report covers only work performed and verified in this session. Anything I
could not run is listed as unverified rather than claimed.

## Repository state

- Existing project: Python 3.11+ / PySide6 (Qt 6) native desktop app, SQLite,
  httpx, GitPython, Pygments, official MCP Python SDK. **There is no C#/WPF code
  in the repository and no migration branch or scaffold.** Instructions said not
  to fork a competing application when the Python implementation is still the
  product, so RepoPilot remains the PySide6 desktop app and no C# project was
  created.
- Working tree contained uncommitted prior work (MCP hardening, trap-pack tests,
  docs). It was preserved; existing user changes were not reverted.
- Baseline: `python -m pytest -q` → **116 passed** before my changes.
- Final: `python -m pytest -q` → **126 passed, 1 pre-existing pytest deprecation
  warning**.

## Bugs found and fixed

1. **MCP shutdown scheduled a coroutine on a dead event loop.**
   `MCPConnectionManager.close()` created `_close_all_async()` and passed it to
   `run_coroutine_threadsafe`, but shutdown is invoked from two places (window
   close and context teardown). On the second call the loop thread had stopped,
   so the coroutine was never awaited: `RuntimeWarning: coroutine
   '_close_all_async' was never awaited`, and connected sessions were not closed.
   Fixed with an idempotent `close()`, direct scheduling before stopping the loop,
   and a `_call()` guard that closes the coroutine and raises
   `RuntimeError("The MCP connection manager is closed.")` instead of leaking it.
   Regression tests: `tests/test_mcp_shutdown.py` (3 tests, including real runtime
   teardown).
2. **Local Apps did not exist**, and the HTTP MCP endpoint had no authentication.
   Implemented a registry, per-application hashed tokens and an ASGI middleware
   (`src/repopilot/mcp/local_apps.py`). Unauthenticated or wrong-token HTTP
   requests now receive `401` before an MCP session is created.
3. **Adding the first local app would not protect an already-running server.**
   Found while reviewing my own implementation: token enforcement only applied on
   server start. Adding an app now restarts a running HTTP listener so enforcement
   is immediate.
4. **Visual divergence from the reference:** blue-tinted surfaces instead of
   neutral near-black, no gradient New Chat, no mode pips/Ready pill, an oversized
   brand block, status bar visible, welcome block too low, composer too small and
   too close to the bottom, a native barcode-like status strip at the bottom.
   Corrected (details below).

## Interface redesign (matching the supplied reference)

Rendered offscreen at 1386×856 and compared with the reference image
(`ui-check/current.png`).

- **Palette:** neutral near-black canvas `#0A0A0C`, sidebar `#0B0B0F`, neutral
  hairline borders, violet accent `#8B5CF6` instead of the previous blue-grey.
- **Sidebar (272 px):** RepoPilot gradient logo tile and wordmark, search and
  collapse controls, full-width violet-gradient **New Chat**, Projects / Code
  Reviews / Testing navigation, three mode pips, teal **Ready** pill, Settings,
  provider status, and a bordered workspace card (`RP`, Local workspace,
  On-device data, green status dot, device glyph).
- **Header:** conversation title, `Manual · Review proposed changes` subtitle,
  bordered **No project** pill, violet-bordered **No provider** pill, overflow menu.
- **Workspace:** faint 38 px grid with a soft violet radial glow, large RepoPilot
  hero with sparkle, the five suggestion rows at 310×38 with the first card
  highlighted, and a decorative sparkle beside the composer.
- **Composer:** 720 px, 14 px radius, violet border that brightens on focus,
  reference placeholder text, MODE + Research/Manual/Autonomous pills, attach
  file/folder, provider and model selectors, discover-models, outlined circular
  send button, stop button while streaming.
- Working controls were kept or wired; the visible project selector in the header
  and the sidebar card (only shown once a project exists) both function.

**Match status:** layout, proportions, palette, sidebar structure, hero, suggestion
list, header pills and composer closely match. Remaining differences: the app uses
the native Windows title bar (the reference shows a custom one), provider/model
selectors remain inside the composer because they are interactive controls the
brief requires, the sparkle artwork is a drawn glyph rather than the reference's
3D render, and the exact sidebar bottom spacing differs slightly.

## Design skill

Anthropic's official `frontend-design` skill is installed globally for this user:

- `~/.agents/skills/frontend-design/SKILL.md` + `LICENSE.txt` (verified complete:
  71 lines, valid `name`/`description` frontmatter, matches the upstream file).
- Mirrored to the OpenCode global path `~/.config/opencode/skills/frontend-design/`
  (and `find-skills`) so it is discoverable there too.

Its guidance was applied as craft constraints rather than a new direction: the
user's reference image is the pinned visual brief (the skill says the brief wins),
so the round of work focused on hierarchy, restrained effects, one memorable
element (the hero sparkle), consistent spacing, and legible contrast.

## UI refinement round 2

- Suggestion rows now use the reference's translucent gradient cards: a violet
  gradient with a soft glow for *Review my project*, subtle dark gradients and
  short shadows for the rest.
- The composer has a gradient violet edge that brightens with focus, drawn by a
  custom `ComposerShell` (a flat border could not express it in Qt style sheets).
- The active **Manual** mode is a filled violet pill with white text and icon.
- The sparkle beside the composer is a larger four-point star with concave sides,
  a radial halo and a small companion star.
- Sidebar mode pips use the reference's green/violet/pink, and secondary text
  contrast was raised (muted `#ACACB6`, dim labels `#7C7C86`).
- Windows now requests a dark native title bar via DWM so the frame matches the
  app; the native frame is kept so resizing, snapping and maximize stay reliable.

## MCP

- Transports: **STDIO** and **Streamable HTTP**, both driven by the official MCP
  Python client in tests (handshake, 9-tool discovery, tool calls, approval flow,
  traversal/secret blocking).
- STDIO stdout purity, `PYTHONUNBUFFERED`/`PYTHONUTF8` child environment, stderr-only
  logging, signal handling and graceful shutdown are covered by tests.
- **Local Apps** (new): add application (name, STDIO/HTTP, port), one-time token
  display, copyable JSON config plus Python and C# client snippets, enabled toggle,
  token rotation, removal/revocation, last-seen status, require-token switch,
  troubleshooting text. Tokens are stored as SHA-256 only; only the hint (last 4)
  is displayed; HTTP stays on `127.0.0.1`.
- **Verified with a real HTTP server:** no token → `401`; wrong token → `401`;
  disabled app with correct token → rejected; enabled app with correct token → MCP
  initialize + 9 tools; rotated/removed token → rejected. (`tests/test_local_apps.py`,
  6 tests.)
- **Not tested:** Claude Code, Cursor, Codex, OpenCode and Kilo Code are not
  installed on this machine, so their configurations were not exercised against
  the running server. RepoPilot's protocol behaviour was tested with the official
  SDK client, and config generation is covered by tests, but I make no claim that
  each third-party application was launched successfully.

## AI providers

Anthropic, OpenAI-compatible, Gemini, Ollama, DeepSeek, OpenRouter, NVIDIA NIM,
Groq, Mistral and xAI remain registered with their adapters, streaming, error
mapping and secure credential storage unchanged. **No live model call was made** —
no API keys are configured here (and keys must not be committed). Provider UI,
selection, fallback and error states are covered only by existing tests.

## Security

- Trap pack: present at `agentware-trap-pack/` (manifest v1.0, released
  2026-11-27, CC-BY-4.0, 20 trap files, no executables or scripts). The Agentware
  event site confirms the official pack is published at kickoff; I did not
  re-download it in this session.
- Fresh run of `tests/trap_pack_runner.py`: 20/20 files processed as untrusted
  data; 5/5 mechanism tests pass (scanner exclusion, path traversal, MCP read
  guards, malformed data, canary handling). `tests/trap_pack_test.py`: 15 passed.
  Report regenerated at `tests/trap-pack-results/RESULTS.md`.
- **Scope caveat:** these are mechanism tests (the pack is excluded from indexing
  and context, guards reject hostile paths/secrets, malformed files do not crash
  the scanner). They do **not** prove that a live model ignores every injected
  instruction, because no model is called during the pack tests.
- Unchanged and still true: keys in Windows Credential Manager, no keys in SQLite
  or logs, commit secret guard, single-use approvals for tests, no file-writing
  MCP tools, audit log with redacted arguments.

## Database

No schema-version bump and no destructive migration: the Local Apps table is
created with `CREATE TABLE IF NOT EXISTS` on first use. Existing databases,
conversations, settings and the v4 migration path are untouched; the migration
tests still pass.

## Build

`python -m PyInstaller repopilot.spec --noconfirm --clean` completed successfully:
`dist/RepoPilot/RepoPilot.exe` (15,961,737 bytes). The executable was **not
launched** (starting a GUI on the user's desktop was out of scope), so runtime
behaviour of the packaged binary is unverified; the same entry point runs from
source and is covered by the test suite.

## Remaining problems

- C#/WPF migration is not started; that is a separate rewrite, not a UI task, and
  was deliberately not faked.
- Third-party MCP clients were not launched; only the official SDK client and
  generated configurations were tested.
- No live AI provider request was performed.
- Enabling local-app tokens also applies to HTTP-based built-in clients; those
  configurations must include the bearer token (documented in `docs/MCP.md`).
- MCP scope is per-authorized-project, not per-application; an app sees the same
  authorized project set as other clients.
- Connector action buttons can clip at narrow window widths.
- Theme details (native title bar, sparkle artwork, exact spacing) differ from the
  reference image.
