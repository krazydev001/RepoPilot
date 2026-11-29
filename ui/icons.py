"""Consistent Lucide-style line icons rendered from inline SVG.

Using one SVG source for every icon keeps stroke weight, size and colour
consistent without shipping an icon font or a mixed icon set.
"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from . import theme

_ICONS: dict[str, str] = {
    "plus": "<path d='M12 5v14M5 12h14'/>",
    "search": "<circle cx='11' cy='11' r='7'/><path d='M20 20l-3.6-3.6'/>",
    "panel-left": "<rect x='3' y='4' width='18' height='16' rx='2'/><path d='M9 4v16'/>",
    "folder": "<path d='M4 7a2 2 0 012-2h4l2 2h6a2 2 0 012 2v8a2 2 0 01-2 2H6a2 2 0 01-2-2z'/>",
    "folder-plus": "<path d='M4 7a2 2 0 012-2h4l2 2h6a2 2 0 012 2v8a2 2 0 01-2 2H6a2 2 0 01-2-2z'/><path d='M12 11v6M9 14h6'/>",
    "file-text": "<path d='M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z'/><path d='M14 3v5h5M9 13h6M9 17h6'/>",
    "bot": "<rect x='4' y='8' width='16' height='12' rx='3'/><path d='M12 4v4M9 14h.01M15 14h.01M9 17h6'/>",
    "shield": "<path d='M12 3l8 3v6c0 4.5-3 7.5-8 9-5-1.5-8-4.5-8-9V6z'/><path d='M9 12l2 2 4-4'/>",
    "settings": "<circle cx='12' cy='12' r='3'/><path d='M19.4 15a1.7 1.7 0 00.3 1.9l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.9-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1A1.7 1.7 0 008.9 19a1.7 1.7 0 00-1.9.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.9 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1A1.7 1.7 0 004.6 9a1.7 1.7 0 00-.3-1.9l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.9.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.9-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.9V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z'/>",
    "key": "<path d='M21 2l-2 2M15.5 7.5L19 4M10.5 12.5a5.5 5.5 0 10-7.8 7.8 5.5 5.5 0 007.8-7.8zM10.5 12.5L21 2'/>",
    "layers": "<path d='M12 3l9 5-9 5-9-5z'/><path d='M3 13l9 5 9-5'/>",
    "moon": "<path d='M20 14.5A8.5 8.5 0 019.5 4 7 7 0 1020 14.5z'/>",
    "sun": "<circle cx='12' cy='12' r='4'/><path d='M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4'/>",
    "git-branch": "<path d='M6 3v12'/><circle cx='18' cy='6' r='3'/><circle cx='6' cy='18' r='3'/><path d='M18 9a9 9 0 01-9 9'/>",
    "terminal": "<rect x='3' y='4' width='18' height='16' rx='2'/><path d='M7 9l3 3-3 3M13 15h4'/>",
    "arrow-left": "<path d='M19 12H5M11 18l-6-6 6-6'/>",
    "chevron-right": "<path d='M9 6l6 6-6 6'/>",
    "code": "<path d='M9 18l-6-6 6-6M15 6l6 6-6 6'/>",
    "database": "<ellipse cx='12' cy='5' rx='8' ry='3'/><path d='M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6'/>",
    "sliders": "<path d='M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0'/><circle cx='16' cy='6' r='2'/><circle cx='10' cy='12' r='2'/><circle cx='18' cy='18' r='2'/>",
    "info": "<circle cx='12' cy='12' r='9'/><path d='M12 11v6M12 7h.01'/>",
    "server": "<rect x='3' y='4' width='18' height='6' rx='2'/><rect x='3' y='14' width='18' height='6' rx='2'/><path d='M7 7h.01M7 17h.01'/>",
    "chevron-down": "<path d='M6 9l6 6 6-6'/>",
    "more-horizontal": "<circle cx='5' cy='12' r='1.6'/><circle cx='12' cy='12' r='1.6'/><circle cx='19' cy='12' r='1.6'/>",
    "arrow-up": "<path d='M12 19V5M6 11l6-6 6 6'/>",
    "stop": "<rect x='7' y='7' width='10' height='10' rx='2' fill='{c}' stroke='none'/>",
    "paperclip": "<path d='M20.5 11.5l-8.9 8.9a5 5 0 01-7.1-7.1l8.5-8.5a3.3 3.3 0 014.7 4.7l-8.5 8.5a1.7 1.7 0 01-2.4-2.4l7.8-7.8'/>",
    "copy": "<rect x='9' y='9' width='11' height='11' rx='2'/><path d='M5 15V5a2 2 0 012-2h10'/>",
    "refresh": "<path d='M20 12a8 8 0 10-2.3 5.7M20 4v6h-6'/>",
    "more": "<path d='M5 12h.01M12 12h.01M19 12h.01'/>",
    "trash": "<path d='M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3'/>",
    "pencil": "<path d='M12 20h9'/><path d='M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z'/>",
    "check": "<path d='M20 6L9 17l-5-5'/>",
    "x": "<path d='M18 6L6 18M6 6l12 12'/>",
    "device": "<rect x='3' y='4' width='18' height='12' rx='2'/><path d='M8 20h8M12 16v4'/>",
    "play": "<path d='M8 5.5l10 6.5-10 6.5z'/>",
    "pause": "<path d='M9 5v14M15 5v14'/>",
    "chevron-up": "<path d='M18 15l-6-6-6 6'/>",
    "clock": "<circle cx='12' cy='12' r='9'/><path d='M12 7v5l3.5 2'/>",
    "alert-triangle": "<path d='M10.3 4.3l-8 14A2 2 0 004 21h16a2 2 0 001.7-2.7l-8-14a2 2 0 00-3.4 0z'/><path d='M12 9v5M12 17h.01'/>",
    "circle-check": "<circle cx='12' cy='12' r='9'/><path d='M8.5 12.5l2.5 2.5 4.5-5'/>",
    "arrow-down": "<path d='M12 5v14M6 13l6 6 6-6'/>",
    "history": "<path d='M3 12a9 9 0 109-9 9 9 0 00-7.5 4M3 4v5h5'/><path d='M12 8v4l3 2'/>",
    "workflow": "<rect x='3' y='3' width='7' height='7' rx='1.5'/><rect x='14' y='14' width='7' height='7' rx='1.5'/><path d='M10 6.5h4A3.5 3.5 0 0117.5 10v4'/>",
    "folder-open": "<path d='M4 7a2 2 0 012-2h3.5l2 2H18a2 2 0 012 2v1H4z'/><path d='M4.6 19h13.9a2 2 0 001.9-1.4l1.4-4.1a1 1 0 00-1-1.3H6.2a2 2 0 00-1.9 1.4L3 18.4A1 1 0 004 19z'/>",
}

_CACHE: dict[tuple[str, str, int], QIcon] = {}

_SVG_TEMPLATE = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
    "stroke='{color}' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'>"
    "{body}</svg>"
)


def _pixmap(body: str, color: str, size: int) -> QPixmap:
    svg = _SVG_TEMPLATE.format(color=color, body=body.replace("{c}", color))
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def icon(name: str, color: str | None = None, size: int = 18) -> QIcon:
    """Return a cached multi-state icon so hover/selected states stay visible."""

    body = _ICONS.get(name)
    if body is None:
        body = _ICONS["chevron-down"]
    base = color or theme.MUTED
    key = (name, base, size)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    # Keep every pixmap alive until all addPixmap() calls have returned. Passing
    # temporary QPixmaps here has intermittently crashed native PySide6 on
    # Windows/Python 3.14 while adding the final (Disabled) state.
    pixmaps = (
        _pixmap(body, base, size),
        _pixmap(body, "#F5F5F5", size),
        _pixmap(body, "#F5F5F5", size),
        _pixmap(body, "#5C5C64", size),
    )
    result = QIcon(pixmaps[0])
    result.addPixmap(pixmaps[1], QIcon.Mode.Active, QIcon.State.Off)
    result.addPixmap(pixmaps[2], QIcon.Mode.Selected, QIcon.State.Off)
    result.addPixmap(pixmaps[3], QIcon.Mode.Disabled, QIcon.State.Off)
    _CACHE[key] = result
    return result


def logo_pixmap(size: int = 28) -> QPixmap:
    from .paths import asset_path

    pixmap = QPixmap(str(asset_path("icons/logo.svg")))
    if pixmap.isNull():
        return pixmap
    return pixmap.scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
