"""Non-focus-stealing floating pill overlay with live waveform and transcript preview."""

from __future__ import annotations

import ctypes
import math
import sys
import time
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008


def _apply_win32_no_activate(widget: QWidget) -> None:
    """Ensure Windows never activates or moves cursor focus to the overlay."""
    if sys.platform != "win32":
        return
    hwnd = int(widget.winId())
    if not hwnd:
        return
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)


class WaveformWidget(QWidget):
    """Compact 5-bar animated microphone visualizer."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(34, 24)
        self._level = 0.0
        self._smooth_level = 0.0
        self._state = "idle"
        self._phase = 0.0

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, level))

    def set_state(self, state: str) -> None:
        self._state = state
        if state != "listening":
            self._level = 0.0
        self.update()

    def tick(self) -> None:
        self._phase += 0.28
        # Smooth attack/decay for fluid bar animation
        target = self._level if self._state == "listening" else 0.18
        alpha = 0.45 if target > self._smooth_level else 0.22
        self._smooth_level += (target - self._smooth_level) * alpha
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802, ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        colors = {
            "connecting": QColor("#F59E0B"),
            "listening": QColor("#FF4D6D"),
            "processing": QColor("#818CF8"),
            "done": QColor("#34D399"),
            "error": QColor("#EF4444"),
            "cancelled": QColor("#94A3B8"),
        }
        bar_color = colors.get(self._state, QColor("#60A5FA"))
        painter.setBrush(bar_color)
        painter.setPen(Qt.PenStyle.NoPen)

        bar_count = 5
        bar_width = 3.5
        gap = 3.0
        total_w = bar_count * bar_width + (bar_count - 1) * gap
        start_x = (self.width() - total_w) / 2.0
        center_y = self.height() / 2.0
        max_h = self.height() - 4.0

        for i in range(bar_count):
            if self._state == "listening":
                wave = 0.55 + 0.45 * math.sin(self._phase + i * 0.95)
                center_weight = 1.0 - abs(i - 2) * 0.14
                amp = max(0.16, min(1.0, (0.14 + self._smooth_level * 0.95) * wave * center_weight))
            elif self._state in ("connecting", "processing"):
                amp = 0.22 + 0.35 * (0.5 + 0.5 * math.sin(self._phase * 1.15 + i * 0.85))
            elif self._state == "done":
                amp = 0.45 if i in (1, 2, 3) else 0.25
            else:
                amp = 0.22

            h = max(4.0, max_h * amp)
            x = start_x + i * (bar_width + gap)
            y = center_y - h / 2.0
            painter.drawRoundedRect(x, y, bar_width, h, 1.75, 1.75)


class DictationOverlay(QWidget):
    """Floating bottom/top pill showing recording status and real-time transcript."""

    def __init__(self, position: str = "bottom") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._position = position
        self._state = "idle"
        self._mode_label = "SMART"
        self._started_at = 0.0

        self.setMinimumWidth(290)
        self.setMaximumWidth(640)
        self.setFixedHeight(52)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(12)

        self._wave = WaveformWidget(self)
        layout.addWidget(self._wave)

        self._text_label = QLabel("Слухаю...", self)
        self._text_label.setFont(QFont("Segoe UI", 10, QFont.Weight.Medium))
        self._text_label.setStyleSheet("color: #F8FAFC; background: transparent;")
        self._text_label.setMinimumWidth(140)
        self._text_label.setMaximumWidth(460)
        layout.addWidget(self._text_label, 1)

        self._badge = QLabel("SMART", self)
        self._badge.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self._badge.setStyleSheet(
            "color: #C7D2FE; background: rgba(99, 102, 241, 65);"
            "border: 1px solid rgba(129, 140, 248, 95); border-radius: 7px; padding: 2px 7px;"
        )
        layout.addWidget(self._badge)

        self._hint_label = QLabel("Esc", self)
        self._hint_label.setFont(QFont("Segoe UI", 8))
        self._hint_label.setStyleSheet(
            "color: #94A3B8; background: rgba(255, 255, 255, 16);"
            "border-radius: 5px; padding: 2px 6px;"
        )
        layout.addWidget(self._hint_label)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(45)
        self._anim_timer.timeout.connect(self._on_tick)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._finish_hide)

    def set_position(self, position: str) -> None:
        self._position = position if position in ("bottom", "top") else "bottom"

    def set_mode_badge(self, mode: str) -> None:
        self._mode_label = mode
        self._badge.setText(mode)

    def show_state(self, state: str, text: str = "", auto_hide_ms: int = 0) -> None:
        self._hide_timer.stop()
        self._state = state
        self._wave.set_state(state)

        if state == "listening":
            self._started_at = time.monotonic()
            self._hint_label.setVisible(True)
            self._badge.setVisible(True)
            self._set_preview_text(text or "Говоріть...")
        elif state == "connecting":
            self._hint_label.setVisible(True)
            self._badge.setVisible(True)
            self._set_preview_text(text or "Підключення до Gemini...")
        elif state == "processing":
            self._hint_label.setVisible(False)
            self._badge.setVisible(True)
            self._set_preview_text(text or "Фіналізація тексту...")
        elif state == "done":
            self._hint_label.setVisible(False)
            self._badge.setVisible(False)
            self._set_preview_text(text or "Вставлено")
        elif state == "cancelled":
            self._hint_label.setVisible(False)
            self._badge.setVisible(False)
            self._set_preview_text(text or "Скасовано")
        elif state == "error":
            self._hint_label.setVisible(False)
            self._badge.setVisible(False)
            self._set_preview_text(text or "Помилка")

        self.adjustSize()
        self.setFixedHeight(52)
        self._reposition()

        if not self.isVisible():
            self.show()
            _apply_win32_no_activate(self)

        if state in ("connecting", "listening", "processing"):
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()
            self.update()

        if auto_hide_ms > 0:
            self._hide_timer.start(auto_hide_ms)

    def update_preview(self, final_text: str, interim_text: str) -> None:
        if self._state not in ("listening", "processing"):
            return
        combined = " ".join(p for p in (final_text, interim_text) if p).strip()
        if combined:
            self._set_preview_text(combined)
            self.adjustSize()
            self.setFixedHeight(52)
            self._reposition()

    def set_audio_level(self, level: float) -> None:
        self._wave.set_level(level)

    def hide_immediately(self) -> None:
        self._hide_timer.stop()
        self._anim_timer.stop()
        self._state = "idle"
        self.hide()

    def _finish_hide(self) -> None:
        self._anim_timer.stop()
        self._state = "idle"
        self.hide()

    def _on_tick(self) -> None:
        self._wave.tick()

    def _set_preview_text(self, text: str) -> None:
        # Keep the tail of long live utterances visible so user always sees latest words
        clean = " ".join(text.split())
        if len(clean) > 64:
            clean = "…" + clean[-63:]
        self._text_label.setText(clean)

    def _reposition(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        if self._position == "top":
            y = geo.y() + 26
        else:
            y = geo.y() + geo.height() - self.height() - 28
        self.move(x, y)

    def paintEvent(self, event) -> None:  # noqa: N802, ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)
        radius = rect.height() / 2.0

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        # Dark frosted-glass surface
        painter.fillPath(path, QColor(18, 21, 28, 238))

        border_colors = {
            "listening": QColor(255, 77, 109, 150),
            "connecting": QColor(245, 158, 11, 130),
            "processing": QColor(129, 140, 248, 140),
            "done": QColor(52, 211, 153, 140),
            "error": QColor(239, 68, 68, 170),
        }
        border_color = border_colors.get(self._state, QColor(255, 255, 255, 42))
        painter.setPen(QPen(border_color, 1.3))
        painter.drawPath(path)
