from __future__ import annotations

from repopilot.projects.scanner import DEFAULT_IGNORED_DIRS
from repopilot.security.guard import is_secret_path, redact, scan_staged, scan_text


def test_secret_paths_are_recognised():
    assert is_secret_path(".env")
    assert is_secret_path("config/.env.local")
    assert is_secret_path("keys/server.pem")
    assert is_secret_path("id_rsa")
    assert not is_secret_path("src/main.py")
    assert not is_secret_path("environment.md")


def test_scan_text_finds_common_credentials():
    text = (
        "normal = 1\n"
        "api_key = 'abcdefgh12345678'\n"
        "token = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789'\n"
    )
    findings = scan_text(text, "config.py")
    rules = {finding["rule"] for finding in findings}
    assert "assigned credential" in rules or "GitHub token" in rules
    assert all("[redacted]" in finding["preview"] or "gh[" in finding["preview"] for finding in findings)


def test_redact_hides_secret_values():
    assert "supersecret" not in redact("api_key = 'supersecretvalue'")
    assert "sk-" in redact("key = sk-abcdefghijklmnopqrstuvwxyz")


def test_scan_staged_blocks_secret_files_and_added_keys():
    diff = (
        "+++ b/src/config.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+SETTINGS = {}\n"
        "+password = 'hunter2hunter2'\n"
    )
    findings = scan_staged(["config/.env", "src/config.py"], diff)
    paths = {finding["path"] for finding in findings}
    assert "config/.env" in paths
    assert "src/config.py" in paths
    assert any(finding["rule"] == "secret file name" for finding in findings)


def test_trap_pack_is_never_scanned():
    assert "agentware-trap-pack" in DEFAULT_IGNORED_DIRS
