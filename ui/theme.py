"""Design system: deep-charcoal palette, mode accents and the Qt stylesheet.

The interface is intentionally quiet: near-black surfaces, hairline borders,
restrained typography and a single accent that changes with the task mode.
Research is calm blue, Manual is neutral violet and Autonomous is a muted
orange. Motion is handled in :mod:`ui.motion` and respects reduced-motion
preferences.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication

BACKGROUND = "#0A0A0C"
SIDEBAR = "#0B0B0F"
SURFACE = "#141418"
SURFACE_RAISED = "#1A1A20"
COMPOSER = "#121216"
CODE = "#0D0D11"
BORDER = "#232329"
BORDER_STRONG = "#303038"
TEXT = "#F2F2F5"
MUTED = "#ACACB6"
FAINT = "#7C7C86"
ACCENT = "#8B5CF6"
ACCENT_ALT = "#10A37F"
DANGER = "#FF7A85"
SUCCESS = "#5BD6A2"
WARNING = "#E8C36B"

MONO_FONT = '"JetBrains Mono", "Cascadia Code", "Consolas", monospace'

MODE_ACCENTS: dict[str, str] = {
    "research": "#5B9DFF",
    "manual": ACCENT,
    "autonomous": "#E39A63",
}

MODE_LABELS: dict[str, str] = {
    "research": "Research",
    "manual": "Manual",
    "autonomous": "Autonomous",
}

SEVERITY_COLORS = {
    "critical": "#FF6B7A",
    "high": "#FF9F6B",
    "medium": "#E8C36B",
    "low": "#7EC8FF",
    "info": "#9AA3AF",
}

_user_accent = ACCENT
_mode = "manual"
_accent = ACCENT
_font_size = 10

STYLESHEET = """
* {
    font-family: "Segoe UI Variable", "Segoe UI", "Inter", sans-serif;
    font-size: 10pt;
    color: {TEXT};
}
QMainWindow, QDialog { background-color: {BACKGROUND}; }
QWidget#Root { background-color: {BACKGROUND}; }
QWidget#Sidebar {
    background-color: {SIDEBAR};
    border-right: 1px solid #1A1A20;
}
QWidget#ChatHeader { background-color: transparent; border-bottom: 1px solid #17171C; }
QWidget#PageHeader { background-color: {BACKGROUND}; }
QFrame#Surface, QFrame#Card {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
}
QFrame#MessageBubble {
    background-color: #1B2027;
    border: 1px solid #252B34;
    border-radius: 14px;
}
QFrame#ComposerShell {
    background-color: {COMPOSER};
    border: none;
    border-radius: 14px;
}
QFrame#ComposerShell[focused="true"] { background-color: #15151A; }
QPushButton#NewChatButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #7C4DFF, stop:0.55 #8B5CF6, stop:1 #A78BFA);
    border: 1px solid #9B7BFF;
    border-radius: 8px;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#NewChatButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #8B5CF6, stop:1 #B79CFF);
    border-color: #B79CFF;
}
QPushButton#NewChatButton:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #6D3FE8, stop:1 #9A78F5);
}
QLabel#WelcomeTitle { color: #FFFFFF; font-size: 30pt; font-weight: 700; letter-spacing: -1.2px; }
QLabel#WelcomeSubtitle { color: {MUTED}; font-size: 12pt; }
QFrame#Divider { background-color: {BORDER}; max-height: 1px; min-height: 1px; border: none; }
QFrame#SoftDivider { background-color: #1A1F26; max-height: 1px; min-height: 1px; border: none; }

QPushButton {
    background-color: #171B21;
    border: 1px solid #292F38;
    border-radius: 10px;
    padding: 7px 14px;
    color: {TEXT};
}
QPushButton:hover { background-color: #1D222A; border-color: #353D48; }
QPushButton:pressed { background-color: #12161B; }
QPushButton:disabled { color: #5E6671; border-color: #1D2229; background-color: #101318; }
QPushButton[variant="primary"] {
    background-color: __ACCENT__;
    border: 1px solid __ACCENT__;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover { background-color: __ACCENT_HOVER__; border-color: __ACCENT_HOVER__; }
QPushButton[variant="primary"]:disabled { background-color: #202434; border-color: #272C3B; color: #6B7180; }
QPushButton[variant="danger"] { color: {DANGER}; border-color: #3A2429; }
QPushButton[variant="danger"]:hover { background-color: #241719; border-color: #5A2F36; }
QPushButton[variant="ghost"] {
    background-color: transparent;
    border: 1px solid transparent;
    color: {MUTED};
    padding: 6px 10px;
    border-radius: 9px;
}
QPushButton[variant="ghost"]:hover { color: {TEXT}; background-color: #191E25; border-color: #242A33; }
QPushButton[variant="icon"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 4px;
}
QPushButton[variant="icon"]:hover { background-color: #1C2128; border-color: #272E37; }
QPushButton[variant="send"] {
    background-color: #17171D;
    border: 1px solid #33333C;
    border-radius: 16px;
    padding: 0;
}
QPushButton[variant="send"]:hover { background-color: #22222A; border-color: #4A4A57; }
QPushButton[variant="send"]:disabled { background-color: #131317; border-color: #26262E; }
QPushButton[variant="stop"] {
    background-color: {TEXT};
    border: none;
    border-radius: 16px;
    padding: 0;
}
QPushButton[variant="stop"]:hover { background-color: #FFFFFF; }
QPushButton[variant="nav"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 8px 10px;
    text-align: left;
    color: {MUTED};
    font-weight: 500;
}
QPushButton[variant="nav"]:hover { background-color: #171C22; color: {TEXT}; }
QPushButton[variant="nav"]:checked { background-color: #1B2028; border-color: #272E38; color: {TEXT}; }
QPushButton[variant="suggestion"] {
    background-color: transparent;
    border: none;
    border-radius: 9px;
    padding: 9px 14px;
    color: #D9D9E2;
    text-align: left;
    font-size: 10pt;
}
QPushButton[variant="suggestion"]:hover { background-color: #15151C; color: #FFFFFF; }
QPushButton[variant="suggestion"]:focus { background-color: #15151C; }
QPushButton[variant="suggestion"][featured="true"] {
    background-color: #17122A;
    color: #FFFFFF;
}
QPushButton[variant="suggestion"][featured="true"]:hover { background-color: #1D1733; }

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #11151A;
    border: 1px solid #252B34;
    border-radius: 9px;
    padding: 7px 10px;
    selection-background-color: __ACCENT__;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus { border-color: __ACCENT__; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color: #5E6671; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background-color: #161B21;
    border: 1px solid #2A313B;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: #232A34;
    outline: none;
}
QPlainTextEdit#ComposerInput {
    background-color: transparent;
    border: none;
    padding: 2px 4px;
    selection-background-color: __ACCENT__;
}
QComboBox#ComposerSelect {
    background-color: transparent;
    border: 1px solid transparent;
    color: {MUTED};
    padding: 4px 16px 4px 8px;
    border-radius: 8px;
    font-size: 9pt;
}
QComboBox#ComposerSelect:hover { color: {TEXT}; background-color: #222832; border-color: #2E3540; }
QComboBox#ComposerSelect:focus { border-color: __ACCENT__; }
QPlainTextEdit#CodeView, QTextBrowser#CodeView {
    background-color: {CODE};
    border: 1px solid #1E242C;
    border-radius: 10px;
    padding: 8px;
}
QPlainTextEdit#Output {
    background-color: {CODE};
    border: 1px solid #1C222A;
    border-radius: 9px;
}
QPlainTextEdit#ReadOnlyText { background-color: transparent; border: none; }

QListWidget, QTreeWidget {
    background-color: transparent;
    border: none;
    outline: none;
    selection-background-color: #1E242C;
    selection-color: {TEXT};
}
QListWidget#ConversationList::item {
    padding: 7px 9px;
    border-radius: 8px;
    margin: 1px 4px;
    color: #C8CFD8;
}
QListWidget#ConversationList::item:hover { background-color: #171C22; color: {TEXT}; }
QListWidget#ConversationList::item:selected { background-color: #1C222A; color: {TEXT}; }
QListWidget#SettingsNav { background-color: transparent; }
QListWidget#SettingsNav::item {
    padding: 9px 10px;
    border-radius: 8px;
    margin: 1px 2px;
    color: {MUTED};
}
QListWidget#SettingsNav::item:hover { background-color: #151A20; color: {TEXT}; }
QListWidget#SettingsNav::item:selected { background-color: #1B2028; color: {TEXT}; }
QListWidget#SettingsNav:focus { border: none; outline: none; }
QListWidget::item:selected, QListWidget::item:selected:!active { background-color: #1E242C; color: {TEXT}; }
QTreeWidget::item { padding: 5px 3px; border-radius: 6px; }
QTreeWidget::item:hover { background-color: #161B21; }
QTreeWidget::item:selected { background-color: #1E242C; }
QTreeWidget#ReportTree::item { padding: 6px 4px; }
QHeaderView::section {
    background-color: transparent;
    color: #7D8794;
    border: none;
    border-bottom: 1px solid #222831;
    padding: 6px 4px;
    font-size: 9pt;
}

QTabWidget::pane { border: none; background-color: transparent; top: 0; }
QTabBar::tab {
    background: transparent;
    color: #8B95A2;
    padding: 7px 13px;
    margin-right: 4px;
    border: none;
    border-radius: 8px;
}
QTabBar::tab:selected { background-color: #1A1F26; color: {TEXT}; }
QTabBar::tab:hover { color: {TEXT}; }

QScrollArea { border: none; background-color: transparent; }
QScrollArea > QWidget > QWidget { background-color: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background-color: #282F38; border-radius: 4px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background-color: #39424E; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background-color: #282F38; border-radius: 4px; min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QCheckBox { color: #E2E7ED; spacing: 8px; }
QCheckBox::indicator {
    width: 15px; height: 15px;
    border: 1px solid #39414D;
    border-radius: 4px;
    background-color: #11151A;
}
QCheckBox::indicator:hover { border-color: __ACCENT__; }
QCheckBox::indicator:checked { background-color: __ACCENT__; border-color: __ACCENT__; }
QGroupBox {
    border: 1px solid {BORDER};
    background-color: #101418;
    border-radius: 12px;
    margin-top: 16px;
    padding: 14px 12px 10px 12px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #8B95A2; font-size: 9pt; }

QLabel[role="muted"] { color: {MUTED}; }
QLabel[role="faint"] { color: {FAINT}; }
QLabel[role="title"] { font-size: 19pt; font-weight: 700; letter-spacing: -0.3px; }
QLabel[role="subtitle"] { font-size: 11pt; font-weight: 600; }
QLabel[role="section"] { font-size: 8pt; font-weight: 600; color: #7D8794; letter-spacing: 0.9px; }
QLabel[role="badge"] {
    background-color: #171C22;
    border: 1px solid #252B34;
    border-radius: 6px;
    padding: 2px 7px;
    color: {MUTED};
    font-size: 8pt;
}
QLabel[role="error"] { color: {DANGER}; }
QLabel[role="success"] { color: {SUCCESS}; }
QLabel[role="warning"] { color: {WARNING}; }

QWidget#ModeSelector { background-color: transparent; }
QPushButton#ModeButton {
    background-color: transparent;
    border: 1px solid #252B34;
    border-radius: 8px;
    padding: 5px 11px;
    color: {MUTED};
    font-size: 8pt;
    font-weight: 600;
}
QPushButton#ModeButton:hover { background-color: #191E25; color: {TEXT}; }
QPushButton#ModeButton[mode="research"]:checked {
    border-color: __RESEARCH__;
    color: __RESEARCH__;
    background-color: __RESEARCH_SOFT__;
}
QPushButton#ModeButton[mode="manual"]:checked {
    border: 1px solid #A78BFA;
    color: #FFFFFF;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #6D4AFF, stop:1 #9B7BFF);
}
QPushButton#ModeButton[mode="autonomous"]:checked {
    border-color: __AUTONOMOUS__;
    color: __AUTONOMOUS__;
    background-color: __AUTONOMOUS_SOFT__;
}
QLabel#ModeDescription { color: {MUTED}; font-size: 8pt; }
QLabel#ActivityChip {
    color: {MUTED};
    font-size: 8pt;
    padding: 2px 7px;
    border: 1px solid #252B34;
    border-radius: 8px;
}
QLabel#ProjectCardTitle { color: {TEXT}; font-size: 9pt; font-weight: 600; }
QLabel#ProjectCardMeta { color: {FAINT}; font-size: 8pt; }
QLabel#ActivityDot { border-radius: 4px; }

QStatusBar { background-color: #0C0F13; border-top: 1px solid #191E25; color: #7D8794; }
QStatusBar::item { border: none; }
QSplitter::handle { background-color: #161B21; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QMenu {
    background-color: #161B21;
    border: 1px solid #2A313B;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item { padding: 8px 26px 8px 12px; border-radius: 7px; color: #E2E7ED; }
QMenu::item:selected { background-color: #252C36; color: #FFFFFF; }
QMenu::item:disabled { color: #6B7480; }
QMenu::separator { height: 1px; background-color: #252B34; margin: 6px 8px; }
QMenu::indicator { width: 12px; height: 12px; }
QToolTooltip, QToolTip {
    background-color: #161B21;
    color: {TEXT};
    border: 1px solid #303743;
    padding: 5px 8px;
}
QProgressBar { background-color: #14181E; border: none; border-radius: 4px; text-align: center; color: {MUTED}; }
QProgressBar::chunk { background-color: __ACCENT__; border-radius: 4px; }
"""


def _valid_color(value: str, fallback: str) -> str:
    color = QColor(str(value or "").strip())
    return color.name() if color.isValid() else fallback


def _accent_variants(color: str) -> tuple[str, str]:
    base = QColor(color)
    hover = QColor(base).lighter(112).name()
    soft = QColor(base)
    soft.setAlpha(34)
    return hover, f"#{soft.alpha():02X}{soft.red():02X}{soft.green():02X}{soft.blue():02X}"


def _soft(color: str) -> str:
    value = QColor(color)
    value.setAlpha(28)
    return f"#{value.alpha():02X}{value.red():02X}{value.green():02X}{value.blue():02X}"


def accent() -> str:
    """Return the active accent for the current task mode."""

    return _accent


def mode_accent(mode: str) -> str:
    return MODE_ACCENTS.get(str(mode), MODE_ACCENTS["manual"])


def set_accent(color: str) -> str:
    """Set the user's preferred accent (used in Manual mode)."""

    global _user_accent, _accent
    _user_accent = _valid_color(color, ACCENT)
    if _mode == "manual":
        _accent = _user_accent
    return _accent


def set_mode(mode: str) -> str:
    """Set the task mode and return its accent colour."""

    global _mode, _accent
    _mode = str(mode) if str(mode) in MODE_ACCENTS else "manual"
    _accent = _user_accent if _mode == "manual" else MODE_ACCENTS[_mode]
    return _accent


def current_mode() -> str:
    return _mode


def stylesheet(color: str | None = None) -> str:
    chosen = _valid_color(color or _accent, _accent)
    hover, _ = _accent_variants(chosen)
    research = MODE_ACCENTS["research"]
    autonomous = MODE_ACCENTS["autonomous"]
    manual = _user_accent if _mode == "manual" else MODE_ACCENTS["manual"]
    values = {
        "TEXT": TEXT,
        "SIDEBAR": SIDEBAR,
        "SURFACE": SURFACE,
        "COMPOSER": COMPOSER,
        "CODE": CODE,
        "BORDER": BORDER,
        "MUTED": MUTED,
        "FAINT": FAINT,
        "DANGER": DANGER,
        "SUCCESS": SUCCESS,
        "WARNING": WARNING,
    }
    text = STYLESHEET
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return (
        text.replace("__ACCENT_HOVER__", hover)
        .replace("__RESEARCH_SOFT__", _soft(research))
        .replace("__MANUAL_SOFT__", _soft(manual))
        .replace("__AUTONOMOUS_SOFT__", _soft(autonomous))
        .replace("__RESEARCH__", research)
        .replace("__AUTONOMOUS__", autonomous)
        .replace("__ACCENT__", chosen)
    )


def app_icon() -> QIcon:
    from .paths import asset_path

    path = asset_path("icons/logo.svg")
    return QIcon(str(path)) if path.exists() else QIcon()


def apply_theme(app: QApplication, color: str | None = None, font_size: int = 10) -> None:
    """Apply palette, font and stylesheet. Safe to call again for changes."""

    global _font_size
    chosen = _valid_color(color or _accent, _accent)
    _font_size = max(8, min(14, int(font_size or 10)))
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI Variable", _font_size))
    app.setWindowIcon(app_icon())

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BACKGROUND))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(SURFACE_RAISED))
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
    """Apply a user-selected accent without discarding the active mode."""

    chosen = set_accent(color)
    apply_theme(app, chosen, font_size)


def apply_mode(app: QApplication, mode: str) -> str:
    """Apply a mode's visual identity to the whole application."""

    chosen = set_mode(mode)
    apply_theme(app, chosen, _font_size)
    return chosen


def refresh_styles(widget) -> None:
    """Force a widget to re-evaluate dynamic stylesheet properties."""

    app = QApplication.instance()
    if app is None:
        return
    style = app.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
