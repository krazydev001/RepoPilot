from __future__ import annotations

from repopilot.projects.context import ContextEngine, _chunk_content


def test_chunk_content_keeps_matching_region_and_respects_budget():
    lines = [f"line {number} filler filler filler filler" for number in range(400)]
    lines[250] = "def handle_needle(value):"
    lines[251] = "    return value"
    content = "\n".join(lines)

    clipped = _chunk_content(content, ["needle"], 4000)
    assert "handle_needle" in clipped
    assert len(clipped) < len(content)
    assert len(clipped) <= 4600
    assert "excerpted around matching lines" in clipped
    assert "line 5 filler" not in clipped


def test_chunk_content_short_files_are_untouched():
    content = "def small():\n    return 1\n"
    assert _chunk_content(content, ["small"], 4000) == content


def test_select_uses_chunking_and_budget(tmp_path):
    source = tmp_path / "big.py"
    body = "\n".join(f"x_{number} = {number}" for number in range(2000))
    body += "\n\ndef rare_handler():\n    return 'needle value'\n"
    source.write_text(body, encoding="utf-8")
    project = {
        "id": "p",
        "name": "chunked",
        "root_path": str(tmp_path),
        "index": {
            "summary": "A large module.",
            "files": [
                {
                    "path": "big.py",
                    "language": "Python",
                    "binary": False,
                    "too_large": False,
                    "lines": 2004,
                }
            ],
            "important_files": ["big.py"],
            "entry_points": [],
            "tests": [],
        },
    }

    bundle = ContextEngine(default_budget=6000).select(project, "Where is rare_handler?")
    assert bundle["files"]
    assert "big.py" in bundle["text"]
    assert "rare_handler" in bundle["text"]
    assert bundle["approx_chars"] <= 9000
