"""Main PySide6 system-tray application orchestrating hotkeys, audio, Gemini Live, overlay, and paste."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from typing import Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import APP_NAME, __version__
from .audio import AudioCapture, play_cue
from .config import AppConfig, set_windows_autostart
from .hotkeys import GlobalHotkeyManager
from .injector import paste_text_at_cursor, set_clipboard_text
from .overlay import DictationOverlay
from .settings_dialog import SettingsDialog
from .transcriber import LiveTranscriptionSession

log = logging.getLogger(__name__)


def make_tray_icon(state: str = "idle") -> QIcon:
    """Draw a crisp high-DPI microphone tray icon programmatically."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(0, 0, size, size)
    if state == "listening":
        grad.setColorAt(0.0, QColor("#FF4D6D"))
        grad.setColorAt(1.0, QColor("#E11D48"))
    elif state in ("connecting", "processing"):
        grad.setColorAt(0.0, QColor("#F59E0B"))
        grad.setColorAt(1.0, QColor("#D97706"))
    elif state == "error":
        grad.setColorAt(0.0, QColor("#EF4444"))
        grad.setColorAt(1.0, QColor("#991B1B"))
    else:
        grad.setColorAt(0.0, QColor("#6366F1"))
        grad.setColorAt(1.0, QColor("#06B6D4"))

    painter.setBrush(grad)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, size - 8, size - 8, 18, 18)

    # Microphone capsule
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawRoundedRect(24, 14, 16, 24, 8, 8)

    # Microphone arc & stand
    pen = QPen(QColor("#FFFFFF"), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(17, 20, 30, 25, 0 * 16, -180 * 16)
    painter.drawLine(32, 45, 32, 52)
    painter.drawLine(24, 52, 40, 52)

    painter.end()
    return QIcon(pixmap)


class _SignalBridge(QObject):
    """Marshals background thread events cleanly onto the Qt main UI thread."""

    hotkey_pressed = Signal()
    hotkey_released = Signal()
    hotkey_cancelled = Signal()
    audio_level = Signal(float)
    session_connected = Signal()
    session_preview = Signal(str, str)
    session_completed = Signal(str)
    session_error = Signal(str)


class VoxCursorApp:
    """Top-level controller for VoxCursor."""

    def __init__(self) -> None:
        self._qt_app = QApplication(sys.argv)
        self._qt_app.setQuitOnLastWindowClosed(False)
        self._qt_app.setApplicationName(APP_NAME)
        self._qt_app.setApplicationVersion(__version__)

        self._config = AppConfig.load()
        self._state = "idle"  # idle | connecting | listening | processing
        self._last_transcript = ""

        self._audio: Optional[AudioCapture] = None
        self._session: Optional[LiveTranscriptionSession] = None
        self._settings_dialog: Optional[SettingsDialog] = None

        self._bridge = _SignalBridge()
        self._bridge.hotkey_pressed.connect(self._on_hotkey_pressed)
        self._bridge.hotkey_released.connect(self._on_hotkey_released)
        self._bridge.hotkey_cancelled.connect(self._cancel_dictation)
        self._bridge.audio_level.connect(self._on_audio_level)
        self._bridge.session_connected.connect(self._on_session_connected)
        self._bridge.session_preview.connect(self._on_session_preview)
        self._bridge.session_completed.connect(self._on_session_completed)
        self._bridge.session_error.connect(self._on_session_error)

        self._overlay = DictationOverlay(position=self._config.overlay_position)
        self._overlay.set_mode_badge(self._config.mode)

        self._icons = {
            "idle": make_tray_icon("idle"),
            "connecting": make_tray_icon("connecting"),
            "listening": make_tray_icon("listening"),
            "processing": make_tray_icon("processing"),
            "error": make_tray_icon("error"),
        }
        self._qt_app.setWindowIcon(self._icons["idle"])

        self._tray = QSystemTrayIcon(self._icons["idle"], self._qt_app)
        self._tray.activated.connect(self._on_tray_activated)
        self._build_tray_menu()
        self._tray.show()

        self._hotkeys = GlobalHotkeyManager(
            hotkey=self._config.hotkey,
            on_press=self._bridge.hotkey_pressed.emit,
            on_release=self._bridge.hotkey_released.emit,
            on_cancel=self._bridge.hotkey_cancelled.emit,
            is_recording_fn=lambda: self._state in ("connecting", "listening"),
        )
        self._hotkeys.start()
        self._refresh_tray_labels()

        # On first launch without API key, open settings immediately
        if not self._config.effective_api_key:
            QTimer.singleShot(350, self._first_run_prompt)
        else:
            QTimer.singleShot(
                400,
                lambda: self._tray.showMessage(
                    f"{APP_NAME} запущено",
                    f"Натисніть {self._config.hotkey} у будь-якому полі для диктування.",
                    self._icons["idle"],
                    3500,
                ),
            )

    def _build_tray_menu(self) -> None:
        menu = QMenu()

        self._status_action = QAction("", menu)
        self._status_action.setEnabled(False)
        menu.addAction(self._status_action)
        menu.addSeparator()

        self._toggle_record_action = QAction("Почати диктування", menu)
        self._toggle_record_action.triggered.connect(self._toggle_from_menu)
        menu.addAction(self._toggle_record_action)

        self._copy_last_action = QAction("Скопіювати останній текст", menu)
        self._copy_last_action.setEnabled(False)
        self._copy_last_action.triggered.connect(self._copy_last_transcript)
        menu.addAction(self._copy_last_action)

        menu.addSeparator()

        # Quick activation mode switch
        act_menu = menu.addMenu("Режим активації")
        act_group = QActionGroup(menu)
        act_group.setExclusive(True)

        self._act_toggle = QAction("Toggle (натиснув → натиснув)", act_menu, checkable=True)
        self._act_toggle.triggered.connect(lambda: self._quick_set_activation("toggle"))
        act_group.addAction(self._act_toggle)
        act_menu.addAction(self._act_toggle)

        self._act_ptt = QAction("Push-to-Talk (утримання)", act_menu, checkable=True)
        self._act_ptt.triggered.connect(lambda: self._quick_set_activation("push_to_talk"))
        act_group.addAction(self._act_ptt)
        act_menu.addAction(self._act_ptt)

        # Quick SMART / VERBATIM switch
        stt_menu = menu.addMenu("Режим тексту")
        stt_group = QActionGroup(menu)
        stt_group.setExclusive(True)

        self._stt_smart = QAction("SMART (пунктуація, без паразитів)", stt_menu, checkable=True)
        self._stt_smart.triggered.connect(lambda: self._quick_set_stt_mode("SMART"))
        stt_group.addAction(self._stt_smart)
        stt_menu.addAction(self._stt_smart)

        self._stt_verbatim = QAction("VERBATIM (дослівно)", stt_menu, checkable=True)
        self._stt_verbatim.triggered.connect(lambda: self._quick_set_stt_mode("VERBATIM"))
        stt_group.addAction(self._stt_verbatim)
        stt_menu.addAction(self._stt_verbatim)

        menu.addSeparator()

        settings_action = QAction("Налаштування…", menu)
        settings_action.triggered.connect(self.open_settings)
        menu.addAction(settings_action)

        quit_action = QAction("Вихід", menu)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)

        self._tray.setContextMenu(menu)

    def _refresh_tray_labels(self) -> None:
        act_label = "Push-to-Talk" if self._config.activation_mode == "push_to_talk" else "Toggle"
        self._status_action.setText(f"{self._config.hotkey} • {act_label} • {self._config.mode}")
        self._tray.setToolTip(f"{APP_NAME} — {self._config.hotkey} ({act_label}, {self._config.mode})")
        self._act_toggle.setChecked(self._config.activation_mode == "toggle")
        self._act_ptt.setChecked(self._config.activation_mode == "push_to_talk")
        self._stt_smart.setChecked(self._config.mode == "SMART")
        self._stt_verbatim.setChecked(self._config.mode == "VERBATIM")
        is_active = self._state in ("connecting", "listening")
        self._toggle_record_action.setText("Зупинити диктування" if is_active else "Почати диктування")
        self._tray.setIcon(self._icons.get(self._state, self._icons["idle"]))

    def _first_run_prompt(self) -> None:
        self._tray.showMessage(
            f"{APP_NAME} — потрібне налаштування",
            "Вставте ваш Gemini API Key у вікні налаштувань, щоб почати диктування.",
            self._icons["idle"],
            4500,
        )
        self.open_settings()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_settings()

    def _quick_set_activation(self, mode: str) -> None:
        self._config.activation_mode = mode
        self._config.save()
        self._refresh_tray_labels()

    def _quick_set_stt_mode(self, mode: str) -> None:
        self._config.mode = mode
        self._config.save()
        self._overlay.set_mode_badge(mode)
        self._refresh_tray_labels()

    def _toggle_from_menu(self) -> None:
        if self._state in ("connecting", "listening"):
            self._stop_dictation()
        elif self._state == "idle":
            self._start_dictation()

    def _copy_last_transcript(self) -> None:
        if self._last_transcript:
            set_clipboard_text(self._last_transcript)
            self._overlay.show_state("done", "Скопійовано в буфер обміну", auto_hide_ms=1400)

    def _on_hotkey_pressed(self) -> None:
        if self._config.activation_mode == "push_to_talk":
            if self._state == "idle":
                self._start_dictation()
        else:
            if self._state == "idle":
                self._start_dictation()
            elif self._state in ("connecting", "listening"):
                self._stop_dictation()

    def _on_hotkey_released(self) -> None:
        if self._config.activation_mode == "push_to_talk":
            if self._state in ("connecting", "listening"):
                self._stop_dictation()

    def _start_dictation(self) -> None:
        if not self._config.effective_api_key:
            self._overlay.show_state("error", "Додайте Gemini API Key у налаштуваннях", auto_hide_ms=2600)
            self.open_settings()
            return

        self._state = "connecting"
        self._refresh_tray_labels()
        self._overlay.set_mode_badge(self._config.mode)
        self._overlay.show_state("connecting", "Підключення до Gemini...")
        if self._config.play_sounds:
            play_cue("start")

        session = LiveTranscriptionSession(
            config=self._config,
            on_connected=self._bridge.session_connected.emit,
            on_preview=self._bridge.session_preview.emit,
            on_completed=self._bridge.session_completed.emit,
            on_error=self._bridge.session_error.emit,
        )
        self._session = session
        session.start()

        def _on_chunk(pcm: bytes, level: float) -> None:
            session.push_audio(pcm)
            self._bridge.audio_level.emit(level)

        self._audio = AudioCapture(on_chunk=_on_chunk, device=self._config.input_device)
        try:
            self._audio.start()
        except Exception as exc:
            log.exception("Failed to open microphone")
            session.cancel()
            self._session = None
            self._audio = None
            self._state = "idle"
            self._refresh_tray_labels()
            if self._config.play_sounds:
                play_cue("error")
            self._overlay.show_state("error", f"Помилка мікрофона: {exc}", auto_hide_ms=3200)

    def _stop_dictation(self) -> None:
        if self._state not in ("connecting", "listening"):
            return
        self._state = "processing"
        self._refresh_tray_labels()
        self._overlay.show_state("processing", "Завершую розпізнавання...")
        if self._config.play_sounds:
            play_cue("stop")

        if self._audio is not None:
            self._audio.stop()
            self._audio = None
        if self._session is not None:
            self._session.finish()

    def _cancel_dictation(self) -> None:
        if self._state not in ("connecting", "listening", "processing"):
            return
        if self._audio is not None:
            self._audio.stop()
            self._audio = None
        if self._session is not None:
            self._session.cancel()
            self._session = None
        self._state = "idle"
        self._refresh_tray_labels()
        if self._config.play_sounds:
            play_cue("cancel")
        self._overlay.show_state("cancelled", "Диктування скасовано", auto_hide_ms=1000)

    def _on_audio_level(self, level: float) -> None:
        self._overlay.set_audio_level(level)

    def _on_session_connected(self) -> None:
        if self._state == "connecting":
            self._state = "listening"
            self._refresh_tray_labels()
            self._overlay.show_state("listening", "Говоріть...")

    def _on_session_preview(self, final_text: str, interim_text: str) -> None:
        self._overlay.update_preview(final_text, interim_text)

    def _on_session_completed(self, text: str) -> None:
        if self._audio is not None:
            self._audio.stop()
            self._audio = None
        self._session = None
        self._state = "idle"
        self._refresh_tray_labels()

        cleaned = text.strip()
        if not cleaned:
            self._overlay.show_state("cancelled", "Мовлення не виявлено", auto_hide_ms=1300)
            return

        self._last_transcript = cleaned
        self._copy_last_action.setEnabled(True)

        # Paste in a brief background thread so UI stays responsive while waiting for modifiers
        restore = self._config.restore_clipboard
        trailing = self._config.append_trailing_space

        def _do_paste() -> None:
            paste_text_at_cursor(cleaned, restore_clipboard=restore, append_trailing_space=trailing)

        threading.Thread(target=_do_paste, daemon=True).start()
        self._overlay.show_state("done", f"✓ {cleaned}", auto_hide_ms=1400)

    def _on_session_error(self, message: str) -> None:
        if self._audio is not None:
            self._audio.stop()
            self._audio = None
        self._session = None
        self._state = "idle"
        self._refresh_tray_labels()
        if self._config.play_sounds:
            play_cue("error")
        self._overlay.show_state("error", message, auto_hide_ms=3600)

    def open_settings(self) -> None:
        if self._settings_dialog is not None and self._settings_dialog.isVisible():
            self._settings_dialog.raise_()
            self._settings_dialog.activateWindow()
            return

        dlg = SettingsDialog(
            config=self._config,
            on_pause_global_hotkey=self._hotkeys.set_paused,
        )
        self._settings_dialog = dlg
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            old_autostart = self._config.autostart
            self._config = dlg.build_updated_config()
            self._config.save()

            self._hotkeys.set_hotkey(self._config.hotkey)
            self._overlay.set_position(self._config.overlay_position)
            self._overlay.set_mode_badge(self._config.mode)
            self._refresh_tray_labels()

            if self._config.autostart != old_autostart or self._config.autostart:
                ok, err = set_windows_autostart(self._config.autostart)
                if not ok and err:
                    QMessageBox.warning(None, APP_NAME, f"Не вдалося оновити автозапуск: {err}")

        self._hotkeys.set_paused(False)
        self._settings_dialog = None

    def quit(self) -> None:
        self._cancel_dictation()
        self._hotkeys.stop()
        self._tray.hide()
        self._qt_app.quit()

    def run(self) -> int:
        return self._qt_app.exec()


def _acquire_single_instance_mutex():  # noqa: ANN202
    """Prevent duplicate VoxCursor instances on Windows."""
    if sys.platform != "win32":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel32.CreateMutexW(None, False, "Local\\VoxCursorSingleInstanceMutex")
    ERROR_ALREADY_EXISTS = 183
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return False
    return mutex


def main() -> int:
    from logging.handlers import RotatingFileHandler

    from .config import get_config_dir
    from .security import SecretRedactingFilter, check_system_compatibility

    ok_os, os_err = check_system_compatibility()
    if not ok_os:
        app = QApplication(sys.argv)
        QMessageBox.critical(None, APP_NAME, os_err)
        return 1

    log_file = get_config_dir() / "voxcursor.log"
    redact_filter = SecretRedactingFilter()

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=1_000_000,
        backupCount=2,
        encoding="utf-8",
    )
    file_handler.addFilter(redact_filter)
    handlers: list[logging.Handler] = [file_handler]

    if sys.stderr is not None:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.addFilter(redact_filter)
        handlers.append(stream_handler)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )
    mutex = _acquire_single_instance_mutex()
    if mutex is False:
        app = QApplication(sys.argv)
        QMessageBox.information(
            None,
            APP_NAME,
            f"{APP_NAME} вже запущено у системному треї біля годинника.",
        )
        return 0

    controller = VoxCursorApp()
    return controller.run()
