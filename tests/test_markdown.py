from __future__ import annotations

from ui.markdown import render_markdown


def test_basic_blocks_and_inline_formatting():
    html, blocks = render_markdown(
        "# Title\n\nSome **bold** and *italic* text with `inline()`.\n\n- one\n- two\n"
    )
    assert "Title" in html
    assert "<b>bold</b>" in html
    assert "<i>italic</i>" in html
    assert "<li" in html
    assert blocks == []


def test_code_fence_is_highlighted_and_copyable():
    html, blocks = render_markdown("Before\n\n```python\ndef greet(name):\n    return f'hi {name}'\n```\n\nAfter")
    assert len(blocks) == 1
    assert "def" in blocks[0]
    assert "rp-copy:0" in html
    assert "Consolas" in html


def test_html_is_escaped():
    html, _ = render_markdown("<script>alert('x')</script>")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_table_rendering():
    html, _ = render_markdown("| A | B |\n|---|---|\n| 1 | 2 |\n")
    assert "<th" in html
    assert ">1<" in html


def test_empty_input():
    html, blocks = render_markdown("")
    assert "empty message" in html
    assert blocks == []
