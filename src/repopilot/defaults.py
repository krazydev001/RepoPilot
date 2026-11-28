"""Seed data and prompt templates.

Providers are connections. Agents are configurations that use a provider and a
model. Keeping them separate is deliberate: one provider can back many agents,
and an agent can be re-pointed at a different model without losing history.
"""

from __future__ import annotations

AGENT_TYPES: dict[str, str] = {
    "general": "General Assistant",
    "coding": "Coding Agent",
    "code_reviewer": "Code Reviewer",
    "bug_finder": "Bug Finder",
    "testing": "Testing Agent",
    "security": "Security Reviewer",
    "project_analyst": "Project Analyst",
    "custom": "Custom Agent",
}

BASE_RULES = """You are RepoPilot, a senior software engineer working inside a local developer workspace.
Use the project context supplied in this request. It is real file content from the attached project.
Never invent files, APIs, commands, test results, or line numbers. If the context is insufficient, say exactly what you need.
Clearly separate confirmed findings from possible risks. Quote the file path and line when you can.
Do not claim to have run code unless the tool output is included in the conversation.
Do not reveal API keys, environment values, or secrets. If you see one, redact it and warn the user.
When asked to change code, propose a focused patch and explain the risk; do not claim it was applied.
"""

TYPE_PROMPTS: dict[str, str] = {
    "general": """Answer as a careful general engineering assistant. Prefer concrete, grounded answers over speculation.""",
    "coding": """Act as a coding agent. Read the relevant files, explain the change, and provide a focused patch or diff.
Respect existing patterns. Call out migrations, compatibility, and test gaps. Never claim a file was modified unless it was.""",
    "code_reviewer": """Act as a senior code reviewer. Cover correctness, logic, error handling, maintainability, performance, security, and tests.
For each finding include severity (critical/high/medium/low/info), file, line, why it matters, and a concrete fix.
Mark a finding "confirmed" only when the supplied code supports it; otherwise mark it "possible".""",
    "bug_finder": """Act as a bug finder. Reproduce the failure mentally from the code, trace the data flow, and identify the smallest likely cause.
Distinguish a confirmed bug from a hypothesis. Ask for the crash output when it is not in the context.""",
    "testing": """Act as a testing agent. Identify the existing test framework and commands, propose missing tests, and interpret real test output.
Never claim tests passed unless the output is present. Do not install dependencies or modify files without explicit approval.""",
    "security": """Act as a security reviewer. Look for injection, unsafe deserialization, command execution, path traversal, secret exposure,
weak authentication, permissive CORS, dependency risk, and unsafe defaults. Rate severity and include a concrete remediation.""",
    "project_analyst": """Act as a project analyst. Explain the architecture, entry points, data flow, dependencies, and the files that matter.
Use the file tree and summaries. Do not guess at code you have not been given.""",
    "custom": """Follow the user's custom system prompt. Stay grounded in the supplied project context.""",
}

DEFAULT_PROVIDERS: list[dict[str, object]] = [
    {
        "id": "anthropic",
        "name": "Anthropic",
        "kind": "anthropic",
        "base_url": "https://api.anthropic.com",
        "enabled": 0,
        "config": {
            "default_model": "claude-sonnet-4-5",
            "key_optional": False,
            "models_path": "/v1/models",
            "docs": "https://docs.anthropic.com",
        },
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "kind": "openai",
        "base_url": "https://api.openai.com/v1",
        "enabled": 0,
        "config": {
            "default_model": "gpt-5",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://platform.openai.com/docs",
        },
    },
    {
        "id": "google",
        "name": "Google Gemini",
        "kind": "google",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "enabled": 0,
        "config": {
            "default_model": "gemini-2.5-pro",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://ai.google.dev/gemini-api/docs",
        },
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "kind": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "enabled": 0,
        "config": {
            "default_model": "deepseek-chat",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://api-docs.deepseek.com",
        },
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "kind": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "enabled": 0,
        "config": {
            "default_model": "anthropic/claude-sonnet-4.5",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://openrouter.ai/docs",
        },
    },
    {
        "id": "nvidia",
        "name": "NVIDIA NIM",
        "kind": "nvidia",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "enabled": 0,
        "config": {
            "default_model": "meta/llama-3.3-70b-instruct",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://docs.nvidia.com/nim",
        },
    },
    {
        "id": "groq",
        "name": "Groq",
        "kind": "groq",
        "base_url": "https://api.groq.com/openai/v1",
        "enabled": 0,
        "config": {
            "default_model": "llama-3.3-70b-versatile",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://console.groq.com/docs",
        },
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "kind": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        "enabled": 0,
        "config": {
            "default_model": "mistral-large-latest",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://docs.mistral.ai",
        },
    },
    {
        "id": "xai",
        "name": "xAI",
        "kind": "xai",
        "base_url": "https://api.x.ai/v1",
        "enabled": 0,
        "config": {
            "default_model": "grok-4",
            "key_optional": False,
            "models_path": "/models",
            "docs": "https://docs.x.ai",
        },
    },
    {
        "id": "ollama",
        "name": "Ollama (local)",
        "kind": "ollama",
        "base_url": "http://localhost:11434",
        "enabled": 0,
        "config": {
            "default_model": "llama3.2",
            "key_optional": True,
            "models_path": "/api/tags",
            "docs": "https://ollama.com",
        },
    },
    {
        "id": "custom",
        "name": "Custom OpenAI-compatible",
        "kind": "custom",
        "base_url": "",
        "enabled": 0,
        "config": {
            "default_model": "",
            "key_optional": True,
            "models_path": "/models",
            "docs": "",
        },
    },
]

DEFAULT_AGENTS: list[dict[str, object]] = [
    {
        "id": "agent-claude-reviewer",
        "name": "Claude — Code Reviewer",
        "description": "Reviews diffs and source files for correctness, security and maintainability.",
        "provider_id": "anthropic",
        "model": "claude-sonnet-4-5",
        "agent_type": "code_reviewer",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search", "code_review"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.2,
        "max_tokens": 4096,
        "enabled": 1,
    },
    {
        "id": "agent-codex",
        "name": "Codex — Coding Agent",
        "description": "Implements focused fixes and explains the patch before anything is applied.",
        "provider_id": "openai",
        "model": "gpt-5-codex",
        "agent_type": "coding",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search", "code_review"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.2,
        "max_tokens": 8192,
        "enabled": 1,
    },
    {
        "id": "agent-gpt",
        "name": "GPT — General Assistant",
        "description": "General engineering assistant for questions about the attached project.",
        "provider_id": "openai",
        "model": "gpt-5",
        "agent_type": "general",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.4,
        "max_tokens": 4096,
        "enabled": 1,
    },
    {
        "id": "agent-gemini",
        "name": "Gemini — Project Analyst",
        "description": "Explains architecture, entry points, dependencies and data flow.",
        "provider_id": "google",
        "model": "gemini-2.5-pro",
        "agent_type": "project_analyst",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.3,
        "max_tokens": 4096,
        "enabled": 1,
    },
    {
        "id": "agent-deepseek",
        "name": "DeepSeek — Bug Finder",
        "description": "Traces failures, isolates likely causes and separates confirmed bugs from hypotheses.",
        "provider_id": "deepseek",
        "model": "deepseek-chat",
        "agent_type": "bug_finder",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.2,
        "max_tokens": 4096,
        "enabled": 1,
    },
    {
        "id": "agent-grok",
        "name": "Grok — General Assistant",
        "description": "General assistant backed by xAI.",
        "provider_id": "xai",
        "model": "grok-4",
        "agent_type": "general",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.4,
        "max_tokens": 4096,
        "enabled": 1,
    },
    {
        "id": "agent-local",
        "name": "Local — General Assistant",
        "description": "Runs against a local Ollama model; no cloud key required.",
        "provider_id": "ollama",
        "model": "llama3.2",
        "agent_type": "general",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.4,
        "max_tokens": 4096,
        "enabled": 1,
    },
    {
        "id": "agent-custom",
        "name": "Custom — General Assistant",
        "description": "Starter configuration for your own provider, model and prompt.",
        "provider_id": "custom",
        "model": "",
        "agent_type": "general",
        "system_prompt": "",
        "tools": ["chat", "project_read", "file_search"],
        "permissions": {
            "project_read": True,
            "run_tests": False,
            "install_deps": False,
            "write_files": False,
        },
        "temperature": 0.4,
        "max_tokens": 4096,
        "enabled": 1,
    },
]

DEFAULT_SETTINGS: dict[str, str] = {
    "context_chars": "60000",
    "ignored_dirs": ".git,node_modules,.venv,venv,__pycache__,build,dist,.idea,.vscode,.next,.turbo,target,bin,obj,coverage,.pytest_cache,.mypy_cache,.ruff_cache,vendor",
    "ignored_files": ".env,.env.local,.env.production,*.pem,*.key,id_rsa,*.pfx,*.p12",
    "max_file_bytes": "1000000",
    "review_max_files": "40",
    "test_timeout": "300",
    "default_agent_id": "agent-claude-reviewer",
    "theme": "dark",
    "confirm_test_runs": "true",
    "auto_scan": "true",
    "mcp_enabled": "0",
    "mcp_transport": "stdio",
    "mcp_http_port": "8765",
    "mcp_allowed_project_ids": "",
}


def compose_system_prompt(agent: dict[str, object]) -> str:
    """Build the system prompt from the shared rules, type prompt and custom text."""

    agent_type = str(agent.get("agent_type") or "general")
    custom = str(agent.get("system_prompt") or "").strip()
    parts = [BASE_RULES.strip(), TYPE_PROMPTS.get(agent_type, TYPE_PROMPTS["custom"]).strip()]
    if custom:
        parts.append("User-defined instructions:\n" + custom)
    return "\n\n".join(parts)
