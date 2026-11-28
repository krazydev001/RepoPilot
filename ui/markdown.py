"""Markdown to Qt rich-text rendering.

Tuned for the chat redesign: document-like spacing, subtle code blocks with a
copy affordance, quiet tables and one accent colour for links and actions.
"""

from __future__ import annotations

import html
import re
from typing import Tuple

from . import theme

FENCE = re.compile(r"^```([A-Za-z0-9_+.#-]*)[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
TABLE_SEPARATOR = re.compile(r"^\s*\|?[\s:|-]+\|[\s:|-]*$")
LIST_ITEM = re.compile(r"^\s*([-*+]|\d+[.)])\s+(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
HR = re.compile(r"^\s*(?:---|\*\*\*|___)\s*$")
QUOTE = re.compile(r"^\s*>\s?(.*)$")
PLACEHOLDER = re.compile(r"^\x00B(\d+)\x00$")


def _escape(value: str) -> str:
    return html.escape(value, quote=False)


def _highlight(code: str, language: str) -> str:
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import TextLexer, get_lexer_by_name
    except ImportError:  # pragma: no cover - Pygments is a declared dependency
        return _escape(code)
    lexer = TextLexer()
    if language:
        try:
            lexer = get_lexer_by_name(language, stripall=False)
        except Exception:
            lexer = TextLexer()
    formatter = HtmlFormatter(nowrap=True, noclasses=True, style="monokai")
    try:
        return highlight(code, lexer, formatter).rstrip("\n")
    except Exception:  # pragma: no cover - defensive
        return _escape(code)


def _preserve_layout(fragment: str) -> str:
    lines = []
    for line in fragment.replace("\t", "    ").split("\n"):
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        lines.append("&nbsp;" * indent + stripped)
    return "<br>".join(lines)


def _code_block_html(code: str, language: str, index: int) -> str:
    accent = theme.accent()
    label = _escape(language or "text")
    body = _preserve_layout(_highlight(code.rstrip("\n"), language))
    return (
        '<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="margin:14px 0; background-color:{theme.CODE};">'
        f'<tr><td style="padding:9px 14px 3px 14px; color:{theme.FAINT}; '
        f'font-family:Consolas; font-size:8pt;">{label}'
        f'<span style="color:{theme.BORDER};"> &nbsp;·&nbsp; </span>'
        f'<a href="rp-copy:{index}" style="color:{accent}; text-decoration:none;">Copy</a>'
        "</td></tr>"
        f'<tr><td style="padding:0 14px 13px 14px;">'
        f'<span style="font-family:Consolas,monospace; font-size:9pt; color:{theme.TEXT};">{body}</span>'
        "</td></tr></table>"
    )


def _inline(text: str) -> str:
    accent = theme.accent()
    stashed: list[str] = []

    def stash_code(match: re.Match[str]) -> str:
        value = _escape(match.group(1))
        stashed.append(
            f'<span style="font-family:Consolas,monospace; '
            f'background-color:{theme.SURFACE_RAISED}; '
            f'color:{theme.TEXT};">&nbsp;{value}&nbsp;</span>'
        )
        return f"\x00C{len(stashed) - 1}\x00"

    text = re.sub(r"`([^`\n]+)`", stash_code, text)
    text = _escape(text)
    text = re.sub(
        r"\[([^\]]+)\]\((https?://[^\s)]+)\)",
        rf'<a href="\2" style="color:{accent}; text-decoration:none;">\1</a>',
        text,
    )
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"__([^_\n]+)__", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", text)
    text = re.sub(r"~~([^~\n]+)~~", r"<s>\1</s>", text)
    for index, span in enumerate(stashed):
        text = text.replace(f"\x00C{index}\x00", span)
    return text


def _table_html(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    header, body_rows = rows[0], rows[1:]
    cells = "".join(
        f'<th align="left" style="padding:6px 10px 6px 0; color:{theme.MUTED}; '
        f'border-bottom:1px solid {theme.BORDER}; font-weight:600;">{_inline(cell)}</th>'
        for cell in header
    )
    body = ""
    for row in body_rows:
        body += "<tr>" + "".join(
            f'<td style="padding:6px 10px 6px 0; border-bottom:1px solid {theme.BORDER};">{_inline(cell)}</td>'
            for cell in row
        ) + "</tr>"
    head = f"<tr>{cells}</tr>"
    return (
        '<table width="100%" cellspacing="0" cellpadding="0" style="margin:10px 0;">'
        f"{head}{body}</table>"
    )


def render_markdown(text: str) -> Tuple[str, list[str]]:
    """Return ``(html, code_blocks)`` for the supplied Markdown source."""

    blocks: list[str] = []
    rendered_blocks: list[str] = []

    def stash(match: re.Match[str]) -> str:
        language = (match.group(1) or "").strip()
        code = match.group(2)
        blocks.append(code)
        rendered_blocks.append(_code_block_html(code, language, len(rendered_blocks)))
        return f"\n\x00B{len(blocks) - 1}\x00\n"

    source = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    source = FENCE.sub(stash, source)
    lines = source.split("\n")

    out: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []
    ordered = False
    quote: list[str] = []
    table: list[list[str]] = []

    def flush_paragraph() -> None:
        if paragraph:
            body = "<br>".join(_inline(line) for line in paragraph)
            out.append(f'<p style="margin:8px 0; line-height:168%;">{body}</p>')
            paragraph.clear()

    def flush_list() -> None:
        nonlocal ordered
        if items:
            tag = "ol" if ordered else "ul"
            rows = "".join(f'<li style="margin:4px 0;">{_inline(item)}</li>' for item in items)
            out.append(
                f'<{tag} style="margin:8px 0 8px 6px; -qt-list-indent:1;">{rows}</{tag}>'
            )
            items.clear()
        ordered = False

    def flush_quote() -> None:
        if quote:
            body = "<br>".join(_inline(line) for line in quote)
            out.append(
                '<table cellspacing="0" cellpadding="0" style="margin:10px 0;"><tr>'
                f'<td style="border-left:2px solid {theme.BORDER_STRONG}; padding-left:14px; '
                f'color:{theme.MUTED};">{body}</td></tr></table>'
            )
            quote.clear()

    def flush_table() -> None:
        if table:
            out.append(_table_html(table))
            table.clear()

    def flush_all() -> None:
        flush_paragraph()
        flush_list()
        flush_quote()
        flush_table()

    for line in lines:
        placeholder = PLACEHOLDER.match(line.strip())
        if placeholder:
            flush_all()
            out.append(rendered_blocks[int(placeholder.group(1))])
            continue

        stripped = line.strip()

        if not stripped:
            flush_all()
            continue

        if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if TABLE_SEPARATOR.match(stripped) and table:
                continue
            flush_paragraph()
            flush_list()
            flush_quote()
            table.append(cells)
            continue

        if table:
            flush_table()

        heading = HEADING.match(line)
        if heading:
            flush_all()
            level = len(heading.group(1))
            sizes = {1: "19pt", 2: "15pt", 3: "13pt", 4: "11pt", 5: "11pt", 6: "10pt"}
            margins = "18px 0 8px 0" if level <= 2 else "14px 0 6px 0"
            out.append(
                f'<p style="margin:{margins}; font-size:{sizes[level]}; font-weight:700; '
                f'letter-spacing:-0.2px;">{_inline(heading.group(2))}</p>'
            )
            continue

        if HR.match(line):
            flush_all()
            out.append(f'<hr style="border:none; border-top:1px solid {theme.BORDER}; margin:16px 0;">')
            continue

        quote_match = QUOTE.match(line)
        if quote_match:
            flush_paragraph()
            flush_list()
            quote.append(quote_match.group(1))
            continue
        flush_quote()

        list_match = LIST_ITEM.match(line)
        if list_match:
            flush_paragraph()
            is_ordered = list_match.group(1)[0].isdigit()
            if items and is_ordered != ordered:
                flush_list()
            ordered = is_ordered
            items.append(list_match.group(2))
            continue
        flush_list()

        paragraph.append(stripped)

    flush_all()

    rendered = "".join(out).strip()
    if not rendered:
        rendered = f'<p style="margin:8px 0; color:{theme.MUTED};">(empty message)</p>'
    return rendered, blocks
