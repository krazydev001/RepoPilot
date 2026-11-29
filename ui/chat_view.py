"""Chat transcript: welcome view, document-style messages and streaming states."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from . import motion, theme
from .markdown import render_markdown
from .icons import icon
from .widgets import icon_button, muted, suggestion_button


class _ElidedLabel(QLabel):
    """Metadata label that shrinks with the header instead of colliding."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = text
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(text)
        self._elide()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        self._full_text = text
        self.setToolTip(text)
        self._elide()

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        metrics = QFontMetrics(self.font())
        QLabel.setText(
            self,
            metrics.elidedText(self._full_text, Qt.TextElideMode.ElideRight, max(24, self.width())),
        )


class MarkdownView(QTextBrowser):
    """Read-only rich text that grows to fit the message content."""

    MAX_HEIGHT = 6000

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setOpenLinks(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            "QTextBrowser { background: transparent; border: none; padding: 0; }"
        )
        self.document().setDocumentMargin(0)
        self.document().setDefaultFont(QFont("Segoe UI", 10))
        self.setFixedHeight(30)
        self._code_blocks: list[str] = []
        self.anchorClicked.connect(self._on_anchor)

    def _on_anchor(self, url) -> None:  # noqa: ANN001 - QUrl
        scheme = url.scheme()
        if scheme == "rp-copy":
            try:
                index = int(url.path() or url.toString().split(":", 1)[1])
            except (ValueError, IndexError):
                return
            if 0 <= index < len(self._code_blocks):
                QApplication.clipboard().setText(self._code_blocks[index])
                QToolTip.showText(
                    self.mapToGlobal(self.rect().center()), "Code copied"
                )
            return
        if scheme in {"http", "https"}:
            QDesktopServices.openUrl(url)

    def set_markdown(self, text: str) -> None:
        body, blocks = render_markdown(text)
        self._code_blocks = blocks
        self.setHtml(body)
        QTimer.singleShot(0, self._fit)

    def _fit(self) -> None:
        width = self.viewport().width() or self.width()
        if width <= 40:
            return
        self.document().setTextWidth(width)
        height = int(self.document().size().height()) + 4
        target = min(max(22, height), self.MAX_HEIGHT)
        if self.height() != target:
            self.setFixedHeight(target)

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        self._fit()

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        QTimer.singleShot(0, self._fit)


def _format_time(message: dict[str, Any]) -> str:
    raw = message.get("created_at") or (message.get("meta") or {}).get("created_at")
    if not raw:
        return datetime.now().strftime("%H:%M")
    try:
        value = str(raw).replace("Z", "+00:00")
        return datetime.fromisoformat(value).strftime("%H:%M")
    except (ValueError, TypeError):
        return ""


class _TypingDots(QLabel):
    """A quiet animated status label, only while a response streams."""

    FRAMES = ("Responding", "Responding.", "Responding..", "Responding...")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._frame = 0
        self._timer = QTimer(self)
        self._timer.setInterval(420)
        self._timer.timeout.connect(self._tick)
        self.setStyleSheet(f"color: {theme.MUTED}; font-size: 8pt;")
        self.hide()

    def start(self) -> None:
        self._frame = 0
        self.setText(self.FRAMES[0])
        self.show()
        if motion.animations_enabled():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        if not motion.animations_enabled():
            self._timer.stop()
            return
        self._frame = (self._frame + 1) % len(self.FRAMES)
        self.setText(self.FRAMES[self._frame])


class MessageWidget(QWidget):
    """One conversation turn, styled as a document (assistant) or bubble (user)."""

    regenerate_requested = Signal(str)
    retry_requested = Signal(str)
    edit_requested = Signal(str, str)

    ACTIVITY_LABELS = {
        "thinking": "Thinking",
        "files": "Reading files",
        "responding": "Writing",
        "fixing": "Preparing fix",
        "success": "Complete",
        "stopped": "Stopped",
        "error": "Failed",
    }

    def __init__(self, message: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.message = dict(message)
        self.message_id = str(message.get("id") or "")
        self.role = str(message.get("role") or "assistant")
        meta = message.get("meta") or {}
        error = meta.get("error") if isinstance(meta.get("error"), dict) else None
        self._content = str(message.get("content") or "")
        self._entered = False
        self._had_content = bool(self._content)
        self.setObjectName("MessageWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        if self.role == "user":
            self.setMaximumWidth(720)
            header = QHBoxLayout()
            header.setSpacing(6)
            header.addStretch(1)
            self.time_label = muted(_format_time(message), wrap=False)
            self.time_label.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
            header.addWidget(self.time_label)
            outer.addLayout(header)

            self.bubble = QFrame()
            self.bubble.setObjectName("MessageBubble")
            bubble_layout = QVBoxLayout(self.bubble)
            bubble_layout.setContentsMargins(16, 10, 16, 12)
            bubble_layout.setSpacing(0)
            self.view = MarkdownView(self.bubble)
            bubble_layout.addWidget(self.view)
            wrapper = QHBoxLayout()
            wrapper.setContentsMargins(0, 0, 0, 0)
            wrapper.addStretch(1)
            wrapper.addWidget(self.bubble, 0)
            outer.addLayout(wrapper)
            self.bubble.setMaximumWidth(660)

            actions = QHBoxLayout()
            actions.setContentsMargins(0, 0, 2, 0)
            actions.setSpacing(2)
            actions.addStretch(1)
            self.copy_button = icon_button("copy", "Copy message", button_size=26)
            self.copy_button.clicked.connect(self._copy)
            self.copy_button.hide()
            actions.addWidget(self.copy_button)
            self.edit_button = icon_button("pencil", "Edit message", button_size=26)
            self.edit_button.clicked.connect(self._edit)
            self.edit_button.hide()
            actions.addWidget(self.edit_button)
            outer.addLayout(actions)
            self.retry_button = icon_button("refresh", "Retry", button_size=26)
            self.retry_button.clicked.connect(lambda: self.retry_requested.emit(self.message_id))
            self.retry_button.hide()
            actions.addWidget(self.retry_button)
            self.regenerate_button = icon_button("refresh", "Regenerate", button_size=26)
            self.regenerate_button.clicked.connect(
                lambda: self.regenerate_requested.emit(self.message_id)
            )
            self.regenerate_button.hide()
            actions.addWidget(self.regenerate_button)
        else:
            self.setMaximumWidth(780)
            header = QHBoxLayout()
            header.setContentsMargins(0, 0, 0, 0)
            header.setSpacing(8)

            provider_name = str(meta.get("provider_name") or "RepoPilot")
            avatar = QLabel(self._initial(provider_name))
            avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
            avatar.setFixedSize(22, 22)
            avatar.setStyleSheet(
                f"background-color: {theme.SURFACE}; color: {theme.accent()};"
                "border-radius: 11px; font-size: 8pt; font-weight: 700;"
            )
            header.addWidget(avatar)

            name_label = _ElidedLabel(provider_name)
            name_font = QFont("Segoe UI", 9)
            name_font.setWeight(QFont.Weight.DemiBold)
            name_label.setFont(name_font)
            name_label._elide()
            header.addWidget(name_label, 1)
            self.activity_label = QLabel()
            self.activity_label.setObjectName("ActivityChip")
            self.activity_label.setVisible(False)
            header.addWidget(self.activity_label)
            if meta.get("model"):
                model_label = _ElidedLabel(str(meta["model"]))
                model_label.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
                model_label._elide()
                header.addWidget(model_label, 1)
            stamp = _ElidedLabel(_format_time(message))
            stamp.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
            header.addWidget(stamp)
            if meta.get("context_files"):
                files = meta["context_files"]
                context = _ElidedLabel(
                    f"{len(files)} file{'s' if len(files) != 1 else ''}"
                )
                context.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
                context.setToolTip("\n".join(str(item.get("path")) for item in files[:40]))
                header.addWidget(context)
            if meta.get("stopped"):
                stopped = muted("stopped", wrap=False)
                stopped.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
                header.addWidget(stopped)
            header.addStretch(1)

            self.stream_label = _TypingDots()
            header.addWidget(self.stream_label)

            self.copy_button = icon_button("copy", "Copy message", button_size=26)
            self.copy_button.clicked.connect(self._copy)
            header.addWidget(self.copy_button)
            self.regenerate_button = icon_button("refresh", "Regenerate", button_size=26)
            self.regenerate_button.clicked.connect(
                lambda: self.regenerate_requested.emit(self.message_id)
            )
            self.regenerate_button.setVisible(not message.get("_streaming") and not error)
            header.addWidget(self.regenerate_button)
            self.retry_button = icon_button("refresh", "Retry", button_size=26)
            self.retry_button.clicked.connect(lambda: self.retry_requested.emit(self.message_id))
            self.retry_button.setVisible(bool(error))
            header.addWidget(self.retry_button)
            self.edit_button = icon_button("pencil", "Edit message", button_size=26)
            self.edit_button.hide()

            outer.addLayout(header)
            self.view = MarkdownView(self)
            outer.addWidget(self.view)
            if message.get("_streaming"):
                self.stream_label.start()

        self.error_label = QLabel()
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"font-size: 9pt; color: {theme.DANGER};")
        self.error_label.setVisible(False)
        outer.addWidget(self.error_label)

        self.view.set_markdown(self._content or ("…" if message.get("_streaming") else ""))
        if self.role == "user":
            self._fit_user_bubble()
        if error:
            self.show_error(str(error.get("message") or "The request failed."))

    def _fit_user_bubble(self) -> None:
        """Hug short user messages; wrap long ones at a comfortable width."""

        metrics = self.view.fontMetrics()
        lines = (self._content or "").splitlines() or [""]
        widest = max(metrics.horizontalAdvance(line) for line in lines)
        available = max(240, min(720, self.parentWidget().width() if self.parentWidget() else 720))
        width = max(240, min(available, widest + 46))
        self.bubble.setMaximumWidth(width)
        self.setMaximumWidth(width)
        # Fit synchronously so the bubble never paints at its pre-wrap height.
        inner = max(120, width - 32)
        self.view.document().setTextWidth(inner)
        height = int(self.view.document().size().height()) + 4
        self.view.setFixedHeight(min(max(22, height), MarkdownView.MAX_HEIGHT))

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        if not self._entered:
            self._entered = True
            motion.fade_slide_in(self, offset=6, base_duration=motion.NORMAL)

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        if self.role == "user":
            self._fit_user_bubble()

    @staticmethod
    def _initial(name: str) -> str:
        cleaned = name.strip()
        return cleaned[0].upper() if cleaned else "R"

    def enterEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self.role == "user":
            self.copy_button.show()
            self.edit_button.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self.role == "user":
            self.copy_button.hide()
            self.edit_button.hide()
        super().leaveEvent(event)

    # -- content ---------------------------------------------------------

    def set_content(self, text: str, streaming: bool = False) -> None:
        self._content = text
        first_content = bool(text) and not self._had_content
        self._had_content = self._had_content or bool(text)
        self.view.set_markdown(text if text else ("…" if streaming else ""))
        if first_content:
            motion.fade_in(self.view, motion.FAST)
        if self.role == "user":
            self._fit_user_bubble()
        if hasattr(self, "stream_label"):
            if streaming:
                self.stream_label.start()
            else:
                self.stream_label.stop()

    def append_text(self, text: str) -> None:
        self.set_content(self._content + text, streaming=True)

    def finish(
        self,
        content: str,
        meta: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        if meta is not None:
            self.message["meta"] = {**(self.message.get("meta") or {}), **meta}
        if hasattr(self, "stream_label"):
            self.stream_label.stop()
        self.set_content(content)
        if error:
            self.show_error(str(error.get("message") or "The request failed."))
        self.retry_button.setVisible(bool(error))
        self.regenerate_button.setVisible(self.role == "assistant" and not error)
        self.edit_button.setVisible(self.role == "user")

    def show_error(self, message: str) -> None:
        self.error_label.setText(f"Error: {message}")
        self.error_label.setVisible(True)
        self.retry_button.setVisible(True)
        motion.fade_in(self.error_label, motion.FAST)
        motion.pulse(self.retry_button, motion.FAST, 0.84)

    def content(self) -> str:
        return self._content

    def meta(self) -> dict[str, Any]:
        return dict(self.message.get("meta") or {})

    def set_activity(self, state: str, detail: str = "") -> None:
        """Reflect a real lifecycle state; no progress is invented."""

        label = self.activity_label if hasattr(self, "activity_label") else None
        if label is None:
            return
        text = self.ACTIVITY_LABELS.get(str(state), "")
        if not text:
            label.setVisible(False)
            return
        color = theme.state_color(str(state))
        was_visible = label.isVisible()
        label.setText(text)
        label.setToolTip(detail or text)
        label.setStyleSheet(
            f"color: {color}; border-color: {theme.mix(theme.BORDER, color, 0.35)};"
            " font-size: 8pt; padding: 2px 7px; border-radius: 8px;"
        )
        label.setVisible(True)
        if was_visible:
            motion.pulse(label, motion.FAST, 0.85)
        else:
            motion.fade_in(label, motion.FAST)

    def refresh_markdown(self) -> None:
        """Re-render after a theme or mode accent change."""

        self.view.set_markdown(self._content or ("…" if self.message.get("_streaming") else ""))

    # -- actions ---------------------------------------------------------

    def _copy(self) -> None:
        QApplication.clipboard().setText(self._content)
        QToolTip.showText(self.mapToGlobal(self.rect().topRight()), "Message copied")
        button = getattr(self, "copy_button", None)
        if button is None:
            return
        button.setIcon(icon("check", theme.SUCCESS, 16))
        button.setToolTip("Copied")
        motion.pulse(button, motion.FAST, 0.8)
        timer = getattr(self, "_copy_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._reset_copy_icon)
            self._copy_timer = timer
        timer.start(1200)

    def _reset_copy_icon(self) -> None:
        button = getattr(self, "copy_button", None)
        if button is None:
            return
        button.setIcon(icon("copy", theme.MUTED, 16))
        button.setToolTip("Copy message")

    def _edit(self) -> None:
        if not self.message_id:
            return
        text, accepted = QInputDialog.getMultiLineText(
            self, "Edit message", "Message", self._content
        )
        if accepted and text.strip() and text.strip() != self._content.strip():
            self.edit_requested.emit(self.message_id, text.strip())


class WelcomeView(QWidget):
    """Empty-state welcome with working, project-aware suggestions."""

    suggestion_requested = Signal(str)

    SUGGESTIONS = [
        ("bugs", "Find bugs in my code", "search"),
        ("explain", "Explain my codebase", "file-text"),
        ("feature", "Help me build a feature", "plus"),
    ]

    SUGGESTION_ICON_COLORS = {
        "bugs": "#93C5FD",
        "explain": "#6EE7B7",
        "feature": "#F0ABFC",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._entered = False
        self.setMaximumWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 10, 24, 24)
        layout.setSpacing(0)

        title_row = QHBoxLayout()
        title_row.setSpacing(2)
        title_row.addStretch(1)
        title = QLabel("RepoPilot")
        title.setObjectName("WelcomeTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addStretch(1)
        layout.addLayout(title_row)

        layout.addSpacing(6)
        subtitle = QLabel("Your AI-powered development workspace.")
        subtitle.setObjectName("WelcomeSubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet(f"font-size: 11pt; color: {theme.MUTED}; background: transparent;")
        layout.addWidget(subtitle)
        layout.addSpacing(26)

        for index, (key, text, icon_name) in enumerate(self.SUGGESTIONS):
            button = suggestion_button(text, icon_name)
            button.setIcon(icon(icon_name, self.SUGGESTION_ICON_COLORS.get(key, theme.MUTED), 16))
            button.setIconSize(QSize(16, 16))
            button.setFixedHeight(38)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if index == 0:
                button.setProperty("featured", True)
            button.clicked.connect(lambda _=False, k=key: self.suggestion_requested.emit(k))
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.addStretch(1)
            row.addWidget(button, 0)
            row.addStretch(1)
            button.setFixedWidth(430)
            layout.addLayout(row)
            layout.addSpacing(6)
        layout.addStretch(1)

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        if not self._entered:
            self._entered = True
            motion.fade_slide_in(self, offset=8, base_duration=motion.NORMAL)


class ChatView(QScrollArea):
    """Transcript area that keeps the newest message in view."""

    regenerate_requested = Signal(str)
    retry_requested = Signal(str)
    edit_requested = Signal(str, str)
    open_page_requested = Signal(str)
    suggestion_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.viewport().setAutoFillBackground(False)
        self._container = QWidget()
        self._container.setObjectName("ChatCanvas")
        self._container.setStyleSheet("QWidget#ChatCanvas { background: transparent; }")
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(24, 18, 24, 18)
        self._layout.setSpacing(16)
        self._layout.addStretch(1)
        self.setWidget(self._container)
        self._empty: QWidget | None = None
        self._show_empty_state()

    # -- transcript ------------------------------------------------------

    def clear(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._layout.addStretch(1)
        self._empty = None

    def show_transcript(self, messages: list[dict[str, Any]]) -> None:
        self.clear()
        if not messages:
            self._show_empty_state()
            return
        for message in messages:
            self._append_widget(self._make_widget(message))
        self._scroll_to_bottom(force=True, animate=False)

    def add_message(self, message: dict[str, Any]) -> MessageWidget:
        self._remove_empty_state()
        widget = self._make_widget(message)
        self._append_widget(widget)
        self._scroll_to_bottom(force=True)
        return widget

    def add_block(self, widget: QWidget) -> QWidget:
        """Insert a full-width inline block (a live build process) in order."""

        self._remove_empty_state()
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        line.addStretch(1)
        line.addWidget(widget, 8, Qt.AlignmentFlag.AlignTop)
        line.addStretch(1)
        self._layout.addWidget(row)
        self._layout.setStretch(0, 1)
        self._scroll_to_bottom(force=True)
        return row

    def _make_widget(self, message: dict[str, Any]) -> MessageWidget:
        widget = MessageWidget(message)
        widget.regenerate_requested.connect(self.regenerate_requested)
        widget.retry_requested.connect(self.retry_requested)
        widget.edit_requested.connect(self.edit_requested)
        return widget

    def _append_widget(self, widget: MessageWidget) -> None:
        """Keep the transcript bottom-aligned like a normal conversation."""

        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        if widget.role == "user":
            line.addStretch(1)
            line.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)
        else:
            line.addStretch(1)
            line.addWidget(widget, 8, Qt.AlignmentFlag.AlignTop)
            line.addStretch(1)
        # Index 0 is the single expanding spacer; messages follow it in order.
        self._layout.addWidget(row)
        self._layout.setStretch(0, 1)

    # -- empty state -----------------------------------------------------

    def _remove_empty_state(self) -> None:
        if self._empty is not None:
            self._layout.removeWidget(self._empty)
            self._empty.hide()
            self._empty.setParent(None)
            self._empty.deleteLater()
            self._empty = None

    def _show_empty_state(self) -> None:
        self._remove_empty_state()
        welcome = WelcomeView()
        welcome.suggestion_requested.connect(self.suggestion_requested)
        holder = QWidget()
        outer = QVBoxLayout(holder)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addStretch(1)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.addStretch(1)
        line.addWidget(welcome, 1)
        line.addStretch(1)
        outer.addLayout(line)
        outer.addStretch(1)
        self._layout.insertWidget(0, holder)
        self._layout.setStretch(0, 0)
        self._empty = holder

    # -- scrolling -------------------------------------------------------

    def _at_bottom(self) -> bool:
        bar = self.verticalScrollBar()
        return bar.value() >= bar.maximum() - 64

    def _scroll_to_bottom(self, force: bool = False, animate: bool = True) -> None:
        if not force and not self._at_bottom():
            return

        def scroll() -> None:
            if animate:
                motion.animate_scroll(self, base_duration=motion.FAST)
            else:
                bar = self.verticalScrollBar()
                bar.setValue(bar.maximum())

        QTimer.singleShot(0, scroll)

    def keep_in_view(self) -> None:
        if self._at_bottom():
            self._scroll_to_bottom(force=True)

    def refresh_markdown(self) -> None:
        """Re-render every message so code colours follow the active mode."""

        for widget in self.findChildren(MessageWidget):
            widget.refresh_markdown()

    def refresh_theme(self) -> None:
        """Re-render transcript text after the palette changed."""

        self.refresh_markdown()
        self.update()
