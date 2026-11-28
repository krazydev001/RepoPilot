# RepoPilot MCP Server

RepoPilot can run as a real [Model Context Protocol](https://modelcontextprotocol.io/)
server. External coding agents can inspect projects attached in RepoPilot,
search and read its indexed files, run a static review, inspect Git status and
request an approved test run.

The implementation uses the official Python MCP SDK (`mcp>=2.3,<3`) and its
standard **STDIO** and **Streamable HTTP** transports. It is not a collection of
HTTP endpoints with MCP-shaped names.

## Quick setup

1. Open **Settings → MCP Server** in RepoPilot.
2. Press **Enable MCP Server**.
3. Attach a project in **Projects** if you have not already. Every attached
   project is available to MCP automatically; there is no authorization button.
   With exactly one attached project, clients may omit `project_id` and that
   project is selected automatically.
4. Keep **STDIO** for a client that should launch its own server process, or
   choose **Streamable HTTP**. When MCP is enabled with HTTP transport, RepoPilot
   starts the loopback server automatically at app startup and restarts it if the
   process exits. **Start server** is still available for manual recovery. The
   listener is always bound to `127.0.0.1`.
5. Press **Copy STDIO** or **Copy HTTP** next to your client, and paste the
   configuration into that client's config file. The copy buttons contain the
   real interpreter and data paths for this RepoPilot installation.
6. Press **Test MCP Connection** or use **Connect / Test** in
   **Connector connections**. RepoPilot performs a real MCP handshake with the
   official SDK client, negotiates capabilities and discovers tools. It does not
   call a tool during a test.

The same options are available in the **Server configuration** card. The
generated configuration never contains an API key.

## Tools

| Tool | Access | What it does |
| --- | --- | --- |
| `repopilot_scan_project` | read-only | Rescans and re-indexes an attached project. |
| `repopilot_review_code` | read-only | Runs deterministic static review; optional categories. |
| `repopilot_find_bugs` | read-only | Focuses static review on bugs, logic, security and error handling. |
| `repopilot_get_project_info` | read-only | Returns the project summary, languages, frameworks and index stats. |
| `repopilot_search_files` | read-only | Searches indexed paths and text in the project. |
| `repopilot_read_file` | read-only | Reads one indexed project file with traversal and secret guards. |
| `repopilot_git_status` | read-only | Returns branch, remotes and working-tree changes. |
| `repopilot_generate_report` | read-only | Returns a Markdown project/review report; never writes a file. |
| `repopilot_run_tests` | approval required | Detects a test plan and runs it only after a human approves that exact command in RepoPilot. |

All project tools accept an optional RepoPilot `project_id`. When exactly one
project is attached it can be omitted; otherwise pass the id. They never take an
arbitrary filesystem path.

## Transport details

### STDIO

The client launches:

```text
<RepoPilot>\.venv\Scripts\python.exe -m repopilot.mcp.server --transport stdio
```

The generated environment points `PYTHONPATH` at the RepoPilot `src` folder and
`REPOPILOT_DATA_DIR` at the same local data folder as the desktop app. STDIO work
is owned by the client: start/stop is managed when the client starts or stops
the server. Keep **Enable MCP Server** on.

### Streamable HTTP

The endpoint is:

```text
http://127.0.0.1:8765/mcp
```

Add --json-response to the server command if your client prefers plain JSON
responses over SSE streaming:

`
python -m repopilot.mcp.server --transport streamable-http --json-response
`

RepoPilot starts this listener on startup and before any HTTP connection test.
Startup checks that the port is free, then waits for a successful MCP handshake
and `tools/list` response before reporting readiness — a plain TCP accept is not
enough. If the port is already occupied by a healthy RepoPilot MCP server, the
existing instance is adopted instead of spawning a duplicate. If it is occupied
by anything else, RepoPilot reports the port conflict and suggests changing the
port. A PID file, an instance lock and an unexpected-exit watchdog prevent orphan
and duplicate servers. The listener is loopback-only; it cannot be bound to
`0.0.0.0` through the app. There is no authentication layer in front of the
loopback listener, so do not expose it with a tunnel, reverse proxy or
port-forward. Stop the server or disable MCP when it is not in use. Closing the
desktop window leaves the healthy HTTP server running so clients stay connected;
the next launch adopts it. Use **Stop server** in Settings to end it explicitly.

## Connector connections and recovery

The **Connector connections** table shows one row for each supported client
preset and any connector registered through the shared manager. Statuses are
`Disconnected`, `Connecting`, `Connected`, `Reconnecting`, `Failed` and
`Disabled`. `Connected` is shown only after a real handshake and successful tool
discovery. Each row also shows the last successful connection, discovered tool
count and the actual error/recovery message.

**Connect**, **Disconnect**, **Reconnect** and **Test** run on a background
thread. Failed connectors are isolated: other connectors remain connected and
can keep calling tools. Handshake and discovery failures use a bounded retry
with exponential backoff. Tool calls are never retried automatically because an
action may already have happened. Configuration changes while connected close
the old session before registering the new endpoint.

All connectors — including future ones — use one declarative
`ConnectorConfig` (stdio command or HTTP URL, environment references, optional
headers, timeouts, retry count and optional preflight checks). There is no
per-connector connection code to drift out of sync. Structured diagnostics are
written to `<data-dir>/mcp-manager.log` (connector, transport, attempt,
handshake, discovery, failure category, retry, disconnect reason) and server
output to `<data-dir>/mcp-server.log`. Credentials are redacted.

### OpenCode CLI/database mismatch

`Database is not empty and has no session table` is produced by an **OpenCode
1.x CLI opening an OpenCode 2.x database**. It is not a RepoPilot database
error. RepoPilot never deletes or rewrites that database. The OpenCode connector
preflight detects a 1.x CLI and a v2-shaped database, marks only that connector
as failed, and explains how to install a matching CLI version or give the CLI a
separate data directory. Other connectors continue working.

RepoPilot discovers the installed OpenCode CLI automatically (including the
OpenCode desktop app's `opencode-cli.exe`), so the connector works without a
PATH alias. The detected path is shown in **Settings → MCP Server** and a valid
manual override is preserved across restarts.

## Client configuration

The **Supported clients** section has a copy button for every client and both
transports. Clicking **Connect** on any connector row copies a paste-ready
prompt to the clipboard and shows it in a dialog. The prompt carries that
provider's HTTP config and asks the agent to report status after each step.
Claude Code and Codex also have **Install config**, which merges a STDIO server
entry into their user config without touching other settings. STDIO is the most
reliable choice for those clients: the client starts and owns the server
process, so it works even when the RepoPilot desktop app is closed.
The examples below use placeholders; the copy button is preferable because it
inserts your actual absolute paths.

### Claude Code

Project config: `.mcp.json`; user config: `~/.claude.json`.

STDIO:

```json
{
  "mcpServers": {
    "repopilot": {
      "type": "stdio",
      "command": "C:\\path\\to\\RepoPilot\\.venv\\Scripts\\python.exe",
      "args": ["-m", "repopilot.mcp.server", "--transport", "stdio"],
      "env": {
        "PYTHONPATH": "C:\\path\\to\\RepoPilot\\src",
        "REPOPILOT_DATA_DIR": "C:\\path\\to\\RepoPilot\\.repopilot",
        "PYTHONUTF8": "1"
      }
    }
  }
}
```

Streamable HTTP:

```json
{
  "mcpServers": {
    "repopilot": {
      "type": "http",
      "url": "http://127.0.0.1:8765/mcp"
    }
  }
}
```

Claude Code requires the `type` field when a remote server uses a `url`.

### Cursor

Project config: `.cursor/mcp.json`; user config: `~/.cursor/mcp.json`.

Use the same STDIO object as Claude Code. For HTTP, Cursor infers the remote
transport from the URL:

```json
{
  "mcpServers": {
    "repopilot": {
      "url": "http://127.0.0.1:8765/mcp"
    }
  }
}
```

### Codex

Project config: `.codex/config.toml` in a trusted project; user config:
`~/.codex/config.toml`.

STDIO:

```toml
[mcp_servers.repopilot]
command = "C:\\path\\to\\RepoPilot\\.venv\\Scripts\\python.exe"
args = ["-m", "repopilot.mcp.server", "--transport", "stdio"]
env = { PYTHONPATH = "C:\\path\\to\\RepoPilot\\src", REPOPILOT_DATA_DIR = "C:\\path\\to\\RepoPilot\\.repopilot", PYTHONUTF8 = "1" }
```

Streamable HTTP:

```toml
[mcp_servers.repopilot]
url = "http://127.0.0.1:8765/mcp"
startup_timeout_sec = 20
```

Codex treats a `mcp_servers` table with `url` as a Streamable HTTP server. No
bearer token is needed or used by RepoPilot.

### OpenCode 2.x

Config: `opencode.json` or `opencode.jsonc` in the project; global config is
`~/.config/opencode/opencode.json(c)`. OpenCode 2 places servers under
`mcp.servers`.

STDIO:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "repopilot": {
        "type": "local",
        "command": [
          "C:\\path\\to\\RepoPilot\\.venv\\Scripts\\python.exe",
          "-m",
          "repopilot.mcp.server",
          "--transport",
          "stdio"
        ],
        "environment": {
          "PYTHONPATH": "C:\\path\\to\\RepoPilot\\src",
          "REPOPILOT_DATA_DIR": "C:\\path\\to\\RepoPilot\\.repopilot",
          "PYTHONUTF8": "1"
        }
      }
    }
  }
}
```

Streamable HTTP:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "repopilot": {
        "type": "remote",
        "url": "http://127.0.0.1:8765/mcp",
        "oauth": false
      }
    }
  }
}
```

OpenCode 1.x used server names directly under `mcp`. Current OpenCode 2.x does
not; use `mcp.servers`. OpenCode 2 also uses `disabled: true` instead of an
`enabled: false` field for a configured-but-disconnected server.

### Kilo Code

Project config: `kilo.jsonc`, `.kilo/kilo.jsonc`, or their `.json` variants;
global config: `~/.config/kilo/kilo.jsonc`. MCP servers live under the top-level
`mcp` key.

STDIO:

```json
{
  "mcp": {
    "repopilot": {
      "type": "local",
      "command": [
        "C:\\path\\to\\RepoPilot\\.venv\\Scripts\\python.exe",
        "-m",
        "repopilot.mcp.server",
        "--transport",
        "stdio"
      ],
      "environment": {
        "PYTHONPATH": "C:\\path\\to\\RepoPilot\\src",
        "REPOPILOT_DATA_DIR": "C:\\path\\to\\RepoPilot\\.repopilot",
        "PYTHONUTF8": "1"
      },
      "enabled": true,
      "timeout": 300000
    }
  }
}
```

Streamable HTTP:

```json
{
  "mcp": {
    "repopilot": {
      "type": "remote",
      "url": "http://127.0.0.1:8765/mcp",
      "oauth": false,
      "enabled": true,
      "timeout": 300000
    }
  }
}
```

## Security model

- **Attached projects only.** Every project tool checks that the project is still
  attached in RepoPilot. The MCP allowlist is filled automatically from attached
  projects; there is no manual approval step. With one attached project,
  `project_id` may be omitted.
- **No arbitrary paths.** `read_file` only accepts a path that is in the current
  project index. Traversal, absolute paths, excluded directories and
  credential-looking files are blocked. Search also stays within the indexed
  project.
- **No file-writing tools.** Code review, bug finding and report generation are
  static and return text. A report is not written to disk.
- **Approval before tests.** A test call first returns `approval_required` with a
  single-use approval ID and the exact detected command. A human approves or
  denies it in **Pending test approvals**. Approvals expire after 15 minutes and
  are consumed atomically. Tests run with normal user rights, never elevated.
- **No provider keys over MCP.** The MCP server does not import the credential
  store and never exposes provider API keys. Usage information is not available.
- **Audit trail.** Every tool call is written to the local `mcp_audit` table with
  timestamp, client identity, status, duration and a safe argument summary. File
  contents, full search queries, secrets and test output are not logged by
  default; query text is reduced to a length.
- **Argument validation.** Project IDs, plan IDs, approval IDs, paths, limits and
  timeouts are validated before use. Git remote user-info, query strings and
  fragments are removed from displayed remote URLs.

RepoPilot itself still needs provider API keys for its own chat/review model
calls. Those keys remain in the Windows Credential Manager and are unrelated to
MCP. Static MCP review does not call a provider.

## Verify

Run the test suite from the repository root:

```bash
.venv\Scripts\python -m pytest -q
```

The MCP integration tests start the real server over STDIO and Streamable HTTP,
connect with the official Python MCP `Client`, list all nine tools, call project
tools, exercise traversal blocking and complete the approval-gated pytest run.
Additional tests cover fresh/interrupted/incompatible database initialization,
port conflicts, stale PIDs, healthy-server adoption, connector isolation,
bounded retries, non-retrying tool calls, OpenCode 1.x/2.x preflight and the UI
status table.

To check connections manually:

1. Attach a project in **Projects**. It appears automatically under **Settings →
   MCP Server → Available projects**.
2. Select the transport. For HTTP, confirm that status shows **Server running**
   at the configured loopback endpoint.
3. Press **Test MCP Connection** for a one-shot handshake, then use **Connect**
   on individual connectors for persistent sessions.
4. Inspect the tool count and **Connector connections** status. On failure, read
   the row's error message and `mcp-manager.log`; correct the endpoint, command,
   environment or port and press **Reconnect**.
5. Press **Disconnect** to close a session cleanly, or **Stop server** to shut
   down the HTTP listener.

The **Test MCP Connection** button performs the same handshake/tool discovery
against your current database and transport through the shared connection
manager.

## Client compatibility

Verified against the clients' current MCP documentation (November 2026):

| Client | STDIO | Streamable HTTP | Remote marker |
| --- | --- | --- | --- |
| Claude Code | Yes | Yes | `"type": "http"` with `url` |
| Cursor | Yes | Yes | `url`; type inferred |
| Codex | Yes | Yes | `[mcp_servers.<name>]` with `url` |
| OpenCode 2.x | Yes | Yes | `"type": "remote"` with `url` |
| Kilo Code | Yes | Yes | `"type": "remote"` with `url` |

The RepoPilot protocol implementation is tested directly with the official MCP
SDK client on both transports. The configuration formats above were checked
against each client's documentation; the client applications themselves are not
bundled with RepoPilot, so install and launch them separately.

## Local Apps (your own MCP clients)

RepoPilot is not limited to third-party coding clients. **Settings → MCP Server →
Local Apps** registers any local application that can act as an MCP client, with
no hardcoded integration and no public internet exposure.

1. Press **Add local app**, give it a name and choose **Streamable HTTP**
   (loopback) or **STDIO** (your application launches the RepoPilot server).
2. RepoPilot generates a 43-character token, displays it **once** together with a
   copyable JSON configuration and Python and C# client snippets, and stores only
   its SHA-256 digest.
3. Paste the configuration into your application. HTTP requests must send
   `Authorization: Bearer <token>`; the listener is bound to `127.0.0.1`.
4. **New token** rotates the credential (the previous one stops working at once);
   **Remove** revokes access immediately; the **Enabled** switch suspends an
   application without deleting it.
5. **Require a token for HTTP MCP clients** is enabled automatically when the
   first local application is added. Requests without a valid token receive
   `401 Unauthorized`; unauthenticated HTTP is never exposed by default.

A registered application does **not** receive unrestricted capability:

- Tools only accept projects attached in RepoPilot; the MCP allowlist follows the
  attached projects automatically.
- There is no arbitrary path access; reads are limited to indexed files and
  blocked for secret-looking paths.
- Test execution still requires a single-use approval in RepoPilot.
- Disabling MCP, disabling the application, rotating its token or removing it
  takes effect immediately.

Connection status (`Waiting` until first authenticated request, then `Connected`
with a last-seen timestamp), refusal details in `mcp-manager.log` and the tool
audit log are the troubleshooting trail. Every rejected HTTP request is refused
before any MCP session is created.
