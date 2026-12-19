"""Modern dark-mode resizable Settings window for VoxCursor (Ukrainian UI)."""

from __future__ import annotations

import threading
import webbrowser
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QKeyEvent, QWheelEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .audio import list_input_devices
from .config import AppConfig, LANGUAGE_PRESETS, SUPPORTED_MODELS
from .hotkeys import HotkeySpec, vk_to_name
from .transcriber import test_api_connection

DARK_STYLESHEET = """
QDialog, QWidget#scrollContent {
    background-color: #13161E;
    color: #E2E8F0;
    font-family: 'Segoe UI', sans-serif;
    font-size: 13px;
}
QScrollArea {
    background-color: #13161E;
    border: none;
}
QScrollBar:vertical {
    background: #161A24;
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #334155;
    min-height: 28px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #475569;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: #161A24;
    height: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #334155;
    min-width: 28px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal:hover {
    background: #475569;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QFrame#footerBar {
    background-color: #161A24;
    border-top: 1px solid #262C3A;
}
QGroupBox {
    border: 1px solid #262C3A;
    border-radius: 10px;
    margin-top: 12px;
    padding: 14px 12px 10px 12px;
    font-weight: 600;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #93C5FD;
}
QLineEdit, QComboBox, QPlainTextEdit {
    background-color: #1B202C;
    border: 1px solid #2F3749;
    border-radius: 7px;
    padding: 6px 9px;
    color: #F8FAFC;
    selection-background-color: #4F46E5;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #6366F1;
}
QPushButton {
    background-color: #232A3A;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 6px 13px;
    color: #F1F5F9;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #2D364B;
    border-color: #475569;
}
QPushButton#primaryBtn {
    background-color: #4F46E5;
    border: 1px solid #6366F1;
    color: #FFFFFF;
    font-weight: 600;
    padding: 7px 18px;
}
QPushButton#primaryBtn:hover {
    background-color: #4338CA;
}
QPushButton#recordBtn[recording="true"] {
    background-color: #991B1B;
    border: 1px solid #EF4444;
    color: #FFFFFF;
}
QCheckBox, QRadioButton {
    spacing: 7px;
    color: #E2E8F0;
}
QLabel#muted {
    color: #94A3B8;
    font-size: 11.5px;
}
"""


class ScrollSafeComboBox(QComboBox):
    """ComboBox that passes mouse-wheel events to the parent ScrollArea unless focused."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if not self.hasFocus():
            event.ignore()
            return
        super().wheelEvent(event)


class HotkeyRecorderButton(QPushButton):
    """Captures a Win32 layout-independent hotkey combo directly on click."""

    hotkey_changed = Signal(str)
    recording_toggled = Signal(bool)

    def __init__(self, initial_hotkey: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("recordBtn")
        self._hotkey = initial_hotkey
        self._recording = False
        self._active_mods: list[str] = []
        self._update_label()
        self.clicked.connect(self._toggle_recording)

    def hotkey(self) -> str:
        return self._hotkey

    def set_hotkey(self, value: str) -> None:
        self._hotkey = value
        self._stop_recording()
        self._update_label()
        self.hotkey_changed.emit(self._hotkey)

    def _toggle_recording(self) -> None:
        if self._recording:
            self._stop_recording()
        else:
            self._recording = True
            self._active_mods.clear()
            self.setProperty("recording", True)
            self.style().unpolish(self)
            self.style().polish(self)
            self.setText("Натисніть комбінацію клавіш... (Esc — скасувати)")
            self.setFocus()
            self.grabKeyboard()
            self.recording_toggled.emit(True)

    def _stop_recording(self) -> None:
        if self._recording:
            self._recording = False
            self.releaseKeyboard()
            self.setProperty("recording", False)
            self.style().unpolish(self)
            self.style().polish(self)
            self.recording_toggled.emit(False)
        self._update_label()

    def _update_label(self) -> None:
        self.setText(f"⌨  {self._hotkey}   (натисніть, щоб змінити)")

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._recording:
            super().keyPressEvent(event)
            return

        vk = int(event.nativeVirtualKey())
        if vk == 0x1B:  # Esc cancels recording
            self._stop_recording()
            return

        if event.isAutoRepeat():
            return

        mods: list[str] = []
        qt_mods = event.modifiers()
        if qt_mods & Qt.KeyboardModifier.ControlModifier:
            mods.append("Ctrl")
        if qt_mods & Qt.KeyboardModifier.AltModifier:
            mods.append("Alt")
        if qt_mods & Qt.KeyboardModifier.ShiftModifier:
            mods.append("Shift")
        if qt_mods & Qt.KeyboardModifier.MetaModifier:
            mods.append("Win")

        key_name = vk_to_name(vk)
        if key_name in ("LCtrl", "RCtrl", "LShift", "RShift", "LAlt", "RAlt", "LWin", "RWin"):
            self._active_mods = [key_name]
            self.setText(f"Утримано: {key_name} (додайте клавішу або відпустіть для однієї клавіші)")
            return

        if key_name:
            combo = "+".join(mods + [key_name]) if mods else key_name
            try:
                spec = HotkeySpec.parse(combo)
                self._hotkey = spec.display
                self.hotkey_changed.emit(self._hotkey)
                self._stop_recording()
            except ValueError:
                pass

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._recording:
            super().keyReleaseEvent(event)
            return
        if self._active_mods:
            single = self._active_mods[0]
            self._active_mods.clear()
            try:
                spec = HotkeySpec.parse(single)
                self._hotkey = spec.display
                self.hotkey_changed.emit(self._hotkey)
                self._stop_recording()
            except ValueError:
                self._stop_recording()


class SettingsDialog(QDialog):
    """Resizable Windows-native Settings window with Minimize/Maximize, scroll area, and sticky Save bar."""

    _test_result_signal = Signal(bool, str)

    def __init__(
        self,
        config: AppConfig,
        on_pause_global_hotkey: Optional[Callable[[bool], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._on_pause_global_hotkey = on_pause_global_hotkey

        # Enable standard Windows Minimize, Maximize, Close buttons and free window resizing
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setSizeGripEnabled(True)
        self.setWindowTitle(f"{APP_NAME} v{__version__} — Налаштування")
        self.setMinimumSize(380, 280)
        self.setStyleSheet(DARK_STYLESHEET)

        self._test_result_signal.connect(self._on_test_result)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # Scrollable main settings area
        self._scroll_area = QScrollArea(self)
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        scroll_host = QWidget()
        scroll_host.setObjectName("scrollContent")
        host_hbox = QHBoxLayout(scroll_host)
        host_hbox.setContentsMargins(16, 12, 16, 14)
        host_hbox.setSpacing(0)

        content_box = QWidget(scroll_host)
        content_box.setMaximumWidth(860)
        root = QVBoxLayout(content_box)
        root.setSpacing(10)
        root.setContentsMargins(0, 0, 0, 0)

        # 1. Gemini API section
        api_group = QGroupBox("Gemini API")
        api_form = QFormLayout(api_group)
        api_form.setSpacing(8)

        key_row = QHBoxLayout()
        self._api_key_edit = QLineEdit(config.api_key)
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_edit.setPlaceholderText("Вставте ваш GEMINI_API_KEY з Google AI Studio...")
        key_row.addWidget(self._api_key_edit, 1)

        self._toggle_key_btn = QPushButton("Показати")
        self._toggle_key_btn.setCheckable(True)
        self._toggle_key_btn.toggled.connect(self._toggle_key_visibility)
        key_row.addWidget(self._toggle_key_btn)
        api_form.addRow("API Key:", key_row)

        key_actions = QHBoxLayout()
        self._test_btn = QPushButton("Перевірити підключення")
        self._test_btn.clicked.connect(self._run_connection_test)
        key_actions.addWidget(self._test_btn)

        get_key_btn = QPushButton("Отримати ключ у Google AI Studio ↗")
        get_key_btn.clicked.connect(lambda: webbrowser.open("https://aistudio.google.com/apikey"))
        key_actions.addWidget(get_key_btn)
        key_actions.addStretch(1)
        api_form.addRow("", key_actions)

        self._test_status_label = QLabel("")
        self._test_status_label.setObjectName("muted")
        self._test_status_label.setWordWrap(True)
        api_form.addRow("", self._test_status_label)

        api_guide = QLabel(
            "💡 <b>Як отримати ключ:</b> натисніть «Отримати ключ у Google AI Studio ↗» → "
            "<b>Create API key</b> → скопіюйте ключ (<code>AIza...</code>) і вставте вище.<br>"
            "<b>Free Tier (безкоштовний ключ)</b> діє безстроково та без прив'язки картки, але має "
            "певні ліміти швидкості (і дані можуть використовуватися Google для покращення моделей). "
            "Для більших лімітів і повної приватності даних можна підключити платну версію "
            "(<b>Paid Tier</b>) у Google AI Studio."
        )
        api_guide.setWordWrap(True)
        api_guide.setStyleSheet(
            "color: #CBD5E1; background: rgba(99, 102, 241, 24); "
            "border: 1px solid rgba(99, 102, 241, 70); border-radius: 8px; "
            "padding: 8px 10px; font-size: 11.5px;"
        )
        api_form.addRow("", api_guide)

        self._model_combo = ScrollSafeComboBox()
        for model_id, label in SUPPORTED_MODELS:
            self._model_combo.addItem(label, model_id)
        model_idx = self._model_combo.findData(config.model)
        if model_idx >= 0:
            self._model_combo.setCurrentIndex(model_idx)
        api_form.addRow("Модель:", self._model_combo)

        root.addWidget(api_group)

        # 2. Hotkey & Activation section
        hk_group = QGroupBox("Активація та гаряча клавіша")
        hk_form = QFormLayout(hk_group)
        hk_form.setSpacing(8)

        self._hotkey_btn = HotkeyRecorderButton(config.hotkey)
        self._hotkey_btn.recording_toggled.connect(self._pause_global_hook)
        hk_form.addRow("Комбінація:", self._hotkey_btn)

        presets_row = QHBoxLayout()
        presets_label = QLabel("Швидкий вибір:")
        presets_label.setObjectName("muted")
        presets_row.addWidget(presets_label)
        for preset in ("Alt+Space", "Alt+`", "Alt+Q", "Ctrl+`", "F9"):
            btn = QPushButton(preset)
            btn.setFixedHeight(26)
            btn.clicked.connect(lambda checked=False, p=preset: self._hotkey_btn.set_hotkey(p))
            presets_row.addWidget(btn)
        presets_row.addStretch(1)
        hk_form.addRow("", presets_row)

        mode_row = QVBoxLayout()
        self._radio_toggle = QRadioButton("Toggle — натиснув комбінацію (старт) → натиснув ще раз (вставка)")
        self._radio_ptt = QRadioButton("Push-to-Talk — утримуєш клавішу поки говориш → відпустив (вставка)")
        if config.activation_mode == "push_to_talk":
            self._radio_ptt.setChecked(True)
        else:
            self._radio_toggle.setChecked(True)
        mode_row.addWidget(self._radio_toggle)
        mode_row.addWidget(self._radio_ptt)
        hk_form.addRow("Режим:", mode_row)

        hk_hint = QLabel("Працює однаково на українській та англійській розкладках. Esc під час запису — скасувати.")
        hk_hint.setObjectName("muted")
        hk_hint.setWordWrap(True)
        hk_form.addRow("", hk_hint)

        root.addWidget(hk_group)

        # 3. Transcription & Microphone section
        stt_group = QGroupBox("Розпізнавання мовлення та мікрофон")
        stt_form = QFormLayout(stt_group)
        stt_form.setSpacing(8)

        self._stt_mode_combo = ScrollSafeComboBox()
        self._stt_mode_combo.addItem("SMART — розумна пунктуація, без слів-паразитів (рекомендовано)", "SMART")
        self._stt_mode_combo.addItem("VERBATIM — дослівна транскрибація", "VERBATIM")
        stt_idx = self._stt_mode_combo.findData(config.mode)
        if stt_idx >= 0:
            self._stt_mode_combo.setCurrentIndex(stt_idx)
        stt_form.addRow("Якість тексту:", self._stt_mode_combo)

        self._lang_combo = ScrollSafeComboBox()
        for codes, label in LANGUAGE_PRESETS:
            self._lang_combo.addItem(label, codes)
        matched_lang = 0
        for idx, (codes, _) in enumerate(LANGUAGE_PRESETS):
            if codes == config.language_codes:
                matched_lang = idx
                break
        self._lang_combo.setCurrentIndex(matched_lang)
        stt_form.addRow("Мова:", self._lang_combo)

        mic_row = QHBoxLayout()
        self._mic_combo = ScrollSafeComboBox()
        self._populate_microphones(config.input_device)
        mic_row.addWidget(self._mic_combo, 1)
        refresh_mic_btn = QPushButton("Оновити")
        refresh_mic_btn.clicked.connect(lambda: self._populate_microphones(self._mic_combo.currentData()))
        mic_row.addWidget(refresh_mic_btn)
        stt_form.addRow("Мікрофон:", mic_row)

        self._vocab_edit = QPlainTextEdit()
        self._vocab_edit.setPlaceholderText("Необов'язково: PhpStorm, Docker, Antigravity, Telegram (через кому)")
        self._vocab_edit.setFixedHeight(54)
        self._vocab_edit.setPlainText(", ".join(config.custom_vocabulary))
        stt_form.addRow("Словник термінів:", self._vocab_edit)

        root.addWidget(stt_group)

        # 4. Behavior section
        beh_group = QGroupBox("Поведінка та інтерфейс")
        beh_layout = QVBoxLayout(beh_group)
        beh_layout.setSpacing(6)

        self._cb_restore_clip = QCheckBox("Відновлювати попередній буфер обміну після вставки")
        self._cb_restore_clip.setChecked(config.restore_clipboard)
        beh_layout.addWidget(self._cb_restore_clip)

        self._cb_trailing_space = QCheckBox("Додавати пробіл у кінці вставленого тексту")
        self._cb_trailing_space.setChecked(config.append_trailing_space)
        beh_layout.addWidget(self._cb_trailing_space)

        self._cb_sounds = QCheckBox("Легкі звукові сигнали початку та завершення запису")
        self._cb_sounds.setChecked(config.play_sounds)
        beh_layout.addWidget(self._cb_sounds)

        self._cb_autostart = QCheckBox("Запускати VoxCursor автоматично разом із Windows")
        self._cb_autostart.setChecked(config.autostart)
        beh_layout.addWidget(self._cb_autostart)

        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("Позиція плаваючої плашки:"))
        self._pos_combo = ScrollSafeComboBox()
        self._pos_combo.addItem("Внизу по центру", "bottom")
        self._pos_combo.addItem("Зверху по центру", "top")
        pos_idx = self._pos_combo.findData(config.overlay_position)
        if pos_idx >= 0:
            self._pos_combo.setCurrentIndex(pos_idx)
        pos_row.addWidget(self._pos_combo)
        pos_row.addStretch(1)
        beh_layout.addLayout(pos_row)

        root.addWidget(beh_group)
        root.addStretch(1)

        host_hbox.addWidget(content_box, 1)
        self._scroll_area.setWidget(scroll_host)
        outer_layout.addWidget(self._scroll_area, 1)

        # Sticky bottom footer bar so Cancel / Save buttons are always visible on any screen size
        footer = QFrame(self)
        footer.setObjectName("footerBar")
        btn_row = QHBoxLayout(footer)
        btn_row.setContentsMargins(16, 10, 16, 10)
        btn_row.setSpacing(10)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Скасувати")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("Зберегти")
        save_btn.setObjectName("primaryBtn")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)

        outer_layout.addWidget(footer)

        self._fit_to_available_screen()

    def _fit_to_available_screen(self) -> None:
        """Size and center the window safely within the active monitor's available area."""
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if not screen:
            self.resize(620, 650)
            return
        avail = screen.availableGeometry()
        target_w = max(420, min(640, int(avail.width() * 0.85)))
        target_h = max(340, min(680, int(avail.height() * 0.82)))
        self.resize(target_w, target_h)
        x = avail.x() + (avail.width() - target_w) // 2
        y = avail.y() + (avail.height() - target_h) // 2
        self.move(max(avail.x(), x), max(avail.y(), y))

    def _populate_microphones(self, selected_device: Optional[int]) -> None:
        self._mic_combo.clear()
        self._mic_combo.addItem("Системний мікрофон за замовчуванням", None)
        for dev_idx, name in list_input_devices():
            self._mic_combo.addItem(name, dev_idx)
        idx = self._mic_combo.findData(selected_device)
        self._mic_combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _toggle_key_visibility(self, visible: bool) -> None:
        self._api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        )
        self._toggle_key_btn.setText("Сховати" if visible else "Показати")

    def _pause_global_hook(self, paused: bool) -> None:
        if self._on_pause_global_hotkey:
            self._on_pause_global_hotkey(paused)

    def _run_connection_test(self) -> None:
        key = self._api_key_edit.text().strip()
        model = str(self._model_combo.currentData())
        self._test_btn.setEnabled(False)
        self._test_status_label.setStyleSheet("color: #93C5FD;")
        self._test_status_label.setText("Перевіряю підключення до Gemini Live API...")

        def _worker() -> None:
            ok, msg = test_api_connection(key, model)
            self._test_result_signal.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_test_result(self, ok: bool, msg: str) -> None:
        self._test_btn.setEnabled(True)
        self._test_status_label.setStyleSheet("color: #34D399;" if ok else "color: #F87171;")
        self._test_status_label.setText(msg)

    def _on_save(self) -> None:
        try:
            HotkeySpec.parse(self._hotkey_btn.hotkey())
        except ValueError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        self.accept()

    def closeEvent(self, event) -> None:  # noqa: N802, ANN001
        self._pause_global_hook(False)
        super().closeEvent(event)

    def build_updated_config(self) -> AppConfig:
        raw_vocab = self._vocab_edit.toPlainText().replace("\n", ",")
        vocab = [item.strip() for item in raw_vocab.split(",") if item.strip()]
        return AppConfig(
            api_key=self._api_key_edit.text().strip(),
            model=str(self._model_combo.currentData()),
            mode=str(self._stt_mode_combo.currentData()),
            activation_mode="push_to_talk" if self._radio_ptt.isChecked() else "toggle",
            hotkey=self._hotkey_btn.hotkey(),
            language_codes=list(self._lang_combo.currentData() or []),
            custom_vocabulary=vocab,
            input_device=self._mic_combo.currentData(),
            restore_clipboard=self._cb_restore_clip.isChecked(),
            append_trailing_space=self._cb_trailing_space.isChecked(),
            play_sounds=self._cb_sounds.isChecked(),
            autostart=self._cb_autostart.isChecked(),
            overlay_position=str(self._pos_combo.currentData()),
        )
