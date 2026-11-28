# RepoPilot MCP Server

RepoPilot can run as a real [Model Context Protocol](https://modelcontextprotocol.io/)
server. External coding agents can inspect an authorized RepoPilot project,
search and read its indexed files, run a static review, inspect Git status and
request an approved test run.

The implementation uses the official Python MCP SDK (`mcp>=2.3,<3`) and its
standard **STDIO** and **Streamable HTTP** transports. It is not a collection of
HTTP endpoints with MCP-shaped names.

## Quick setup

1. Open **Settings → MCP Server** in RepoPilot.
2. Press **Enable MCP Server**.
3. Under **Authorized projects**, tick each project that MCP clients may use.
   Nothing is accessible until you do this.
4. Keep **STDIO** for a client that should launch its own server process, or
   choose **Streamable HTTP** and press **Start server**. The HTTP listener is
   always bound to `127.0.0.1`.
5. Press **Copy STDIO** or **Copy HTTP** next to your client, and paste the
   configuration into that client's config file. The copy buttons contain the
   real interpreter and data paths for this RepoPilot installation.
6. Press **Test MCP Connection**. RepoPilot performs an actual MCP handshake with
   the official SDK client, lists the tools and calls project info.

The same options are available in the **Server configuration** card. The
generated configuration never contains an API key.

## Tools

| Tool | Access | What it does |
| --- | --- | --- |
| `repopilot_scan_project` | read-only | Rescans and re-indexes an authorized project. |
| `repopilot_review_code` | read-only | Runs deterministic static review; optional categories. |
| `repopilot_find_bugs` | read-only | Focuses static review on bugs, logic, security and error handling. |
| `repopilot_get_project_info` | read-only | Returns the project summary, languages, frameworks and index stats. |
| `repopilot_search_files` | read-only | Searches indexed paths and text in the project. |
| `repopilot_read_file` | read-only | Reads one indexed project file with traversal and secret guards. |
| `repopilot_git_status` | read-only | Returns branch, remotes and working-tree changes. |
| `repopilot_generate_report` | read-only | Returns a Markdown project/review report; never writes a file. |
| `repopilot_run_tests` | approval required | Detects a test plan and runs it only after a human approves that exact command in RepoPilot. |

All project tools take a RepoPilot `project_id`. They never take an arbitrary
filesystem path.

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

Press **Start server** before a remote client connects. The listener is
loopback-only; it cannot be bound to `0.0.0.0` through the app. There is no
authentication layer in front of the loopback listener, so do not expose it with
a tunnel, reverse proxy or port-forward. Stop the server or disable MCP when it is
not in use. The HTTP server lives only while RepoPilot is running.

## Client configuration

The **Supported clients** section has a copy button for every client and both
transports. The examples below use placeholders; the copy button is preferable
because it inserts your actual absolute paths.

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

- **Explicit project authorization.** Every project tool checks the MCP allowlist
  and the project must still be attached in RepoPilot.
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

The **Test MCP Connection** button in Settings performs the same handshake
against your current database and transport.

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
