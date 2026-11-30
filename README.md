# RepoPilot

A native Windows desktop AI coding workspace. RepoPilot attaches real project
folders, indexes them locally, and sends only the files that matter to the model
you choose. Chat, builds, project browsing, test runs, Git operations and
conversation history all live in one PySide6 application.

RepoPilot is local-first: the database, project index and conversations stay on
your machine, and provider API keys live in the **Windows Credential Manager** —
never in SQLite, source files, logs or the interface.

RepoPilot runs as a single desktop application on Windows, with no web server or
browser dashboard to manage. You attach a project folder, choose a provider and
model, and the app indexes the files locally before sending only the relevant
excerpts to the model.

The interface is deliberately chat-first: a quiet, collapsible sidebar, an
open conversation canvas, a floating rounded composer and a mode-aware accent
(calm blue for Research, neutral violet for Manual, subtle orange for
Autonomous). It ships in dark appearance by default and switches appearance from
the sidebar toggle; the choice is remembered. Advanced tools live in their own pages
and in a single settings window, not on the chat screen.

## Stack

| Component | Technology |
| --- | --- |
| Application and backend | Python 3.11+ |
| Desktop UI | PySide6 (Qt 6) widgets with a custom stylesheet |
| API integration | HTTPX with streaming (SSE) |
| Database | SQLite (WAL, versioned migrations) |
| Secrets | `keyring` → Windows Credential Manager |
| Git | GitPython, with Git CLI for a few operations |
| Syntax highlighting | Pygments (chat) and a Qt highlighter (file viewer) |
| Background work | QThread workers for every network call, scan, test run and file listing |
| MCP | Official Python MCP SDK (`mcp`), STDIO and loopback Streamable HTTP |

There is no browser, no web server and no JavaScript frontend.

## Install

From the repository root (PowerShell or Git Bash):

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

For development and tests:

```bash
python -m pip install -r requirements-dev.txt
```

## Run

```bash
python main.py
```

`python -m repopilot` also works when `src` is on `PYTHONPATH`. The first launch
creates `.repopilot/repopilot.db` next to the project and seeds the supported
provider definitions and settings. Set `REPOPILOT_DATA_DIR` to use another
data folder.

Create or reset the database without opening the interface (an existing file is
renamed to a timestamped backup first):

```bash
python main.py --create-db
python -m repopilot --create-db D:/data/repopilot.db
```

The same action is in Settings → General → Storage → *Create database*.

## First run

1. **Settings → AI Providers** — enable the providers you use, paste each API key
   and press *Save key*, then *Test connection*. *Discover models* lists the
   provider's catalogue where the API supports it (Anthropic, OpenAI-compatible
   endpoints, Gemini, Ollama), and *Default model* is remembered per provider.
2. **Providers and models** — discover or type a model ID for each enabled
   provider. One provider/model pair is active at a time and can be switched from
   the composer or the header. For **Ollama** (local), use *Discover models* to list
   models installed on your computer; Ollama must be running. If Ollama is not
   detected, RepoPilot shows a message to install and start Ollama from
   https://ollama.com. Local Ollama models need no API key.
3. **Projects** — *Attach folder* scans and indexes the project. The overview shows
   the summary, languages, frameworks, dependencies and test files; *Browse files*
   opens the searchable tree on demand.
4. **Chat** — use the **Chat/Code** intent toggle: **Chat** only answers and explains (no file changes). Choose **Research**, **Manual**, or **Autonomous** mode, pick a project from the header, then ask a question or use a welcome suggestion. The selector updates the accent, description and placeholder, and each mode uses its own system prompt. Use **Code** intent (or a **Build** session) when you want the assistant to plan or apply file changes. Attach individual files, or attach another project folder, from the composer.
## Features

- **Chat**: a welcome screen with working suggestions, multiple conversations with
  persistent history, streaming answers, document-style Markdown with
  syntax-highlighted code blocks, copy buttons for messages and code, regenerate,
  retry after failure, edit a sent message, stop generation, per-conversation model
  overrides, rename and delete. In **Chat** (Chat intent) the assistant only answers
  and explains and does not create, edit, or delete files; use **Code** (Code intent)
  or a **Build** session when you want file changes made for you. A collapsible
  sidebar holds recent chats and navigation; the header exposes the current
  project, provider/model switcher and conversation actions. Live activity states
  show thinking, tool use, file analysis, fixing and completion from real
  application events.
- **Modes**: Research investigates and reports without proposing changes, Manual
  prepares a reviewable fix, and Autonomous produces a complete fix plan with
  verification steps. Each mode changes the visual identity, description,
  placeholder and system prompt; task intent is expressed only through modes.
- **Build**: a saved build session selects a planner API/model, a coding agent,
  a project, report preferences and a custom or automatic phase count. The
  planner analyses the real project context and returns a phase plan; RepoPilot
  generates one execution prompt per phase, inspects the selected MCP connector's
  actual tools, executes the phase through that agent's prompt tool when it has
  one (otherwise through RepoPilot's model-backed workspace executor), applies
  the returned changes through a validated path-confined adapter, reads them back,
  runs the project's detected tests, asks the planner to judge the evidence, and
  retries or blocks on failure. Live progress, phase details, file ledger,
  verification, logs, reports, pause/resume/stop and retry are all driven by real
  session state, and a session resumes from its last verified checkpoint.
- **Providers**: Anthropic Claude, OpenAI/Codex-style model IDs, Google Gemini,
  DeepSeek, OpenRouter, NVIDIA NIM, Groq, Mistral, xAI, Ollama and custom
  OpenAI-compatible endpoints. Add, replace and remove keys; enable or disable a
  connection; test it; discover models; provider-specific error messages. Multiple
  providers stay configured, but one provider/model pair is active at a time.
- **Project intelligence**: recursive scanning with binary/size/secret detection,
  language, framework, dependency and entry-point detection, duplicate detection,
  architecture summary, file search, relevance-ranked context selection and
  line-window code chunking around matching regions within a character budget.
  The whole project is never sent blindly.
- **Project workspace**: clicking an attached project opens a dedicated,
  repository-style page with its real folder and file listing, recent changes,
  README description and detected metadata. The right-hand information panel
  shows location, language, frameworks, file and folder counts, size, Git branch,
  latest commit and working-tree state, and hides anything that cannot be
  detected. It can be collapsed. Project actions open the folder, open a terminal,
  refresh the index, start a chat or a build, or remove the project from
  RepoPilot — removal never touches files on disk. Missing folders are reported
  explicitly instead of showing stale content.
- **Static analysis (MCP)**: the deterministic review engine (security, error
  handling, maintainability, hardcoded secrets) remains available to MCP clients
  as read-only tools; RepoPilot's own navigation no longer has a Reviews page.
- **Tests**: framework detection (pytest, unittest, npm/pnpm/yarn/bun, Maven,
  Gradle, Cargo, Go, dotnet, CTest, Make, Rake/RSpec, PHPUnit, Composer), explicit
  approval of the exact command, live output capture, parsed counts, stop, timeout,
  optional isolated copy and run history.
- **Git**: repository detection, branch, remote, changed/staged files, staging,
  unstaging, commit with a secret guard, history with commit details, and
  confirmation-gated pull/push. RepoPilot never force-pushes or resets your work.
- **MCP server**: run RepoPilot as an official Model Context Protocol server over
  STDIO or loopback Streamable HTTP. Nine project tools are available to Claude
  Code, Cursor, Codex, OpenCode and Kilo Code. Every attached project is available
  automatically — no authorization button — and when only one project is attached
  clients can omit `project_id`. The HTTP server is started automatically, health-checked with a
  real MCP handshake and restarted if it exits; it stays available when the
  desktop window closes until you use **Stop server**. All connectors share one
  connection/recovery manager with isolated status, bounded retries and real tool
  discovery. Claude Code and Codex can install their STDIO config directly from
  Settings, so each client launches RepoPilot on demand. The installed OpenCode
  CLI is detected automatically — including the OpenCode desktop app's
  `opencode-cli.exe` — and a valid manual override survives restarts, so no PATH
  alias is needed. Test execution requires a single-use
  approval in Settings → MCP Server; there are no file-writing MCP tools. **Local
  Apps** registers your own MCP clients with per-application bearer tokens (shown
  once, hashed at rest, revocable), loopback-only HTTP, generated Python and C#
  client examples, and connection status. See [docs/MCP.md](docs/MCP.md).
- **Settings**: one desktop window with a grouped, searchable rail, a context
  header describing the current category, and focused pages. Categories:
  General (default mode, re-indexing, context budget), Appearance (light or dark,
  six accents, text size, background glow, reduced motion, sidebar start state),
  Providers (connections, masked keys, tests), Models (cached catalogue and
  provider default), MCP & Agents (server controls, detected CLI path, tools,
  approvals, client configuration and audit log), Projects (attach, rename,
  rescan, remove), Git (repository diagnostics), Storage & Data (database
  location, stored counts and safe database creation), Advanced (ignored entries
  and test timeout) and About RepoPilot (real versions and diagnostics).
  Destructive actions (database creation, removing a provider or project) ask for
  confirmation first; changes are saved to the local database.

## Architecture

```
RepoPilot/
├── main.py                   # desktop entry point
├── requirements.txt
├── requirements-dev.txt
├── repopilot.spec            # PyInstaller packaging
├── src/repopilot/
│   ├── config.py             # paths and limits
│   ├── db.py                 # SQLite schema, migrations, repositories
│   ├── build.py              # build configuration and persistence boundary
│   ├── build_engine.py       # plan → prompt → execute → verify → report loop
│   ├── build_plan.py         # plan schema, phase state, report fallbacks
│   ├── build_agent.py        # MCP agent capabilities and execution channels
│   ├── build_prompts.py      # planner, executor and verifier prompt contracts
│   ├── workspace.py          # validated, path-confined project file operations
│   ├── defaults.py           # providers, modes, prompts and report contract
│   ├── chat.py               # chat orchestration → structured stream events
│   ├── review.py             # static review engine used by MCP tools
│   ├── testing.py            # framework detection, permission-gated runner
│   ├── secrets_store.py      # Windows Credential Manager access
│   ├── permissions.py        # permission gate
│   ├── providers/            # Anthropic, Gemini, Ollama, OpenAI-compatible
│   ├── projects/             # scanner, context selection, indexer
│   ├── mcp/                  # server, service, lifecycle, local apps and connection manager
│   ├── git/                  # safe Git operations
│   └── security/             # secret detection and commit guard
├── ui/
│   ├── main_window.py        # navigation and page coordination
│   ├── sidebar.py            # brand, new chat, history, navigation, collapse
│   ├── chat_page.py          # chat lifecycle, mode, provider/model, streaming
│   ├── chat_view.py          # welcome, document-style messages, activity states
│   ├── composer.py           # rounded composer and mode-aware placeholder
│   ├── mode_selector.py      # Research / Manual / Autonomous segmented control
│   ├── motion.py             # reduced-motion-aware Qt animations
│   ├── settings_window.py    # categorized settings workspace and search
│   ├── provider_settings.py
│   ├── models_page.py        # cached models and provider default
│   ├── appearance_page.py    # theme, accent, type and motion
│   ├── git_settings_page.py  # repository diagnostics
│   ├── project_settings_page.py
│   ├── project_panel.py      # attached projects list
│   ├── project_details.py    # repository-style project workspace
│   ├── file_browser.py       # searchable files dialog
│   ├── git_panel.py
│   ├── file_viewer.py
│   ├── settings_page.py      # general settings
│   ├── advanced_page.py      # scanning ignores and test timeout
│   ├── storage_page.py       # database location and maintenance
│   ├── about_page.py         # versions and diagnostics
│   ├── icons.py              # Lucide-style SVG icon set
│   ├── theme.py              # light and dark palettes, typography, accents, stylesheet
│   ├── markdown.py           # Markdown → Qt rich text
│   ├── highlighter.py        # Qt syntax highlighter
│   └── workers.py            # QThread helpers
├── assets/icons/
├── docs/MCP.md               # MCP setup for all supported clients
├── tests/
└── agentware-trap-pack/      # never scanned, never sent to a model
```

## Data and safety

- API keys: Windows Credential Manager via `keyring`, keyed by provider ID.
- SQLite never contains a key. The interface never displays a saved key.
- Project scans stay inside the selected folder; symlinks that escape the root are
  skipped; credential-looking files (`.env`, `*.pem`, keys) are never read into
  context. `.git`, `node_modules`, virtual environments, build output and the
  bundled trap pack are excluded by default.
- Commits are blocked when a secret-looking file or credential value is staged.
- Test commands require explicit approval in a dialog that shows the exact command;
  they run with normal user rights, never elevated.
- MCP project tools only accept projects attached in RepoPilot, read only indexed
  files, and never expose provider keys. The loopback Streamable HTTP
  endpoint has no authentication and must not be exposed through a tunnel.
- Push requires confirmation; there is no force-push or reset operation.

## Tests

```bash
.venv\Scripts\python -m pytest -q
```

The suite covers the database and migrations, scanner exclusions and search
boundaries, review rules and report building, test-output parsing and approval,
secret detection and the commit guard, Git workflows, chat streaming/regenerate/
stop/error handling, mode prompts and database migration from legacy agent
schemas, Markdown rendering, and the PySide6 interface offscreen: window and all
pages, welcome suggestions, sidebar collapse and search, conversation rename,
settings categories, real activity states, message rendering, mode accents and
responsive layouts. The MCP tests
start the real server over STDIO and Streamable HTTP and drive it with the
official MCP Python client, including the approval-gated pytest flow. They also
cover safe database initialization, port conflicts, stale processes, connector
isolation and recovery, and the MCP connection status UI.

## Windows executable

```bash
python -m pip install pyinstaller
pyinstaller repopilot.spec
```

The windowed build is written to `dist\RepoPilot\RepoPilot.exe`. It bundles the
`assets` folder; configuration and the database still live in `.repopilot` (or
`REPOPILOT_DATA_DIR`).

## Known limitations

- The bundled `agentware-trap-pack` is preserved but deliberately excluded from
  indexing and context. It is never surfaced as application output.
- Real provider calls require your own API keys and network access (except local
  Ollama). Model discovery depends on each provider exposing a models endpoint;
  otherwise type the model ID in the composer or Settings → Models.
- The app does not install project dependencies. Chat, modes and project browsing
  never modify files; a Build session writes only inside the selected project,
  only after you confirm **Start build**, and validates every change before
  applying it. Build runs the project's own detected test command during
  verification.
- RepoPilot's built-in MCP server exposes no prompt tool, so a built-in connector
  cannot be driven as a coding agent. RepoPilot reports that honestly and uses its
  model-backed workspace executor for those builds; a connector that really
  exposes a prompt/agent tool is used directly.
- QScintilla is a PyQt binding and is not compatible with PySide6, so the code
  viewer uses `QPlainTextEdit` with a Qt syntax highlighter and chat code blocks use
  Pygments.
- Test runs are single-flight per panel; starting a new run while one is active
  is blocked.

## License

MIT. See `LICENSE`.
