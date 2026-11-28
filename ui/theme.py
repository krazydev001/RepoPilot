"""Design system: palette, typography and the Qt stylesheet.

The interface follows a minimal dark chat layout: pure black canvas, a quiet
sidebar, near-invisible separators and one accent colour.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication

BACKGROUND = "#000000"
SIDEBAR = "#101010"
SURFACE = "#181818"
SURFACE_RAISED = "#1E1E1E"
COMPOSER = "#242424"
CODE = "#0D0D0D"
BORDER = "#262626"
BORDER_STRONG = "#303030"
TEXT = "#F5F5F5"
MUTED = "#A1A1AA"
FAINT = "#6E6E76"
ACCENT = "#7C6CFF"
ACCENT_ALT = "#10A37F"
DANGER = "#FF7A85"
SUCCESS = "#4ADE80"
WARNING = "#E8C36B"

SEVERITY_COLORS = {
    "critical": "#FF6B7A",
    "high": "#FF9F6B",
    "medium": "#E8C36B",
    "low": "#7EC8FF",
    "info": "#A1A1AA",
}

_accent = ACCENT

STYLESHEET = """
* {
    font-family: "Segoe UI", "Inter", "Segoe UI Variable", sans-serif;
    font-size: 10pt;
    color: #F5F5F5;
}
QMainWindow, QDialog { background-color: #000000; }
QWidget#Root { background-color: #000000; }
QWidget#Sidebar { background-color: #101010; border-right: 1px solid #1A1A1A; }
QWidget#ChatHeader { background-color: #000000; border-bottom: 1px solid #171717; }
QWidget#PageHeader { background-color: #000000; }
QFrame#Surface { background-color: #141414; border: none; border-radius: 14px; }
QFrame#Card { background-color: #141414; border: none; border-radius: 14px; }
QFrame#MessageBubble { background-color: #242424; border: none; border-radius: 16px; }
QFrame#ComposerShell { background-color: #242424; border: 1px solid #303030; border-radius: 26px; }
QFrame#Divider { background-color: #1E1E1E; max-height: 1px; min-height: 1px; border: none; }
QFrame#SoftDivider { background-color: #191919; max-height: 1px; min-height: 1px; border: none; }

QPushButton {
    background-color: #181818;
    border: 1px solid #2A2A2A;
    border-radius: 14px;
    padding: 7px 14px;
    color: #F5F5F5;
}
QPushButton:hover { background-color: #1F1F1F; border-color: #333333; }
QPushButton:pressed { background-color: #151515; }
QPushButton:disabled { color: #5C5C64; border-color: #1E1E1E; background-color: #111111; }
QPushButton[variant="primary"] {
    background-color: __ACCENT__;
    border: 1px solid __ACCENT__;
    color: #FFFFFF;
    font-weight: 600;
    border-radius: 14px;
}
QPushButton[variant="primary"]:hover { background-color: __ACCENT_HOVER__; border-color: __ACCENT_HOVER__; }
QPushButton[variant="primary"]:disabled { background-color: #1C1A26; border-color: #262233; color: #6E688B; }
QPushButton[variant="danger"] { color: #FF7A85; border-color: #3A2427; }
QPushButton[variant="danger"]:hover { background-color: #231719; border-color: #5A2F36; }
QPushButton[variant="danger"]:disabled { color: #6E4A4E; border-color: #241C1E; background-color: #0E0E0E; }
QPushButton[variant="ghost"] {
    background-color: transparent;
    border: none;
    color: #A1A1AA;
    padding: 6px 10px;
    border-radius: 10px;
}
QPushButton[variant="ghost"]:hover { color: #F5F5F5; background-color: #1A1A1A; }
QPushButton[variant="icon"] {
    background-color: transparent;
    border: none;
    border-radius: 9px;
    padding: 4px;
}
QPushButton[variant="icon"]:hover { background-color: #1C1C1C; }
QPushButton[variant="send"] {
    background-color: __ACCENT__;
    border: none;
    border-radius: 18px;
    padding: 0;
}
QPushButton[variant="send"]:hover { background-color: __ACCENT_HOVER__; }
QPushButton[variant="send"]:disabled { background-color: #303030; }
QPushButton[variant="stop"] {
    background-color: #F5F5F5;
    border: none;
    border-radius: 18px;
    padding: 0;
}
QPushButton[variant="stop"]:hover { background-color: #FFFFFF; }
QPushButton[variant="nav"] {
    background-color: transparent;
    border: none;
    border-radius: 9px;
    padding: 8px 10px;
    text-align: left;
    color: #A1A1AA;
    font-weight: 500;
}
QPushButton[variant="nav"]:hover { background-color: #181818; color: #F5F5F5; }
QPushButton[variant="nav"]:checked { background-color: #1E1E1E; color: #F5F5F5; }
QPushButton[variant="suggestion"] {
    background-color: transparent;
    border: 1px solid #242424;
    border-radius: 18px;
    padding: 9px 16px;
    color: #C9C9CF;
    text-align: left;
}
QPushButton[variant="suggestion"]:hover { background-color: #131313; border-color: #333333; color: #F5F5F5; }

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #141414;
    border: 1px solid #242424;
    border-radius: 10px;
    padding: 8px 10px;
    selection-background-color: __ACCENT__;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #3D3D3D;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color: #5C5C64; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background-color: #1E1E1E;
    border: 1px solid #2A2A2A;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: #2C2C2C;
    outline: none;
}
QPlainTextEdit#ComposerInput {
    background-color: transparent;
    border: none;
    padding: 2px 4px;
}
QComboBox#ComposerSelect {
    background-color: transparent;
    border: none;
    color: #A1A1AA;
    padding: 4px 16px 4px 6px;
    border-radius: 8px;
    font-size: 9pt;
}
QComboBox#ComposerSelect:hover { color: #F5F5F5; background-color: #2C2C2C; }
QComboBox#ComposerSelect:focus { border: none; }
QPlainTextEdit#CodeView, QTextBrowser#CodeView {
    background-color: #0B0B0B;
    border: 1px solid #1E1E1E;
    border-radius: 12px;
    padding: 8px;
}
QPlainTextEdit#Output {
    background-color: #0B0B0B;
    border: 1px solid #1C1C1C;
    border-radius: 10px;
}
QPlainTextEdit#ReadOnlyText {
    background-color: transparent;
    border: none;
}

QListWidget, QTreeWidget {
    background-color: transparent;
    border: none;
    outline: none;
    selection-background-color: #202020;
    selection-color: #F5F5F5;
}
QListWidget#ConversationList::item {
    padding: 7px 9px;
    border-radius: 8px;
    margin: 1px 4px;
    color: #C9C9CF;
}
QListWidget#ConversationList::item:hover { background-color: #181818; color: #F5F5F5; }
QListWidget#ConversationList::item:selected { background-color: #1F1F1F; color: #F5F5F5; }
QListWidget#SettingsNav { background-color: transparent; }
QListWidget#SettingsNav::item { padding: 9px 10px; border-radius: 9px; margin: 1px 2px; color: #A1A1AA; }
QListWidget#SettingsNav::item:hover { background-color: #171717; color: #F5F5F5; }
QListWidget#SettingsNav::item:selected { background-color: #1F1F1F; color: #F5F5F5; }
QListWidget::item:selected, QListWidget::item:selected:!active { background-color: #202020; color: #F5F5F5; }
QTreeWidget::item { padding: 4px 2px; border-radius: 6px; }
QTreeWidget::item:hover { background-color: #161616; }
QTreeWidget::item:selected { background-color: #202020; }
QHeaderView::section {
    background-color: transparent;
    color: #7A7A82;
    border: none;
    border-bottom: 1px solid #1E1E1E;
    padding: 6px 4px;
    font-size: 9pt;
}

QTabWidget::pane { border: none; background-color: transparent; top: 0; }
QTabBar::tab {
    background: transparent;
    color: #8A8A92;
    padding: 7px 13px;
    margin-right: 4px;
    border: none;
    border-radius: 8px;
}
QTabBar::tab:selected { background-color: #1A1A1A; color: #F5F5F5; }
QTabBar::tab:hover { color: #F5F5F5; }

QScrollArea { border: none; background-color: transparent; }
QScrollArea > QWidget > QWidget { background-color: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background-color: #262626; border-radius: 4px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background-color: #3A3A3A; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background-color: #262626; border-radius: 4px; min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QCheckBox { color: #E5E5E7; spacing: 8px; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #3A3A3A; border-radius: 4px; background-color: #141414; }
QCheckBox::indicator:hover { border-color: __ACCENT__; }
QCheckBox::indicator:checked { background-color: __ACCENT__; border-color: __ACCENT__; }
QGroupBox { border: none; background-color: #101010; border-radius: 12px; margin-top: 16px; padding: 14px 12px 10px 12px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #8A8A92; font-size: 9pt; }

QLabel[role="muted"] { color: #A1A1AA; }
QLabel[role="faint"] { color: #6E6E76; }
QLabel[role="title"] { font-size: 19pt; font-weight: 700; letter-spacing: -0.3px; }
QLabel[role="subtitle"] { font-size: 11pt; font-weight: 600; }
QLabel[role="section"] { font-size: 8pt; font-weight: 600; color: #7A7A82; letter-spacing: 0.9px; }
QLabel[role="badge"] {
    background-color: #1A1A1A;
    border-radius: 6px;
    padding: 2px 7px;
    color: #A1A1AA;
    font-size: 8pt;
}
QLabel[role="error"] { color: #FF7A85; }
QLabel[role="success"] { color: #4ADE80; }
QLabel[role="warning"] { color: #E8C36B; }

QStatusBar { background-color: #0A0A0A; border-top: 1px solid #1A1A1A; color: #7A7A82; }
QStatusBar::item { border: none; }
QSplitter::handle { background-color: #161616; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QMenu {
    background-color: #1E1E1E;
    border: 1px solid #2A2A2A;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item { padding: 8px 26px 8px 12px; border-radius: 7px; color: #E5E5E7; }
QMenu::item:selected { background-color: #2C2C2C; color: #FFFFFF; }
QMenu::item:disabled { color: #6E6E76; }
QMenu::separator { height: 1px; background-color: #2A2A2A; margin: 6px 8px; }
QMenu::indicator { width: 12px; height: 12px; }
QToolTip {
    background-color: #1E1E1E;
    color: #F5F5F5;
    border: 1px solid #303030;
    padding: 5px 8px;
}
QProgressBar { background-color: #141414; border: none; border-radius: 4px; text-align: center; color: #A1A1AA; }
QProgressBar::chunk { background-color: __ACCENT__; border-radius: 4px; }
"""


def accent() -> str:
    return _accent


def set_accent(color: str) -> str:
    global _accent
    candidate = QColor(str(color or "").strip())
    if candidate.isValid():
        _accent = candidate.name()
    return _accent


def _accent_variants(color: str) -> tuple[str, str]:
    base = QColor(color)
    hover = QColor(base).lighter(112).name()
    soft = QColor(base)
    soft.setAlpha(255)
    soft = soft.darker(190).name()
    return hover, soft


def stylesheet(color: str | None = None) -> str:
    chosen = color or _accent
    hover, soft = _accent_variants(chosen)
    return (
        STYLESHEET.replace("__ACCENT_HOVER__", hover)
        .replace("__ACCENT_SOFT__", soft)
        .replace("__ACCENT__", chosen)
    )


def app_icon() -> QIcon:
    from .paths import asset_path

    path = asset_path("icons/logo.svg")
    return QIcon(str(path)) if path.exists() else QIcon()


def apply_theme(app: QApplication, color: str | None = None, font_size: int = 10) -> None:
    """Apply palette, font and stylesheet. Safe to call again for appearance changes."""

    chosen = set_accent(color or _accent)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", font_size))
    app.setWindowIcon(app_icon())

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BACKGROUND))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#141414"))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(chosen))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(SURFACE_RAISED))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(FAINT))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(chosen))


def apply_appearance(app: QApplication, color: str, font_size: int) -> None:
    apply_theme(app, color, font_size)
