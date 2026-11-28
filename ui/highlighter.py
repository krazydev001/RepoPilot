"""Syntax highlighter for the read-only code editor."""

from __future__ import annotations

import re

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from . import theme

KEYWORDS = {
    "Python": [
        "def", "class", "return", "import", "from", "as", "if", "elif", "else", "for",
        "while", "try", "except", "finally", "with", "lambda", "yield", "raise", "pass",
        "break", "continue", "async", "await", "in", "is", "not", "and", "or", "None",
        "True", "False", "global", "nonlocal", "assert", "del",
    ],
    "JavaScript": [
        "const", "let", "var", "function", "return", "if", "else", "for", "while", "try",
        "catch", "finally", "class", "extends", "new", "this", "async", "await", "import",
        "export", "from", "default", "switch", "case", "break", "continue", "typeof",
        "instanceof", "null", "undefined", "true", "false", "of", "in",
    ],
    "TypeScript": [
        "const", "let", "var", "function", "return", "if", "else", "for", "while", "try",
        "catch", "finally", "class", "extends", "implements", "interface", "type", "enum",
        "new", "this", "async", "await", "import", "export", "from", "default", "switch",
        "case", "break", "continue", "null", "undefined", "true", "false", "public",
        "private", "protected", "readonly", "as", "satisfies",
    ],
    "C#": [
        "using", "namespace", "class", "struct", "interface", "public", "private",
        "protected", "static", "readonly", "void", "async", "await", "return", "if",
        "else", "for", "foreach", "while", "try", "catch", "finally", "new", "var",
        "true", "false", "null",
    ],
    "Java": [
        "class", "interface", "enum", "public", "private", "protected", "static", "final",
        "void", "return", "if", "else", "for", "while", "try", "catch", "finally", "new",
        "true", "false", "null", "extends", "implements", "import", "package",
    ],
    "Rust": [
        "fn", "let", "mut", "struct", "enum", "impl", "trait", "pub", "use", "mod",
        "return", "if", "else", "for", "while", "loop", "match", "async", "await",
        "true", "false", "self", "Self", "crate",
    ],
    "Go": [
        "func", "package", "import", "type", "struct", "interface", "var", "const", "return",
        "if", "else", "for", "range", "switch", "case", "defer", "go", "chan", "map",
        "true", "false", "nil",
    ],
    "SQL": [
        "select", "from", "where", "insert", "into", "values", "update", "set", "delete",
        "join", "left", "right", "inner", "outer", "group", "by", "order", "having",
        "limit", "create", "table", "alter", "drop", "index", "and", "or", "not", "null",
    ],
}

LANGUAGE_BY_EXTENSION = {
    ".py": "Python",
    ".pyw": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".cs": "C#",
    ".java": "Java",
    ".kt": "Rust",
    ".rs": "Rust",
    ".go": "Go",
    ".sql": "SQL",
}


def language_for_path(path: str) -> str:
    lower = (path or "").lower()
    for suffix, language in LANGUAGE_BY_EXTENSION.items():
        if lower.endswith(suffix):
            return language
    return ""


class CodeHighlighter(QSyntaxHighlighter):
    """Pygments-free, Qt-native highlighter for the file viewer."""

    def __init__(self, document, language: str = "") -> None:
        super().__init__(document)
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []

        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor(theme.accent()))
        keyword_format.setFontWeight(QFont.Weight.DemiBold)

        builtin_format = QTextCharFormat()
        builtin_format.setForeground(QColor(theme.WARNING))

        string_format = QTextCharFormat()
        string_format.setForeground(QColor(theme.SUCCESS))

        comment_format = QTextCharFormat()
        comment_format.setForeground(QColor(theme.MUTED))
        comment_format.setFontItalic(True)

        number_format = QTextCharFormat()
        number_format.setForeground(QColor("#7EC8FF"))

        for keyword in KEYWORDS.get(language, KEYWORDS["Python"]):
            self._rules.append(
                (QRegularExpression(rf"\b{re.escape(keyword)}\b"), keyword_format)
            )
        for name in ("self", "this", "cls", "print", "len", "range", "str", "int", "dict", "list"):
            self._rules.append((QRegularExpression(rf"\b{name}\b"), builtin_format))
        self._rules.append(
            (QRegularExpression(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"), string_format)
        )
        if language == "SQL":
            self._rules.append((QRegularExpression(r"--[^\n]*"), comment_format))
        else:
            self._rules.append((QRegularExpression(r"#[^\n]*"), comment_format))
        self._rules.append((QRegularExpression(r"//[^\n]*"), comment_format))
        self._rules.append((QRegularExpression(r"\b\d+(?:\.\d+)?\b"), number_format))

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - Qt API
        for pattern, char_format in self._rules:
            iterator = pattern.globalMatch(text)
            while iterator.hasNext():
                match = iterator.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), char_format)
