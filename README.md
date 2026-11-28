# RepoPilot

A native Windows desktop AI coding workspace. RepoPilot attaches real project
folders, indexes them locally, and sends only the files that matter to the model
you choose. Chat, code review, test runs, Git operations and conversation history
all live in one PySide6 application.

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
Autonomous). It ships in a light appearance and switches to dark from the
sidebar toggle; the choice is remembered. Advanced tools live in their own pages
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
| Background work | QThread workers for every network call, scan, review and test run |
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
   the composer or the header. Local Ollama models need no API key.
3. **Projects** — *Attach folder* scans and indexes the project. The overview shows
   the summary, languages, frameworks, dependencies and test files; *Browse files*
   opens the searchable tree on demand.
4. **Chat** — choose Research, Manual or Autonomous mode, pick a project from the
   header, then ask a question or use a welcome suggestion. The selector updates the
   accent, description and placeholder, and each mode uses its own system prompt.
   Attach individual files, or attach another project folder, from the composer.

## Features

- **Chat**: a welcome screen with working suggestions, multiple conversations with
  persistent history, streaming answers, document-style Markdown with
  syntax-highlighted code blocks, copy buttons for messages and code, regenerate,
  retry after failure, edit a sent message, stop generation, per-conversation model
  overrides, rename and delete. A collapsible sidebar holds recent chats and
  navigation; the header exposes the current project, provider/model switcher and
  conversation actions. Live activity states show thinking, tool use, file analysis,
  fixing and completion from real application events.
- **Modes**: Research investigates and reports without proposing changes, Manual
  prepares a reviewable fix, and Autonomous produces a complete fix plan with
  verification steps. Each mode changes the visual identity, description,
  placeholder and system prompt; task intent is expressed only through modes.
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
- **Code review**: deterministic static analysis (security, error handling,
  maintainability, hardcoded secrets) plus optional model review grounded in real
  file excerpts. Findings carry severity, category, file, line, explanation,
  impact, suggested fix and a confirmed/possible confidence marker. Reports are
  stored and exportable as Markdown.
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
- **Settings**: one window with searchable, grouped navigation and a live MCP
  status bar. Categories: AI Providers, Models (cached catalogue and provider
  default), MCP Server (server controls, detected CLI path, tools, auto-available
  projects, one-click connect prompts copied for every provider, test approvals,
  client configuration and audit log), Git Integration
  (repository diagnostics), Projects (attach, rename, rescan, remove), Appearance
  (light or dark, six accents, text size, background glow, reduced motion, sidebar
  start state) and General (context budget, review file limit, test timeout,
  ignored folders and files, default mode, storage diagnostics and database
  creation).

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
│   ├── defaults.py           # providers, modes, prompts and report contract
│   ├── chat.py               # chat orchestration → structured stream events
│   ├── review.py             # static + model review engine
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
│   ├── settings_window.py    # one settings window, category navigation
│   ├── provider_settings.py
│   ├── models_page.py        # cached models and provider default
│   ├── appearance_page.py    # accent and text size
│   ├── git_settings_page.py  # repository diagnostics
│   ├── project_settings_page.py
│   ├── project_panel.py      # projects overview and Git
│   ├── file_browser.py       # searchable files dialog
│   ├── tool_pages.py         # standalone Reviews and Testing pages
│   ├── review_report.py      # compact findings and expandable detail panel
│   ├── test_dashboard.py
│   ├── git_panel.py
│   ├── file_viewer.py
│   ├── settings_page.py      # general settings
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
- The app does not install project dependencies and does not modify your files;
  code changes are proposed in chat, not applied automatically.
- QScintilla is a PyQt binding and is not compatible with PySide6, so the code
  viewer uses `QPlainTextEdit` with a Qt syntax highlighter and chat code blocks use
  Pygments.
- Review and test runs are single-flight per panel; starting a new run while one is
  active is blocked.

## License

MIT. See `LICENSE`.
