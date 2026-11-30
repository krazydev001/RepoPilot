"""Design system: light and dark palettes, mode accents and the Qt stylesheet.

The interface has two appearances. Light is a soft off-white canvas with white
cards and grey hairlines; dark is the original near-black canvas. Both share one
accent so the task mode keeps its identity in either appearance. Motion lives in
:mod:`ui.motion` and respects reduced-motion preferences.
"""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication

DARK = {
    "BACKGROUND": "#0A0A0F",
    "SIDEBAR": "#0D0D13",
    "SURFACE": "#13131A",
    "SURFACE_RAISED": "#191922",
    "COMPOSER": "#111118",
    "COMPOSER_FOCUS": "#15151E",
    "CODE": "#0C0C11",
    "BORDER": "#23232E",
    "BORDER_STRONG": "#34343F",
    "SOFT_DIVIDER": "#1A1A23",
    "TEXT": "#F5F5F9",
    "TEXT_SOFT": "#D7D7E0",
    "MUTED": "#A9A9B6",
    "FAINT": "#7C7C8A",
    "DANGER": "#FF7A85",
    "SUCCESS": "#5BD6A2",
    "WARNING": "#E8C36B",
    "BTN_BG": "#171720",
    "BTN_BORDER": "#2A2A36",
    "BTN_HOVER": "#1E1E28",
    "BTN_HOVER_BORDER": "#3A3A48",
    "BTN_PRESSED": "#13131A",
    "DISABLED_TEXT": "#63636F",
    "DISABLED_BORDER": "#1F1F28",
    "DISABLED_BG": "#111118",
    "HOVER": "#1A1A23",
    "HOVER_BORDER": "#292935",
    "SELECTED": "#201B2E",
    "SELECTED_STRONG": "#1C1828",
    "SELECTED_BORDER": "#322A46",
    "INPUT_BG": "#111118",
    "INPUT_BORDER": "#282834",
    "MENU_BG": "#15151D",
    "MENU_BORDER": "#2E2E3B",
    "MENU_SELECTED": "#241D35",
    "BUBBLE": "#1A1725",
    "BUBBLE_BORDER": "#29253A",
    "CHIP_BG": "#181822",
    "CHIP_BORDER": "#2A2A36",
    "FEATURED_BG": "#191331",
    "FEATURED_HOVER": "#201839",
    "SCROLL": "#2E2E3B",
    "SCROLL_HOVER": "#42424F",
    "SECTION": "#8A8A98",
    "TAB": "#9494A2",
    "STATUS_BAR": "#0C0C11",
    "STATUS_BORDER": "#1A1A23",
    "SPLITTER": "#1A1A23",
    "DANGER_BG": "#26171A",
    "DANGER_BORDER": "#402429",
    "DANGER_HOVER_BORDER": "#5A2F36",
    "SUBTLE_BG": "#101017",
    "INPUT_FOCUS": "#16161F",
    "TOAST_BG": "#15151D",
    "TOAST_BORDER": "#3B2D57",
    "AMBIENT_A": "#7C5CFC",
    "AMBIENT_B": "#3B82F6",
}

LIGHT = {
    "BACKGROUND": "#FBFBFA",
    "SIDEBAR": "#FFFFFF",
    "SURFACE": "#FFFFFF",
    "SURFACE_RAISED": "#F4F4F1",
    "COMPOSER": "#FFFFFF",
    "COMPOSER_FOCUS": "#FFFFFF",
    "CODE": "#F6F6F3",
    "BORDER": "#EBEBE7",
    "BORDER_STRONG": "#DCDCD7",
    "SOFT_DIVIDER": "#F0F0EC",
    "TEXT": "#1D1D1B",
    "TEXT_SOFT": "#3D3D3A",
    "MUTED": "#6E6E69",
    "FAINT": "#9A9A94",
    "DANGER": "#C7352F",
    "SUCCESS": "#227A57",
    "WARNING": "#8A6400",
    "BTN_BG": "#FFFFFF",
    "BTN_BORDER": "#E6E6E2",
    "BTN_HOVER": "#F4F4F1",
    "BTN_HOVER_BORDER": "#D8D8D3",
    "BTN_PRESSED": "#EFEFEB",
    "DISABLED_TEXT": "#ABABA5",
    "DISABLED_BORDER": "#EFEFEB",
    "DISABLED_BG": "#F7F7F4",
    "HOVER": "#F3F3F0",
    "HOVER_BORDER": "#E3E3DE",
    "SELECTED": "#F1F1EE",
    "SELECTED_STRONG": "#EFEFEB",
    "SELECTED_BORDER": "#E0E0DA",
    "INPUT_BG": "#FFFFFF",
    "INPUT_BORDER": "#E4E4DF",
    "MENU_BG": "#FFFFFF",
    "MENU_BORDER": "#E6E6E1",
    "MENU_SELECTED": "#F2F2EE",
    "BUBBLE": "#FFFFFF",
    "BUBBLE_BORDER": "#EAEAE5",
    "CHIP_BG": "#F4F4F1",
    "CHIP_BORDER": "#E9E9E4",
    "FEATURED_BG": "#F4F1FA",
    "FEATURED_HOVER": "#EDE8F7",
    "SCROLL": "#DCDCD7",
    "SCROLL_HOVER": "#C6C6C0",
    "SECTION": "#80807A",
    "TAB": "#6E6E69",
    "STATUS_BAR": "#FFFFFF",
    "STATUS_BORDER": "#EBEBE7",
    "SPLITTER": "#EBEBE7",
    "DANGER_BG": "#FBECEB",
    "DANGER_BORDER": "#F0C9C6",
    "DANGER_HOVER_BORDER": "#DEA29D",
    "SUBTLE_BG": "#F8F8F5",
    "INPUT_FOCUS": "#FFFFFF",
    "TOAST_BG": "#FFFFFF",
    "TOAST_BORDER": "#DDD6EA",
    "AMBIENT_A": "#8B5CF6",
    "AMBIENT_B": "#3B82F6",
}

PALETTES = {"dark": DARK, "light": LIGHT}

MODE_ACCENTS: dict[str, str] = {
    "research": "#5B9DFF",
    "manual": "#8B5CF6",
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

# Meaning is carried by text and icons as well; colour only reinforces it.
# Idle is neutral violet, focused is brighter, processing mixes blue into the
# accent, and outcomes use the shared success/warning/error colours.
STATE_COLORS = {
    "idle": "#8B5CF6",
    "ready": "#5BD6A2",
    "focused": "#A78BFA",
    "processing": "#6EA8FF",
    "planning": "#6EA8FF",
    "running": "#8B5CF6",
    "thinking": "#6EA8FF",
    "success": "#5BD6A2",
    "completed": "#5BD6A2",
    "warning": "#E8C36B",
    "paused": "#E8C36B",
    "blocked": "#FF9F6B",
    "info": "#6EA8FF",
    "error": "#FF7A85",
    "failed": "#FF7A85",
    "stopped": "#827D8E",
    "disabled": "#686373",
}

SEMANTIC_STATES = ("idle", "focused", "processing", "success", "warning", "error", "disabled")

MONO_FONT = '"JetBrains Mono", "Cascadia Code", "Consolas", monospace'

_theme_mode = "light"
globals().update(LIGHT)

ACCENT = "#8B5CF6"
ACCENT_ALT = "#10A37F"
_user_accent = ACCENT
_mode = "manual"
_accent = ACCENT
_font_size = 10
_dynamic_accents = True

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
    border-right: 1px solid {BORDER};
}
QWidget#IconRail {
    background-color: {SIDEBAR};
    border-right: 1px solid {BORDER};
}
QPushButton[variant="rail"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
}
QPushButton[variant="rail"]:hover { background-color: {HOVER}; border-color: {HOVER_BORDER}; }
QPushButton[variant="rail"]:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 __ACCENT_SOFT__, stop:1 __ACCENT_BLUE_SOFT__);
    border-color: __ACCENT__;
}
QLabel#WorkspaceBadge {
    color: __ACCENT__;
    background-color: {SELECTED_STRONG};
    border: 1px solid {SELECTED_BORDER};
    border-radius: 7px;
    padding: 2px 6px;
    font-size: 7pt;
    font-weight: 700;
    letter-spacing: 0.5px;
}
QListWidget#ProjectList {
    background-color: transparent;
    border: none;
    padding: 0;
}
QListWidget#ProjectList::item {
    padding: 6px 10px;
    border-radius: 7px;
    color: {MUTED};
}
QListWidget#ProjectList::item:selected { background-color: {SELECTED}; color: {TEXT}; }
QTreeWidget#ProjectTree {
    background-color: transparent;
    border: none;
    padding: 0;
    outline: none;
}
QTreeWidget#ProjectTree::item {
    padding: 5px 8px;
    border-radius: 7px;
    color: {MUTED};
}
QTreeWidget#ProjectTree::item:selected { background-color: {SELECTED}; color: {TEXT}; }
QTreeWidget#ProjectTree::item:hover { background-color: {HOVER}; color: {TEXT}; }
QPushButton#SystemInfoButton, QPushButton#ApiModelButton, QPushButton#BuildComposerButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 8px;
    color: {MUTED};
    font-size: 9pt;
    text-align: left;
}
QPushButton#SystemInfoButton:hover, QPushButton#ApiModelButton:hover,
QPushButton#BuildComposerButton:hover {
    background-color: {HOVER};
    border-color: {HOVER_BORDER};
    color: {TEXT};
}
QFrame#ConnectionStrip {
    background-color: {SUBTLE_BG};
    border: 1px solid {BORDER};
    border-radius: 9px;
}
QWidget#BuildHeader { background-color: transparent; border-bottom: 1px solid {SOFT_DIVIDER}; }
QPushButton#WorkspaceButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 11px;
    color: {MUTED};
    font-size: 9pt;
}
QPushButton#WorkspaceButton:hover { background-color: {HOVER}; color: {TEXT}; }
QPushButton#WorkspaceButton:checked {
    background-color: {SELECTED_STRONG};
    border-color: {SELECTED_BORDER};
    color: {TEXT};
}
QFrame#BuildInfoCard, QFrame#BuildEmptyState {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
}
QFrame#BuildEmptyState { border-style: dashed; }
QFrame#BuildInfoCard[buildState="running"] { border-color: __ACCENT__; }
QFrame#BuildInfoCard[buildState="completed"] { border-color: {SUCCESS}; }
QFrame#BuildInfoCard[buildState="failed"] { border-color: {DANGER}; }
QFrame#BuildInfoCard[buildState="paused"] { border-color: {WARNING}; }
QFrame#BuildPhaseRow {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}
QFrame#BuildPhaseRow[phaseStatus="running"] {
    background-color: __ACCENT_SOFT__;
    border-color: __ACCENT__;
}
QFrame#BuildPhaseRow[phaseStatus="completed"] { border-color: {SUCCESS}; }
QFrame#BuildPhaseRow[phaseStatus="failed"] { border-color: {DANGER}; }
QFrame#BuildPhaseRow[phaseStatus="blocked"] { border-color: {WARNING}; }
QFrame#Toast {
    background-color: {TOAST_BG};
    border: 1px solid {TOAST_BORDER};
    border-radius: 12px;
}
QLabel#ToastText { color: {TEXT}; font-size: 9pt; background: transparent; }
QLabel#BuildInfoValue { color: {TEXT}; font-size: 9pt; }
QLabel#BuildEmptyTitle { color: {TEXT}; font-size: 10pt; font-weight: 600; }
QPlainTextEdit#BuildTaskInput {
    background-color: {INPUT_BG};
    border: 1px solid {INPUT_BORDER};
    border-radius: 10px;
    padding: 8px 10px;
}
QPlainTextEdit#BuildTaskInput:focus { border-color: __ACCENT__; }
QComboBox#BuildSelect {
    background-color: {INPUT_BG};
    border: 1px solid {INPUT_BORDER};
    border-radius: 8px;
    padding: 5px 8px;
}
QWidget#ChatHeader { background-color: transparent; border-bottom: 1px solid {SOFT_DIVIDER}; }
QWidget#PageHeader { background-color: {BACKGROUND}; }
QFrame#Surface, QFrame#Card {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
}
QFrame#MessageBubble {
    background-color: {BUBBLE};
    border: 1px solid {BUBBLE_BORDER};
    border-radius: 14px;
}
QFrame#ComposerShell {
    background-color: {COMPOSER};
    border: 1px solid {BORDER};
    border-radius: 10px;
}
QFrame#ComposerShell[focused="true"] {
    background-color: {COMPOSER_FOCUS};
    border-color: {BORDER_STRONG};
}
QWidget#ComposerHolder, QWidget#StatusHolder, QWidget#WelcomeView {
    background-color: transparent;
}
QStackedWidget#RootStack, QWidget#SetupPage {
    background-color: {BACKGROUND};
}
QWidget#SetupColumn { background: transparent; }
QFrame#SetupCard {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}
QLabel#SetupWordmark {
    background: transparent;
    font-size: 30pt;
    font-weight: 900;
    letter-spacing: 1.5px;
}
QLabel#SetupTitle {
    font-size: 18pt;
    font-weight: 700;
    letter-spacing: -0.3px;
}
QLabel#SetupIntro { color: {MUTED}; font-size: 9.5pt; }
QLabel#SetupFieldHint { color: {FAINT}; font-size: 8pt; background: transparent; }
QComboBox#SetupProvider, QComboBox#SetupModel,
QLineEdit#SetupKey, QLineEdit#SetupBase { min-height: 22px; }
QPushButton#SetupStart {
    background-color: {TEXT};
    border: 1px solid {TEXT};
    border-radius: 9px;
    padding: 10px 14px;
    color: {BACKGROUND};
    font-weight: 600;
}
QPushButton#SetupStart:hover { background-color: {TEXT_SOFT}; border-color: {TEXT_SOFT}; }
QPushButton#SetupStart:pressed { background-color: {MUTED}; border-color: {MUTED}; }
QPushButton#SetupStart:disabled {
    background-color: {BORDER_STRONG};
    border-color: {BORDER_STRONG};
    color: {BACKGROUND};
}
QFrame#ComposerStatus {
    background-color: transparent;
    border: none;
}
QLabel#StatusBranch, QLabel#StatusPath {
    color: {FAINT};
    font-size: 8.5pt;
    background: transparent;
}
QLabel#HeroWordmark {
    background: transparent;
    font-size: 60pt;
    font-weight: 900;
    letter-spacing: 2px;
}
QPushButton[variant="chrome"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 3px 6px;
    color: {TEXT_SOFT};
    font-size: 9.5pt;
    text-align: left;
}
QPushButton[variant="chrome"]:hover {
    background-color: {HOVER};
    border-color: {HOVER_BORDER};
    color: {TEXT};
}
QPushButton[variant="chrome"]:disabled { color: {FAINT}; }
QPushButton#NewChatButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT_HOVER__, stop:0.55 __ACCENT__, stop:1 __ACCENT_LIGHT__);
    border: 1px solid __ACCENT_LIGHT__;
    border-radius: 8px;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#NewChatButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT__, stop:1 __ACCENT_LIGHT__);
    border-color: __ACCENT_LIGHT__;
}
QPushButton#NewChatButton:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT_HOVER__, stop:1 __ACCENT__);
}
QLabel#WelcomeTitle { color: {TEXT}; font-size: 30pt; font-weight: 700; letter-spacing: -1.2px; }
QLabel#WelcomeSubtitle { color: {MUTED}; font-size: 12pt; }
QLabel#BrandLabel { color: {TEXT}; font-size: 13pt; font-weight: 700; letter-spacing: -0.1px; }
QFrame#Divider { background-color: {BORDER}; max-height: 1px; min-height: 1px; border: none; }
QFrame#SoftDivider { background-color: {SOFT_DIVIDER}; max-height: 1px; min-height: 1px; border: none; }
QFrame#WorkspaceCard {
    background-color: {SURFACE_RAISED};
    border: 1px solid {BORDER};
    border-radius: 10px;
}
QFrame#ConnectorRow {
    background-color: {SURFACE_RAISED};
    border: 1px solid {BORDER};
    border-radius: 12px;
}

/* Settings: a quiet rail and a single context strip keep navigation legible. */
QWidget#SettingsRail {
    background-color: {SURFACE_RAISED};
    border-right: 1px solid {BORDER};
}
QLabel#SettingsBrand { color: {TEXT}; font-size: 11pt; font-weight: 700; letter-spacing: -0.1px; }
QLabel#SettingsBrandSub { color: {FAINT}; font-size: 8pt; }
QLabel#SettingsFooter { color: {FAINT}; font-size: 8pt; line-height: 130%; }
QLineEdit#SettingsSearch {
    background-color: {INPUT_BG};
    border: 1px solid {INPUT_BORDER};
    border-radius: 8px;
    padding: 7px 10px;
    color: {TEXT};
}
QLineEdit#SettingsSearch:focus { border-color: __ACCENT__; }
QListWidget#SettingsNav::item:disabled {
    color: {FAINT};
    font-size: 8pt;
    font-weight: 600;
    padding: 8px 10px 2px 10px;
    background: transparent;
}
QListWidget#SettingsNav::item {
    padding: 9px 11px;
    border-radius: 8px;
    border-left: 3px solid transparent;
    margin: 1px 2px;
    color: {MUTED};
}
QListWidget#SettingsNav::item:hover { background-color: {HOVER}; color: {TEXT}; }
QListWidget#SettingsNav::item:selected {
    background-color: __ACCENT_SOFT__;
    color: {TEXT};
    border-left: 3px solid __ACCENT__;
}
QFrame#SettingsContextBar {
    background-color: {SURFACE};
    border-bottom: 1px solid {BORDER};
}
QLabel#SettingsBreadcrumb { color: {FAINT}; font-size: 9pt; }
QLabel#SettingsCurrent { color: {TEXT}; font-size: 9pt; font-weight: 600; }
QLabel#SettingsStatusChip {
    background-color: {CHIP_BG};
    border: 1px solid {CHIP_BORDER};
    border-radius: 7px;
    padding: 3px 8px;
    color: {MUTED};
    font-size: 8pt;
}
QPushButton#SettingsClose {
    background: transparent;
    border: none;
    color: {MUTED};
}
QPushButton#SettingsClose:hover { color: {TEXT}; background-color: {HOVER}; }
QScrollArea#SettingsScroll { background-color: {BACKGROUND}; }

QPushButton#ProviderButton {
    padding: 0;
    text-align: left;
    color: {MUTED};
    font-size: 9pt;
    background: transparent;
    border: none;
}
QPushButton#ProviderButton:hover { color: {TEXT}; }

QPushButton {
    background-color: {BTN_BG};
    border: 1px solid {BTN_BORDER};
    border-radius: 9px;
    padding: 6px 12px;
    color: {TEXT};
}
QPushButton:hover { background-color: {BTN_HOVER}; border-color: {BTN_HOVER_BORDER}; }
QPushButton:pressed { background-color: {BTN_PRESSED}; }
QPushButton:disabled { color: {DISABLED_TEXT}; border-color: {DISABLED_BORDER}; background-color: {DISABLED_BG}; }
QPushButton[variant="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT_HOVER__, stop:0.6 __ACCENT__, stop:1 __ACCENT_LIGHT__);
    border: 1px solid __ACCENT_LIGHT__;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT__, stop:1 __ACCENT_LIGHT__);
    border-color: __ACCENT_LIGHT__;
}
QPushButton[variant="primary"]:pressed { background-color: __ACCENT_HOVER__; }
QPushButton[variant="primary"]:disabled { background-color: {DISABLED_BG}; border-color: {DISABLED_BORDER}; color: {DISABLED_TEXT}; }
QPushButton[variant="danger"] { color: {DANGER}; border-color: {DANGER_BORDER}; }
QPushButton[variant="danger"]:hover { background-color: {DANGER_BG}; border-color: {DANGER_HOVER_BORDER}; }
QPushButton[variant="ghost"] {
    background-color: transparent;
    border: 1px solid transparent;
    color: {MUTED};
    padding: 6px 10px;
    border-radius: 9px;
}
QPushButton[variant="ghost"]:hover { color: {TEXT}; background-color: {HOVER}; border-color: {HOVER_BORDER}; }
QPushButton[variant="icon"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 4px;
}
QPushButton[variant="icon"]:hover { background-color: {HOVER}; border-color: {HOVER_BORDER}; }
QPushButton[variant="send"] {
    background-color: {TEXT};
    border: 1px solid {TEXT};
    border-radius: 15px;
    padding: 0;
}
QPushButton[variant="send"]:hover { background-color: {TEXT_SOFT}; border-color: {TEXT_SOFT}; }
QPushButton[variant="send"]:pressed { background-color: {MUTED}; border-color: {MUTED}; }
QPushButton[variant="send"]:disabled {
    background-color: {BORDER_STRONG};
    border-color: {BORDER_STRONG};
}
QPushButton[variant="stop"] {
    background-color: {TEXT};
    border: none;
    border-radius: 15px;
    padding: 0;
}
QPushButton[variant="stop"]:hover { background-color: {TEXT}; }
QPushButton[variant="nav"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 8px 10px;
    text-align: left;
    color: {MUTED};
    font-weight: 500;
}
QPushButton[variant="nav"]:hover { background-color: {HOVER}; color: {TEXT}; }
QPushButton[variant="nav"]:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT_SOFT__, stop:1 __ACCENT_BLUE_SOFT__);
    border-color: __ACCENT__;
    color: {TEXT};
}
QPushButton[variant="suggestion"] {
    background-color: transparent;
    border: none;
    border-radius: 9px;
    padding: 9px 14px;
    color: {TEXT_SOFT};
    text-align: left;
    font-size: 10pt;
}
QPushButton[variant="suggestion"]:hover { background-color: {HOVER}; color: {TEXT}; }
QPushButton[variant="suggestion"]:focus { background-color: {HOVER}; }
QPushButton[variant="suggestion"][featured="true"] {
    background-color: {FEATURED_BG};
    color: {TEXT};
}
QPushButton[variant="suggestion"][featured="true"]:hover { background-color: {FEATURED_HOVER}; }

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: {INPUT_BG};
    border: 1px solid {INPUT_BORDER};
    border-radius: 9px;
    padding: 7px 10px;
    selection-background-color: __ACCENT__;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus {
    border-color: __ACCENT__;
    background-color: {INPUT_FOCUS};
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color: {DISABLED_TEXT}; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background-color: {MENU_BG};
    border: 1px solid {MENU_BORDER};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {MENU_SELECTED};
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
QComboBox#ComposerSelect:hover { color: {TEXT}; background-color: {HOVER}; border-color: {HOVER_BORDER}; }
QComboBox#ComposerSelect:focus { border-color: __ACCENT__; }
QPlainTextEdit#CodeView, QTextBrowser#CodeView {
    background-color: {CODE};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 8px;
}
QPlainTextEdit#Output {
    background-color: {CODE};
    border: 1px solid {BORDER};
    border-radius: 9px;
}
QPlainTextEdit#ReadOnlyText { background-color: transparent; border: none; }

QListWidget, QTreeWidget {
    background-color: transparent;
    border: none;
    outline: none;
    selection-background-color: {SELECTED};
    selection-color: {TEXT};
}
QListWidget#ConversationList::item {
    padding: 7px 9px;
    border-radius: 8px;
    margin: 1px 4px;
    color: {MUTED};
}
QListWidget#ConversationList::item:hover { background-color: {HOVER}; color: {TEXT}; }
QListWidget#ConversationList::item:selected { background-color: {SELECTED}; color: {TEXT}; }
QListWidget#SettingsNav { background-color: transparent; }
QListWidget#SettingsNav::item {
    padding: 9px 10px;
    border-radius: 8px;
    margin: 1px 2px;
    color: {MUTED};
}
QListWidget#SettingsNav::item:hover { background-color: {HOVER}; color: {TEXT}; }
QListWidget#SettingsNav::item:selected { background-color: __ACCENT_SOFT__; color: {TEXT}; }
QListWidget#SettingsNav:focus { border: none; outline: none; }
QListWidget::item:selected, QListWidget::item:selected:!active { background-color: {SELECTED}; color: {TEXT}; }
QTreeWidget::item { padding: 5px 3px; border-radius: 6px; }
QTreeWidget::item:hover { background-color: {HOVER}; }
QTreeWidget::item:selected { background-color: {SELECTED}; }
QTreeWidget#ReportTree::item { padding: 6px 4px; }
QHeaderView::section {
    background-color: transparent;
    color: {SECTION};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px 4px;
    font-size: 9pt;
}

QTabWidget::pane { border: none; background-color: transparent; top: 0; }
QTabBar::tab {
    background: transparent;
    color: {TAB};
    padding: 7px 13px;
    margin-right: 4px;
    border: none;
    border-radius: 8px;
}
QTabBar::tab:selected { background-color: {SELECTED_STRONG}; color: {TEXT}; }
QTabBar::tab:hover { color: {TEXT}; }

QScrollArea { border: none; background-color: transparent; }
QScrollArea > QWidget > QWidget { background-color: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background-color: {SCROLL}; border-radius: 4px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background-color: {SCROLL_HOVER}; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background-color: {SCROLL}; border-radius: 4px; min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QCheckBox { color: {TEXT}; spacing: 8px; }
QCheckBox::indicator {
    width: 15px; height: 15px;
    border: 1px solid {BORDER_STRONG};
    border-radius: 4px;
    background-color: {INPUT_BG};
}
QCheckBox::indicator:hover { border-color: __ACCENT__; }
QCheckBox::indicator:checked { background-color: __ACCENT__; border-color: __ACCENT__; }
QGroupBox {
    border: 1px solid {BORDER};
    background-color: {SUBTLE_BG};
    border-radius: 12px;
    margin-top: 16px;
    padding: 14px 12px 10px 12px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {TAB}; font-size: 9pt; }

QLabel[role="muted"] { color: {MUTED}; }
QLabel[role="faint"] { color: {FAINT}; }
QLabel[role="title"] { font-size: 19pt; font-weight: 700; letter-spacing: -0.3px; }
QLabel[role="subtitle"] { font-size: 11pt; font-weight: 600; }
QLabel[role="section"] { font-size: 9pt; font-weight: 600; color: {SECTION}; letter-spacing: 0.2px; }
QLabel[role="badge"] {
    background-color: {CHIP_BG};
    border: 1px solid {CHIP_BORDER};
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
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 5px 11px;
    color: {MUTED};
    font-size: 8pt;
    font-weight: 600;
}
QPushButton#ModeButton:hover { background-color: {HOVER}; color: {TEXT}; }
QPushButton#ModeButton[mode="research"]:checked {
    border-color: __RESEARCH__;
    color: __RESEARCH__;
    background-color: __RESEARCH_SOFT__;
}
QPushButton#ModeButton[mode="manual"]:checked {
    border: 1px solid __ACCENT_LIGHT__;
    color: #FFFFFF;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT_HOVER__, stop:1 __ACCENT_LIGHT__);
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
    border: 1px solid {CHIP_BORDER};
    border-radius: 8px;
}
QLabel#ProjectCardTitle { color: {TEXT}; font-size: 9pt; font-weight: 600; }
QLabel#ProjectCardMeta { color: {FAINT}; font-size: 8pt; }
QLabel#ActivityDot { border-radius: 4px; }

QStatusBar { background-color: {STATUS_BAR}; border-top: 1px solid {STATUS_BORDER}; color: {SECTION}; }
QStatusBar::item { border: none; }
QSplitter::handle { background-color: {SPLITTER}; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QMenu {
    background-color: {MENU_BG};
    border: 1px solid {MENU_BORDER};
    border-radius: 10px;
    padding: 6px;
}
QMenu::item { padding: 8px 26px 8px 12px; border-radius: 7px; color: {TEXT}; }
QMenu::item:selected { background-color: {MENU_SELECTED}; color: {TEXT}; }
QMenu::item:disabled { color: {FAINT}; }
QMenu::separator { height: 1px; background-color: {BORDER}; margin: 6px 8px; }
QMenu::indicator { width: 12px; height: 12px; }
QToolTooltip, QToolTip {
    background-color: {MENU_BG};
    color: {TEXT};
    border: 1px solid {MENU_BORDER};
    padding: 5px 8px;
}
QProgressBar { background-color: {SURFACE_RAISED}; border: none; border-radius: 4px; text-align: center; color: {MUTED}; }
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 __ACCENT__, stop:1 __ACCENT_BLUE__);
    border-radius: 4px;
}

/* Project workspace */
QWidget#ProjectDetails { background-color: {BACKGROUND}; }
QFrame#ProjectHeader { background-color: {BACKGROUND}; border-bottom: 1px solid {SOFT_DIVIDER}; }
QLabel#ProjectTitle { font-size: 19pt; font-weight: 700; letter-spacing: -0.4px; }
QLabel#ProjectPath { color: {FAINT}; font-size: 8pt; }
QLabel#ProjectDescription { color: {MUTED}; font-size: 9pt; }
QFrame#MissingProjectBanner {
    background-color: {SURFACE_RAISED};
    border: 1px solid {DANGER_BORDER};
    border-radius: 9px;
}
QFrame#ProjectInfo { background-color: {SURFACE}; border-left: 1px solid {BORDER}; }
QWidget#ProjectSplitter::handle { background-color: {BORDER}; }
QLabel#ExplorerPath { color: {TEXT_SOFT}; font-size: 9pt; }
QTreeWidget#FileTable {
    background-color: transparent;
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 4px;
    outline: none;
}
QTreeWidget#FileTable::item { padding: 6px 5px; border-radius: 6px; color: {TEXT_SOFT}; }
QTreeWidget#FileTable::item:hover { background-color: {HOVER}; color: {TEXT}; }
QTreeWidget#FileTable::item:selected { background-color: {SELECTED}; color: {TEXT}; }
QListWidget#ProjectGridList { background-color: transparent; border: none; padding: 0; }
QListWidget#ProjectGridList::item {
    padding: 9px 13px;
    border: 1px solid {BORDER};
    border-radius: 10px;
    margin: 2px 0;
    color: {TEXT_SOFT};
}
QListWidget#ProjectGridList::item:hover { background-color: {HOVER}; border-color: {BORDER_STRONG}; color: {TEXT}; }
QListWidget#ProjectGridList::item:selected { background-color: {SELECTED}; border-color: {SELECTED_BORDER}; color: {TEXT}; }
QListWidget#ProjectList::item:hover { background-color: {HOVER}; color: {TEXT}; }
QFrame#StatBox { background-color: {SURFACE_RAISED}; border: 1px solid {BORDER}; border-radius: 10px; }

/* Settings shell */
QWidget#SettingsContent { background-color: {BACKGROUND}; }
QLabel#SettingsDescription { color: {MUTED}; font-size: 9pt; }
QListWidget#SettingsNav::item:selected {
    border-left: 3px solid __ACCENT__;
    padding-left: 8px;
}
QListWidget#SettingsNav::item:disabled { color: {FAINT}; }

/* ---- Redesigned shell ------------------------------------------------ */
QWidget#PageHeader, QFrame#PageHeader {
    background-color: {BACKGROUND};
    border-bottom: 1px solid {SOFT_DIVIDER};
}
QWidget#ChatHeader, QWidget#BuildHeader {
    background-color: {BACKGROUND};
    border-bottom: 1px solid {SOFT_DIVIDER};
}
QLabel[role="page-title"] { font-size: 16pt; font-weight: 700; letter-spacing: -0.3px; }
QLabel[role="caption"] { color: {FAINT}; font-size: 8pt; }

QPushButton[variant="chip"] {
    background-color: transparent;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px 9px;
    color: {MUTED};
    font-size: 8.5pt;
}
QPushButton[variant="chip"]:hover {
    background-color: {HOVER};
    border-color: {BORDER_STRONG};
    color: {TEXT};
}
QPushButton[variant="chip"]:disabled { color: {DISABLED_TEXT}; border-color: {DISABLED_BORDER}; }
QPushButton[variant="intent"] {
    background-color: transparent;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px 10px;
    color: {MUTED};
    font-size: 8pt;
    font-weight: 600;
}
QPushButton[variant="intent"]:hover { color: {TEXT}; border-color: {BORDER_STRONG}; background-color: {HOVER}; }
QPushButton[variant="intent"]:checked {
    color: {TEXT};
    border-color: __ACCENT__;
    background-color: __ACCENT_SOFT__;
}
QPushButton[variant="process"] {
    background-color: transparent;
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 3px 9px;
    color: {MUTED};
    font-size: 8pt;
}
QPushButton[variant="process"]:hover {
    color: {TEXT};
    border-color: {BORDER_STRONG};
    background-color: {HOVER};
}
QPushButton[variant="process"]:disabled {
    color: {DISABLED_TEXT};
    border-color: {DISABLED_BORDER};
    background-color: transparent;
}
QPushButton[variant="segment"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px 12px;
    color: {MUTED};
    font-size: 8.5pt;
    font-weight: 600;
}
QPushButton[variant="segment"]:hover { color: {TEXT}; background-color: {HOVER}; }
QPushButton[variant="segment"]:checked {
    background-color: {SURFACE_RAISED};
    border-color: {BORDER_STRONG};
    color: {TEXT};
}
QFrame#SegmentedControl {
    background-color: {SUBTLE_BG};
    border: 1px solid {BORDER};
    border-radius: 10px;
}

/* Inline build process block (chat transcript) */
QFrame#ProcessBlock {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
}
QFrame#ProcessBlock[processState="running"] { border-color: __ACCENT__; }
QFrame#ProcessBlock[processState="completed"] { border-color: {SUCCESS}; }
QFrame#ProcessBlock[processState="failed"] { border-color: {DANGER_BORDER}; }
QLabel#ProcessTitle { color: {TEXT}; font-size: 10pt; font-weight: 600; }
QLabel#ProcessMeta { color: {FAINT}; font-size: 8pt; }
QLabel#ProcessPhaseLine { color: {MUTED}; font-size: 8pt; }
QPlainTextEdit#ProcessLog {
    background-color: {CODE};
    border: 1px solid {SOFT_DIVIDER};
    border-radius: 8px;
    padding: 6px 8px;
    selection-background-color: __ACCENT__;
}
QLabel#StatusChip {
    color: {MUTED};
    background-color: {CHIP_BG};
    border: 1px solid {CHIP_BORDER};
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 8pt;
    font-weight: 600;
}

/* Terminal */
QWidget#TerminalPage { background-color: {BACKGROUND}; }
QPlainTextEdit#TerminalOutput {
    background-color: {CODE};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 10px 12px;
    selection-background-color: __ACCENT__;
    color: {TEXT_SOFT};
}
QLineEdit#TerminalInput {
    background-color: {INPUT_BG};
    border: 1px solid {INPUT_BORDER};
    border-radius: 9px;
    padding: 8px 10px;
    color: {TEXT};
}
QLineEdit#TerminalInput:focus { border-color: __ACCENT__; background-color: {INPUT_FOCUS}; }
QLineEdit#TerminalInput:disabled { color: {DISABLED_TEXT}; }
QLabel#TerminalPath { color: {FAINT}; font-size: 8pt; }
QLabel#TerminalPrompt { color: __ACCENT__; font-size: 11pt; font-weight: 700; }

/* Shared cards, stats and empty states */
QFrame#EmptyState {
    background-color: {SUBTLE_BG};
    border: 1px dashed {BORDER};
    border-radius: 12px;
}
QLabel#EmptyStateTitle { color: {TEXT}; font-size: 10pt; font-weight: 600; }
QFrame#StatCard {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}
QLabel#StatValue { color: {TEXT}; font-size: 14pt; font-weight: 700; }
QLabel#StatLabel { color: {SECTION}; font-size: 8pt; font-weight: 600; letter-spacing: 0.3px; }
QPushButton#NewBuildButton {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 9px;
    color: {TEXT_SOFT};
    font-weight: 600;
}
QPushButton#NewBuildButton:hover { background-color: {HOVER}; border-color: {BORDER_STRONG}; color: {TEXT}; }
QPushButton#NewProjectButton { border-radius: 9px; }

/* ---- Rounded finish: softer corners everywhere, panel-style dialogs ---- */
QPushButton { border-radius: 12px; }
QPushButton[variant="ghost"], QPushButton[variant="chrome"], QPushButton[variant="nav"],
QPushButton[variant="chip"], QPushButton[variant="intent"], QPushButton[variant="segment"],
QPushButton[variant="process"], QPushButton[variant="suggestion"] { border-radius: 12px; }
QPushButton[variant="icon"], QPushButton[variant="rail"] { border-radius: 12px; }
QPushButton#NewChatButton, QPushButton#NewBuildButton, QPushButton#NewProjectButton {
    border-radius: 14px;
}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    border-radius: 12px;
}
QFrame#Surface, QFrame#Card, QFrame#SetupCard, QFrame#StatCard, QFrame#StatBox,
QFrame#EmptyState, QFrame#BuildEmptyState { border-radius: 18px; }
QFrame#ComposerShell { border-radius: 22px; }
QFrame#MessageBubble { border-radius: 16px; }
QFrame#WorkspaceCard, QFrame#ConnectionStrip, QFrame#ConnectorRow,
QFrame#ProcessBlock, QFrame#BuildInfoCard, QFrame#BuildPhaseRow,
QFrame#SegmentedControl, QFrame#Toast { border-radius: 14px; }
QMenu { border-radius: 14px; }
QMenu::item { border-radius: 9px; }
QComboBox QAbstractItemView { border-radius: 12px; }
QListWidget#SettingsNav::item, QListWidget#ProjectList::item,
QListWidget#ConversationList::item, QTreeWidget::item { border-radius: 10px; }

QWidget#SettingsPanel {
    background-color: {BACKGROUND};
    border: 1px solid {BORDER_STRONG};
    border-radius: 22px;
}
QWidget#PanelBackdrop { background-color: transparent; }

QFrame#SetupShell {
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 24px;
}
QFrame#SetupShell QFrame#SetupCard {
    background-color: {SURFACE_RAISED};
    border: 1px solid {BORDER};
    border-radius: 18px;
}
QFrame#SetupShell QPushButton#SetupStart {
    border-radius: 16px;
    min-height: 42px;
}
QFrame#SetupShell QLabel#SetupWordmark {
    font-size: 26pt;
    letter-spacing: 0.5px;
}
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


def _soft(color: str, alpha: int = 28) -> str:
    value = QColor(color)
    value.setAlpha(max(0, min(255, int(alpha))))
    return f"#{value.alpha():02X}{value.red():02X}{value.green():02X}{value.blue():02X}"


def with_alpha(color: str, alpha: int) -> str:
    return _soft(color, alpha)


def mix(color_a: str, color_b: str, amount: float = 0.5) -> str:
    """Blend two colours; ``amount`` is the share of ``color_b``."""

    first = QColor(color_a)
    second = QColor(color_b)
    ratio = max(0.0, min(1.0, float(amount)))
    return QColor(
        int(first.red() + (second.red() - first.red()) * ratio),
        int(first.green() + (second.green() - first.green()) * ratio),
        int(first.blue() + (second.blue() - first.blue()) * ratio),
    ).name()


def set_dynamic_accents(enabled: bool) -> None:
    global _dynamic_accents
    _dynamic_accents = bool(enabled)


def dynamic_accents_enabled() -> bool:
    return _dynamic_accents


def accent_secondary() -> str:
    """Secondary blue accent used for ambient light and gradients."""

    if not _dynamic_accents:
        return _accent
    return "#3B82F6"


def state_color(state: str) -> str:
    """Return a consistent colour for a real lifecycle/status state."""

    key = str(state or "idle").strip().lower()
    if key in {"completed_with_issues", "partially_completed"}:
        key = "warning"
    if key in {"failed", "error", "critical"}:
        return DANGER
    if key in {"blocked", "high"}:
        return WARNING if key == "blocked" else SEVERITY_COLORS["high"]
    if key in {"success", "completed", "ready"}:
        return SUCCESS
    if key in {"warning", "paused", "medium"}:
        return WARNING
    if key == "disabled":
        return DISABLED_TEXT
    if key in {"processing", "planning", "thinking"}:
        return STATE_COLORS["processing"]
    if key == "info":
        return STATE_COLORS["info"]
    if key == "running":
        return _accent
    if key == "focused":
        return QColor(_accent).lighter(115).name()
    if key == "stopped":
        return FAINT
    return _accent


def state_background(state: str, alpha: int = 26) -> str:
    """Translucent badge fill that reinforces a semantic state."""

    return with_alpha(state_color(state), alpha)


def state_border(state: str, alpha: int = 96) -> str:
    """Translucent border matching :func:`state_color`."""

    return with_alpha(state_color(state), alpha)


# -- appearance mode ------------------------------------------------------


def theme_mode() -> str:
    """Return the active appearance: ``light`` or ``dark``."""

    return _theme_mode


def is_light() -> bool:
    return _theme_mode == "light"


def set_theme_mode(mode: str) -> str:
    """Switch the palette used for every ``theme.*`` colour name.

    Widgets read these names when they are built or restyled, so call this
    before :func:`apply_theme` and before re-styling existing widgets.
    """

    global _theme_mode
    _theme_mode = str(mode).strip().lower()
    if _theme_mode not in PALETTES:
        _theme_mode = "dark"
    globals().update(PALETTES[_theme_mode])
    return _theme_mode


def toggle_theme_mode() -> str:
    return set_theme_mode("dark" if _theme_mode == "light" else "light")


# -- accents --------------------------------------------------------------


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
    light_accent = QColor(chosen).lighter(126).name()
    accent_soft = _soft(chosen, 34)
    accent_blue = accent_secondary()
    accent_blue_soft = _soft(accent_blue, 26)
    research = MODE_ACCENTS["research"]
    autonomous = MODE_ACCENTS["autonomous"]
    manual = _user_accent if _mode == "manual" else MODE_ACCENTS["manual"]
    values = dict(PALETTES[_theme_mode])
    values.update(
        {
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
    )
    text = STYLESHEET
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return (
        text.replace("__ACCENT_HOVER__", hover)
        .replace("__ACCENT_LIGHT__", light_accent)
        .replace("__ACCENT_SOFT__", accent_soft)
        .replace("__ACCENT_BLUE_SOFT__", accent_blue_soft)
        .replace("__ACCENT_BLUE__", accent_blue)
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


def apply_theme(
    app: QApplication,
    color: str | None = None,
    font_size: int = 10,
    mode: str | None = None,
) -> None:
    """Apply palette, font and stylesheet. Safe to call again for changes."""

    global _font_size
    if mode:
        set_theme_mode(mode)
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


def refresh_widgets() -> None:
    """Re-run every widget's own restyle hook after the palette changed."""

    app = QApplication.instance()
    if app is None:
        return
    seen: set[int] = set()
    for widget in app.allWidgets():
        hook = getattr(widget, "refresh_theme", None)
        if not callable(hook) or id(widget) in seen:
            continue
        seen.add(id(widget))
        try:
            hook()
        except RuntimeError:
            continue


def refresh_styles(widget) -> None:
    """Force a widget to re-evaluate dynamic stylesheet properties."""

    app = QApplication.instance()
    if app is None:
        return
    style = app.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def apply_native_title_bar(window, dark: bool | None = None) -> bool:
    """Ask Windows for a title bar that matches the active appearance."""

    if sys.platform != "win32":
        return False
    use_dark = (not is_light()) if dark is None else bool(dark)
    try:
        import ctypes

        handle = int(window.winId())
        if not handle:
            return False
        value = ctypes.c_int(1 if use_dark else 0)
        dwmapi = ctypes.windll.dwmapi
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            result = dwmapi.DwmSetWindowAttribute(
                handle,
                ctypes.c_uint(attribute),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if result == 0:
                return True
    except Exception:
        return False
    return False
