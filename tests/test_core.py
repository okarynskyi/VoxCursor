"""Automated unit and integration tests for VoxCursor core modules."""

from __future__ import annotations

import array
import ctypes
import json
import logging
import sys
from pathlib import Path

import pytest

from voxcursor.audio import _get_cue_pcm, compute_pcm16_level
from voxcursor.config import AppConfig
from voxcursor.hotkeys import GlobalHotkeyManager, HotkeySpec, WM_KEYDOWN, WM_KEYUP
from voxcursor.injector import INPUT, get_clipboard_text, set_clipboard_text
from voxcursor.security import (
    DPAPI_PREFIX,
    SecretRedactingFilter,
    check_system_compatibility,
    protect_secret,
    scrub_secrets,
    unprotect_secret,
)
from voxcursor.transcriber import TranscriptAccumulator, build_live_config


def test_config_roundtrip_and_normalization(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    cfg = AppConfig(
        api_key="test-key-123",
        model="gemini-transcribe-live-1",
        mode="SMART",
        activation_mode="push_to_talk",
        hotkey="Ctrl+Shift+Space",
        language_codes=["uk-UA", "en-US"],
        custom_vocabulary=["PhpStorm", "VoxCursor"],
        restore_clipboard=True,
        append_trailing_space=True,
    )
    cfg.save(cfg_file)
    raw_disk = json.loads(cfg_file.read_text(encoding="utf-8"))
    if sys.platform == "win32":
        assert raw_disk["api_key"].startswith(DPAPI_PREFIX)
        assert "test-key-123" not in cfg_file.read_text(encoding="utf-8")
    loaded = AppConfig.load(cfg_file)
    assert loaded == cfg

    # Corrupt / invalid enum values should safely normalize
    cfg_file.write_text('{"mode": "BOGUS", "activation_mode": "invalid"}', encoding="utf-8")
    fallback = AppConfig.load(cfg_file)
    assert fallback.mode == "SMART"
    assert fallback.activation_mode == "toggle"


def test_hotkey_spec_parsing_and_matching() -> None:
    spec = HotkeySpec.parse("ctrl + alt + space")
    assert spec.display == "Ctrl+Alt+Space"
    assert spec.matches({0xA2, 0xA4, 0x20})  # LCtrl + LAlt + Space
    assert spec.matches({0xA3, 0xA5, 0x20})  # RCtrl + RAlt + Space
    assert not spec.matches({0xA2, 0x20})  # Missing Alt
    assert not spec.matches({0xA2, 0xA4, 0xA0, 0x20})  # Extra Shift rejected

    single = HotkeySpec.parse("RAlt")
    assert single.matches({0xA5})
    assert not single.matches({0xA4})  # LAlt does not match RAlt

    fn_key = HotkeySpec.parse("F9")
    assert fn_key.matches({0x78})
    assert not fn_key.matches({0xA2, 0x78})  # Extra Ctrl rejected

    with pytest.raises(ValueError):
        HotkeySpec.parse("")
    with pytest.raises(ValueError):
        HotkeySpec.parse("Ctrl+UnknownKey99")


def test_hotkey_manager_state_machine_and_esc_cancel() -> None:
    events: list[str] = []
    recording = False

    mgr = GlobalHotkeyManager(
        hotkey="Ctrl+Alt+Space",
        on_press=lambda: events.append("press"),
        on_release=lambda: events.append("release"),
        on_cancel=lambda: events.append("cancel"),
        is_recording_fn=lambda: recording,
    )

    # Press Ctrl, Alt, Space -> fires press once and suppresses Space
    assert mgr._handle_key_event(WM_KEYDOWN, 0xA2) is False
    assert mgr._handle_key_event(WM_KEYDOWN, 0xA4) is False
    assert mgr._handle_key_event(WM_KEYDOWN, 0x20) is True
    assert events == ["press"]

    # OS key auto-repeat on Space should be suppressed without re-firing press
    assert mgr._handle_key_event(WM_KEYDOWN, 0x20) is True
    assert events == ["press"]

    # Releasing Space fires release once
    assert mgr._handle_key_event(WM_KEYUP, 0x20) is True
    assert events == ["press", "release"]

    # Clean up modifier ups
    mgr._handle_key_event(WM_KEYUP, 0xA4)
    mgr._handle_key_event(WM_KEYUP, 0xA2)

    # Esc does nothing when not recording
    assert mgr._handle_key_event(WM_KEYDOWN, 0x1B) is False
    assert events == ["press", "release"]

    # Esc cancels and suppresses when recording
    recording = True
    assert mgr._handle_key_event(WM_KEYDOWN, 0x1B) is True
    assert events == ["press", "release", "cancel"]


def test_transcript_accumulator_smart_vs_verbatim() -> None:
    smart = TranscriptAccumulator(mode="SMART")
    smart.on_interim("Привіт як")
    assert smart.preview_text == "Привіт як"
    smart.on_final("Привіт, як справи?")
    assert smart.result_text == "Привіт, як справи?"
    # In SMART mode, second turn returns full cumulative text -> must REPLACE, not append
    smart.on_final("Привіт, як справи? Все чудово.")
    assert smart.result_text == "Привіт, як справи? Все чудово."
    # Unset text clears active document
    smart.on_final(None)
    assert smart.result_text == ""

    verb = TranscriptAccumulator(mode="VERBATIM")
    verb.on_final("Перше речення.")
    verb.on_final("Друге речення.")
    assert verb.result_text == "Перше речення. Друге речення."


def test_build_live_config_sdk_schema() -> None:
    cfg = AppConfig(
        mode="SMART",
        language_codes=["uk-UA", "en-US"],
        custom_vocabulary=["PhpStorm", "Docker", "Antigravity"],
    )
    live_cfg = build_live_config(cfg)
    assert live_cfg.input_audio_transcription is not None
    assert live_cfg.input_audio_transcription.mode == "SMART"
    assert live_cfg.input_audio_transcription.language_codes == ["uk-UA", "en-US"]
    assert live_cfg.input_audio_transcription.custom_vocabulary == ["PhpStorm", "Docker", "Antigravity"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only Win32 checks")
def test_win32_input_struct_size_and_clipboard_unicode() -> None:
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(INPUT) == expected

    original = get_clipboard_text()
    sample = "Тест українського диктування — VoxCursor ✓"
    try:
        assert set_clipboard_text(sample) is True
        assert get_clipboard_text() == sample
    finally:
        if original is not None:
            set_clipboard_text(original)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only DPAPI and OS checks")
def test_dpapi_encryption_and_plaintext_migration(tmp_path: Path) -> None:
    secret = "AIza" + "DummyKeyForUnitTesting_0000000000"
    enc = protect_secret(secret)
    assert enc.startswith(DPAPI_PREFIX)
    assert secret not in enc
    assert unprotect_secret(enc) == secret

    # Verify automatic plaintext -> DPAPI migration on load()
    legacy_file = tmp_path / "legacy_config.json"
    legacy_file.write_text(json.dumps({"api_key": secret, "mode": "SMART"}), encoding="utf-8")
    migrated_cfg = AppConfig.load(legacy_file)
    assert migrated_cfg.api_key == secret
    migrated_disk = json.loads(legacy_file.read_text(encoding="utf-8"))
    assert migrated_disk["api_key"].startswith(DPAPI_PREFIX)
    assert secret not in legacy_file.read_text(encoding="utf-8")

    ok_os, err_os = check_system_compatibility()
    assert ok_os is True
    assert err_os == ""


def test_secret_scrubbing_and_log_filter() -> None:
    fake_token = "AIza" + "FakeTestToken_1234567890abcdefghij"
    raw = f"Connection failed with key {fake_token} in header"
    scrubbed = scrub_secrets(raw)
    assert "FakeTestToken" not in scrubbed
    assert "AIza***REDACTED***" in scrubbed

    filt = SecretRedactingFilter()
    record = logging.LogRecord("test", logging.ERROR, "x.py", 1, "Err: %s", (raw,), None)
    assert filt.filter(record) is True
    assert "FakeTestToken" not in record.getMessage()


def test_numpy_free_pcm_audio_helpers() -> None:
    silence = array.array("h", [0] * 1600).tobytes()
    assert compute_pcm16_level(silence) == 0.0

    loud = array.array("h", [12000, -12000] * 800).tobytes()
    lvl = compute_pcm16_level(loud)
    assert 0.5 < lvl <= 1.0

    start_pcm = _get_cue_pcm("start")
    assert len(start_pcm) > 1000
    assert len(start_pcm) % 2 == 0


def test_settings_dialog_resizable_scrollable_and_window_buttons(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QScrollArea

    from voxcursor.settings_dialog import SettingsDialog

    app = QApplication.instance() or QApplication([])
    dlg = SettingsDialog(AppConfig())

    flags = dlg.windowFlags()
    assert bool(flags & Qt.WindowType.WindowMinimizeButtonHint)
    assert bool(flags & Qt.WindowType.WindowMaximizeButtonHint)
    assert bool(flags & Qt.WindowType.WindowCloseButtonHint)
    assert dlg.isSizeGripEnabled() is True

    # Must contain an internal QScrollArea and allow shrinking to compact screens
    scroll_areas = dlg.findChildren(QScrollArea)
    assert len(scroll_areas) == 1
    assert dlg.minimumWidth() <= 400
    assert dlg.minimumHeight() <= 300

    dlg.resize(390, 290)
    assert dlg.width() == 390
    assert dlg.height() == 290
    dlg.close()
    assert app is not None

