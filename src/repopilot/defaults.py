"""Seed data and prompt templates.

Providers are the only configurable connections. RepoPilot keeps a single
selected provider/model pair; there are no user-defined agents or agent
configurations. Task intent is expressed by one of three modes — research,
manual or autonomous — which selects the system prompt for the request.
"""

from __future__ import annotations

from .config import MCP_DEFAULT_PORT

BASE_RULES = """You are RepoPilot, a senior software engineer working inside a local developer workspace.
Use the project context supplied in this request. It is real file content from the attached project.
Never invent files, APIs, commands, test results, or line numbers. If the context is insufficient, say exactly what you need.
Clearly separate confirmed findings from possible risks. Quote the file path and line when you can.
Do not claim to have run code unless the tool output is included in the conversation.
Do not reveal API keys, environment values, or secrets. If you see one, redact it and warn the user.
You cannot modify files yourself. Any code you show is a proposed patch for the user to review.
"""

MODES: dict[str, str] = {
    "research": "Research",
    "manual": "Manual",
    "autonomous": "Autonomous",
}

# UI-friendly alias; modes are the only task identities now.
MODE_LABELS: dict[str, str] = MODES

MODE_DESCRIPTIONS: dict[str, str] = {
    "research": "Investigate and report. No changes are proposed or applied.",
    "manual": "Find the cause and prepare a fix for your review.",
    "autonomous": "Investigate, propose a complete fix and verify it.",
}

REPORT_CONTRACT = """Keep reports compact and scannable. Use these short sections when reporting findings:
## Findings
- [Severity] Short bug title — `file:line`
## Root cause
One short paragraph.
## Files
Only the files that matter, with the reason each one matters.
## Fix
A reviewable patch in a fenced code block, or “none — research only”.
## Verification
Concrete tests or manual checks. Never claim a test passed unless tool output is in the conversation.
## Summary
Two to four bullets. Put long code under the relevant section, not in colourful cards."""

MODE_PROMPTS: dict[str, str] = {
    "research": """Work in RESEARCH mode. Investigate the repository and produce a detailed, well-structured report.
Cover architecture, relevant files, observed behaviour and likely causes. Do not propose patches or edits and do not claim any file was changed.
End with a short summary of what is confirmed versus unknown.

""" + REPORT_CONTRACT,
    "manual": """Work in MANUAL mode. Investigate the issue, identify the root cause and suggest a concrete solution.
Present the proposed change as a reviewable patch with exact file paths and line references. Explain the risk and what the user should check before applying it.
Never claim that a change was applied or that tests were run.

""" + REPORT_CONTRACT,
    "autonomous": """Work in AUTONOMOUS mode. Investigate the repository, identify bugs and root causes, and produce a complete, actionable fix plan.
For every change give the exact file, the full proposed patch, the reasoning and the verification steps (tests or manual checks) the user should run.
Be explicit that the user must apply the patch; never claim a file was modified or a test passed.

""" + REPORT_CONTRACT,
}

DEFAULT_MODE = "manual"


def compose_system_prompt(mode: str | None = None) -> str:
    """Build the system prompt from shared rules and the selected task mode."""

    selected = str(mode or DEFAULT_MODE)
    if selected not in MODE_PROMPTS:
        selected = DEFAULT_MODE
    return "\n\n".join((BASE_RULES.strip(), MODE_PROMPTS[selected].strip()))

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

DEFAULT_SETTINGS: dict[str, str] = {
    "context_chars": "60000",
    "ignored_dirs": ".git,node_modules,.venv,venv,__pycache__,build,dist,.idea,.vscode,.next,.turbo,target,bin,obj,coverage,.pytest_cache,.mypy_cache,.ruff_cache,vendor",
    "ignored_files": ".env,.env.local,.env.production,*.pem,*.key,id_rsa,*.pfx,*.p12",
    "max_file_bytes": "1000000",
    "test_timeout": "300",
    "selected_provider_id": "",
    "selected_model": "",
    "task_mode": DEFAULT_MODE,
    "theme_mode": "dark",
    "background_glow": "true",
    "ambient_effects": "true",
    "animations": "true",
    "animation_intensity": "balanced",
    "dynamic_accents": "true",
    "reduce_motion": "false",
    "confirm_test_runs": "true",
    "auto_scan": "true",
    "mcp_enabled": "0",
    "mcp_transport": "stdio",
    "mcp_http_port": str(MCP_DEFAULT_PORT),
    "mcp_allowed_project_ids": "",
}
