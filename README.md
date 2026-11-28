# RepoPilot

A native Windows desktop AI coding workspace. RepoPilot attaches real project
folders, indexes them locally, and sends only the files that matter to the model
you choose. Chat, code review, test runs, Git operations and conversation history
all live in one PySide6 application.

RepoPilot is local-first: the database, project index and conversations stay on
your machine, and provider API keys live in the **Windows Credential Manager** —
never in SQLite, source files, logs or the interface.

The interface is deliberately chat-first: a quiet, collapsible sidebar, a
near-black conversation canvas, a floating rounded composer and one accent
colour. Advanced tools live in their own pages and in a single settings window,
not on the chat screen.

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
creates `.repopilot/repopilot.db` next to the project and seeds provider
definitions, agent presets and settings. Set `REPOPILOT_DATA_DIR` to use another
data folder.

## First run

1. **Settings → AI Providers** — select a provider, paste its API key, press
   *Save key*, then *Test connection*. *Discover models* lists the provider's
   catalogue where the API supports it (Anthropic, OpenAI-compatible endpoints,
   Gemini, Ollama), and *Default model* is remembered per provider.
2. **Agents** — open the Agents page to edit a preset or create an agent: provider,
   model, system instructions, agent type, tools, permissions, temperature and max
   tokens. Agents are also editable from Settings → Agents.
3. **Projects** — *Attach folder* scans and indexes the project. The overview shows
   the summary, languages, frameworks, dependencies and test files; *Browse files*
   opens the searchable tree on demand.
4. **Chat** — pick an agent, model and project from the composer and header, then
   ask a question or use a welcome suggestion. Attach individual files, or attach
   another project folder, from the composer.

## Features

- **Chat**: a welcome screen with working suggestions, multiple conversations with
  persistent history, streaming answers, document-style Markdown with
  syntax-highlighted code blocks, copy buttons for messages and code, regenerate,
  retry after failure, edit a sent message, stop generation, per-conversation model
  overrides, rename and delete. A collapsible sidebar holds recent chats and
  navigation; the header exposes the current project, agent/model switcher and
  conversation actions.
- **Providers**: Anthropic Claude, OpenAI (including Codex-style model IDs),
  Google Gemini, DeepSeek, OpenRouter, NVIDIA NIM, Groq, Mistral, xAI, Ollama and
  custom OpenAI-compatible endpoints. Add, replace and remove keys; enable or
  disable a connection; test it; discover models; provider-specific error messages.
- **Agents**: seven built-in agent types plus custom agents, with create, edit,
  duplicate, disable and delete; configurations persist in SQLite.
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
  Code, Cursor, Codex, OpenCode and Kilo Code, restricted to projects a human
  authorizes. Test execution requires a single-use approval in Settings → MCP
  Server; there are no file-writing MCP tools. See [docs/MCP.md](docs/MCP.md).
- **Settings**: one window with AI Providers, Agents, Models (cached catalogue and
  provider default), Appearance (RepoPilot purple or ChatGPT green accent, text
  size), MCP Server (server controls, tools, authorized projects, test approvals,
  client configuration and audit log), General (context budget, review file limit,
  test timeout, ignored folders and files, default agent, storage diagnostics), Git
  Integration (repository diagnostics) and Project Settings (attach, rename,
  rescan, remove).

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
│   ├── defaults.py           # providers, agents, prompts
│   ├── chat.py               # chat orchestration → structured stream events
│   ├── review.py             # static + model review engine
│   ├── testing.py            # framework detection, permission-gated runner
│   ├── secrets_store.py      # Windows Credential Manager access
│   ├── permissions.py        # permission gate
│   ├── providers/            # Anthropic, Gemini, Ollama, OpenAI-compatible
│   ├── projects/             # scanner, context selection, indexer
│   ├── mcp/                  # official MCP server, service and client manager
│   ├── git/                  # safe Git operations
│   ├── security/             # secret detection and commit guard
│   └── agents/               # agent helpers
├── ui/
│   ├── main_window.py        # navigation and page coordination
│   ├── sidebar.py            # brand, new chat, history, navigation, collapse
│   ├── chat_page.py          # chat lifecycle, header menus, streaming
│   ├── chat_view.py          # welcome, document-style messages, Markdown
│   ├── composer.py           # floating rounded composer
│   ├── settings_window.py    # one settings window, category navigation
│   ├── provider_settings.py
│   ├── agent_settings.py
│   ├── models_page.py        # cached models and provider default
│   ├── appearance_page.py    # accent and text size
│   ├── git_settings_page.py  # repository diagnostics
│   ├── project_settings_page.py
│   ├── project_panel.py      # projects overview and Git
│   ├── file_browser.py       # searchable files dialog
│   ├── tool_pages.py         # standalone Reviews and Testing pages
│   ├── review_report.py
│   ├── test_dashboard.py
│   ├── git_panel.py
│   ├── file_viewer.py
│   ├── settings_page.py      # general settings
│   ├── icons.py              # Lucide-style SVG icon set
│   ├── theme.py              # palette, typography and stylesheet
│   ├── markdown.py           # Markdown → Qt rich text
│   ├── highlighter.py        # Qt syntax highlighter
│   ├── workers.py            # QThread helpers
│   └── dialogs/agent_dialog.py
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
- MCP project tools only accept explicitly authorized RepoPilot projects, read
  only indexed files, and never expose provider keys. The loopback Streamable HTTP
  endpoint has no authentication and must not be exposed through a tunnel.
- Push requires confirmation; there is no force-push or reset operation.

## Tests

```bash
.venv\Scripts\python -m pytest -q
```

The suite covers the database and migrations, scanner exclusions and search
boundaries, review rules and report building, test-output parsing and approval,
secret detection and the commit guard, Git workflows, chat streaming/regenerate/
stop/error handling, Markdown rendering, and the PySide6 interface offscreen:
window and all pages, welcome suggestions, sidebar collapse and search,
conversation rename, settings categories and message rendering. The MCP tests
start the real server over STDIO and Streamable HTTP and drive it with the
official MCP Python client, including the approval-gated pytest flow.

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
- Real provider calls require your own API keys and network access. Model
  discovery depends on each provider exposing a models endpoint; otherwise type the
  model ID in the composer or agent editor.
- The app does not install project dependencies and does not modify your files;
  code changes are proposed in chat, not applied automatically.
- QScintilla is a PyQt binding and is not compatible with PySide6, so the code
  viewer uses `QPlainTextEdit` with a Qt syntax highlighter and chat code blocks use
  Pygments.
- Review and test runs are single-flight per panel; starting a new run while one is
  active is blocked.

## License

MIT. See `LICENSE`.
